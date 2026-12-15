# SPDX-License-Identifier: GPL-3.0-only
"""Leitura do grafo PipeWire filtrada pelo PID da CLI."""
import json
from pathlib import Path
import subprocess


class SnapshotUnavailable(RuntimeError):
    """O servidor ainda não forneceu uma fotografia completa."""


def process_start(pid):
    # Field 22, after the last ')': comm can itself contain spaces and parentheses.
    stat = Path(f"/proc/{pid}/stat").read_text()
    return int(stat[stat.rindex(")") + 2:].split()[19])


def required_field(record, name, expected_type):
    value = record.get(name)
    if value is None:
        raise SnapshotUnavailable(f"fotografia PipeWire sem o campo {name}")
    if type(value) is not expected_type:
        raise ValueError(f"Tipo incompatível no campo PipeWire {name}.")
    return value


def graph(pid, objects):
    props_by_id = {}
    for obj in objects:
        if obj["type"].endswith((":Client", ":Node")):
            info = required_field(obj, "info", dict)
            props_by_id[obj["id"]] = required_field(info, "props", dict)
    client_ids = {str(o["id"]) for o in objects if o["type"].endswith(":Client")
                  and str(props_by_id[o["id"]].get("pipewire.sec.pid")) == str(pid)}
    nodes = []
    for obj in objects:
        if not obj["type"].endswith(":Node"):
            continue
        props = props_by_id[obj["id"]]
        if (str(props.get("application.process.id")) == str(pid)
                or str(props.get("client.id")) in client_ids):
            nodes.append({"id": obj["id"], "classe": props.get("media.class"),
                          "estado": obj["info"].get("state")})

    ids = {n["id"] for n in nodes}
    links = []
    for obj in objects:
        if not obj["type"].endswith(":Link"):
            continue
        info = required_field(obj, "info", dict)
        source = required_field(info, "output-node-id", int)
        sink = required_field(info, "input-node-id", int)
        # Os identificadores de nós excluem o Core (0) e o SPA_ID_INVALID (UINT32_MAX).
        if not (0 < source < 0xffffffff and 0 < sink < 0xffffffff):
            raise SnapshotUnavailable("fotografia PipeWire com ligação sem os dois nós")
        if source in ids or sink in ids:
            links.append({"id": obj["id"], "origem": source, "destino": sink,
                          "estado": info.get("state")})
    return nodes, links


def read_snapshot(pid, timeout):
    start = process_start(pid)
    try:
        dump = subprocess.run(["pw-dump"], capture_output=True, check=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise SnapshotUnavailable("pw-dump excedeu o tempo da amostra") from None
    except subprocess.CalledProcessError as exc:
        raise SnapshotUnavailable(f"pw-dump terminou com código {exc.returncode}") from None

    try:
        objects = json.loads(dump.stdout)
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise SnapshotUnavailable("pw-dump devolveu JSON incompleto ou inválido") from None
    if not isinstance(objects, list):
        raise ValueError("Formato de grafo PipeWire inesperado.")
    try:
        # A consulta é global. Um grafo vazio ou sem o Core não prova que o PID está inativo.
        if not any(obj["type"] == "PipeWire:Interface:Core" for obj in objects):
            raise SnapshotUnavailable("fotografia PipeWire sem o Core")
        nodes, links = graph(pid, objects)
    except (KeyError, AttributeError, TypeError):
        raise ValueError("Estrutura de objetos PipeWire inválida.") from None
    if process_start(pid) != start:
        raise RuntimeError("O PID foi reutilizado durante a observação.")
    return start, nodes, links
