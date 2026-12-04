/*
 * TensionBudget — Dual-Channel (Left & Right) 500 Hz sEMG Firmware for ESP32-C3
 * =============================================================================
 * Supports BOTH USB Serial (230400 baud, CSV "left,right\n") AND Bluetooth Low
 * Energy (BLE 5.0 via the ESP32-C3 onboard PCB/patch antenna) at 500 Hz.
 *
 * WIRING (Seeed Studio XIAO ESP32-C3 / ESP32-C3 ADC1 — safe with BLE radio):
 *   - Left BioAmp EXG Pill OUT  -> A0 (D0 / GPIO2 on XIAO ESP32-C3)
 *   - Right BioAmp EXG Pill OUT -> A1 (D1 / GPIO3 on XIAO ESP32-C3)
 *   - Shared BioAmp VCC         -> 3.3V
 *   - Shared BioAmp GND         -> GND
 *   NOTE: Do NOT move EMG inputs to A3/D3 (GPIO5 = ADC2); ADC2 conflicts with BLE/Wi-Fi.
 *
 * ACCURACY & CROSSTALK PREVENTION:
 *   - Uses ESP32-C3 factory eFuse-calibrated analogReadMilliVolts() (linear, 0-3100 mV)
 *     instead of raw uncalibrated analogRead() to eliminate ADC non-linearity.
 *   - Performs 1 dummy ADC read + discard immediately after switching multiplexer
 *     between GPIO0 and GPIO1 to bleed off residual S&H capacitor charge (prevents
 *     Left-to-Right channel crosstalk), followed by 4x oversampling average.
 *
 * BLE PACKET PROTOCOL (500 Hz = 50 notifications/sec x 10 samples/notification):
 *   - Device Name  : "TensionBudget-ESP32C3"
 *   - Service UUID : 4fafc201-1fb5-459e-8fcc-c5c9c331914b
 *   - Data Char    : beb5483e-36e1-4688-b7f5-ea07361b26a8 (NOTIFY)
 *   - Control Char : 0000ff01-0000-1000-8000-00805f9b34fb (WRITE: "START"/"STOP")
 *   - Per sample   : 5 bytes [counter(1B), left_hi, left_lo, right_hi, right_lo]
 *                    (big-endian signed int16 in millivolts)
 *   - Per packet   : 10 samples = 50 bytes
 *
 * Arduino IDE Board Settings:
 *   - Board: "XIAO_ESP32C3" (Seeed Studio XIAO ESP32C3)
 *   - USB CDC On Boot: "Enabled" (default for XIAO_ESP32C3)
 */

#include <Arduino.h>
#include <BLEDevice.h>
#include <BLEServer.h>
#include <BLEUtils.h>
#include <BLE2902.h>

// ── Pin & Sampling Configuration ─────────────────────────────────────────────
static constexpr uint8_t  LEFT_EMG_PIN       = A0;      // XIAO ESP32-C3 A0 (GPIO2 / ADC1_CH2)
static constexpr uint8_t  RIGHT_EMG_PIN      = A1;      // XIAO ESP32-C3 A1 (GPIO3 / ADC1_CH3)
static constexpr uint32_t BAUD_RATE          = 230400;
static constexpr uint32_t SAMPLE_RATE_HZ     = 500;
static constexpr uint32_t SAMPLE_INTERVAL_US = 1000000UL / SAMPLE_RATE_HZ; // 2000 us
static constexpr uint8_t  ADC_OVERSAMPLES    = 4;       // 4x average per channel

// ── BLE GATT UUIDs (Compatible with Chords_BLE & TensionBudget) ──────────────
#define BLE_DEVICE_NAME   "TB-ESP32C3"
#define SERVICE_UUID      "4fafc201-1fb5-459e-8fcc-c5c9c331914b"
#define DATA_CHAR_UUID    "beb5483e-36e1-4688-b7f5-ea07361b26a8"
#define CONTROL_CHAR_UUID "0000ff01-0000-1000-8000-00805f9b34fb"

static constexpr size_t SAMPLES_PER_BLE_PKT = 10;
static constexpr size_t BYTES_PER_SAMPLE    = 5; // 1B counter + 2B Left + 2B Right
static constexpr size_t BLE_PACKET_BYTES    = SAMPLES_PER_BLE_PKT * BYTES_PER_SAMPLE; // 50B

// ── Runtime State ────────────────────────────────────────────────────────────
BLECharacteristic *pDataChar = nullptr;
BLEServer         *pServer   = nullptr;

volatile bool bleClientConnected = false;
volatile bool bleStreamEnabled   = true;
volatile bool usbStreamEnabled   = true;

uint8_t  sampleCounter = 0;
uint8_t  bleBuffer[BLE_PACKET_BYTES];
size_t   bleSampleIdx  = 0;
uint32_t nextSampleUs  = 0;
uint32_t lastAdvCheckMs = 0;
String   serialCmdBuf;

class TBServerCallbacks : public BLEServerCallbacks {
  void onConnect(BLEServer *server) override {
    bleClientConnected = true;
    bleStreamEnabled   = true;
    bleSampleIdx       = 0;
  }

  void onDisconnect(BLEServer *server) override {
    bleClientConnected = false;
    bleSampleIdx       = 0;
  }
};

class TBControlCallbacks : public BLECharacteristicCallbacks {
  void onWrite(BLECharacteristic *pChar) override {
    String cmd = String(pChar->getValue().c_str());
    cmd.trim();
    cmd.toUpperCase();
    if (cmd == "START") {
      bleStreamEnabled = true;
      bleSampleIdx     = 0;
    } else if (cmd == "STOP") {
      bleStreamEnabled = false;
    }
  }
};

// Reads one ADC1 channel with MUX-settling dummy read + eFuse mV oversampling
static inline int16_t readAccurateChannelMv(uint8_t pin) {
  (void)analogReadMilliVolts(pin); // Discard first reading after MUX switch to prevent crosstalk
  uint32_t acc = 0;
  for (uint8_t i = 0; i < ADC_OVERSAMPLES; ++i) {
    acc += analogReadMilliVolts(pin);
  }
  return static_cast<int16_t>(acc / ADC_OVERSAMPLES);
}

static void handleSerialCommand(String cmd) {
  cmd.trim();
  cmd.toUpperCase();
  if (cmd == "WHORU") {
    Serial.println("ESP32-C3");
  } else if (cmd == "START") {
    usbStreamEnabled = true;
  } else if (cmd == "STOP") {
    usbStreamEnabled = false;
  }
}

static void setupBLE() {
  BLEDevice::init(BLE_DEVICE_NAME);
  BLEDevice::setMTU(128);
  BLEDevice::setPower(ESP_PWR_LVL_P6);

  pServer = BLEDevice::createServer();
  pServer->setCallbacks(new TBServerCallbacks());
  pServer->advertiseOnDisconnect(true);

  BLEService *pService = pServer->createService(SERVICE_UUID);

  pDataChar = pService->createCharacteristic(
      DATA_CHAR_UUID,
      BLECharacteristic::PROPERTY_NOTIFY);
  pDataChar->addDescriptor(new BLE2902());

  BLECharacteristic *pCtrlChar = pService->createCharacteristic(
      CONTROL_CHAR_UUID,
      BLECharacteristic::PROPERTY_WRITE | BLECharacteristic::PROPERTY_WRITE_NR);
  pCtrlChar->setCallbacks(new TBControlCallbacks());

  pService->start();

  BLEAdvertising *pAdvertising = BLEDevice::getAdvertising();
  pAdvertising->addServiceUUID(SERVICE_UUID);
  pAdvertising->setScanResponse(true);
  pAdvertising->setName(BLE_DEVICE_NAME);
  pAdvertising->setMinPreferred(0x06); // Helps Windows/macOS fast discovery
  pAdvertising->setMaxPreferred(0x12);
  BLEDevice::startAdvertising();
}

void setup() {
  Serial.begin(BAUD_RATE);
  delay(200);

  // Configure 12-bit factory-calibrated ADC1 inputs
  analogReadResolution(12);
  analogSetAttenuation(ADC_11db);
  pinMode(LEFT_EMG_PIN, INPUT);
  pinMode(RIGHT_EMG_PIN, INPUT);

  setupBLE();

  nextSampleUs = micros() + SAMPLE_INTERVAL_US;
}

void loop() {
  // Handle incoming USB Serial control commands without blocking
  while (Serial.available() > 0) {
    char c = static_cast<char>(Serial.read());
    if (c == '\n' || c == '\r') {
      if (serialCmdBuf.length() > 0) {
        handleSerialCommand(serialCmdBuf);
        serialCmdBuf = "";
      }
    } else if (serialCmdBuf.length() < 32) {
      serialCmdBuf += c;
    }
  }

  // Watchdog: ensure BLE advertising stays active whenever no client is connected
  uint32_t nowMs = millis();
  if (!bleClientConnected && (nowMs - lastAdvCheckMs) >= 2000) {
    lastAdvCheckMs = nowMs;
    BLEAdvertising *pAdv = BLEDevice::getAdvertising();
    if (pAdv && !pAdv->isAdvertising()) {
      BLEDevice::startAdvertising();
    }
  }

  // Exact 500 Hz pacemaker (2000 us interval) with RTOS yield so NimBLE never starves
  uint32_t nowUs = micros();
  int32_t remainingUs = (int32_t)(nextSampleUs - nowUs);
  if (remainingUs > 0) {
    if (remainingUs > 1200) {
      vTaskDelay(1);
    }
    return;
  }
  nextSampleUs += SAMPLE_INTERVAL_US;
  // Resynchronize if loop stalled > 10 ms (e.g. during BLE connection setup)
  if ((int32_t)(nowUs - nextSampleUs) > 10000) {
    nextSampleUs = nowUs + SAMPLE_INTERVAL_US;
  }

  // Acquire independent Left (A0 / GPIO2) & Right (A1 / GPIO3) readings
  int16_t leftMv  = readAccurateChannelMv(LEFT_EMG_PIN);
  int16_t rightMv = readAccurateChannelMv(RIGHT_EMG_PIN);

  // 1. Stream over USB Serial only when host buffer has room (prevents 2s HWCDC block when using BLE-only)
  if (usbStreamEnabled && Serial && Serial.availableForWrite() >= 24) {
    Serial.print(leftMv);
    Serial.print(',');
    Serial.println(rightMv);
  }

  // 2. Pack & stream over BLE GATT when connected (10 samples/packet @ 50 Hz = 500 Hz)
  if (bleClientConnected && bleStreamEnabled) {
    size_t offset = bleSampleIdx * BYTES_PER_SAMPLE;
    bleBuffer[offset]     = sampleCounter;
    bleBuffer[offset + 1] = static_cast<uint8_t>((leftMv >> 8) & 0xFF);
    bleBuffer[offset + 2] = static_cast<uint8_t>(leftMv & 0xFF);
    bleBuffer[offset + 3] = static_cast<uint8_t>((rightMv >> 8) & 0xFF);
    bleBuffer[offset + 4] = static_cast<uint8_t>(rightMv & 0xFF);

    bleSampleIdx++;
    if (bleSampleIdx >= SAMPLES_PER_BLE_PKT) {
      pDataChar->setValue(bleBuffer, BLE_PACKET_BYTES);
      pDataChar->notify();
      bleSampleIdx = 0;
    }
  }

  sampleCounter++;
}
