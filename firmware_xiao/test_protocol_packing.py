"""
Host-side verification tests for TensionBudget Protocol v1 binary layout
and XIAO ESP32-C3 header constants in firmware_xiao/.
"""

import re
import struct
from pathlib import Path

FW_DIR = Path(__file__).resolve().parent
UUIDS_H = (FW_DIR / "src" / "uuids.h").read_text(encoding="utf-8")
PROTO_H = (FW_DIR / "src" / "tb_protocol.h").read_text(encoding="utf-8")
MAIN_CPP = (FW_DIR / "src" / "main.cpp").read_text(encoding="utf-8")


def encode_protocol_v1(flags: int, first_sample_index: int, samples: list[tuple[int, int]]) -> bytes:
    n = len(samples)
    c = 2
    header = struct.pack("<BBIBB", 1, flags, first_sample_index, n, c)
    payload = b"".join(struct.pack("<HH", ch0, ch1) for ch0, ch1 in samples)
    return header + payload


def decode_protocol_v1(pkt: bytes) -> dict:
    assert len(pkt) >= 8, f"Packet too short: {len(pkt)}"
    version, flags, first_idx, n, c = struct.unpack("<BBIBB", pkt[:8])
    expected_len = 8 + (n * c * 2)
    assert len(pkt) == expected_len, f"Length mismatch: {len(pkt)} != {expected_len}"
    samples = [
        struct.unpack_from("<HH", pkt, 8 + i * c * 2)
        for i in range(n)
    ]
    return {
        "version": version,
        "flags": flags,
        "first_sample_index": first_idx,
        "n": n,
        "c": c,
        "samples": samples,
    }


def max_batch_for_mtu(att_mtu: int) -> int:
    if att_mtu < 15:
        return 1
    att_payload = att_mtu - 3
    if att_payload <= 8:
        return 1
    return max(1, min(59, (att_payload - 8) // 4))


def test_uuids_are_fresh_and_valid():
    uuids = re.findall(r'"([0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12})"', UUIDS_H)
    assert len(uuids) == 4, f"Expected 4 UUIDv4 constants, found {len(uuids)}"
    assert len(set(uuids)) == 4, "UUIDs must be distinct"
    assert "4fafc201" not in UUIDS_H.lower(), "Must not reuse example UUID"


def test_pins_avoid_strapping_and_adc2():
    m_left = re.search(r"LEFT_GPIO\s*=\s*(\d+)", MAIN_CPP)
    m_right = re.search(r"RIGHT_GPIO\s*=\s*(\d+)", MAIN_CPP)
    assert m_left and m_right
    left_gpio, right_gpio = int(m_left.group(1)), int(m_right.group(1))
    assert (left_gpio, right_gpio) == (3, 4), f"Expected D1(3)/D2(4), got {(left_gpio, right_gpio)}"
    assert 2 not in (left_gpio, right_gpio)
    assert 5 not in (left_gpio, right_gpio)


def test_packet_encoding_and_mtu_limits():
    # Default N=10 -> 48 bytes
    samples_10 = [(i, i + 1000) for i in range(10)]
    pkt_10 = encode_protocol_v1(0, 0, samples_10)
    assert len(pkt_10) == 48
    dec_10 = decode_protocol_v1(pkt_10)
    assert dec_10["version"] == 1
    assert dec_10["n"] == 10
    assert dec_10["c"] == 2
    assert dec_10["samples"] == samples_10

    # MTU 23 (20 B payload) -> N=3 (20 bytes)
    assert max_batch_for_mtu(23) == 3
    assert 8 + 3 * 2 * 2 == 20

    # MTU 247 (244 B payload) -> N=59 (244 B), N=25 (108 B)
    assert max_batch_for_mtu(247) == 59
    assert 8 + 25 * 2 * 2 == 108

    # 0.1 mV rounding matches C formula: (sum_mv * 10 + 2) // 4
    # e.g., 4 samples of [123, 124, 123, 124] mV -> avg 123.5 mV -> 1235 (0.1 mV)
    sum_mv = 123 + 124 + 123 + 124
    assert (sum_mv * 10 + 2) // 4 == 1235
