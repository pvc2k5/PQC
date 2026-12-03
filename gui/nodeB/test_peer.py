"""Test trao đổi TCP với controller thật của Node A và mã C của firmware.

    python gui/nodeB/test_peer.py
    python gui/nodeB/test_peer.py --port COMx   (Encaps trên board Node B thật)
"""
import argparse
import dataclasses
import importlib.util
import json
import queue
import secrets
import socket
import struct
import sys
import time
import tkinter as tk
import unittest
import ctypes as C

import test_nodeB as base
import peer_protocol as peer
from board_client import BoardError as NodeABoardError, KeygenResult
from client import NodeBClient
from controller import NodeAController, WorkflowState
from aes_service import encrypt_message
from peer_link import PeerLink
from peer_server import PeerServer

PORT = None
WAIT_S = 15
TEXT = 'hello, xin chào 🔐'


def load_node_a_gui():
    """Nạp gui/nodeA/gui.py bằng tên khác để không trùng với Node B."""
    spec = importlib.util.spec_from_file_location('nodea_gui', base.ROOT / 'gui/nodeA/gui.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FakeNodeABoard:
    """Board Node A giả lập, bên trong dùng thư viện ML-KEM của nhóm."""

    def __init__(self, lib):
        self.lib, self.sk = lib, None

    def connect(self):
        pass

    def close(self):
        pass

    def keygen(self, seeds):
        pk, self.sk = (C.c_uint8 * 1184)(), (C.c_uint8 * 2400)()
        if self.lib.mlkem768_keygen_internal(pk, self.sk, seeds[:32], seeds[32:]):
            raise NodeABoardError('keygen')
        return KeygenResult(secrets.randbelow(0xFFFFFFFF) + 1, bytes(pk))

    def decaps(self, session_id, ciphertext):
        key = (C.c_uint8 * 32)()
        if self.lib.mlkem768_decaps(key, ciphertext, self.sk):
            raise NodeABoardError('decaps')
        return bytes(key)


class PeerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base.NodeBTests.setUpClass()
        cls.addClassCleanup(base.NodeBTests.doClassCleanups)
        cls.lib = base.NodeBTests.lib
        if PORT:
            cls.board = NodeBClient(PORT, timeout_s=10)
        else:
            cls.board = NodeBClient('TEST', transport_factory=lambda **kw: base.HostSerial(cls.lib))
        cls.board.connect()
        cls.addClassCleanup(cls.board.close)

    def server(self, encaps=None, timeout_s=3):
        events = queue.Queue()
        server = PeerServer(encaps or self.board.encaps, lambda kind, **d: events.put((kind, d)),
                            port=0, timeout_s=timeout_s)
        server.start()

        def cleanup():
            server.stop()
            self.assertTrue(server.join(5))
        self.addCleanup(cleanup)
        return server, events

    def wait_event(self, events, kind):
        deadline = time.monotonic() + WAIT_S
        while time.monotonic() < deadline:
            name, data = events.get(timeout=WAIT_S)
            if name == kind:
                return data
        self.fail(kind)

    def raw(self, server):
        sock = socket.create_connection(server.address, 3)
        self.addCleanup(sock.close)
        return sock

    def run_simulated_node_a(self, server, text, encryptor):
        """Chạy đủ 6 bước không cần cửa sổ Node A, vì bản đó có thể chưa có TCP."""
        board = FakeNodeABoard(self.lib)
        keys = board.keygen(secrets.token_bytes(64))
        link = PeerLink(*server.address, keys.session_id, keys.public_key)
        self.addCleanup(link.cancel)
        link.start()
        event = self.link_event(link)
        self.assertEqual('ciphertext', event.kind, event.value)
        link.send_packet(encryptor(board.decaps(keys.session_id, event.value), text, keys.session_id))
        event = self.link_event(link)
        if event.kind == 'result' and event.value == peer.STATUS_VERIFIED:
            return 'Bên nhận đã giải mã và xác thực thành công'
        return f'{event.kind}: {event.value}'

    def run_node_a(self, server, text=TEXT, encryptor=None):
        """Điều khiển cửa sổ Node A thật cho đến khi có kết quả từ Node B."""
        module = load_node_a_gui()
        if not hasattr(module, 'PeerLink'):
            return self.run_simulated_node_a(server, text, encryptor or encrypt_message)
        root = tk.Tk()
        root.withdraw()
        controller = NodeAController(board_factory=lambda **kw: FakeNodeABoard(self.lib), encryptor=encryptor)
        app = module.NodeAGui(root, controller, poll_ms=10)
        try:
            def wait(condition):
                end = time.monotonic() + WAIT_S
                while not condition() and time.monotonic() < end:
                    root.update()
                    time.sleep(0.01)
                self.assertTrue(condition(), app.event_log.get('1.0', 'end'))
            app.use_peer_var.set(True)
            app.peer_host_var.set(server.address[0])
            app.peer_port_var.set(str(server.address[1]))
            app._connect()
            wait(lambda: controller.state is WorkflowState.READY)
            app.message_text.insert('1.0', text)
            wait(lambda: str(app.start_button['state']) == 'normal')
            app._start()
            wait(lambda: controller.state in (WorkflowState.COMPLETE, WorkflowState.ERROR) and app._peer_link is None)
            return app.status_var.get()
        finally:
            app.close()

    def test_six_step_exchange(self):
        server, events = self.server()
        for text in (TEXT, '', 'a' * peer.MAX_MESSAGE_BYTES):
            with self.subTest(size=len(text)):
                self.assertEqual('Bên nhận đã giải mã và xác thực thành công', self.run_node_a(server, text))
                self.assertEqual(text, self.wait_event(events, 'plaintext')['text'])

    def test_tampered_packet_is_rejected_then_recovers(self):
        server, events = self.server()

        def tamper(key, message, session_id):
            packet = encrypt_message(key, message, session_id)
            return dataclasses.replace(packet, tag=bytes(16))
        self.assertIn('rejected', self.run_node_a(server, encryptor=tamper))
        self.wait_event(events, 'rejected')
        self.assertIn('thành công', self.run_node_a(server))

    def test_oversized_message_is_reported(self):
        server, _ = self.server()
        self.assertIn('65536', self.run_node_a(server, 'a' * (peer.MAX_MESSAGE_BYTES + 1)))

    def test_no_server(self):
        with socket.socket() as probe:
            probe.bind(('127.0.0.1', 0))
            port = probe.getsockname()[1]
        link = PeerLink('127.0.0.1', port, 1, bytes(1184))
        link.start()
        self.assertEqual('error', self.link_event(link).kind)

    def link_event(self, link):
        end = time.monotonic() + WAIT_S
        while time.monotonic() < end:
            events = link.poll_events()
            if events:
                return events[0]
            time.sleep(0.01)
        self.fail('no link event')

    def test_cancel_and_packet_timeout(self):
        server, events = self.server()
        pk = FakeNodeABoard(self.lib).keygen(secrets.token_bytes(64)).public_key
        link = PeerLink(*server.address, 5, pk)
        link.start()
        self.wait_event(events, 'encaps')
        link.cancel()
        self.wait_event(events, 'error')
        self.assertEqual([], link.poll_events())
        link = PeerLink(*server.address, 6, pk, packet_timeout_s=0.2)
        link.start()
        self.assertEqual('ciphertext', self.link_event(link).kind)
        self.assertIn('Decaps', self.link_event(link).value)

    def test_malformed_messages(self):
        server, events = self.server(timeout_s=0.5)
        good = {'version': 1, 'type': 'public_key', 'session_id': 1, 'public_key': '00' * 1184}
        bodies = [b'x', b'[]', b'{"version":1,"version":1}', b'[' * 20000, b'\xff']
        for change in ({'version': True}, {'version': 2}, {'type': 'result'}, {'session_id': 0},
                       {'session_id': True}, {'session_id': 2 ** 32}, {'public_key': '00'},
                       {'public_key': 'zz' * 1184}, {'extra': 1}):
            bodies.append(json.dumps({**good, **change}).encode())
        for body in bodies:
            with self.subTest(body=body[:40]):
                self.raw(server).sendall(struct.pack('!I', len(body)) + body)
                self.wait_event(events, 'error')
        for data in (struct.pack('!I', 0), struct.pack('!I', peer.MAX_FRAME_BYTES + 1), b'\0', struct.pack('!I', 9) + b'{'):
            self.raw(server).sendall(data)
            self.wait_event(events, 'error')
        self.assertIn('thành công', self.run_node_a(server))

    def test_wrong_session_packet(self):
        server, events = self.server()
        sock = self.raw(server)
        pk = FakeNodeABoard(self.lib).keygen(secrets.token_bytes(64)).public_key
        peer.send_public_key(sock, 5, pk)
        self.assertEqual(5, peer.receive(sock, peer.TYPE_CIPHERTEXT, 5)[0])
        peer.send_packet(sock, encrypt_message(bytes(32), 'x', 6))
        self.assertIn('session', self.wait_event(events, 'error')['message'])

    def test_fragmented_frames(self):
        left, right = socket.socketpair()
        self.addCleanup(left.close)
        self.addCleanup(right.close)
        peer.send_result(left, 7, peer.STATUS_VERIFIED)
        data = right.recv(4096)
        for byte in data:
            left.sendall(bytes([byte]))
        self.assertEqual((7, 'verified'), peer.receive(right, peer.TYPE_RESULT, 7))

    def test_board_failure_is_reported(self):
        def broken(_):
            raise NodeABoardError('board lost')
        server, events = self.server(broken)
        peer.send_public_key(self.raw(server), 1, bytes(1184))
        self.assertIn('board lost', self.wait_event(events, 'error')['message'])

    def test_stop_while_waiting(self):
        server, events = self.server(timeout_s=30)
        self.raw(server)
        time.sleep(0.4)
        server.stop()
        self.assertTrue(server.join(3))

    def test_window_drops_failed_board(self):
        import gui
        root = tk.Tk()
        root.withdraw()
        board = NodeBClient('TEST', transport_factory=lambda **kw: base.HostSerial(self.lib))
        board.connect()
        app = gui.NodeBApp(root, lambda port: board)
        try:
            app.client = board
            app.tcp_port.set('0')
            app.start_server()
            # Hệ số lớn hơn q khiến firmware trả INVALID_PK.
            peer.send_public_key(self.raw(app.server), 1, bytes([255]) * 1184)
            end = time.monotonic() + WAIT_S
            while app.server is not None and time.monotonic() < end:
                root.update()
                time.sleep(0.01)
            self.assertIsNone(app.client)
            self.assertIn('kết nối lại', app.status.get())
        finally:
            app.close()

    def test_node_b_window(self):
        import gui
        root = tk.Tk()
        root.withdraw()
        app = gui.NodeBApp(root, lambda port: self.board)
        try:
            app.client = self.board
            app._update()
            app.tcp_port.set('0')
            app.start_server()
            self.assertEqual('disabled', str(app.encaps_btn['state']))
            self.assertIn('thành công', self.run_node_a(app.server))
            end = time.monotonic() + WAIT_S
            while 'báo cho Node A' not in app.status.get() and time.monotonic() < end:
                root.update()
                time.sleep(0.01)
            self.assertEqual(TEXT, app.output.get('1.0', 'end-1c'))
            app.stop_server()
            while app.server is not None and time.monotonic() < end:
                root.update()
                time.sleep(0.01)
            self.assertEqual('normal', str(app.listen_btn['state']))
        finally:
            app.client = None
            app.close()


if __name__ == '__main__':
    sys.stdout.reconfigure(errors='backslashreplace')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port')
    PORT = parser.parse_args().port
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(PeerTests)
    sys.exit(not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful())
