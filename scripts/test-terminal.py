#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Verifica o eco e o fecho da CLI num pseudoterminal Linux, sem registo SIP."""
import argparse
import os
from pathlib import Path
import pty
import secrets
import select
import signal
import subprocess
import termios
import time

ROOT = Path(__file__).resolve().parents[1]

def wait_text(fd, expected, transcript):
    start = len(transcript)
    until = time.monotonic() + 8
    while expected not in transcript[start:]:
        if not select.select([fd], [], [], max(0, until - time.monotonic()))[0]:
            raise RuntimeError('A CLI não alcançou o estado de terminal esperado.')
        transcript.extend(os.read(fd, 4096))

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cli', type=Path, default=ROOT / 'target/release/macrosip-cli')
    args = parser.parse_args()
    transcript = bytearray()
    secret = secrets.token_urlsafe(27).encode()
    master, slave = pty.openpty()
    try:
        initial = termios.tcgetattr(slave)
        with subprocess.Popen([args.cli.resolve()], stdin=slave, stdout=slave,
                              stderr=slave) as proc:
            try:
                wait_text(master, b'PID=', transcript)
                for attempt in range(2):
                    os.write(master, b'account 7101 127.0.0.1:15060\n')
                    wait_text(master, b'(oculta)', transcript)
                    if termios.tcgetattr(slave)[3] & (termios.ECHO | termios.ECHONL):
                        raise RuntimeError('O terminal ainda tem eco durante o pedido de segredo.')
                    if attempt == 0:
                        os.write(master, secret + b'\n')
                        wait_text(master, b'preparada', transcript)
                        if (secret in transcript or secret in Path(f'/proc/{proc.pid}/cmdline').read_bytes()
                                or termios.tcgetattr(slave)[3] != initial[3]):
                            raise RuntimeError('Falhou a proteção do segredo ou o restauro do terminal.')
                proc.send_signal(signal.SIGINT)
                wait_text(master, b'Motor encerrado.', transcript)
                if proc.wait(timeout=6) != 0 or secret in transcript or termios.tcgetattr(slave)[3] != initial[3]:
                    raise RuntimeError('Falha ao sair enquanto o leitor espera um segredo.')
            finally:
                if proc.poll() is None:
                    proc.kill()
    finally:
        os.close(slave)
        os.close(master)
    print('PTY: eco oculto, segredo ausente da saída e dos argumentos, restauro após leitura e Ctrl+C: passou.')

if __name__ == '__main__':
    main()
