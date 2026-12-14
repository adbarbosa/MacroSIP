# SPDX-License-Identifier: GPL-3.0-only
import hashlib
import json
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
REMOTE = "https://github.com/pjsip/pjproject.git"
TAG = "2.18"
COMMIT = "bd4a7189d83d94237b6f42f3b8274664dbe6ff94"


def source_hashes(directory):
    files = {}
    for path in sorted(directory.rglob("*")):
        if path.is_symlink():
            raise SystemExit("Ligação simbólica inesperada no kit de fontes.")
        if path.is_file():
            files[path.relative_to(directory).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    return files


def verify_source_kit(source):
    manifest = json.loads((ROOT / "pjproject-sha256.json").read_text(encoding="utf-8"))
    if manifest["commit"] != COMMIT or not manifest["files"] or manifest["files"] != source_hashes(source):
        raise SystemExit("O conteúdo de PJPROJECT difere do manifesto do kit de fontes.")


def git(source, *args):
    return subprocess.check_output(["git", "-C", str(source), *args], text=True).strip()


def verify_checkout(source):
    if git(source, "remote", "get-url", "origin") != REMOTE:
        raise SystemExit("A origem do checkout PJPROJECT difere do repositório oficial.")
    if any(git(source, "rev-parse", rev) != COMMIT for rev in ("HEAD", f"refs/tags/{TAG}^{{commit}}")):
        raise SystemExit("A revisão local ou o alvo da tag 2.18 difere da revisão fixada.")
    status = git(source, "status", "--porcelain", "--untracked-files=all", "--ignored")
    # PJ 2.18's CMake creates this empty site header on first configure.
    # A nonempty header would override the selected features.
    header = source / "pjlib/include/pj/config_site.h"
    if status == "!! pjlib/include/pj/config_site.h" and not header.is_symlink() and header.read_bytes() == b"":
        return
    if status:
        raise SystemExit("A árvore PJPROJECT tem alterações ou ficheiros adicionais. Use um checkout limpo.")
