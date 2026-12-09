"""CLI smoke tests without leaving a server running."""

import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from src.cli import run


class MainTests(unittest.TestCase):
    def run_cli(self, *args):
        return subprocess.run(
            [sys.executable, "-m", "src.main", *args],
            cwd=Path(__file__).resolve().parents[1],
            capture_output=True, text=True, timeout=5,
        )

    def test_help(self):
        result = self.run_cli("--help")
        self.assertEqual(result.returncode, 0)
        self.assertIn("--peer", result.stdout)

    def test_invalid_peer(self):
        result = self.run_cli("--peer", "localhost:70000")
        self.assertEqual(result.returncode, 2)
        self.assertIn("65535", result.stderr)

    def test_empty_node_id(self):
        result = self.run_cli("--id", " ")
        self.assertEqual(result.returncode, 2)
        self.assertNotIn("Traceback", result.stderr)

    def test_routed_udp_uses_catalogue_address_while_full_keeps_wildcard_binding(self):
        for host in ("10.0.2.1", "0.0.0.0"):
            with self.subTest(host=host), \
                    patch("src.cli.shutil.which", return_value="ping"), \
                    patch("src.cli.request", return_value=dict(server_id="Server1", catalog=["video1"],
                          tcp_port=5000, udp_port=6000, udp_host=host)), \
                    patch("src.cli.OverlayNode") as node, \
                    patch("src.cli.VideoTransport") as media, \
                    patch("src.cli.BootstrapClient"), \
                    patch("builtins.input", return_value="/quit"), patch("builtins.print"):
                self.assertEqual(run(["10.0.4.20", "--id", "R3"]), 0)
                self.assertEqual(media.call_args.args, (node.return_value, host, 6000))
