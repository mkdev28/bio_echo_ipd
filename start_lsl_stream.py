"""
start_lsl_stream.py — Unified USB & BLE Bridge for TensionBudget
================================================================
Supports ALL three hardware setups and streams a synchronized 2-channel 500 Hz
bilateral EMG stream over Lab Streaming Layer (`Chords-Python`, `EMG_Bilateral`):

  1. Single ESP32-C3 over USB Serial (500 Hz, 12-bit, 230400 baud):
       - Dual-channel CSV (`left,right\\n` from GPIO0 & GPIO1) -> Ch 0 = Left, Ch 1 = Right
       - Single-channel CSV (`val\\n`) -> mirrored unless `--no-mirror`
       - Or Chords binary packet protocol (`0xC7 0x7C ... 0x01`)
  2. Single ESP32-C3 over Bluetooth Low Energy (BLE, 500 Hz, 12-bit):
       - Connects via the ESP32-C3 onboard Bluetooth antenna (`TensionBudget-ESP32C3`)
       - Unpacks 10x 2-channel samples per GATT notification (50 Hz packets = 500 Hz)
  3. Dual Arduino Uno R4 over USB Serial (500 Hz, 14-bit, 230400 baud):
       - Left Arduino (Pin A2) -> Ch 0, Right Arduino (Pin A2) -> Ch 1

Optional `--record` writes raw 500 Hz dual-channel samples directly to CSV.

Run from repo root (with .venv active):
    python start_lsl_stream.py
    python start_lsl_stream.py --port COM4
    python start_lsl_stream.py --ble
    python start_lsl_stream.py --ble --ble-address AA:BB:CC:DD:EE:FF --record
    python start_lsl_stream.py --left COM6 --right COM7
"""

import argparse
import asyncio
import csv
from datetime import datetime
import re
import sys
import threading
import time
import serial
import serial.tools.list_ports

# ── USER CONFIGURATION ────────────────────────────────────────────────────────
DEFAULT_LEFT_PORT   = "AUTO"
DEFAULT_RIGHT_PORT  = "AUTO"
DEFAULT_BINARY_PIN  = 2          # Analog Pin A2 -> raw packet slot index 2 (Uno R4)
DEFAULT_TEXT_PIN    = 0          # First column on ESP32-C3 plain-text stream
BAUDRATES           = [230400, 115200]
# ──────────────────────────────────────────────────────────────────────────────

# ── LSL Import ────────────────────────────────────────────────────────────────
try:
    from pylsl import StreamInfo, StreamOutlet
except ImportError:
    print("ERROR: pylsl is not installed. Run: pip install pylsl")
    sys.exit(1)

# ── Protocol constants (Chords USB packet format) ─────────────────────────────
SYNC1      = 0xC7
SYNC2      = 0x7C
END_BYTE   = 0x01
HEADER_LEN = 3       # 2 sync bytes + 1 counter byte

SUPPORTED_BOARDS = {
    "UNO-R4":       {"sampling_rate": 500, "num_channels": 6,  "resolution": 14, "protocol": "chords_binary"},
    "UNO-R3":       {"sampling_rate": 250, "num_channels": 6,  "resolution": 10, "protocol": "chords_binary"},
    "MEGA-2560-R3": {"sampling_rate": 250, "num_channels": 16, "resolution": 10, "protocol": "chords_binary"},
    "ESP32-C3":     {"sampling_rate": 500, "num_channels": 2,  "resolution": 12, "protocol": "plain_text"},
    "ESP32C3":      {"sampling_rate": 500, "num_channels": 2,  "resolution": 12, "protocol": "plain_text"},
    "NPG-LITE":     {"sampling_rate": 500, "num_channels": 3,  "resolution": 12, "protocol": "chords_binary"},
}

_NUMERIC_LINE_RE = re.compile(r"^[+-]?\d+(?:\.\d+)?(?:[\s,;]+[+-]?\d+(?:\.\d+)?)*$")

# Shared state to synchronize samples between two boards (dual mode) & monitor rates
latest_samples = {"left": 0.0, "right": 0.0}
running = True
packet_counters = {"left": 0, "right": 0}


class DirectCSVRecorder:
    """Lightweight 500 Hz raw CSV logger for CLI bridge runs (`--record`)."""

    def __init__(self, path: str, board: str, protocol: str, sampling_rate: int, resolution: int):
        self.path = path
        self.board = board
        self.protocol = protocol
        self.sampling_rate = sampling_rate
        self.resolution = resolution
        self.sample_index = 0
        self.t0 = None
        self._lock = threading.Lock()
        self._file = open(path, "w", newline="", encoding="utf-8")
        self._writer = csv.writer(self._file)
        self._file.write("# TensionBudget Session Recording\n")
        self._file.write(f"# Board: {board}\n")
        self._file.write(f"# Protocol: {protocol}\n")
        self._file.write(f"# Sampling Rate: {sampling_rate} Hz\n")
        self._file.write(f"# Resolution: {resolution} bits\n")
        self._file.write("# Channels: 2\n")
        self._file.write("# Channel Map: {'left': 0, 'right': 1}\n")
        self._writer.writerow(["Sample_Index", "Timestamp_s", "Arduino_Counter", "Channel1", "Channel2"])

    def write_sample(self, left_val: float, right_val: float, hw_counter: int | None = None):
        with self._lock:
            now = time.perf_counter()
            if self.t0 is None:
                self.t0 = now
            self.sample_index += 1
            rel_t = now - self.t0
            c_val = hw_counter if hw_counter is not None else ""
            self._writer.writerow([
                self.sample_index,
                f"{rel_t:.6f}",
                c_val,
                round(float(left_val), 3),
                round(float(right_val), 3),
            ])
            if self.sample_index % 500 == 0:
                self._file.flush()

    def close(self):
        with self._lock:
            if self._file and not self._file.closed:
                self._file.flush()
                self._file.close()


def parse_plain_text_line(line: str) -> list[float] | None:
    """Parse a plain-text / CSV serial line into a list of floats, or None if invalid."""
    if not line:
        return None
    stripped = line.strip().rstrip(",;")
    if not stripped or not _NUMERIC_LINE_RE.match(stripped):
        return None
    try:
        return [float(tok) for tok in re.split(r"[\s,;]+", stripped) if tok]
    except ValueError:
        return None


def detect_plain_text_columns(sample_bytes: bytes) -> int | None:
    """Return column count if sample_bytes contains >=2 valid numeric CSV lines, else None."""
    if not sample_bytes or bytes([SYNC1, SYNC2]) in sample_bytes:
        return None
    text = sample_bytes.decode("utf-8", errors="ignore")
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    candidate_lines = lines[1:-1] if len(lines) >= 4 else lines
    valid_rows = [row for ln in candidate_lines if (row := parse_plain_text_line(ln)) is not None]
    if len(valid_rows) >= 2:
        counts = [len(r) for r in valid_rows]
        return max(set(counts), key=counts.count)
    return None


def detect_binary_packet_length(sample_bytes: bytes, default_channels: int = 6) -> int:
    """Infer Chords binary packet length from consecutive sync markers if possible."""
    sync = bytes([SYNC1, SYNC2])
    first = sample_bytes.find(sync)
    if first != -1:
        second = sample_bytes.find(sync, first + HEADER_LEN + 2)
        if second != -1:
            candidate_len = second - first
            if candidate_len >= HEADER_LEN + 3 and (candidate_len - HEADER_LEN - 1) % 2 == 0:
                if sample_bytes[first + candidate_len - 1] in (END_BYTE, 0x0D, 0x0A):
                    return candidate_len
    return (2 * default_channels) + HEADER_LEN + 1


def classify_port_hardware(port_info) -> str | None:
    """Return 'ESP32-C3' or 'UNO-R4' hint based on USB VID/PID or OS port description."""
    desc = (getattr(port_info, "description", "") or "").upper()
    hwid = (getattr(port_info, "hwid", "") or "").upper()
    combined = f"{desc} {hwid}"
    if any(tok in combined for tok in ("ESP32", "ESPRESSIF", "VID_303A", "303A:", "USB JTAG")):
        return "ESP32-C3"
    if any(tok in combined for tok in ("UNO R4", "ARDUINO", "VID_2341", "2341:")):
        return "UNO-R4"
    return None


def list_hardware_ports():
    """Discover non-Bluetooth/non-modem USB serial ports."""
    all_ports = serial.tools.list_ports.comports()
    candidates = []
    for p in all_ports:
        desc = (p.description or "").upper()
        hwid = (p.hwid or "").upper()
        if "BLUETOOTH" not in desc and "MODEM" not in desc and "BTPROPERTIES" not in hwid:
            candidates.append(p)
    return candidates


def auto_detect_ports(
    mode: str = "auto",
    port_req: str | None = None,
    left_req: str = "AUTO",
    right_req: str = "AUTO",
) -> dict:
    """Resolve hardware serial port(s) and acquisition topology ('single' vs 'dual')."""
    candidates = list_hardware_ports()
    port_hints = {p.device: classify_port_hardware(p) for p in candidates}

    if mode == "single" or port_req is not None:
        chosen = port_req or (candidates[0].device if candidates else None)
        if not chosen:
            return {"mode": "none", "hints": port_hints}
        return {"mode": "single", "port": chosen, "hints": port_hints}

    if left_req != "AUTO" and right_req != "AUTO":
        if left_req == right_req:
            print(f"Notice: --left and --right both specify {left_req}; running in single-board mode.")
            return {"mode": "single", "port": left_req, "hints": port_hints}
        return {"mode": "dual", "left": left_req, "right": right_req, "hints": port_hints}

    if not candidates:
        return {"mode": "none", "hints": port_hints}

    print(f"Discovered {len(candidates)} compatible hardware serial device(s):")
    for idx, p in enumerate(candidates, start=1):
        hint = port_hints.get(p.device)
        hint_str = f" [Detected: {hint}]" if hint else ""
        print(f"   [{idx}] Device Port: {p.device} | Description: {p.description}{hint_str}")

    if mode == "dual":
        if len(candidates) < 2 and (left_req == "AUTO" or right_req == "AUTO"):
            print("\nERROR: --mode dual requires TWO distinct hardware serial ports.")
            return {"mode": "none", "hints": port_hints}
        left_port = candidates[0].device if left_req == "AUTO" else left_req
        right_port = candidates[1].device if right_req == "AUTO" else right_req
        return {"mode": "dual", "left": left_port, "right": right_port, "hints": port_hints}

    if len(candidates) == 1 and left_req == "AUTO" and right_req == "AUTO":
        return {"mode": "single", "port": candidates[0].device, "hints": port_hints}

    left_port = candidates[0].device if left_req == "AUTO" else left_req
    if right_req == "AUTO":
        other = next((c.device for c in candidates if c.device != left_port), None)
        if other is None:
            return {"mode": "single", "port": left_port, "hints": port_hints}
        right_port = other
    else:
        right_port = right_req

    if left_port == right_port:
        return {"mode": "single", "port": left_port, "hints": port_hints}
    return {"mode": "dual", "left": left_port, "right": right_port, "hints": port_hints}


def open_serial_port(
    port: str,
    baudrate: int,
    timeout: float = 0.5,
    non_resetting: bool = True,
) -> serial.Serial:
    """
    Open a serial port without asserting DTR/RTS when possible so ESP32-C3
    USB-Serial/JTAG does not get strapped into boot:0x0 (USB_BOOT).
    """
    if non_resetting:
        try:
            ser = serial.Serial()
            ser.port = port
            ser.baudrate = baudrate
            ser.timeout = timeout
            ser.dtr = False
            ser.rts = False
            ser.open()
            return ser
        except TypeError:
            pass
    ser = serial.Serial(port, baudrate=baudrate, timeout=timeout)
    for attr in ("dtr", "rts"):
        try:
            setattr(ser, attr, False)
        except Exception:
            pass
    return ser


def _recover_from_usb_boot(ser: serial.Serial) -> bytes:
    """Attempt a flash-boot reset (DTR=0, RTS pulse) if ESP32-C3 is stuck in USB_BOOT."""
    try:
        ser.dtr = False
        ser.rts = True
        time.sleep(0.1)
        ser.rts = False
        time.sleep(1.2)
        waiting = getattr(ser, "in_waiting", 0) or 128
        return ser.read(max(waiting, 128))
    except Exception:
        return b""


def connect_board(
    port: str,
    baudrates: list[int] | None = None,
    port_hint: str | None = None,
) -> tuple[serial.Serial, dict] | None:
    """Connect to an acquisition board on `port`, auto-detecting baudrate & protocol."""
    rates = baudrates or BAUDRATES
    non_resetting = port_hint == "ESP32-C3" or port_hint is None
    for baud in rates:
        ser = None
        try:
            ser = open_serial_port(port, baudrate=baud, timeout=0.5, non_resetting=non_resetting)
            if not non_resetting:
                time.sleep(1.2)
            else:
                time.sleep(0.3)
            try:
                ser.reset_input_buffer()
                ser.reset_output_buffer()
            except Exception:
                try:
                    ser.flushInput()
                    ser.flushOutput()
                except Exception:
                    pass

            time.sleep(0.25)
            waiting = 0
            try:
                waiting = ser.in_waiting
            except Exception:
                pass
            raw_test = ser.read(max(waiting, 128))

            if b"wait usb download" in raw_test or b"USB_BOOT" in raw_test:
                print(f"  [WARN] {port} is in ESP32-C3 USB_BOOT download mode; pulsing RTS for flash boot...")
                raw_test = _recover_from_usb_boot(ser)
                if b"wait usb download" in raw_test or b"USB_BOOT" in raw_test:
                    print(f"  [WARN] {port} remained in USB_BOOT! Ensure pin D9 (GPIO9) is not pulled LOW and tap RST.")

            # 1. Active Chords binary stream (0xC7 0x7C ...)
            if bytes([SYNC1, SYNC2]) in raw_test:
                pkt_len = detect_binary_packet_length(raw_test)
                num_ch = max(1, (pkt_len - HEADER_LEN - 1) // 2)
                board_name = port_hint or "UNO-R4"
                cfg = SUPPORTED_BOARDS.get(board_name, SUPPORTED_BOARDS["UNO-R4"])
                info = {
                    "board": board_name,
                    "protocol": "chords_binary",
                    "sampling_rate": cfg["sampling_rate"],
                    "num_channels": num_ch,
                    "resolution": cfg["resolution"],
                    "packet_length": pkt_len,
                    "baudrate": baud,
                }
                print(f"  [OK] Connected to {board_name} binary stream on {port} (@ {baud} baud, {num_ch} ch, {cfg['resolution']}-bit)")
                return ser, info

            # 2. Active plain-text / CSV numeric stream (ESP32-C3)
            plain_cols = detect_plain_text_columns(raw_test)
            if plain_cols is not None:
                board_name = port_hint or "ESP32-C3"
                res = 12 if board_name != "UNO-R4" else 14
                info = {
                    "board": board_name,
                    "protocol": "plain_text",
                    "sampling_rate": 500,
                    "num_channels": plain_cols,
                    "resolution": res,
                    "packet_length": 0,
                    "baudrate": baud,
                }
                print(f"  [OK] Connected to {board_name} plain-text CSV stream on {port} (@ {baud} baud, {plain_cols} ch, {res}-bit)")
                return ser, info

            # 3. Attempt WHORU handshake
            for _ in range(3):
                try:
                    ser.write(b"WHORU\n")
                except Exception:
                    pass
                time.sleep(0.12)
                resp = ser.readline().strip().decode(errors="ignore")
                if resp in SUPPORTED_BOARDS:
                    cfg = SUPPORTED_BOARDS[resp]
                    protocol = cfg["protocol"]
                    num_ch = cfg["num_channels"]
                    pkt_len = (2 * num_ch) + HEADER_LEN + 1
                    if resp in ("ESP32-C3", "ESP32C3"):
                        try:
                            ser.write(b"START\n")
                        except Exception:
                            pass
                        time.sleep(0.15)
                        peek = ser.read(max(getattr(ser, "in_waiting", 0), 96))
                        if bytes([SYNC1, SYNC2]) in peek:
                            protocol = "chords_binary"
                            pkt_len = detect_binary_packet_length(peek, default_channels=num_ch)
                            num_ch = max(1, (pkt_len - HEADER_LEN - 1) // 2)
                        else:
                            cols = detect_plain_text_columns(peek)
                            if cols:
                                protocol = "plain_text"
                                num_ch = cols
                    info = {
                        "board": resp,
                        "protocol": protocol,
                        "sampling_rate": cfg["sampling_rate"],
                        "num_channels": num_ch,
                        "resolution": cfg["resolution"],
                        "packet_length": pkt_len if protocol == "chords_binary" else 0,
                        "baudrate": baud,
                    }
                    print(f"  [OK] Connected to {resp} on {port} (@ {baud} baud, {protocol}, {num_ch} ch, {cfg['resolution']}-bit)")
                    return ser, info

                parsed = parse_plain_text_line(resp)
                if parsed is not None:
                    board_name = port_hint or "ESP32-C3"
                    info = {
                        "board": board_name,
                        "protocol": "plain_text",
                        "sampling_rate": 500,
                        "num_channels": len(parsed),
                        "resolution": 12,
                        "packet_length": 0,
                        "baudrate": baud,
                    }
                    print(f"  [OK] Connected to {board_name} plain-text stream on {port} (@ {baud} baud, {len(parsed)} ch, 12-bit)")
                    return ser, info

            ser.close()
        except Exception as e:
            if "Access is denied" in str(e) or isinstance(e, PermissionError):
                print(f"  [ERROR] {port} is busy (Access denied). Close Arduino IDE / Serial Monitor and retry.")
                return None
            if ser is not None:
                try:
                    ser.close()
                except Exception:
                    pass
            continue
    print(f"  [FAIL] Failed to open or identify acquisition board on {port}")
    return None


def _extract_binary_sample(pkt: bytes, pin_index: int, num_channels: int) -> float | None:
    """Extract unsigned 16-bit ADC value for `pin_index` from a validated Chords packet."""
    if pin_index < 0 or pin_index >= num_channels:
        return None
    hi = pkt[2 * pin_index + HEADER_LEN]
    lo = pkt[2 * pin_index + HEADER_LEN + 1]
    return float((hi << 8) | lo)


def reader_thread(
    ser: serial.Serial,
    side: str,
    push_lsl: bool,
    outlet: StreamOutlet | None,
    board_info: dict,
    pin_index: int,
    recorder: DirectCSVRecorder | None = None,
):
    """Background worker reading packets or text lines from one board in dual-board mode."""
    global latest_samples, running, packet_counters

    protocol = board_info.get("protocol", "chords_binary")
    pkt_len = board_info.get("packet_length", 16)
    num_ch = board_info.get("num_channels", 6)

    buf = bytearray()
    last_diag_print = time.time()
    stream_started = False

    try:
        while running:
            if not stream_started and time.time() - last_diag_print > 3.0:
                print(f"\n[DIAGNOSTIC - {side.upper()} ({ser.port})] Waiting for initial packets... Bytes waiting: {getattr(ser, 'in_waiting', 0)}")
                try:
                    ser.write(b"START\n")
                except Exception:
                    pass
                last_diag_print = time.time()

            try:
                waiting = ser.in_waiting or 1
            except Exception:
                waiting = 1
            raw = ser.read(waiting)
            if not raw:
                continue
            buf.extend(raw)

            if protocol == "plain_text":
                while b"\n" in buf:
                    nl_idx = buf.find(b"\n")
                    line = bytes(buf[:nl_idx]).decode("utf-8", errors="ignore")
                    del buf[: nl_idx + 1]
                    vals = parse_plain_text_line(line)
                    if not vals or pin_index >= len(vals):
                        continue
                    latest_samples[side] = vals[pin_index]
                    packet_counters[side] += 1
                    stream_started = True
                    if push_lsl and outlet:
                        l_v, r_v = latest_samples["left"], latest_samples["right"]
                        outlet.push_sample([l_v, r_v])
                        if recorder:
                            recorder.write_sample(l_v, r_v)
            else:
                while len(buf) >= pkt_len:
                    idx = buf.find(bytes([SYNC1, SYNC2]))
                    if idx == -1:
                        if not stream_started and len(buf) > 30:
                            print(f"[DIAGNOSTIC - {side.upper()}] Sync bytes C77C not found in buffer: {buf[:30].hex()}")
                        buf.clear()
                        break
                    if len(buf) < idx + pkt_len:
                        break

                    pkt = buf[idx : idx + pkt_len]
                    if pkt[0] == SYNC1 and pkt[1] == SYNC2 and pkt[-1] in (END_BYTE, 0x0D, 0x0A):
                        val = _extract_binary_sample(pkt, pin_index, num_ch)
                        if val is not None:
                            latest_samples[side] = val
                            packet_counters[side] += 1
                            stream_started = True
                            if push_lsl and outlet:
                                l_v, r_v = latest_samples["left"], latest_samples["right"]
                                outlet.push_sample([l_v, r_v])
                                if recorder:
                                    recorder.write_sample(l_v, r_v, hw_counter=pkt[2])
                        del buf[: idx + pkt_len]
                    else:
                        if not stream_started and time.time() - last_diag_print > 2.0:
                            print(f"\n[DIAGNOSTIC - {side.upper()}] Packet validation failed! Full hex: {pkt.hex()}")
                            last_diag_print = time.time()
                        del buf[: idx + 1]

    except Exception as e:
        if running:
            print(f"\n[{side.upper()}] Serial read error: {e}")
    finally:
        try:
            ser.write(b"STOP\n")
        except Exception:
            pass
        try:
            ser.close()
        except Exception:
            pass


def single_board_reader_thread(
    ser: serial.Serial,
    board_info: dict,
    outlet: StreamOutlet,
    left_pin: int,
    right_pin: int | None,
    mirror: bool = True,
    recorder: DirectCSVRecorder | None = None,
):
    """
    Background worker reading 2-channel or 1-channel data from a single board
    (e.g. ESP32-C3 plain-text/CSV or single Chords binary board) and pushing
    synchronized 2-channel bilateral samples to LSL.
    """
    global running, packet_counters

    protocol = board_info.get("protocol", "plain_text")
    pkt_len = board_info.get("packet_length", 16)
    num_ch = board_info.get("num_channels", 1)

    buf = bytearray()
    last_diag_print = time.time()
    stream_started = False

    try:
        while running:
            if not stream_started and time.time() - last_diag_print > 3.0:
                print(f"\n[DIAGNOSTIC - {board_info['board']} ({ser.port})] Waiting for initial samples... Bytes waiting: {getattr(ser, 'in_waiting', 0)}")
                if protocol == "chords_binary":
                    try:
                        ser.write(b"START\n")
                    except Exception:
                        pass
                last_diag_print = time.time()

            try:
                waiting = ser.in_waiting or 1
            except Exception:
                waiting = 1
            raw = ser.read(waiting)
            if not raw:
                continue
            buf.extend(raw)

            if protocol == "plain_text":
                while b"\n" in buf:
                    nl_idx = buf.find(b"\n")
                    line = bytes(buf[:nl_idx]).decode("utf-8", errors="ignore")
                    del buf[: nl_idx + 1]
                    vals = parse_plain_text_line(line)
                    if not vals:
                        continue
                    l_idx = left_pin if left_pin < len(vals) else 0
                    l_val = vals[l_idx]
                    if right_pin is not None and right_pin < len(vals):
                        r_val = vals[right_pin]
                    elif len(vals) >= 2 and right_pin is None:
                        r_val = vals[1 if l_idx == 0 else 0]
                    else:
                        r_val = l_val if mirror else 0.0

                    outlet.push_sample([l_val, r_val])
                    if recorder:
                        recorder.write_sample(l_val, r_val)
                    packet_counters["left"] += 1
                    packet_counters["right"] += 1
                    stream_started = True
            else:
                while len(buf) >= pkt_len:
                    idx = buf.find(bytes([SYNC1, SYNC2]))
                    if idx == -1:
                        if not stream_started and len(buf) > 30:
                            print(f"[DIAGNOSTIC - {board_info['board']}] Sync bytes C77C not found in buffer: {buf[:30].hex()}")
                        buf.clear()
                        break
                    if len(buf) < idx + pkt_len:
                        break

                    pkt = buf[idx : idx + pkt_len]
                    if pkt[0] == SYNC1 and pkt[1] == SYNC2 and pkt[-1] in (END_BYTE, 0x0D, 0x0A):
                        l_idx = left_pin if left_pin < num_ch else 0
                        l_val = _extract_binary_sample(pkt, l_idx, num_ch)
                        if l_val is not None:
                            if right_pin is not None and right_pin < num_ch:
                                r_val = _extract_binary_sample(pkt, right_pin, num_ch)
                            else:
                                r_val = l_val if mirror else 0.0
                            outlet.push_sample([l_val, r_val])
                            if recorder:
                                recorder.write_sample(l_val, r_val, hw_counter=pkt[2])
                            packet_counters["left"] += 1
                            packet_counters["right"] += 1
                            stream_started = True
                        del buf[: idx + pkt_len]
                    else:
                        if not stream_started and time.time() - last_diag_print > 2.0:
                            print(f"\n[DIAGNOSTIC - {board_info['board']}] Packet validation failed! Full hex: {pkt.hex()}")
                            last_diag_print = time.time()
                        del buf[: idx + 1]

    except Exception as e:
        if running:
            print(f"\n[{board_info['board']}] Serial read error: {e}")
    finally:
        if protocol == "chords_binary":
            try:
                ser.write(b"STOP\n")
            except Exception:
                pass
        try:
            ser.close()
        except Exception:
            pass


def _create_lsl_outlet(
    sampling_rate: int,
    resolution: int,
    source_id: str,
    board_label: str,
    protocol: str,
    channels_mode: str,
) -> StreamOutlet:
    """Create the 2-channel EMG_Bilateral LSL StreamOutlet with hardware metadata."""
    info = StreamInfo(
        name="Chords-Python",
        type="EMG_Bilateral",
        channel_count=2,
        nominal_srate=sampling_rate,
        channel_format="float32",
        source_id=source_id,
    )
    desc = info.desc()
    res_node = desc.append_child("resinfo")
    res_node.append_child_value("resolution", str(resolution))
    hw_node = desc.append_child("hardware")
    hw_node.append_child_value("board", board_label)
    hw_node.append_child_value("protocol", protocol)
    hw_node.append_child_value("channels_mode", channels_mode)
    return StreamOutlet(info)


def _run_ble_bridge(args, recorder: DirectCSVRecorder | None = None):
    """Connect to an ESP32-C3 / NPG-Lite over BLE and stream 2-channel 500 Hz data to LSL."""
    global running, packet_counters
    from chordspy.chords_ble import Chords_BLE

    device_address = args.ble_address
    device_label = device_address or "AUTO"

    if not device_address:
        devices = asyncio.run(Chords_BLE.scan_devices(timeout=5.0))
        if not devices:
            cached = Chords_BLE.get_last_device()
            if cached:
                device_address = cached["address"]
                device_label = f"{cached.get('name', 'ESP32-C3')} ({device_address}, cached)"
                print(f"Notice: BLE scan empty; trying last-known device {device_label}...")
            else:
                print("\n[ERROR] No compatible BLE devices (TB-ESP32C3 / TRAPEZIUS_EMG / NPG) found.")
                print("   Make sure the ESP32-C3 is powered on and advertising BLE, or pass --ble-address XX:XX:XX:XX:XX:XX")
                return False
        else:
            print(f"Discovered {len(devices)} BLE device(s):")
            for i, d in enumerate(devices, start=1):
                print(f"   [{i}] {d.name} ({d.address})")
            # Prefer TRAPEZIUS / TensionBudget / ESP32 devices first if multiple exist
            chosen = next(
                (d for d in devices if d.name and any(k in d.name.upper() for k in ("TRAPEZIUS", "TENSIONBUDGET", "ESP32", "TB-"))),
                devices[0],
            )
            device_address = chosen.address
            device_label = f"{chosen.name} ({chosen.address})"

    left_pin = args.pin if args.pin is not None else 0
    right_pin = args.right_pin if args.right_pin is not None else 1
    mirror = not args.no_mirror

    outlet = _create_lsl_outlet(
        sampling_rate=500,
        resolution=12,
        source_id="esp32_c3_ble",
        board_label="ESP32-C3",
        protocol="ble",
        channels_mode="single_dual_ch",
    )

    def on_ble_sample(channels: list[float], sample_counter: int | None):
        l_idx = left_pin if left_pin < len(channels) else 0
        l_val = channels[l_idx]
        if right_pin < len(channels):
            r_val = channels[right_pin]
        else:
            r_val = l_val if mirror else 0.0
        outlet.push_sample([l_val, r_val])
        if recorder:
            recorder.write_sample(l_val, r_val, hw_counter=sample_counter)
        packet_counters["left"] += 1
        packet_counters["right"] += 1

    ble_client = Chords_BLE(sample_callback=on_ble_sample)
    ble_thread = threading.Thread(target=ble_client.connect, args=(device_address,), daemon=True)
    ble_thread.start()

    print(f"\nConnecting via Bluetooth Low Energy to {device_label}...")
    if not ble_client.connection_event.wait(timeout=15.0):
        print("[ERROR] Could not connect to ESP32-C3 over BLE.")
        if ble_client.last_error:
            print(f"   Reason: {ble_client.last_error}")
        print("   TIP: If Bluetooth LE Explorer or Windows Bluetooth Settings is currently connected")
        print("        to the ESP32-C3, CLOSE Bluetooth LE Explorer first (BLE allows only 1 connection).")
        ble_client.stop()
        return False

    print("\n[OK] ESP32-C3 BLE bilateral LSL stream active and broadcasting!")
    print(f"   Device          : {device_label}")
    print(f"   Channel 0 -> Left EMG  (BLE slot {left_pin}, GPIO0 / A0)")
    print(f"   Channel 1 -> Right EMG (BLE slot {right_pin}, GPIO1 / A1)")
    print("   Sampling rate   : ~500 Hz (batched 10 samples/notification) | ADC Resolution: 12-bit")
    if recorder:
        print(f"   Recording CSV   : {recorder.path}")
    print("\n   NOW launch TensionBudget Monitor in your second terminal:")
    print("   python -m chordspy.tensionbudget_app")
    print("\n   Press Ctrl+C here to stop streaming cleanly.\n")

    last_report = time.time()
    try:
        while running and ble_thread.is_alive():
            time.sleep(1.0)
            now = time.time()
            if now - last_report >= 5.0:
                elapsed = now - last_report
                rate_l = packet_counters["left"] / elapsed
                rate_r = packet_counters["right"] / elapsed
                dropped = ble_client.total_missing_samples
                print(
                    f"  Streaming (BLE)... Left = {rate_l:.0f} Hz | Right = {rate_r:.0f} Hz "
                    f"| Total BLE drops = {dropped}"
                )
                packet_counters["left"] = 0
                packet_counters["right"] = 0
                last_report = now
    except KeyboardInterrupt:
        print("\n\nStopping BLE stream (Ctrl+C received)...")
        running = False
    finally:
        ble_client.stop()
        ble_thread.join(timeout=2.0)
    return True


def main():
    global running, packet_counters
    parser = argparse.ArgumentParser(description="TensionBudget USB & BLE LSL Bridge (ESP32-C3 Dual-Ch / Uno R4 Dual)")
    parser.add_argument("--transport", choices=["auto", "usb", "ble"], default="auto",
                        help="Transport layer: auto (USB then BLE fallback), usb, or ble")
    parser.add_argument("--ble", action="store_true", help="Shortcut for --transport ble")
    parser.add_argument("--ble-address", default=None, help="Explicit BLE MAC address (e.g. AA:BB:CC:DD:EE:FF)")
    parser.add_argument("--mode", choices=["auto", "single", "dual"], default="auto",
                        help="USB topology: auto (default), single (ESP32-C3 / 1 board), or dual (2x Uno R4)")
    parser.add_argument("--port", default=None, help="Explicit USB serial port for single-board mode (e.g. COM4)")
    parser.add_argument("--left", dest="left_port", default=DEFAULT_LEFT_PORT,
                        help="Explicit USB serial port for Left Trapezius in dual mode (default: AUTO)")
    parser.add_argument("--right", dest="right_port", default=DEFAULT_RIGHT_PORT,
                        help="Explicit USB serial port for Right Trapezius in dual mode (default: AUTO)")
    parser.add_argument("--pin", "--left-pin", dest="pin", type=int, default=None,
                        help="Channel/column index for Left EMG (default: 0 for plain-text/BLE, 2 for Uno R4 binary)")
    parser.add_argument("--right-pin", type=int, default=None,
                        help="Second channel/column index on a single board for Right EMG (auto: 1 when 2+ ch)")
    parser.add_argument("--baud", type=int, default=None, help="Explicit USB serial baud rate (e.g. 230400 or 115200)")
    parser.add_argument("--no-mirror", action="store_true",
                        help="In 1-channel mode, fill Right LSL channel with 0.0 instead of mirroring Left")
    parser.add_argument("--record", nargs="?", const="AUTO", default=None,
                        help="Record raw 500 Hz dual-channel samples directly to CSV (optional filename)")
    args = parser.parse_args()

    transport = "ble" if (args.ble or args.ble_address) else args.transport

    print("=" * 70)
    print("  TensionBudget — USB & BLE LSL Bridge (ESP32-C3 2-Ch / Uno R4 Dual)")
    print("=" * 70)

    recorder = None
    if args.record is not None:
        rec_path = args.record
        if rec_path == "AUTO":
            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            rec_path = f"TB_esp32c3_{ts}.csv"
        recorder = DirectCSVRecorder(
            path=rec_path,
            board="ESP32-C3",
            protocol=transport,
            sampling_rate=500,
            resolution=12,
        )

    try:
        if transport == "ble":
            ok = _run_ble_bridge(args, recorder=recorder)
            sys.exit(0 if ok else 1)

        baudrates = [args.baud] if args.baud else BAUDRATES
        topo = auto_detect_ports(
            mode=args.mode,
            port_req=args.port,
            left_req=args.left_port,
            right_req=args.right_port,
        )

        if topo["mode"] == "none":
            if transport == "auto":
                print("\nNo USB Serial devices found. Scanning Bluetooth Low Energy (BLE)...")
                ok = _run_ble_bridge(args, recorder=recorder)
                sys.exit(0 if ok else 1)
            print("\n[ERROR] No compatible USB/Serial acquisition boards detected.")
            print("   - Single ESP32-C3 (USB) : python start_lsl_stream.py --port COM4")
            print("   - Single ESP32-C3 (BLE) : python start_lsl_stream.py --ble")
            print("   - Dual Uno R4 (USB)     : python start_lsl_stream.py --left COM6 --right COM7")
            sys.exit(1)

        hints = topo.get("hints", {})

        if topo["mode"] == "single":
            port = topo["port"]
            print(f"\nEngaging Single-Board Hardware Bridge -> Port: {port}")
            conn = connect_board(port, baudrates=baudrates, port_hint=hints.get(port))
            if not conn:
                sys.exit(1)
            ser, binfo = conn

            default_pin = DEFAULT_TEXT_PIN if binfo["protocol"] == "plain_text" else DEFAULT_BINARY_PIN
            if binfo["protocol"] == "chords_binary" and binfo["num_channels"] <= DEFAULT_BINARY_PIN:
                default_pin = 0
            left_pin = args.pin if args.pin is not None else default_pin

            right_pin = args.right_pin
            if right_pin is None and binfo["num_channels"] >= 2:
                # Automatically map second channel on single board (e.g. ESP32-C3 GPIO1 / col 1)
                right_pin = 1 if left_pin == 0 else 0

            mirror = not args.no_mirror
            if right_pin is not None and right_pin < binfo["num_channels"]:
                ch_mode = "single_dual_ch"
            elif mirror:
                ch_mode = "single_mirrored"
            else:
                ch_mode = "single_unilateral"

            source_id = f"{binfo['board'].lower().replace('-', '_')}_usb"
            outlet = _create_lsl_outlet(
                sampling_rate=binfo["sampling_rate"],
                resolution=binfo["resolution"],
                source_id=source_id,
                board_label=binfo["board"],
                protocol=binfo["protocol"],
                channels_mode=ch_mode,
            )

            print(f"\n[OK] {binfo['board']} LSL stream active and broadcasting!")
            print(f"   Port / Protocol : {port} ({binfo['protocol']} @ {binfo['baudrate']} baud)")
            print(f"   Channel 0 -> Left EMG  (slot/col {left_pin})")
            if ch_mode == "single_dual_ch":
                print(f"   Channel 1 -> Right EMG (slot/col {right_pin} — independent sensor)")
            elif mirror:
                print(f"   Channel 1 -> Right EMG (mirrored from single sensor on slot/col {left_pin})")
            else:
                print("   Channel 1 -> Right EMG (0.0 — unilateral mode)")
            print(f"   Sampling rate   : ~{binfo['sampling_rate']} Hz | ADC Resolution: {binfo['resolution']}-bit")
            if recorder:
                print(f"   Recording CSV   : {recorder.path}")
            print("\n   NOW launch TensionBudget Monitor in your second terminal:")
            print("   python -m chordspy.tensionbudget_app")
            print("\n   Press Ctrl+C here to stop streaming cleanly.\n")

            t_single = threading.Thread(
                target=single_board_reader_thread,
                args=(ser, binfo, outlet, left_pin, right_pin, mirror, recorder),
                daemon=True,
            )
            t_single.start()

        else:
            left_port = topo["left"]
            right_port = topo["right"]
            print(f"\nEngaging Dual-Board Bilateral Bridge -> Left: {left_port} | Right: {right_port}")

            conn_l = connect_board(left_port, baudrates=baudrates, port_hint=hints.get(left_port))
            conn_r = connect_board(right_port, baudrates=baudrates, port_hint=hints.get(right_port))

            if not conn_l or not conn_r:
                print(f"\n[ERROR] Could not establish connection with BOTH devices ({left_port} and {right_port}).")
                if conn_l:
                    conn_l[0].close()
                if conn_r:
                    conn_r[0].close()
                sys.exit(1)

            ser_left, info_l = conn_l
            ser_right, info_r = conn_r
            srate = info_l["sampling_rate"]
            res = min(info_l["resolution"], info_r["resolution"])
            pin_l = args.pin if args.pin is not None else (DEFAULT_TEXT_PIN if info_l["protocol"] == "plain_text" else DEFAULT_BINARY_PIN)
            pin_r = args.right_pin if args.right_pin is not None else (DEFAULT_TEXT_PIN if info_r["protocol"] == "plain_text" else DEFAULT_BINARY_PIN)

            outlet = _create_lsl_outlet(
                sampling_rate=srate,
                resolution=res,
                source_id="dual_uno_r4_usb" if info_l["board"] == "UNO-R4" else "dual_usb_bridge",
                board_label=f"{info_l['board']}+{info_r['board']}",
                protocol=info_l["protocol"],
                channels_mode="dual_boards",
            )

            print("\n[OK] Dual-Board LSL bilateral stream active and broadcasting!")
            print(f"   Channel 0 -> Left EMG  ({left_port}, {info_l['board']}, slot {pin_l})")
            print(f"   Channel 1 -> Right EMG ({right_port}, {info_r['board']}, slot {pin_r})")
            print(f"   Sampling rate: ~{srate} Hz | ADC Resolution: {res}-bit")
            if recorder:
                print(f"   Recording CSV: {recorder.path}")
            print("\n   NOW launch TensionBudget Monitor in your second terminal:")
            print("   python -m chordspy.tensionbudget_app")
            print("\n   Press Ctrl+C here to stop streaming cleanly.\n")

            t_left = threading.Thread(
                target=reader_thread,
                args=(ser_left, "left", True, outlet, info_l, pin_l, recorder),
                daemon=True,
            )
            t_right = threading.Thread(
                target=reader_thread,
                args=(ser_right, "right", False, None, info_r, pin_r, None),
                daemon=True,
            )
            t_left.start()
            t_right.start()

        last_report = time.time()
        try:
            while True:
                time.sleep(1.0)
                now = time.time()
                if now - last_report >= 5.0:
                    elapsed = now - last_report
                    rate_l = packet_counters["left"] / elapsed
                    rate_r = packet_counters["right"] / elapsed
                    if topo["mode"] == "single":
                        print(f"  Streaming... Left = {rate_l:.0f} Hz | Right = {rate_r:.0f} Hz ({topo['port']})")
                    else:
                        print(f"  Streaming... Left ({topo['left']}) = {rate_l:.0f} Hz | Right ({topo['right']}) = {rate_r:.0f} Hz")
                    packet_counters["left"] = 0
                    packet_counters["right"] = 0
                    last_report = now

        except KeyboardInterrupt:
            print("\n\nStopping stream (Ctrl+C received)...")
            running = False
            time.sleep(0.5)
            print("Serial port(s) closed. LSL stream ended.")
    finally:
        if recorder:
            recorder.close()
            print(f"Saved raw 500 Hz CSV recording: {recorder.path}")


if __name__ == "__main__":
    main()
