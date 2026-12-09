import test from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const TBProtocolV1 = require("../ble_parser.js");

// Load BleTransport into global scope for Node unit testing
globalThis.window = globalThis;
globalThis.TBProtocolV1 = TBProtocolV1;
require("../ble_transport.js");
const BleTransport = globalThis.TBBleTransport;

function makeMockCfg(overrides = {}) {
  return {
    SAMPLE_RATE_HZ: 500,
    WORKER_CHUNK_BATCH_MS: 100,
    GAP_HOLD_MAX_SAMPLES: 50,
    BLE_DEVICE_NAME_PREFIX: "TensionBudget-",
    BLE_SERVICE_UUID: "716d1e01-5228-4d2e-976a-4f295322f313",
    BLE_DATA_CHAR_UUID: "e82dd823-7faf-4a32-9b86-513a6f48a823",
    BLE_CONTROL_CHAR_UUID: "acc73d23-9e5f-48e5-b232-92245e4816cd",
    BLE_STATUS_CHAR_UUID: "78782e38-8b62-4b56-af4b-5ed547eee486",
    DEFAULT_BATCH_SIZE: 10,
    BLE_AUTO_RECONNECT: true,
    BLE_RECONNECT_DELAYS_MS: [15, 25, 35],
    ...overrides
  };
}

function makeFakeDevice({ failUntilAttempt = 0 } = {}) {
  let connectCount = 0;
  const listeners = new Map();
  const writtenOpcodes = [];

  const mkChar = () => {
    const cListeners = new Map();
    return {
      addEventListener(ev, fn) {
        if (!cListeners.has(ev)) cListeners.set(ev, new Set());
        cListeners.get(ev).add(fn);
      },
      removeEventListener(ev, fn) {
        cListeners.get(ev)?.delete(fn);
      },
      async startNotifications() {},
      async stopNotifications() {},
      async readValue() {
        return new DataView(new Uint8Array([0x06, 0x00, 0, 10, 255, 2, 247, 0]).buffer);
      },
      async writeValue(u8) {
        writtenOpcodes.push(Array.from(u8));
      }
    };
  };

  const dataChar = mkChar();
  const ctrlChar = mkChar();
  const statusChar = mkChar();

  const device = {
    name: "TensionBudget-FD92",
    addEventListener(ev, fn) {
      if (!listeners.has(ev)) listeners.set(ev, new Set());
      listeners.get(ev).add(fn);
    },
    removeEventListener(ev, fn) {
      listeners.get(ev)?.delete(fn);
    },
    triggerDisconnect() {
      this.gatt.connected = false;
      for (const fn of listeners.get("gattserverdisconnected") || []) fn();
    },
    gatt: {
      connected: false,
      async connect() {
        connectCount++;
        if (connectCount <= failUntilAttempt) {
          throw new Error(`Transient fail #${connectCount}`);
        }
        this.connected = true;
        return {
          async getPrimaryService() {
            return {
              async getCharacteristic(uuid) {
                if (uuid.startsWith("e82d")) return dataChar;
                if (uuid.startsWith("acc7")) return ctrlChar;
                return statusChar;
              }
            };
          }
        };
      },
      disconnect() {
        this.connected = false;
      }
    }
  };

  function setMockBluetooth(device) {
    Object.defineProperty(globalThis, "navigator", {
      value: {
        bluetooth: {
          async requestDevice() {
            return device;
          }
        }
      },
      configurable: true
    });
  }

  return { device, writtenOpcodes, getConnectCount: () => connectCount, setMockBluetooth };
}

test("unexpected BLE disconnect retries and auto-resumes stream + batch size", async () => {
  const { device, writtenOpcodes, getConnectCount, setMockBluetooth } = makeFakeDevice({ failUntilAttempt: 0 });
  const origConnect = device.gatt.connect.bind(device.gatt);
  let calls = 0;
  device.gatt.connect = async () => {
    calls++;
    if (calls === 2) {
      throw new Error("Board briefly lost");
    }
    return origConnect();
  };

  setMockBluetooth(device);

  const states = [];
  const transport = new BleTransport(makeMockCfg(), {
    onConnectionChange: (st) => states.push(st)
  });

  await transport.connect(false);
  await transport.setBatchSize(25);
  await transport.startStream();
  writtenOpcodes.length = 0;

  // Simulate movement drop
  device.triggerDisconnect();

  // Wait up to 400ms for retry #1 (fails) + retry #2 (succeeds)
  await new Promise((r) => setTimeout(r, 250));

  assert.equal(transport.connected, true);
  assert.ok(getConnectCount() >= 2);
  assert.ok(states.some((s) => s.reconnecting === true && s.attempt === 1));
  assert.ok(writtenOpcodes.some((op) => op[0] === 0x04 && op[1] === 25), "should restore Batch N=25");
  assert.ok(writtenOpcodes.some((op) => op[0] === 0x01), "should auto-resume START_STREAM");
});

test("manual disconnect does NOT trigger auto-reconnect", async () => {
  const { device, setMockBluetooth } = makeFakeDevice();
  setMockBluetooth(device);

  const states = [];
  const transport = new BleTransport(makeMockCfg(), {
    onConnectionChange: (st) => states.push(st)
  });

  await transport.connect(false);
  await transport.startStream();
  await transport.disconnect();
  device.triggerDisconnect();

  await new Promise((r) => setTimeout(r, 120));
  assert.equal(transport.connected, false);
  assert.equal(states.some((s) => s.reconnecting === true), false);
});

test("exhausting max reconnect attempts stops cleanly with exhausted=true", async () => {
  const { device, setMockBluetooth } = makeFakeDevice();
  const origConnect = device.gatt.connect.bind(device.gatt);
  let calls = 0;
  device.gatt.connect = async () => {
    calls++;
    if (calls === 1) return origConnect();
    throw new Error("Power off");
  };

  setMockBluetooth(device);

  const states = [];
  const transport = new BleTransport(makeMockCfg(), {
    onConnectionChange: (st) => states.push(st)
  });

  await transport.connect(false);
  device.triggerDisconnect();

  await new Promise((r) => setTimeout(r, 250));
  const last = states[states.length - 1];
  assert.equal(last.connected, false);
  assert.equal(last.reconnecting, false);
  assert.equal(last.exhausted, true);
  assert.equal(last.canReconnect, true);
});
