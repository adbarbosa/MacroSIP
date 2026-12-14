#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Controlled local SIP peer: inspect a synthetic 440 Hz input in G.711 RTP."""
import argparse
import collections
import json
import math
import os
from pathlib import Path
import queue
import re
import secrets
import select
import socket
import struct
import subprocess
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
IP = '127.0.0.1'

def udp():
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind((IP, 0))
    return sock

def ulaw(value):
    inv = value ^ 255
    sample = (((inv & 15) << 3) + 132) << ((inv >> 4) & 7)
    return 132 - sample if inv & 128 else sample - 132

def has_tone(payload):
    samples = [ulaw(b) for b in payload]
    n = len(samples)
    if n < 80:
        return False
    energy = sum(x*x for x in samples)
    # Normalized quadrature correlation with a 440 Hz reference at 8 kHz.
    if energy < n * 180**2:
        return False
    amp = sum(x * complex(math.cos(i * math.tau * 440 / 8000),
                          math.sin(i * math.tau * 440 / 8000)) for i, x in enumerate(samples))
    return 2 * abs(amp)**2 / (n * energy) > .65

def payload(packet):
    if len(packet) < 12 or packet[0] >> 6 != 2 or (packet[1] & 127) != 0:
        return b''
    offset = 12 + 4 * (packet[0] & 15)
    if packet[0] & 16:
        if len(packet) < offset + 4:
            return b''
        offset += 4 + 4 * int.from_bytes(packet[offset+2:offset+4], 'big')
    end = len(packet) - (packet[-1] if packet[0] & 32 else 0)
    return packet[offset:end]

class Peer:
    def __init__(self, sip, rtp, proc):
        self.sip, self.rtp, self.proc = sip, rtp, proc
        self.uri = f'sip:7102@{IP}:{sip.getsockname()[1]}'
        self.events = []
        self.lines = queue.Queue()
        self.target = self.invite = None
        self.seq = self.timestamp = 0
        self.next_rtp = 0
        self.stats = collections.Counter()
        self.methods = collections.Counter()
        self.stage = 'repouso'

    def stdin(self, command):
        self.proc.stdin.write(command + '\n')
        self.proc.stdin.flush()

    def reply(self, request, code, phrase, body='', extra=()):
        h, addr = request
        headers = [('Via', h['via']), ('From', h['from']),
                   ('To', h['to'] if ';tag=' in h['to'] else h['to'] + ';tag=macrosip-lab'),
                   ('Call-ID', h['call-id']), ('CSeq', h['cseq']), *extra]
        if body:
            headers.append(('Content-Type', 'application/sdp'))
        headers.append(('Content-Length', str(len(body.encode()))))
        result = f'SIP/2.0 {code} {phrase}\r\n'
        result += ''.join(f'{key}: {value}\r\n' for key, value in headers) + '\r\n' + body
        self.sip.sendto(result.encode(), addr)

    def signal(self):
        message, address = self.sip.recvfrom(65535)
        head, _, body = message.decode('ascii', 'replace').partition('\r\n\r\n')
        parts = head.split('\r\n')
        method = parts[0].split()[0]
        if method.startswith('SIP/'):
            return
        h = {k.lower(): v.strip() for k,v in (line.split(':', 1) for line in parts[1:] if ':' in line)}
        request = (h, address)
        self.methods[method] += 1
        if method == 'REGISTER':
            self.reply(request, 200, 'OK', extra=[('Contact', h['contact']),
                                                  ('Expires', h.get('expires', '120'))])
        elif method == 'INVITE':
            port = int(re.search(r'^m=audio (\d+) RTP/AVP .*\b0\b', body, re.M)[1])
            if not re.search(r'^c=IN IP4 127\.0\.0\.1\s*$', body, re.M):
                raise ValueError('SDP da CLI fora do loopback')
            self.target = (IP, port)
            self.invite = request
            self.answer(183)
        elif method == 'CANCEL':
            self.reply(request, 200, 'OK')
            self.reply(self.invite, 487, 'Request Terminated')
            self.target = None
        elif method == 'BYE':
            self.reply(request, 200, 'OK')
            self.target = None
        elif method != 'ACK':
            self.reply(request, 200, 'OK')

    def answer(self, code):
        sdp = ('v=0\r\no=macrosip 1 1 IN IP4 127.0.0.1\r\ns=Laboratorio\r\n'
               f'c=IN IP4 127.0.0.1\r\nt=0 0\r\nm=audio {self.rtp.getsockname()[1]} RTP/AVP 0\r\n'
               'a=rtpmap:0 PCMU/8000\r\na=sendrecv\r\n')
        self.reply(self.invite, code, 'Session Progress' if code == 183 else 'OK',
                   sdp, [('Contact', f'<{self.uri}>')])

    def step(self):
        if self.proc.poll() is not None:
            while not self.lines.empty():
                self.events.append(self.lines.get_nowait())
            reasons = [v for v in self.events if v.startswith(('MacroSIP:', 'Erro:'))]
            raise RuntimeError(f'CLI terminou com {self.proc.returncode}: {reasons[-2:]}')
        ready, _, _ = select.select([self.sip, self.rtp], [], [], .01)
        for fd in ready:
            if fd is self.sip:
                self.signal()
            else:
                data = payload(self.rtp.recvfrom(65535)[0])
                if data:
                    self.stats[self.stage, 'rtp'] += 1
                    if has_tone(data):
                        self.stats[self.stage, 'tom'] += 1
        now = time.monotonic()
        if self.target and now >= self.next_rtp:
            packet = struct.pack('!BBHII', 128, 0, self.seq, self.timestamp, 0x4d53) + bytes([255])*160
            self.rtp.sendto(packet, self.target)
            self.next_rtp = now + .02
            self.seq = (self.seq + 1) % 65536
            self.timestamp = (self.timestamp + 160) % 2**32
        while not self.lines.empty():
            self.events.append(self.lines.get_nowait())

    def wait(self, test, what, seconds=7):
        deadline = time.monotonic() + seconds
        while not test():
            if time.monotonic() > deadline:
                # The CLI is the only printed source. No SIP headers or stdin here.
                raise RuntimeError(what + ' | ' + ' | '.join(self.events[-12:]))
            self.step()

    def event(self, pattern):
        return any(re.search(pattern, line) for line in self.events)

    def delay(self, seconds):
        self.wait(lambda start=time.monotonic(): time.monotonic() >= start+seconds, 'relógio', seconds+1)

def nodes_for(pid):
    snapshot = subprocess.check_output(['python3', str(ROOT/'scripts/pipewire-pid.py'), str(pid)], timeout=8)
    data = json.loads(snapshot)
    return len(data['nos']), len(data['ligacoes'])

def experiment(p, no_capture):
    p.stdin(f'account 7101 {IP}:{p.sip.getsockname()[1]}\n' + secrets.token_urlsafe(24) + '\nregister')
    p.wait(lambda: p.event('registo=Registered'), 'registo')
    if nodes_for(p.proc.pid) != (0,0):
        raise RuntimeError('fluxos ativos antes da chamada')
    for run in ('cancel', 'confirm', 'redial'):
        cancel = run == 'cancel'
        p.stage = '183-' + run
        p.events.clear()
        p.stdin('dial 7102')
        p.wait(lambda: p.event(r'estado=Early .*sip=183') and p.event('reproducao=Connected'),
               '183 e reprodução')
        token = re.search(r'chamada=(\d+:\d+)', next(x for x in p.events if 'reproducao=Connected' in x))[1]
        p.delay(1.0)
        if not p.stats[p.stage,'rtp']:
            raise RuntimeError('janela de observação sem RTP em 183')
        if p.stats[p.stage,'tom'] or p.event('captura=Connected'):
            raise RuntimeError('tom ou ponte de envio antes do atendimento')
        if cancel:
            p.stdin('cancel ' + token)
            p.wait(lambda: p.event('estado=Disconnected') and p.methods['CANCEL'], 'CANCEL após 183')
        else:
            p.stage = 'confirmado-' + run
            prev_ack = p.methods['ACK']
            p.answer(200)
            p.wait(lambda: p.methods['ACK'] > prev_ack and p.event('estado=Confirmed'), '200/ACK')
            if no_capture:
                p.wait(lambda: p.event('microfone indisponível'), 'diagnóstico de captura')
                p.delay(1)
                if p.stats[p.stage,'tom'] or p.event('captura=Connected'):
                    raise RuntimeError('indicação indevida de captura')
            else:
                p.wait(lambda: p.event('captura=Connected') and p.stats[p.stage,'tom'] >= 15, 'tom remoto')
            during = nodes_for(p.proc.pid)
            if min(during) < 1:
                raise RuntimeError('sem nós ou ligações por PID durante a chamada')
            p.stdin('hangup ' + token)
            p.wait(lambda: p.event('estado=Disconnected') and p.methods['BYE'], 'BYE')
            p.delay(2.0)
            p.events.clear()
            p.stdin('devices')
            p.wait(lambda: p.event('som PJ ativo: não'), 'fecho do dispositivo PJ')
            if nodes_for(p.proc.pid) != (0,0):
                raise RuntimeError('fluxos residuais com CLI ainda aberta')
            print(f'PipeWire (nós, ligações) para o PID da CLI: antes=(0, 0) conversa={during} depois=(0, 0)')
    for stage in ('183-cancel', '183-confirm', 'confirmado-confirm', '183-redial', 'confirmado-redial'):
        if stage.startswith('183-') and p.stats[stage,'tom']:
            raise RuntimeError('marcador detetado antes da confirmação ou na tentativa cancelada')
        print(f'{stage} PCMU/8000 pacotes={p.stats[stage,"rtp"]} com_tom_440Hz={p.stats[stage,"tom"]}')
    print('P4: cancelamento, 183/SDP, confirmação e verificação remota passaram.')

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cli', type=Path, default=ROOT/'target/release/macrosip-cli')
    parser.add_argument('--no-capture', action='store_true')
    args = parser.parse_args()
    if os.getenv('MACROSIP_SYNTHETIC_AUDIO') != '1':
        parser.error('execute através de scripts/virtual-audio.py')
    with udp() as sip, udp() as rtp:
        with subprocess.Popen([str(args.cli.resolve())], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, text=True, bufsize=1) as proc:
            try:
                p = Peer(sip, rtp, proc)
                def read_cli():
                    for line in proc.stdout:
                        p.lines.put(line.rstrip())
                threading.Thread(target=read_cli, daemon=True).start()
                experiment(p, args.no_capture)
            finally:
                if proc.poll() is None:
                    p.stdin('quit')
                    try:
                        proc.wait(6)
                    except subprocess.TimeoutExpired:
                        proc.kill()
    return proc.returncode

if __name__ == '__main__':
    raise SystemExit(main())
