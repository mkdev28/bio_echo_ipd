"""
test_esp32_c3_support.py — Unit & integration tests for single ESP32-C3
(plain-text/CSV & binary) alongside dual Arduino Uno R4 support.
"""

import importlib.util
from pathlib import Path
from types import SimpleNamespace
import numpy as np
import pytest

from chordspy.tensionbudget.config import TBConfig

REPO_ROOT = Path(__file__).resolve().parents[3]


def _load_module_from_path(name: str, rel_path: str):
    spec = importlib.util.spec_from_file_location(name, REPO_ROOT / rel_path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class _FakeSerialStream:
    """In-memory fake pyserial.Serial for testing board probing and reading."""

    def __init__(self, port, baudrate=230400, timeout=0.5, rx_chunks=None, whoru_reply=b""):
        self.port = port
        self.baudrate = baudrate
        self.timeout = timeout
        self.is_open = True
        self._rx = bytearray()
        if rx_chunks:
            for c in rx_chunks:
                self._rx.extend(c)
        self._whoru_reply = whoru_reply
        self.written = []

    @property
    def in_waiting(self):
        return len(self._rx)

    def reset_input_buffer(self):
        pass

    def reset_output_buffer(self):
        pass

    def flushInput(self):
        pass

    def flushOutput(self):
        pass

    def write(self, data: bytes):
        self.written.append(data)
        if data.startswith(b"WHORU") and self._whoru_reply:
            self._rx.extend(self._whoru_reply)

    def read(self, size=1):
        if not self._rx:
            return b""
        n = min(size, len(self._rx))
        out = bytes(self._rx[:n])
        del self._rx[:n]
        return out

    def readline(self):
        nl = self._rx.find(b"\n")
        if nl == -1:
            out = bytes(self._rx)
            self._rx.clear()
            return out
        out = bytes(self._rx[: nl + 1])
        del self._rx[: nl + 1]
        return out

    def close(self):
        self.is_open = False


class _FakeOutlet:
    def __init__(self):
        self.samples = []

    def push_sample(self, sample):
        self.samples.append(sample)


class TestTBConfigBoardProfiles:
    def test_esp32_c3_and_uno_r4_profiles(self):
        esp = TBConfig.get_board_profile("ESP32-C3")
        uno = TBConfig.get_board_profile("UNO-R4")

        assert esp["sampling_rate"] == 500
        assert esp["resolution_bits"] == 12
        assert esp["baud_rate"] == 230400
        assert esp["protocol"] == "plain_text"
        assert esp["num_raw_channels"] == 1

        assert uno["sampling_rate"] == 500
        assert uno["resolution_bits"] == 14
        assert uno["num_raw_channels"] == 6

    def test_unused_channel_indices_respects_channel_count(self):
        assert TBConfig.unused_channel_indices(num_channels=1) == []
        assert TBConfig.unused_channel_indices(num_channels=6) == [2, 3, 4, 5]


class TestStartLslStreamESP32C3:
    @pytest.fixture
    def bridge(self):
        return _load_module_from_path("start_lsl_stream_test", "start_lsl_stream.py")

    def test_parse_plain_text_line(self, bridge):
        assert bridge.parse_plain_text_line("2048\r\n") == [2048.0]
        assert bridge.parse_plain_text_line("2048.5, 1950\n") == [2048.5, 1950.0]
        assert bridge.parse_plain_text_line("2048,\n") == [2048.0]
        assert bridge.parse_plain_text_line("ESP-ROM:esp32c3-api1") is None
        assert bridge.parse_plain_text_line("rst:0x1 (POWERON)") is None
        assert bridge.parse_plain_text_line("") is None

    def test_detect_plain_text_columns(self, bridge):
        assert bridge.detect_plain_text_columns(b"2010\r\n2024\r\n2030\r\n") == 1
        assert bridge.detect_plain_text_columns(b"2010,1980\n2024,1990\n2030,2000\n") == 2
        # Binary Chords frame must not be mistaken for plain text
        binary_pkt = bytes([0xC7, 0x7C, 1] + [0x08, 0x00] * 6 + [0x01])
        assert bridge.detect_plain_text_columns(binary_pkt) is None

    def test_detect_binary_packet_length(self, bridge):
        pkt6 = bytes([0xC7, 0x7C, 0] + [0x10, 0x00] * 6 + [0x01])
        pkt1 = bytes([0xC7, 0x7C, 0] + [0x08, 0x00] * 1 + [0x01])
        assert bridge.detect_binary_packet_length(pkt6 * 2) == 16
        assert bridge.detect_binary_packet_length(pkt1 * 2) == 6

    def test_auto_detect_ports_single_vs_dual(self, bridge, monkeypatch):
        esp_port = SimpleNamespace(device="COM4", description="USB JTAG/serial debug unit", hwid="USB VID:PID=303A:1001")
        uno_l = SimpleNamespace(device="COM6", description="Arduino UNO R4 Minima", hwid="USB VID:PID=2341:0069")
        uno_r = SimpleNamespace(device="COM7", description="Arduino UNO R4 Minima", hwid="USB VID:PID=2341:0069")

        monkeypatch.setattr(bridge.serial.tools.list_ports, "comports", lambda: [esp_port])
        topo_single = bridge.auto_detect_ports(mode="auto")
        assert topo_single["mode"] == "single"
        assert topo_single["port"] == "COM4"
        assert topo_single["hints"]["COM4"] == "ESP32-C3"

        monkeypatch.setattr(bridge.serial.tools.list_ports, "comports", lambda: [uno_l, uno_r])
        topo_dual = bridge.auto_detect_ports(mode="auto")
        assert topo_dual["mode"] == "dual"
        assert topo_dual["left"] == "COM6"
        assert topo_dual["right"] == "COM7"

        # Passing same port twice must degrade safely to single mode
        topo_same = bridge.auto_detect_ports(mode="auto", left_req="COM4", right_req="COM4")
        assert topo_same["mode"] == "single"
        assert topo_same["port"] == "COM4"

    def test_connect_board_plain_text_esp32c3(self, bridge, monkeypatch):
        fake = _FakeSerialStream("COM4", rx_chunks=[b"2048\r\n2052\r\n2060\r\n"])
        monkeypatch.setattr(bridge.serial, "Serial", lambda port, baudrate, timeout: fake)
        monkeypatch.setattr(bridge.time, "sleep", lambda _: None)

        res = bridge.connect_board("COM4", baudrates=[230400], port_hint="ESP32-C3")
        assert res is not None
        ser, info = res
        assert info["board"] == "ESP32-C3"
        assert info["protocol"] == "plain_text"
        assert info["resolution"] == 12
        assert info["sampling_rate"] == 500
        assert info["num_channels"] == 1
        ser.close()

    def test_connect_board_binary_uno_r4(self, bridge, monkeypatch):
        pkt = bytes([0xC7, 0x7C, 1] + [0x20, 0x00] * 6 + [0x01])
        fake = _FakeSerialStream("COM6", rx_chunks=[pkt * 3])
        monkeypatch.setattr(bridge.serial, "Serial", lambda port, baudrate, timeout: fake)
        monkeypatch.setattr(bridge.time, "sleep", lambda _: None)

        res = bridge.connect_board("COM6", baudrates=[230400], port_hint="UNO-R4")
        assert res is not None
        ser, info = res
        assert info["board"] == "UNO-R4"
        assert info["protocol"] == "chords_binary"
        assert info["resolution"] == 14
        assert info["num_channels"] == 6
        ser.close()

    def test_single_board_reader_thread_mirrors_plain_text(self, bridge):
        class _StopAfterReadSerial(_FakeSerialStream):
            def read(self, size=1):
                data = super().read(size)
                if not self._rx:
                    bridge.running = False
                return data

        fake = _StopAfterReadSerial("COM4", rx_chunks=[b"2048\r\n2100\r\n"])
        outlet = _FakeOutlet()
        bridge.running = True
        bridge.packet_counters = {"left": 0, "right": 0}
        binfo = {"board": "ESP32-C3", "protocol": "plain_text", "packet_length": 0, "num_channels": 1}

        bridge.single_board_reader_thread(fake, binfo, outlet, left_pin=0, right_pin=None, mirror=True)
        assert outlet.samples == [[2048.0, 2048.0], [2100.0, 2100.0]]
        bridge.running = True


class TestChordsUSBPlainText:
    def test_chords_usb_supports_esp32c3_plain_text(self, monkeypatch):
        mod = _load_module_from_path("real_chords_serial", "chordspy/chords_serial.py")
        Chords_USB = mod.Chords_USB

        assert "ESP32-C3" in Chords_USB.supported_boards
        assert Chords_USB.supported_boards["ESP32-C3"]["resolution"] == 12
        assert Chords_USB.supported_boards["ESP32-C3"]["sampling_rate"] == 500

        fake = _FakeSerialStream("COM4", rx_chunks=[b"2001\r\n2048\r\n2099\r\n"])
        monkeypatch.setattr(mod.serial, "Serial", lambda port, baudrate, timeout=1: fake)

        usb = Chords_USB()
        assert usb.connect_hardware("COM4", 230400) is True
        assert usb.board == "ESP32-C3"
        assert usb.stream_format == "plain_text"
        assert usb.num_channels == 1
        assert usb.resolution == 12

        # Feed another sample line and verify read_data parses it cleanly
        fake._rx.extend(b"2222\r\n")
        usb.read_data()
        assert usb.data[0, -1] == pytest.approx(2222.0)


class TestTensionBudgetAppSingleChannelSupport:
    def test_single_channel_lsl_chunk_and_metadata(self, monkeypatch):
        try:
            from PyQt5.QtWidgets import QApplication
            from chordspy.tensionbudget_app import TensionBudgetApp
        except ImportError as e:
            pytest.skip(f"Skipping PyQt5 test: {e}")

        _ = QApplication.instance() or QApplication([])
        win = TensionBudgetApp()
        win.mode = "live"
        win.stream_active = True

        class _FakeChild:
            def __init__(self, vals=None, empty=False):
                self._vals = vals or {}
                self._empty = empty

            def empty(self):
                return self._empty

            def child(self, key):
                return self._vals.get(key, _FakeChild(empty=True))

            def child_value(self, key):
                return self._vals.get(key, "")

        fake_desc = _FakeChild({
            "resinfo": _FakeChild({"resolution": "12"}),
            "hardware": _FakeChild({"board": "ESP32-C3", "channels_mode": "single_mirrored"}),
        })
        fake_info = SimpleNamespace(
            channel_count=lambda: 1,
            nominal_srate=lambda: 500.0,
            desc=lambda: fake_desc,
            name=lambda: "Chords-Python",
        )
        win._apply_lsl_hardware_metadata(fake_info)
        assert win.resolution_bits == 12
        assert win.detected_board == "ESP32-C3"
        assert win.channels_mode == "single_mirrored"

        # Simulate 1-channel LSL stream samples arriving in update_loop
        win.inlet = SimpleNamespace(
            pull_chunk=lambda timeout=0.0, max_samples=40: ([[2048.0], [2060.0], [2072.0]], [0.0, 0.002, 0.004])
        )
        win.update_loop()
        assert np.allclose(win.raw_left[-3:], [2048.0, 2060.0, 2072.0])
        assert np.allclose(win.raw_right[-3:], [2048.0, 2060.0, 2072.0])
