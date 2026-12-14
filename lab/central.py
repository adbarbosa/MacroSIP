#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Central Asterisk de ensaio. A configuração e o estado duram uma sessão."""

import argparse
import getpass
import hashlib
import ipaddress
import os
from pathlib import Path
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
EXTENSIONS = ("7101", "7102")
REALM = "macrosip-lab"
MODULES = """
res_timing_timerfd res_sorcery_config res_sorcery_memory res_sorcery_astdb
res_pjproject res_pjsip res_pjsip_authenticator_digest res_pjsip_registrar
res_pjsip_endpoint_identifier_user res_pjsip_session res_pjsip_sdp_rtp res_pjsip_pubsub res_pjsip_caller_id
res_rtp_asterisk chan_pjsip codec_alaw codec_ulaw codec_a_mu bridge_simple
pbx_config app_dial
""".split()


def lab_address(value):
    ip = ipaddress.IPv4Address(value)
    ranges = ("127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
    if not any(ip in ipaddress.IPv4Network(net) for net in ranges):
        raise ValueError("É necessário um endereço de loopback ou RFC 1918.")
    return str(ip)


class Central:
    def __init__(self, path, bind="127.0.0.1", port=15060, passwords=None):
        self.path = Path(path).resolve()
        self.bind = lab_address(bind)
        if not 1024 <= port <= 65535:
            raise ValueError("Use uma porta UDP entre 1024 e 65535.")
        self.port = port
        self.passwords = passwords or {ext: secrets.token_urlsafe(27) for ext in EXTENSIONS}
        self.process = None
        self.env = os.environ.copy()
        local = ROOT / ".build/asterisk/root"
        executable = os.getenv("MACROSIP_ASTERISK") or shutil.which("asterisk")
        self.binary = Path(executable) if executable else local / "usr/sbin/asterisk"
        if not self.binary.is_file():
            raise ValueError("Indique o executável Asterisk 20 em MACROSIP_ASTERISK.")
        self.binary = self.binary.resolve()
        prefix = self.binary.parents[1]
        self.data = prefix / "share/asterisk"
        modules = os.getenv("MACROSIP_AST_MODULES")
        candidates = sorted(prefix.glob("lib*/**/asterisk/modules"))
        self.modules = Path(modules).resolve() if modules else next(iter(candidates), None)
        if self.modules is None or not (self.modules / "chan_pjsip.so").is_file():
            raise ValueError("Indique os módulos da instalação em MACROSIP_AST_MODULES.")
        if prefix == (local / "usr").resolve():
            self.env["LD_LIBRARY_PATH"] = os.pathsep.join(
                filter(None, (str(self.modules.parents[1]), self.env.get("LD_LIBRARY_PATH")))
            )
        self.config = self.path / "etc/asterisk.conf"

    def write(self, name, content):
        (self.path / "etc" / name).write_text(content.strip() + "\n")

    def pjsip(self, codec="alaw,ulaw"):
        lines = [f"""
[global]
type=global
default_realm={REALM}
endpoint_identifier_order=username
[udp-lab]
type=transport
protocol=udp
bind={self.bind}:{self.port}
"""]
        for ext in EXTENSIONS:
            digest = hashlib.md5(f"{ext}:{REALM}:{self.passwords[ext]}".encode(),
                                 usedforsecurity=False).hexdigest()
            lines.append(f"""
[{ext}]
type=endpoint
transport=udp-lab
context=lab
disallow=all
allow={codec if ext == '7101' else 'alaw,ulaw'}
direct_media=no
force_rport=yes
rewrite_contact=yes
rtp_symmetric=yes
media_address={self.bind}
bind_rtp_to_media_address=yes
ice_support=no
allow_transfer=no
allow_subscribe=no
auth=auth-{ext}
aors={ext}
callerid={ext} <{ext}>
[auth-{ext}]
type=auth
auth_type=md5
username={ext}
realm={REALM}
md5_cred={digest}
[{ext}]
type=aor
max_contacts=1
remove_existing=yes
minimum_expiration=60
default_expiration=120
""")
        self.write("pjsip.conf", "".join(lines))

    def configure(self):
        for name in ("etc", "cache", "var", "spool", "run", "log"):
            (self.path / name).mkdir(mode=0o700)
        self.write("asterisk.conf", f"""
[directories]
astetcdir => {self.path}/etc
astmoddir => {self.modules}
astcachedir => {self.path}/cache
astvarlibdir => {self.path}/var
astdbdir => {self.path}/var
astkeydir => {self.path}/var
astdatadir => {self.data}
astagidir => {self.path}/var
astspooldir => {self.path}/spool
astrundir => {self.path}/run
astlogdir => {self.path}/log
astsbindir => {self.binary.parent}
[options]
nocolor=yes
disable_log_stderr=yes
""")
        self.write("modules.conf", "[modules]\nautoload=no\n" +
                   "\n".join(f"load={module}.so" for module in MODULES))
        self.write("logger.conf", "[general]\n[logfiles]\nconsole => error,warning")
        self.write("manager.conf", "[general]\nenabled=no")
        self.write("http.conf", "[general]\nenabled=no")
        self.write("rtp.conf", "[general]\nrtpstart=24000\nrtpend=24100\nicesupport=no")
        self.write("sorcery.conf", "[res_pjsip]")
        self.write("pjproject.conf", "[startup]\ntype=startup\nlog_level=0")
        self.write("extensions.conf", """
[general]
static=yes
writeprotect=yes
[lab]
exten => 7101,1,Wait(0.35)
 same => n,Dial(PJSIP/7101,15)
 same => n,Hangup(${HANGUPCAUSE})
exten => 7102,1,Wait(0.35)
 same => n,Dial(PJSIP/7102,15)
 same => n,Hangup(${HANGUPCAUSE})
""")
        self.pjsip()

    def control(self, command):
        p = subprocess.run([self.binary, "-C", self.config, "-rx", command], env=self.env,
                           capture_output=True, text=True, timeout=5)
        return p.stdout if p.returncode == 0 else ""

    def __enter__(self):
        self.configure()
        self.process = subprocess.Popen([self.binary, "-C", self.config, "-f", "-m"],
                                        env=self.env, stdout=subprocess.DEVNULL,
                                        stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
        try:
            for _ in range(60):
                if self.process.poll() is not None:
                    break
                if ("Running" in self.control("module show like chan_pjsip.so") and
                        "7102" in self.control("pjsip show endpoints") and
                        "udp-lab" in self.control("pjsip show transports") and
                        "7101" in self.control("dialplan show lab")):
                    return self
                time.sleep(0.1)
            raise RuntimeError("Não foi possível iniciar os módulos, transportes e dialplan locais.")
        except BaseException:
            self.stop()
            raise

    def stop(self):
        if self.process and self.process.poll() is None:
            self.control("core stop now")
            try:
                self.process.wait(4)
            except subprocess.TimeoutExpired:
                self.process.terminate()
                try:
                    self.process.wait(3)
                except subprocess.TimeoutExpired:
                    self.process.kill()
                    self.process.wait()

    def __exit__(self, *_):
        self.stop()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bind", default="127.0.0.1", type=lab_address)
    parser.add_argument("--port", default=15060, type=int)
    parser.add_argument("--check", action="store_true", help="Validar arranque e módulos, e sair.")
    args = parser.parse_args()
    passwords = None
    if not args.check:
        if not sys.stdin.isatty():
            parser.error("Use um terminal para introduzir os segredos locais.")
        passwords = {ext: getpass.getpass(f"Segredo efémero da extensão {ext}: ") for ext in EXTENSIONS}
        if any(len(pw) < 12 for pw in passwords.values()) or len(set(passwords.values())) != 2:
            parser.error("Use dois segredos distintos com pelo menos 12 caracteres.")
    os.umask(0o077)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    with tempfile.TemporaryDirectory(prefix="ms-ast-") as directory:
        with Central(directory, args.bind, args.port, passwords) as pbx:
            print(f"Asterisk de laboratório ativo em {pbx.bind}:{pbx.port} UDP; extensões 7101 e 7102.", flush=True)
            if args.check:
                return
            print("Ctrl+C para parar e remover a configuração local.", flush=True)
            pbx.process.wait()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
    except (ValueError, RuntimeError, OSError) as exc:
        sys.exit(str(exc))
