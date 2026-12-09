"""Strategy 2: server-owned live graph and demand-driven multicast tree.

Each stream has an independent tree over the same server-owned live graph.
"""

from collections import deque
import logging
import threading
import time
import uuid


class LiveRoutes:
    def __init__(self, config, server_id, lease_seconds=15, clock=time.monotonic, streams=None):
        self.config, self.server_id = config, server_id
        self.lease_seconds, self.clock = lease_seconds, clock
        self.streams = tuple(streams or ("default",))
        if not self.streams or len(set(self.streams)) != len(self.streams):
            raise ValueError("Catalogo de streams invalido")
        self.default_stream = "default" if "default" in self.streams else self.streams[0]
        self.controller_id = uuid.uuid4().hex
        self._lock = threading.RLock()
        self._seen, self._reports, self._media_ports, self._tcp_ports = {}, {}, {}, {}
        self._trees = {stream: dict(subscribers=set(), parents={}, paths={}, version=0, signature=None)
                       for stream in self.streams}
        self._graph, self._best = {}, {}

    @property
    def parents(self):
        return self._trees[self.default_stream]["parents"]

    @property
    def paths(self):
        return self._trees[self.default_stream]["paths"]

    @property
    def version(self):
        return self._trees[self.default_stream]["version"]

    def _tree(self, stream_id=None):
        stream_id = self.default_stream if stream_id is None else stream_id
        if stream_id not in self._trees:
            raise ValueError("Stream desconhecida: " + str(stream_id))
        return stream_id, self._trees[stream_id]

    def targets(self, name):
        return [dict(id=link["id"], host=remote["host"],
                     **({} if link.get("virtual") else {"interface": local["interface"]}))
                for link in self.config["links"]
                for local, remote in ((link["a"], link["b"]), (link["b"], link["a"]))
                if local["node"] == name]

    def register(self, name, reports, udp_port=None, tcp_port=None):
        if name not in self.config["nodes"]:
            raise ValueError("No desconhecido")
        if not self.config["nodes"][name].get("overlay", True):
            raise ValueError("No apenas underlay: " + name)
        allowed = {target["id"] for target in self.targets(name)}
        if not isinstance(reports, dict) or any(key not in allowed or type(value) is not bool
                                                for key, value in reports.items()):
            raise ValueError("Relatorio de ligacoes invalido")
        for port in (udp_port, tcp_port):
            if port is not None and (type(port) is not int or not 1 <= port <= 65535):
                raise ValueError("Porta de transporte invalida")
        with self._lock:
            self._seen[name], self._reports[name] = self.clock(), dict(reports)
            self._media_ports[name] = udp_port
            self._tcp_ports[name] = tcp_port or self.config["nodes"][name]["port"]
            self.recompute()

    def subscribe(self, name, enabled=True, stream_id=None):
        with self._lock:
            _, tree = self._tree(stream_id)
            if name not in self.active() or self.config["nodes"][name].get("router") or name == self.server_id:
                raise ValueError("So clientes registados podem pedir uma rota")
            if enabled:
                tree["subscribers"].add(name)
            else:
                tree["subscribers"].discard(name)
            self.recompute()

    def leave(self, name):
        with self._lock:
            for mapping in (self._seen, self._reports, self._media_ports, self._tcp_ports):
                mapping.pop(name, None)
            for tree in self._trees.values():
                tree["subscribers"].discard(name)
            self.recompute()

    def active(self):
        with self._lock:
            now = self.clock()
            return {name for name, seen in self._seen.items() if now - seen < self.lease_seconds}

    def recompute(self):
        with self._lock:
            active = self.active()
            graph = {name: set() for name in active}
            for link in self.config["links"]:
                a, b = link["a"]["node"], link["b"]["node"]
                if (a in active and b in active and self._reports.get(a, {}).get(link["id"], False)
                        and self._reports.get(b, {}).get(link["id"], False)):
                    graph[a].add(b)
                    graph[b].add(a)
            best = {self.server_id: [self.server_id]} if self.server_id in graph else {}
            pending = deque(best)
            while pending:
                node = pending.popleft()
                if node != self.server_id and not self.config["nodes"][node].get("router"):
                    continue
                for neighbour in sorted(graph[node]):
                    if neighbour not in best:
                        best[neighbour] = best[node] + [neighbour]
                        pending.append(neighbour)
            self._graph, self._best = graph, best
            for stream, tree in self._trees.items():
                tree["subscribers"].intersection_update(active)
                paths = {name: best.get(name) for name in sorted(tree["subscribers"])}
                parents = {}
                for path in paths.values():
                    if path:
                        parents.update({child: parent for parent, child in zip(path, path[1:])})
                signature = (tuple(sorted(parents.items())),
                             tuple((name, tuple(path) if path else None) for name, path in paths.items()),
                             tuple((name, self._media_ports.get(name))
                                   for name in sorted(set(parents) | set(parents.values()))))
                if signature != tree["signature"]:
                    tree["version"] += 1
                    tree["signature"] = signature
                    logging.info("[%s/%s] Rotas v%s: %s", self.server_id, stream, tree["version"],
                                 "; ".join(name + ": " + (" -> ".join(path) if path else "UNREACHABLE")
                                           for name, path in paths.items()) or "sem clientes")
                tree["parents"], tree["paths"] = parents, paths

    def routing(self, name, stream_id=None):
        with self._lock:
            self.recompute()
            stream, tree = self._tree(stream_id)
            path = self._best.get(name)
            used = set(tree["parents"]) | set(tree["parents"].values())
            state = "ACTIVE" if name in used else "INACTIVE" if path else "UNREACHABLE"
            return dict(role="server" if name == self.server_id else
                        "router" if self.config["nodes"][name].get("router") else "client",
                        server_id=self.server_id, stream_id=stream, parent_id=tree["parents"].get(name),
                        children=sorted(child for child, parent in tree["parents"].items() if parent == name),
                        origin=path[-2] if path and len(path) > 1 else None,
                        cost=len(path) - 1 if path else None, state=state,
                        neighbour_ids=sorted(self._graph.get(name, ())),
                        epoch=tree["version"], controller_id=self.controller_id)

    def _remote_host(self, name, peer):
        for link in self.config["links"]:
            for a, b in ((link["a"], link["b"]), (link["b"], link["a"])):
                if (a["node"] == name and b["node"] == peer and
                        self._reports.get(name, {}).get(link["id"], False) and
                        self._reports.get(peer, {}).get(link["id"], False)):
                    return b["host"]
        raise ValueError("Vizinho sem ligacao operacional")

    def neighbour(self, name):
        # A fixed ordering chooses one initiator per full-duplex link. Links
        # exist even without stream subscriptions and include alternate paths.
        with self._lock:
            return [dict(node_id=peer, host=self._remote_host(name, peer),
                         port=self._tcp_ports[peer])
                    for peer in sorted(self._graph.get(name, ())) if name > peer]

    def _media_plan(self, name, stream_id=None):
        stream, tree = self._tree(stream_id)

        def endpoint(peer):
            port = self._media_ports.get(peer)
            return dict(host=self._remote_host(name, peer), port=port) if port is not None else None

        parent = endpoint(tree["parents"][name]) if name in tree["parents"] else None
        children = [endpoint(child) for child, p in tree["parents"].items() if p == name]
        return dict(epoch=tree["version"], controller_id=self.controller_id, stream_id=stream,
                    parent=parent, children=[child for child in children if child is not None])

    def snapshot(self, name):
        with self._lock:
            self.recompute()
            return dict(routing=self.routing(name), routes=[self.routing(name, stream) for stream in self.streams],
                        neighbours=self.neighbour(name), probe_targets=self.targets(name), dynamic=True,
                        catalog=list(self.streams), media=self._media_plan(name),
                        media_routes=[self._media_plan(name, stream) for stream in self.streams])

    def used_nodes(self):
        with self._lock:
            self.recompute()
            return set().union(*(set(tree["parents"]) | set(tree["parents"].values()) for tree in self._trees.values()))

    def table(self, stream_id=None):
        with self._lock:
            self.recompute()
            streams = [self._tree(stream_id)[0]] if stream_id is not None else self.streams
            return [dict(server=self.server_id, client=name, stream=stream,
                         state="ACTIVE" if path else "UNREACHABLE", path=path or [],
                         hops=len(path) - 1 if path else None, epoch=self._trees[stream]["version"])
                    for stream in streams for name, path in self._trees[stream]["paths"].items()]

    def diagnostic_plan(self, stream_id=None):
        with self._lock:
            routing = self.routing(self.server_id, stream_id)
            _, tree = self._tree(stream_id)
            return {name: list(path) if path else [] for name, path in tree["paths"].items()}, routing
