// web_demo/ble_parser.js — Pure Protocol v1 decoder, sequence tracker, gap handler, and >=100ms batcher
// Works identically in browsers (window.TBProtocolV1) and Node.js unit tests (module.exports).

(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    root.TBProtocolV1 = factory();
  }
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";

  const EXPECTED_VERSION = 1;
  const EXPECTED_CHANNELS = 2;
  const HEADER_BYTES = 8;

  const FLAG_REPLAYED = 1 << 0;
  const FLAG_DEVICE_OVERFLOW = 1 << 1;
  const FLAG_LOW_BATTERY = 1 << 2;

  /**
   * Parse and validate one Protocol v1 BLE notification DataView / ArrayBuffer / Uint8Array.
   * Amendment A9: accepts any N >= 1 where byteLength === 8 + N * C * 2.
   */
  function parseDataPacket(input) {
    let dv;
    if (input instanceof DataView) {
      dv = input;
    } else if (input instanceof ArrayBuffer) {
      dv = new DataView(input);
    } else if (ArrayBuffer.isView(input)) {
      dv = new DataView(input.buffer, input.byteOffset, input.byteLength);
    } else {
      return { ok: false, error: "unsupported_buffer_type" };
    }

    const len = dv.byteLength;
    if (len < HEADER_BYTES) {
      return { ok: false, error: "truncated_header", byteLength: len };
    }

    const version = dv.getUint8(0);
    if (version !== EXPECTED_VERSION) {
      return { ok: false, error: "wrong_version", version, byteLength: len };
    }

    const flags = dv.getUint8(1);
    const firstSampleIndex = dv.getUint32(2, true);
    const sampleCount = dv.getUint8(6);
    const channelCount = dv.getUint8(7);

    if (channelCount !== EXPECTED_CHANNELS) {
      return { ok: false, error: "wrong_channel_count", channelCount, byteLength: len };
    }
    if (sampleCount < 1) {
      return { ok: false, error: "empty_sample_count", sampleCount, byteLength: len };
    }

    const expectedLen = HEADER_BYTES + sampleCount * channelCount * 2;
    if (len !== expectedLen) {
      return {
        ok: false,
        error: "length_mismatch",
        byteLength: len,
        expectedLen,
        sampleCount,
        channelCount
      };
    }

    const ch0 = new Float64Array(sampleCount);
    const ch1 = new Float64Array(sampleCount);
    let offset = HEADER_BYTES;
    for (let i = 0; i < sampleCount; i++) {
      ch0[i] = dv.getUint16(offset, true);
      ch1[i] = dv.getUint16(offset + 2, true);
      offset += 4;
    }

    return {
      ok: true,
      version,
      flags,
      replayed: (flags & FLAG_REPLAYED) !== 0,
      deviceOverflow: (flags & FLAG_DEVICE_OVERFLOW) !== 0,
      lowBattery: (flags & FLAG_LOW_BATTERY) !== 0,
      firstSampleIndex,
      sampleCount,
      channelCount,
      ch0,
      ch1,
      byteLength: len
    };
  }

  /**
   * Parse 8-byte Status characteristic payload.
   */
  function parseStatusPacket(input) {
    let dv;
    if (input instanceof DataView) {
      dv = input;
    } else if (ArrayBuffer.isView(input)) {
      dv = new DataView(input.buffer, input.byteOffset, input.byteLength);
    } else if (input instanceof ArrayBuffer) {
      dv = new DataView(input);
    } else {
      return null;
    }
    if (dv.byteLength < 8) return null;
    return {
      opcode: dv.getUint8(0),
      statusCode: dv.getUint8(1),
      streamingActive: dv.getUint8(2) !== 0,
      batchSize: dv.getUint8(3),
      batteryPct: dv.getUint8(4),
      acqMode: dv.getUint8(5),
      mtu: dv.getUint16(6, true)
    };
  }

  /**
   * Tracks sequence continuity, applies the gap policy (<=50 hold, >50 reset+incomplete),
   * drops duplicates, and batches samples into >= batchTargetSamples chunks (A6).
   */
  class BleStreamAssembler {
    constructor(options = {}) {
      this.gapHoldMaxSamples = options.gapHoldMaxSamples ?? 50;
      this.batchTargetSamples = options.batchTargetSamples ?? 50; // >= 100ms at 500Hz
      this.sampleRateHz = options.sampleRateHz ?? 500;
      this.reset();
    }

    reset() {
      this.expectedNextIndex = null;
      this.lastSample = [0.0, 0.0];
      this.hasLastSample = false;

      this.totalPackets = 0;
      this.invalidPackets = 0;
      this.totalGaps = 0;
      this.shortGaps = 0;
      this.longGaps = 0;
      this.streamRestarts = 0;
      this.totalMissingSamples = 0;
      this.duplicatesDropped = 0;
      this.overflowEvents = 0;
      this.monotonicSampleCount = 0;
      this.epochIncomplete = false;

      this._pendingL = [];
      this._pendingR = [];
      this._pendingFilterReset = false;
      this._pendingFirstIndex = null;
      this._pendingMonotonicStart = 0;
    }

    markReconnectGap() {
      // Index continuity after reconnect is not guaranteed (no replay): treat as long gap
      this.expectedNextIndex = null;
      this.longGaps += 1;
      this.totalGaps += 1;
      this.epochIncomplete = true;
      this._pendingFilterReset = true;
    }

    markStreamRestart() {
      // Status reported START / device restart: flush pending, reset filters, accept new index
      const flushed = this.flushPending();
      this.expectedNextIndex = null;
      this.streamRestarts += 1;
      this.longGaps += 1;
      this.totalGaps += 1;
      this.epochIncomplete = true;
      this._pendingFilterReset = true;
      return flushed;
    }

    clearEpochIncompleteFlag() {
      this.epochIncomplete = false;
    }

    ingestPacket(rawBuffer) {
      const parsed = parseDataPacket(rawBuffer);
      if (!parsed.ok) {
        this.invalidPackets += 1;
        return { accepted: false, error: parsed.error, parsed, batches: [] };
      }

      this.totalPackets += 1;
      if (parsed.deviceOverflow) {
        this.overflowEvents += 1;
        this.epochIncomplete = true;
      }

      let startIdx = parsed.firstSampleIndex;
      let n = parsed.sampleCount;
      let sliceOffset = 0;
      let gapDetected = 0;
      let gapType = null;

      if (this.expectedNextIndex !== null) {
        if (startIdx < this.expectedNextIndex) {
          const rollback = this.expectedNextIndex - startIdx;
          if (rollback > n) {
            // Amendment A11: index rolled back by more than one packet -> device reboot / stream restart.
            // Must NOT drop the restarted stream as duplicates.
            const preBatches = this.flushPending();
            this.streamRestarts += 1;
            this.longGaps += 1;
            this.totalGaps += 1;
            this.epochIncomplete = true;
            this._pendingFilterReset = true;
            this._pendingFirstIndex = startIdx;
            this._appendSamples(parsed, 0, startIdx);
            this.expectedNextIndex = parsed.firstSampleIndex + parsed.sampleCount;
            const postBatches = this._drainReadyBatches();
            return {
              accepted: true,
              streamRestart: true,
              gapType: "stream_restart",
              epochIncomplete: true,
              parsed,
              batches: preBatches.concat(postBatches)
            };
          }

          if (rollback >= n) {
            this.duplicatesDropped += n;
            return {
              accepted: true,
              duplicateOnly: true,
              duplicatesDropped: n,
              parsed,
              batches: []
            };
          }
          // Partial overlap within one packet: discard already-seen prefix
          this.duplicatesDropped += rollback;
          sliceOffset = rollback;
          startIdx = this.expectedNextIndex;
          n -= rollback;
        } else if (startIdx > this.expectedNextIndex) {
          gapDetected = startIdx - this.expectedNextIndex;
          this.totalGaps += 1;
          this.totalMissingSamples += gapDetected;

          if (gapDetected <= this.gapHoldMaxSamples) {
            gapType = "short_hold";
            this.shortGaps += 1;
            const holdL = this.hasLastSample ? this.lastSample[0] : parsed.ch0[0];
            const holdR = this.hasLastSample ? this.lastSample[1] : parsed.ch1[0];
            if (this._pendingFirstIndex === null) {
              this._pendingFirstIndex = this.expectedNextIndex;
              this._pendingMonotonicStart = this.monotonicSampleCount;
            }
            for (let g = 0; g < gapDetected; g++) {
              this._pendingL.push(holdL);
              this._pendingR.push(holdR);
              this.monotonicSampleCount += 1;
            }
          } else {
            gapType = "long_reset";
            this.longGaps += 1;
            this.epochIncomplete = true;
            // Flush any pre-gap samples before resetting filter state
            const preBatches = this.flushPending();
            this._pendingFilterReset = true;
            this._pendingFirstIndex = startIdx;
            this._appendSamples(parsed, sliceOffset, startIdx);
            this.expectedNextIndex = parsed.firstSampleIndex + parsed.sampleCount;
            const postBatches = this._drainReadyBatches();
            return {
              accepted: true,
              gapDetected,
              gapType,
              epochIncomplete: true,
              parsed,
              batches: preBatches.concat(postBatches)
            };
          }
        }
      }

      this._appendSamples(parsed, sliceOffset, startIdx);
      this.expectedNextIndex = parsed.firstSampleIndex + parsed.sampleCount;

      const batches = this._drainReadyBatches();
      return {
        accepted: true,
        gapDetected,
        gapType,
        epochIncomplete: this.epochIncomplete,
        parsed,
        batches
      };
    }

    _appendSamples(parsed, sliceOffset, firstIdx) {
      if (this._pendingFirstIndex === null) {
        this._pendingFirstIndex = firstIdx;
        this._pendingMonotonicStart = this.monotonicSampleCount;
      }
      for (let i = sliceOffset; i < parsed.sampleCount; i++) {
        const l = parsed.ch0[i];
        const r = parsed.ch1[i];
        this._pendingL.push(l);
        this._pendingR.push(r);
        this.lastSample = [l, r];
        this.hasLastSample = true;
        this.monotonicSampleCount += 1;
      }
    }

    _drainReadyBatches() {
      const batches = [];
      while (this._pendingL.length >= this.batchTargetSamples) {
        const take = this._pendingL.length; // emit entire accumulated >=100ms block cleanly
        const left = new Float64Array(this._pendingL.splice(0, take));
        const right = new Float64Array(this._pendingR.splice(0, take));
        const firstIdx = this._pendingFirstIndex ?? 0;
        const monoStart = this._pendingMonotonicStart;
        const resetFiltersBefore = this._pendingFilterReset;
        this._pendingFilterReset = false;
        this._pendingFirstIndex = null;
        this._pendingMonotonicStart = this.monotonicSampleCount;

        batches.push({
          left,
          right,
          sampleCount: take,
          firstSampleIndex: firstIdx,
          monotonicSampleIndex: monoStart,
          timestampStartS: monoStart / this.sampleRateHz,
          resetFiltersBefore,
          epochIncomplete: this.epochIncomplete
        });
      }
      return batches;
    }

    flushPending() {
      if (this._pendingL.length === 0) {
        if (this._pendingFilterReset) {
          this._pendingFilterReset = false;
          return [{
            left: new Float64Array(0),
            right: new Float64Array(0),
            sampleCount: 0,
            firstSampleIndex: this.expectedNextIndex ?? 0,
            monotonicSampleIndex: this.monotonicSampleCount,
            timestampStartS: this.monotonicSampleCount / this.sampleRateHz,
            resetFiltersBefore: true,
            epochIncomplete: this.epochIncomplete
          }];
        }
        return [];
      }
      const n = this._pendingL.length;
      const left = new Float64Array(this._pendingL.splice(0, n));
      const right = new Float64Array(this._pendingR.splice(0, n));
      const firstIdx = this._pendingFirstIndex ?? 0;
      const monoStart = this._pendingMonotonicStart;
      const resetFiltersBefore = this._pendingFilterReset;
      this._pendingFilterReset = false;
      this._pendingFirstIndex = null;
      this._pendingMonotonicStart = this.monotonicSampleCount;
      return [{
        left,
        right,
        sampleCount: n,
        firstSampleIndex: firstIdx,
        monotonicSampleIndex: monoStart,
        timestampStartS: monoStart / this.sampleRateHz,
        resetFiltersBefore,
        epochIncomplete: this.epochIncomplete
      }];
    }

    getStats() {
      return {
        expectedNextIndex: this.expectedNextIndex,
        monotonicSampleCount: this.monotonicSampleCount,
        totalPackets: this.totalPackets,
        invalidPackets: this.invalidPackets,
        totalGaps: this.totalGaps,
        shortGaps: this.shortGaps,
        longGaps: this.longGaps,
        streamRestarts: this.streamRestarts,
        totalMissingSamples: this.totalMissingSamples,
        duplicatesDropped: this.duplicatesDropped,
        overflowEvents: this.overflowEvents,
        epochIncomplete: this.epochIncomplete,
        pendingSamples: this._pendingL.length
      };
    }
  }

  return {
    EXPECTED_VERSION,
    EXPECTED_CHANNELS,
    HEADER_BYTES,
    FLAG_REPLAYED,
    FLAG_DEVICE_OVERFLOW,
    FLAG_LOW_BATTERY,
    parseDataPacket,
    parseStatusPacket,
    BleStreamAssembler
  };
});
