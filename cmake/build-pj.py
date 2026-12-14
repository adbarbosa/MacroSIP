#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Compilação nativa sem rede, a partir de um checkout verificado."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess

from pj_revision import COMMIT, ROOT, TAG, verify_checkout

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--source", type=Path, default=ROOT / ".build/pjproject")
parser.add_argument("--prefix", type=Path, default=ROOT / ".build/pj-install")
parser.add_argument("--build", type=Path, default=ROOT / ".build/pj-build")
parser.add_argument("--alsa-prefix", type=Path, help="Prefixo de desenvolvimento ALSA alternativo em Linux.")
args = parser.parse_args()
source, prefix, build = (p.resolve() for p in (args.source, args.prefix, args.build))
verify_checkout(source)
if platform.machine().lower() not in ("x86_64", "amd64"):
    raise SystemExit("A PoC suporta compilação nativa x86_64.")
system = platform.system()
backend = {"Linux": "ALSA", "Windows": "WMME"}.get(system)
if not backend:
    raise SystemExit("A PoC suporta Linux e Windows.")
if build == source or prefix == source or source in build.parents or source in prefix.parents:
    raise SystemExit("O build e a instalação devem ficar fora do checkout de PJPROJECT.")
profile = ROOT / "cmake/pj-profile.cmake"
configure = ["cmake", "--fresh", "-S", str(source), "-B", str(build), "-C", str(profile),
             f"-DCMAKE_INSTALL_PREFIX={prefix}", f"-DPJMEDIA_WITH_AUDIODEV_{backend}=ON"]
if system == "Windows":
    configure.extend(["-G", "Visual Studio 17 2022", "-A", "x64"])
if args.alsa_prefix:
    configure.append(f"-DCMAKE_PREFIX_PATH={args.alsa_prefix.resolve()}")
subprocess.run(configure, check=True)
cache = (build / "CMakeCache.txt").read_text(encoding="utf-8")
if f"PJMEDIA_WITH_AUDIODEV_{backend}:BOOL=ON" not in cache:
    raise SystemExit(f"O configurador não habilitou {backend}. Verifique a dependência de desenvolvimento.")
subprocess.run(["cmake", "--build", str(build), "--config", "Release", "--parallel",
                os.getenv("CMAKE_BUILD_PARALLEL_LEVEL", str(min(8, os.cpu_count() or 2)))], check=True)
subprocess.run(["cmake", "--install", str(build), "--config", "Release"], check=True)

# O manifesto só abrange os ficheiros efetivamente instalados por este build.
installed = (build / "install_manifest.txt").read_text(encoding="utf-8").splitlines()
files = {}
for value in installed:
    path = Path(value)
    files[path.relative_to(prefix).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
receipt = {"version": TAG, "commit": COMMIT, "system": system, "backend": backend,
           "cmake_profile_sha256": hashlib.sha256(profile.read_bytes()).hexdigest(),
           "files": files}
(prefix / "macrosip-pj.json").write_text(json.dumps(receipt, indent=2), encoding="utf-8")
print(f"PJPROJECT {TAG} ({backend}), instalação comprovada em {prefix}")
