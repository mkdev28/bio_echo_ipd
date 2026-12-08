"""
Layer 2 Bench Helper (PC via Bleak) for TensionBudget XIAO ESP32-C3 (Protocol v1).
Runs against the flashed firmware using .venv\\Scripts\\python.exe:
  1. noise   : 60s shorted-input noise floor (reports AC RMS & 20-240 Hz BP RMS in 0.1 mV)
  2. squeeze : 20s live Ch0 vs Ch1 RMS monitor to confirm Left/Right wiring
  3. shrug   : 5s shrug clipping (< 28000 / 2.8V + no flat-top) & calibration RMS
  4. rate    : 10-min (or --duration N) achieved rate & gap count check

Usage:
  .\\.venv\\Scripts\\python.exe firmware_xiao\\bench_test.py --mode noise
  .\\.venv\\Scripts\\python.exe firmware_xiao\\bench_test.py --mode squeeze
  .\\.venv\\Scripts\\python.exe firmware_xiao\\bench_test.py --mode shrug --noise-rms-l 12.3 --noise-rms-r 11.8
  .\\.venv\\Scripts\\python.exe firmware_xiao\\bench_test.py --mode rate --duration 600
"""

import argparse
import asyncio
import struct
import time
import numpy as np
from bleak import BleakClient, BleakScanner

from chordspy.tensionbudget.calibration import compute_reference_rms
from chordspy.tensionbudget.preprocessing import preprocess_channel

SERVICE_UUID = "716d1e01-5228-4d2e-976a-4f295322f313"
DATA_UUID = "e82dd823-7faf-4a32-9b86-513a6f48a823"
CTRL_UUID = "acc73d23-9e5f-48e5-b232-92245e4816cd"
STATUS_UUID = "78782e38-8b62-4b56-af4b-5ed547eee486"
CLIP_CEIL_DECI_MV = 28000  # ~2.8 V practical linear ceiling on ESP32-C3


def parse_pkt(data: bytearray):
    if len(data) < 8:
        return None
    ver, flags, first_idx, n, c = struct.unpack_from("<BBIBB", data, 0)
    if ver != 1 or c != 2 or len(data) != 8 + n * c * 2:
        return None
    samples = [struct.unpack_from("<HH", data, 8 + i * 4) for i in range(n)]
    return flags, first_idx, n, samples


async def run_bench(args):
    print("Scanning for TensionBudget-* BLE device...")
    devices = await BleakScanner.discover(timeout=5.0)
    target = next((d for d in devices if d.name and d.name.startswith("TensionBudget-")), None)
    if not target:
        raise RuntimeError("No TensionBudget-* device found. Is XIAO powered and advertising?")
    print(f"Found {target.name} ({target.address})")

    ch0, ch1 = [], []
    gaps = 0
    missing_samples = 0
    expected_idx = None
    t_first_pkt = None
    max_pkt_len = 0

    async with BleakClient(target.address, timeout=15.0) as client:
        def on_status(_sender, data: bytearray):
            if len(data) >= 8:
                op, st, on, n, batt, mode, mtu = struct.unpack_from("<BBBBBBH", data, 0)
                mode_str = {0: "TEST_RAMP", 1: "ADC_DMA", 2: "ADC_TIMER_FALLBACK"}.get(mode, str(mode))
                print(f"[STATUS] op=0x{op:02X} st={st} stream={on} N={n} batt={batt} mode={mode_str} mtu={mtu}")

        def on_data(_sender, data: bytearray):
            nonlocal gaps, missing_samples, expected_idx, t_first_pkt, max_pkt_len
            max_pkt_len = max(max_pkt_len, len(data))
            parsed = parse_pkt(data)
            if not parsed:
                print(f"[WARN] Malformed packet len={len(data)}")
                return
            _flags, first_idx, n, samples = parsed
            if t_first_pkt is None:
                t_first_pkt = time.perf_counter()
            if expected_idx is not None and first_idx != expected_idx:
                gaps += 1
                missing_samples += abs(first_idx - expected_idx)
            expected_idx = first_idx + n
            for l_val, r_val in samples:
                ch0.append(l_val)
                ch1.append(r_val)

        await client.start_notify(STATUS_UUID, on_status)
        await client.start_notify(DATA_UUID, on_data)
        await client.write_gatt_char(CTRL_UUID, bytes([0x06]), response=False)  # GET_STATUS
        await client.write_gatt_char(CTRL_UUID, bytes([0x01]), response=False)  # START_STREAM

        dur = args.duration or {"noise": 60, "squeeze": 20, "shrug": 5, "rate": 600}[args.mode]
        print(f"Running '{args.mode}' capture for {dur} s...")
        t_start = time.perf_counter()
        last_print = 0
        while (time.perf_counter() - t_start) < dur:
            await asyncio.sleep(0.5)
            elapsed = time.perf_counter() - t_start
            if args.mode == "squeeze" and len(ch0) >= 250:
                a0 = np.asarray(ch0[-250:], dtype=float)
                a1 = np.asarray(ch1[-250:], dtype=float)
                print(f"[{elapsed:5.1f}s] Ch0(Left/D0) AC-RMS={np.std(a0):7.2f} | Ch1(Right/D1) AC-RMS={np.std(a1):7.2f} (0.1 mV)")
            elif int(elapsed) // 10 > last_print:
                last_print = int(elapsed) // 10
                print(f"  {elapsed:.0f}/{dur}s | samples={len(ch0)} | gaps={gaps} | maxPkt={max_pkt_len}B")

        await client.write_gatt_char(CTRL_UUID, bytes([0x02]), response=False)  # STOP_STREAM

    a0 = np.asarray(ch0, dtype=float)
    a1 = np.asarray(ch1, dtype=float)
    elapsed_stream = (time.perf_counter() - t_first_pkt) if t_first_pkt else dur
    achieved_hz = len(a0) / max(1e-6, elapsed_stream)
    print("\n=== BENCH SUMMARY ===")
    print(f"Samples: {len(a0)} | Gaps: {gaps} (missing={missing_samples}) | Max Packet: {max_pkt_len} B | Rate: {achieved_hz:.2f} Hz")

    if len(a0) > 100:
        p0 = preprocess_channel(a0, fs=500)
        p1 = preprocess_channel(a1, fs=500)
        bp_rms0 = float(np.sqrt(np.mean(p0["filtered"] ** 2)))
        bp_rms1 = float(np.sqrt(np.mean(p1["filtered"] ** 2)))
        print(f"Ch0 (Left):  mean={np.mean(a0):.1f} | AC-RMS={np.std(a0):.2f} | BP-RMS={bp_rms0:.2f} | peak={int(np.max(a0))}")
        print(f"Ch1 (Right): mean={np.mean(a1):.1f} | AC-RMS={np.std(a1):.2f} | BP-RMS={bp_rms1:.2f} | peak={int(np.max(a1))}")

        if args.mode == "shrug":
            cal0 = compute_reference_rms(a0, fs=500)
            cal1 = compute_reference_rms(a1, fs=500)
            peak_max = int(max(np.max(a0), np.max(a1)))
            clipped = peak_max >= CLIP_CEIL_DECI_MV
            print(f"Calibration RMS (mid-3s): Ch0={cal0:.2f} | Ch1={cal1:.2f} (0.1 mV)")
            print(f"Clipping check (< {CLIP_CEIL_DECI_MV} / 2.8V): {'FAIL - CLIPPING' if clipped else 'PASS'} (peak={peak_max})")
            if args.noise_rms_l and args.noise_rms_r:
                print(f"Noise % of Calib RMS: L={(args.noise_rms_l / cal0) * 100:.2f}% | R={(args.noise_rms_r / cal1) * 100:.2f}% (SUMA thresh=0.5%)")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["noise", "squeeze", "shrug", "rate"], required=True)
    parser.add_argument("--duration", type=int, default=0)
    parser.add_argument("--noise-rms-l", type=float, default=0.0)
    parser.add_argument("--noise-rms-r", type=float, default=0.0)
    asyncio.run(run_bench(parser.parse_args()))
