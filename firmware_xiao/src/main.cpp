/*
 * TensionBudget — XIAO ESP32-C3 Bilateral sEMG Firmware (Layer 2: Protocol v1)
 * =============================================================================
 * Stack: PlatformIO + Arduino-ESP32 3.x (ESP-IDF 5.x) + NimBLE-Arduino 2.x
 *
 * Build modes (configured in platformio.ini):
 *   -DTEST_RAMP=1 : Step 2A deterministic counter ramp at 500 Hz (no ADC needed)
 *   -DTEST_RAMP=0 : Step 2B real dual-channel ADC1 DMA (4000 Hz total = 2000 Hz/ch,
 *                   4x averaged to 500 Hz, eFuse curve-fitting calibrated 0.1 mV uint16)
 *                   with automatic hardware-timer fallback.
 *
 * Pin assignment (Seeed Studio XIAO ESP32-C3):
 *   Default (recommended): Left -> D1 (GPIO3 / ADC1_CH3), Right -> D2 (GPIO4 / ADC1_CH4)
 *   Soldered hardware (-DUSE_SOLDERED_D0_D1=1):
 *     - Left BioAmp EXG Pill OUT  -> D0 (GPIO2 / ADC1_CH2)  [strapping pin: verify 20x boot]
 *     - Right BioAmp EXG Pill OUT -> D1 (GPIO3 / ADC1_CH3)
 *   - Shared BioAmp VCC         -> 3.3V
 *   - Shared BioAmp GND         -> GND
 *   NOTE: GPIO5 (D3, ADC2) is always avoided (ADC2 conflicts with BLE).
 */

#include <Arduino.h>
#include <NimBLEDevice.h>
#ifdef USING_NIMBLE_ARDUINO_HEADERS
#include "nimble/nimble/host/include/host/ble_gatt.h"
#else
#include "host/ble_gatt.h"
#endif
#include <esp_mac.h>
#include <esp_adc/adc_continuous.h>
#include <esp_adc/adc_oneshot.h>
#include <esp_adc/adc_cali.h>
#include <esp_adc/adc_cali_scheme.h>
#include <soc/soc_caps.h>
#include <math.h>
#include <string.h>

#include "uuids.h"
#include "tb_protocol.h"

#ifndef TEST_RAMP
#define TEST_RAMP 1
#endif

#ifndef USE_SOLDERED_D0_D1
#define USE_SOLDERED_D0_D1 0
#endif

// ESP32-C3 adc_continuous + NimBLE stalled into ~65-sample/2s bursts in hardware testing.
// Default USE_ADC_DMA=0 uses the 500 Hz hardware timer + calibrated adc_oneshot (0-gap 500.0 Hz).
#ifndef USE_ADC_DMA
#define USE_ADC_DMA 0
#endif

// ── Physical Pin & ADC Configuration ────────────────────────────────────────
#if USE_SOLDERED_D0_D1
static constexpr int           LEFT_GPIO         = 2;            // XIAO D0 -> GPIO2 (ADC1_CH2, soldered hardware)
static constexpr int           RIGHT_GPIO        = 3;            // XIAO D1 -> GPIO3 (ADC1_CH3)
static constexpr adc_channel_t LEFT_ADC_CHANNEL  = ADC_CHANNEL_2;
static constexpr adc_channel_t RIGHT_ADC_CHANNEL = ADC_CHANNEL_3;
#else
static constexpr int           LEFT_GPIO         = 3;            // XIAO D1 -> GPIO3 (ADC1_CH3)
static constexpr int           RIGHT_GPIO        = 4;            // XIAO D2 -> GPIO4 (ADC1_CH4)
static constexpr adc_channel_t LEFT_ADC_CHANNEL  = ADC_CHANNEL_3;
static constexpr adc_channel_t RIGHT_ADC_CHANNEL = ADC_CHANNEL_4;
static_assert(LEFT_GPIO != 2 && RIGHT_GPIO != 2, "GPIO2 is a boot strapping pin — use D1/D2");
#endif
static_assert(LEFT_GPIO != 5 && RIGHT_GPIO != 5, "GPIO5 is ADC2 (conflicts with BLE) — avoid D3");

static constexpr uint8_t  ADC_OVERSAMPLES        = 4;            // 2000 Hz/ch -> 500 Hz output
static constexpr uint32_t ADC_DMA_TOTAL_FREQ_HZ  = TB_OUTPUT_RATE_HZ * TB_CHANNEL_COUNT * ADC_OVERSAMPLES; // 4000 Hz
static constexpr size_t   ADC_DMA_SAMPLES_FRAME  = 10;           // 10 bilateral 500Hz samples per DMA read (20 ms)
static constexpr size_t   ADC_DMA_CONV_PER_FRAME = ADC_DMA_SAMPLES_FRAME * TB_CHANNEL_COUNT * ADC_OVERSAMPLES; // 80
static constexpr size_t   ADC_DMA_FRAME_BYTES    = ADC_DMA_CONV_PER_FRAME * SOC_ADC_DIGI_RESULT_BYTES;
static constexpr size_t   SAMPLE_QUEUE_DEPTH     = 512;          // > 1.0 s buffer at 500 Hz

static_assert(
    ADC_DMA_TOTAL_FREQ_HZ >= SOC_ADC_SAMPLE_FREQ_THRES_LOW &&
    ADC_DMA_TOTAL_FREQ_HZ <= SOC_ADC_SAMPLE_FREQ_THRES_HIGH,
    "ADC DMA total frequency out of ESP32-C3 hardware limits"
);

#ifdef ADC_ATTEN_DB_12
static constexpr adc_atten_t TB_ADC_ATTEN = ADC_ATTEN_DB_12;
#else
static constexpr adc_atten_t TB_ADC_ATTEN = ADC_ATTEN_DB_11;
#endif

// ── Runtime State ───────────────────────────────────────────────────────────
static NimBLEServer*         pServer      = nullptr;
static NimBLECharacteristic* pDataChar    = nullptr;
static NimBLECharacteristic* pControlChar = nullptr;
static NimBLECharacteristic* pStatusChar  = nullptr;

static QueueHandle_t     sampleQueue      = nullptr;
static SemaphoreHandle_t timerSem         = nullptr;
static hw_timer_t*       acqTimer         = nullptr;

static adc_continuous_handle_t s_adcHandle     = nullptr;
static adc_oneshot_unit_handle_t s_oneshotHandle = nullptr;
static adc_cali_handle_t       s_caliLeft      = nullptr;
static adc_cali_handle_t       s_caliRight     = nullptr;
static bool                    s_caliLeftOk    = false;
static bool                    s_caliRightOk   = false;

static volatile bool     bleConnected     = false;
static volatile bool     dataSubscribed   = false;
static volatile bool     streamingActive  = false;
static volatile bool     overflowPending  = false;
static volatile uint16_t negotiatedMtu    = 23;
static volatile uint8_t  activeBatchSize  = TB_DEFAULT_BATCH_SIZE;
static volatile bool     userSetBatchSize = false;
static uint8_t           activeAcqMode    = TEST_RAMP ? TB_ACQ_TEST_RAMP : TB_ACQ_ADC_TIMER_FALLBACK;

static uint32_t          txSampleIndex    = 0;
static uint32_t          rampCounter      = 0;

// 1 Hz diagnostic counters
static uint32_t          dbgSamplesProduced = 0;
static uint32_t          dbgNotifsSent      = 0;
static uint32_t          dbgOverflowCount   = 0;
static uint32_t          lastDiagMs         = 0;

static BilateralSample   txBatchBuf[TB_MAX_BATCH_SIZE];
static uint8_t           txPacketBuf[TB_MAX_PACKET_BYTES];
static uint8_t           txBatchFill      = 0;
static uint32_t          txBatchFirstIdx  = 0;

// ── Battery Helper ──────────────────────────────────────────────────────────
// XIAO ESP32-C3 has no internal VBAT divider without external resistors.
// Define -DBATT_ADC_PIN=<gpio> if a 1:1 divider is connected; otherwise 255 = USB/unknown.
static uint8_t readBatteryPercent() {
#ifdef BATT_ADC_PIN
  uint32_t mv = analogReadMilliVolts(BATT_ADC_PIN) * 2; // Assumes 1:1 voltage divider
  if (mv >= 4200) return 100;
  if (mv <= 3300) return 0;
  return static_cast<uint8_t>(((mv - 3300) * 100UL) / 900UL);
#else
  return 255; // Powered via USB power bank or unmonitored LiPo
#endif
}

static inline uint16_t clampDeciMv(int32_t deci_mv) {
  if (deci_mv < 0) return 0;
  if (deci_mv > 65535) return 65535;
  return static_cast<uint16_t>(deci_mv);
}

static void pushSampleToQueue(const BilateralSample& s) {
  if (xQueueSend(sampleQueue, &s, 0) != pdTRUE) {
    // Queue full: drop oldest sample so newest data fits, and mark overflow flag
    BilateralSample dropped;
    (void)xQueueReceive(sampleQueue, &dropped, 0);
    (void)xQueueSend(sampleQueue, &s, 0);
    overflowPending = true;
    dbgOverflowCount++;
  }
  dbgSamplesProduced++;
}

static void resetStreamBuffers() {
  if (sampleQueue != nullptr) {
    xQueueReset(sampleQueue);
  }
  txBatchFill     = 0;
  txSampleIndex   = 0;
  txBatchFirstIdx = 0;
  rampCounter     = 0;
  overflowPending = false;
}

static void sendStatusNotification(uint8_t opcode, uint8_t statusCode, bool notify) {
  if (pStatusChar == nullptr) return;
  uint8_t payload[8];
  const uint16_t mtuSnapshot = negotiatedMtu;
  payload[0] = opcode;
  payload[1] = statusCode;
  payload[2] = streamingActive ? 1 : 0;
  payload[3] = activeBatchSize;
  payload[4] = readBatteryPercent();
  payload[5] = activeAcqMode;
  payload[6] = static_cast<uint8_t>(mtuSnapshot & 0xFF);
  payload[7] = static_cast<uint8_t>((mtuSnapshot >> 8) & 0xFF);

  pStatusChar->setValue(payload, sizeof(payload));
  if (notify && bleConnected) {
    pStatusChar->notify();
  }
}

// ── NimBLE Server & Characteristic Callbacks ────────────────────────────────
class TBServerCallbacks : public NimBLEServerCallbacks {
  void onConnect(NimBLEServer* server, NimBLEConnInfo& connInfo) override {
    bleConnected     = true;
    userSetBatchSize = false;
    negotiatedMtu    = connInfo.getMTU();
    uint8_t maxN     = tb_max_batch_for_mtu(negotiatedMtu);
    if (activeBatchSize > maxN) {
      activeBatchSize = maxN;
    }
    // Initiate peripheral-side MTU exchange so Web Bluetooth (which has no requestMtu() API)
    // can negotiate up from default 23 B (20 B payload) to TB_TARGET_ATT_MTU (247 B).
    int mtuRc = ble_gattc_exchange_mtu(connInfo.getConnHandle(), nullptr, nullptr);
    Serial.printf("[BLE] Connected handle=%u MTU=%u maxN=%u exchange_mtu_rc=%d\n",
                  connInfo.getConnHandle(), negotiatedMtu, maxN, mtuRc);
    sendStatusNotification(0x00, TB_STATUS_OK, false);
  }

  void onDisconnect(NimBLEServer* server, NimBLEConnInfo& connInfo, int reason) override {
    bleConnected     = false;
    dataSubscribed   = false;
    streamingActive  = false;
    userSetBatchSize = false;
    activeBatchSize  = TB_DEFAULT_BATCH_SIZE;
    resetStreamBuffers();
    Serial.printf("[BLE] Disconnected reason=%d — restarting advertising\n", reason);
    NimBLEDevice::getAdvertising()->start();
  }

  void onMTUChange(uint16_t MTU, NimBLEConnInfo& connInfo) override {
    negotiatedMtu = MTU;
    uint8_t maxN  = tb_max_batch_for_mtu(MTU);
    if (!userSetBatchSize) {
      activeBatchSize = (TB_DEFAULT_BATCH_SIZE <= maxN) ? TB_DEFAULT_BATCH_SIZE : maxN;
    } else if (activeBatchSize > maxN) {
      activeBatchSize = maxN;
    }
    Serial.printf("[BLE] MTU updated to %u (maxN=%u, activeN=%u)\n",
                  MTU, maxN, activeBatchSize);
    sendStatusNotification(0x00, TB_STATUS_OK, true);
  }
};

class TBDataCallbacks : public NimBLECharacteristicCallbacks {
  void onSubscribe(NimBLECharacteristic* pChar, NimBLEConnInfo& connInfo, uint16_t subValue) override {
    dataSubscribed = (subValue != 0);
    Serial.printf("[BLE] Data subscription subValue=%u\n", subValue);
    if (dataSubscribed && !streamingActive) {
      // Auto-start when client subscribes so both nRF Connect & web_demo start cleanly
      resetStreamBuffers();
      streamingActive = true;
    } else if (!dataSubscribed) {
      streamingActive = false;
    }
    sendStatusNotification(0x00, TB_STATUS_OK, false);
  }
};

class TBControlCallbacks : public NimBLECharacteristicCallbacks {
  void onWrite(NimBLECharacteristic* pChar, NimBLEConnInfo& connInfo) override {
    std::string rx = pChar->getValue();
    if (rx.empty()) {
      sendStatusNotification(0x00, TB_STATUS_INVALID_PARAM, true);
      return;
    }

    const uint8_t opcode = static_cast<uint8_t>(rx[0]);
    if (opcode == TB_CMD_START_STREAM) {
      resetStreamBuffers();
      streamingActive = true;
      Serial.println("[CTRL] START_STREAM");
      sendStatusNotification(opcode, TB_STATUS_OK, true);
    } else if (opcode == TB_CMD_STOP_STREAM) {
      streamingActive = false;
      Serial.println("[CTRL] STOP_STREAM");
      sendStatusNotification(opcode, TB_STATUS_OK, true);
    } else if (opcode == TB_CMD_SET_BATCH_SIZE) {
      if (rx.size() < 2) {
        sendStatusNotification(opcode, TB_STATUS_INVALID_PARAM, true);
        return;
      }
      uint8_t reqN = static_cast<uint8_t>(rx[1]);
      uint8_t maxN = tb_max_batch_for_mtu(negotiatedMtu);
      if (reqN < 1 || reqN > maxN) {
        Serial.printf("[CTRL] SET_BATCH_SIZE invalid reqN=%u (maxN=%u)\n", reqN, maxN);
        sendStatusNotification(opcode, TB_STATUS_INVALID_PARAM, true);
        return;
      }
      activeBatchSize = reqN;
      userSetBatchSize = true;
      Serial.printf("[CTRL] SET_BATCH_SIZE N=%u (pkt=%u bytes)\n",
                    activeBatchSize,
                    static_cast<unsigned>(TB_PACKET_HEADER_BYTES + activeBatchSize * TB_BYTES_PER_SAMPLE_ALL));
      sendStatusNotification(opcode, TB_STATUS_OK, true);
    } else if (opcode == TB_CMD_GET_STATUS) {
      sendStatusNotification(opcode, TB_STATUS_OK, true);
    } else {
      Serial.printf("[CTRL] Unknown opcode=0x%02X\n", opcode);
      sendStatusNotification(opcode, TB_STATUS_UNKNOWN_CMD, true);
    }
  }
};

// ── Shared ADC Calibration & Oneshot Setup ─────────────────────────────────
#if !TEST_RAMP
static bool initAdcCalibration(adc_channel_t ch, adc_cali_handle_t* outHandle) {
#if ADC_CALI_SCHEME_CURVE_FITTING_SUPPORTED
  adc_cali_curve_fitting_config_t caliCfg = {
      .unit_id  = ADC_UNIT_1,
      .chan     = ch,
      .atten    = TB_ADC_ATTEN,
      .bitwidth = ADC_BITWIDTH_12,
  };
  if (adc_cali_create_scheme_curve_fitting(&caliCfg, outHandle) == ESP_OK) {
    return true;
  }
#endif
  *outHandle = nullptr;
  return false;
}

static inline int32_t rawToMillivolts(adc_channel_t ch, uint32_t raw) {
  int mv = 0;
  if (ch == LEFT_ADC_CHANNEL && s_caliLeftOk && s_caliLeft != nullptr) {
    if (adc_cali_raw_to_voltage(s_caliLeft, static_cast<int>(raw), &mv) == ESP_OK) {
      return mv;
    }
  } else if (ch == RIGHT_ADC_CHANNEL && s_caliRightOk && s_caliRight != nullptr) {
    if (adc_cali_raw_to_voltage(s_caliRight, static_cast<int>(raw), &mv) == ESP_OK) {
      return mv;
    }
  }
  // Linear fallback if eFuse curve-fitting calibration is unavailable
  return static_cast<int32_t>((raw * 3100UL) / 4095UL);
}

static bool initOneshotAdc() {
  adc_oneshot_unit_init_cfg_t unitCfg = {};
  unitCfg.unit_id  = ADC_UNIT_1;
  unitCfg.ulp_mode = ADC_ULP_MODE_DISABLE;
  if (adc_oneshot_new_unit(&unitCfg, &s_oneshotHandle) != ESP_OK) {
    s_oneshotHandle = nullptr;
    return false;
  }

  adc_oneshot_chan_cfg_t chanCfg = {};
  chanCfg.atten    = TB_ADC_ATTEN;
  chanCfg.bitwidth = ADC_BITWIDTH_12;
  if (adc_oneshot_config_channel(s_oneshotHandle, LEFT_ADC_CHANNEL, &chanCfg) != ESP_OK ||
      adc_oneshot_config_channel(s_oneshotHandle, RIGHT_ADC_CHANNEL, &chanCfg) != ESP_OK) {
    adc_oneshot_del_unit(s_oneshotHandle);
    s_oneshotHandle = nullptr;
    return false;
  }

  s_caliLeftOk  = initAdcCalibration(LEFT_ADC_CHANNEL, &s_caliLeft);
  s_caliRightOk = initAdcCalibration(RIGHT_ADC_CHANNEL, &s_caliRight);
  return true;
}
#endif

// ── Hardware Timer Acquisition (TEST_RAMP or Calibrated Oneshot Timer) ──────
void IRAM_ATTR onAcqTimerISR() {
  BaseType_t woken = pdFALSE;
  xSemaphoreGiveFromISR(timerSem, &woken);
  if (woken == pdTRUE) {
    portYIELD_FROM_ISR();
  }
}

#if !TEST_RAMP
static uint16_t readOversampledTimerDeciMv(adc_channel_t ch, uint8_t fallbackPin) {
  if (s_oneshotHandle != nullptr) {
    int raw = 0;
    (void)adc_oneshot_read(s_oneshotHandle, ch, &raw); // Dummy read after MUX switch to bleed S&H cap
    int32_t sumMv = 0;
    for (uint8_t i = 0; i < ADC_OVERSAMPLES; ++i) {
      if (adc_oneshot_read(s_oneshotHandle, ch, &raw) == ESP_OK && raw >= 0) {
        sumMv += rawToMillivolts(ch, static_cast<uint32_t>(raw));
      }
    }
    return clampDeciMv((sumMv * 10 + (ADC_OVERSAMPLES / 2)) / ADC_OVERSAMPLES);
  }

  (void)analogReadMilliVolts(fallbackPin);
  uint32_t sumMv = 0;
  for (uint8_t i = 0; i < ADC_OVERSAMPLES; ++i) {
    sumMv += analogReadMilliVolts(fallbackPin);
  }
  return clampDeciMv(static_cast<int32_t>((sumMv * 10UL + (ADC_OVERSAMPLES / 2)) / ADC_OVERSAMPLES));
}
#endif

static void timerAcqTask(void* arg) {
  (void)arg;
  for (;;) {
    if (xSemaphoreTake(timerSem, portMAX_DELAY) == pdTRUE) {
      if (!streamingActive) {
        continue;
      }
      BilateralSample s;
#if TEST_RAMP
      s.ch0 = static_cast<uint16_t>(rampCounter & 0xFFFFU);
      s.ch1 = static_cast<uint16_t>((rampCounter + 1000U) & 0xFFFFU);
      rampCounter++;
#else
      s.ch0 = readOversampledTimerDeciMv(LEFT_ADC_CHANNEL, LEFT_GPIO);
      s.ch1 = readOversampledTimerDeciMv(RIGHT_ADC_CHANNEL, RIGHT_GPIO);
#endif
      pushSampleToQueue(s);
    }
  }
}

static void startTimerAcquisition() {
#if !TEST_RAMP
  if (!initOneshotAdc()) {
    Serial.println("[ADC] adc_oneshot init failed — using Arduino analogReadMilliVolts fallback");
    analogReadResolution(12);
    analogSetAttenuation(ADC_11db);
    pinMode(LEFT_GPIO, INPUT);
    pinMode(RIGHT_GPIO, INPUT);
  }
#endif
  timerSem = xSemaphoreCreateBinary();
  xTaskCreate(timerAcqTask, "tb_timer_acq", 4096, nullptr, 5, nullptr);

  acqTimer = timerBegin(1000000); // 1 MHz tick -> 1 us resolution
  timerAttachInterrupt(acqTimer, &onAcqTimerISR);
  timerAlarm(acqTimer, TB_SAMPLE_INTERVAL_US, true, 0); // 2000 us = 500 Hz
}

// ── Continuous ADC DMA Acquisition (Optional via -DUSE_ADC_DMA=1) ───────────
#if !TEST_RAMP && USE_ADC_DMA

static void adcDmaTask(void* arg) {
  (void)arg;
  uint8_t dmaBuf[ADC_DMA_FRAME_BYTES];

  int32_t sumMvL = 0, sumMvR = 0;
  uint8_t cntL = 0, cntR = 0;

  // Small 16-entry per-channel deci-mV ring to pair L & R cleanly across frame splits
  uint16_t pairBufL[16];
  uint16_t pairBufR[16];
  uint8_t  headL = 0, tailL = 0, countL = 0;
  uint8_t  headR = 0, tailR = 0, countR = 0;

  for (;;) {
    uint32_t bytesRead = 0;
    esp_err_t ret = adc_continuous_read(s_adcHandle, dmaBuf, sizeof(dmaBuf), &bytesRead, pdMS_TO_TICKS(50));
    if (ret != ESP_OK || bytesRead == 0) {
      continue;
    }
    if (!streamingActive) {
      sumMvL = sumMvR = 0;
      cntL = cntR = 0;
      headL = tailL = countL = 0;
      headR = tailR = countR = 0;
      continue;
    }

    for (uint32_t i = 0; i + SOC_ADC_DIGI_RESULT_BYTES <= bytesRead; i += SOC_ADC_DIGI_RESULT_BYTES) {
      const auto* p = reinterpret_cast<const adc_digi_output_data_t*>(&dmaBuf[i]);
      const uint32_t chan = p->type2.channel;
      const uint32_t raw  = p->type2.data;

      if (chan == LEFT_ADC_CHANNEL) {
        sumMvL += rawToMillivolts(LEFT_ADC_CHANNEL, raw);
        cntL++;
        if (cntL >= ADC_OVERSAMPLES) {
          uint16_t deciL = clampDeciMv((sumMvL * 10 + (ADC_OVERSAMPLES / 2)) / ADC_OVERSAMPLES);
          sumMvL = 0;
          cntL = 0;
          if (countL < 16) {
            pairBufL[headL] = deciL;
            headL = (headL + 1) & 15;
            countL++;
          }
        }
      } else if (chan == RIGHT_ADC_CHANNEL) {
        sumMvR += rawToMillivolts(RIGHT_ADC_CHANNEL, raw);
        cntR++;
        if (cntR >= ADC_OVERSAMPLES) {
          uint16_t deciR = clampDeciMv((sumMvR * 10 + (ADC_OVERSAMPLES / 2)) / ADC_OVERSAMPLES);
          sumMvR = 0;
          cntR = 0;
          if (countR < 16) {
            pairBufR[headR] = deciR;
            headR = (headR + 1) & 15;
            countR++;
          }
        }
      }

      while (countL > 0 && countR > 0) {
        BilateralSample s;
        s.ch0 = pairBufL[tailL];
        s.ch1 = pairBufR[tailR];
        tailL = (tailL + 1) & 15;
        tailR = (tailR + 1) & 15;
        countL--;
        countR--;
        pushSampleToQueue(s);
      }
    }
  }
}

static bool startAdcDmaAcquisition() {
  adc_continuous_handle_cfg_t handleCfg = {
      .max_store_buf_size = static_cast<uint32_t>(ADC_DMA_FRAME_BYTES * 8),
      .conv_frame_size    = static_cast<uint32_t>(ADC_DMA_FRAME_BYTES),
  };
  if (adc_continuous_new_handle(&handleCfg, &s_adcHandle) != ESP_OK) {
    return false;
  }

  adc_digi_pattern_config_t patterns[2] = {};
  patterns[0].atten     = TB_ADC_ATTEN;
  patterns[0].channel   = LEFT_ADC_CHANNEL;
  patterns[0].unit      = ADC_UNIT_1;
  patterns[0].bit_width = ADC_BITWIDTH_12;

  patterns[1].atten     = TB_ADC_ATTEN;
  patterns[1].channel   = RIGHT_ADC_CHANNEL;
  patterns[1].unit      = ADC_UNIT_1;
  patterns[1].bit_width = ADC_BITWIDTH_12;

  adc_continuous_config_t digCfg = {
      .pattern_num    = TB_CHANNEL_COUNT,
      .adc_pattern    = patterns,
      .sample_freq_hz = ADC_DMA_TOTAL_FREQ_HZ,
      .conv_mode      = ADC_CONV_SINGLE_UNIT_1,
      .format         = ADC_DIGI_OUTPUT_FORMAT_TYPE2,
  };

  if (adc_continuous_config(s_adcHandle, &digCfg) != ESP_OK) {
    adc_continuous_deinit(s_adcHandle);
    s_adcHandle = nullptr;
    return false;
  }

  s_caliLeftOk  = initAdcCalibration(LEFT_ADC_CHANNEL, &s_caliLeft);
  s_caliRightOk = initAdcCalibration(RIGHT_ADC_CHANNEL, &s_caliRight);

  if (adc_continuous_start(s_adcHandle) != ESP_OK) {
    adc_continuous_deinit(s_adcHandle);
    s_adcHandle = nullptr;
    return false;
  }

  xTaskCreate(adcDmaTask, "tb_adc_dma", 4096, nullptr, 5, nullptr);
  return true;
}
#endif

// ── BLE Initialization ──────────────────────────────────────────────────────
static void setupBLE(const char* deviceName) {
  NimBLEDevice::init(deviceName);
  NimBLEDevice::setMTU(TB_TARGET_ATT_MTU);

  pServer = NimBLEDevice::createServer();
  pServer->setCallbacks(new TBServerCallbacks());
  pServer->advertiseOnDisconnect(true);

  NimBLEService* pService = pServer->createService(TB_SERVICE_UUID);

  pDataChar = pService->createCharacteristic(
      TB_DATA_CHAR_UUID,
      NIMBLE_PROPERTY::NOTIFY
  );
  pDataChar->setCallbacks(new TBDataCallbacks());

  pControlChar = pService->createCharacteristic(
      TB_CONTROL_CHAR_UUID,
      NIMBLE_PROPERTY::WRITE | NIMBLE_PROPERTY::WRITE_NR
  );
  pControlChar->setCallbacks(new TBControlCallbacks());

  pStatusChar = pService->createCharacteristic(
      TB_STATUS_CHAR_UUID,
      NIMBLE_PROPERTY::READ | NIMBLE_PROPERTY::NOTIFY
  );

  pService->start();
  sendStatusNotification(0x00, TB_STATUS_OK, false);

  NimBLEAdvertising* pAdv = NimBLEDevice::getAdvertising();
  NimBLEAdvertisementData advData;
  advData.setFlags(0x06); // General Discoverable + BR/EDR Not Supported
  advData.addServiceUUID(TB_SERVICE_UUID);
  pAdv->setAdvertisementData(advData);

  NimBLEAdvertisementData scanData;
  scanData.setName(deviceName);
  pAdv->setScanResponseData(scanData);
  pAdv->enableScanResponse(true);
  pAdv->start();
}

void setup() {
  Serial.begin(115200);
  delay(300);

  uint8_t btMac[6] = {0};
  esp_read_mac(btMac, ESP_MAC_BT);
  char deviceName[32];
  snprintf(deviceName, sizeof(deviceName), "%s%02X%02X", TB_DEVICE_NAME_PREFIX, btMac[4], btMac[5]);

  sampleQueue = xQueueCreate(SAMPLE_QUEUE_DEPTH, sizeof(BilateralSample));

#if TEST_RAMP
  activeAcqMode = TB_ACQ_TEST_RAMP;
  startTimerAcquisition();
#elif USE_ADC_DMA
  if (startAdcDmaAcquisition()) {
    activeAcqMode = TB_ACQ_ADC_DMA;
  } else {
    Serial.println("[ADC] Continuous DMA init failed — falling back to hardware timer");
    activeAcqMode = TB_ACQ_ADC_TIMER_FALLBACK;
    startTimerAcquisition();
  }
#else
  activeAcqMode = TB_ACQ_ADC_TIMER_FALLBACK;
  startTimerAcquisition();
#endif

  setupBLE(deviceName);

  Serial.println("============================================================");
  Serial.printf(" TensionBudget XIAO ESP32-C3 (Protocol v%u)\n", TB_PROTOCOL_VERSION);
  Serial.printf(" Device Name : %s\n", deviceName);
  Serial.printf(" Service UUID: %s\n", TB_SERVICE_UUID);
  Serial.printf(" Acq Mode    : %s (SOC ADC limits %u..%u Hz)\n",
                activeAcqMode == TB_ACQ_TEST_RAMP ? "TEST_RAMP" :
                (activeAcqMode == TB_ACQ_ADC_DMA ? "ADC_DMA (4000 Hz -> 4x avg)" : "ADC_TIMER_ONESHOT (500 Hz x 4x avg)"),
                static_cast<unsigned>(SOC_ADC_SAMPLE_FREQ_THRES_LOW),
                static_cast<unsigned>(SOC_ADC_SAMPLE_FREQ_THRES_HIGH));
  Serial.printf(" Pins        : Left=%s(GPIO%d/CH%d) Right=%s(GPIO%d/CH%d)\n",
                USE_SOLDERED_D0_D1 ? "D0" : "D1", LEFT_GPIO, static_cast<int>(LEFT_ADC_CHANNEL),
                USE_SOLDERED_D0_D1 ? "D1" : "D2", RIGHT_GPIO, static_cast<int>(RIGHT_ADC_CHANNEL));
  Serial.printf(" Batch N     : %u (%u bytes/packet)\n",
                activeBatchSize,
                static_cast<unsigned>(TB_PACKET_HEADER_BYTES + activeBatchSize * TB_BYTES_PER_SAMPLE_ALL));
  Serial.println("============================================================");

  lastDiagMs = millis();
}

void loop() {
  // Drain samples from queue and emit BLE notifications of activeBatchSize (N).
  // Block up to 5 ms on empty queue so FreeRTOS IDLE & NimBLE tasks never starve.
  if (bleConnected && dataSubscribed && streamingActive) {
    BilateralSample s;
    if (xQueueReceive(sampleQueue, &s, pdMS_TO_TICKS(5)) == pdTRUE) {
      do {
        if (txBatchFill == 0) {
          txBatchFirstIdx = txSampleIndex;
        }
        txBatchBuf[txBatchFill++] = s;
        txSampleIndex++;

        const uint8_t targetN = activeBatchSize;
        if (txBatchFill >= targetN) {
          uint8_t flags = 0;
          if (overflowPending) {
            flags |= TB_FLAG_DEVICE_OVERFLOW;
            overflowPending = false;
          }
          const uint8_t batt = readBatteryPercent();
          if (batt != 255 && batt < 20) {
            flags |= TB_FLAG_LOW_BATTERY;
          }

          const size_t pktLen = tb_encode_packet(
              txPacketBuf, flags, txBatchFirstIdx, txBatchBuf, txBatchFill);
          pDataChar->setValue(txPacketBuf, pktLen);
          pDataChar->notify();
          dbgNotifsSent++;
          txBatchFill = 0;
        }
      } while (xQueueReceive(sampleQueue, &s, 0) == pdTRUE);
    }
  } else {
    vTaskDelay(pdMS_TO_TICKS(5));
  }

  // 1 Hz Serial diagnostic summary
  const uint32_t nowMs = millis();
  if (nowMs - lastDiagMs >= 1000) {
    const float elapsedS = (nowMs - lastDiagMs) / 1000.0f;
    const float hz = dbgSamplesProduced / elapsedS;
    const float notifsS = dbgNotifsSent / elapsedS;
    const UBaseType_t qDepth = sampleQueue != nullptr ? uxQueueMessagesWaiting(sampleQueue) : 0;

    Serial.printf("[DIAG] rate=%.1f Hz | notif=%.1f/s | mtu=%u | N=%u | q=%u | ovf=%lu | mode=%u | stream=%u\n",
                  hz, notifsS, negotiatedMtu, activeBatchSize,
                  static_cast<unsigned>(qDepth),
                  static_cast<unsigned long>(dbgOverflowCount),
                  activeAcqMode,
                  streamingActive ? 1U : 0U);

    dbgSamplesProduced = 0;
    dbgNotifsSent      = 0;
    lastDiagMs         = nowMs;
  }
}
