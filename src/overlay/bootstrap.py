"""Centralised, on-demand registration and renewable membership leases."""

import logging
import socket
import socketserver
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from src.config import CONNECT_TIMEOUT
from src.network.tcp import TCPConnection
from src.routing.links import sample

LOGGER = logging.getLogger(__name__)
BOOTSTRAP_PORT = 5001


def request(address, node_id, kind="REGISTER", **fields):
    sock = socket.create_connection(address, timeout=CONNECT_TIMEOUT)
    connection = TCPConnection(sock, address)
    try:
        connection.send(kind, node_id, "", **fields)
        response = next(connection.messages(), None)
        if response is None:
            raise OSError("Bootstrapper desligado sem resposta")
        if response["type"] == "ERROR":
            raise ValueError(response["text"])
        expected = ("CATALOG" if kind == "CATALOG" else
                    "NEIGHBOURS" if kind in ("REGISTER", "ROUTE_REQUEST", "ROUTE_WITHDRAW") else "ACK")
        if response["type"] != expected:
            raise ValueError("Resposta inesperada do bootstrapper")
        return response
    finally:
        connection.close()


def connect_neighbours(node, neighbours):
    def connect(peer):
        try:
            node.ensure_neighbour(peer["node_id"], peer["host"], peer["port"])
        except OSError as exc:
            LOGGER.warning("[%s] Vizinho %s indisponivel; nova tentativa: %s", node.node_id, peer["node_id"], exc)
    if neighbours:
        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(connect, neighbours))


def install_state(node, state, connect=True):
    selected = node.active_stream
    for route in state.get("routes", [state["routing"]] if "routing" in state else []):
        node.configure_routing(**route)
    if selected in node._routes:
        node.active_stream, node._routing = selected, node._routes[selected]
    if node.media:
        for plan in state.get("media_routes", [state["media"]] if "media" in state else []):
            node.media.configure(plan)
    if connect:
        connect_neighbours(node, state["neighbours"])


class BootstrapController:
    def __init__(self, node_id, config, host="0.0.0.0", port=BOOTSTRAP_PORT,
                 lease_seconds=15, activate=None, routes=None, node=None, interval=2, probe=sample):
        if node_id not in config["nodes"] or lease_seconds <= 0:
            raise ValueError("Controlador ou lease inválido")
        self.node_id = node_id
        self.config = config
        self.lease_seconds = lease_seconds
        self.activate = activate
        self.routes = routes
        self.node = node
        self.interval = interval
        self.probe = probe
        self._stop = threading.Event()
        self.worker = None
        self._members = {}
        self._registered = set()
        self._requested_routers = set()
        self._lock = threading.RLock()
        controller = self

        class Handler(socketserver.BaseRequestHandler):
            def handle(self):
                self.request.settimeout(CONNECT_TIMEOUT)
                connection = TCPConnection(self.request, self.client_address)
                try:
                    message = next(connection.messages(), None)
                    if message is None:
                        return
                    controller.handle(connection, message)
                except (OSError, ValueError) as exc:
                    try:
                        connection.send("ERROR", controller.node_id, str(exc))
                    except OSError:
                        pass
                finally:
                    connection.close()

        class Server(socketserver.ThreadingTCPServer):
            allow_reuse_address = True
            daemon_threads = True
            block_on_close = False

        self.server = Server((host, port), Handler)
        self.port = self.server.server_address[1]
        self.thread = None

    def start(self):
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        if self.routes:
            self.routes.register(self.node_id, {}, udp_port=getattr(getattr(self.node, "media", None), "port", None),
                                 tcp_port=getattr(self.node, "port", None))
            self._apply_root()
            self.worker = threading.Thread(target=self._maintain, daemon=True)
            self.worker.start()
        LOGGER.info("[%s] Bootstrapper TCP em %s:%s", self.node_id, *self.server.server_address)

    def members(self):
        if self.routes:
            return sorted(self.routes.active() - {self.node_id})
        with self._lock:
            now = time.monotonic()
            self._members = {name: seen for name, seen in self._members.items()
                             if now - seen < self.lease_seconds}
            return sorted(self._members)

    def member_statuses(self):
        """Distinguish registered control agents from active data relays."""
        if self.routes:
            self.routes.recompute()
            active = self.routes.active()
            used = self.routes.used_nodes()
            return [(self.node_id, "CONTROLLER / STREAM SERVER")] + [
                (name, "UNDERLAY ONLY" if not entry.get("overlay", True) else
                 ("OVERLAY ROUTER" if name in used else "CONTROL ONLY") if entry.get("router")
                 and name in active else "OVERLAY CLIENT" if name in active else "OFFLINE")
                for name, entry in sorted(self.config["nodes"].items())
                if name != self.node_id and (entry.get("router") or name in active)]
        with self._lock:
            active = set(self.members())
            rows = [(self.node_id, "CONTROLLER")]
            for name, entry in sorted(self.config["nodes"].items()):
                if name == self.node_id:
                    continue
                if entry.get("router"):
                    if name in active:
                        status = "OVERLAY ROUTER"
                    elif name in self._registered:
                        status = "OVERLAY INACTIVE"
                    elif name in self._requested_routers:
                        status = "OVERLAY NOT REGISTERED"
                    else:
                        status = "UNDERLAY ONLY"
                    rows.append((name, status))
                elif name in active:
                    rows.append((name, "OVERLAY CLIENT"))
            return rows

    def handle(self, connection, message):
        name = message["node_id"]
        entry = self.config["nodes"].get(name)
        if message["type"] == "CATALOG" and entry is not None:
            connection.send("CATALOG", self.node_id, "", server_id=self.node_id,
                            catalog=list(self.routes.streams) if self.routes else ["default"],
                            udp_host=entry["host"] if self.config.get("redundancy") == "minimal" else "0.0.0.0",
                            tcp_port=getattr(self.node, "port", entry["port"]),
                            udp_port=getattr(getattr(self.node, "media", None), "port", self.config.get("udp_port", 6000)))
            return
        if entry is None or name == self.node_id:
            raise ValueError("Identificador não autorizado: " + name)
        if self.routes:
            self._handle_live(connection, message)
            return
        if message["type"] == "LEAVE":
            with self._lock:
                self._members.pop(name, None)
            LOGGER.info("[%s] LEAVE %s", self.node_id, name)
            connection.send("ACK", self.node_id, "")
            return
        if message["type"] != "REGISTER":
            raise ValueError("Esperado REGISTER ou LEAVE")
        targets = entry.get("activate", [])
        if targets:
            if self.activate is None:
                raise ValueError("Ativação remota requer --core-session")
            for target in targets:
                self.activate(target)
                with self._lock:
                    self._requested_routers.add(target)
        with self._lock:
            first = name not in self._members
            self._members[name] = time.monotonic()
            self._registered.add(name)
        if first:
            LOGGER.info("[%s] REGISTER %s; vizinhos: %s", self.node_id, name, entry["neighbours"])
            if "path" in entry:
                LOGGER.info("[%s] Caminho overlay: %s", self.node_id, " -> ".join(entry["path"]))
        # Lists are directional: only the named node initiates each full-duplex link.
        neighbours = [dict(node_id=peer, host=self.config["nodes"][peer]["host"],
                           port=self.config["nodes"][peer]["port"])
                      for peer in entry["neighbours"]]
        connection.send("NEIGHBOURS", self.node_id, "", neighbours=neighbours,
                        routing=routing_for(self.config, name, self.node_id))

    def stop(self):
        self._stop.set()
        if self.worker:
            self.worker.join()
        if self.thread:
            self.server.shutdown()
            self.thread.join()
        self.server.server_close()

    def _apply_root(self):
        if self.node:
            state = self.routes.snapshot(self.node_id)
            install_state(self.node, state, connect=False)

    def _maintain(self):
        while not self._stop.is_set():
            if self.activate:
                for name, entry in self.config["nodes"].items():
                    if (entry.get("router") and entry.get("overlay", True) and
                            (self.config.get("redundancy", "full") == "full" or name in self._requested_routers)):
                        try:
                            self.activate(name)
                        except (OSError, ValueError) as exc:
                            LOGGER.warning("Agente %s indisponível: %s", name, exc)
            try:
                reports = self.probe(self.routes.targets(self.node_id))
                self.routes.register(self.node_id, reports,
                                     udp_port=getattr(getattr(self.node, "media", None), "port", None),
                                     tcp_port=getattr(self.node, "port", None))
                self._apply_root()
                if self.node:
                    connect_neighbours(self.node, self.routes.snapshot(self.node_id)["neighbours"])
            except OSError as exc:
                LOGGER.error("Monitorização indisponível: %s", exc)
            if self._stop.wait(self.interval):
                break

    def _handle_live(self, connection, message):
        name, kind = message["node_id"], message["type"]
        if kind == "REGISTER":
            if not self.config["nodes"][name].get("overlay", True):
                raise ValueError("No apenas underlay: " + name)
            # Start only the client's access relay. Maintenance reuses/restarts
            # these selected processes, including when a client later leaves.
            if not self.config["nodes"][name].get("router"):
                for relay in self.config["nodes"][name].get("activate", []):
                    with self._lock:
                        self._requested_routers.add(relay)
                    if self.activate:
                        self.activate(relay)
            first = name not in self.routes.active()
            self.routes.register(name, message.get("links", {}), udp_port=message.get("udp_port"),
                                 tcp_port=message.get("tcp_port"))
            if first:
                LOGGER.info("[%s] REGISTER %s", self.node_id, name)
        elif kind in ("ROUTE_REQUEST", "ROUTE_WITHDRAW"):
            self.routes.subscribe(name, kind == "ROUTE_REQUEST", message.get("stream_id", self.routes.default_stream))
        elif kind == "LEAVE":
            self.routes.leave(name)
            self._apply_root()
            LOGGER.info("[%s] LEAVE %s", self.node_id, name)
            connection.send("ACK", self.node_id, "")
            return
        else:
            raise ValueError("Mensagem de controlo inesperada")
        self._apply_root()
        connection.send("NEIGHBOURS", self.node_id, "", **self.routes.snapshot(name))


class BootstrapClient:
    def __init__(self, node, address, interval=2, probe=sample, stream_id=None):
        self.node = node
        self.address = address
        self.interval = interval
        self._stop = threading.Event()
        self.thread = None
        self.probe = probe
        self.targets = []
        self.dynamic = False
        self.stream_id = stream_id
        self.catalog = []
        self.subscriptions = set()
        self._refresh_lock = threading.Lock()

    def start(self):
        # Fail clearly on an unknown ID or unavailable controller at startup.
        self.refresh()
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def refresh(self):
        with self._refresh_lock:
            response = request(self.address, self.node.node_id, links=self.probe(self.targets),
                               udp_port=getattr(self.node.media, "port", None), tcp_port=self.node.port)
            first = not self.dynamic and response.get("dynamic", False)
            self.dynamic = response.get("dynamic", False)
            self.targets = response.get("probe_targets", [])
            self.catalog = response.get("catalog", ["default"])
            if first and response["routing"]["role"] == "client":
                self.stream_id = self.stream_id or self.catalog[0]
                if self.stream_id not in self.catalog:
                    raise ValueError("Stream desconhecida: " + self.stream_id)
                self.node.active_stream = self.stream_id
                self.subscriptions.add(self.stream_id)
            if self.dynamic:
                for stream in sorted(self.subscriptions):
                    response = request(self.address, self.node.node_id, "ROUTE_REQUEST", stream_id=stream)
            self._install(response)

    def _install(self, response):
        install_state(self.node, response)

    def subscribe(self, enabled=True, stream_id=None):
        if not self.dynamic:
            raise ValueError("Controlador sem rotas dinâmicas")
        with self._refresh_lock:
            stream_id = stream_id or self.stream_id
            if stream_id not in self.catalog:
                raise ValueError("Stream desconhecida: " + str(stream_id))
            response = request(self.address, self.node.node_id,
                               "ROUTE_REQUEST" if enabled else "ROUTE_WITHDRAW", stream_id=stream_id)
            if enabled:
                self.subscriptions.add(stream_id)
            else:
                self.subscriptions.discard(stream_id)
            self._install(response)

    def _run(self):
        while not self._stop.wait(self.interval):
            try:
                self.refresh()
            except (OSError, ValueError) as exc:
                LOGGER.warning("[%s] Falha de renovação: %s", self.node.node_id, exc)

    def stop(self):
        self._stop.set()
        if self.thread:
            self.thread.join()
        try:
            request(self.address, self.node.node_id, "LEAVE")
        except (OSError, ValueError):
            pass  # Lease expiry covers abrupt departures and controller failure.


def routing_for(config, name, server_id):
    entry = config["nodes"][name]
    return dict(role="server" if name == server_id else "router" if entry.get("router") else "client",
                server_id=server_id,
                parent_id=next(iter(entry["neighbours"]), None),
                children=[peer for peer, data in config["nodes"].items()
                          if name in data["neighbours"]])
