// web_demo/cloud_client.js — BioEcho Cloud Client (Supabase Auth, Saved Thresholds, History & Idempotent Session Upload)
// Works cleanly in both browser (window.BioEchoCloud) and Node unit tests (module.exports).

(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    root.BioEchoCloud = factory();
  }
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";

  const INT_FIELDS = new Set([
    "epoch_index",
    "asymmetry_penalty_applied",
    "mdf_computed_left",
    "is_fatiguing_left",
    "mdf_computed_right",
    "is_fatiguing_right",
    "strain_reported"
  ]);

  function sanitizeVal(key, raw) {
    if (raw === null || raw === undefined || raw === "") return null;
    if (typeof raw === "string") {
      const s = raw.trim().toLowerCase();
      if (!s || s === "nan" || s === "none" || s === "null") return null;
    }
    const num = Number(raw);
    if (!Number.isFinite(num)) return null;
    return INT_FIELDS.has(key) ? Math.round(num) : num;
  }

  /**
   * Transform EpochRunner 38-column rows into clean, deduplicated Supabase epoch_features rows.
   * Matches chordspy/tensionbudget/cloud_ingest.py: drops "timestamp", normalizes "" -> null,
   * and keeps the latest row for any duplicate epoch_index.
   */
  function normalizeEpochRows(epochRows) {
    if (!Array.isArray(epochRows)) return [];
    const dedup = new Map();
    for (const row of epochRows) {
      if (!row || row.epoch_index === undefined || row.epoch_index === null) continue;
      const clean = {};
      for (const [k, v] of Object.entries(row)) {
        if (k === "timestamp" || k === "feature_id") continue;
        clean[k] = sanitizeVal(k, v);
      }
      if (clean.epoch_index !== null) {
        dedup.set(clean.epoch_index, clean);
      }
    }
    return Array.from(dedup.values()).sort((a, b) => a.epoch_index - b.epoch_index);
  }

  function buildIngestPayload({
    userName,
    password,
    userProfile = null,
    sessionId,
    startTimeMs,
    endTimeMs,
    refLeft,
    refRight,
    epochRows,
    mode = "web_ble",
    processingVersion = "web_ble_demo_v1"
  }) {
    const startSec = Number.isFinite(startTimeMs) ? startTimeMs / 1000.0 : Date.now() / 1000.0;
    const endSec = Number.isFinite(endTimeMs) ? endTimeMs / 1000.0 : Date.now() / 1000.0;
    const sid = sessionId || `web_${Math.floor(startSec)}_${Math.random().toString(16).slice(2, 8)}`;

    return {
      action: "ingest",
      user_name: String(userName || "").trim(),
      password: String(password || ""),
      session_metadata: {
        session_id: sid,
        start_time: startSec,
        start_time_str: new Date(startSec * 1000).toISOString(),
        end_time: endSec,
        end_time_str: new Date(endSec * 1000).toISOString(),
        mode,
        calibration: {
          left_rms_reference: Number.isFinite(Number(refLeft)) && Number(refLeft) > 0 ? Number(refLeft) : null,
          right_rms_reference: Number.isFinite(Number(refRight)) && Number(refRight) > 0 ? Number(refRight) : null
        },
        processing_version: processingVersion,
        user_profile: userProfile || undefined
      },
      epoch_features: normalizeEpochRows(epochRows)
    };
  }

  class CloudClient {
    constructor(cfg, fetchFn = null) {
      this.cfg = cfg || {};
      this.fetchFn = fetchFn || (typeof fetch === "function" ? fetch.bind(globalThis) : null);
    }

    _headers() {
      const h = { "Content-Type": "application/json" };
      if (this.cfg.SUPABASE_ANON_KEY) {
        h["Authorization"] = `Bearer ${this.cfg.SUPABASE_ANON_KEY}`;
      }
      return h;
    }

    async _post(payload) {
      if (!this.fetchFn) throw new Error("fetch API unavailable");
      const url = this.cfg.SUPABASE_EDGE_URL;
      if (!url) throw new Error("SUPABASE_EDGE_URL not configured");

      const controller = typeof AbortController === "function" ? new AbortController() : null;
      const timer = controller ? setTimeout(() => controller.abort(), this.cfg.CLOUD_TIMEOUT_MS || 6000) : null;

      let resp;
      try {
        resp = await this.fetchFn(url, {
          method: "POST",
          headers: this._headers(),
          body: JSON.stringify(payload),
          signal: controller?.signal
        });
      } finally {
        if (timer) clearTimeout(timer);
      }

      const text = await resp.text();
      let json = {};
      try {
        json = text ? JSON.parse(text) : {};
      } catch (_) {
        json = { error: text || `HTTP ${resp.status}` };
      }

      if (!resp.ok) {
        const err = new Error(json.error || `Cloud request failed (HTTP ${resp.status})`);
        err.status = resp.status;
        throw err;
      }
      return json;
    }

    async login(userName, password) {
      return this._post({
        action: "login",
        user_name: String(userName || "").trim(),
        password: String(password || "")
      });
    }

    async register(userName, password, userProfile = {}) {
      return this._post({
        action: "register",
        user_name: String(userName || "").trim(),
        password: String(password || ""),
        user_profile: userProfile
      });
    }

    async fetchHistory(userName, password) {
      return this._post({
        action: "history",
        user_name: String(userName || "").trim(),
        password: String(password || "")
      });
    }

    async uploadSession(args) {
      const payload = buildIngestPayload({
        mode: this.cfg.CLOUD_MODE || "web_ble",
        processingVersion: this.cfg.CLOUD_PROCESSING_VERSION || "web_ble_demo_v1",
        ...args
      });
      const res = await this._post(payload);
      return {
        ...res,
        session_id: payload.session_metadata.session_id,
        epochs_count: payload.epoch_features.length
      };
    }
  }

  return {
    CloudClient,
    normalizeEpochRows,
    buildIngestPayload
  };
});
