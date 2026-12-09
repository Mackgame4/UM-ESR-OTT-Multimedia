"""Concurrent sources/streams on shared physical hosts, with persistent TCP peers."""

from concurrent.futures import ThreadPoolExecutor
import copy
from pathlib import Path
import queue
import tempfile
import threading
import time
import unittest
import uuid
from unittest.mock import patch

from src.cli import video_catalog
from src.node import OverlayNode
from src.overlay.bootstrap import BootstrapClient, BootstrapController, request
from src.overlay.channels import channel_ports
from src.overlay.core import CoreLauncher
from src.overlay.topology import load_topology
from src.routing.controller import LiveRoutes
from src.streaming.packet import packetize
from src.streaming.source import VideoSource
from src.streaming.transport import VideoTransport


def wait_for(predicate, timeout=6):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.01)
    raise AssertionError("Overlay did not converge")


class CatalogTests(unittest.TestCase):
    def test_video_catalog_and_distinct_default_server_channels(self):
        self.assertEqual(video_catalog(["a=one.Mjpeg", "b=two.Mjpeg"]), dict(a="one.Mjpeg", b="two.Mjpeg"))
        self.assertEqual(video_catalog(["one.Mjpeg"]), dict(default="one.Mjpeg"))
        with self.assertRaises(ValueError):
            video_catalog(["a=x", "a=y"])
        config = load_topology("topology/topology.xml")
        self.assertEqual(channel_ports(config, "Server1"), (5000, 6000))
        self.assertEqual(channel_ports(config, "Server2"), (5010, 6010))

    def test_launchers_use_distinct_ports_and_logs_on_same_router(self):
        config = load_topology("topology/topology.xml")
        with tempfile.TemporaryDirectory() as session, patch.object(Path, "is_socket", return_value=True), \
                patch("src.overlay.core.subprocess.Popen") as popen:
            popen.return_value.poll.return_value = None
            launchers = []
            try:
                for server in ("Server1", "Server2"):
                    cfg = copy.deepcopy(config)
                    tcp, udp = channel_ports(cfg, server)
                    for entry in cfg["nodes"].values():
                        entry["port"] = tcp
                    cfg["nodes"][server]["udp_port"] = udp
                    launcher = CoreLauncher(session, "127.0.0.1:5001", cfg, server)
                    launchers.append(launcher)
                    launcher("R3")
                commands = [call.args[0] for call in popen.call_args_list]
                self.assertEqual([cmd[cmd.index("--port") + 1] for cmd in commands], ["5000", "5010"])
                self.assertEqual([cmd[cmd.index("--udp-port") + 1] for cmd in commands], ["6000", "6010"])
                self.assertNotEqual(commands[0][-1], commands[1][-1])
            finally:
                for launcher in launchers:
                    launcher.stop()

    def test_full_link_cut_and_restore_update_each_stream_tree_for_both_servers(self):
        for server in ("Server1", "Server2"):
            config = load_topology("topology/topology.xml", server, redundancy="full")
            routes = LiveRoutes(config, server, streams=["video1", "video2"])
            reports = {name: {target["id"]: True for target in routes.targets(name)} for name in config["nodes"]}
            for name in reports:
                routes.register(name, reports[name])
            routes.subscribe("C1", stream_id="video1")
            routes.subscribe("C2", stream_id="video2")
            original = {row["stream"]: row for row in routes.table()}
            a, b = original["video1"]["path"][1:3]
            link_id = next(link["id"] for link in config["links"] if {link["a"]["node"], link["b"]["node"]} == {a, b})
            reports[a][link_id] = False
            routes.register(a, reports[a])
            for row in routes.table():
                self.assertEqual(row["state"], "ACTIVE")
                self.assertGreater(row["epoch"], original[row["stream"]]["epoch"])
                self.assertFalse(any({x, y} == {a, b} for x, y in zip(row["path"], row["path"][1:])))
            reports[a][link_id] = True
            routes.register(a, reports[a])
            for row in routes.table():
                self.assertEqual(row["path"], original[row["stream"]]["path"])

class SharedRouterTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.groups = {}
        for server in ("Server1", "Server2"):
            nodes, inboxes = {}, {}
            for name in (server, "R3", "C1", "C2"):
                node = OverlayNode(name, "127.0.0.1", 0)
                node.start()
                self.addCleanup(node.stop)
                inbox = queue.Queue()
                node.media = VideoTransport(node, "127.0.0.1", 0, self.folder / (server + "-" + name + ".log"))
                node.media.on_stream_frame = lambda stream, frame, jpeg, q=inbox: q.put((stream, frame, jpeg))
                node.media.start()
                nodes[name], inboxes[name] = node, inbox
            pairs = [(server, "R3"), ("R3", "C1"), ("R3", "C2")]
            config = dict(nodes={name: dict(host="127.0.0.1", port=node.port,
                                           router=name == "R3", neighbours=[]) for name, node in nodes.items()},
                          links=[dict(id=str(index), a=dict(node=a, host="127.0.0.1", interface="lo"),
                                      b=dict(node=b, host="127.0.0.1", interface="lo"))
                                 for index, (a, b) in enumerate(pairs)])
            routes = LiveRoutes(config, server, streams=["normal", "reverse"])
            probe = lambda targets: {target["id"]: True for target in targets}
            controller = BootstrapController(server, config, "127.0.0.1", 0, routes=routes,
                                             node=nodes[server], interval=0.03, probe=probe)
            controller.start()
            self.addCleanup(controller.stop)
            clients = {}
            for name in ("R3", "C1", "C2"):
                worker = BootstrapClient(nodes[name], ("127.0.0.1", controller.port), interval=0.03,
                                         probe=probe, stream_id="reverse" if name == "C2" else "normal")
                worker.start()
                self.addCleanup(worker.stop)
                clients[name] = worker
            clients["C2"].subscribe(True, "normal")
            self.groups[server] = dict(nodes=nodes, inboxes=inboxes, clients=clients,
                                       routes=routes, controller=controller)
        self.settle()

    def settle(self):
        def ready():
            for server, group in self.groups.items():
                routes, nodes = group["routes"], group["nodes"]
                for name, node in nodes.items():
                    for stream in routes.streams:
                        route = node.routing_for(stream)
                        if not route or route["epoch"] != routes.routing(name, stream)["epoch"] or node.media.snapshot(stream) is None:
                            return False
                    expected = routes._graph.get(name, set())
                    if {peer for peer, _ in node.peers()} != expected:
                        return False
            return True
        wait_for(ready)

    def publish(self, server, stream, frame=1):
        group = self.groups[server]
        root = group["nodes"][server].media
        plan = root.snapshot(stream)
        payload = (server + "/" + stream).encode() * 300
        root.publish(packetize(payload, plan["controller_id"], uuid.uuid4().bytes, plan["epoch"],
                               frame, 0, 4500, stream), plan)
        return payload

    def test_two_servers_two_streams_no_crosstalk_and_diagnostics_per_flow(self):
        for server, group in self.groups.items():
            a, b = self.publish(server, "normal"), self.publish(server, "reverse")
            self.assertEqual(group["inboxes"]["C1"].get(timeout=2), ("normal", 1, a))
            observed = {group["inboxes"]["C2"].get(timeout=2) for _ in range(2)}
            self.assertEqual(observed, {("normal", 1, a), ("reverse", 1, b)})
            with self.assertRaises(queue.Empty):
                group["inboxes"]["C1"].get(timeout=0.05)
            for stream in ("normal", "reverse"):
                paths, routing = group["routes"].diagnostic_plan(stream)
                results = group["nodes"][server].diagnostics.ping(paths, timeout=1, routing=routing)
                self.assertTrue(all(result["status"] == "OK" and result["stream"] == stream for result in results))
            self.assertEqual(group["nodes"]["R3"].routing_for("normal")["server_id"], server)

    def test_unsubscribing_one_stream_preserves_other_and_idle_neighbour_sockets(self):
        group = self.groups["Server1"]
        routes, clients = group["routes"], group["clients"]
        previous = routes.routing("R3", "reverse")["epoch"]
        connections = {name: set(node._connections) for name, node in group["nodes"].items()}
        clients["C1"].subscribe(False, "normal")
        self.settle()
        self.assertEqual(routes.routing("R3", "reverse")["epoch"], previous)
        for name, node in group["nodes"].items():
            self.assertEqual(set(node._connections), connections[name])
        for client in ("C1", "C2"):
            for stream in list(clients[client].subscriptions):
                clients[client].subscribe(False, stream)
        self.settle()
        self.assertEqual(routes.table(), [])
        for name, node in group["nodes"].items():
            self.assertEqual(set(node._connections), connections[name])
            for stream in routes.streams:
                self.assertEqual(node.routing_for(stream)["state"], "INACTIVE")
                self.assertIsNotNone(node.routing_for(stream)["cost"])
                self.assertEqual(node.media.snapshot(stream)["children"], [])
        # The other server's subscriptions remain operational.
        payload = self.publish("Server2", "normal")
        self.assertEqual(self.groups["Server2"]["inboxes"]["C1"].get(timeout=2)[2], payload)

    def test_four_paced_video_sources_share_router_hosts_concurrently(self):
        for server, group in self.groups.items():
            for stream in ("normal", "reverse"):
                payload = (server + "/" + stream).encode() * 300
                path = self.folder / (server + stream + ".Mjpeg")
                path.write_bytes(("%05d" % len(payload)).encode() + payload)
                source = VideoSource(group["nodes"][server].media, path, fps=20, stream_id=stream)
                self.addCleanup(source.stop)
                source.start()
        for server, group in self.groups.items():
            observed = [group["inboxes"]["C2"].get(timeout=3) for _ in range(4)]
            for stream, frame, payload in observed:
                self.assertEqual(payload, (server + "/" + stream).encode() * 300)
                self.assertGreaterEqual(frame, 1)
            self.assertEqual({row[0] for row in observed}, {"normal", "reverse"})

    def test_catalogue_and_unknown_stream_rejection(self):
        for server, group in self.groups.items():
            address = ("127.0.0.1", group["controller"].port)
            catalog = request(address, "C1", "CATALOG")
            self.assertEqual(catalog["server_id"], server)
            self.assertEqual(catalog["catalog"], ["normal", "reverse"])
            self.assertEqual(catalog["tcp_port"], group["nodes"][server].port)
            with self.assertRaises(ValueError):
                request(address, "C1", "ROUTE_REQUEST", stream_id="unknown")

    def test_change_in_another_stream_does_not_invalidate_pending_ping(self):
        group = self.groups["Server1"]
        client = group["nodes"]["C2"]
        original = client._forward
        held, reached = [], threading.Event()

        def hold(message, targets):
            if message.get("type") == "ROUTE_PONG" and message.get("stream_id") == "reverse":
                held.append((message, targets))
                reached.set()
                return 0
            return original(message, targets)

        paths, routing = group["routes"].diagnostic_plan("reverse")
        with patch.object(client, "_forward", side_effect=hold), ThreadPoolExecutor(1) as pool:
            future = pool.submit(group["nodes"]["Server1"].diagnostics.ping, paths, 3, routing)
            self.assertTrue(reached.wait(1))
            group["clients"]["C1"].subscribe(False, "normal")
            self.assertFalse(future.done())
            for message, targets in held:
                original(message, targets)
            self.assertTrue(all(result["status"] == "OK" for result in future.result(timeout=2)))
