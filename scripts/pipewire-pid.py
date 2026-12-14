#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Fotografia dos nós e ligações de um processo no servidor PipeWire corrente."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lab"))
from pipewire_graph import read_snapshot


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pid", type=int, help="PID apresentado no arranque da CLI")
    parser.add_argument("--output", type=Path, help="guardar fotografia JSON filtrada")
    args = parser.parse_args()
    if args.pid <= 0:
        parser.error("PID inválido")
    try:
        start, nodes, links = read_snapshot(args.pid, timeout=5)
    except (OSError, ValueError, RuntimeError) as err:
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
