"""Router selection from the physical XML and shared process reuse."""

from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from src.overlay.bootstrap import BootstrapController, request
from src.overlay.core import CoreLauncher
from src.overlay.topology import load_topology
from src.routing.controller import LiveRoutes


class TopologyTests(unittest.TestCase):
    def test_c1_and_c2_share_only_the_access_router(self):
        nodes = load_topology("topology/topology.xml")["nodes"]
        self.assertEqual(nodes["C1"]["path"], ["Server1", "R3", "C1"])
        self.assertEqual(nodes["C1"]["neighbours"], ["R3"])
        self.assertEqual(nodes["C1"]["activate"], ["R3"])
        self.assertEqual(nodes["C2"]["activate"], nodes["C1"]["activate"])
        self.assertEqual(nodes["R3"]["neighbours"], ["Server1"])
        self.assertFalse(nodes["R9"]["overlay"])
        self.assertEqual(nodes["R9"]["neighbours"], [])
        self.assertEqual(nodes["Server1"]["activate"], [])
        for node in nodes.values():
            self.assertTrue(all(nodes[name]["router"] for name in node["activate"]))

    def test_registration_activates_only_selected_routers_and_reuses_processes(self):
        config = load_topology("topology/topology.xml")
        with tempfile.TemporaryDirectory() as session, \
                patch.object(Path, "is_socket", return_value=True), \
                patch("src.overlay.core.subprocess.Popen") as popen:
            popen.return_value.poll.return_value = None
            launcher = CoreLauncher(session, "10.0.4.20:5001", config)
            controller = BootstrapController("Server1", config, "127.0.0.1", 0, activate=launcher)
            controller.start()
            try:
                address = ("127.0.0.1", controller.port)
                self.assertEqual(popen.call_count, 0)
                self.assertEqual(dict(controller.member_statuses())["R9"], "UNDERLAY ONLY")
                self.assertEqual(request(address, "C1")["neighbours"][0]["node_id"], "R3")
                self.assertEqual(list(launcher.processes), ["R3"])
                request(address, "C2")
                request(address, "C1")
                self.assertEqual(popen.call_count, 1)
                self.assertEqual(controller.members(), ["C1", "C2"])
                statuses = dict(controller.member_statuses())
                self.assertEqual(statuses["Server1"], "CONTROLLER")
                self.assertEqual(statuses["C1"], "OVERLAY CLIENT")
                self.assertEqual(statuses["C2"], "OVERLAY CLIENT")
                self.assertEqual(statuses["R3"], "OVERLAY NOT REGISTERED")
                for router in ("R4", "R7", "R9"):
                    self.assertEqual(statuses[router], "UNDERLAY ONLY")
                request(address, "R3")
                self.assertEqual(dict(controller.member_statuses())["R3"], "OVERLAY ROUTER")
                request(address, "R3", "LEAVE")
                self.assertEqual(dict(controller.member_statuses())["R3"], "OVERLAY INACTIVE")
                request(address, "R3")
                with patch("src.overlay.bootstrap.time.monotonic", return_value=float("inf")):
                    statuses = dict(controller.member_statuses())
                self.assertEqual(statuses["R3"], "OVERLAY INACTIVE")
                self.assertEqual(statuses["R9"], "UNDERLAY ONLY")
                self.assertNotIn("C1", statuses)
            finally:
                controller.stop()
                launcher.stop()

    def test_unknown_server_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "ausente"):
            load_topology("topology/topology.xml", "missing")

    def test_other_server_can_be_the_root(self):
        nodes = load_topology("topology/topology.xml", "Server2")["nodes"]
        self.assertEqual(nodes["Server2"]["neighbours"], [])
        # C7 and Server2 share S4: no router process is needed for this client.
        self.assertEqual(nodes["C7"]["activate"], [])
        self.assertEqual(nodes["C7"]["neighbours"], ["Server2"])
        self.assertEqual(nodes["C1"]["activate"], ["R3"])

    def test_minimal_uses_virtual_links_and_full_keeps_physical_router_graph(self):
        minimal = load_topology("topology/topology.xml")
        full = load_topology("topology/topology.xml", redundancy="full")
        selected = {name for name, entry in minimal["nodes"].items()
                    if entry["router"] and entry["overlay"]}
        routers = {name for name, entry in full["nodes"].items() if entry["router"]}
        self.assertLess(len(selected), len(routers))
        self.assertIn("R3", selected)
        self.assertNotIn("R4", selected)
        self.assertEqual(minimal["nodes"]["R3"]["host"], "10.0.2.1")
        self.assertTrue(all(link.get("virtual") for link in minimal["links"]))
        self.assertTrue(all("interface" in link["a"] for link in full["links"]))
        self.assertFalse(any("interface" in target for target in LiveRoutes(minimal, "Server1").targets("R3")))

    def test_live_minimal_registration_starts_only_shared_access_relay(self):
        config = load_topology("topology/topology.xml")
        with patch("src.overlay.bootstrap.LOGGER"), patch("src.overlay.bootstrap.connect_neighbours"), \
                patch("src.overlay.bootstrap.BootstrapController._apply_root"):
            activate = unittest.mock.Mock()
            routes = LiveRoutes(config, "Server1")
            controller = BootstrapController("Server1", config, "127.0.0.1", 0,
                                             activate=activate, routes=routes, probe=lambda _: {})
            controller.start()
            try:
                self.assertEqual(activate.call_count, 0)
                address = ("127.0.0.1", controller.port)
                request(address, "C1")
                request(address, "C2")
                self.assertEqual(request(address, "R3", "CATALOG")["udp_host"], "10.0.2.1")
                self.assertEqual({call.args[0] for call in activate.call_args_list}, {"R3"})
                self.assertEqual(controller._requested_routers, {"R3"})
                self.assertEqual(dict(controller.member_statuses())["R4"], "UNDERLAY ONLY")
                with self.assertRaisesRegex(ValueError, "underlay"):
                    request(address, "R4")
            finally:
                controller.stop()

    def test_full_controller_starts_all_router_agents_without_clients(self):
        config = load_topology("topology/topology.xml", redundancy="full")
        expected = {name for name, entry in config["nodes"].items() if entry["router"]}
        started, ready = set(), threading.Event()

        def activate(name):
            started.add(name)
            if started == expected:
                ready.set()

        controller = BootstrapController("Server1", config, "127.0.0.1", 0,
                                         activate=activate, routes=LiveRoutes(config, "Server1"),
                                         probe=lambda _: {})
        controller.start()
        try:
            self.assertTrue(ready.wait(2))
            self.assertEqual(started, expected)
        finally:
            controller.stop()

    def test_minimal_paths_count_virtual_hops_and_use_active_site_alternative(self):
        config = load_topology("topology/topology.xml")
        routes = LiveRoutes(config, "Server1")
        reports = {}
        for name, entry in config["nodes"].items():
            if entry["overlay"]:
                reports[name] = {target["id"]: True for target in routes.targets(name)}
                routes.register(name, reports[name])
        routes.subscribe("C1")
        routes.subscribe("C2")
        self.assertEqual(routes.table()[0]["path"], ["Server1", "R3", "C1"])
        self.assertEqual(routes.table()[0]["hops"], 2)
        self.assertEqual(routes.routing("R3")["children"], ["C1", "C2"])
        direct = next(link["id"] for link in config["links"]
                      if {link["a"]["node"], link["b"]["node"]} == {"Server1", "R3"})
        reports["Server1"][direct] = False
        routes.register("Server1", reports["Server1"])
        for row in routes.table():
            self.assertEqual(row["state"], "ACTIVE")
            self.assertGreater(row["hops"], 2)
            self.assertEqual(row["path"][-2], "R3")
