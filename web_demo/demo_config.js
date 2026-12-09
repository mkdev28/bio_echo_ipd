// demo_config.js — Mirrored client-side configuration for web_demo/
// Keep UUIDs synchronized with firmware_xiao/src/uuids.h and web_demo/demo_config.py.

window.TB_DEMO_CONFIG = {
  DEMO_MODE: true,
  DEMO_EPOCH_DURATION_S: 60,
  PROD_EPOCH_DURATION_S: 300,
  SAMPLE_RATE_HZ: 500,
  CHANNELS: 2,

  // BLE Protocol v1 (mirrored from firmware_xiao/src/uuids.h)
  BLE_DEVICE_NAME_PREFIX: "TensionBudget-",
  BLE_SERVICE_UUID: "716d1e01-5228-4d2e-976a-4f295322f313",
  BLE_DATA_CHAR_UUID: "e82dd823-7faf-4a32-9b86-513a6f48a823",
  BLE_CONTROL_CHAR_UUID: "acc73d23-9e5f-48e5-b232-92245e4816cd",
  BLE_STATUS_CHAR_UUID: "78782e38-8b62-4b56-af4b-5ed547eee486",
  DEFAULT_BATCH_SIZE: 10,
  GAP_HOLD_MAX_SAMPLES: 50,

  // Pyodide >= 0.27.0 required for NumPy 2.x (np.trapezoid in spectral.py)
  PYODIDE_INDEX_URL: "https://cdn.jsdelivr.net/pyodide/v0.27.5/full/",

  // Brand & Cloud defaults
  BRAND_NAME: "BioEcho",
  CLOUD_USER_NAME: "DemoUser",
  CLOUD_MODE: "web_ble",
  CLOUD_PROCESSING_VERSION: "web_ble_demo_v1",
  SUPABASE_EDGE_URL: "https://khsrpxzckidhmzdpihfu.supabase.co/functions/v1/ingest-session",
  SUPABASE_ANON_KEY: "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6Imtoc3JweHpja2lkaG16ZHBpaGZ1Iiwicm9sZSI6ImFub24iLCJpYXQiOjE3ODU5MDcwMzEsImV4cCI6MjEwMTQ4MzAzMX0.JZPqjksQuXOPlQDwTDBuMEKciXE4dWrdr0hQt1qGyaA",

  // Calibration thresholds (Layer 2C shorted-input bench values, 0.1 mV units)
  SHORTED_NOISE_RMS_LEFT: 30.45,
  SHORTED_NOISE_RMS_RIGHT: 26.43,
  CALIBRATION_MIN_NOISE_RATIO: 10.0,
  MIN_CALIBRATION_REF_RMS: 10.0,     // Fallback floor (1.0 mV)
  CLIP_CEIL_DECI_MV: 28000,          // ~2.8 V practical linear ADC ceiling

  // BLE auto-reconnect settings (silent multi-attempt recovery on slight movement)
  BLE_AUTO_RECONNECT: true,
  BLE_RECONNECT_DELAYS_MS: [500, 1000, 1500, 2000, 2500, 3000, 4000, 5000],

  // Live UI & replay defaults (A8: live snapshot cadence = 1000 ms)
  LIVE_WAVEFORM_SAMPLES: 650,
  LIVE_SNAPSHOT_CADENCE_MS: 1000,
  LIVE_METRICS_CADENCE_SAMPLES: 500, // 1000 ms at 500 Hz
  WORKER_CHUNK_BATCH_MS: 100,        // A6: batch >= 100 ms before posting to worker
  WORKER_BACKPRESSURE_QUEUE_MAX: 4,  // A7: skip live snapshots if pending > threshold
  DEFAULT_REPLAY_CHUNK_SIZE: 10
};
