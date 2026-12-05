// web_demo/tests/test_ble_parser.mjs — Unit tests for Protocol v1 parser & gap/batch state machine
import test from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const {
  parseDataPacket,
  parseStatusPacket,
  BleStreamAssembler
} = require("../ble_parser.js");

function makePacket({ version = 1, flags = 0, firstIdx = 0, n = 10, c = 2, samples = null, truncateBytes = 0 } = {}) {
  const len = 8 + n * c * 2 - truncateBytes;
  const buf = new ArrayBuffer(Math.max(0, len));
  const dv = new DataView(buf);
  if (len >= 8) {
    dv.setUint8(0, version);
    dv.setUint8(1, flags);
    dv.setUint32(2, firstIdx, true);
    dv.setUint8(6, n);
    dv.setUint8(7, c);
    for (let i = 0; i < n; i++) {
      const off = 8 + i * c * 2;
      if (off + 3 >= len) break;
      const [l, r] = samples ? samples[i] : [16500 + i, 17000 + i];
      dv.setUint16(off, l, true);
      if (c >= 2) dv.setUint16(off + 2, r, true);
    }
  }
  return buf;
}

test("A9: parses valid packets for arbitrary N (3, 10, 25, 59)", () => {
  for (const n of [3, 10, 25, 59]) {
    const pkt = makePacket({ firstIdx: 100, n });
    const parsed = parseDataPacket(pkt);
    assert.equal(parsed.ok, true);
    assert.equal(parsed.sampleCount, n);
    assert.equal(parsed.channelCount, 2);
    assert.equal(parsed.firstSampleIndex, 100);
    assert.equal(parsed.byteLength, 8 + n * 4);
    assert.equal(parsed.ch0[0], 16500);
    assert.equal(parsed.ch1[n - 1], 17000 + n - 1);
  }
});

test("rejects truncated, wrong version, and wrong channel count packets", () => {
  const truncHeader = parseDataPacket(new ArrayBuffer(5));
  assert.equal(truncHeader.ok, false);
  assert.equal(truncHeader.error, "truncated_header");

  const truncPayload = parseDataPacket(makePacket({ n: 10, truncateBytes: 2 }));
  assert.equal(truncPayload.ok, false);
  assert.equal(truncPayload.error, "length_mismatch");

  const wrongVer = parseDataPacket(makePacket({ version: 2, n: 10 }));
  assert.equal(wrongVer.ok, false);
  assert.equal(wrongVer.error, "wrong_version");

  const wrongCh = parseDataPacket(makePacket({ c: 3, n: 10 }));
  assert.equal(wrongCh.ok, false);
  assert.equal(wrongCh.error, "wrong_channel_count");
});

test("A6: batches >= 100ms (50 samples) without dropping samples", () => {
  const asm = new BleStreamAssembler({ gapHoldMaxSamples: 50, batchTargetSamples: 50, sampleRateHz: 500 });
  const emitted = [];
  for (let p = 0; p < 5; p++) {
    const res = asm.ingestPacket(makePacket({ firstIdx: p * 10, n: 10 }));
    assert.equal(res.accepted, true);
    emitted.push(...res.batches);
  }
  // 5 packets * 10 samples = 50 samples -> exactly 1 batch
  assert.equal(emitted.length, 1);
  assert.equal(emitted[0].sampleCount, 50);
  assert.equal(emitted[0].firstSampleIndex, 0);
  assert.equal(emitted[0].timestampStartS, 0);
  assert.equal(emitted[0].resetFiltersBefore, false);
});

test("short gap (<= 50 samples) holds last value and does NOT reset filters", () => {
  const asm = new BleStreamAssembler({ gapHoldMaxSamples: 50, batchTargetSamples: 50, sampleRateHz: 500 });
  asm.ingestPacket(makePacket({ firstIdx: 0, n: 10, samples: Array.from({ length: 10 }, () => [1234, 5678]) }));

  // Drop 20 samples (idx jumps from 10 to 30)
  const res = asm.ingestPacket(makePacket({ firstIdx: 30, n: 25, samples: Array.from({ length: 25 }, () => [2000, 3000]) }));
  assert.equal(res.gapDetected, 20);
  assert.equal(res.gapType, "short_hold");
  assert.equal(asm.epochIncomplete, false);

  // Total samples = 10 + 20 held + 25 = 55 (>= 50 -> emits 1 batch of 55)
  assert.equal(res.batches.length, 1);
  assert.equal(res.batches[0].sampleCount, 55);
  assert.equal(res.batches[0].resetFiltersBefore, false);
  assert.equal(res.batches[0].left[10], 1234);
  assert.equal(res.batches[0].right[29], 5678);
  assert.equal(res.batches[0].left[30], 2000);
});

test("long gap (> 50 samples) resets filter state and marks epoch incomplete", () => {
  const asm = new BleStreamAssembler({ gapHoldMaxSamples: 50, batchTargetSamples: 50, sampleRateHz: 500 });
  asm.ingestPacket(makePacket({ firstIdx: 0, n: 10 }));

  // Drop 60 samples (idx jumps from 10 to 70)
  const res = asm.ingestPacket(makePacket({ firstIdx: 70, n: 50 }));
  assert.equal(res.gapDetected, 60);
  assert.equal(res.gapType, "long_reset");
  assert.equal(res.epochIncomplete, true);
  assert.equal(asm.getStats().longGaps, 1);
  assert.equal(asm.getStats().totalMissingSamples, 60);

  // Batch 0 = pre-gap 10 samples; Batch 1 = post-gap 50 samples with resetFiltersBefore=true
  assert.equal(res.batches.length, 2);
  assert.equal(res.batches[0].sampleCount, 10);
  assert.equal(res.batches[0].resetFiltersBefore, false);
  assert.equal(res.batches[1].sampleCount, 50);
  assert.equal(res.batches[1].resetFiltersBefore, true);
  assert.equal(res.batches[1].firstSampleIndex, 70);
  assert.equal(res.batches[1].monotonicSampleIndex, 10);
  assert.equal(res.batches[1].timestampStartS, 10 / 500);
});

test("drops full and partial duplicate packets cleanly", () => {
  const asm = new BleStreamAssembler({ gapHoldMaxSamples: 50, batchTargetSamples: 50, sampleRateHz: 500 });
  asm.ingestPacket(makePacket({ firstIdx: 0, n: 25 }));

  // Full duplicate
  const dup = asm.ingestPacket(makePacket({ firstIdx: 0, n: 25 }));
  assert.equal(dup.duplicateOnly, true);
  assert.equal(asm.getStats().duplicatesDropped, 25);

  // Partial overlap (idx 20..44 -> 5 duplicates + 20 new -> 45 total pending)
  const partial = asm.ingestPacket(makePacket({ firstIdx: 20, n: 25 }));
  assert.equal(asm.getStats().duplicatesDropped, 30);
  assert.equal(asm.getStats().pendingSamples, 45);
  assert.equal(partial.batches.length, 0);

  const flushed = asm.flushPending();
  assert.equal(flushed[0].sampleCount, 45);
});

test("reconnect gap resets continuity and marks epoch incomplete", () => {
  const asm = new BleStreamAssembler({ gapHoldMaxSamples: 50, batchTargetSamples: 50, sampleRateHz: 500 });
  asm.ingestPacket(makePacket({ firstIdx: 500, n: 10 }));
  asm.markReconnectGap();
  const res = asm.ingestPacket(makePacket({ firstIdx: 0, n: 50 }));
  assert.equal(res.batches[0].resetFiltersBefore, true);
  assert.equal(asm.epochIncomplete, true);
});

test("parses 8-byte Status packet", () => {
  const buf = new ArrayBuffer(8);
  const dv = new DataView(buf);
  dv.setUint8(0, 0x04);
  dv.setUint8(1, 0x00);
  dv.setUint8(2, 1);
  dv.setUint8(3, 25);
  dv.setUint8(4, 87);
  dv.setUint8(5, 1);
  dv.setUint16(6, 247, true);
  const st = parseStatusPacket(buf);
  assert.deepEqual(st, {
    opcode: 4,
    statusCode: 0,
    streamingActive: true,
    batchSize: 25,
    batteryPct: 87,
    acqMode: 1,
    mtu: 247
  });
});

test("A11: device reboot to index 0 mid-session is treated as stream restart, NOT dropped as duplicates", () => {
  const asm = new BleStreamAssembler({ gapHoldMaxSamples: 50, batchTargetSamples: 50, sampleRateHz: 500 });
  // Stream 100 samples cleanly (0..99) -> emits two 50-sample batches, expectedNextIndex = 100
  for (let p = 0; p < 10; p++) {
    asm.ingestPacket(makePacket({ firstIdx: p * 10, n: 10 }));
  }
  assert.equal(asm.expectedNextIndex, 100);
  assert.equal(asm.monotonicSampleCount, 100);

  // Add 20 more samples (100..119) buffered pending
  asm.ingestPacket(makePacket({ firstIdx: 100, n: 20 }));
  assert.equal(asm.expectedNextIndex, 120);

  // Device reboots and sends packet starting at index 0 with 50 samples (0..49)
  const rebootRes = asm.ingestPacket(
    makePacket({ firstIdx: 0, n: 50, samples: Array.from({ length: 50 }, (_, i) => [9000 + i, 9500 + i]) })
  );
  assert.equal(rebootRes.accepted, true);
  assert.equal(rebootRes.streamRestart, true);
  assert.equal(rebootRes.gapType, "stream_restart");
  assert.equal(asm.getStats().duplicatesDropped, 0);
  assert.equal(asm.getStats().streamRestarts, 1);
  assert.equal(asm.epochIncomplete, true);
  assert.equal(asm.expectedNextIndex, 50);
  assert.equal(asm.monotonicSampleCount, 170); // 120 pre-reboot + 50 post-reboot

  // Batch 0 = pre-reboot 20 samples; Batch 1 = post-reboot 50 samples with filter reset & monotonic index 120
  assert.equal(rebootRes.batches.length, 2);
  assert.equal(rebootRes.batches[0].sampleCount, 20);
  assert.equal(rebootRes.batches[0].resetFiltersBefore, false);
  assert.equal(rebootRes.batches[1].sampleCount, 50);
  assert.equal(rebootRes.batches[1].resetFiltersBefore, true);
  assert.equal(rebootRes.batches[1].firstSampleIndex, 0);
  assert.equal(rebootRes.batches[1].monotonicSampleIndex, 120);
  assert.equal(rebootRes.batches[1].left[0], 9000);
});
