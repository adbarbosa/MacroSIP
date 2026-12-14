#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Compila a CLI e instala o adaptador ao lado do executável de Release."""
import argparse
import filecmp
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true", help="Executar Cargo sem acesso à rede.")
    args = parser.parse_args()
    command = ["cargo", "build", "--release", "--locked", "-p", "macrosip-cli",
               "--message-format=json-render-diagnostics"]
    if args.offline:
        command.append("--offline")
    # Cargo reports both paths even for a fresh (already built) target. Build
    # intermediates and final executables can be in separate directory trees.
    messages = subprocess.check_output(command, cwd=ROOT)
    cli = adapter = None
    name = "macrosip_native.dll" if os.name == "nt" else "libmacrosip_native.so"
    for line in messages.splitlines():
        event = json.loads(line)
        if event["reason"] == "build-script-executed" and "dylib=macrosip_native" in event["linked_libs"]:
            adapter = Path(event["out_dir"]) / "stage" / "lib" / name
        if (event["reason"] == "compiler-artifact" and event["target"]["name"] == "macrosip-cli"
                and event["target"]["kind"] == ["bin"] and event["executable"]):
            cli = Path(event["executable"])
    if not cli or not cli.is_file() or not adapter or not adapter.is_file():
        raise SystemExit("O build Cargo não produziu a CLI e o adaptador esperados.")
    destination = cli.with_name(name)
    if not destination.exists() or not filecmp.cmp(adapter, destination, shallow=False):
        # Replace atomically. An unchanged DLL may already be mapped by a CLI.
        with tempfile.TemporaryDirectory(dir=cli.parent) as temp:
            staged = Path(temp) / name
            shutil.copy2(adapter, staged)
            staged.replace(destination)
    print(f"CLI e adaptador instalados em {cli.parent}")


if __name__ == "__main__":
    main()
