#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Fotografia dos nós e ligações de um processo no servidor PipeWire corrente."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
import sys


def process_start(pid):
    # Field 22, after the last ')': comm can itself contain spaces and parentheses.
    stat = Path(f"/proc/{pid}/stat").read_text()
    return int(stat[stat.rindex(")") + 2:].split()[19])


def graph(pid, objects):
    props_by_id = {o["id"]: o.get("info", {}).get("props", {}) for o in objects}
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
        info = obj["info"]
        source, sink = info.get("output-node-id"), info.get("input-node-id")
        if source in ids or sink in ids:
            links.append({"id": obj["id"], "origem": source, "destino": sink,
                          "estado": info.get("state")})
    return nodes, links


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pid", type=int, help="PID apresentado no arranque da CLI")
    parser.add_argument("--output", type=Path, help="guardar fotografia JSON filtrada")
    args = parser.parse_args()
    if args.pid <= 0:
        parser.error("PID inválido")
    try:
        start = process_start(args.pid)
        snapshot = subprocess.run(["pw-dump"], capture_output=True, check=True, timeout=5)
        nodes, links = graph(args.pid, json.loads(snapshot.stdout))
        if process_start(args.pid) != start:
            raise RuntimeError("o PID foi reutilizado durante a observação")
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as err:
        print(f"Fotografia indisponível (PID e servidor PipeWire têm de estar ativos): {err}",
              file=sys.stderr)
        return 1
    result = {"utc": datetime.now(timezone.utc).isoformat(), "pid": args.pid,
              "inicio_processo_ticks": start, "nos": nodes, "ligacoes": links}
    report = json.dumps(result, indent=2, ensure_ascii=False)
    if args.output:
        args.output.write_text(report + "\n", encoding="utf-8")
    print(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
