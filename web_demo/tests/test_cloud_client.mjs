import test from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const { CloudClient, normalizeEpochRows, buildIngestPayload } = require("../cloud_client.js");

test("normalizeEpochRows strips timestamp, maps empty strings to null, and deduplicates by epoch_index", () => {
  const rawRows = [
    {
      epoch_index: 1,
      timestamp: "2026-12-08T19:00:00Z",
      elapsed_minutes: 1.0,
      composite_score: 1.25,
      mdf_hz_left: "",
      mdf_computed_left: 0,
      strain_reported: 0,
      subjective_strain_cr10: ""
    },
    {
      epoch_index: 1,
      timestamp: "2026-12-08T19:00:05Z",
      elapsed_minutes: 1.0,
      composite_score: 1.25,
      mdf_hz_left: 64.5,
      mdf_computed_left: 1,
      strain_reported: 1,
      subjective_strain_cr10: 4.5
    },
    {
      epoch_index: 2,
      timestamp: "2026-12-08T19:01:00Z",
      elapsed_minutes: 2.0,
      composite_score: "NaN",
      mdf_hz_left: null,
      mdf_computed_left: 0,
      strain_reported: 0,
      subjective_strain_cr10: ""
    }
  ];

  const out = normalizeEpochRows(rawRows);
  assert.equal(out.length, 2);
  assert.equal("timestamp" in out[0], false);
  assert.equal(out[0].epoch_index, 1);
  assert.equal(out[0].strain_reported, 1);
  assert.equal(out[0].subjective_strain_cr10, 4.5);
  assert.equal(out[0].mdf_hz_left, 64.5);

  assert.equal(out[1].epoch_index, 2);
  assert.equal(out[1].composite_score, null);
  assert.equal(out[1].mdf_hz_left, null);
  assert.equal(out[1].subjective_strain_cr10, null);
});

test("buildIngestPayload matches cloud_ingest.py contract for web_ble_demo_v1", () => {
  const payload = buildIngestPayload({
    userName: "Mohit",
    password: "pw",
    userProfile: { user_name: "Mohit", gender_sex: "M" },
    sessionId: "web_1234",
    startTimeMs: 1700000000000,
    endTimeMs: 1700000060000,
    refLeft: 165.5,
    refRight: 356.1,
    epochRows: [{ epoch_index: 1, composite_score: 0.9, strain_reported: 0, subjective_strain_cr10: "" }]
  });

  assert.equal(payload.action, "ingest");
  assert.equal(payload.user_name, "Mohit");
  assert.equal(payload.session_metadata.session_id, "web_1234");
  assert.equal(payload.session_metadata.start_time, 1700000000);
  assert.equal(payload.session_metadata.end_time, 1700000060);
  assert.equal(payload.session_metadata.mode, "web_ble");
  assert.equal(payload.session_metadata.processing_version, "web_ble_demo_v1");
  assert.deepEqual(payload.session_metadata.calibration, {
    left_rms_reference: 165.5,
    right_rms_reference: 356.1
  });
  assert.equal(payload.epoch_features.length, 1);
});

test("CloudClient login, register conflict, and uploadSession work cleanly", async () => {
  const calls = [];
  const fakeFetch = async (url, init) => {
    const body = JSON.parse(init.body);
    calls.push({ url, headers: init.headers, body });
    if (body.action === "login") {
      return {
        ok: true,
        status: 200,
        async text() {
          return JSON.stringify({
            status: "success",
            user_profile: { user_name: "Vatsal" },
            latest_calibration: { left_rms_reference: 780.14, right_rms_reference: 812.0 },
            sessions: [{ session_id: "s1", epoch_count: 10 }]
          });
        }
      };
    }
    if (body.action === "register") {
      return {
        ok: false,
        status: 409,
        async text() {
          return JSON.stringify({ error: "Account already exists." });
        }
      };
    }
    return {
      ok: true,
      status: 200,
      async text() {
        return JSON.stringify({ status: "success", epochs_upserted: body.epoch_features.length });
      }
    };
  };

  const client = new CloudClient(
    {
      SUPABASE_EDGE_URL: "https://example.supabase.co/functions/v1/ingest-session",
      SUPABASE_ANON_KEY: "anon_tok"
    },
    fakeFetch
  );

  const loginRes = await client.login("Vatsal", "pass123");
  assert.equal(loginRes.latest_calibration.left_rms_reference, 780.14);
  assert.equal(calls[0].headers.Authorization, "Bearer anon_tok");

  await assert.rejects(() => client.register("Vatsal", "pass123"), (err) => err.status === 409);

  const upRes = await client.uploadSession({
    userName: "Vatsal",
    password: "pass123",
    sessionId: "web_s2",
    refLeft: 165,
    refRight: 356,
    epochRows: [{ epoch_index: 1, composite_score: 1.1 }]
  });
  assert.equal(upRes.epochs_count, 1);
  assert.equal(upRes.session_id, "web_s2");
});
