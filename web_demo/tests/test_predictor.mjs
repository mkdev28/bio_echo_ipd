import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const { DISCLAIMER_TEXT, normalCdf, predictStrain } = require("../predictor.js");

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const weights = JSON.parse(
  fs.readFileSync(path.resolve(__dirname, "../model_weights.json"), "utf8")
);

test("returns collecting_data when fewer than 2 completed epochs exist", () => {
  const r0 = predictStrain([], weights);
  assert.equal(r0.status, "collecting_data");
  assert.equal(r0.epochsCompleted, 0);
  assert.equal(r0.disclaimer, DISCLAIMER_TEXT);

  const r1 = predictStrain([{ epoch_index: 1, eindex_live_left: 1.5 }], weights);
  assert.equal(r1.status, "collecting_data");
  assert.equal(r1.epochsCompleted, 1);
});

test("normalCdf matches standard normal values accurately", () => {
  assert.ok(Math.abs(normalCdf(0) - 0.5) < 1e-6);
  assert.ok(Math.abs(normalCdf(1.96) - 0.9750021) < 1e-5);
  assert.ok(Math.abs(normalCdf(-1.96) - 0.0249979) < 1e-5);
});

test("computes exact 27-predictor strain forecast with clamped calibration and missingness safety", () => {
  const ep1 = {
    epoch_index: 1,
    eindex_live_left: 1.4,
    eindex_live_right: 1.2,
    apdf_10_left: 10,
    apdf_10_right: 12,
    apdf_50_left: 20,
    apdf_50_right: 25,
    apdf_90_left: 40,
    apdf_90_right: 50,
    gap_frequency_left: 8.0,
    gap_frequency_right: 9.0,
    short_suma_penalty_left: 0.0,
    short_suma_penalty_right: 0.0,
    total_suma_bursts_left: 1,
    total_suma_bursts_right: 1,
    mdf_hz_left: 55.0,
    mdf_hz_right: 52.0,
    fatigue_slope_left: -0.5,
    fatigue_slope_right: 0.8,
    asymmetry_index_ai: 0.05
  };

  const ep2 = {
    epoch_index: 2,
    eindex_live_left: 1.9,
    eindex_live_right: 1.7,
    apdf_10_left: 15,
    apdf_10_right: 18,
    apdf_50_left: 30,
    apdf_50_right: 35,
    apdf_90_left: 55,
    apdf_90_right: 65,
    gap_frequency_left: 6.0,
    gap_frequency_right: 7.0,
    short_suma_penalty_left: 0.0,
    short_suma_penalty_right: 0.1,
    total_suma_bursts_left: 1,
    total_suma_bursts_right: 2,
    mdf_hz_left: 51.0,
    mdf_hz_right: "", // Missing spectral value -> should impute to scaler_means & trend=0
    fatigue_slope_left: -1.2,
    fatigue_slope_right: "",
    asymmetry_index_ai: -0.04,
    calibration_rms_left: 999999.0, // Should be clamped to training mean
    calibration_rms_right: 1.0
  };

  const pred = predictStrain([ep1, ep2], weights);
  assert.equal(pred.status, "ready");
  assert.equal(pred.disclaimer, "Preliminary: model trained on earlier hardware");
  assert.ok(pred.predictedStrain >= 0 && pred.predictedStrain <= 10);
  assert.ok(pred.low1Sigma <= pred.predictedStrain && pred.predictedStrain <= pred.high1Sigma);
  assert.ok(pred.low95 <= pred.low1Sigma && pred.high1Sigma <= pred.high95);
  assert.ok(pred.probHighStrain > 0 && pred.probHighStrain < 1);

  // Verify reference manual dot product across all 27 predictors
  const expectedVec = {
    ...ep2,
    mdf_hz_right: weights.scaler_means.mdf_hz_right,
    fatigue_slope_right: weights.scaler_means.fatigue_slope_right,
    calibration_rms_left: weights.scaler_means.calibration_rms_left,
    calibration_rms_right: weights.scaler_means.calibration_rms_right,
    mdf_trend_left: 51.0 - 55.0,
    mdf_trend_right: 0.0,
    gap_freq_trend_left: 6.0 - 8.0,
    gap_freq_trend_right: 7.0 - 9.0,
    eindex_trend_left: 1.9 - 1.4,
    eindex_trend_right: 1.7 - 1.2
  };
  let manualMu = weights.population_intercept;
  for (const [k, beta] of Object.entries(weights.population_coefficients)) {
    manualMu += beta * ((expectedVec[k] - weights.scaler_means[k]) / weights.scaler_stds[k]);
  }
  assert.ok(Math.abs(pred.rawMu - manualMu) < 1e-12);
});
