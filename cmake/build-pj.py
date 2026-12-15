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

from pj_revision import COMMIT, ROOT, TAG, verify_checkout, verify_source_kit

parser = argparse.ArgumentParser(description=__doc__)
origin = parser.add_mutually_exclusive_group()
origin.add_argument("--source", type=Path, default=ROOT / ".build/pjproject")
origin.add_argument("--source-kit", action="store_true", help="Usar pjproject/ e o manifesto do kit de fontes extraído.")
parser.add_argument("--prefix", type=Path, default=ROOT / ".build/pj-install")
parser.add_argument("--build", type=Path, default=ROOT / ".build/pj-build")
parser.add_argument("--alsa-prefix", type=Path, help="Prefixo de desenvolvimento ALSA alternativo em Linux.")
args = parser.parse_args()
source = (ROOT / "pjproject" if args.source_kit else args.source).resolve()
prefix, build = args.prefix.resolve(), args.build.resolve()
if args.source_kit:
    verify_source_kit(source)
else:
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
else:
    configure.append(f"-DCMAKE_PROJECT_TOP_LEVEL_INCLUDES={ROOT / 'cmake/pj-alsa.cmake'}")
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
           "source": "source-kit" if args.source_kit else "git",
           "cmake_profile_sha256": hashlib.sha256(profile.read_bytes()).hexdigest(),
           "files": files}
if system == "Linux":
    patch = ROOT / "cmake/pj-alsa-capture.patch"
    receipt["alsa_capture_patch_sha256"] = hashlib.sha256(patch.read_bytes()).hexdigest()
(prefix / "macrosip-pj.json").write_text(json.dumps(receipt, indent=2), encoding="utf-8")
print(f"PJPROJECT {TAG} ({backend}), instalação comprovada em {prefix}")
