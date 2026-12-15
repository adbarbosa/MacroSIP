#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Verificações nativas sem equipamento físico, após o build de Release."""
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET


ROOT = Path(__file__).resolve().parents[2]
WINDOWS = platform.system() == "Windows"


def run(*args, capture=False):
    print("+", *args, flush=True)
    result = subprocess.run(args, cwd=ROOT, stdout=subprocess.PIPE if capture else None)
    if capture:
        sys.stdout.buffer.write(result.stdout)
        sys.stdout.buffer.flush()
    result.check_returncode()
    if capture:
        return result.stdout.decode("utf-8", errors="replace")


def rust_tests():
    run("cargo", "clippy", "--locked", "--workspace", "--all-targets", "--", "-D", "warnings")
    output = run("cargo", "test", "--locked", "--workspace", "--", "--color", "never", capture=True)
    count = sum(map(int, re.findall(r"^test result: ok\. (\d+) passed;", output, re.MULTILINE)))
    if count == 0:
        raise SystemExit("O workspace não executou testes Rust.")
    print(f"Workspace: {count} testes Rust aprovados (referência 0.1.0: 20).")
    if count < 20:
        print("Aviso: a suite executou menos testes do que a referência. Rever a cobertura.")

    for crate, name in (
        ("macrosip-pjsip-sys", "tests::native_partial_init_and_two_lifecycles"),
        ("macrosip-pjsip", "tests::stale_callback_after_native_engine_recreation"),
    ):
        output = run("cargo", "test", "--locked", "-p", crate, "--lib", name,
                     "--", "--ignored", "--exact", "--color", "never", capture=True)
        if not re.search(r"^test result: ok\. 1 passed; 0 failed; 0 ignored;", output, re.MULTILINE):
            raise SystemExit(f"O teste nativo {crate}/{name} não foi executado.")


def c_tests():
    prefix = Path(os.getenv("MACROSIP_PJ_PREFIX", ROOT / ".build/pj-install")).resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="audio-tests-", dir=ROOT / ".build") as build:
        configure = ["cmake", "-S", "crates/macrosip-pjsip-sys/native/tests", "-B", build,
                     f"-DCMAKE_PREFIX_PATH={prefix.as_posix()}", "-DCMAKE_BUILD_TYPE=Release"]
        if WINDOWS:
            configure += ["-G", "Visual Studio 17 2022", "-A", "x64"]
        run(*configure)
        run("cmake", "--build", build, "--config", "Release")
        report = Path(build) / "results.xml"
        run("ctest", "--test-dir", build, "-C", "Release", "--output-on-failure",
            "--no-tests=error", "--output-junit", report)
        suite = ET.parse(report).getroot()
        if int(suite.attrib["skipped"]) or int(suite.attrib["disabled"]):
            raise SystemExit("A execução do CTest omitiu testes.")
        ran = {case.attrib["name"] for case in suite.findall("testcase") if case.attrib["status"] == "run"}
        required = {"audio_policy_and_completions", "account_replacement_and_withdrawal"}
        if not WINDOWS:
            required.add("alsa_capture_release")
        missing = required - ran
        if missing:
            raise SystemExit(f"Testes em falta no resultado CTest: {sorted(missing)}")


def cli_tests():
    target = ROOT / os.getenv("CARGO_TARGET_DIR", "target") / "release"
    cli = target / ("macrosip-cli.exe" if WINDOWS else "macrosip-cli")
    run(cli, "--help")
    run(cli, "--version")
    # O diagnóstico pode enumerar nomes locais de dispositivos e endereços.
    # Registar apenas o perfil confirmado, inclusive quando não há dispositivo.
    doctor = subprocess.check_output([cli, "doctor"], cwd=ROOT)
    backend = "WMME" if WINDOWS else "ALSA"
    for marker in ("PJPROJECT 2.18", f"backend compilado: {backend};",
                   "PCMA/8000/1=250", "PCMU/8000/1=249"):
        if marker.encode() not in doctor:
            raise SystemExit(f"doctor não confirmou {marker}")
    print(f"doctor: PJPROJECT 2.18, {backend}, PCMA e PCMU confirmados.")
    run(cli, "self-test")


if __name__ == "__main__":
    cli_tests()
    rust_tests()
    c_tests()
