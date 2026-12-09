// web_demo/app.js — BioEcho Mobile-First Controller (Stage A: BLE Auto-Reconnect, Light UI, Calibration, Borg CR-10, Pyodide DSP)

document.addEventListener("DOMContentLoaded", () => {
  const CFG = window.TB_DEMO_CONFIG;

  // ── DOM Elements ───────────────────────────────────────────────────────────
  const statusDot = document.getElementById("status-dot");
  const statusLabel = document.getElementById("status-label");
  const lagBadge = document.getElementById("badge-processing-lag");
  const logTerminal = document.getElementById("log-terminal");
  const valColdStart = document.getElementById("val-cold-start");
  const valLiveLatency = document.getElementById("val-live-latency");
  const valSamplesProc = document.getElementById("val-samples-proc");
  const valSamplesLatency = document.getElementById("val-samples-latency");
  const valReplayProgress = document.getElementById("val-replay-progress");
  const valEpochsCount = document.getElementById("val-epochs-count");
  const valStreamStatus = document.getElementById("val-stream-status");
  const lblStreamPipeline = document.getElementById("lbl-stream-pipeline");
  const valNotchStatus = document.getElementById("val-notch-status");

  // Account & Cloud elements
  const accountForm = document.getElementById("account-form");
  const accountStatusText = document.getElementById("account-status-text");
  const cloudAuthBadge = document.getElementById("cloud-auth-badge");
  const inpUsername = document.getElementById("inp-username");
  const inpPassword = document.getElementById("inp-password");
  const registerExtraDetails = document.getElementById("register-extra-details");
  const inpBirthDate = document.getElementById("inp-birth-date");
  const inpGender = document.getElementById("inp-gender");
  const inpWeight = document.getElementById("inp-weight");
  const inpHeight = document.getElementById("inp-height");
  const btnLogin = document.getElementById("btn-login");
  const btnRegister = document.getElementById("btn-register");
  const btnGuestLogin = document.getElementById("btn-guest-login");
  const btnLogout = document.getElementById("btn-logout");
  const btnToggleHistory = document.getElementById("btn-toggle-history");
  const btnRefreshHistory = document.getElementById("btn-refresh-history");
  const lblHistoryCount = document.getElementById("lbl-history-count");
  const historyDrawer = document.getElementById("history-drawer");
  const tblHistoryBody = document.querySelector("#tbl-history tbody");
  const savedThresholdBar = document.getElementById("saved-threshold-bar");
  const lblSavedThresholds = document.getElementById("lbl-saved-thresholds");
  const btnLoadThresholds = document.getElementById("btn-load-thresholds");
  const cloudUploadStatus = document.getElementById("cloud-upload-status");
  const btnCloudUpload = document.getElementById("btn-cloud-upload");

  // BLE elements
  const bleConnBadge = document.getElementById("ble-conn-badge");
  const btnBleConnect = document.getElementById("btn-ble-connect");
  const btnBleReconnect = document.getElementById("btn-ble-reconnect");
  const btnBleStart = document.getElementById("btn-ble-start");
  const btnBleStop = document.getElementById("btn-ble-stop");
  const btnBleJournal = document.getElementById("btn-ble-journal");
  const inpBleBatch = document.getElementById("inp-ble-batch");
  const btnBleSetBatch = document.getElementById("btn-ble-set-batch");
  const lblBleMtu = document.getElementById("lbl-ble-mtu");
  const bleRate = document.getElementById("ble-rate");
  const bleGaps = document.getElementById("ble-gaps");
  const bleBattery = document.getElementById("ble-battery");
  const reconnectBanner = document.getElementById("reconnect-banner");
  const reconnectBannerText = document.getElementById("reconnect-banner-text");
  const btnCancelReconnect = document.getElementById("btn-cancel-reconnect");

  // Calibration elements
  const calibStatusBadge = document.getElementById("calib-status-badge");
  const btnStartCalib = document.getElementById("btn-start-calib");
  const btnApplyManualCalib = document.getElementById("btn-apply-manual-calib");
  const calibProgressWrap = document.getElementById("calib-progress-wrap");
  const calibCountdownText = document.getElementById("calib-countdown-text");
  const calibProgressBar = document.getElementById("calib-progress-bar");
  const calibWarningBanner = document.getElementById("calib-warning-banner");
  const calibWarningText = document.getElementById("calib-warning-text");
  const inpCalibL = document.getElementById("inp-calib-l");
  const inpCalibR = document.getElementById("inp-calib-r");

  // Replay / Simulator / Benchmark elements
  const inpReplayCsv = document.getElementById("inp-replay-csv");
  const selEpochSec = document.getElementById("sel-epoch-sec");
  const selReplaySpeed = document.getElementById("sel-replay-speed");
  const btnStartReplay = document.getElementById("btn-start-replay");
  const btnFastParity = document.getElementById("btn-fast-parity");
  const btnSimulate = document.getElementById("btn-simulate-stream");
  const btnStop = document.getElementById("btn-stop-stream");
  const btnBenchmark = document.getElementById("btn-run-benchmark");
  const btnDlFeatures = document.getElementById("btn-dl-features");
  const progressTrack = document.getElementById("benchmark-progress-track");
  const progressBar = document.getElementById("benchmark-progress-bar");
  const bench10 = document.getElementById("bench-10");
  const bench25 = document.getElementById("bench-25");
  const benchCold = document.getElementById("bench-cold");

  // Waveforms & Metrics
  const lblLeftRms = document.getElementById("lbl-left-rms");
  const lblRightRms = document.getElementById("lbl-right-rms");
  const canvasLeft = document.getElementById("canvas-left");
  const canvasRight = document.getElementById("canvas-right");
  const ctxLeft = canvasLeft.getContext("2d");
  const ctxRight = canvasRight.getContext("2d");

  const mComposite = document.getElementById("m-composite");
  const compositeMeterFill = document.getElementById("composite-meter-fill");
  const mEindex = document.getElementById("m-eindex");
  const mSuma = document.getElementById("m-suma");
  const mAi = document.getElementById("m-ai");
  const mGaps = document.getElementById("m-gaps");
  const mSlope = document.getElementById("m-slope");
  const tblEpochsBody = document.querySelector("#tbl-epochs tbody");

  // Strain Prediction Card elements (Stage C)
  const predDisclaimer = document.getElementById("pred-disclaimer");
  const predStatusBadge = document.getElementById("pred-status-badge");
  const predStrainMu = document.getElementById("pred-strain-mu");
  const predInterval = document.getElementById("pred-interval");
  const predProbHigh = document.getElementById("pred-prob-high");

  // Borg CR-10 Modal elements
  const borgModal = document.getElementById("borg-modal");
  const borgEpochNum = document.getElementById("borg-epoch-num");
  const borgQuickGrid = document.getElementById("borg-quick-grid");
  const borgSlider = document.getElementById("borg-slider");
  const borgSelectedLabel = document.getElementById("borg-selected-label");
  const btnBorgSkip = document.getElementById("btn-borg-skip");
  const btnBorgSubmit = document.getElementById("btn-borg-submit");

  // ── Runtime State ──────────────────────────────────────────────────────────
  let isWorkerReady = false;
  let replayLeft = [];
  let replayRight = [];
  let replayIdx = 0;
  let replayTimer = null;
  let simTimer = null;
  let simActive = false;
  let totalSampleCount = 0;
  let chunkIdCounter = 0;
  let completedEpochRows = [];
  let epochRowCells = new Map(); // epoch_index -> { borgTd }
  let pendingParityResolver = null;

  let pendingWorkerChunks = 0;
  let samplesSinceLiveSnapshot = 0;
  let activeSourceMode = null; // "ble" | "sim" | "replay" | null
  let workerSessionInitialized = false;
  let preReadyChunkQueue = []; // Holds raw BLE batches if user streams before Pyodide boots
  let preReadyCalibPending = null;

  // Calibration state (5s = 2500 samples @ 500 Hz)
  const CALIB_TARGET_SAMPLES = CFG.SAMPLE_RATE_HZ * 5;
  let calibActive = false;
  let calibRawL = [];
  let calibRawR = [];
  let calibPeakL = 0;
  let calibPeakR = 0;

  // Borg prompt queue
  let borgQueue = [];
  let activeBorgEpochIdx = null;
  let suppressBorgPrompts = false;

  // Fixed-size Float64Array ring buffers + rAF renderer (zero Array.splice churn)
  const WAVE_LEN = CFG.LIVE_WAVEFORM_SAMPLES || 650;
  const ringL = new Float64Array(WAVE_LEN);
  const ringR = new Float64Array(WAVE_LEN);
  let ringHead = 0;
  let waveDirty = true;
  let lastDrawMs = 0;

  // ── Logging Helper ─────────────────────────────────────────────────────────
  function logMessage(msg) {
    const time = new Date().toLocaleTimeString();
    const div = document.createElement("div");
    div.textContent = `[${time}] ${msg}`;
    logTerminal.appendChild(div);
    while (logTerminal.children.length > 150) {
      logTerminal.removeChild(logTerminal.firstChild);
    }
    if (document.getElementById("deck-dsp-engine").open) {
      logTerminal.scrollTop = logTerminal.scrollHeight;
    }
  }

  // ── User Account, Supabase Auth, Thresholds & History (Stage B) ────────────
  const cloudClient = new window.BioEchoCloud.CloudClient(CFG);
  const STORAGE_USERS_KEY = "bioecho_users_v1";
  const STORAGE_ACTIVE_KEY = "bioecho_active_user_v1";
  let activeUsername = null;
  let sessionPassword = "";
  let sessionUserProfile = null;
  let isCloudAuthenticated = false;
  let cloudSessions = [];
  let activeSessionId = null;
  let sessionStartMs = null;

  function readUserStore() {
    try {
      return JSON.parse(localStorage.getItem(STORAGE_USERS_KEY) || "{}");
    } catch (_) {
      return {};
    }
  }

  function writeUserStore(store) {
    try {
      localStorage.setItem(STORAGE_USERS_KEY, JSON.stringify(store));
    } catch (_) {}
  }

  async function hashLocalPassword(pwd) {
    if (!pwd) return "";
    if (!window.crypto?.subtle) return `plain:${pwd}`;
    const bytes = new TextEncoder().encode(pwd);
    const digest = await window.crypto.subtle.digest("SHA-256", bytes);
    return Array.from(new Uint8Array(digest)).map((b) => b.toString(16).padStart(2, "0")).join("");
  }

  function renderUserHistory(userRec) {
    const combined = [];
    const seenIds = new Set();

    for (const cs of cloudSessions) {
      seenIds.add(cs.session_id);
      combined.push({
        source: "Cloud",
        id: cs.session_id,
        dateStr: cs.start_time_str ? new Date(cs.start_time_str).toLocaleString() : "-",
        epochCount: cs.epoch_count ?? 0,
        avgComposite: cs.avg_composite !== null && cs.avg_composite !== undefined ? Number(cs.avg_composite) : null,
        calibL: cs.calibration_rms_left,
        calibR: cs.calibration_rms_right
      });
    }

    for (const ls of (userRec?.sessions || []).slice().reverse()) {
      if (ls.cloudSessionId && seenIds.has(ls.cloudSessionId)) continue;
      combined.push({
        source: "Local",
        id: ls.id,
        dateStr: ls.dateStr,
        epochCount: ls.epochCount,
        avgComposite: ls.avgComposite,
        calibL: ls.calibL,
        calibR: ls.calibR
      });
    }

    lblHistoryCount.textContent = String(combined.length);
    tblHistoryBody.innerHTML = "";
    for (const s of combined) {
      const tr = document.createElement("tr");
      const calL = s.calibL ? Number(s.calibL).toFixed(1) : "-";
      const calR = s.calibR ? Number(s.calibR).toFixed(1) : "-";
      tr.innerHTML = `
        <td>${s.source}</td>
        <td>${s.id}</td>
        <td>${s.dateStr}</td>
        <td>${s.epochCount}</td>
        <td>${s.avgComposite !== null ? s.avgComposite.toFixed(2) : "-"}</td>
        <td>${calL} / ${calR}</td>
      `;
      tblHistoryBody.appendChild(tr);
    }
  }

  function applyLoggedInState(username, autoApplyThresholds = true) {
    const store = readUserStore();
    const rec = store[username];
    if (!rec) return;

    activeUsername = username;
    try {
      localStorage.setItem(STORAGE_ACTIVE_KEY, username);
    } catch (_) {}

    accountForm.classList.add("hidden");
    registerExtraDetails.classList.add("hidden");
    btnLogout.classList.remove("hidden");

    if (isCloudAuthenticated) {
      cloudAuthBadge.textContent = `Cloud Synced: ${username}`;
      cloudAuthBadge.className = "pill pill-live";
      accountStatusText.textContent = `Signed in to Supabase as ${username}. Thresholds & sessions sync automatically.`;
      btnRefreshHistory.classList.remove("hidden");
    } else {
      cloudAuthBadge.textContent = `Local Profile: ${username}`;
      cloudAuthBadge.className = "pill pill-warn";
      accountStatusText.textContent = `Signed in locally as ${username} (enter password via Sign In to sync with Supabase).`;
      btnRefreshHistory.classList.add("hidden");
    }

    if (rec.calibration && rec.calibration.left > 0 && rec.calibration.right > 0) {
      savedThresholdBar.classList.remove("hidden");
      lblSavedThresholds.textContent = `Saved: L=${rec.calibration.left.toFixed(1)} | R=${rec.calibration.right.toFixed(1)}`;
      if (autoApplyThresholds) {
        inpCalibL.value = rec.calibration.left.toFixed(2);
        inpCalibR.value = rec.calibration.right.toFixed(2);
        calibStatusBadge.textContent = "Loaded Saved";
        calibStatusBadge.className = "pill pill-live";
      }
    } else {
      savedThresholdBar.classList.add("hidden");
    }

    renderUserHistory(rec);
  }

  function mergeCloudResponseIntoLocal(username, resp) {
    const store = readUserStore();
    if (!store[username]) {
      store[username] = { userName: username, passHash: "", calibration: null, sessions: [] };
    }
    sessionUserProfile = resp.user_profile || sessionUserProfile;
    cloudSessions = Array.isArray(resp.sessions) ? resp.sessions : [];

    if (resp.latest_calibration && resp.latest_calibration.left_rms_reference > 0 && resp.latest_calibration.right_rms_reference > 0) {
      store[username].calibration = {
        left: Number(resp.latest_calibration.left_rms_reference),
        right: Number(resp.latest_calibration.right_rms_reference),
        updatedAt: resp.latest_calibration.start_time_str || new Date().toISOString()
      };
    }
    writeUserStore(store);
  }

  async function handleCloudSignIn(rawUser, rawPass) {
    const username = (rawUser || "").trim();
    const password = rawPass || "";
    if (!username) return;

    if (!password) {
      accountStatusText.textContent = "Enter your account password for Cloud Sign In (or tap DemoUser for offline mode).";
      return;
    }

    btnLogin.disabled = true;
    accountStatusText.textContent = `Signing in as '${username}'...`;
    try {
      const resp = await cloudClient.login(username, password);
      sessionPassword = password;
      isCloudAuthenticated = true;
      mergeCloudResponseIntoLocal(username, resp);
      const store = readUserStore();
      store[username].passHash = await hashLocalPassword(password);
      writeUserStore(store);
      applyLoggedInState(username, true);
      logMessage(`[Cloud] Signed in as '${username}' (${cloudSessions.length} cloud sessions loaded).`);
    } catch (err) {
      if (err.status === 403 || err.status === 404 || err.status === 400) {
        accountStatusText.textContent = err.message;
        logMessage(`[Cloud Auth] ${err.message}`);
      } else {
        // Network / CORS / offline fallback into local cached profile
        const store = readUserStore();
        const passHash = await hashLocalPassword(password);
        const existing = store[username];
        if (existing && (!existing.passHash || existing.passHash === passHash)) {
          sessionPassword = password;
          isCloudAuthenticated = false;
          cloudSessions = [];
          applyLoggedInState(username, true);
          accountStatusText.textContent = `Cloud unreachable (${err.message}). Using local profile for '${username}'.`;
        } else {
          accountStatusText.textContent = `Cloud unreachable: ${err.message}`;
        }
      }
    } finally {
      btnLogin.disabled = false;
    }
  }

  async function handleCloudRegister() {
    const username = (inpUsername.value || "").trim();
    const password = inpPassword.value || "";
    if (!username || !password) {
      accountStatusText.textContent = "Enter both a username and password to create a cloud account.";
      return;
    }

    const userProfile = {
      user_name: username,
      birth_date: inpBirthDate.value || "2005-01-01",
      gender_sex: inpGender.value || "Unknown",
      weight_kg: inpWeight.value ? parseFloat(inpWeight.value) : null,
      height_cm: inpHeight.value ? parseFloat(inpHeight.value) : null
    };

    btnRegister.disabled = true;
    accountStatusText.textContent = `Creating account '${username}'...`;
    try {
      const resp = await cloudClient.register(username, password, userProfile);
      sessionPassword = password;
      isCloudAuthenticated = true;
      cloudSessions = [];
      mergeCloudResponseIntoLocal(username, resp);
      const store = readUserStore();
      store[username].passHash = await hashLocalPassword(password);
      writeUserStore(store);
      applyLoggedInState(username, false);
      logMessage(`[Cloud] Registered new account '${username}'.`);
    } catch (err) {
      if (err.status === 409) {
        accountStatusText.textContent = err.message;
      } else {
        // Offline local creation fallback
        const store = readUserStore();
        if (!store[username]) {
          store[username] = {
            userName: username,
            passHash: await hashLocalPassword(password),
            calibration: null,
            sessions: []
          };
          writeUserStore(store);
        }
        sessionPassword = password;
        isCloudAuthenticated = false;
        applyLoggedInState(username, false);
        accountStatusText.textContent = `Cloud unreachable (${err.message}). Saved '${username}' locally — will upload once online.`;
      }
    } finally {
      btnRegister.disabled = false;
    }
  }

  async function handleGuestLogin() {
    const username = CFG.CLOUD_USER_NAME || "DemoUser";
    const store = readUserStore();
    if (!store[username]) {
      store[username] = { userName: username, passHash: "", calibration: null, sessions: [] };
      writeUserStore(store);
    }
    sessionPassword = "";
    isCloudAuthenticated = false;
    cloudSessions = [];
    applyLoggedInState(username, true);
    logMessage(`[Account] Active as ${username} (local mode).`);
  }

  function saveUserCalibration(refL, refR) {
    if (!activeUsername) return;
    const store = readUserStore();
    if (!store[activeUsername]) return;
    store[activeUsername].calibration = {
      left: refL,
      right: refR,
      updatedAt: new Date().toISOString()
    };
    writeUserStore(store);
    savedThresholdBar.classList.remove("hidden");
    lblSavedThresholds.textContent = `Saved: L=${refL.toFixed(1)} | R=${refR.toFixed(1)}`;
  }

  function saveSessionToLocalHistory(cloudSid = null) {
    if (!activeUsername || completedEpochRows.length === 0) return;
    const store = readUserStore();
    if (!store[activeUsername]) return;
    const composites = completedEpochRows
      .map((r) => parseFloat(r.composite_score))
      .filter((v) => !Number.isNaN(v));
    const avgComp = composites.length > 0
      ? composites.reduce((a, b) => a + b, 0) / composites.length
      : null;

    const existing = store[activeUsername].sessions.find((s) => s.cloudSessionId && s.cloudSessionId === activeSessionId);
    if (existing) {
      existing.epochCount = completedEpochRows.length;
      existing.avgComposite = avgComp;
      if (cloudSid) existing.cloudSessionId = cloudSid;
    } else {
      store[activeUsername].sessions.push({
        id: cloudSid || `L-${store[activeUsername].sessions.length + 1}`,
        cloudSessionId: cloudSid || activeSessionId,
        dateStr: new Date().toLocaleString(),
        epochCount: completedEpochRows.length,
        avgComposite: avgComp,
        calibL: parseFloat(inpCalibL.value) || 0,
        calibR: parseFloat(inpCalibR.value) || 0
      });
    }
    if (store[activeUsername].sessions.length > 30) {
      store[activeUsername].sessions.shift();
    }
    writeUserStore(store);
    renderUserHistory(store[activeUsername]);
  }

  async function uploadCurrentSessionToCloud(isSilentRetry = false) {
    if (completedEpochRows.length === 0) return;
    const uploadUser = activeUsername || CFG.CLOUD_USER_NAME || "DemoUser";
    const pwd = sessionPassword || (uploadUser === "DemoUser" ? "BioEchoDemo2026!" : "");
    if (!pwd) {
      cloudUploadStatus.textContent = "Cloud: Sign In with password to upload";
      cloudUploadStatus.className = "pill pill-warn";
      btnCloudUpload.disabled = false;
      return;
    }

    cloudUploadStatus.textContent = "Cloud: Uploading...";
    cloudUploadStatus.className = "pill pill-warn";
    btnCloudUpload.disabled = true;

    try {
      const res = await cloudClient.uploadSession({
        userName: uploadUser,
        password: pwd,
        userProfile: sessionUserProfile || { user_name: uploadUser },
        sessionId: activeSessionId,
        startTimeMs: sessionStartMs || Date.now() - completedEpochRows.length * 60000,
        endTimeMs: Date.now(),
        refLeft: parseFloat(inpCalibL.value) || null,
        refRight: parseFloat(inpCalibR.value) || null,
        epochRows: completedEpochRows
      });
      cloudUploadStatus.textContent = `Cloud Synced (${res.epochs_count} epochs)`;
      cloudUploadStatus.className = "pill pill-live";
      btnCloudUpload.disabled = false;
      saveSessionToLocalHistory(res.session_id);
      logMessage(`[Cloud] Uploaded session ${res.session_id} (${res.epochs_count} epochs).`);

      if (isCloudAuthenticated) {
        try {
          const hist = await cloudClient.fetchHistory(uploadUser, pwd);
          mergeCloudResponseIntoLocal(uploadUser, hist);
          renderUserHistory(readUserStore()[uploadUser]);
        } catch (_) {}
      }
    } catch (err) {
      cloudUploadStatus.textContent = `Cloud Upload Failed — Retry (${err.message})`;
      cloudUploadStatus.className = "pill pill-danger";
      btnCloudUpload.disabled = false;
      if (!isSilentRetry) {
        logMessage(`[Cloud] Upload failed (saved locally, tap Upload/Retry Cloud anytime): ${err.message}`);
      }
    }
  }

  accountForm.addEventListener("submit", (e) => {
    e.preventDefault();
    handleCloudSignIn(inpUsername.value, inpPassword.value);
  });

  btnRegister.addEventListener("click", () => {
    handleCloudRegister();
  });

  btnGuestLogin.addEventListener("click", () => {
    handleGuestLogin();
  });

  btnLogout.addEventListener("click", () => {
    activeUsername = null;
    sessionPassword = "";
    sessionUserProfile = null;
    isCloudAuthenticated = false;
    cloudSessions = [];
    try { localStorage.removeItem(STORAGE_ACTIVE_KEY); } catch (_) {}
    accountForm.classList.remove("hidden");
    registerExtraDetails.classList.remove("hidden");
    btnLogout.classList.add("hidden");
    btnRefreshHistory.classList.add("hidden");
    savedThresholdBar.classList.add("hidden");
    cloudAuthBadge.textContent = "Not Signed In";
    cloudAuthBadge.className = "pill";
    accountStatusText.textContent = "Sign in or create an account to save thresholds & sync sessions.";
    inpPassword.value = "";
    lblHistoryCount.textContent = "0";
    tblHistoryBody.innerHTML = "";
  });

  btnToggleHistory.addEventListener("click", () => {
    historyDrawer.classList.toggle("hidden");
  });

  btnRefreshHistory.addEventListener("click", async () => {
    if (!activeUsername || !sessionPassword) return;
    btnRefreshHistory.disabled = true;
    try {
      const hist = await cloudClient.fetchHistory(activeUsername, sessionPassword);
      mergeCloudResponseIntoLocal(activeUsername, hist);
      applyLoggedInState(activeUsername, false);
      logMessage(`[Cloud] Refreshed ${cloudSessions.length} cloud sessions.`);
    } catch (err) {
      logMessage(`[Cloud] Refresh failed: ${err.message}`);
    } finally {
      btnRefreshHistory.disabled = false;
    }
  });

  btnCloudUpload.addEventListener("click", () => {
    uploadCurrentSessionToCloud(false);
  });

  btnLoadThresholds.addEventListener("click", () => {
    if (!activeUsername) return;
    const rec = readUserStore()[activeUsername];
    if (!rec?.calibration) return;
    inpCalibL.value = rec.calibration.left.toFixed(2);
    inpCalibR.value = rec.calibration.right.toFixed(2);
    applyCalibrationValuesToWorker(rec.calibration.left, rec.calibration.right);
    calibStatusBadge.textContent = "Loaded Saved";
    calibStatusBadge.className = "pill pill-live";
    logMessage(`[Calib] Loaded saved thresholds: L=${rec.calibration.left.toFixed(2)}, R=${rec.calibration.right.toFixed(2)}`);
  });

  // Restore last active local user cleanly (re-entering password unlocks cloud sync)
  try {
    const lastUser = localStorage.getItem(STORAGE_ACTIVE_KEY);
    if (lastUser && readUserStore()[lastUser]) {
      applyLoggedInState(lastUser, true);
    }
  } catch (_) {}

  // ── Smooth requestAnimationFrame Canvas Renderer ───────────────────────────
  function pushToWaveRing(arrL, arrR) {
    const len = arrL.length;
    for (let i = 0; i < len; i++) {
      ringL[ringHead] = arrL[i];
      ringR[ringHead] = arrR[i];
      ringHead = (ringHead + 1) % WAVE_LEN;
    }
    waveDirty = true;
  }

  function resetWaveRing() {
    ringL.fill(0);
    ringR.fill(0);
    ringHead = 0;
    waveDirty = true;
  }

  function drawRingCanvas(canvas, ctx, ring, strokeColor) {
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const cssW = Math.max(canvas.clientWidth || 320, 100);
    const cssH = Math.max(canvas.clientHeight || 120, 80);
    const targetW = Math.round(cssW * dpr);
    const targetH = Math.round(cssH * dpr);
    if (canvas.width !== targetW || canvas.height !== targetH) {
      canvas.width = targetW;
      canvas.height = targetH;
    }

    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, cssW, cssH);

    // Subtle center baseline
    ctx.strokeStyle = "#e2e8f0";
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(0, cssH / 2);
    ctx.lineTo(cssW, cssH / 2);
    ctx.stroke();

    // Auto-scale from current ring peak
    let peak = 25.0;
    for (let i = 0; i < WAVE_LEN; i++) {
      const a = Math.abs(ring[i]);
      if (a > peak) peak = a;
    }

    const scaleY = (cssH * 0.42) / peak;
    const midY = cssH / 2;
    const stepX = cssW / (WAVE_LEN - 1);

    ctx.strokeStyle = strokeColor;
    ctx.lineWidth = 1.8;
    ctx.beginPath();
    for (let i = 0; i < WAVE_LEN; i++) {
      const idx = (ringHead + i) % WAVE_LEN;
      const x = i * stepX;
      const y = midY - ring[idx] * scaleY;
      if (i === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    }
    ctx.stroke();
  }

  function renderLoop(nowMs) {
    if (waveDirty && nowMs - lastDrawMs >= 32) {
      drawRingCanvas(canvasLeft, ctxLeft, ringL, "#2563eb");
      drawRingCanvas(canvasRight, ctxRight, ringR, "#7c3aed");
      waveDirty = false;
      lastDrawMs = nowMs;
    }
    requestAnimationFrame(renderLoop);
  }
  requestAnimationFrame(renderLoop);

  // ── DSP / Worker Management ────────────────────────────────────────────────
  function updateBackpressureBadge() {
    if (pendingWorkerChunks > CFG.WORKER_BACKPRESSURE_QUEUE_MAX) {
      lagBadge.classList.add("active");
    } else if (pendingWorkerChunks <= 1) {
      lagBadge.classList.remove("active");
    }
  }

  // ── Stage C: Client-Side Preliminary Strain Prediction ─────────────────────
  let modelWeights = null;
  window.BioEchoPredictor.loadModelWeights("./model_weights.json")
    .then((w) => {
      modelWeights = w;
      updatePredictionCard();
    })
    .catch((err) => {
      logMessage(`[Predictor] Could not load model weights: ${err.message}`);
    });

  function updatePredictionCard() {
    const out = window.BioEchoPredictor.predictStrain(completedEpochRows, modelWeights);
    if (out.disclaimer) {
      predDisclaimer.textContent = out.disclaimer;
    }
    if (out.status === "weights_unavailable") {
      predStatusBadge.textContent = "Weights Loading...";
      predStatusBadge.className = "pill";
      return;
    }
    if (out.status === "collecting_data") {
      predStatusBadge.textContent = `Collecting Data (${out.epochsCompleted}/${out.epochsNeeded} epochs)`;
      predStatusBadge.className = "pill";
      predStrainMu.textContent = "Collecting data...";
      predInterval.textContent = "-";
      predProbHigh.textContent = "-";
      return;
    }
    predStatusBadge.textContent = `Updated (Epoch #${out.epochIndex})`;
    predStatusBadge.className = "pill pill-demo";
    predStrainMu.textContent = `${out.predictedStrain.toFixed(2)} / 10`;
    predInterval.textContent = `${out.low1Sigma.toFixed(1)}–${out.high1Sigma.toFixed(1)} | 95%: ${out.low95.toFixed(1)}–${out.high95.toFixed(1)}`;
    predProbHigh.textContent = `${out.probPct.toFixed(1)}%`;
  }

  function ensureWorkerSession(sourceLabel) {
    if (workerSessionInitialized) return;
    tblEpochsBody.innerHTML = "";
    completedEpochRows = [];
    epochRowCells.clear();
    valEpochsCount.textContent = "0";
    btnDlFeatures.disabled = true;
    btnCloudUpload.disabled = true;
    cloudUploadStatus.textContent = "Cloud: Recording...";
    cloudUploadStatus.className = "pill";
    updatePredictionCard();
    sessionStartMs = Date.now();
    activeSessionId = `web_${Math.floor(sessionStartMs / 1000)}_${Math.random().toString(16).slice(2, 6)}`;
    totalSampleCount = 0;
    samplesSinceLiveSnapshot = 0;
    pendingWorkerChunks = 0;
    preReadyChunkQueue = [];
    suppressBorgPrompts = sourceLabel === "parity";

    if (isWorkerReady) {
      const epochSec = parseInt(selEpochSec.value, 10) || CFG.DEMO_EPOCH_DURATION_S;
      const refL = parseFloat(inpCalibL.value) || 100.0;
      const refR = parseFloat(inpCalibR.value) || 100.0;
      worker.postMessage({
        type: "init_session",
        epoch_duration_s: epochSec,
        ref_rms_left: refL,
        ref_rms_right: refR
      });
    }
    workerSessionInitialized = true;
  }

  function applyCalibrationValuesToWorker(refL, refR) {
    if (isWorkerReady && workerSessionInitialized) {
      worker.postMessage({
        type: "set_calibration",
        ref_rms_left: refL,
        ref_rms_right: refR
      });
    }
  }

  function postChunkToWorker(leftFloat64, rightFloat64, transferBuffers = false) {
    if (leftFloat64.length === 0) return;
    if (!isWorkerReady) {
      // Show raw AC-centered preview immediately on canvas while Pyodide loads
      let meanL = 0, meanR = 0;
      for (let i = 0; i < leftFloat64.length; i++) {
        meanL += leftFloat64[i];
        meanR += rightFloat64[i];
      }
      meanL /= leftFloat64.length;
      meanR /= rightFloat64.length;
      const previewL = new Float64Array(leftFloat64.length);
      const previewR = new Float64Array(rightFloat64.length);
      for (let i = 0; i < leftFloat64.length; i++) {
        previewL[i] = leftFloat64[i] - meanL;
        previewR[i] = rightFloat64[i] - meanR;
      }
      pushToWaveRing(previewL, previewR);
      lblStreamPipeline.textContent = "Raw signal preview (DSP warming up...)";

      // Buffer up to 300 chunks (~30s) so zero data is lost while Pyodide boots
      if (preReadyChunkQueue.length < 300) {
        preReadyChunkQueue.push({
          left: new Float64Array(leftFloat64),
          right: new Float64Array(rightFloat64)
        });
      }
      return;
    }

    samplesSinceLiveSnapshot += leftFloat64.length;
    let doLive = samplesSinceLiveSnapshot >= CFG.LIVE_METRICS_CADENCE_SAMPLES;
    if (doLive && pendingWorkerChunks > CFG.WORKER_BACKPRESSURE_QUEUE_MAX) {
      doLive = false;
    }
    if (doLive) {
      samplesSinceLiveSnapshot = 0;
    }

    chunkIdCounter++;
    pendingWorkerChunks++;
    updateBackpressureBadge();

    const msg = {
      type: "process_chunk",
      chunk_id: chunkIdCounter,
      queue_depth: pendingWorkerChunks,
      left_samples: leftFloat64,
      right_samples: rightFloat64,
      compute_live_snapshot: doLive
    };
    if (transferBuffers) {
      worker.postMessage(msg, [leftFloat64.buffer, rightFloat64.buffer]);
    } else {
      worker.postMessage(msg);
    }
  }

  function flushPreReadyQueue() {
    if (!isWorkerReady) return;
    if (workerSessionInitialized) {
      const epochSec = parseInt(selEpochSec.value, 10) || CFG.DEMO_EPOCH_DURATION_S;
      const refL = parseFloat(inpCalibL.value) || 100.0;
      const refR = parseFloat(inpCalibR.value) || 100.0;
      worker.postMessage({
        type: "init_session",
        epoch_duration_s: epochSec,
        ref_rms_left: refL,
        ref_rms_right: refR
      });
    }
    if (preReadyCalibPending) {
      worker.postMessage({
        type: "calibrate_bilateral",
        left_samples: preReadyCalibPending.left,
        right_samples: preReadyCalibPending.right
      });
      preReadyCalibPending = null;
    }
    if (preReadyChunkQueue.length > 0) {
      logMessage(`[Wasm] Flushing ${preReadyChunkQueue.length} buffered live chunks into DSP pipeline...`);
      for (const item of preReadyChunkQueue) {
        postChunkToWorker(item.left, item.right, true);
      }
      preReadyChunkQueue = [];
    }
  }

  // ── Guided 5s Calibration Logic ────────────────────────────────────────────
  function jsMeanAcRms(arr) {
    if (!arr.length) return 0;
    let sum = 0;
    for (let i = 0; i < arr.length; i++) sum += arr[i];
    const mean = sum / arr.length;
    let sq = 0;
    for (let i = 0; i < arr.length; i++) {
      const d = arr[i] - mean;
      sq += d * d;
    }
    return Math.sqrt(sq / arr.length);
  }

  function finishCalibrationCapture() {
    calibActive = false;
    calibProgressWrap.classList.remove("active");
    btnStartCalib.disabled = !(bleTransport.connected || simActive);

    const arrL = new Float64Array(calibRawL);
    const arrR = new Float64Array(calibRawR);

    // Check clipping & low SNR warnings
    const warnings = [];
    if (calibPeakL >= CFG.CLIP_CEIL_DECI_MV || calibPeakR >= CFG.CLIP_CEIL_DECI_MV) {
      warnings.push(`Clipping detected (Peak L=${calibPeakL}, R=${calibPeakR} >= ${CFG.CLIP_CEIL_DECI_MV}). Lower EXG Pill gain.`);
    }

    const previewL = jsMeanAcRms(arrL);
    const previewR = jsMeanAcRms(arrR);
    const minL = Math.max(CFG.MIN_CALIBRATION_REF_RMS, (CFG.SHORTED_NOISE_RMS_LEFT || 0) * CFG.CALIBRATION_MIN_NOISE_RATIO);
    const minR = Math.max(CFG.MIN_CALIBRATION_REF_RMS, (CFG.SHORTED_NOISE_RMS_RIGHT || 0) * CFG.CALIBRATION_MIN_NOISE_RATIO);
    if (previewL < minL || previewR < minR) {
      warnings.push(`Weak shrug signal (L=${previewL.toFixed(1)}, R=${previewR.toFixed(1)}). Press electrode pads firmly and shrug harder.`);
    }

    if (warnings.length > 0) {
      calibWarningText.textContent = warnings.join(" ");
      calibWarningBanner.classList.add("active");
    } else {
      calibWarningBanner.classList.remove("active");
    }

    if (isWorkerReady) {
      ensureWorkerSession(activeSourceMode || "ble");
      worker.postMessage({
        type: "calibrate_bilateral",
        left_samples: arrL,
        right_samples: arrR
      });
    } else {
      inpCalibL.value = previewL.toFixed(2);
      inpCalibR.value = previewR.toFixed(2);
      calibStatusBadge.textContent = "Preview Ready (DSP syncing)";
      calibStatusBadge.className = "pill pill-warn";
      preReadyCalibPending = { left: arrL, right: arrR };
      saveUserCalibration(previewL, previewR);
    }
    logMessage(`[Calib] 5s capture complete (${arrL.length} samples). Peak L=${calibPeakL}, R=${calibPeakR}.`);
  }

  function feedCalibrationSamples(leftArr, rightArr) {
    if (!calibActive) return;
    for (let i = 0; i < leftArr.length && calibRawL.length < CALIB_TARGET_SAMPLES; i++) {
      const l = leftArr[i];
      const r = rightArr[i];
      calibRawL.push(l);
      calibRawR.push(r);
      if (l > calibPeakL) calibPeakL = l;
      if (r > calibPeakR) calibPeakR = r;
    }
    const pct = Math.min(100, (calibRawL.length / CALIB_TARGET_SAMPLES) * 100);
    const remS = Math.max(0, (CALIB_TARGET_SAMPLES - calibRawL.length) / CFG.SAMPLE_RATE_HZ);
    calibProgressBar.style.width = `${pct.toFixed(1)}%`;
    calibCountdownText.textContent = `Shrug both shoulders firmly: ${remS.toFixed(1)} s remaining (Peak: ${Math.round(calibPeakL)} | ${Math.round(calibPeakR)})`;

    if (calibRawL.length >= CALIB_TARGET_SAMPLES) {
      finishCalibrationCapture();
    }
  }

  btnStartCalib.addEventListener("click", async () => {
    calibWarningBanner.classList.remove("active");
    calibRawL = [];
    calibRawR = [];
    calibPeakL = 0;
    calibPeakR = 0;
    calibActive = true;
    btnStartCalib.disabled = true;
    calibProgressBar.style.width = "0%";
    calibCountdownText.textContent = "Shrug both shoulders firmly: 5.0 s remaining";
    calibProgressWrap.classList.add("active");
    calibStatusBadge.textContent = "Recording 5s...";
    calibStatusBadge.className = "pill pill-warn";

    if (bleTransport.connected && !bleTransport.streaming) {
      try {
        ensureWorkerSession("ble");
        await bleTransport.startStream();
      } catch (err) {
        logMessage(`[Calib] Auto-start BLE failed: ${err.message || err}`);
      }
    }
  });

  btnApplyManualCalib.addEventListener("click", () => {
    const refL = parseFloat(inpCalibL.value);
    const refR = parseFloat(inpCalibR.value);
    if (!(refL > 0 && refR > 0)) return;
    applyCalibrationValuesToWorker(refL, refR);
    saveUserCalibration(refL, refR);
    calibStatusBadge.textContent = "Manual Set";
    calibStatusBadge.className = "pill pill-live";
    logMessage(`[Calib] Applied L=${refL.toFixed(2)}, R=${refR.toFixed(2)}.`);
  });

  // ── Borg CR-10 Non-Blocking Modal ──────────────────────────────────────────
  function setBorgSelection(val) {
    const num = Math.max(0, Math.min(10, parseFloat(val) || 0));
    borgSlider.value = String(num);
    borgSelectedLabel.textContent = num.toFixed(1);
    for (const btn of borgQuickGrid.querySelectorAll(".borg-btn")) {
      btn.classList.toggle("selected", parseFloat(btn.dataset.val) === num);
    }
  }

  function showNextBorgModal() {
    if (borgModal.classList.contains("active") || borgQueue.length === 0) return;
    activeBorgEpochIdx = borgQueue.shift();
    borgEpochNum.textContent = String(activeBorgEpochIdx);
    setBorgSelection(3);
    borgModal.classList.add("active");
  }

  function queueBorgPrompt(epochIdx) {
    if (suppressBorgPrompts) return;
    borgQueue.push(epochIdx);
    showNextBorgModal();
  }

  function submitBorgRating(ratingOrNull) {
    const idx = activeBorgEpochIdx;
    borgModal.classList.remove("active");
    activeBorgEpochIdx = null;

    if (idx !== null && isWorkerReady) {
      worker.postMessage({
        type: "attach_strain_rating",
        epoch_idx: idx,
        rating: ratingOrNull
      });
    }
    const cells = epochRowCells.get(idx);
    if (cells) {
      cells.borgTd.textContent = ratingOrNull === null ? "Skipped" : Number(ratingOrNull).toFixed(1);
    }
    showNextBorgModal();
  }

  borgQuickGrid.addEventListener("click", (e) => {
    const btn = e.target.closest(".borg-btn");
    if (!btn) return;
    setBorgSelection(btn.dataset.val);
  });
  borgSlider.addEventListener("input", () => setBorgSelection(borgSlider.value));
  btnBorgSubmit.addEventListener("click", () => submitBorgRating(parseFloat(borgSlider.value)));
  btnBorgSkip.addEventListener("click", () => submitBorgRating(null));

  // ── Table & Metrics Updaters ───────────────────────────────────────────────
  function appendEpochRowToTable(entry) {
    const row = entry.row || entry;
    const incomplete = Boolean(entry.incomplete);
    completedEpochRows.push(row);
    valEpochsCount.textContent = completedEpochRows.length.toLocaleString();
    btnDlFeatures.disabled = false;

    const tr = document.createElement("tr");
    const fmt = (v, d = 3) => (v === "" || v === null || v === undefined ? "-" : Number(v).toFixed(d));
    const borgLabel = row.strain_reported === 1 && row.subjective_strain_cr10 !== "" ? fmt(row.subjective_strain_cr10, 1) : "-";
    const vals = [
      row.epoch_index,
      fmt(row.elapsed_minutes, 2),
      incomplete ? "INCOMPLETE" : "OK",
      fmt(row.composite_score, 4),
      fmt(row.eindex_live_left, 3),
      fmt(row.eindex_live_right, 3),
      fmt(row.eindex_cumulative_left, 3),
      fmt(row.eindex_cumulative_right, 3),
      row.total_suma_bursts_left,
      row.total_suma_bursts_right,
      fmt(row.gap_frequency_left, 2),
      fmt(row.gap_frequency_right, 2),
      fmt(row.asymmetry_index_ai, 3),
      fmt(row.mdf_hz_left, 2),
      fmt(row.mdf_hz_right, 2),
      borgLabel
    ];
    for (let i = 0; i < vals.length; i++) {
      const td = document.createElement("td");
      td.textContent = vals[i];
      tr.appendChild(td);
      if (i === vals.length - 1) {
        epochRowCells.set(row.epoch_index, { borgTd: td });
      }
    }
    tblEpochsBody.appendChild(tr);
    updatePredictionCard();
  }

  function updateLiveMetrics(m) {
    if (!m) return;
    const disp = m.composite_score_display;
    mComposite.textContent = disp.toFixed(2);
    const pct = Math.max(0, Math.min(100, (disp / 3.25) * 100));
    compositeMeterFill.style.width = `${pct.toFixed(1)}%`;

    mEindex.textContent = `${m.eindex_live_left.toFixed(2)} / ${m.eindex_live_right.toFixed(2)}`;
    mSuma.textContent = `${m.short_suma_penalty_left.toFixed(2)} / ${m.short_suma_penalty_right.toFixed(2)}`;
    mAi.textContent = m.asymmetry_index === null ? "0.00 (Sym)" : m.asymmetry_index.toFixed(2);
    mGaps.textContent = `${m.gaps_count_left} / ${m.gaps_count_right}`;
    const sL = m.fatigue_slope_left === null ? "-" : m.fatigue_slope_left.toFixed(2);
    const sR = m.fatigue_slope_right === null ? "-" : m.fatigue_slope_right.toFixed(2);
    mSlope.textContent = `${sL} / ${sR}`;
    lblLeftRms.textContent = `%RVE: ${m.rve_pct_left.toFixed(1)}%`;
    lblRightRms.textContent = `%RVE: ${m.rve_pct_right.toFixed(1)}%`;
  }

  // ── Pyodide Worker Setup ───────────────────────────────────────────────────
  const worker = new Worker("worker.js");
  window.__tbWorker = worker;

  worker.onmessage = (e) => {
    const data = e.data;
    if (data.type === "status") {
      logMessage(`[Wasm] ${data.message}`);
      statusLabel.textContent = data.message;
      if (data.status === "ready") {
        statusDot.classList.add("ready");
        const coldStr = `${data.cold_start_ms.toFixed(0)} ms`;
        valColdStart.textContent = coldStr;
        benchCold.textContent = coldStr;
        statusLabel.textContent = `DSP Ready (NumPy ${data.runtime_info.numpy})`;
        isWorkerReady = true;
        btnSimulate.disabled = false;
        btnBenchmark.disabled = false;
        if (replayLeft.length > 0) {
          btnStartReplay.disabled = false;
          btnFastParity.disabled = false;
        }
        flushPreReadyQueue();
      } else if (data.status === "error") {
        statusDot.classList.add("error");
      }
    } else if (data.type === "calibration_complete") {
      const r = data.result;
      if (r) {
        inpCalibL.value = Number(r.left_rms_reference).toFixed(2);
        inpCalibR.value = Number(r.right_rms_reference).toFixed(2);
        saveUserCalibration(r.left_rms_reference, r.right_rms_reference);
        calibStatusBadge.textContent = "Calibrated";
        calibStatusBadge.className = "pill pill-live";
        valNotchStatus.textContent = r.notch_active_in_live ? "20–240 Hz + 50 Hz Notch" : "20–240 Hz Bandpass";
        logMessage(`[Calib] Reference RMS set: L=${r.left_rms_reference.toFixed(2)}, R=${r.right_rms_reference.toFixed(2)}`);
      }
    } else if (data.type === "chunk_processed") {
      pendingWorkerChunks = Math.max(0, pendingWorkerChunks - 1);
      updateBackpressureBadge();

      const samplesStr = (data.session_sample_count || totalSampleCount).toLocaleString();
      const latStr = `${data.duration_ms.toFixed(1)} ms`;
      valLiveLatency.textContent = `${latStr} (q=${pendingWorkerChunks})`;
      valSamplesProc.textContent = samplesStr;
      valSamplesLatency.textContent = `${samplesStr} | ${latStr}`;

      if (data.left_filtered && data.left_filtered.length > 0) {
        pushToWaveRing(data.left_filtered, data.right_filtered);
        lblStreamPipeline.textContent = "Filtered 20–240 Hz sEMG (%RVE active)";
      }

      if (data.live_metrics) {
        updateLiveMetrics(data.live_metrics);
      }
      if (data.completed_epochs && data.completed_epochs.length > 0) {
        for (const ep of data.completed_epochs) {
          appendEpochRowToTable(ep);
          if (bleTransport) bleTransport.assembler.clearEpochIncompleteFlag();
          logMessage(`Epoch #${ep.row.epoch_index} complete (composite=${ep.row.composite_score}${ep.incomplete ? ", INCOMPLETE" : ""})`);
          queueBorgPrompt(ep.row.epoch_index);
        }
      }
    } else if (data.type === "strain_attached") {
      const updated = data.row;
      if (updated) {
        const idx = completedEpochRows.findIndex((r) => r.epoch_index === updated.epoch_index);
        if (idx !== -1) completedEpochRows[idx] = updated;
        if (!workerSessionInitialized && (isCloudAuthenticated || activeUsername === "DemoUser")) {
          uploadCurrentSessionToCloud(true);
        }
      }
    } else if (data.type === "session_finalized") {
      if (data.result?.final_epoch) {
        appendEpochRowToTable(data.result.final_epoch);
        queueBorgPrompt(data.result.final_epoch.row.epoch_index);
      }
      saveSessionToLocalHistory();
      btnCloudUpload.disabled = completedEpochRows.length === 0;
      if (completedEpochRows.length > 0 && (isCloudAuthenticated || activeUsername === "DemoUser")) {
        uploadCurrentSessionToCloud(false);
      }
      logMessage(`Session finalized. Total epochs: ${completedEpochRows.length}`);
    } else if (data.type === "benchmark_status") {
      logMessage(`[Benchmark] ${data.message}`);
    } else if (data.type === "benchmark_progress") {
      progressBar.style.width = `${data.progress}%`;
    } else if (data.type === "benchmark_complete") {
      progressBar.style.width = "100%";
      const b10 = data.by_chunk_size?.["10"];
      const b25 = data.by_chunk_size?.["25"];
      if (b10) bench10.textContent = `${b10.mean_ms} / ${b10.p95_ms} / ${b10.max_ms} ms`;
      if (b25) bench25.textContent = `${b25.mean_ms} / ${b25.p95_ms} / ${b25.max_ms} ms`;
      logMessage(`Benchmark complete: N=10 (${bench10.textContent}), N=25 (${bench25.textContent})`);
      setTimeout(() => { progressTrack.style.display = "none"; }, 1200);
      btnBenchmark.disabled = false;
    } else if (data.type === "parity_replay_complete") {
      tblEpochsBody.innerHTML = "";
      completedEpochRows = [];
      epochRowCells.clear();
      for (const row of data.rows) appendEpochRowToTable({ row, incomplete: false });
      valStreamStatus.textContent = "PARITY DONE";
      logMessage(`Parity replay processed ${data.n_samples.toLocaleString()} samples in ${data.duration_ms.toFixed(0)} ms.`);
      if (pendingParityResolver) {
        pendingParityResolver(data);
        pendingParityResolver = null;
      }
    } else if (data.type === "error") {
      logMessage(`[Error] ${data.message}`);
    }
  };

  // ── BLE Auto-Reconnect Transport Wiring ────────────────────────────────────
  const bleTransport = new window.TBBleTransport(CFG, {
    onLog: (m) => logMessage(`[BLE] ${m}`),
    onConnectionChange: ({ connected, reconnecting, attempt, maxAttempts, exhausted, canReconnect, deviceName }) => {
      if (connected) {
        bleConnBadge.textContent = `CONNECTED: ${deviceName}`;
        bleConnBadge.className = "pill pill-live";
        reconnectBanner.classList.remove("active", "error");
        valStreamStatus.textContent = "BLE CONNECTED";
      } else if (reconnecting) {
        bleConnBadge.textContent = `RECONNECTING ${attempt}/${maxAttempts}`;
        bleConnBadge.className = "pill pill-warn";
        reconnectBannerText.textContent = `Sensor link dropped on movement — auto-reconnecting (${attempt}/${maxAttempts})...`;
        reconnectBanner.classList.remove("error");
        reconnectBanner.classList.add("active");
        valStreamStatus.textContent = `RECONNECTING (${attempt}/${maxAttempts})`;
      } else {
        bleConnBadge.textContent = "DISCONNECTED";
        bleConnBadge.className = "pill";
        if (exhausted) {
          reconnectBannerText.textContent = `Auto-reconnect failed after ${maxAttempts} attempts. Check sensor antenna/power and tap Reconnect.`;
          reconnectBanner.classList.add("active", "error");
        } else {
          reconnectBanner.classList.remove("active", "error");
        }
        valStreamStatus.textContent = "BLE DISCONNECTED";
      }

      btnBleStart.disabled = !connected;
      btnBleStop.disabled = !connected;
      btnBleSetBatch.disabled = !connected;
      btnStartCalib.disabled = !(connected || simActive);
      btnBleReconnect.disabled = connected || !canReconnect;
      btnBleJournal.disabled = bleTransport.journalPackets.length === 0;
    },
    onStatus: (st) => {
      const modeNames = { 0: "TEST_RAMP", 1: "ADC_DMA", 2: "ADC_TIMER" };
      lblBleMtu.textContent = `MTU: ${st.mtu} | Batch N: ${st.batchSize} | Mode: ${modeNames[st.acqMode] ?? st.acqMode}`;
      inpBleBatch.value = st.batchSize;
      const battStr = st.batteryPct === 255 ? "USB/Ext" : `${st.batteryPct}%`;
      const healthStr = bleTransport.assembler.epochIncomplete ? "INCOMPLETE" : "OK";
      bleBattery.textContent = `${battStr} | ${healthStr}`;
      valStreamStatus.textContent = st.streamingActive ? "BLE LIVE 500HZ" : "BLE PAUSED";
    },
    onPacketStats: (stats) => {
      bleRate.textContent = `${stats.packetRateHz.toFixed(1)} pkt/s | ${stats.sampleRateHz.toFixed(0)} Hz`;
      bleGaps.textContent = `${stats.totalGaps} / ${stats.totalMissingSamples}`;
      btnBleJournal.disabled = stats.journalPackets === 0;
    },
    onBatch: (batch) => {
      if (batch.resetFiltersBefore && isWorkerReady) {
        worker.postMessage({ type: "reset_filters", mark_epoch_incomplete: true });
      }
      if (batch.sampleCount > 0) {
        feedCalibrationSamples(batch.left, batch.right);
        totalSampleCount += batch.sampleCount;
        postChunkToWorker(batch.left, batch.right, true);
      }
    }
  });

  btnBleConnect.addEventListener("click", async () => {
    try {
      stopAllStreams();
      activeSourceMode = "ble";
      workerSessionInitialized = false;
      resetWaveRing();
      bleTransport.clearJournal();
      ensureWorkerSession("ble");
      await bleTransport.connect(false);
    } catch (err) {
      logMessage(`[BLE] Connect error: ${err.message || err}`);
    }
  });

  btnBleReconnect.addEventListener("click", async () => {
    try {
      await bleTransport.reconnect();
    } catch (err) {
      logMessage(`[BLE] Reconnect failed: ${err.message || err}`);
    }
  });

  btnCancelReconnect.addEventListener("click", () => {
    bleTransport.cancelAutoReconnect();
  });

  btnBleStart.addEventListener("click", async () => {
    try {
      activeSourceMode = "ble";
      ensureWorkerSession("ble");
      await bleTransport.startStream();
    } catch (err) {
      logMessage(`[BLE] START failed: ${err.message || err}`);
    }
  });

  btnBleStop.addEventListener("click", async () => {
    try {
      await bleTransport.stopStream();
      if (isWorkerReady && workerSessionInitialized) {
        worker.postMessage({ type: "finalize_session" });
      }
      workerSessionInitialized = false;
    } catch (err) {
      logMessage(`[BLE] STOP failed: ${err.message || err}`);
    }
  });

  btnBleSetBatch.addEventListener("click", async () => {
    try {
      await bleTransport.setBatchSize(inpBleBatch.value);
    } catch (err) {
      logMessage(`[BLE] Batch N error: ${err.message || err}`);
    }
  });

  btnBleJournal.addEventListener("click", () => {
    const blob = bleTransport.exportJournalBlob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `bioecho_ble_journal_${Date.now()}.tbraw`;
    a.click();
    URL.revokeObjectURL(url);
    logMessage(`[BLE] Downloaded ${bleTransport.journalPackets.length} raw packets.`);
  });

  // ── Replay & Simulator ─────────────────────────────────────────────────────
  function parseFiveColumnRawCsv(text) {
    const lines = text.split(/\r?\n/);
    const left = [];
    const right = [];
    let headerCols = null;
    let idxL = 3, idxR = 4;

    for (const rawLine of lines) {
      const line = rawLine.trim();
      if (!line || line.startsWith("#")) continue;
      const parts = line.split(",");
      if (!headerCols) {
        headerCols = parts.map((s) => s.trim());
        const foundL = headerCols.indexOf("raw_adc_left");
        const foundR = headerCols.indexOf("raw_adc_right");
        if (foundL !== -1 && foundR !== -1) {
          idxL = foundL;
          idxR = foundR;
        }
        continue;
      }
      const vL = parseFloat(parts[idxL]);
      const vR = parseFloat(parts[idxR]);
      if (!Number.isNaN(vL) && !Number.isNaN(vR)) {
        left.push(vL);
        right.push(vR);
      }
    }
    return { left, right };
  }

  inpReplayCsv.addEventListener("change", async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const text = await file.text();
    const parsed = parseFiveColumnRawCsv(text);
    replayLeft = parsed.left;
    replayRight = parsed.right;
    replayIdx = 0;
    valReplayProgress.textContent = `0 / ${replayLeft.length.toLocaleString()}`;
    logMessage(`Loaded ${file.name}: ${replayLeft.length.toLocaleString()} samples (${(replayLeft.length / 500).toFixed(1)} s)`);
    if (isWorkerReady && replayLeft.length > 0) {
      btnStartReplay.disabled = false;
      btnFastParity.disabled = false;
    }
  });

  function stopAllStreams() {
    if (replayTimer) { clearInterval(replayTimer); replayTimer = null; }
    if (simTimer) { clearInterval(simTimer); simTimer = null; }
    simActive = false;
    btnStop.disabled = true;
    btnStartCalib.disabled = !bleTransport.connected;
    btnSimulate.disabled = !isWorkerReady;
    if (isWorkerReady && replayLeft.length > 0) {
      btnStartReplay.disabled = false;
      btnFastParity.disabled = false;
    }
  }

  btnStop.addEventListener("click", () => {
    stopAllStreams();
    valStreamStatus.textContent = "STOPPED";
    if (isWorkerReady && workerSessionInitialized) {
      worker.postMessage({ type: "finalize_session" });
    }
    workerSessionInitialized = false;
  });

  btnStartReplay.addEventListener("click", () => {
    if (!isWorkerReady || replayLeft.length === 0) return;
    stopAllStreams();
    activeSourceMode = "replay";
    workerSessionInitialized = false;
    resetWaveRing();
    replayIdx = 0;
    ensureWorkerSession("replay");

    const speed = parseInt(selReplaySpeed.value, 10) || 1;
    suppressBorgPrompts = speed > 1;
    const samplesPerTick = 50 * speed;
    valStreamStatus.textContent = `REPLAY ${speed}x`;
    btnStop.disabled = false;
    btnStartReplay.disabled = true;

    replayTimer = setInterval(() => {
      if (replayIdx >= replayLeft.length) {
        stopAllStreams();
        valStreamStatus.textContent = "REPLAY DONE";
        worker.postMessage({ type: "finalize_session" });
        workerSessionInitialized = false;
        return;
      }
      const end = Math.min(replayIdx + samplesPerTick, replayLeft.length);
      const chunkL = new Float64Array(replayLeft.slice(replayIdx, end));
      const chunkR = new Float64Array(replayRight.slice(replayIdx, end));
      replayIdx = end;
      totalSampleCount += chunkL.length;
      valReplayProgress.textContent = `${replayIdx.toLocaleString()} / ${replayLeft.length.toLocaleString()}`;
      postChunkToWorker(chunkL, chunkR, true);
    }, 100);
  });

  btnFastParity.addEventListener("click", () => {
    if (!isWorkerReady || replayLeft.length === 0) return;
    valStreamStatus.textContent = "RUNNING PARITY...";
    suppressBorgPrompts = true;
    worker.postMessage({
      type: "run_parity_replay",
      left_samples: replayLeft,
      right_samples: replayRight,
      epoch_duration_s: parseInt(selEpochSec.value, 10) || CFG.PROD_EPOCH_DURATION_S,
      ref_rms_left: parseFloat(inpCalibL.value) || 1.0,
      ref_rms_right: parseFloat(inpCalibR.value) || 1.0,
      chunk_size: CFG.DEFAULT_REPLAY_CHUNK_SIZE
    });
  });

  btnSimulate.addEventListener("click", () => {
    if (!isWorkerReady) return;
    stopAllStreams();
    activeSourceMode = "sim";
    workerSessionInitialized = false;
    resetWaveRing();
    ensureWorkerSession("sim");

    simActive = true;
    valStreamStatus.textContent = "SIMULATING 500HZ";
    btnStop.disabled = false;
    btnStartCalib.disabled = false;

    simTimer = setInterval(() => {
      const n = 50;
      const cL = new Float64Array(n);
      const cR = new Float64Array(n);
      for (let i = 0; i < n; i++) {
        const t = (totalSampleCount + i) / 500.0;
        const burst = calibActive ? 2.5 : 1.0;
        cL[i] = 11350 + burst * (180.0 * Math.sin(2 * Math.PI * 16 * t) + 25.0 * Math.sin(2 * Math.PI * 50 * t));
        cR[i] = 11250 + burst * (140.0 * Math.sin(2 * Math.PI * 20 * t) + 25.0 * Math.sin(2 * Math.PI * 50 * t));
      }
      feedCalibrationSamples(cL, cR);
      totalSampleCount += n;
      postChunkToWorker(cL, cR, true);
    }, 100);
  });

  btnBenchmark.addEventListener("click", () => {
    if (!isWorkerReady) return;
    btnBenchmark.disabled = true;
    progressTrack.style.display = "block";
    progressBar.style.width = "5%";
    worker.postMessage({ type: "run_benchmark", iterations: 500, chunk_sizes: [10, 25] });
  });

  btnDlFeatures.addEventListener("click", () => {
    if (completedEpochRows.length === 0) return;
    const cols = Object.keys(completedEpochRows[0]);
    const lines = [cols.join(",")];
    for (const row of completedEpochRows) {
      lines.push(cols.map((c) => row[c] ?? "").join(","));
    }
    const blob = new Blob([lines.join("\n")], { type: "text/csv" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `bioecho_${activeUsername || "session"}_${Date.now()}_features.csv`;
    a.click();
    URL.revokeObjectURL(url);
  });

  // Expose parity hook used by automated browser verification (test_browser_pyodide_parity.py)
  window.__runPyodideParityFromArrays = (leftArr, rightArr, epochSec, refL, refR, chunkSize = 10) => {
    return new Promise((resolve) => {
      pendingParityResolver = resolve;
      suppressBorgPrompts = true;
      worker.postMessage({
        type: "run_parity_replay",
        left_samples: leftArr,
        right_samples: rightArr,
        epoch_duration_s: epochSec,
        ref_rms_left: refL,
        ref_rms_right: refR,
        chunk_size: chunkSize
      });
    });
  };
});
