# SPDX-License-Identifier: GPL-3.0-only
"""Regressões do observador de áudio. Usam tempo e grafos sintéticos."""
import subprocess
import json
import unittest
from unittest.mock import MagicMock, Mock, patch

import pipewire_graph
import test_calls


class ObservacaoAudio(unittest.TestCase):
    def setUp(self):
        self.now = 0.0
        self.phone = MagicMock(closed=False, leak=False)
        self.phone.process.poll.return_value = None
        self.phone.wait.return_value = (None, "não")
        self.phone.cv.wait_for.side_effect = lambda predicate, timeout: self.advance(timeout)
        clock = self.enterContext(patch.object(test_calls, "time"))
        clock.monotonic.side_effect = lambda: self.now
        self.probe = self.enterContext(patch.object(test_calls, "read_snapshot"))

    def advance(self, seconds):
        self.now += seconds

    def test_amostra_indisponivel_seguida_de_grafo_valido(self):
        self.probe.side_effect = [pipewire_graph.SnapshotUnavailable("sem amostra"),
                                  (1, [{"classe": "Stream/Input/Audio"}], [{}]), (1, [], [])]
        def confirm(command):
            self.assertEqual(self.probe.call_count, 3)
            return 0

        self.phone.send.side_effect = confirm
        self.assertEqual(test_calls.process_streams(self.phone, False), (0, 0))
        self.assertEqual(self.probe.call_count, 3)
        self.phone.send.assert_called_once_with("devices")

    def test_sem_amostra_ate_ao_prazo(self):
        self.probe.side_effect = pipewire_graph.SnapshotUnavailable("sem amostra")
        with self.assertRaisesRegex(RuntimeError, "excedeu 5 s.*sem amostra"):
            test_calls.process_streams(self.phone, False)
        self.assertEqual(self.now, 5)
        self.assertGreater(self.probe.call_count, 1)
        self.phone.send.assert_not_called()

    def test_criterios_da_cli_e_do_grafo(self):
        streams = [{"classe": "Stream/Output/Audio"}, {"classe": "Stream/Input/Audio"}]
        for active, pj, nodes, links in [
            (True, "não", streams, [{}]), (True, "sim", streams[:1], [{}]),
            (True, "sim", streams, []), (False, "não", streams, []),
            (False, "não", [], [{}]), (False, "sim", [], []),
        ]:
            with self.subTest(active=active, pj=pj, nodes=nodes, links=links):
                self.now = 0
                self.phone.wait.return_value = (None, pj)
                self.probe.return_value = (1, nodes, links)
                with self.assertRaisesRegex(RuntimeError, "excedeu 5 s.*nós e .* ligações"):
                    test_calls.process_streams(self.phone, active)
        self.phone.wait.return_value = (None, "sim")
        self.probe.return_value = (1, streams, [{}])
        self.assertEqual(test_calls.process_streams(self.phone, True), (2, 1))

    def test_cli_morre_durante_a_recolha(self):
        def die(pid, timeout):
            self.phone.process.poll.return_value = 1
            return 1, [], []
        self.probe.side_effect = die
        with self.assertRaisesRegex(RuntimeError, "CLI terminou"):
            test_calls.process_streams(self.phone, False)
        self.phone.cv.wait_for.assert_not_called()

    def test_resposta_e_sonda_partilham_o_prazo(self):
        def late_snapshot(pid, timeout):
            self.assertEqual(timeout, 5)
            self.advance(timeout)
            return 1, [], []

        self.probe.side_effect = late_snapshot
        with self.assertRaisesRegex(RuntimeError, "excedeu 5 s.*recolha do grafo PipeWire.*0 nós"):
            test_calls.process_streams(self.phone, False)
        self.phone.send.assert_not_called()
        self.assertEqual(self.now, 5)

        def slow_snapshot(pid, timeout):
            self.assertEqual(timeout, 5)
            self.advance(4.75)
            return 1, [], []

        def late_reply(pattern, mark, timeout):
            self.assertEqual(timeout, 0.25)
            self.advance(timeout)
            return None, "não"

        self.probe.side_effect = slow_snapshot
        self.phone.wait.side_effect = late_reply
        with self.assertRaisesRegex(RuntimeError, "excedeu 5 s.*consulta do estado do som PJ.*som PJ=não"):
            test_calls.process_streams(self.phone, False)

        # A espera pode devolver linhas da CLI na exceção. O relatório deve expor só a etapa.
        def no_reply(pattern, mark, timeout):
            self.advance(timeout)
            raise RuntimeError("private reply")

        self.phone.wait.side_effect = no_reply
        with self.assertRaisesRegex(RuntimeError, "excedeu 5 s.*consulta do estado do som PJ") as failure:
            test_calls.process_streams(self.phone, False)
        self.assertNotIn("private", str(failure.exception))
        self.assertTrue(failure.exception.__suppress_context__)

    def test_amostra_valida_com_dois_segundos(self):
        def delayed_snapshot(pid, timeout):
            self.assertGreaterEqual(timeout, 2)
            self.advance(2)
            return 1, [], []

        self.probe.side_effect = delayed_snapshot
        self.assertEqual(test_calls.process_streams(self.phone, False), (0, 0))
        self.assertEqual(self.now, 2)


class SondaPipeWire(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(pipewire_graph, "process_start", return_value=123))
        self.dump = self.enterContext(patch.object(pipewire_graph.subprocess, "run"))

    def test_aquisicao_incompleta(self):
        core = {"id": 0, "type": "PipeWire:Interface:Core"}
        node = {"id": 9, "type": "PipeWire:Interface:Node", "info": {"props": {"application.process.id": 42}}}
        link = {"id": 10, "type": "PipeWire:Interface:Link"}
        for data in [b"private malformed text", b"[]", json.dumps([core, dict(node, info=None)]),
                     json.dumps([core, dict(node, info={})]),
                     json.dumps([core, {"id": 2, "type": "PipeWire:Interface:Client", "info": {}}]),
                     json.dumps([core, node, dict(link, info={"output-node-id": 9})]),
                     json.dumps([core, node, dict(link, info={"output-node-id": 9, "input-node-id": 0xffffffff})])]:
            with self.subTest(data=data):
                self.dump.return_value = Mock(stdout=data)
                with self.assertRaises(pipewire_graph.SnapshotUnavailable) as failure:
                    pipewire_graph.read_snapshot(42, timeout=1)
                self.assertNotIn("private", str(failure.exception))

    def test_erro_da_ferramenta_sem_saida_bruta(self):
        self.dump.side_effect = subprocess.CalledProcessError(1, ["pw-dump"], stderr=b"private")
        with self.assertRaisesRegex(pipewire_graph.SnapshotUnavailable, "código 1$"):
            pipewire_graph.read_snapshot(42, timeout=1)

    def test_informacao_opcional_em_objeto_nao_relacionado(self):
        self.dump.return_value = Mock(stdout=b'''[
            {"id":0,"type":"PipeWire:Interface:Core"},
            {"id":5,"type":"PipeWire:Interface:Port","info":null},
            {"id":9,"type":"PipeWire:Interface:Node",
             "info":{"props":{"application.process.id":42,"media.class":"Stream/Input/Audio"}}}
        ]''')
        _, nodes, links = pipewire_graph.read_snapshot(42, timeout=1)
        self.assertEqual([node["id"] for node in nodes], [9])
        self.assertEqual(links, [])

    def test_falta_de_ferramenta_e_formato_incompativel_sao_fatais(self):
        self.dump.side_effect = FileNotFoundError("pw-dump")
        with self.assertRaises(FileNotFoundError):
            pipewire_graph.read_snapshot(42, timeout=1)
        self.dump.side_effect = None
        self.dump.return_value = Mock(stdout=b'{"private":"unexpected"}')
        with self.assertRaisesRegex(ValueError, "Formato de grafo PipeWire inesperado"):
            pipewire_graph.read_snapshot(42, timeout=1)
        for kind, info in [("Node", {"props": []}), ("Link", {"output-node-id": True, "input-node-id": 9})]:
            with self.subTest(kind=kind):
                self.dump.return_value = Mock(stdout=json.dumps([
                    {"id": 0, "type": "PipeWire:Interface:Core"},
                    {"id": 12, "type": "PipeWire:Interface:" + kind, "info": info},
                ]))
                with self.assertRaisesRegex(ValueError, "Tipo incompatível no campo PipeWire"):
                    pipewire_graph.read_snapshot(42, timeout=1)
