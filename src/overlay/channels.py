"""Deterministic per-server namespaces for TCP/UDP ports on shared CORE routers."""


def channel_ports(config, server_id):
    servers = sorted(name for name, entry in config["nodes"].items() if entry.get("server"))
    if server_id not in servers:
        raise ValueError("O bootstrapper deve ser um servidor do inventario")
    offset = 10 * servers.index(server_id)
    if 6000 + offset > 65535:
        raise ValueError("Demasiados servidores para o esquema de portas")
    return 5000 + offset, 6000 + offset
