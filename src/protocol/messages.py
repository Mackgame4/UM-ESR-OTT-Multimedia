"""Validated newline-delimited UTF-8 JSON control messages."""

import json

from src.config import MAX_MESSAGE_BYTES


def encode_message(message_type, node_id, text="HELLO", **fields):
    message = dict(type=message_type, node_id=node_id, text=text, **fields)
    validate_message(message)
    data = (json.dumps(message, ensure_ascii=False) + "\n").encode("utf-8")
    if len(data) > MAX_MESSAGE_BYTES:
        raise ValueError("Mensagem demasiado grande")
    return data


def decode_message(data):
    try:
        message = json.loads(data.decode("utf-8"))
    except (UnicodeError, ValueError) as exc:
        raise ValueError("Mensagem JSON/UTF-8 inválida") from exc
    validate_message(message)
    return message


def _name(value):
    return isinstance(value, str) and bool(value.strip())


def _port(value):
    return type(value) is int and 1 <= value <= 65535


def _version(data):
    if "epoch" in data and (type(data["epoch"]) is not int or data["epoch"] < 0):
        raise ValueError("Versão de rota inválida")
    if "controller_id" in data and not _name(data["controller_id"]):
        raise ValueError("Identificador de controlador inválido")
    if "stream_id" in data and (not _name(data["stream_id"]) or len(data["stream_id"]) > 64):
        raise ValueError("Identificador de stream invalido")


def _route(route):
    required = {"role", "server_id", "parent_id", "children"}
    allowed = required | {"epoch", "controller_id", "stream_id", "neighbour_ids", "origin", "cost", "state"}
    if (not isinstance(route, dict) or not required <= set(route) or not set(route) <= allowed or
            route["role"] not in ("server", "router", "client") or not _name(route["server_id"]) or
            (route["parent_id"] is not None and not _name(route["parent_id"])) or
            not isinstance(route["children"], list) or not all(_name(x) for x in route["children"])):
        raise ValueError("Configuração de encaminhamento inválida")
    _version(route)
    if "neighbour_ids" in route and (not isinstance(route["neighbour_ids"], list) or
                                     not all(_name(x) for x in route["neighbour_ids"])):
        raise ValueError("Lista de vizinhos invalida")
    if route.get("origin") is not None and not _name(route["origin"]):
        raise ValueError("Origem invalida")
    if route.get("cost") is not None and (type(route["cost"]) is not int or route["cost"] < 0):
        raise ValueError("Custo invalido")
    if route.get("state") is not None and route["state"] not in ("ACTIVE", "INACTIVE", "UNREACHABLE"):
        raise ValueError("Estado invalido")


def _media(plan):
    if (not isinstance(plan, dict) or type(plan.get("epoch")) is not int or plan["epoch"] < 0 or
            not _name(plan.get("controller_id")) or not isinstance(plan.get("children"), list) or "parent" not in plan):
        raise ValueError("Plano UDP inválido")
    _version(plan)
    for endpoint in plan["children"] + ([plan["parent"]] if plan["parent"] is not None else []):
        if not isinstance(endpoint, dict) or not _name(endpoint.get("host")) or not _port(endpoint.get("port")):
            raise ValueError("Destino UDP inválido")


def validate_message(message):
    if not isinstance(message, dict):
        raise ValueError("A mensagem deve ser um objeto JSON")
    if message.get("type") not in ("HELLO", "MESSAGE", "REGISTER", "NEIGHBOURS", "LEAVE", "ACK", "ERROR",
                                   "CATALOG", "ROUTE_REQUEST", "ROUTE_WITHDRAW", "ROUTE_PING", "ROUTE_PONG"):
        raise ValueError("Tipo de mensagem desconhecido")
    if not _name(message.get("node_id")) or not isinstance(message.get("text"), str):
        raise ValueError("node_id/text invalidos")
    _version(message)
    for key in ("tcp_port", "udp_port"):
        if message.get(key) is not None and not _port(message[key]):
            raise ValueError("Porta invalida")
    if "catalog" in message:
        catalog = message["catalog"]
        if (not isinstance(catalog, list) or not catalog or
                not all(_name(x) and len(x) <= 64 for x in catalog) or len(set(catalog)) != len(catalog)):
            raise ValueError("Catalogo invalido")
    if message["type"] == "CATALOG" and "server_id" in message:
        if not _name(message["server_id"]) or not _port(message.get("tcp_port")) or not _port(message.get("udp_port")):
            raise ValueError("Contacto de servidor invalido")
    if "delivery" in message:
        if (message["type"] != "MESSAGE" or message["delivery"] not in ("MULTICAST", "UPSTREAM") or
                not _name(message.get("message_id")) or type(message.get("ttl")) is not int or not 0 <= message["ttl"] <= 64):
            raise ValueError("Metadados de encaminhamento inválidos")
    if message["type"] in ("ROUTE_PING", "ROUTE_PONG"):
        if (not _name(message.get("test_id")) or type(message.get("ttl")) is not int or
                not 0 <= message["ttl"] <= 64 or type(message.get("epoch")) is not int or
                not _name(message.get("controller_id"))):
            raise ValueError("Metadados de teste invalidos")
        for field in (("path", "return_path") if message["type"] == "ROUTE_PONG" else ("path",)):
            path = message.get(field)
            if (not isinstance(path, list) or not 1 <= len(path) <= 65 or not all(_name(x) for x in path) or
                    len(set(path)) != len(path)):
                raise ValueError("Percurso de teste inválido")
    if message["type"] == "NEIGHBOURS":
        for key, validator in (("routing", _route), ("media", _media)):
            if key in message:
                validator(message[key])
        for key, validator in (("routes", _route), ("media_routes", _media)):
            if key in message:
                if not isinstance(message[key], list):
                    raise ValueError("Tabela de rotas invalida")
                for item in message[key]:
                    validator(item)
        if "probe_targets" in message:
            targets = message["probe_targets"]
            if not isinstance(targets, list) or any(not isinstance(t, dict) or
                    not all(_name(t.get(k)) for k in ("id", "host")) or
                    ("interface" in t and not _name(t["interface"])) for t in targets):
                raise ValueError("Alvos de monitorização inválidos")
        peers = message.get("neighbours")
        if not isinstance(peers, list) or any(not isinstance(p, dict) or not _name(p.get("node_id")) or
                not _name(p.get("host")) or not _port(p.get("port")) for p in peers):
            raise ValueError("Vizinho inválido")
