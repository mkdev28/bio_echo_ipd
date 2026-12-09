// supabase/functions/ingest-session/index.ts
// Supabase Edge Function for password-gated BioEcho / TensionBudget ingestion,
// account login/registration, saved calibration retrieval, and session history queries.
// Preserves 100% compatibility with existing cloud_schema.py tables & cloud_ingest.py payloads.

import { serve } from "https://deno.land/std@0.177.0/http/server.ts";
import { createClient } from "https://esm.sh/@supabase/supabase-js@2.21.0";

const corsHeaders: Record<string, string> = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Methods": "POST, OPTIONS",
  "Access-Control-Allow-Headers": "Content-Type, Authorization, apikey",
};

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: {
      ...corsHeaders,
      "Content-Type": "application/json",
    },
  });
}

// Verify PBKDF2-HMAC-SHA256 Hash using Web Crypto API (matches cloud_ingest.py format)
async function verifyPassword(password: string, storedHash: string): Promise<boolean> {
  if (!storedHash || !storedHash.startsWith("pbkdf2:sha256:")) return false;
  const parts = storedHash.split("$");
  if (parts.length !== 3) return false;
  const saltHex = parts[1];
  const expectedHashHex = parts[2];

  const enc = new TextEncoder();
  const saltBytes = new Uint8Array(saltHex.match(/.{1,2}/g)!.map((byte) => parseInt(byte, 16)));
  const passwordKey = await crypto.subtle.importKey(
    "raw",
    enc.encode(password),
    { name: "PBKDF2" },
    false,
    ["deriveBits"]
  );

  const derivedBits = await crypto.subtle.deriveBits(
    {
      name: "PBKDF2",
      salt: saltBytes,
      iterations: 100000,
      hash: "SHA-256",
    },
    passwordKey,
    256
  );

  const computedHex = Array.from(new Uint8Array(derivedBits))
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");

  return computedHex === expectedHashHex;
}

// Hash a new password using PBKDF2-HMAC-SHA256
async function hashPassword(password: string): Promise<string> {
  const enc = new TextEncoder();
  const saltBytes = crypto.getRandomValues(new Uint8Array(16));
  const saltHex = Array.from(saltBytes).map((b) => b.toString(16).padStart(2, "0")).join("");

  const passwordKey = await crypto.subtle.importKey(
    "raw",
    enc.encode(password),
    { name: "PBKDF2" },
    false,
    ["deriveBits"]
  );

  const derivedBits = await crypto.subtle.deriveBits(
    {
      name: "PBKDF2",
      salt: saltBytes,
      iterations: 100000,
      hash: "SHA-256",
    },
    passwordKey,
    256
  );

  const computedHex = Array.from(new Uint8Array(derivedBits))
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");

  return `pbkdf2:sha256:100000$${saltHex}$${computedHex}`;
}

async function fetchUserHistory(supabase: any, userName: string) {
  const { data: sessionsData, error: sessErr } = await supabase
    .from("sessions")
    .select(
      "session_id, start_time, start_time_str, end_time, end_time_str, mode, calibration_rms_left, calibration_rms_right, processing_version"
    )
    .eq("user_name", userName)
    .order("start_time", { ascending: false })
    .limit(25);

  if (sessErr) {
    throw new Error(`Failed to fetch sessions: ${sessErr.message}`);
  }

  const sessions = Array.isArray(sessionsData) ? sessionsData : [];
  const sessionIds = sessions.map((s: any) => s.session_id).filter(Boolean);

  let epochsBySession: Record<string, any[]> = {};
  if (sessionIds.length > 0) {
    const { data: epochData, error: epErr } = await supabase
      .from("epoch_features")
      .select(
        "session_id, epoch_index, elapsed_minutes, composite_score, eindex_live_left, eindex_live_right, subjective_strain_cr10, strain_reported"
      )
      .in("session_id", sessionIds)
      .order("epoch_index", { ascending: true });

    if (!epErr && Array.isArray(epochData)) {
      for (const row of epochData) {
        if (!epochsBySession[row.session_id]) epochsBySession[row.session_id] = [];
        epochsBySession[row.session_id].push(row);
      }
    }
  }

  let latestCalibration: any = null;
  const enrichedSessions = sessions.map((s: any) => {
    const calL = Number(s.calibration_rms_left);
    const calR = Number(s.calibration_rms_right);
    if (
      !latestCalibration &&
      Number.isFinite(calL) &&
      calL > 0 &&
      Number.isFinite(calR) &&
      calR > 0
    ) {
      latestCalibration = {
        left_rms_reference: calL,
        right_rms_reference: calR,
        session_id: s.session_id,
        mode: s.mode,
        start_time_str: s.start_time_str,
      };
    }

    const epList = epochsBySession[s.session_id] || [];
    const compVals = epList
      .map((r: any) => Number(r.composite_score))
      .filter((v: number) => Number.isFinite(v));
    const avgComposite =
      compVals.length > 0
        ? compVals.reduce((a: number, b: number) => a + b, 0) / compVals.length
        : null;

    return {
      ...s,
      epoch_count: epList.length,
      avg_composite: avgComposite,
      epochs_preview: epList,
    };
  });

  return { latestCalibration, sessions: enrichedSessions };
}

serve(async (req: Request) => {
  if (req.method === "OPTIONS") {
    return new Response("ok", { headers: corsHeaders });
  }

  try {
    const body = await req.json();
    const { action, user_name, password, session_metadata, epoch_features, user_profile } = body;

    if (!user_name || !password) {
      return jsonResponse({ error: "Missing required user_name and password fields." }, 400);
    }

    const cleanUser = String(user_name).trim();
    const supabaseUrl = Deno.env.get("SUPABASE_URL") ?? "";
    const supabaseServiceKey = Deno.env.get("SUPABASE_SERVICE_ROLE_KEY") ?? "";
    const supabase = createClient(supabaseUrl, supabaseServiceKey, { auth: { persistSession: false } });

    const { data: userProfile } = await supabase
      .from("user_profiles")
      .select("user_name, birth_date, gender_sex, weight_kg, height_cm, password_hash, created_via")
      .eq("user_name", cleanUser)
      .maybeSingle();

    // ── Route 1: Explicit Account Registration ───────────────────────────────
    if (action === "register") {
      if (userProfile) {
        return jsonResponse({ error: `Account '${cleanUser}' already exists. Use Sign In instead.` }, 409);
      }
      const newHash = await hashPassword(password);
      const profilePayload = {
        user_name: cleanUser,
        birth_date: user_profile?.birth_date || "1900-01-01",
        gender_sex: user_profile?.gender_sex || "Unknown",
        weight_kg: user_profile?.weight_kg ?? null,
        height_cm: user_profile?.height_cm ?? null,
        updated_at: Date.now() / 1000,
        password_hash: newHash,
        created_via: "web_endpoint",
      };
      const { error: insErr } = await supabase.from("user_profiles").insert(profilePayload);
      if (insErr) {
        return jsonResponse({ error: insErr.message }, 500);
      }
      return jsonResponse({
        status: "success",
        message: `Account '${cleanUser}' created.`,
        user_profile: {
          user_name: profilePayload.user_name,
          birth_date: profilePayload.birth_date,
          gender_sex: profilePayload.gender_sex,
          weight_kg: profilePayload.weight_kg,
          height_cm: profilePayload.height_cm,
          created_via: profilePayload.created_via,
        },
        latest_calibration: null,
        sessions: [],
      });
    }

    // ── Route 2: Sign In / Refresh Saved Thresholds & Session History ────────
    if (action === "login" || action === "history") {
      if (!userProfile) {
        return jsonResponse(
          { error: `Account '${cleanUser}' not found. Switch to Create Account to register.` },
          404
        );
      }

      if (userProfile.password_hash) {
        const isValid = await verifyPassword(password, userProfile.password_hash);
        if (!isValid) {
          return jsonResponse({ error: `Incorrect password for '${cleanUser}'.` }, 403);
        }
      } else {
        const newHash = await hashPassword(password);
        await supabase.from("user_profiles").update({ password_hash: newHash }).eq("user_name", cleanUser);
      }

      const { latestCalibration, sessions } = await fetchUserHistory(supabase, cleanUser);
      const { password_hash: _omit, ...safeProfile } = userProfile;

      return jsonResponse({
        status: "success",
        message: `Authenticated '${cleanUser}'.`,
        user_profile: safeProfile,
        latest_calibration: latestCalibration,
        sessions,
      });
    }

    // ── Route 3: Session Ingestion (Default, backward-compatible with cloud_ingest.py) ──
    if (userProfile && userProfile.password_hash) {
      const isValid = await verifyPassword(password, userProfile.password_hash);
      if (!isValid) {
        console.warn(`[Web Endpoint] Data integrity rejection: invalid password for subject '${cleanUser}'.`);
        return jsonResponse(
          {
            error:
              "Data Integrity Error: Incorrect password for existing subject account. Ingestion blocked to prevent silent data merging/corruption.",
          },
          403
        );
      }
    } else {
      const passwordHashToSave = await hashPassword(password);
      if (!userProfile) {
        const { error: createErr } = await supabase.from("user_profiles").insert({
          user_name: cleanUser,
          birth_date: session_metadata?.user_profile?.birth_date || user_profile?.birth_date || "1900-01-01",
          gender_sex: session_metadata?.user_profile?.gender_sex || user_profile?.gender_sex || "Unknown",
          weight_kg: session_metadata?.user_profile?.weight_kg ?? user_profile?.weight_kg ?? null,
          height_cm: session_metadata?.user_profile?.height_cm ?? user_profile?.height_cm ?? null,
          updated_at: Date.now() / 1000,
          password_hash: passwordHashToSave,
          created_via: "web_endpoint",
        });
        if (createErr) {
          return jsonResponse({ error: createErr.message }, 500);
        }
      } else {
        await supabase.from("user_profiles").update({ password_hash: passwordHashToSave }).eq("user_name", cleanUser);
      }
    }

    let upsertedSessionId: string | null = null;
    if (session_metadata) {
      upsertedSessionId = session_metadata.session_id;
      const { error: sessUpsertErr } = await supabase.from("sessions").upsert({
        session_id: upsertedSessionId,
        user_name: cleanUser,
        start_time: session_metadata.start_time,
        start_time_str: session_metadata.start_time_str,
        end_time: session_metadata.end_time,
        end_time_str: session_metadata.end_time_str,
        mode: session_metadata.mode,
        calibration_rms_left: session_metadata.calibration?.left_rms_reference ?? null,
        calibration_rms_right: session_metadata.calibration?.right_rms_reference ?? null,
        processing_version: session_metadata.processing_version || "phase11_edge_padding",
      });
      if (sessUpsertErr) {
        return jsonResponse({ error: sessUpsertErr.message }, 500);
      }
    }

    let epochsCount = 0;
    if (Array.isArray(epoch_features) && epoch_features.length > 0) {
      const dedup = new Map<number, any>();
      for (const item of epoch_features) {
        const cleanItem = { ...item };
        delete cleanItem.timestamp;
        cleanItem.session_id = cleanItem.session_id || upsertedSessionId;
        dedup.set(Number(cleanItem.epoch_index), cleanItem);
      }
      const enrichedEpochs = Array.from(dedup.values());
      const { error: insertErr } = await supabase
        .from("epoch_features")
        .upsert(enrichedEpochs, { onConflict: "session_id,epoch_index" });
      if (insertErr) {
        return jsonResponse({ error: insertErr.message }, 500);
      }
      epochsCount = enrichedEpochs.length;
    }

    return jsonResponse({
      status: "success",
      session_id: upsertedSessionId,
      epochs_upserted: epochsCount,
      message: `Successfully authenticated subject '${cleanUser}' and ingested session telemetry.`,
    });
  } catch (err) {
    return jsonResponse({ error: err instanceof Error ? err.message : String(err) }, 500);
  }
});
