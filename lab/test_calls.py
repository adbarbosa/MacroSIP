#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Ensaio nativo Linux com duas CLI, sem ligar equipamento de áudio."""

import argparse
import json
from contextlib import ExitStack
import os
from pathlib import Path
import re
import secrets
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time

from central import Central, EXTENSIONS, ROOT
from pipewire_graph import SnapshotUnavailable, read_snapshot


def passed(label):
    print(f"passou · {label}", flush=True)


class Phone:
    def __init__(self, executable, env, forbidden):
        self.lines = []
        self.cv = threading.Condition()
        self.ext = None
        self.closed = False
        self.leak = False
        self.forbidden = forbidden
        self.process = subprocess.Popen([executable], env=env, stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                        text=True, encoding="utf-8", errors="replace", bufsize=1)
        self.thread = threading.Thread(target=self.read, daemon=True)
        self.thread.start()

    def read(self):
        for line in self.process.stdout:
            with self.cv:
                if any(secret in line for secret in self.forbidden) or re.search(
                        r'(?:proxy-)?authorization\s*:', line, re.I):
                    self.leak = True
                else:
                    self.lines.append(line.rstrip())
                self.cv.notify_all()
        with self.cv:
            self.closed = True
            self.cv.notify_all()

    def mark(self):
        with self.cv:
            return len(self.lines)

    def send(self, command):
        mark = self.mark()
        self.process.stdin.write(command + "\n")
        self.process.stdin.flush()
        return mark

    def wait(self, pattern, start, timeout=9):
        regex = re.compile(pattern)
        end = time.monotonic() + timeout
        with self.cv:
            while True:
                if self.leak:
                    raise RuntimeError("Credencial ou cabeçalho de autenticação visível.")
                for line in self.lines[start:]:
                    result = regex.search(line)
                    if result:
                        return result
                remaining = end - time.monotonic()
                if self.closed or remaining <= 0:
                    # Exclude native/library logs and all raw SIP from diagnostics.
                    tail = [line[:180] for line in self.lines[start:] if
                            re.match(r"^(MacroSIP: |Erro: |registo=|chamada=|linha=|Tentativa chamada=|Motor )", line)]
                    raise RuntimeError(f"Esperava {pattern!r}. Últimos estados: {tail[-6:]}")
                self.cv.wait(remaining)

    def register(self, ext, host, secret, success=True, timeout=9):
        start = self.send(f"account {ext} {host}\n{secret}\nregister")
        self.wait(r"registo=Trying", start)
        if success:
            self.wait(r"registo=Challenge", start)
            self.wait(r"registo=Registered", start)
            status = self.send("status")
            self.wait(r"registo=Registered \{ expires: [1-9]\d* \}", status)
            self.ext = ext
        else:
            self.wait(r"registo=Failed", start, timeout)
        return start

    def finish(self, mode="quit"):
        if self.process.poll() is None:
            if mode == "eof":
                self.process.stdin.close()
            elif mode == "signal":
                self.process.send_signal(signal.SIGINT)
            else:
                self.send("quit")
        code = self.process.wait(timeout=9)
        self.thread.join(1)
        if code != 0:
            errors = [s for s in self.lines if s.startswith(("Erro: ", "MacroSIP: ", "macrosip-cli: "))]
            raise RuntimeError(f"CLI saiu com código {code}. Diagnóstico {errors[-3:]}")
        if not any("Motor encerrado." in line for line in self.lines) or self.leak:
            raise RuntimeError("Saída incompleta ou falha na proteção dos segredos.")

    def cleanup(self):
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(5)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
        self.thread.join(1)
        self.process.stdout.close()
        self.process.stdin.close()
        if self.leak:
            raise RuntimeError("A saída continha uma credencial ou cabeçalho de autenticação.")


def start_dial(phone, destination):
    # DISCONNECTED pode preceder a reciclagem nativa do único slot.
    # Aceitar apenas EBUSY transitório e exigir uma finalização para esse token.
    deadline = time.monotonic() + 2
    while True:
        start = phone.send(f"dial {destination}")
        result = phone.wait(r"Tentativa chamada=(\d+:\d+)|Erro: .*?slot SIP ainda ocupado", start)
        if result[1]:
            return phone, start, result[1]
        phone.wait(r"estado=Disconnected sip=0 pj=70011", start)
        if time.monotonic() >= deadline:
            raise RuntimeError("O slot nativo continuou ocupado após DISCONNECTED.")
        time.sleep(0.06)


def dial(caller, callee, destination):
    before = callee.mark()
    _, start, token = start_dial(caller, destination)
    try:
        other = callee.wait(fr"chamada=(\d+:\d+).*estado=Incoming.* origem={caller.ext}\b", before).group(1)
    except RuntimeError as exc:
        progress = [s for s in caller.lines[start:] if s.startswith(f"chamada={token} estado=")]
        raise RuntimeError(f"{exc} Origem {progress}") from exc
    return (caller, start, token), (callee, before, other)


def state(call, name):
    phone, begin, token = call
    return phone.wait(fr"chamada={token}\b.*estado={name}", begin)


def command(call, verb):
    phone, _, token = call
    return phone.send(f"{verb} {token}")


def end(call, allowed=None):
    phone, start, token = call
    line = state(call, "Disconnected").string
    code = int(re.search(r"\bsip=(\d+)", line)[1])
    if allowed and code not in allowed:
        raise RuntimeError(f"SIP final inesperado {code} em {token}.")
    if len([line for line in phone.lines[start:] if
            re.search(fr"chamada={token}\b.*estado=Disconnected", line)]) != 1:
        raise RuntimeError(f"Finalização repetida em {token}.")
    return code


def answer(calls):
    command(calls[1], "answer")
    for call in calls:
        state(call, "Confirmed")
    codecs = [phone.wait(fr"chamada={token}\b.*(PCM[AU]/8000)", start)[1]
              for phone, start, token in calls]
    if codecs[0] != codecs[1]:
        raise RuntimeError("O codec difere entre pontas.")
    return codecs[0]


def check_channels(pbx):
    for _ in range(25):
        if re.search(r"\b0 active channels\b", pbx.control("core show channels count")):
            return
        time.sleep(0.1)
    raise RuntimeError("Ficaram canais ativos na central.")


def contacts(pbx):
    return set(re.findall(r"^\s*Contact:\s+(710[12])/sip:", pbx.control("pjsip show contacts"), re.M))


def test_registration(pbx, new_phone, host, bad, blackhole):
    a = new_phone()
    start = a.register("7101", host, bad, False)
    a.wait(r"registo=Challenge", start)
    auth_code = a.wait(r"registo=Failed.*? sip=(401|403|407) ", start)[1]
    if contacts(pbx):
        raise RuntimeError("A central aceitou a credencial incorreta.")
    passed(f"P2 segredo incorreto, SIP {auth_code}, sem contacto na central")
    start = a.register("7101", blackhole, pbx.passwords["7101"], False, timeout=39)
    code = a.wait(r"registo=Failed.*? sip=(408|503|504) ", start)[1]
    passed(f"P2 central indisponível, SIP {code}, transação terminou sem registo")
    a.register("7101", host, pbx.passwords["7101"])
    if contacts(pbx) != {"7101"}:
        raise RuntimeError("Falta a associação ativa da extensão na central.")
    # Confirmar a expiração do lado do registrar por uma consulta local à
    # própria base AstDB; nunca imprimir os objetos que contêm Call-ID/URI.
    expiry = None
    for line in pbx.control("database show registrar/contact").splitlines():
        if line.startswith("/registrar/contact/7101") and "{" in line:
            contact = json.loads(line[line.index("{"):])
            expiry = float(contact["expiration_time"]) - time.time()
            break
    if expiry is None or not 1 <= expiry <= 121:
        raise RuntimeError("Expiração do contacto na central inválida.")
    passed(f"P2 correção no mesmo processo, desafio Digest, contacto na central válido por {round(expiry)} s")
    start = a.send("unregister")
    a.wait(r"registo=Offline.* sip=200 ", start)
    if contacts(pbx):
        raise RuntimeError("O contacto continua ativo após o desregisto.")
    passed("P2 desregisto 200 e remoção do contacto")
    a.finish("eof")


def pair(pbx, new_phone, host):
    phones = [new_phone(), new_phone()]
    for p, ext in zip(phones, EXTENSIONS):
        p.register(ext, host, pbx.passwords[ext])
    if contacts(pbx) != set(EXTENSIONS):
        raise RuntimeError("Falta pelo menos um contacto na central.")
    return phones


def test_dialogs(pbx, new_phone, host):
    a, b = pair(pbx, new_phone, host)
    start = a.send("dial sip:invalido")
    a.wait(r"Erro: .*inválid", start)
    _, start, tok = start_dial(a, "7199")
    end((a, start, tok), {404})
    passed("P3 URI inválido local e 404 da extensão inexistente")
    pbx.pjsip("g722")
    pbx.control("module reload res_pjsip.so")
    for _ in range(25):
        if re.search(r"^\s*allow\s*:\s*\(g722\)", pbx.control("pjsip show endpoint 7101"), re.M):
            break
        time.sleep(0.1)
    else:
        raise RuntimeError("O perfil de teste G.722 não foi carregado.")
    _, start, token = start_dial(a, "7102")
    end((a, start, token), {488})
    pbx.pjsip()
    pbx.control("module reload res_pjsip.so")
    for _ in range(25):
        if re.search(r"^\s*allow\s*:.*alaw", pbx.control("pjsip show endpoint 7101"), re.M):
            break
        time.sleep(0.1)
    else:
        raise RuntimeError("O perfil G.711 não foi restaurado.")
    passed("P3 sem codec comum, 488")
    calls = dial(a, b, "7102")
    state(calls[0], "Early")
    command(calls[1], "reject")
    codes = [end(call, {486, 603}) for call in calls]
    passed(f"P3 rejeição, SIP nas duas pontas {codes}")
    calls = dial(b, a, "7101")
    codec = answer(calls)
    for phone, start, _ in calls:
        phone.wait(r"microfone indisponível", start)
    command(calls[0], "hangup")
    codes = [end(call) for call in calls]
    passed("P3 identidade no INVITE recebido: origem=7101 e origem=7102")
    passed(f"P3 direção inversa, codec {codec} nas duas pontas, fim {codes}")
    passed("P4 falha de captura comunicada nas duas CLI sem PCM físico")
    # O dialplan espera 350 ms antes de chamar a segunda extensão.
    _, start, token = start_dial(a, "7102")
    a.send(f"cancel {token}")
    end((a, start, token))
    if any(f"chamada={token} " in line and "estado=Early" in line for line in a.lines[start:]):
        raise RuntimeError("A resposta provisória chegou antes do cancelamento.")
    passed("P5 cancelamento antes de 180")
    calls = dial(a, b, "7102")
    state(calls[0], "Early")
    command(calls[0], "cancel")
    codes = [end(call) for call in calls]
    passed(f"P5 cancelamento depois de 180, fim {codes}")
    calls = dial(a, b, "7102")
    # Intercalar as decisões nas filas de duas instâncias reais.
    command(calls[1], "answer")
    command(calls[0], "cancel")
    codes = [end(call) for call in calls]
    passed(f"P5 atendimento concorrente com cancelamento, fim {codes}")
    # Ordem inversa controlada: o 200 chega quando o utilizador ainda tem o
    # cancel da tentativa original. O motor deve terminar esse mesmo diálogo.
    late_cancel = dial(a, b, "7102")
    answer(late_cancel)
    command(late_cancel[0], "cancel")
    for call in late_cancel:
        end(call, {200})
    passed("P5 200 precedeu o cancel da mesma tentativa; ambas as pontas terminaram")
    calls = dial(a, b, "7102")
    answer(calls)
    incoming_mark = b.mark()
    # Colocar os dois comandos na mesma fila, sem esperar por um callback.
    immediate = a.send(f"hangup {calls[0][2]}\ndial 7102")
    response = a.wait(r"Tentativa chamada=(\d+:\d+)|Erro: (.+)", immediate)
    for call in calls:
        end(call)
    if response[1]:
        next_id = response[1]
        other_id = b.wait(r"chamada=(\d+:\d+).*estado=Incoming", incoming_mark)[1]
        retry_calls = (a, immediate, next_id), (b, incoming_mark, other_id)
        result = "admitida à primeira tentativa"
    else:
        retry_calls = dial(a, b, "7102")
        result = "ocupação transitória seguida de admissão"
    answer(retry_calls)
    command(retry_calls[1], "hangup")
    for call in retry_calls:
        end(call)
    passed(f"P5 nova marcação enfileirada logo após desligar: {result}")
    current = dial(b, a, "7101")
    answer(current)
    mark_a = a.mark()
    command(current[0], "hangup")
    end(current[0])
    before = b.mark()
    # O primeiro acesso à outra ponta ocorre só após iniciar a nova marcação.
    next_out = start_dial(b, "7101")
    busy = any("slot SIP ainda ocupado" in line for line in b.lines[before:])
    end(current[1])
    other = a.wait(r"chamada=(\d+:\d+).*estado=Incoming", mark_a)[1]
    next_calls = next_out, (a, mark_a, other)
    answer(next_calls)
    command(next_calls[0], "hangup")
    for call in next_calls:
        end(call)
    passed(f"P5 redial no primeiro DISCONNECTED da origem; EBUSY observado={busy}; chamada seguinte atendida")
    check_channels(pbx)
    a.finish()
    b.finish()


def process_streams(phone, active):
    deadline = time.monotonic() + 5
    operation = "recolha do grafo PipeWire"
    last_observation = None

    def time_left():
        if phone.closed or phone.process.poll() is not None:
            raise RuntimeError("A CLI terminou durante a observação do áudio.") from None
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            detail = f" Última observação: {last_observation}." if last_observation else ""
            raise RuntimeError(f"Observação de áudio excedeu 5 s (ativo={active}) "
                               f"durante a {operation}.{detail}") from None
        return remaining

    while True:
        remaining = time_left()
        operation = "recolha do grafo PipeWire"
        try:
            _, nodes, links = read_snapshot(phone.process.pid, timeout=remaining)
        except SnapshotUnavailable as exc:
            last_observation = str(exc)
        else:
            last_observation = f"{len(nodes)} nós e {len(links)} ligações"
            time_left()
            classes = {node["classe"] for node in nodes}
            if active:
                graph_matches = {"Stream/Output/Audio", "Stream/Input/Audio"} <= classes and bool(links)
            else:
                graph_matches = not nodes and not links
            if graph_matches:
                operation = "consulta do estado do som PJ"
                try:
                    start = phone.send("devices")
                    result = phone.wait(r"som PJ ativo: (sim|não)", start, timeout=time_left())[1]
                except (OSError, RuntimeError, ValueError):
                    # A exceção da CLI pode conter linhas do processo.
                    if phone.leak:
                        raise RuntimeError("Credencial ou cabeçalho de autenticação visível.") from None
                    time_left()
                    raise RuntimeError("Não foi possível consultar o estado do som PJ.") from None
                last_observation += f", som PJ={result}"
                time_left()
                if result == ("sim" if active else "não"):
                    return len(nodes), len(links)
        remaining = time_left()
        operation = "espera pela próxima amostra"
        with phone.cv:
            phone.cv.wait_for(lambda: phone.closed, timeout=min(0.15, remaining))


def test_cycles(pbx, new_phone, host, virtual):
    a, b = pair(pbx, new_phone, host)
    previous = None
    ids = set()
    live = []
    completed = []
    if virtual:
        for phone in (a, b):
            process_streams(phone, False)
    for i in range(10):
        calls = dial(a, b, "7102") if i % 2 == 0 else dial(b, a, "7101")
        codec = answer(calls)
        if virtual:
            for phone, start, token in calls:
                phone.wait(fr"chamada={token} captura=Connected", start)
                phone.wait(fr"chamada={token} reproducao=Connected", start)
                live.append(process_streams(phone, True))
        if previous:
            before = previous[0].send(f"hangup {previous[2]}")
            previous[0].wait("Erro:", before)
        # Alterna o processo que desliga; o papel que origina também alterna.
        leader = calls[0]
        if (id(leader[0]), leader[2]) in ids:
            raise RuntimeError("Token lógico reutilizado.")
        ids.add((id(leader[0]), leader[2]))
        completed.extend(calls)
        command(leader, "hangup")
        for call in calls:
            end(call)
        check_channels(pbx)
        if virtual:
            for phone in (a, b):
                process_streams(phone, False)
        previous = leader
    # Verificar novamente depois das dez chamadas deteta duplicados tardios.
    for call in completed:
        end(call, {200})
    if virtual:
        passed(f"P5/P6 20 observações com áudio sintético: nós/ligações por PID {sorted(set(live))}, 20 retornos a 0/0 com PJ inativo")
    passed(f"P5/P6 dez ciclos {codec}, origens e fechos alternados, uma finalização por ponta, sem canais residuais")
    # Remota desliga numa nova chamada, após readmissão no mesmo processo.
    calls = dial(a, b, "7102")
    answer(calls)
    command(calls[1], "hangup")
    for call in calls:
        end(call)
    passed("P5 libertação por desligamento remoto e remarcação no mesmo processo")
    test_shutdown(pbx, new_phone, host, (a, b))


def test_shutdown(pbx, new_phone, host, phones=None):
    a, b = phones or pair(pbx, new_phone, host)
    calls = dial(b, a, "7101")
    a.finish("signal")
    end(calls[0])
    check_channels(pbx)
    passed("P6 saída por Ctrl+C durante toque; central sem canais")
    a = new_phone()
    a.register("7101", host, pbx.passwords["7101"])
    calls = dial(a, b, "7102")
    answer(calls)
    a.finish("eof")
    end(calls[1])
    check_channels(pbx)
    b.finish()
    passed("P6 EOF durante diálogo confirmado; par encerrado e central sem canais")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", type=Path, default=ROOT / "target/release/macrosip-cli")
    parser.add_argument("--port", type=int, default=15060)
    parser.add_argument("--virtual-audio", action="store_true",
                        help="Usar exclusivamente o grafo sintético criado por scripts/virtual-audio.py (cycles).")
    parser.add_argument("--phase", choices=("all", "registration", "dialogs", "cycles", "shutdown"), default="all")
    args = parser.parse_args()
    if not sys.platform.startswith("linux") or not args.cli.is_file():
        parser.error("Use Linux e indique o binário nativo com --cli.")
    if args.virtual_audio and (args.phase != "cycles" or os.getenv("MACROSIP_SYNTHETIC_AUDIO") != "1"):
        parser.error("--virtual-audio requer --phase cycles dentro de scripts/virtual-audio.py")
    os.umask(0o077)
    bad = secrets.token_urlsafe(27)
    with tempfile.TemporaryDirectory(prefix="ms-ast-") as directory, ExitStack() as cleanup:
        pbx = cleanup.enter_context(Central(directory, port=args.port))
        sink = cleanup.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
        sink.bind(("127.0.0.1", 0))
        blackhole = f"127.0.0.1:{sink.getsockname()[1]}"
        alsa = Path(directory) / "alsa.conf"
        alsa.write_text('ctl.hw { @args [ CARD ] @args.CARD { type string default "0" } type hw card $CARD }\ndefaults.namehint.showall on\nnamehint.pcm.lab "null|MacroSIP empty backend"\npcm.null { type null hint { show on description "Null" } }\n')
        host = f"{pbx.bind}:{pbx.port}"
        env = os.environ.copy() if args.virtual_audio else dict(os.environ, ALSA_CONFIG_PATH=str(alsa))
        def new_phone():
            p = Phone(args.cli.resolve(), env, [bad, *pbx.passwords.values()])
            cleanup.callback(p.cleanup)
            p.wait(r"MacroSIP experimental", 0)
            return p
        if args.phase in ("all", "registration"):
            p = new_phone()
            start = p.send(f"account 7101 {blackhole}\n{pbx.passwords['7101']}\nregister")
            p.wait(r"registo=Trying", start)
            p.finish()
            passed("P6 saída durante registo pendente")
            test_registration(pbx, new_phone, host, bad, blackhole)
        if args.phase in ("all", "dialogs"):
            test_dialogs(pbx, new_phone, host)
        if args.phase == "shutdown":
            test_shutdown(pbx, new_phone, host)
        if args.phase in ("all", "cycles"):
            test_cycles(pbx, new_phone, host, args.virtual_audio)
        check_channels(pbx)
    passed("segredos sintéticos e cabeçalhos Authorization ausentes da saída das CLI")


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, ValueError, OSError, subprocess.SubprocessError) as exc:
        sys.exit(f"falhou · {exc}")
