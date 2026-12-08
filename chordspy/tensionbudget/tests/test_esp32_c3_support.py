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
        esp_ble = TBConfig.get_board_profile("ESP32-C3-BLE")
        uno = TBConfig.get_board_profile("UNO-R4")

        assert esp["sampling_rate"] == 500
        assert esp["resolution_bits"] == 12
        assert esp["baud_rate"] == 230400
        assert esp["protocol"] == "plain_text"
        assert esp["num_raw_channels"] == 2

        assert esp_ble["sampling_rate"] == 500
        assert esp_ble["resolution_bits"] == 12
        assert esp_ble["protocol"] == "ble"
        assert esp_ble["num_raw_channels"] == 2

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

    def test_single_board_reader_thread_dual_channel_csv_and_record(self, bridge, tmp_path):
        class _StopAfterReadSerial(_FakeSerialStream):
            def read(self, size=1):
                data = super().read(size)
                if not self._rx:
                    bridge.running = False
                return data

        csv_out = tmp_path / "esp32_2ch.csv"
        rec = bridge.DirectCSVRecorder(str(csv_out), board="ESP32-C3", protocol="plain_text", sampling_rate=500, resolution=12)
        fake = _StopAfterReadSerial("COM4", rx_chunks=[b"1650,1420\r\n1710,1390\r\n"])
        outlet = _FakeOutlet()
        bridge.running = True
        bridge.packet_counters = {"left": 0, "right": 0}
        binfo = {"board": "ESP32-C3", "protocol": "plain_text", "packet_length": 0, "num_channels": 2}

        bridge.single_board_reader_thread(fake, binfo, outlet, left_pin=0, right_pin=1, mirror=True, recorder=rec)
        rec.close()
        bridge.running = True

        assert outlet.samples == [[1650.0, 1420.0], [1710.0, 1390.0]]
        lines = csv_out.read_text(encoding="utf-8").splitlines()
        assert any("Channel1,Channel2" in ln for ln in lines)
        assert "1650.0" in lines[-2] and "1420.0" in lines[-2]
        assert "1710.0" in lines[-1] and "1390.0" in lines[-1]

    def test_open_serial_port_disables_dtr_rts_before_open(self, bridge, monkeypatch):
        events = []

        class _DeferredSerial:
            def __init__(self):
                self.port = None
                self.baudrate = None
                self.timeout = None
                self._dtr = True
                self._rts = True

            @property
            def dtr(self):
                return self._dtr

            @dtr.setter
            def dtr(self, val):
                self._dtr = val
                events.append(("dtr", val))

            @property
            def rts(self):
                return self._rts

            @rts.setter
            def rts(self, val):
                self._rts = val
                events.append(("rts", val))

            def open(self):
                events.append(("open", self._dtr, self._rts))

        monkeypatch.setattr(bridge.serial, "Serial", _DeferredSerial)
        ser = bridge.open_serial_port("COM14", 230400, non_resetting=True)
        assert ser.port == "COM14"
        assert ("open", False, False) in events

    def test_connect_board_recovers_from_usb_boot(self, bridge, monkeypatch):
        class _UsbBootSerial(_FakeSerialStream):
            def __init__(self, port, baudrate=230400, timeout=0.5):
                super().__init__(port, baudrate=baudrate, timeout=timeout, rx_chunks=[b"boot:0x0 (USB_BOOT)\r\nwait usb download\r\n"])
                self.dtr = True
                self.rts = True

            def __setattr__(self, name, value):
                super().__setattr__(name, value)
                if name == "rts" and value is False and getattr(self, "dtr", True) is False:
                    # Simulate board booting from flash after clean RTS reset pulse
                    self._rx.extend(b"1620,1410\r\n1630,1415\r\n")

        monkeypatch.setattr(bridge.serial, "Serial", lambda port, baudrate, timeout: _UsbBootSerial(port, baudrate, timeout))
        monkeypatch.setattr(bridge.time, "sleep", lambda _: None)

        res = bridge.connect_board("COM14", baudrates=[230400], port_hint="ESP32-C3")
        assert res is not None
        ser, info = res
        assert info["board"] == "ESP32-C3"
        assert info["num_channels"] == 2
        ser.close()


class TestChordsBLEESP32C3:
    def test_ble_unpacks_dual_channel_esp32c3_and_detects_drops(self):
        mod = _load_module_from_path("real_chords_ble", "chordspy/chords_ble.py")
        Chords_BLE = mod.Chords_BLE

        assert Chords_BLE.is_supported_device(SimpleNamespace(name="TensionBudget-ESP32C3", metadata={}))
        assert Chords_BLE.is_supported_device(SimpleNamespace(name="NPG-Lite", metadata={}))
        assert Chords_BLE.is_supported_device(SimpleNamespace(name=None, metadata={"uuids": [Chords_BLE.SERVICE_UUID]}))

        received = []
        ble = Chords_BLE(sample_callback=lambda ch, cnt: received.append((ch, cnt)))

        # Build a 10-sample ESP32-C3 BLE notification (50 bytes: counter + 2x int16 BE)
        pkt = bytearray()
        for i in range(10):
            counter = i if i < 5 else i + 2  # Intentional 2-sample gap at index 5
            left = 1500 + i * 10
            right = 1800 - i * 5
            pkt.append(counter)
            pkt.extend(int(left).to_bytes(2, "big", signed=True))
            pkt.extend(int(right).to_bytes(2, "big", signed=True))

        ble.notification_handler(None, pkt)
        assert ble.num_channels == 2
        assert len(received) == 10
        assert received[0] == ([1500.0, 1800.0], 0)
        assert received[9] == ([1590.0, 1755.0], 11)
        assert ble.total_missing_samples == 2

    def test_ble_still_supports_3ch_npg_lite(self):
        mod = _load_module_from_path("real_chords_ble_3ch", "chordspy/chords_ble.py")
        Chords_BLE = mod.Chords_BLE

        received = []
        ble = Chords_BLE(sample_callback=lambda ch, cnt: received.append((ch, cnt)))
        pkt = bytearray()
        for i in range(10):
            pkt.append(i)
            pkt.extend((100 + i).to_bytes(2, "big", signed=True))
            pkt.extend((200 + i).to_bytes(2, "big", signed=True))
            pkt.extend((300 + i).to_bytes(2, "big", signed=True))

        ble.notification_handler(None, pkt)
        assert ble.num_channels == 3
        assert len(received) == 10
        assert received[0] == ([100.0, 200.0, 300.0], 0)

    def test_ble_unpacks_trapezius_emg_20byte_little_endian_packet(self):
        mod = _load_module_from_path("real_chords_ble_20b", "chordspy/chords_ble.py")
        Chords_BLE = mod.Chords_BLE

        assert Chords_BLE.is_supported_device(SimpleNamespace(name="TRAPEZIUS_EMG", metadata={}))

        received = []
        ble = Chords_BLE(sample_callback=lambda ch, cnt: received.append((ch, cnt)))
        raw_20b = bytes.fromhex("EE073B03FC073B03F8073C03D9073C03AC073A03")

        ble.notification_handler(None, raw_20b)
        assert ble.packet_format == "raw_le_no_counter"
        assert ble.num_channels == 2
        assert len(received) == 5
        assert received[0] == ([2030.0, 827.0], None)
        assert received[4] == ([1964.0, 826.0], None)

    def test_ble_last_device_cache_roundtrip(self, tmp_path, monkeypatch):
        mod = _load_module_from_path("real_chords_ble_cache", "chordspy/chords_ble.py")
        Chords_BLE = mod.Chords_BLE
        monkeypatch.setattr(Chords_BLE, "CACHE_PATH", tmp_path / "ble_cache.json")

        assert Chords_BLE.get_last_device() is None
        Chords_BLE.save_last_device("44:B1:76:5E:FD:92", "TB-ESP32C3")
        cached = Chords_BLE.get_last_device()
        assert cached == {"address": "44:B1:76:5E:FD:92", "name": "TB-ESP32C3"}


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

    def test_embedded_ble_direct_mode_drains_separate_channels(self):
        try:
            from PyQt5.QtWidgets import QApplication
            from chordspy.tensionbudget_app import TensionBudgetApp
        except ImportError as e:
            pytest.skip(f"Skipping PyQt5 test: {e}")

        _ = QApplication.instance() or QApplication([])
        win = TensionBudgetApp()
        win.mode = "live"
        win.stream_active = True
        win._direct_mode = "ble"
        win._direct_samples.extend([(1578.0, 760.0), (1600.0, 790.0), (1620.0, 810.0)])

        win.update_loop()
        assert np.allclose(win.raw_left[-3:], [1578.0, 1600.0, 1620.0])
        assert np.allclose(win.raw_right[-3:], [760.0, 790.0, 810.0])
        assert len(win._direct_samples) == 0

    def test_embedded_usb_direct_mode_drains_separate_channels(self):
        try:
            from PyQt5.QtWidgets import QApplication
            from chordspy.tensionbudget_app import TensionBudgetApp
        except ImportError as e:
            pytest.skip(f"Skipping PyQt5 test: {e}")

        _ = QApplication.instance() or QApplication([])
        win = TensionBudgetApp()
        win.mode = "live"
        win.stream_active = True
        win._direct_mode = "usb"
        win._direct_samples.extend([(1650.0, 1410.0), (1665.0, 1425.0)])

        win.update_loop()
        assert np.allclose(win.raw_left[-2:], [1650.0, 1665.0])
        assert np.allclose(win.raw_right[-2:], [1410.0, 1425.0])
        assert len(win._direct_samples) == 0
