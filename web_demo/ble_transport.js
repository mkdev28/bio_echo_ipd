// web_demo/ble_transport.js — Web Bluetooth GATT connector, raw packet journal, & one-tap reconnect

(function (root) {
  "use strict";

  const CMD_START = 0x01;
  const CMD_STOP = 0x02;
  const CMD_SET_BATCH_SIZE = 0x04;
  const CMD_GET_STATUS = 0x06;

  class BleTransport {
    constructor(config, callbacks = {}) {
      this.cfg = config;
      this.callbacks = callbacks; // onBatch, onStatus, onConnectionChange, onLog, onPacketStats

      const batchSamples = Math.max(
        1,
        Math.round((this.cfg.SAMPLE_RATE_HZ * (this.cfg.WORKER_CHUNK_BATCH_MS || 100)) / 1000)
      );
      this.assembler = new root.TBProtocolV1.BleStreamAssembler({
        gapHoldMaxSamples: this.cfg.GAP_HOLD_MAX_SAMPLES || 50,
        batchTargetSamples: batchSamples,
        sampleRateHz: this.cfg.SAMPLE_RATE_HZ || 500
      });

      this.device = null;
      this.server = null;
      this.dataChar = null;
      this.ctrlChar = null;
      this.statusChar = null;
      this.connected = false;
      this.streaming = false;
      this.hasConnectedOnce = false;

      // Raw packet journal: verbatim binary frames + metadata header for replay/audit
      this.journalPackets = [];
      this._rateWindowStartMs = performance.now();
      this._rateWindowPkts = 0;
      this._rateWindowSamples = 0;
      this.livePacketRateHz = 0;
      this.liveSampleRateHz = 0;

      this._onDataBound = (ev) => this._handleDataNotification(ev);
      this._onStatusBound = (ev) => this._handleStatusNotification(ev);
      this._onDisconnectedBound = () => this._handleDisconnect();
    }

    _log(msg) {
      this.callbacks.onLog?.(msg);
    }

    async connect(reuseExistingDevice = false) {
      if (!("bluetooth" in navigator)) {
        throw new Error("Web Bluetooth is not supported in this browser. Use Android Chrome or Desktop Chrome.");
      }

      if (!reuseExistingDevice || !this.device) {
        this._log("Requesting TensionBudget BLE device...");
        this.device = await navigator.bluetooth.requestDevice({
          filters: [
            { services: [this.cfg.BLE_SERVICE_UUID] },
            { namePrefix: this.cfg.BLE_DEVICE_NAME_PREFIX }
          ],
          optionalServices: [this.cfg.BLE_SERVICE_UUID]
        });
        this.device.removeEventListener("gattserverdisconnected", this._onDisconnectedBound);
        this.device.addEventListener("gattserverdisconnected", this._onDisconnectedBound);
      }

      if (this.hasConnectedOnce) {
        // Reconnect after drop: treat as long gap (no replay in demo)
        this.assembler.markReconnectGap();
        this._log("Reconnected — treating link break as long gap (resetting filter state, marking epoch incomplete).");
      }

      this.server = await this.device.gatt.connect();
      const service = await this.server.getPrimaryService(this.cfg.BLE_SERVICE_UUID);
      this.dataChar = await service.getCharacteristic(this.cfg.BLE_DATA_CHAR_UUID);
      this.ctrlChar = await service.getCharacteristic(this.cfg.BLE_CONTROL_CHAR_UUID);
      try {
        this.statusChar = await service.getCharacteristic(this.cfg.BLE_STATUS_CHAR_UUID);
      } catch (_) {
        this.statusChar = null;
      }

      if (this.statusChar) {
        this.statusChar.removeEventListener("characteristicvaluechanged", this._onStatusBound);
        this.statusChar.addEventListener("characteristicvaluechanged", this._onStatusBound);
        await this.statusChar.startNotifications();
        try {
          const initial = await this.statusChar.readValue();
          this._emitParsedStatus(initial);
        } catch (_) {}
      }

      this.dataChar.removeEventListener("characteristicvaluechanged", this._onDataBound);
      this.dataChar.addEventListener("characteristicvaluechanged", this._onDataBound);
      await this.dataChar.startNotifications();

      this.connected = true;
      this.hasConnectedOnce = true;
      this._rateWindowStartMs = performance.now();
      this._rateWindowPkts = 0;
      this._rateWindowSamples = 0;

      this.callbacks.onConnectionChange?.({
        connected: true,
        canReconnect: true,
        deviceName: this.device.name || "TensionBudget"
      });
      this._log(`Connected to ${this.device.name || "TensionBudget"}`);
      await this.getStatus();
    }

    async reconnect() {
      return this.connect(true);
    }

    async disconnect() {
      if (this.connected && this.ctrlChar) {
        try {
          await this.stopStream();
        } catch (_) {}
      }
      if (this.dataChar) {
        try {
          await this.dataChar.stopNotifications();
        } catch (_) {}
      }
      if (this.statusChar) {
        try {
          await this.statusChar.stopNotifications();
        } catch (_) {}
      }
      if (this.device?.gatt?.connected) {
        this.device.gatt.disconnect();
      }
      this._flushBeforeStop();
    }

    async startStream() {
      if (!this.ctrlChar) throw new Error("Not connected");
      await this.ctrlChar.writeValue(new Uint8Array([CMD_START]));
      this.streaming = true;
    }

    async stopStream() {
      if (!this.ctrlChar) return;
      await this.ctrlChar.writeValue(new Uint8Array([CMD_STOP]));
      this.streaming = false;
      this._flushBeforeStop();
    }

    async setBatchSize(n) {
      if (!this.ctrlChar) throw new Error("Not connected");
      const clamped = Math.max(1, Math.min(59, parseInt(n, 10) || 10));
      await this.ctrlChar.writeValue(new Uint8Array([CMD_SET_BATCH_SIZE, clamped]));
    }

    async getStatus() {
      if (!this.ctrlChar) return;
      await this.ctrlChar.writeValue(new Uint8Array([CMD_GET_STATUS]));
    }

    _flushBeforeStop() {
      const trailing = this.assembler.flushPending();
      for (const batch of trailing) {
        this.callbacks.onBatch?.(batch);
      }
    }

    _handleDisconnect() {
      this.connected = false;
      this.streaming = false;
      this._flushBeforeStop();
      this.callbacks.onConnectionChange?.({
        connected: false,
        canReconnect: Boolean(this.device),
        deviceName: this.device?.name || "TensionBudget"
      });
      this._log("BLE disconnected. One-tap Reconnect available.");
    }

    _emitParsedStatus(dv) {
      const st = root.TBProtocolV1.parseStatusPacket(dv);
      if (st) {
        if (st.opcode === CMD_START && this.assembler.expectedNextIndex !== null && this.assembler.expectedNextIndex > 0) {
          const flushed = this.assembler.markStreamRestart();
          for (const batch of flushed) {
            this.callbacks.onBatch?.(batch);
          }
          this._log("Status reported START restart — flushed pending, resetting filters & marking epoch incomplete.");
        }
        this.streaming = st.streamingActive;
        this.callbacks.onStatus?.(st);
      }
    }

    _handleStatusNotification(ev) {
      this._emitParsedStatus(ev.target.value);
    }

    _handleDataNotification(ev) {
      const dv = ev.target.value;
      // Journal raw bytes verbatim before any processing
      const rawCopy = new Uint8Array(dv.byteLength);
      rawCopy.set(new Uint8Array(dv.buffer, dv.byteOffset, dv.byteLength));
      this.journalPackets.push(rawCopy);

      const res = this.assembler.ingestPacket(dv);
      if (!res.accepted) {
        this._log(`Rejected BLE packet (${res.error}, byteLength=${dv.byteLength})`);
        this.callbacks.onPacketStats?.(this.getStats());
        return;
      }

      if (res.streamRestart) {
        this._log("BLE stream restart / index rollback detected -> flushed pending, reset filters & marked epoch incomplete.");
      } else if (res.gapDetected > 0) {
        this._log(
          `BLE gap detected: ${res.gapDetected} samples (${res.gapType})` +
          (res.gapType === "long_reset" ? " -> resetting filters & marking epoch incomplete" : " -> held last value")
        );
      }

      this._rateWindowPkts += 1;
      this._rateWindowSamples += res.parsed.sampleCount;
      const now = performance.now();
      const dt = (now - this._rateWindowStartMs) / 1000;
      if (dt >= 1.0) {
        this.livePacketRateHz = this._rateWindowPkts / dt;
        this.liveSampleRateHz = this._rateWindowSamples / dt;
        this._rateWindowStartMs = now;
        this._rateWindowPkts = 0;
        this._rateWindowSamples = 0;
      }

      for (const batch of res.batches) {
        this.callbacks.onBatch?.(batch);
      }
      this.callbacks.onPacketStats?.(this.getStats());
    }

    getStats() {
      const s = this.assembler.getStats();
      return {
        ...s,
        packetRateHz: this.livePacketRateHz,
        sampleRateHz: this.liveSampleRateHz,
        journalPackets: this.journalPackets.length
      };
    }

    exportJournalBlob() {
      let totalBytes = 0;
      for (const p of this.journalPackets) totalBytes += 2 + p.byteLength;
      const out = new Uint8Array(totalBytes);
      const dv = new DataView(out.buffer);
      let off = 0;
      for (const p of this.journalPackets) {
        dv.setUint16(off, p.byteLength, true);
        out.set(p, off + 2);
        off += 2 + p.byteLength;
      }
      return new Blob([out], { type: "application/octet-stream" });
    }

    clearJournal() {
      this.journalPackets = [];
      this.assembler.reset();
    }
  }

  root.TBBleTransport = BleTransport;
})(typeof window !== "undefined" ? window : globalThis);
