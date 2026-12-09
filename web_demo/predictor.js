// web_demo/predictor.js — BioEcho Client-Side Preliminary Strain Forecast (Layer 7 / Stage C)
// Works cleanly in browser (window.BioEchoPredictor) and Node unit tests (module.exports).

(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    root.BioEchoPredictor = factory();
  }
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";

  const DISCLAIMER_TEXT = "Preliminary: model trained on earlier hardware";

  function toFiniteOrNull(v) {
    if (v === null || v === undefined || v === "") return null;
    const n = Number(v);
    return Number.isFinite(n) ? n : null;
  }

  // Abramowitz & Stegun 7.1.26 erf(x) approximation (max error < 1.5e-7)
  function erf(x) {
    const sign = x >= 0 ? 1 : -1;
    const ax = Math.abs(x);
    const t = 1.0 / (1.0 + 0.3275911 * ax);
    const y =
      1.0 -
      (((((1.061405429 * t - 1.453152027) * t + 1.421413741) * t - 0.284496736) * t +
        0.254829592) *
        t) *
        Math.exp(-ax * ax);
    return sign * y;
  }

  function normalCdf(z) {
    return 0.5 * (1.0 + erf(z / Math.SQRT2));
  }

  function clamp(val, lo, hi) {
    return Math.min(hi, Math.max(lo, val));
  }

  function diffOrZero(currVal, prevVal) {
    const c = toFiniteOrNull(currVal);
    const p = toFiniteOrNull(prevVal);
    if (c === null || p === null) return 0.0;
    return c - p;
  }

  /**
   * Compute preliminary strain forecast from completed 60s/300s epoch rows.
   * Requires >= 2 epochs for epoch-to-epoch *_trend_* features.
   * Calibration predictors are clamped to saved training scaler_means to prevent cross-hardware drift.
   */
  function predictStrain(epochRows, weights) {
    if (!weights || !weights.population_coefficients || !weights.scaler_means || !weights.scaler_stds) {
      return {
        status: "weights_unavailable",
        disclaimer: DISCLAIMER_TEXT
      };
    }

    const count = Array.isArray(epochRows) ? epochRows.length : 0;
    if (count < 2) {
      return {
        status: "collecting_data",
        epochsCompleted: count,
        epochsNeeded: 2,
        disclaimer: DISCLAIMER_TEXT
      };
    }

    const prev = epochRows[count - 2];
    const curr = epochRows[count - 1];
    const means = weights.scaler_means;
    const stds = weights.scaler_stds;
    const betas = weights.population_coefficients;

    // Build exact 27-predictor vector (matching train_pymc_hierarchical_model.py)
    const features = {
      eindex_live_left: toFiniteOrNull(curr.eindex_live_left),
      eindex_live_right: toFiniteOrNull(curr.eindex_live_right),
      apdf_10_left: toFiniteOrNull(curr.apdf_10_left),
      apdf_10_right: toFiniteOrNull(curr.apdf_10_right),
      apdf_50_left: toFiniteOrNull(curr.apdf_50_left),
      apdf_50_right: toFiniteOrNull(curr.apdf_50_right),
      apdf_90_left: toFiniteOrNull(curr.apdf_90_left),
      apdf_90_right: toFiniteOrNull(curr.apdf_90_right),
      gap_frequency_left: toFiniteOrNull(curr.gap_frequency_left),
      gap_frequency_right: toFiniteOrNull(curr.gap_frequency_right),
      short_suma_penalty_left: toFiniteOrNull(curr.short_suma_penalty_left),
      short_suma_penalty_right: toFiniteOrNull(curr.short_suma_penalty_right),
      total_suma_bursts_left: toFiniteOrNull(curr.total_suma_bursts_left),
      total_suma_bursts_right: toFiniteOrNull(curr.total_suma_bursts_right),
      mdf_hz_left: toFiniteOrNull(curr.mdf_hz_left),
      mdf_hz_right: toFiniteOrNull(curr.mdf_hz_right),
      fatigue_slope_left: toFiniteOrNull(curr.fatigue_slope_left),
      fatigue_slope_right: toFiniteOrNull(curr.fatigue_slope_right),
      asymmetry_index_ai: toFiniteOrNull(curr.asymmetry_index_ai),
      // Clamp cross-hardware calibration predictors to training means -> 0 standardized contribution
      calibration_rms_left: means.calibration_rms_left,
      calibration_rms_right: means.calibration_rms_right,
      mdf_trend_left: diffOrZero(curr.mdf_hz_left, prev.mdf_hz_left),
      mdf_trend_right: diffOrZero(curr.mdf_hz_right, prev.mdf_hz_right),
      gap_freq_trend_left: diffOrZero(curr.gap_frequency_left, prev.gap_frequency_left),
      gap_freq_trend_right: diffOrZero(curr.gap_frequency_right, prev.gap_frequency_right),
      eindex_trend_left: diffOrZero(curr.eindex_live_left, prev.eindex_live_left),
      eindex_trend_right: diffOrZero(curr.eindex_live_right, prev.eindex_live_right)
    };

    let mu = Number(weights.population_intercept) || 0.0;
    for (const key of Object.keys(betas)) {
      const m = Number(means[key]) || 0.0;
      const s = Number(stds[key]) || 1.0;
      const rawX = features[key] === null || features[key] === undefined ? m : Number(features[key]);
      const z = s > 0 ? (rawX - m) / s : 0.0;
      mu += Number(betas[key]) * z;
    }

    const sigma = Number(weights.residual_sigma) > 0 ? Number(weights.residual_sigma) : 1.3829;
    const muClamped = clamp(mu, 0.0, 10.0);
    const low1Sigma = clamp(muClamped - sigma, 0.0, 10.0);
    const high1Sigma = clamp(muClamped + sigma, 0.0, 10.0);
    const low95 = clamp(muClamped - 1.96 * sigma, 0.0, 10.0);
    const high95 = clamp(muClamped + 1.96 * sigma, 0.0, 10.0);

    const threshold = Number(weights.alert_policy?.strain_threshold) || 4.0;
    const probHighStrain = 1.0 - normalCdf((threshold - mu) / sigma);

    return {
      status: "ready",
      epochsCompleted: count,
      epochIndex: curr.epoch_index,
      predictedStrain: muClamped,
      rawMu: mu,
      sigma,
      low1Sigma,
      high1Sigma,
      low95,
      high95,
      threshold,
      probHighStrain: clamp(probHighStrain, 0.0, 1.0),
      probPct: clamp(probHighStrain * 100.0, 0.0, 100.0),
      disclaimer: DISCLAIMER_TEXT
    };
  }

  async function loadModelWeights(url = "./model_weights.json") {
    const resp = await fetch(url, { cache: "no-cache" });
    if (!resp.ok) {
      throw new Error(`Failed to load model weights (HTTP ${resp.status})`);
    }
    return resp.json();
  }

  return {
    DISCLAIMER_TEXT,
    erf,
    normalCdf,
    predictStrain,
    loadModelWeights
  };
});
