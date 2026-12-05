// web_demo/app.js — Layer 3 Pyodide Pipeline + Layer 4 Web Bluetooth Connector

document.addEventListener("DOMContentLoaded", () => {
  const CFG = window.TB_DEMO_CONFIG;

  const statusDot = document.getElementById("status-dot");
  const statusLabel = document.getElementById("status-label");
  const lagBadge = document.getElementById("badge-processing-lag");
  const logTerminal = document.getElementById("log-terminal");
  const valColdStart = document.getElementById("val-cold-start");
  const valLiveLatency = document.getElementById("val-live-latency");
  const valSamplesProc = document.getElementById("val-samples-proc");
  const valReplayProgress = document.getElementById("val-replay-progress");
  const valEpochsCount = document.getElementById("val-epochs-count");
  const valStreamStatus = document.getElementById("val-stream-status");

  // Layer 4 BLE UI elements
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

  const inpReplayCsv = document.getElementById("inp-replay-csv");
  const selEpochSec = document.getElementById("sel-epoch-sec");
  const selReplaySpeed = document.getElementById("sel-replay-speed");
  const inpCalibL = document.getElementById("inp-calib-l");
  const inpCalibR = document.getElementById("inp-calib-r");

  const btnStartReplay = document.getElementById("btn-start-replay");
  const btnFastParity = document.getElementById("btn-fast-parity");
  const btnSimulate = document.getElementById("btn-simulate-stream");
  const btnStop = document.getElementById("btn-stop-stream");
  const btnBenchmark = document.getElementById("btn-run-benchmark");
  const btnDlFeatures = document.getElementById("btn-dl-features");

  const lblLeftRms = document.getElementById("lbl-left-rms");
  const lblRightRms = document.getElementById("lbl-right-rms");
  const canvasLeft = document.getElementById("canvas-left");
  const canvasRight = document.getElementById("canvas-right");
  const ctxLeft = canvasLeft.getContext("2d");
  const ctxRight = canvasRight.getContext("2d");

  const mComposite = document.getElementById("m-composite");
  const mEindex = document.getElementById("m-eindex");
  const mSuma = document.getElementById("m-suma");
  const mAi = document.getElementById("m-ai");
  const mGaps = document.getElementById("m-gaps");
  const mSlope = document.getElementById("m-slope");
  const tblEpochsBody = document.querySelector("#tbl-epochs tbody");

  const progressTrack = document.getElementById("benchmark-progress-track");
  const progressBar = document.getElementById("benchmark-progress-bar");
  const bench10 = document.getElementById("bench-10");
  const bench25 = document.getElementById("bench-25");
  const benchCold = document.getElementById("bench-cold");

  let isWorkerReady = false;
  let replayLeft = [];
  let replayRight = [];
  let replayIdx = 0;
  let replayTimer = null;
  let simTimer = null;
  let totalSampleCount = 0;
  let chunkIdCounter = 0;
  let completedEpochRows = [];
  let pendingParityResolver = null;

  // Worker queue depth & backpressure tracking (Amendments A6, A7, A8)
  let pendingWorkerChunks = 0;
  let samplesSinceLiveSnapshot = 0;
  let lastBleSessionInitialized = false;

  const visBufferL = new Array(CFG.LIVE_WAVEFORM_SAMPLES).fill(0);
  const visBufferR = new Array(CFG.LIVE_WAVEFORM_SAMPLES).fill(0);

  function logMessage(msg) {
    const time = new Date().toLocaleTimeString();
    const div = document.createElement("div");
    div.style.marginTop = "4px";
    div.textContent = `[${time}] ${msg}`;
    logTerminal.appendChild(div);
    while (logTerminal.children.length > 200) {
      logTerminal.removeChild(logTerminal.firstChild);
    }
    logTerminal.scrollTop = logTerminal.scrollHeight;
  }

  function updateBackpressureBadge() {
    if (pendingWorkerChunks > CFG.WORKER_BACKPRESSURE_QUEUE_MAX) {
      lagBadge.classList.add("active");
    } else if (pendingWorkerChunks <= 1) {
      lagBadge.classList.remove("active");
    }
  }

  function postChunkToWorker(leftFloat64, rightFloat64, transferBuffers = false) {
    if (!isWorkerReady || leftFloat64.length === 0) return;

    samplesSinceLiveSnapshot += leftFloat64.length;
    let doLive = samplesSinceLiveSnapshot >= CFG.LIVE_METRICS_CADENCE_SAMPLES;
    if (doLive && pendingWorkerChunks > CFG.WORKER_BACKPRESSURE_QUEUE_MAX) {
      // Amendment A7: never drop samples; skip live snapshots first when queue backs up
      doLive = false;
      logMessage(`Backpressure (queue=${pendingWorkerChunks}): skipped live snapshot to catch up.`);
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

  function drawWaveform(ctx, canvas, buffer, color) {
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    ctx.strokeStyle = "rgba(255, 255, 255, 0.08)";
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(0, canvas.height / 2);
    ctx.lineTo(canvas.width, canvas.height / 2);
    ctx.stroke();

    ctx.strokeStyle = color;
    ctx.lineWidth = 2;
    ctx.beginPath();
    const sliceWidth = canvas.width / buffer.length;
    const centerY = canvas.height / 2;
    let peak = 4.0;
    for (let i = 0; i < buffer.length; i++) {
      const a = Math.abs(buffer[i]);
      if (a > peak) peak = a;
    }
    const scaleY = (canvas.height * 0.42) / peak;
    let x = 0;
    for (let i = 0; i < buffer.length; i++) {
      const y = centerY - buffer[i] * scaleY;
      if (i === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
      x += sliceWidth;
    }
    ctx.stroke();
  }

  drawWaveform(ctxLeft, canvasLeft, visBufferL, "#00f3ff");
  drawWaveform(ctxRight, canvasRight, visBufferR, "#bc13fe");

  function appendEpochRowToTable(entry) {
    const row = entry.row || entry;
    const incomplete = Boolean(entry.incomplete);
    completedEpochRows.push(row);
    valEpochsCount.textContent = completedEpochRows.length.toLocaleString();
    const tr = document.createElement("tr");
    const fmt = (v, d = 3) => (v === "" || v === null || v === undefined ? "-" : Number(v).toFixed(d));
    tr.innerHTML = [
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
    ].map((x) => `<td>${x}</td>`).join("");
    tblEpochsBody.appendChild(tr);
  }

  function updateLiveMetrics(m) {
    if (!m) return;
    mComposite.textContent = m.composite_score_display.toFixed(2);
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
        statusLabel.textContent = `Pyodide Ready (NumPy ${data.runtime_info.numpy}, SciPy ${data.runtime_info.scipy})`;
        isWorkerReady = true;
        btnBleConnect.disabled = false;
        btnSimulate.disabled = false;
        btnSimulate.classList.remove("btn-disabled");
        btnBenchmark.disabled = false;
        btnBenchmark.classList.remove("btn-disabled");
        if (replayLeft.length > 0) {
          btnStartReplay.disabled = false;
          btnFastParity.disabled = false;
        }
      } else if (data.status === "error") {
        statusDot.classList.add("error");
      }
    } else if (data.type === "chunk_processed") {
      pendingWorkerChunks = Math.max(0, pendingWorkerChunks - 1);
      updateBackpressureBadge();
      valLiveLatency.textContent = `${data.duration_ms.toFixed(2)} ms (q=${pendingWorkerChunks})`;
      valSamplesProc.textContent = (data.session_sample_count || totalSampleCount).toLocaleString();

      if (data.left_filtered && data.left_filtered.length > 0) {
        visBufferL.push(...data.left_filtered);
        visBufferR.push(...data.right_filtered);
        if (visBufferL.length > CFG.LIVE_WAVEFORM_SAMPLES) {
          visBufferL.splice(0, visBufferL.length - CFG.LIVE_WAVEFORM_SAMPLES);
          visBufferR.splice(0, visBufferR.length - CFG.LIVE_WAVEFORM_SAMPLES);
        }
        drawWaveform(ctxLeft, canvasLeft, visBufferL, "#00f3ff");
        drawWaveform(ctxRight, canvasRight, visBufferR, "#bc13fe");
      }

      if (data.live_metrics) updateLiveMetrics(data.live_metrics);
      if (data.completed_epochs && data.completed_epochs.length > 0) {
        for (const ep of data.completed_epochs) {
          appendEpochRowToTable(ep);
          if (bleTransport) bleTransport.assembler.clearEpochIncompleteFlag();
          logMessage(`Epoch #${ep.row.epoch_index} completed (composite=${ep.row.composite_score}${ep.incomplete ? ", INCOMPLETE" : ""})`);
        }
      }
    } else if (data.type === "session_finalized") {
      if (data.result?.final_epoch) {
        appendEpochRowToTable(data.result.final_epoch);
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
      logMessage(`Benchmark done: 10-sample=${bench10.textContent} | 25-sample=${bench25.textContent}`);
      setTimeout(() => { progressTrack.style.display = "none"; }, 1200);
      btnBenchmark.disabled = false;
      btnBenchmark.classList.remove("btn-disabled");
    } else if (data.type === "parity_replay_complete") {
      tblEpochsBody.innerHTML = "";
      completedEpochRows = [];
      for (const row of data.rows) appendEpochRowToTable({ row, incomplete: false });
      valStreamStatus.textContent = "PARITY DONE";
      logMessage(`Batch parity completed ${data.n_samples.toLocaleString()} samples in ${data.duration_ms.toFixed(0)} ms (${data.rows.length} epochs).`);
      if (pendingParityResolver) {
        pendingParityResolver(data);
        pendingParityResolver = null;
      }
    } else if (data.type === "error") {
      logMessage(`[Error] ${data.message}`);
    }
  };

  // ── Layer 4 BLE Transport Wiring ───────────────────────────────────────────
  const bleTransport = new window.TBBleTransport(CFG, {
    onLog: (m) => logMessage(`[BLE] ${m}`),
    onConnectionChange: ({ connected, canReconnect, deviceName }) => {
      bleConnBadge.textContent = connected ? `CONNECTED: ${deviceName}` : "DISCONNECTED";
      btnBleStart.disabled = !connected;
      btnBleStop.disabled = !connected;
      btnBleSetBatch.disabled = !connected;
      btnBleReconnect.disabled = connected || !canReconnect;
      btnBleJournal.disabled = bleTransport.journalPackets.length === 0;
      if (connected) {
        valStreamStatus.textContent = "BLE CONNECTED";
      } else {
        valStreamStatus.textContent = "BLE DISCONNECTED";
      }
    },
    onStatus: (st) => {
      const modeNames = { 0: "TEST_RAMP", 1: "ADC_DMA", 2: "ADC_TIMER" };
      lblBleMtu.textContent = `MTU: ${st.mtu} | N=${st.batchSize} | Mode: ${modeNames[st.acqMode] ?? st.acqMode}`;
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
      if (batch.resetFiltersBefore) {
        worker.postMessage({ type: "reset_filters", mark_epoch_incomplete: true });
      }
      if (batch.sampleCount > 0) {
        totalSampleCount += batch.sampleCount;
        postChunkToWorker(batch.left, batch.right, true);
      }
    }
  });

  function initBleWorkerSession() {
    if (lastBleSessionInitialized) return;
    stopAllStreams();
    tblEpochsBody.innerHTML = "";
    completedEpochRows = [];
    totalSampleCount = 0;
    samplesSinceLiveSnapshot = 0;
    pendingWorkerChunks = 0;
    const epochSec = parseInt(selEpochSec.value, 10) || CFG.DEMO_EPOCH_DURATION_S;
    const refL = parseFloat(inpCalibL.value) || 1.0;
    const refR = parseFloat(inpCalibR.value) || 1.0;
    worker.postMessage({
      type: "init_session",
      epoch_duration_s: epochSec,
      ref_rms_left: refL,
      ref_rms_right: refR
    });
    lastBleSessionInitialized = true;
  }

  btnBleConnect.addEventListener("click", async () => {
    try {
      lastBleSessionInitialized = false;
      bleTransport.clearJournal();
      initBleWorkerSession();
      await bleTransport.connect(false);
    } catch (err) {
      logMessage(`[BLE] Connect failed: ${err.message || err}`);
    }
  });

  btnBleReconnect.addEventListener("click", async () => {
    try {
      await bleTransport.reconnect();
    } catch (err) {
      logMessage(`[BLE] Reconnect failed: ${err.message || err}`);
    }
  });

  btnBleStart.addEventListener("click", async () => {
    try {
      initBleWorkerSession();
      await bleTransport.startStream();
    } catch (err) {
      logMessage(`[BLE] START error: ${err.message || err}`);
    }
  });

  btnBleStop.addEventListener("click", async () => {
    try {
      await bleTransport.stopStream();
      worker.postMessage({ type: "finalize_session" });
      lastBleSessionInitialized = false;
    } catch (err) {
      logMessage(`[BLE] STOP error: ${err.message || err}`);
    }
  });

  btnBleSetBatch.addEventListener("click", async () => {
    try {
      await bleTransport.setBatchSize(inpBleBatch.value);
    } catch (err) {
      logMessage(`[BLE] SET_BATCH_SIZE error: ${err.message || err}`);
    }
  });

  btnBleJournal.addEventListener("click", () => {
    const blob = bleTransport.exportJournalBlob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `tb_ble_journal_${Date.now()}.tbraw`;
    a.click();
    URL.revokeObjectURL(url);
    logMessage(`[BLE] Exported ${bleTransport.journalPackets.length} raw packets.`);
  });

  // ── Layer 3 Replay & Simulator ─────────────────────────────────────────────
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
    valStreamStatus.textContent = "STOPPED";
    btnStop.disabled = true;
    btnStop.classList.add("btn-disabled");
    btnSimulate.disabled = !isWorkerReady;
    if (isWorkerReady && replayLeft.length > 0) {
      btnStartReplay.disabled = false;
      btnFastParity.disabled = false;
    }
  }

  btnStop.addEventListener("click", () => {
    stopAllStreams();
    worker.postMessage({ type: "finalize_session" });
  });

  btnStartReplay.addEventListener("click", () => {
    if (!isWorkerReady || replayLeft.length === 0) return;
    stopAllStreams();
    tblEpochsBody.innerHTML = "";
    completedEpochRows = [];
    replayIdx = 0;
    totalSampleCount = 0;
    samplesSinceLiveSnapshot = 0;
    pendingWorkerChunks = 0;
    chunkIdCounter = 0;

    const epochSec = parseInt(selEpochSec.value, 10) || CFG.DEMO_EPOCH_DURATION_S;
    const speed = parseInt(selReplaySpeed.value, 10) || 1;
    const refL = parseFloat(inpCalibL.value) || 1.0;
    const refR = parseFloat(inpCalibR.value) || 1.0;

    worker.postMessage({
      type: "init_session",
      epoch_duration_s: epochSec,
      ref_rms_left: refL,
      ref_rms_right: refR
    });

    const samplesPerTick = 50 * speed; // 100 ms chunks at 1x (A6)
    const tickMs = 100;

    valStreamStatus.textContent = `REPLAY ${speed}x`;
    btnStop.disabled = false;
    btnStop.classList.remove("btn-disabled");
    btnStartReplay.disabled = true;

    replayTimer = setInterval(() => {
      if (replayIdx >= replayLeft.length) {
        stopAllStreams();
        valStreamStatus.textContent = "REPLAY DONE";
        worker.postMessage({ type: "finalize_session" });
        return;
      }
      const end = Math.min(replayIdx + samplesPerTick, replayLeft.length);
      const chunkL = new Float64Array(replayLeft.slice(replayIdx, end));
      const chunkR = new Float64Array(replayRight.slice(replayIdx, end));
      replayIdx = end;
      totalSampleCount += chunkL.length;

      valReplayProgress.textContent = `${replayIdx.toLocaleString()} / ${replayLeft.length.toLocaleString()}`;
      postChunkToWorker(chunkL, chunkR, true);
    }, tickMs);
  });

  btnFastParity.addEventListener("click", () => {
    if (!isWorkerReady || replayLeft.length === 0) return;
    valStreamStatus.textContent = "RUNNING PARITY...";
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
    tblEpochsBody.innerHTML = "";
    completedEpochRows = [];
    totalSampleCount = 0;
    samplesSinceLiveSnapshot = 0;
    pendingWorkerChunks = 0;
    chunkIdCounter = 0;
    worker.postMessage({
      type: "init_session",
      epoch_duration_s: parseInt(selEpochSec.value, 10) || CFG.DEMO_EPOCH_DURATION_S,
      ref_rms_left: parseFloat(inpCalibL.value) || 100.0,
      ref_rms_right: parseFloat(inpCalibR.value) || 100.0
    });
    valStreamStatus.textContent = "SIMULATING 500HZ";
    btnStop.disabled = false;
    btnStop.classList.remove("btn-disabled");
    simTimer = setInterval(() => {
      const n = 50;
      const cL = new Float64Array(n);
      const cR = new Float64Array(n);
      for (let i = 0; i < n; i++) {
        const t = (totalSampleCount + i) / 500.0;
        cL[i] = 180.0 * Math.sin(2 * Math.PI * 16 * t) + 25.0 * Math.sin(2 * Math.PI * 50 * t);
        cR[i] = 140.0 * Math.sin(2 * Math.PI * 20 * t) + 25.0 * Math.sin(2 * Math.PI * 50 * t);
      }
      totalSampleCount += n;
      postChunkToWorker(cL, cR, true);
    }, 100);
  });

  btnBenchmark.addEventListener("click", () => {
    if (!isWorkerReady) return;
    btnBenchmark.disabled = true;
    btnBenchmark.classList.add("btn-disabled");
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
    a.download = `demo_session_${Date.now()}_features.csv`;
    a.click();
    URL.revokeObjectURL(url);
  });

  window.__runPyodideParityFromArrays = (leftArr, rightArr, epochSec, refL, refR, chunkSize = 10) => {
    return new Promise((resolve) => {
      pendingParityResolver = resolve;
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
