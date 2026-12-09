"""Manual nodes and server-owned overlays with selectable concurrent video streams."""

import argparse
import logging
import math
import re
import shutil
import signal
import socket
import threading

from src.config import DEFAULT_HOST, DEFAULT_PORT
from src.node import OverlayNode
from src.overlay.bootstrap import BOOTSTRAP_PORT, BootstrapClient, BootstrapController, request
from src.overlay.channels import channel_ports
from src.overlay.core import CoreLauncher
from src.overlay.topology import load_topology
from src.routing.controller import LiveRoutes
from src.streaming.source import VideoSource
from src.streaming.transport import VideoTransport


def port_number(value):
    try:
        port = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("A porta deve ser um número") from exc
    if not 1 <= port <= 65535:
        raise argparse.ArgumentTypeError("A porta deve estar entre 1 e 65535")
    return port


def peer_address(value):
    host, separator, port = value.rpartition(":")
    if not separator or not host.strip():
        raise argparse.ArgumentTypeError("Use HOST:PORT para identificar o vizinho")
    return host, port_number(port)


def bootstrap_address(value):
    return peer_address(value) if ":" in value else (value, BOOTSTRAP_PORT)


def frame_rate(value):
    try:
        fps = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("FPS inválido") from exc
    if not math.isfinite(fps) or not 0 < fps <= 120:
        raise argparse.ArgumentTypeError("FPS deve estar entre 0 e 120")
    return fps


def video_catalog(values):
    catalog = {}
    for value in values:
        name, separator, path = value.partition("=")
        if not separator:
            name, path = "default", value
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", name) or not path or name in catalog:
            raise ValueError("Use --video NOME=FICHEIRO com nomes unicos (ou um unico --video FICHEIRO)")
        catalog[name] = path
    return catalog


def _show_ping(node, routes, stream):
    paths, routing = routes.diagnostic_plan(stream)
    node.configure_routing(**routing)
    if not paths:
        print("Sem clientes subscritos para testar.", flush=True)
        return
    print("A testar {}/{} (timeout: 3 s)...".format(routes.server_id, routing["stream_id"]), flush=True)
    for result in node.diagnostics.ping(paths, routing=routing):
        path = " -> ".join(result["path"] or result["expected_path"]) or "sem percurso"
        timing = " | RTT: {:.2f} ms".format(result["rtt_ms"]) if result["status"] == "OK" else ""
        print("{}: {} | {}{} | stream={} | teste={} | v{}".format(
            result["client"], result["status"], path, timing, result["stream"],
            result["test_id"], result["epoch"]), flush=True)


def _interactive(node, controller, client, stopped):
    print("Comandos: /streams, /routes [stream], /ping [stream], /subscribe [stream], "
          "/unsubscribe [stream], /members, /peers, /hello, /connect HOST:PORT, /quit.", flush=True)
    while not stopped.is_set():
        try:
            command = input().strip()
        except EOFError:
            break
        verb, _, argument = command.partition(" ")
        argument = argument.strip() or None
        try:
            if verb == "/quit":
                break
            if verb == "/streams":
                catalog = controller.routes.streams if controller and controller.routes else client.catalog if client else []
                print("Streams: " + ", ".join(catalog), flush=True)
            elif verb == "/routes":
                if controller and controller.routes:
                    rows = controller.routes.table(argument)
                    for row in rows:
                        print("{} / {} / {}: {}; saltos={}; versao={}; {}".format(
                            row["server"], row["client"], row["stream"], row["state"], row["hops"],
                            row["epoch"], " -> ".join(row["path"])), flush=True)
                    if not rows:
                        print("Sem pedidos de stream ativos.", flush=True)
                else:
                    for route in node._routes.values():
                        print("{server_id}/{stream_id}: {state}; custo={cost}; origem={origin}; filhos={children}".format(**route), flush=True)
            elif verb == "/ping":
                if controller and controller.routes:
                    _show_ping(node, controller.routes, argument or node.active_stream)
                else:
                    print("/ping disponível apenas no servidor/bootstrapper.", flush=True)
            elif verb in ("/subscribe", "/unsubscribe"):
                if client is None:
                    raise ValueError("Disponível apenas nos clientes")
                client.subscribe(verb == "/subscribe", argument)
                print("Pedido de stream atualizado.", flush=True)
            elif verb == "/members":
                if controller:
                    for name, status in controller.member_statuses():
                        print("{} ({})".format(name, status), flush=True)
                else:
                    print("Disponível apenas no controlador.", flush=True)
            elif verb == "/peers":
                peers = node.peers()
                for name, (host, port) in peers:
                    print("{} em {}:{}".format(name or "(a identificar)", host, port), flush=True)
                if not peers:
                    print("Sem vizinhos ligados.", flush=True)
            elif verb == "/connect":
                node.connect(*peer_address(argument or ""))
            elif command:
                if command.startswith("/") and verb != "/hello":
                    raise ValueError("Comando desconhecido")
                count = node.broadcast() if verb == "/hello" else node.broadcast(command, "MESSAGE")
                print("Enviado por {} ligacao(oes) overlay.".format(count), flush=True)
        except (ValueError, OSError, argparse.ArgumentTypeError) as exc:
            print(str(exc), flush=True)


def run(argv=None):
    parser = argparse.ArgumentParser(description="OTT: multicast UDP e controlo TCP por servidor/stream")
    parser.add_argument("bootstrapper", nargs="?", type=bootstrap_address, help="HOST[:PORT], bootstrap 5001")
    parser.add_argument("--controller", action="store_true", help="Servidor/bootstrapper")
    parser.add_argument("--redundancy", choices=("minimal", "full"), default="minimal",
                        help="Controlador: relays de acesso por pedido (minimal) ou todos os routers (full)")
    parser.add_argument("--topology", default="topology/topology.xml")
    parser.add_argument("--bootstrap-port", type=port_number, default=BOOTSTRAP_PORT)
    parser.add_argument("--core-session", help="Diretorio /tmp/pycore.ID")
    parser.add_argument("--headless", action="store_true")
    parser.add_argument("--video", action="append", default=[], metavar="NAME=FILE", help="Repetir para varias streams; FILE equivale a default=FILE")
    parser.add_argument("--stream", help="Stream selecionada pelo cliente (omissao: primeira do catalogo)")
    parser.add_argument("--fps", type=frame_rate, default=20)
    parser.add_argument("--no-loop", action="store_true")
    parser.add_argument("--watch", action="store_true")
    parser.add_argument("--udp-port", type=port_number, help="Porta local; omissao anunciada pelo servidor")
    parser.add_argument("--loss-log")
    parser.add_argument("--id", default=socket.gethostname())
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--port", type=port_number, help="Porta TCP local; omissao anunciada pelo servidor")
    parser.add_argument("--peer", type=peer_address, action="append", default=[], metavar="HOST:PORT")
    args = parser.parse_args(argv)
    if not args.id.strip():
        parser.error("O identificador do nó não pode estar vazio")
    if args.controller and args.bootstrapper:
        parser.error("O controlador não recebe um bootstrapper")
    if args.bootstrapper and args.peer:
        parser.error("Use bootstrapper ou --peer")
    if args.core_session and not args.controller:
        parser.error("--core-session requer --controller")
    if args.video and not args.controller:
        parser.error("--video requer --controller")
    if args.watch and (not args.bootstrapper or args.headless):
        parser.error("--watch requer um cliente interativo com bootstrapper")
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    node = controller = client = launcher = player = None
    sources = []
    stopped = threading.Event()
    previous_handler = signal.signal(signal.SIGTERM, lambda *_: stopped.set())
    try:
        config, catalog = None, video_catalog(args.video)
        if args.controller or args.bootstrapper:
            if shutil.which("ping") is None:
                raise ValueError("O controlo dinâmico requer ping (iputils) na VM Linux")
        if args.controller:
            config = load_topology(args.topology, args.id, redundancy=args.redundancy)
            tcp, udp = channel_ports(config, args.id)
            tcp, udp = args.port or tcp, args.udp_port or udp
            for entry in config["nodes"].values():
                entry["port"] = tcp
            config["nodes"][args.id]["udp_port"] = udp
            available = list(catalog) or ["default"]
        elif args.bootstrapper:
            description = request(args.bootstrapper, args.id, "CATALOG")
            tcp, udp = args.port or description["tcp_port"], args.udp_port or description["udp_port"]
            available = description["catalog"]
        else:
            tcp, udp, available = args.port or DEFAULT_PORT, args.udp_port or 6000, ["default"]
        selected = args.stream or available[0]
        if selected not in available:
            raise ValueError("Stream desconhecida: " + selected)
        node = OverlayNode(args.id, args.host, tcp)
        node.active_stream = selected
        node.overlay_server = args.id if args.controller else description["server_id"] if args.bootstrapper else None
        node.start()
        if args.controller or args.bootstrapper:
            loss_log = args.loss_log or "logs/{}-{}-video.log".format(args.id, node.overlay_server)
            # Routed virtual neighbours identify UDP senders by their advertised
            # address. Bind it explicitly rather than letting each IP route
            # choose a different source interface on a multi-homed relay.
            media_host = args.host
            if args.host == DEFAULT_HOST:
                if args.controller and config.get("redundancy") == "minimal":
                    media_host = config["nodes"][args.id]["host"]
                elif args.bootstrapper:
                    media_host = description.get("udp_host", args.host)
            node.media = VideoTransport(node, media_host, udp, loss_log=loss_log)
            node.media.start()
        if args.watch:
            from src.streaming.player import VideoPlayer
            player = VideoPlayer(node.media, stopped)
        if args.controller:
            launcher = CoreLauncher(args.core_session, "{}:{}".format(config["nodes"][args.id]["host"], args.bootstrap_port), config, args.id)
            controller = BootstrapController(args.id, config, args.host, args.bootstrap_port,
                                             activate=launcher, routes=LiveRoutes(config, args.id, streams=available), node=node)
            for stream, filename in catalog.items():
                sources.append(VideoSource(node.media, filename, args.fps, loop=not args.no_loop, stream_id=stream))
            controller.start()
        elif args.bootstrapper:
            client = BootstrapClient(node, args.bootstrapper, stream_id=selected)
            client.start()
            if args.watch and node._routing["role"] != "client":
                raise ValueError("--watch só é suportado nos clientes")
        for source in sources:
            source.start()
        for host, port in args.peer:
            node.connect(host, port)
        if player:
            player.run()
        elif args.headless:
            stopped.wait()
        else:
            _interactive(node, controller, client, stopped)
    except KeyboardInterrupt:
        pass
    except (OSError, ValueError) as exc:
        logging.error("Erro: %s", exc)
        return 1
    finally:
        if player:
            player.close()
        for source in sources:
            source.stop()
        if client:
            client.stop()
        if controller:
            controller.stop()
        if launcher:
            launcher.stop()
        if node:
            node.stop()
        signal.signal(signal.SIGTERM, previous_handler)
    return 0
