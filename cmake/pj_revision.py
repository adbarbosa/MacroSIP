# SPDX-License-Identifier: GPL-3.0-only
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
REMOTE = "https://github.com/pjsip/pjproject.git"
TAG = "2.18"
COMMIT = "bd4a7189d83d94237b6f42f3b8274664dbe6ff94"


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
