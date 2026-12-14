#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Monta os pacotes da plataforma nativa e testa a CLI extraída."""
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "cmake"))
from pj_revision import COMMIT, REMOTE, ROOT, TAG, git, source_hashes, verify_checkout

PJ = ROOT / ".build/pjproject"
PROJECT_FILES = [
    "Cargo.lock", "Cargo.toml", "LICENSE", "THIRD_PARTY_NOTICES.md", "crates", "cmake",
    "scripts/build-linux.sh", "scripts/build-windows.ps1", "scripts/fetch-linux.sh",
    "scripts/fetch-windows.ps1", "scripts/fetch-pj.py",
]
# CMake reads each library's configuration (including pjsip-apps with apps OFF).
# The fixed profile links only the bundled Resample provider.
PJ_FILES = [
    "COPYING", "CMakeLists.txt", "version.mak", "libpjproject.pc.in", "cmake",
    "third_party/CMakeLists.txt", "third_party/resample", "third_party/build/resample/config.h",
    # PJ includes these headers before the conditional that disables the iLBC codec.
    "third_party/ilbc/iLBC_define.h", "third_party/ilbc/iLBC_decode.h", "third_party/ilbc/iLBC_encode.h",
    "pjsip-apps/CMakeLists.txt",
    "pjlib/src/pj", "pjlib-util/src/pjlib-util", "pjnath/src/pjnath",
    "pjnath/src/pjturn-client", "pjnath/src/pjturn-srv",
    "pjmedia/src/pjmedia", "pjmedia/src/pjmedia-codec", "pjmedia/src/pjmedia-audiodev",
    "pjmedia/src/pjmedia-videodev", "pjsip/src/pjsip", "pjsip/src/pjsip-simple",
    "pjsip/src/pjsip-ua", "pjsip/src/pjsua-lib",
]
for component in ("pjlib", "pjlib-util", "pjnath", "pjmedia", "pjsip"):
    PJ_FILES.extend([f"{component}/include", f"{component}/CMakeLists.txt"])


def output(*args, **kwargs):
    return subprocess.check_output(args, text=True, errors="replace", **kwargs).strip()


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def export_sources(repo, revision, paths, destination, temporary):
    archive = temporary / "export.tar"
    subprocess.run(["git", "-C", repo, "archive", "-o", archive, revision, "--", *paths], check=True)
    with tarfile.open(archive) as source:
        for entry in source:
            if not (entry.isfile() or entry.isdir()):
                raise ValueError(f"Entrada inesperada no arquivo Git: {entry.name}")
        source.extractall(destination, filter="data")


def runtime_environment(directory):
    if os.name == "nt":
        windir = Path(os.environ["SystemRoot"])
        return {
            "SystemRoot": str(windir), "WINDIR": str(windir),
            "PATH": os.pathsep.join(map(str, (windir / "System32", windir))),
            "TEMP": str(directory), "TMP": str(directory),
        }
    # O smoke test é determinístico em máquinas sem dispositivos ou sessão de áudio.
    return {"PATH": os.defpath, "HOME": str(directory), "LC_ALL": "C", "ALSA_CONFIG_PATH": os.devnull}


def dependencies(path, library):
    if os.name == "nt":
        lines = output("dumpbin.exe", "/nologo", "/dependents", path).splitlines()
        names = [s.strip() for s in lines if re.fullmatch(r"\s*[\w.\-]+\.dll\s*", s, re.I)]
        if not names or (path != library and library.name.lower() not in map(str.lower, names)):
            raise ValueError(f"Imports inesperados em {path.name}.")
        return names
    lines = output("ldd", path, env=runtime_environment(path.parent), cwd=path.parent).splitlines()
    if any("not found" in line for line in lines):
        raise ValueError(f"Dependência em falta em {path.name}.")
    if path != library and not any(line.strip().startswith(f"{library.name} => {library} (") for line in lines):
        raise ValueError("O loader não selecionou o adaptador ao lado da CLI.")
    # Keep SONAMEs, omit load addresses and host paths.
    return [Path(line.split()[0]).name for line in lines if line.strip()]


def tool_versions():
    rust = output("rustc", "-vV")
    rust_commit = re.search(r"^commit-hash: ([0-9a-f]{40})$", rust, re.M)[1]
    result = {
        "os": f"{platform.system()} {platform.release()} {platform.version()}",
        "rustc": rust, "rust_library_source": f"https://github.com/rust-lang/rust/tree/{rust_commit}/library",
        "cargo": output("cargo", "-V"), "python": platform.python_version(),
        "cmake": output("cmake", "--version").splitlines()[0], "git": output("git", "--version"),
    }
    if os.name == "nt":
        result.update(msvc=os.environ["VCToolsVersion"], windows_sdk=os.environ["WindowsSDKVersion"].strip("\\"))
    else:
        result.update(distribution=platform.freedesktop_os_release()["PRETTY_NAME"],
                      cc=output("cc", "--version").splitlines()[0], cxx=output("c++", "--version").splitlines()[0])
        if shutil.which("dpkg-query"):
            packages = output("dpkg-query", "-W", "-f=${db:Status-Abbrev} ${binary:Package} ${Version}\n",
                              "libasound2*", "libc6", "libgcc-s1", "build-essential").splitlines()
            result["packages"] = [s[4:].strip() for s in packages if s.startswith("ii ")]
    return result


def cache_options():
    # Keep effective feature/platform values. Raw caches contain machine-specific paths.
    options = {}
    keep = {
        "BUILD_SHARED_LIBS", "BUILD_TESTING", "CMAKE_BUILD_TYPE", "CMAKE_CONFIGURATION_TYPES",
        "CMAKE_GENERATOR", "CMAKE_GENERATOR_PLATFORM", "CMAKE_POSITION_INDEPENDENT_CODE",
        "CMAKE_MSVC_RUNTIME_LIBRARY", "CMAKE_VS_WINDOWS_TARGET_PLATFORM_VERSION",
    }
    for line in (ROOT / ".build/pj-build/CMakeCache.txt").read_text(encoding="utf-8").splitlines():
        match = re.fullmatch(r"(\w+):(BOOL|STRING|INTERNAL)=(.*)", line)
        if match and (match[1] in keep or match[1].startswith(("PJ_", "PJLIB_", "PJMEDIA_", "PJNATH_", "PJSIP_"))):
            if "/" not in match[3] and "\\" not in match[3]:
                options[match[1]] = match[3]
    return options


def add_notices(directory):
    for name in ("COPYING", "third_party/resample/COPYING", "third_party/resample/README.resample"):
        dest = directory / "notices/PJPROJECT" / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(PJ / name, dest)
    rust_docs = Path(output("rustc", "--print", "sysroot")) / "share/doc/rust"
    rust_dest = directory / "notices/Rust"
    rust_dest.mkdir()
    shutil.copyfile(rust_docs / "COPYRIGHT-library.html", rust_dest / "COPYRIGHT-library.html")
    texts = sorted((rust_docs / "licenses").glob("*.txt"))
    if not {"Apache-2.0.txt", "MIT.txt"} <= {p.name for p in texts}:
        raise ValueError("Faltam textos de licença na instalação de rustc.")
    (rust_dest / "licenses").mkdir()
    for path in texts:
        shutil.copyfile(path, rust_dest / "licenses" / path.name)


def archive_directory(directory, archive):
    files = sorted(p for p in directory.rglob("*") if p.is_file())
    if archive.suffix == ".zip":
        with zipfile.ZipFile(archive, "x", zipfile.ZIP_DEFLATED) as package:
            for path in files:
                package.write(path, path.relative_to(directory))
        return
    with tarfile.open(archive, "x:gz") as package:
        for path in files:
            entry = package.gettarinfo(str(path), path.relative_to(directory).as_posix())
            entry.uid = entry.gid = 0
            entry.uname = entry.gname = ""
            with path.open("rb") as stream:
                package.addfile(entry, stream)


def rebuild_source_archive(archive, directory, cli):
    with tarfile.open(archive) as packed:
        packed.extractall(directory, filter="data")
    env = os.environ.copy()
    for key in ("MACROSIP_PJ_PREFIX", "CMAKE_PREFIX_PATH", "RUSTC_WRAPPER", "RUSTC_WORKSPACE_WRAPPER"):
        env.pop(key, None)
    env.update(CARGO_HOME=str(directory / ".cargo-home"), CARGO_TARGET_DIR=str(directory / "target"),
               CARGO_NET_OFFLINE="true")
    build = [sys.executable, "cmake/build-pj.py", "--source-kit"]
    if os.name != "nt" and env.get("MACROSIP_ALSA_PREFIX"):
        build += ["--alsa-prefix", str(Path(env["MACROSIP_ALSA_PREFIX"]).resolve())]
    for command in (build, ["cargo", "build", "--locked", "--offline", "--release", "-p", "macrosip-cli"]):
        subprocess.run(command, cwd=directory, env=env, check=True)
    release = directory / "target/release"
    subprocess.run([release / cli, "--version"], cwd=release, env=runtime_environment(release),
                   timeout=30, check=True)


def package(temporary, sha, system):
    binary = temporary / "binary"
    source = temporary / "source"
    binary.mkdir()
    export_sources(ROOT, sha, PROJECT_FILES, source, temporary)
    export_sources(PJ, COMMIT, PJ_FILES, source / "pjproject", temporary)
    # This is the one generated file accepted by verify_checkout after configuration.
    header = Path("pjlib/include/pj/config_site.h")
    if (PJ / header).read_bytes() != b"":
        raise ValueError("Cabeçalho local de PJPROJECT inesperado.")
    (source / "pjproject" / header).touch()
    write_json(source / "pjproject-sha256.json", {"commit": COMMIT, "files": source_hashes(source / "pjproject")})
    for name in ("LICENSE", "THIRD_PARTY_NOTICES.md"):
        shutil.copyfile(source / name, binary / name)
    for directory in (source, binary):
        shutil.copyfile(ROOT / "scripts/ci/PACKAGE.md", directory / "PACKAGE.md")
    evidence = source / "evidence"
    evidence.mkdir()
    receipt = ROOT / ".build/pj-install/macrosip-pj.json"
    provenance = json.loads(receipt.read_text(encoding="utf-8"))
    if (provenance["system"].lower(), provenance["commit"], provenance.get("source", "git")) != (system, COMMIT, "git"):
        raise ValueError("A instalação não pertence ao build Git da plataforma.")
    deps_file, = receipt.parent.rglob("PjDeps.cmake")
    if 'set(_pj_bundled_deps "Resample")' not in deps_file.read_text(encoding="utf-8").splitlines():
        raise ValueError("Rever as fontes e licenças das bibliotecas agora incorporadas em PJ.")
    metadata = json.loads(output("cargo", "metadata", "--locked", "--offline", "--format-version", "1", cwd=source))
    for crate in metadata["packages"]:
        if crate["source"] or not Path(crate["manifest_path"]).resolve().is_relative_to(source):
            raise ValueError(f"O kit de fontes ainda não cobre a dependência Rust {crate['name']}.")
    shutil.copyfile(receipt, evidence / receipt.name)
    write_json(evidence / "pj-cmake-cache.json", cache_options())
    add_notices(binary)
    if system == "windows":
        cli, library = "macrosip-cli.exe", "macrosip_native.dll"
        suffix = ".zip"
    else:
        cli, library = "macrosip-cli", "libmacrosip_native.so"
        suffix = ".tar.gz"
    for name in (cli, library):
        shutil.copy2(ROOT / "target/release" / name, binary / name)
    imported = {name: dependencies(binary / name, binary / library) for name in (cli, library)}
    tag = f"{system}-x86_64-{sha}"
    manifest = {
        "macrosip": sha, "platform": f"{system}-x86_64",
        "version": output(binary / cli, "--version", env=runtime_environment(binary), cwd=binary, timeout=30),
        "pjproject": {"origin": REMOTE, "tag": TAG, "commit": COMMIT, "backend": provenance["backend"]},
        "tools": tool_versions(), "dependencies": imported, "binary_files_sha256": source_hashes(binary),
        "source_package": f"macrosip-sources-{tag}.tar.gz",
    }
    for directory in (source, binary):
        write_json(directory / "MANIFEST.json", manifest)
    sources = temporary / manifest["source_package"]
    artifact = temporary / f"macrosip-{tag}{suffix}"
    archive_directory(source, sources)
    rebuild_source_archive(sources, temporary / "src", cli)
    archive_directory(binary, artifact)
    extracted = temporary / "extracted"
    if system == "windows":
        with zipfile.ZipFile(artifact) as packed:
            packed.extractall(extracted)
    else:
        with tarfile.open(artifact) as packed:
            packed.extractall(extracted, filter="data")
    for name, digest in manifest["binary_files_sha256"].items():
        if hashlib.sha256((extracted / name).read_bytes()).hexdigest() != digest:
            raise ValueError(f"SHA-256 inesperado após extração de {name}")
    dependencies(extracted / cli, extracted / library)
    for command in ("--version", "doctor"):
        # O diagnóstico pode listar identificadores locais de dispositivos e endereços.
        subprocess.run([extracted / cli, command], cwd=extracted, env=runtime_environment(extracted),
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30, check=True)
        print(f"Pacote extraído: {cli} {command} OK")
    destination = ROOT / ".build/packages"
    destination.mkdir(parents=True, exist_ok=True)
    for item in (sources, artifact):
        digest = hashlib.sha256(item.read_bytes()).hexdigest()
        shutil.copyfile(item, destination / item.name)
        summary = f"`{item.name}` · SHA-256 `{digest}`"
        print(summary)
        if "GITHUB_STEP_SUMMARY" in os.environ:
            with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as file:
                file.write(f"- {summary}\n")


if __name__ == "__main__":
    system = platform.system().lower()
    if system not in ("windows", "linux") or platform.machine().lower() not in ("amd64", "x86_64"):
        sys.exit("Plataforma nativa não suportada.")
    sha = git(ROOT, "rev-parse", "HEAD")
    if os.getenv("GITHUB_SHA", sha) != sha:
        sys.exit("O checkout difere da revisão do evento GitHub.")
    subprocess.run(["git", "-C", ROOT, "diff", "--quiet", "HEAD", "--", *PROJECT_FILES,
                    "scripts/ci/package.py", "scripts/ci/PACKAGE.md"], check=True)
    verify_checkout(PJ)
    with tempfile.TemporaryDirectory(dir=os.getenv("RUNNER_TEMP"), prefix="ms-") as temp:
        package(Path(temp).resolve(), sha, system)
