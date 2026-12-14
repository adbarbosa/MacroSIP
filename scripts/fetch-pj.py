#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Obtenção explícita do PJPROJECT. Nunca é chamado por Cargo."""
import argparse
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "cmake"))
from pj_revision import COMMIT, REMOTE, ROOT, TAG, verify_checkout

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--source", type=Path, default=ROOT / ".build/pjproject")
args = parser.parse_args()
source = args.source.resolve()
if not source.exists():
    source.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "clone", "--depth", "1", "--branch", TAG, REMOTE, str(source)], check=True)
verify_checkout(source)
print(f"PJPROJECT {TAG}, tag e HEAD verificados: {COMMIT}")
