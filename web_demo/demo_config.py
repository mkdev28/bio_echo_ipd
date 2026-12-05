"""
demo_config.py — Centralized demo-only parameters for TensionBudget web_demo/.
All physiological thresholds, filter bands, RMS windows, and scoring weights
come strictly from chordspy.tensionbudget.config.TBConfig (Global Rule 4).
"""

# ── Demo Mode & Timing ──────────────────────────────────────────────────────
DEMO_MODE = True
DEMO_EPOCH_DURATION_S = 60          # Demo epochs: 60 s (production stays 300 s)
PROD_EPOCH_DURATION_S = 300         # Production / parity-test epoch length
SAMPLE_RATE_HZ = 500
CHANNELS = 2

# ── BLE Protocol v1 & Gap Policy ────────────────────────────────────────────
BLE_DEVICE_NAME_PREFIX = "TensionBudget-"
BLE_SERVICE_UUID = "716d1e01-5228-4d2e-976a-4f295322f313"
BLE_DATA_CHAR_UUID = "e82dd823-7faf-4a32-9b86-513a6f48a823"
BLE_CONTROL_CHAR_UUID = "acc73d23-9e5f-48e5-b232-92245e4816cd"
BLE_STATUS_CHAR_UUID = "78782e38-8b62-4b56-af4b-5ed547eee486"
DEFAULT_BATCH_SIZE = 10
GAP_HOLD_MAX_SAMPLES = 50           # <= 50 samples: hold last value; > 50: reset filter + mark incomplete

# ── Notch & Processing Parity Controls (Amendment A1) ───────────────────────
# Desktop live path (StreamingChannelProcessor) leaves notch_sos=None when
# TBConfig.NOTCH_ENABLED == "auto". Keep False by default to match the
# 21-person dataset; detect_mains_interference() is still run and logged in metadata.
FORCE_LIVE_NOTCH = False

# ── Calibration & Live Dashboard Buffers ────────────────────────────────────
# Set SHORTED_NOISE_RMS_* from Layer 2C 60s shorted-input bench test (0.1 mV units).
# A14: require ref_rms >= CALIBRATION_MIN_NOISE_RATIO * noise_rms (fallback MIN_CALIBRATION_REF_RMS).
SHORTED_NOISE_RMS_LEFT = None       # Fill from Layer 2C (0.1 mV units)
SHORTED_NOISE_RMS_RIGHT = None      # Fill from Layer 2C (0.1 mV units)
CALIBRATION_MIN_NOISE_RATIO = 10.0
MIN_CALIBRATION_REF_RMS = 10.0      # Fallback floor (1.0 mV) when Layer 2C noise is unset
CLIP_CEIL_DECI_MV = 28000           # ~2.8 V practical linear ADC ceiling on ESP32-C3
LIVE_BUFFER_S = 10                  # Rolling live waveform/live-metric buffer (matches desktop app)
LIVE_UPDATE_INTERVAL_MS = 200       # Live analytics/scoring snapshot cadence
MIN_SPECTRAL_SAMPLES = 256          # Minimum filtered samples required for Welch fatigue call
MIN_EPOCH_DUR_MIN_GUARD = 0.1       # Denominator floor for gap_frequency_per_min

# ── Cloud Ingestion Defaults ────────────────────────────────────────────────
CLOUD_USER_NAME = "DemoUser"
CLOUD_MODE = "web_ble"
CLOUD_PROCESSING_VERSION = "web_ble_demo_v1"
