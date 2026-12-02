"""
start_lsl_stream.py — Unified USB-to-LSL Bridge for TensionBudget
=================================================================
Supports BOTH hardware setups automatically over USB Serial:
  1. Single ESP32-C3 board (500 Hz, 12-bit ADC, 230400 baud):
       - Plain-text / CSV serial lines (e.g. `2048\\n` or `2048,1950\\n`)
       - OR Chords binary packet protocol (0xC7 0x7C ... 0x01)
       - Single-channel sensor input is mirrored to LSL Channel 0 & Channel 1
         so all bilateral TensionBudget pipelines, calibration, and scoring
         work identically without false asymmetry penalties.
       - Multi-column CSV / multi-channel packets map configurable indices to
         Left (Ch 0) and Right (Ch 1).
  2. Dual Arduino Uno R4 boards (500 Hz, 14-bit ADC, 230400 baud):
       - Left Arduino (e.g. COM6, Pin A2 / slot index 2)  -> LSL Channel 0
       - Right Arduino (e.g. COM7, Pin A2 / slot index 2) -> LSL Channel 1

Broadcasts a synchronized 2-channel 500 Hz LSL stream (`Chords-Python`, type `EMG_Bilateral`).

Run from repo root (with .venv active):
    python start_lsl_stream.py
    python start_lsl_stream.py --port COM4
    python start_lsl_stream.py --left COM6 --right COM7
"""

import argparse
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
DEFAULT_TEXT_PIN    = 0          # First column on single-channel ESP32-C3 plain-text stream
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
    "ESP32-C3":     {"sampling_rate": 500, "num_channels": 1,  "resolution": 12, "protocol": "plain_text"},
    "ESP32C3":      {"sampling_rate": 500, "num_channels": 1,  "resolution": 12, "protocol": "plain_text"},
    "NPG-LITE":     {"sampling_rate": 500, "num_channels": 3,  "resolution": 12, "protocol": "chords_binary"},
}

_NUMERIC_LINE_RE = re.compile(r"^[+-]?\d+(?:\.\d+)?(?:[\s,;]+[+-]?\d+(?:\.\d+)?)*$")

# Shared state to synchronize samples between two boards (dual mode) & monitor rates
latest_samples = {"left": 0.0, "right": 0.0}
running = True
packet_counters = {"left": 0, "right": 0}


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
    """
    Resolve hardware serial port(s) and acquisition topology ('single' vs 'dual').
    """
    candidates = list_hardware_ports()
    port_hints = {p.device: classify_port_hardware(p) for p in candidates}

    if mode == "single" or port_req is not None:
        chosen = port_req or (candidates[0].device if candidates else None)
        if not chosen:
            return {"mode": "none", "hints": port_hints}
        return {"mode": "single", "port": chosen, "hints": port_hints}

    # Explicit dual ports passed on CLI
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

    # mode == "auto": 1 port -> single board (e.g. ESP32-C3); 2+ ports -> dual boards (e.g. dual Uno R4)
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


def connect_board(
    port: str,
    baudrates: list[int] | None = None,
    port_hint: str | None = None,
) -> tuple[serial.Serial, dict] | None:
    """
    Connect to an acquisition board (ESP32-C3 or Arduino Uno R4) on `port`,
    auto-detecting baudrate and protocol ('plain_text' vs 'chords_binary').
    """
    rates = baudrates or BAUDRATES
    for baud in rates:
        ser = None
        try:
            ser = serial.Serial(port, baudrate=baud, timeout=0.5)
            # Allow USB CDC / bootloader reset settle and discard initial ROM boot noise
            time.sleep(1.2)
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

            # 3. Attempt WHORU handshake (for Chords firmware waiting on command)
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

                # Firmware didn't answer WHORU, but sent numeric CSV line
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
        except Exception:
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
                        outlet.push_sample([latest_samples["left"], latest_samples["right"]])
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
                                outlet.push_sample([latest_samples["left"], latest_samples["right"]])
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
):
    """
    Background worker reading 1-channel or 2-channel data from a single board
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
                    else:
                        r_val = l_val if mirror else 0.0

                    outlet.push_sample([l_val, r_val])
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


def main():
    global running, packet_counters
    parser = argparse.ArgumentParser(description="TensionBudget USB-to-LSL Bridge (Dual Uno R4 or Single ESP32-C3)")
    parser.add_argument("--mode", choices=["auto", "single", "dual"], default="auto",
                        help="Hardware topology: auto (default), single (ESP32-C3 / 1 board), or dual (2x Uno R4)")
    parser.add_argument("--port", default=None, help="Explicit serial port for single-board mode (e.g. COM4)")
    parser.add_argument("--left", dest="left_port", default=DEFAULT_LEFT_PORT,
                        help="Explicit serial port for Left Trapezius in dual mode (default: AUTO)")
    parser.add_argument("--right", dest="right_port", default=DEFAULT_RIGHT_PORT,
                        help="Explicit serial port for Right Trapezius in dual mode (default: AUTO)")
    parser.add_argument("--pin", type=int, default=None,
                        help="Channel/column index override for Left EMG (default: 0 for plain-text, 2 for binary A2)")
    parser.add_argument("--right-pin", type=int, default=None,
                        help="Optional second channel/column index on a single board for Right EMG")
    parser.add_argument("--baud", type=int, default=None, help="Explicit serial baud rate (e.g. 230400 or 115200)")
    parser.add_argument("--no-mirror", action="store_true",
                        help="In 1-channel single-board mode, fill Right LSL channel with 0.0 instead of mirroring Left")
    args = parser.parse_args()

    print("=" * 68)
    print("  TensionBudget — USB-to-LSL Bridge (Uno R4 Dual / ESP32-C3 Single)")
    print("=" * 68)

    baudrates = [args.baud] if args.baud else BAUDRATES
    topo = auto_detect_ports(
        mode=args.mode,
        port_req=args.port,
        left_req=args.left_port,
        right_req=args.right_port,
    )

    if topo["mode"] == "none":
        print("\n[ERROR] No compatible USB/Serial acquisition boards detected.")
        print("   Check USB cable & drivers, or pass explicit ports:")
        print("   - Single ESP32-C3 : python start_lsl_stream.py --port COM4")
        print("   - Dual Uno R4     : python start_lsl_stream.py --left COM6 --right COM7")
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
        if right_pin is None and binfo["protocol"] == "plain_text" and binfo["num_channels"] >= 2 and args.pin is None:
            right_pin = 1

        mirror = not args.no_mirror
        if right_pin is not None:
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
        if right_pin is not None:
            print(f"   Channel 1 -> Right EMG (slot/col {right_pin})")
        elif mirror:
            print(f"   Channel 1 -> Right EMG (mirrored from single sensor on slot/col {left_pin})")
        else:
            print("   Channel 1 -> Right EMG (0.0 — unilateral mode)")
        print(f"   Sampling rate   : ~{binfo['sampling_rate']} Hz | ADC Resolution: {binfo['resolution']}-bit")
        print("\n   NOW launch TensionBudget Monitor in your second terminal:")
        print("   python -m chordspy.tensionbudget_app")
        print("\n   Press Ctrl+C here to stop streaming cleanly.\n")

        t_single = threading.Thread(
            target=single_board_reader_thread,
            args=(ser, binfo, outlet, left_pin, right_pin, mirror),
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
        print("\n   NOW launch TensionBudget Monitor in your second terminal:")
        print("   python -m chordspy.tensionbudget_app")
        print("\n   Press Ctrl+C here to stop streaming cleanly.\n")

        t_left = threading.Thread(
            target=reader_thread,
            args=(ser_left, "left", True, outlet, info_l, pin_l),
            daemon=True,
        )
        t_right = threading.Thread(
            target=reader_thread,
            args=(ser_right, "right", False, None, info_r, pin_r),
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
                    print(f"  Streaming... Rate ({topo['port']}): {rate_l:.0f} Hz")
                else:
                    print(f"  Streaming... Rates: Left ({topo['left']}) = {rate_l:.0f} Hz  |  Right ({topo['right']}) = {rate_r:.0f} Hz")
                packet_counters["left"] = 0
                packet_counters["right"] = 0
                last_report = now

    except KeyboardInterrupt:
        print("\n\nStopping stream (Ctrl+C received)...")
        running = False
        time.sleep(0.5)
        print("Serial port(s) closed. LSL stream ended.")


if __name__ == "__main__":
    main()
