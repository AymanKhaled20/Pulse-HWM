"""OpenRgbClient tests — against an in-process fake SDK server.

The fake server speaks just enough of the documented protocol-5 framing to
exercise the client's handshake, device readout, and the fire-and-forget
frame path. It binds port 0 (ephemeral) inside the test process only.
"""

from __future__ import annotations

import socket
import struct
import threading
import time

import pytest

from pulse_hwm.rgb.drivers.openrgb import protocol as P
from pulse_hwm.rgb.drivers.openrgb.client import OrgbClient

MAG = b"ORGB"


def _str(text: str) -> bytes:
    encoded = text.encode() + b"\x00"
    return struct.pack("<H", len(encoded)) + encoded


def _frame(dev: int, pkt_id: int, payload: bytes) -> bytes:
    return P.encode_header(dev, pkt_id, payload)


def _fake_controller_payload() -> bytes:
    """Protocol-5 device block for one fake 3-LED mouse."""
    body = struct.pack("<i", P.DEVICE_TYPE_MOUSE)
    body += _str("Test Mouse")
    body += _str("ACME")
    body += _str("desc")
    body += _str("v1")
    body += _str("serial")
    body += _str(r"HID: \\?\HID#VID_1234&PID_5678")
    body += struct.pack("<H", 1)  # num_modes
    body += struct.pack("<i", 0)  # active_mode (BEFORE mode blocks)
    body += _str("Direct")
    body += struct.pack("<i", 0)  # value (<6)
    body += struct.pack("<I", 0) * 9  # flags/speeds/brightness bounds
    body += struct.pack("<I", 0)  # direction
    body += struct.pack("<I", 0)  # color_mode
    body += struct.pack("<H", 0)  # mode colors
    body += struct.pack("<H", 1)  # num_zones
    body += _str("Mouse Zone") + struct.pack("<i", 1)
    body += struct.pack("<III", 1, 3, 3)
    body += struct.pack("<H", 0)  # no matrix
    body += struct.pack("<H", 1)  # one segment
    body += _str("seg") + struct.pack("<iII", 0, 0, 3) + struct.pack("<H", 0)
    body += struct.pack("<I", 0)  # zone flags
    body += struct.pack("<H", 3)  # num_leds
    for i in range(3):
        body += _str(f"LED{i}") + struct.pack("<I", i)
    body += struct.pack("<H", 0)  # device colors count
    body += struct.pack("<H", 1) + _str("Zone Display")  # display names
    body += struct.pack("<I", 0)  # controller flags
    return struct.pack("<I", len(body)) + body


class FakeSdkServer(threading.Thread):
    """Handles ONE client connection; answers the standard handshake."""

    def __init__(self) -> None:
        super().__init__(daemon=True)
        self.updates: list[tuple[int, bytes]] = []  # (dev_id, UPDATELEDS payload)
        self.resize_calls: list[tuple[int, int, int]] = []
        self.custom_mode_calls: list[int] = []
        self._srv = socket.socket()
        self._srv.bind(("127.0.0.1", 0))
        self._srv.listen(1)
        self.port = self._srv.getsockname()[1]
        self._running = True

    def run(self) -> None:
        try:
            conn, _ = self._srv.accept()
        except OSError:
            return
        while self._running:
            head = self._recv_exact(conn, 16)
            if head is None:
                break
            magic, dev, pkt_id, size = struct.unpack("<4sIII", head)
            assert magic == MAG, f"bad magic {magic!r}"
            payload = self._recv_exact(conn, size) if size else b""
            if pkt_id == P.PKT_REQUEST_PROTOCOL_VERSION:
                # server advertises its max (6); the client must clamp to 5
                conn.sendall(_frame(dev, 40, struct.pack("<I", 6)))
            elif pkt_id == P.PKT_REQUEST_CONTROLLER_COUNT:
                conn.sendall(_frame(dev, 0, struct.pack("<I", 1)))
            elif pkt_id == P.PKT_REQUEST_CONTROLLER_DATA:
                conn.sendall(_frame(dev, 1, _fake_controller_payload()))
            elif pkt_id == P.PKT_RGB_UPDATELEDS:
                self.updates.append((dev, payload))
            elif pkt_id == P.PKT_RGB_RESIZEZONE:
                self.resize_calls.append((dev, *struct.unpack("<II", payload)))
            elif pkt_id == P.PKT_RGB_SETCUSTOMMODE:
                self.custom_mode_calls.append(dev)
        conn.close()

    def stop(self) -> None:
        self._running = False
        try:
            self._srv.close()
        except OSError:
            pass

    def _recv_exact(self, conn: socket.socket, n: int) -> bytes | None:
        chunks = bytearray()
        try:
            while len(chunks) < n:
                chunk = conn.recv(n - len(chunks))
                if not chunk:
                    return None
                chunks.extend(chunk)
        except OSError:
            return None
        return bytes(chunks)


class DetectionRacingServer(FakeSdkServer):
    """First controller-count request returns 0 (detection running), the
    second returns 1 — the client must poll instead of giving up."""

    count_requests = 0

    def _serve_one(self, conn: socket.socket, head: bytes) -> None:
        _, dev, pkt_id, size = struct.unpack("<4sIII", head)
        self._recv_exact(conn, size) if size else None  # drain the payload
        if pkt_id == P.PKT_REQUEST_PROTOCOL_VERSION:
            conn.sendall(_frame(dev, 40, struct.pack("<I", 6)))
        elif pkt_id == P.PKT_REQUEST_CONTROLLER_COUNT:
            DetectionRacingServer.count_requests += 1
            count = 0 if DetectionRacingServer.count_requests == 1 else 1
            conn.sendall(_frame(dev, 0, struct.pack("<I", count)))
        elif pkt_id == P.PKT_REQUEST_CONTROLLER_DATA:
            conn.sendall(_frame(dev, 1, _fake_controller_payload()))

    def run(self) -> None:
        try:
            conn, _ = self._srv.accept()
        except OSError:
            return
        while self._running:
            head = self._recv_exact(conn, 16)
            if head is None:
                break
            self._serve_one(conn, head)
        conn.close()


def _make_client(port: int) -> OrgbClient:
    return OrgbClient(port=port, timeout=2.0)


class StableCountServer(DetectionRacingServer):
    """Grows the controller count 1 → 2 → 3 → 3 so the client must observe
    a stable value (not merely 'nonzero') before enumerating."""

    def _serve_one(self, conn: socket.socket, head: bytes) -> None:
        _, dev, pkt_id, _size = struct.unpack("<4sIII", head)
        self._recv_exact(conn, _size) if _size else None
        if pkt_id == P.PKT_REQUEST_PROTOCOL_VERSION:
            conn.sendall(_frame(dev, 40, struct.pack("<I", 6)))
        elif pkt_id == P.PKT_REQUEST_CONTROLLER_COUNT:
            DetectionRacingServer.count_requests += 1
            n = min(3, DetectionRacingServer.count_requests)
            conn.sendall(_frame(dev, 0, struct.pack("<I", n)))
            time.sleep(0.05)  # keep totals inside the 30s test budget
        elif pkt_id == P.PKT_REQUEST_CONTROLLER_DATA:
            conn.sendall(_frame(dev, 1, _fake_controller_payload()))


def test_client_polls_until_devices_appear() -> None:
    server = DetectionRacingServer()
    server.start()
    try:
        client = _make_client(server.port)
        client.connect()
        assert len(client.controllers) == 1
        assert server.count_requests >= 2
    finally:
        client.close()
        server.stop()


def test_client_waits_for_stable_count() -> None:
    server = StableCountServer()
    server.start()
    try:
        client = _make_client(server.port)
        client.connect()
        # the count settled at 3 (not 1 or 2, the too-early values)
        assert len(client.controllers) == 3
        assert DetectionRacingServer.count_requests >= 18  # 3 polls stable + window
    finally:
        client.close()
        server.stop()


def test_client_handshake_and_readout() -> None:
    server = FakeSdkServer()
    server.start()
    try:
        client = _make_client(server.port)
        client.connect()
        controllers = client.controllers
        assert len(controllers) == 1
        controller = controllers[0]
        assert controller.index == 0
        assert controller.name == "Test Mouse"
        assert controller.vendor == "ACME"
        assert controller.led_count == 3
        assert controller.zones[0].name == "Mouse Zone"
        assert controller.zones[0].leds_count == 3
    finally:
        if "client" in locals():
            client.close()
        server.stop()


def test_client_update_frame_round_trip() -> None:
    server = FakeSdkServer()
    server.start()
    client = _make_client(server.port)
    try:
        client.connect()
        client.update_leds(0, [(10, 20, 30), (10, 20, 30), (10, 20, 30)])
        # give the fake server's thread a moment to record the frame
        for _ in range(50):
            if server.updates:
                break
            threading.Event().wait(0.02)
        assert len(server.updates) == 1
        dev, payload = server.updates[0]
        assert dev == 0
        count = struct.unpack_from("<H", payload, 4)[0]
        assert count == 3
        assert struct.unpack_from("<I", payload, 6)[0] == (10 | 20 << 8 | 30 << 16)
    finally:
        client.close()
        server.stop()


def test_client_resize_zone_round_trip() -> None:
    server = FakeSdkServer()
    server.start()
    client = _make_client(server.port)
    try:
        client.connect()
        client.resize_zone(0, 2, 60)
        for _ in range(50):
            if server.resize_calls:
                break
            threading.Event().wait(0.02)
        assert server.resize_calls == [(0, 2, 60)]
    finally:
        client.close()
        server.stop()


def test_client_rejects_wrong_port() -> None:
    with pytest.raises(OSError):
        OrgbClient(port=1, timeout=0.5).connect()


class NotifyingServer(FakeSdkServer):
    """Pushes DEVICE_LIST_UPDATED on its own: right after SETCUSTOMMODE, and
    (when armed) just BEFORE the next controller-data reply."""

    notice_before_data = False

    def run(self) -> None:
        try:
            conn, _ = self._srv.accept()
        except OSError:
            return
        while self._running:
            head = self._recv_exact(conn, 16)
            if head is None:
                break
            _, dev, pkt_id, size = struct.unpack("<4sIII", head)
            self._recv_exact(conn, size) if size else None
            if pkt_id == P.PKT_REQUEST_PROTOCOL_VERSION:
                conn.sendall(_frame(dev, 40, struct.pack("<I", 5)))
            elif pkt_id == P.PKT_REQUEST_CONTROLLER_COUNT:
                conn.sendall(_frame(dev, 0, struct.pack("<I", 1)))
            elif pkt_id == P.PKT_REQUEST_CONTROLLER_DATA:
                if self.notice_before_data:
                    conn.sendall(_frame(0, P.PKT_DEVICE_LIST_UPDATED, b""))
                conn.sendall(_frame(dev, 1, _fake_controller_payload()))
            elif pkt_id == P.PKT_RGB_SETCUSTOMMODE:
                conn.sendall(_frame(0, P.PKT_DEVICE_LIST_UPDATED, b""))
        conn.close()


def _quick_client(port: int) -> OrgbClient:
    # settle_s=0: only the three stable polls (~3 s) instead of the 15 s
    # cold-start window, so these tests stay well inside the 30 s budget
    return OrgbClient(port=port, timeout=2.0, settle_s=0.0)


def test_poll_notifications_reports_device_list_updated() -> None:
    server = NotifyingServer()
    server.start()
    client = _quick_client(server.port)
    try:
        client.connect()
        assert client.poll_notifications() == set()  # nothing pushed yet
        client.set_custom_mode(0)  # the fake answers with a list-changed notice
        seen: set[int] = set()
        for _ in range(100):
            seen |= client.poll_notifications()
            if seen:
                break
            threading.Event().wait(0.02)
        assert seen == {P.PKT_DEVICE_LIST_UPDATED}
        assert client.poll_notifications() == set()  # reported once, then cleared
    finally:
        client.close()
        server.stop()


def test_notice_skipped_during_a_request_is_not_lost() -> None:
    server = NotifyingServer()
    server.start()
    client = _quick_client(server.port)
    try:
        client.connect()
        server.notice_before_data = True
        controller = client.read_controller(0)  # skips the notice to get its reply
        assert controller.name == "Test Mouse"
        assert controller.index == 0
        assert P.PKT_DEVICE_LIST_UPDATED in client.poll_notifications()
    finally:
        client.close()
        server.stop()


class NoDevicesServer(DetectionRacingServer):
    """A PC with no RGB hardware: the count is 0 for good."""

    def _serve_one(self, conn: socket.socket, head: bytes) -> None:
        _, dev, pkt_id, size = struct.unpack("<4sIII", head)
        self._recv_exact(conn, size) if size else None
        if pkt_id == P.PKT_REQUEST_PROTOCOL_VERSION:
            conn.sendall(_frame(dev, 40, struct.pack("<I", 6)))
        elif pkt_id == P.PKT_REQUEST_CONTROLLER_COUNT:
            conn.sendall(_frame(dev, 0, struct.pack("<I", 0)))


def test_client_accepts_zero_devices_without_waiting_for_the_deadline() -> None:
    server = NoDevicesServer()
    server.start()
    try:
        client = OrgbClient(
            port=server.port, timeout=2.0, settle_s=0.0, empty_grace_s=0.0
        )
        started = time.monotonic()
        client.connect()
        # three stable polls (~3 s), not the 90 s detection deadline
        assert time.monotonic() - started < 10.0
        assert client.controllers == []
    finally:
        client.close()
        server.stop()
