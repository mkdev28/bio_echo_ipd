#pragma once

#include <stdint.h>
#include <stddef.h>

// ── Protocol v1 Constants ───────────────────────────────────────────────────
static constexpr uint8_t  TB_PROTOCOL_VERSION     = 1;
static constexpr uint8_t  TB_CHANNEL_COUNT        = 2;
static constexpr uint16_t TB_OUTPUT_RATE_HZ       = 500;
static constexpr uint32_t TB_SAMPLE_INTERVAL_US   = 1000000UL / TB_OUTPUT_RATE_HZ; // 2000 us

#ifndef DEFAULT_BATCH_SIZE
#define DEFAULT_BATCH_SIZE 10
#endif
static constexpr uint8_t  TB_DEFAULT_BATCH_SIZE   = static_cast<uint8_t>(DEFAULT_BATCH_SIZE);
static constexpr uint8_t  TB_MAX_BATCH_SIZE       = 59; // Fits inside ATT MTU 247 (244 B payload: 8 + 59*4 = 244)
static constexpr uint16_t TB_TARGET_ATT_MTU       = 247;
static constexpr size_t   TB_PACKET_HEADER_BYTES  = 8;
static constexpr size_t   TB_BYTES_PER_SAMPLE_ALL = TB_CHANNEL_COUNT * sizeof(uint16_t); // 4 bytes
static constexpr size_t   TB_MAX_PACKET_BYTES     = TB_PACKET_HEADER_BYTES + (TB_MAX_BATCH_SIZE * TB_BYTES_PER_SAMPLE_ALL);

// ── Packet Flags (byte 1) ───────────────────────────────────────────────────
static constexpr uint8_t TB_FLAG_REPLAYED        = (1U << 0);
static constexpr uint8_t TB_FLAG_DEVICE_OVERFLOW = (1U << 1);
static constexpr uint8_t TB_FLAG_LOW_BATTERY     = (1U << 2);

// ── Control Opcodes ─────────────────────────────────────────────────────────
static constexpr uint8_t TB_CMD_START_STREAM     = 0x01;
static constexpr uint8_t TB_CMD_STOP_STREAM      = 0x02;
static constexpr uint8_t TB_CMD_SET_BATCH_SIZE   = 0x04; // payload: u8 N
static constexpr uint8_t TB_CMD_GET_STATUS       = 0x06;

// ── Status Codes ────────────────────────────────────────────────────────────
static constexpr uint8_t TB_STATUS_OK            = 0x00;
static constexpr uint8_t TB_STATUS_INVALID_PARAM = 0x01;
static constexpr uint8_t TB_STATUS_UNKNOWN_CMD   = 0x02;

// ── Acquisition Mode Codes (reported in Status byte 5) ──────────────────────
static constexpr uint8_t TB_ACQ_TEST_RAMP          = 0;
static constexpr uint8_t TB_ACQ_ADC_DMA            = 1;
static constexpr uint8_t TB_ACQ_ADC_TIMER_FALLBACK = 2;

struct BilateralSample {
  uint16_t ch0; // Left upper trapezius (0.1 mV, or ramp counter in TEST_RAMP)
  uint16_t ch1; // Right upper trapezius (0.1 mV, or ramp counter in TEST_RAMP)
};

// Compute largest N that fits within the negotiated ATT MTU (ATT header = 3 bytes).
static inline uint8_t tb_max_batch_for_mtu(uint16_t att_mtu) {
  if (att_mtu < 15) {
    return 1;
  }
  uint16_t att_payload = att_mtu - 3;
  if (att_payload <= TB_PACKET_HEADER_BYTES) {
    return 1;
  }
  uint16_t max_n = (att_payload - TB_PACKET_HEADER_BYTES) / TB_BYTES_PER_SAMPLE_ALL;
  if (max_n < 1) {
    return 1;
  }
  if (max_n > TB_MAX_BATCH_SIZE) {
    return TB_MAX_BATCH_SIZE;
  }
  return static_cast<uint8_t>(max_n);
}

// Encode Protocol v1 little-endian packet:
// [0] version(u8) | [1] flags(u8) | [2..5] first_sample_index(u32 LE) |
// [6] N(u8) | [7] C(u8=2) | [8..] N*2 interleaved uint16 LE
static inline size_t tb_encode_packet(
    uint8_t* out_buf,
    uint8_t flags,
    uint32_t first_sample_index,
    const BilateralSample* samples,
    uint8_t sample_count) {
  out_buf[0] = TB_PROTOCOL_VERSION;
  out_buf[1] = flags;
  out_buf[2] = static_cast<uint8_t>(first_sample_index & 0xFF);
  out_buf[3] = static_cast<uint8_t>((first_sample_index >> 8) & 0xFF);
  out_buf[4] = static_cast<uint8_t>((first_sample_index >> 16) & 0xFF);
  out_buf[5] = static_cast<uint8_t>((first_sample_index >> 24) & 0xFF);
  out_buf[6] = sample_count;
  out_buf[7] = TB_CHANNEL_COUNT;

  size_t pos = TB_PACKET_HEADER_BYTES;
  for (uint8_t i = 0; i < sample_count; ++i) {
    const uint16_t c0 = samples[i].ch0;
    const uint16_t c1 = samples[i].ch1;
    out_buf[pos++] = static_cast<uint8_t>(c0 & 0xFF);
    out_buf[pos++] = static_cast<uint8_t>((c0 >> 8) & 0xFF);
    out_buf[pos++] = static_cast<uint8_t>(c1 & 0xFF);
    out_buf[pos++] = static_cast<uint8_t>((c1 >> 8) & 0xFF);
  }
  return pos;
}
