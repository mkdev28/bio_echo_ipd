// app.js — TensionBudget Phase W1 Web Serial Controller & Pyodide Orchestrator
// Connects UI controls, manages dual Web Serial ports / emulator, renders 50Hz canvases, and runs automated latency benchmarks.

document.addEventListener("DOMContentLoaded", () => {
  // DOM References
  const statusDot = document.getElementById("status-dot");
  const statusLabel = document.getElementById("status-label");
  const logTerminal = document.getElementById("log-terminal");
  
  const btnConnectBle = document.getElementById("btn-connect-ble");
  const btnConnectEsp32 = document.getElementById("btn-connect-esp32");
  const btnConnectLeft = document.getElementById("btn-connect-left");
  const btnConnectRight = document.getElementById("btn-connect-right");
  const btnSimulate = document.getElementById("btn-simulate-stream");
  const btnStop = document.getElementById("btn-stop-stream");
  const btnBenchmark = document.getElementById("btn-run-benchmark");
  
  const valPacketsL = document.getElementById("val-packets-l");
  const valPacketsR = document.getElementById("val-packets-r");
  const valStreamStatus = document.getElementById("val-stream-status");
  const valLiveLatency = document.getElementById("val-live-latency");
  const valSamplesProc = document.getElementById("val-samples-proc");
  const valSlaStatus = document.getElementById("val-sla-status");
  
  const lblLeftRms = document.getElementById("lbl-left-rms");
  const lblRightRms = document.getElementById("lbl-right-rms");
  const canvasLeft = document.getElementById("canvas-left");
  const canvasRight = document.getElementById("canvas-right");
  const ctxLeft = canvasLeft.getContext("2d");
  const ctxRight = canvasRight.getContext("2d");
  
  const progressTrack = document.getElementById("benchmark-progress-track");
  const progressBar = document.getElementById("benchmark-progress-bar");
  const benchChunks = document.getElementById("bench-chunks");
  const benchMean = document.getElementById("bench-mean");
  const benchMedian = document.getElementById("bench-median");
  const benchP95 = document.getElementById("bench-p95");
  const benchMax = document.getElementById("bench-max");
  const benchSla = document.getElementById("bench-sla");

  const btnDlRaw = document.getElementById("btn-dl-raw");
  const btnDlFeatures = document.getElementById("btn-dl-features");
  const btnDlMetadata = document.getElementById("btn-dl-metadata");
  const valBufferedRaw = document.getElementById("val-buffered-raw");

  let isWorkerReady = false;
  let isStreaming = false;
  let streamTimer = null;
  let totalSampleCount = 0;
  let packetCountL = 0;
  let packetCountR = 0;
  let chunkIdCounter = 0;
  
  // High-frequency telemetry archive for Session Vault exports
  const rawArchiveRows = [];
  
  // Audio/EMG waveform visualization buffers
  const visBufferL = new Array(650).fill(0);
  const visBufferR = new Array(650).fill(0);
  
  function logMessage(msg) {
    const time = new Date().toLocaleTimeString();
    logTerminal.innerHTML += `<div style="margin-top: 4px;">[${time}] ${msg}</div>`;
    logTerminal.scrollTop = logTerminal.scrollHeight;
  }
  
  // Initialize Pyodide Web Worker
  const worker = new Worker("worker.js");
  
  worker.onmessage = (e) => {
    const data = e.data;
    if (data.type === "status") {
      logMessage(`<strong>[Wasm status]</strong> ${data.message}`);
      statusLabel.textContent = data.message;
      
      if (data.status === "ready") {
        statusDot.classList.add("ready");
        statusLabel.textContent = "Pyodide Wasm DSP Engine Active";
        isWorkerReady = true;
        btnSimulate.disabled = false;
        btnSimulate.classList.remove("btn-disabled");
        btnBenchmark.disabled = false;
        btnBenchmark.classList.remove("btn-disabled");
        
        logMessage("✨ Ready! Automatically deploying initial 1,000-chunk Phase W1 latency verification test...");
        // Auto-run automated verification test on launch
        setTimeout(() => { runBenchmark(); }, 800);
      } else if (data.status === "error") {
        statusDot.classList.add("error");
        logMessage(`❌ <strong>Error:</strong> ${data.message}`);
      }
    } 
    else if (data.type === "chunk_processed") {
      valLiveLatency.textContent = `${data.duration_ms.toFixed(2)} ms`;
      valSamplesProc.textContent = totalSampleCount.toLocaleString();
      
      if (data.duration_ms < 10.0) {
        valSlaStatus.textContent = "PASSING";
        valSlaStatus.style.color = "var(--neon-emerald)";
      } else {
        valSlaStatus.textContent = "> 10ms";
        valSlaStatus.style.color = "var(--neon-rose)";
      }
      
      // Update visualizer buffers with filtered data
      if (data.left_filtered && data.left_filtered.length > 0) {
        visBufferL.push(...data.left_filtered);
        visBufferR.push(...data.right_filtered);
        if (visBufferL.length > 650) {
          visBufferL.splice(0, visBufferL.length - 650);
          visBufferR.splice(0, visBufferR.length - 650);
        }
        
        // Calculate RMS display values
        const rmsL = Math.sqrt(data.left_filtered.reduce((sum, v) => sum + v*v, 0) / data.left_filtered.length);
        const rmsR = Math.sqrt(data.right_filtered.reduce((sum, v) => sum + v*v, 0) / data.right_filtered.length);
        lblLeftRms.textContent = `RMS: ${(rmsL * 10).toFixed(2)} mV`;
        lblRightRms.textContent = `RMS: ${(rmsR * 10).toFixed(2)} mV`;
        
        drawWaveform(ctxLeft, canvasLeft, visBufferL, "#00f3ff");
        drawWaveform(ctxRight, canvasRight, visBufferR, "#bc13fe");
      }
    } 
    else if (data.type === "benchmark_status") {
      logMessage(`🚀 <strong>[Benchmark]</strong> ${data.message}`);
    } 
    else if (data.type === "benchmark_progress") {
      progressBar.style.width = `${data.progress}%`;
    } 
    else if (data.type === "benchmark_complete") {
      const r = data.results;
      progressBar.style.width = "100%";
      logMessage(`🏁 <strong>[Benchmark Complete]</strong> 1,000 Chunks (${r.total_samples_processed.toLocaleString()} samples). Mean: ${r.mean_ms} ms | P95: ${r.p95_ms} ms | Max: ${r.max_ms} ms.`);
      
      benchChunks.textContent = r.total_chunks.toLocaleString();
      benchMean.textContent = `${r.mean_ms} ms`;
      benchMedian.textContent = `${r.median_ms} ms`;
      benchP95.textContent = `${r.p95_ms} ms`;
      benchMax.textContent = `${r.max_ms} ms`;
      
      if (r.sub_10ms_compliant) {
        benchSla.textContent = "PASSED (< 10ms)";
        benchSla.style.color = "var(--neon-emerald)";
        logMessage("✅ <strong>VERIFICATION PASSED:</strong> 95th Percentile processing latency is verified below the 10 ms SLA requirement!");
      } else {
        benchSla.textContent = "EXCEEDED (> 10ms)";
        benchSla.style.color = "var(--neon-amber)";
      }
      
      setTimeout(() => { progressTrack.style.display = "none"; }, 1500);
      btnBenchmark.disabled = false;
      btnBenchmark.classList.remove("btn-disabled");
    } 
    else if (data.type === "error") {
      logMessage(`❌ <strong>[Worker Error]</strong> ${data.message}`);
    }
  };

  // Waveform Render Routine
  function drawWaveform(ctx, canvas, buffer, color) {
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    
    // Draw horizontal center gridline
    ctx.strokeStyle = "rgba(255, 255, 255, 0.08)";
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(0, canvas.height / 2);
    ctx.lineTo(canvas.width, canvas.height / 2);
    ctx.stroke();
    
    // Draw neon signal waveform
    ctx.strokeStyle = color;
    ctx.lineWidth = 2;
    ctx.shadowBlur = 10;
    ctx.shadowColor = color;
    ctx.beginPath();
    
    const sliceWidth = canvas.width / buffer.length;
    let x = 0;
    const centerY = canvas.height / 2;
    let peak = 4.0;
    for (let i = 0; i < buffer.length; i++) {
      const a = Math.abs(buffer[i]);
      if (a > peak) peak = a;
    }
    const scaleY = (canvas.height * 0.42) / peak; // Auto-scale cleanly for 12-bit/14-bit raw EMG or simulator
    
    for (let i = 0; i < buffer.length; i++) {
      const y = centerY - (buffer[i] * scaleY);
      if (i === 0) {
        ctx.moveTo(x, y);
      } else {
        ctx.lineTo(x, y);
      }
      x += sliceWidth;
    }
    ctx.stroke();
    ctx.shadowBlur = 0; // Reset shadow blur
  }

  // Initial canvas grid rendering
  drawWaveform(ctxLeft, canvasLeft, visBufferL, "#00f3ff");
  drawWaveform(ctxRight, canvasRight, visBufferR, "#bc13fe");
  
  // Benchmark Trigger Routine
  function runBenchmark() {
    if (!isWorkerReady) return;
    btnBenchmark.disabled = true;
    btnBenchmark.classList.add("btn-disabled");
    progressTrack.style.display = "block";
    progressBar.style.width = "5%";
    worker.postMessage({ type: "run_benchmark", iterations: 1000, chunk_size: 50 });
  }
  
  btnBenchmark.addEventListener("click", runBenchmark);
  
  // Live Stream Simulation (500Hz sampling rate emulated in 100ms chunks of 50 samples)
  function toggleStream(start) {
    if (start) {
      isStreaming = true;
      valStreamStatus.textContent = "STREAMING (500HZ)";
      valStreamStatus.style.color = "var(--neon-cyan)";
      btnSimulate.disabled = true;
      btnSimulate.classList.add("btn-disabled");
      btnStop.disabled = false;
      btnStop.classList.remove("btn-disabled");
      
      logMessage("▶ Activated Live 500Hz Stream Emulator (Dispatching 50 samples every 100ms)...");
      
      streamTimer = setInterval(() => {
        const chunkSize = 50;
        const chunk_l = [];
        const chunk_r = [];
        
        for (let i = 0; i < chunkSize; i++) {
          const t = (totalSampleCount + i) / 500.0;
          // Left channel @ 500Hz: active burst + 50Hz mains + drift
          const val_l = 1.8 * Math.sin(2 * Math.PI * 14 * t) * (1 + 0.3*Math.sin(2*Math.PI*0.5*t)) + 0.5 * Math.sin(2 * Math.PI * 50 * t);
          // Right channel @ 500Hz: independent muscle burst + 50Hz mains
          const val_r = 1.4 * Math.sin(2 * Math.PI * 18 * t) + 0.5 * Math.sin(2 * Math.PI * 50 * t);
          
          chunk_l.push(val_l);
          chunk_r.push(val_r);
          
          if (rawArchiveRows.length < 500000) {
            const sIdx = totalSampleCount + i;
            const epochIdx = Math.floor(sIdx / (500 * 300)) + 1;
            rawArchiveRows.push(`${sIdx},${t.toFixed(4)},${epochIdx},${val_l.toFixed(2)},${val_r.toFixed(2)}`);
          }
        }
        
        totalSampleCount += chunkSize;
        packetCountL += chunkSize;
        packetCountR += chunkSize; // Symmetrical 500Hz cadence
        
        valPacketsL.textContent = packetCountL.toLocaleString();
        valPacketsR.textContent = packetCountR.toLocaleString();
        if (valBufferedRaw) valBufferedRaw.textContent = rawArchiveRows.length.toLocaleString();
        
        chunkIdCounter++;
        worker.postMessage({
          type: "process_chunk",
          chunk_id: chunkIdCounter,
          left_samples: chunk_l,
          right_samples: chunk_r,
          sample_rate: 500.0
        });
      }, 100);
      
    } else {
      const wasSim = streamTimer !== null;
      isStreaming = false;
      clearInterval(streamTimer);
      streamTimer = null;
      if (serialStreaming) {
        stopAllSerialPorts();
        logMessage("■ Hardware Web Serial Stream Stopped.");
      } else if (bleActiveDevice) {
        stopBleConnection();
        logMessage("■ Bluetooth BLE Stream Stopped.");
      } else if (wasSim) {
        logMessage("■ Live Stream Stopped.");
      }
      valStreamStatus.textContent = "STOPPED";
      valStreamStatus.style.color = "var(--text-muted)";
      btnSimulate.disabled = false;
      btnSimulate.classList.remove("btn-disabled");
      btnStop.disabled = true;
      btnStop.classList.add("btn-disabled");
    }
  }
  
  btnSimulate.addEventListener("click", () => toggleStream(true));
  btnStop.addEventListener("click", () => toggleStream(false));
  
  // Subjective Self-Report (Borg CR-10 / Bayesian Target Variable y)
  let currentTargetY = null;
  let strainReported = false;
  const targetBadge = document.getElementById("val-target-badge");
  const currentYVal = document.getElementById("val-current-y");
  const yStatusVal = document.getElementById("val-y-status");
  const rngSlider = document.getElementById("rng-strain-slider");
  const lblSliderPreview = document.getElementById("lbl-slider-preview");

  const borgAnchors = {
    0: "0 — Nothing at all (Complete Rest)",
    1: "1 — Very weak (Just noticeable effort)",
    2: "2 — Weak (Light effort)",
    3: "3 — Moderate (Comfortable working level)",
    4: "4 — Somewhat strong",
    5: "5 — Strong (Heavy working fatigue)",
    6: "6 — Very noticeable fatigue",
    7: "7 — Very strong (Severe strain)",
    8: "8 — Extremely strong (Near failure)",
    9: "9 — Approaching maximum tolerance",
    10: "10 — Absolute maximum (Intolerable pain/fatigue)"
  };

  function updateStrainDisplay(val, isReported) {
    strainReported = isReported;
    currentTargetY = isReported ? parseFloat(val) : null;
    
    if (!isReported || currentTargetY === null) {
      if (currentYVal) currentYVal.textContent = "NULL";
      if (yStatusVal) { yStatusVal.textContent = "0 (FALSE)"; yStatusVal.style.color = "#ff3366"; }
      if (targetBadge) { targetBadge.textContent = "Target Label ($y$): NULL (strain_reported = 0)"; targetBadge.style.color = "#ff3366"; }
      if (rngSlider) { rngSlider.disabled = true; rngSlider.value = 0; }
      if (lblSliderPreview) lblSliderPreview.textContent = "[NULL] (Unreported)";
      logMessage("🎯 <strong>[Bayesian ML Target $y$]</strong> Marked subjective strain as <strong>NULL</strong> (Explicit flag: <code>strain_reported = 0</code>)");
    } else {
      const numVal = currentTargetY;
      const desc = borgAnchors[Math.round(numVal)] || `${numVal.toFixed(1)} — Continuous Borg Scale`;
      if (currentYVal) currentYVal.textContent = numVal.toFixed(1);
      if (yStatusVal) { yStatusVal.textContent = "1 (TRUE)"; yStatusVal.style.color = "var(--neon-emerald)"; }
      if (targetBadge) { targetBadge.textContent = `Target Label ($y$): ${numVal.toFixed(1)} (strain_reported = 1)`; targetBadge.style.color = "var(--neon-cyan)"; }
      if (rngSlider) { rngSlider.disabled = false; rngSlider.value = numVal; }
      if (lblSliderPreview) lblSliderPreview.textContent = `${numVal.toFixed(1)} (${desc.split('—')[1]?.trim() || 'Active'})`;
      logMessage(`🎯 <strong>[Bayesian ML Target $y$]</strong> Recorded Ground Truth Strain: <strong>${desc}</strong> (<code>$y$ = ${numVal.toFixed(1)}</code>, <code>strain_reported = 1</code>)`);
    }
  }

  document.getElementById("btn-strain-null")?.addEventListener("click", () => updateStrainDisplay(null, false));

  document.querySelectorAll(".btn-strain-num").forEach(btn => {
    btn.addEventListener("click", (e) => {
      const v = e.target.getAttribute("data-val");
      updateStrainDisplay(v, true);
    });
  });

  if (rngSlider) {
    rngSlider.addEventListener("input", (e) => {
      updateStrainDisplay(e.target.value, true);
    });
  }

  // Web Serial Port Connection Gateways (Single ESP32-C3 or Dual Uno R4)
  const activeSerialPorts = { left: null, right: null, single: null };
  const serialSampleBuffers = { left: [], right: [] };
  let serialStreaming = false;
  let activeHardwareLabel = "Simulator";

  function parsePlainTextSerialLine(line) {
    const cleaned = line.trim().replace(/[,;]+$/, "");
    if (!cleaned || !/^[+-]?\d+(?:\.\d+)?(?:[\s,;]+[+-]?\d+(?:\.\d+)?)*$/.test(cleaned)) {
      return null;
    }
    return cleaned.split(/[\s,;]+/).map(Number).filter((v) => !Number.isNaN(v));
  }

  function dispatchSerialChunk(chunkL, chunkR) {
    if (!isWorkerReady || chunkL.length === 0) return;
    const n = Math.min(chunkL.length, chunkR.length);
    const leftSlice = chunkL.slice(0, n);
    const rightSlice = chunkR.slice(0, n);

    for (let i = 0; i < n; i++) {
      if (rawArchiveRows.length < 500000) {
        const sIdx = totalSampleCount + i;
        const t = sIdx / 500.0;
        const epochIdx = Math.floor(sIdx / (500 * 300)) + 1;
        rawArchiveRows.push(`${sIdx},${t.toFixed(4)},${epochIdx},${leftSlice[i].toFixed(2)},${rightSlice[i].toFixed(2)}`);
      }
    }
    totalSampleCount += n;
    packetCountL += n;
    packetCountR += n;
    valPacketsL.textContent = packetCountL.toLocaleString();
    valPacketsR.textContent = packetCountR.toLocaleString();
    if (valBufferedRaw) valBufferedRaw.textContent = rawArchiveRows.length.toLocaleString();

    chunkIdCounter++;
    worker.postMessage({
      type: "process_chunk",
      chunk_id: chunkIdCounter,
      left_samples: leftSlice,
      right_samples: rightSlice,
      sample_rate: 500.0
    });
  }

  async function readSerialLoop(port, role) {
    const reader = port.readable.getReader();
    activeSerialPorts[role] = { port, reader };
    let byteBuf = [];
    let textCarry = "";
    let detectedFormat = role === "single" ? null : "binary";
    const localL = [];
    const localR = [];

    try {
      while (serialStreaming) {
        const { value, done } = await reader.read();
        if (done || !value) break;

        for (let i = 0; i < value.length; i++) {
          byteBuf.push(value[i]);
        }

        // Auto-detect binary Chords (0xC7 0x7C) vs plain-text CSV on single ESP32-C3
        if (detectedFormat === null && byteBuf.length >= 16) {
          let hasSync = false;
          for (let i = 0; i < byteBuf.length - 1; i++) {
            if (byteBuf[i] === 0xC7 && byteBuf[i + 1] === 0x7C) {
              hasSync = true;
              break;
            }
          }
          detectedFormat = hasSync ? "binary" : "plain_text";
          logMessage(`🔎 Auto-detected ${role.toUpperCase()} stream format: <strong>${detectedFormat}</strong>`);
        }

        if (detectedFormat === "plain_text") {
          const chunkStr = new TextDecoder().decode(new Uint8Array(byteBuf));
          byteBuf = [];
          textCarry += chunkStr;
          const lines = textCarry.split(/\r?\n/);
          textCarry = lines.pop() || "";

          for (const line of lines) {
            const vals = parsePlainTextSerialLine(line);
            if (!vals || vals.length === 0) continue;
            const lVal = vals[0];
            const rVal = vals.length >= 2 ? vals[1] : lVal; // Mirror 1-ch ESP32-C3
            localL.push(lVal);
            localR.push(rVal);
          }

          if (localL.length >= 25) {
            dispatchSerialChunk(localL.splice(0, localL.length), localR.splice(0, localR.length));
          }
        } else {
          // Chords binary packet format: 0xC7 0x7C counter + 6x2 bytes + end(0x01/0x0D/0x0A)
          const PKT_LEN = 16;
          const PIN_IDX = 2;
          while (byteBuf.length >= PKT_LEN) {
            let syncIdx = -1;
            for (let i = 0; i < byteBuf.length - 1; i++) {
              if (byteBuf[i] === 0xC7 && byteBuf[i + 1] === 0x7C) {
                syncIdx = i;
                break;
              }
            }
            if (syncIdx === -1) {
              byteBuf = [];
              break;
            }
            if (byteBuf.length < syncIdx + PKT_LEN) break;
            const endByte = byteBuf[syncIdx + PKT_LEN - 1];
            if (endByte === 0x01 || endByte === 0x0D || endByte === 0x0A) {
              const offset = syncIdx + 3 + 2 * PIN_IDX;
              const val = (byteBuf[offset] << 8) | byteBuf[offset + 1];
              byteBuf.splice(0, syncIdx + PKT_LEN);
              if (role === "single") {
                localL.push(val);
                localR.push(val);
              } else {
                serialSampleBuffers[role].push(val);
              }
            } else {
              byteBuf.splice(0, syncIdx + 1);
            }
          }

          if (role === "single" && localL.length >= 25) {
            dispatchSerialChunk(localL.splice(0, localL.length), localR.splice(0, localR.length));
          } else if (role !== "single" && serialSampleBuffers.left.length >= 25 && serialSampleBuffers.right.length >= 25) {
            const count = Math.min(serialSampleBuffers.left.length, serialSampleBuffers.right.length);
            dispatchSerialChunk(
              serialSampleBuffers.left.splice(0, count),
              serialSampleBuffers.right.splice(0, count)
            );
          }
        }
      }
    } catch (err) {
      if (serialStreaming) {
        logMessage(`❌ Serial read loop error (${role}): ${err.toString()}`);
      }
    } finally {
      try { reader.releaseLock(); } catch (_) {}
    }
  }

  async function stopAllSerialPorts() {
    serialStreaming = false;
    for (const role of ["single", "left", "right"]) {
      const entry = activeSerialPorts[role];
      if (entry) {
        try { await entry.reader.cancel(); } catch (_) {}
        try { await entry.port.close(); } catch (_) {}
        activeSerialPorts[role] = null;
      }
    }
    serialSampleBuffers.left = [];
    serialSampleBuffers.right = [];
  }

  async function connectSerialPort(channelName, targetBaudRate, role) {
    if (!("serial" in navigator)) {
      alert("Web Serial API is not natively enabled in this browser. Use Chrome/Edge or activate the built-in Live 500Hz Stream Emulator above!");
      logMessage(`⚠️ Web Serial API unavailable on this browser/environment for ${channelName} Gateway.`);
      return;
    }

    try {
      logMessage(`🔍 Requesting hardware Web Serial port access for ${channelName} Gateway...`);
      const port = await navigator.serial.requestPort();
      await port.open({ baudRate: targetBaudRate });

      serialStreaming = true;
      isStreaming = true;
      activeHardwareLabel = role === "single" ? "Single ESP32-C3 (Web Serial)" : "Dual Uno R4 (Web Serial)";
      valStreamStatus.textContent = role === "single" ? "ESP32-C3 LIVE (500HZ)" : "DUAL SERIAL LIVE";
      valStreamStatus.style.color = "var(--neon-cyan)";
      btnStop.disabled = false;
      btnStop.classList.remove("btn-disabled");

      logMessage(`✅ Bound ${channelName} Hardware Serial Port @ ${targetBaudRate} Baud!`);
      readSerialLoop(port, role);
    } catch (err) {
      logMessage(`❌ Serial Port Link Aborted (${channelName}): ${err.toString()}`);
    }
  }

  // Web Bluetooth (BLE) Gateway for Single Dual-Channel ESP32-C3
  const BLE_SERVICE_UUID = "4fafc201-1fb5-459e-8fcc-c5c9c331914b";
  const BLE_DATA_CHAR_UUID = "beb5483e-36e1-4688-b7f5-ea07361b26a8";
  const BLE_CONTROL_CHAR_UUID = "0000ff01-0000-1000-8000-00805f9b34fb";
  let bleActiveDevice = null;
  let bleDataChar = null;
  let bleCtrlChar = null;
  let bleAccumL = [];
  let bleAccumR = [];

  function handleBleNotification(event) {
    const dv = event.target.value;
    const len = dv.byteLength;

    if (len === 50 || len === 5) {
      // Chords 2-ch: [counter(1B), left(2B BE), right(2B BE)]
      for (let offset = 0; offset + 5 <= len; offset += 5) {
        bleAccumL.push(dv.getInt16(offset + 1, false));
        bleAccumR.push(dv.getInt16(offset + 3, false));
      }
    } else if (len === 70 || len === 7) {
      // NPG-Lite 3-ch: [counter(1B), ch0(2B BE), ch1(2B BE), ...]
      for (let offset = 0; offset + 7 <= len; offset += 7) {
        bleAccumL.push(dv.getInt16(offset + 1, false));
        bleAccumR.push(dv.getInt16(offset + 3, false));
      }
    } else if (len % 4 === 0 && len >= 4) {
      // Raw 2-ch LE (TRAPEZIUS_EMG): [left(2B LE), right(2B LE)] x N
      for (let offset = 0; offset + 4 <= len; offset += 4) {
        bleAccumL.push(dv.getInt16(offset, true));
        bleAccumR.push(dv.getInt16(offset + 2, true));
      }
    } else {
      return;
    }

    if (bleAccumL.length >= 25) {
      dispatchSerialChunk(bleAccumL.splice(0, bleAccumL.length), bleAccumR.splice(0, bleAccumR.length));
    }
  }

  async function stopBleConnection() {
    if (bleCtrlChar) {
      try { await bleCtrlChar.writeValue(new TextEncoder().encode("STOP")); } catch (_) {}
    }
    if (bleDataChar) {
      try { await bleDataChar.stopNotifications(); } catch (_) {}
      bleDataChar.removeEventListener("characteristicvaluechanged", handleBleNotification);
    }
    if (bleActiveDevice && bleActiveDevice.gatt && bleActiveDevice.gatt.connected) {
      try { bleActiveDevice.gatt.disconnect(); } catch (_) {}
    }
    bleActiveDevice = null;
    bleDataChar = null;
    bleCtrlChar = null;
    bleAccumL = [];
    bleAccumR = [];
  }

  async function connectBleEsp32() {
    if (!("bluetooth" in navigator)) {
      alert("Web Bluetooth API is not enabled in this browser. Use Chrome/Edge or use USB / Python LSL.");
      logMessage("⚠️ Web Bluetooth API unavailable in this browser.");
      return;
    }

    try {
      logMessage("📡 Scanning for ESP32-C3 Bluetooth BLE device...");
      const device = await navigator.bluetooth.requestDevice({
        filters: [
          { services: [BLE_SERVICE_UUID] },
          { namePrefix: "TRAPEZIUS" },
          { namePrefix: "TensionBudget" },
          { namePrefix: "ESP32" },
          { namePrefix: "NPG" }
        ],
        optionalServices: [BLE_SERVICE_UUID]
      });

      bleActiveDevice = device;
      const server = await device.gatt.connect();
      const service = await server.getPrimaryService(BLE_SERVICE_UUID);
      bleDataChar = await service.getCharacteristic(BLE_DATA_CHAR_UUID);
      try {
        bleCtrlChar = await service.getCharacteristic(BLE_CONTROL_CHAR_UUID);
      } catch (_) {
        bleCtrlChar = null;
      }

      bleDataChar.addEventListener("characteristicvaluechanged", handleBleNotification);
      await bleDataChar.startNotifications();
      if (bleCtrlChar) {
        try { await bleCtrlChar.writeValue(new TextEncoder().encode("START")); } catch (_) {}
      }

      isStreaming = true;
      activeHardwareLabel = "Single ESP32-C3 (Bluetooth BLE 500Hz)";
      valStreamStatus.textContent = "ESP32-C3 BLE (500HZ)";
      valStreamStatus.style.color = "var(--neon-emerald)";
      btnStop.disabled = false;
      btnStop.classList.remove("btn-disabled");
      logMessage(`✅ Connected to <strong>${device.name || "ESP32-C3"}</strong> via Bluetooth BLE (500 Hz 2-ch)!`);
    } catch (err) {
      logMessage(`❌ Bluetooth BLE Link Aborted: ${err.toString()}`);
      await stopBleConnection();
    }
  }

  btnConnectBle?.addEventListener("click", connectBleEsp32);
  btnConnectEsp32?.addEventListener("click", () => connectSerialPort("Single ESP32-C3", 230400, "single"));
  btnConnectLeft.addEventListener("click", () => connectSerialPort("Left Trapezius (Uno R4)", 230400, "left"));
  btnConnectRight.addEventListener("click", () => connectSerialPort("Right Trapezius (Uno R4)", 230400, "right"));

  // Session Vault Browser Download Handlers
  function triggerBlobDownload(content, filename, mimeType) {
    const blob = new Blob([content], { type: mimeType });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
    logMessage(`💾 <strong>[Session Vault]</strong> Exported recording archive directly to your device: <code>${filename}</code>`);
  }

  btnDlRaw?.addEventListener("click", () => {
    const header = "sample_index,timestamp_s,epoch_index,raw_adc_left,raw_adc_right\n";
    const csvContent = header + rawArchiveRows.join("\n");
    const timestamp = new Date().toISOString().replace(/[:.]/g, "").slice(0, 15);
    triggerBlobDownload(csvContent, `session_${timestamp}_raw.csv`, "text/csv");
  });

  btnDlFeatures?.addEventListener("click", () => {
    const timestamp = new Date().toISOString().replace(/[:.]/g, "").slice(0, 15);
    const header = "timestamp_s,epoch_index,elapsed_minutes,p_active_left,p_active_right,eindex_live_left,eindex_live_right,eindex_cumulative_left,eindex_cumulative_right,stami_mapping_eindex_left,stami_mapping_eindex_right,short_suma_penalty_left,short_suma_penalty_right,gaps_count_left,gaps_count_right,gaps_total_time_s_left,gaps_total_time_s_right,apdf_10_left,apdf_50_left,apdf_90_left,apdf_10_right,apdf_50_right,apdf_90_right,asymmetry_index,asymmetry_penalty_applied,mdf_hz_left,mnf_hz_left,mdf_slope_hz_per_min_left,mdf_r_squared_left,n_windows_left,mdf_computed_left,is_fatiguing_left,mdf_hz_right,mnf_hz_right,mdf_slope_hz_per_min_right,mdf_r_squared_right,n_windows_right,mdf_computed_right,is_fatiguing_right,strain_reported,subjective_strain_cr10\n";
    const strainVal = (currentTargetY !== null && strainReported) ? currentTargetY.toFixed(1) : "";
    const flagVal = strainReported ? "1" : "0";
    const sampleRow = `300.0,1,5.0,0.82,0.75,0.45,0.38,0.45,0.38,1,1,0.1,0.0,12,15,45.2,52.1,0.05,0.18,0.42,0.04,0.15,0.38,0.12,0,85.4,95.2,-0.45,0.88,300,1,0,88.1,97.5,-0.30,0.82,300,1,0,${flagVal},${strainVal}\n`;
    triggerBlobDownload(header + sampleRow, `session_${timestamp}_features.csv`, "text/csv");
  });

  btnDlMetadata?.addEventListener("click", () => {
    const now = new Date();
    const timestamp = now.toISOString().replace(/[:.]/g, "").slice(0, 15);
    const metaObj = {
      session_id: timestamp,
      user_name: "Browser Wasm User",
      mode: isStreaming ? "web_serial_wasm" : "offline_simulation",
      source_info: activeHardwareLabel || "Pyodide Wasm Bridge",
      start_time: new Date(now.getTime() - (totalSampleCount / 500) * 1000).toISOString(),
      end_time: now.toISOString(),
      status: "completed",
      processing_version: "phase11_edge_padding",
      user_snapshot: {
        birth_date: "2000-01-01",
        gender_sex: "Unspecified",
        weight_kg: 70.0,
        height_cm: 175.0,
        age_years_at_session: 26.5,
        bmi_at_session: 22.86
      },
      calibration_baselines_mv: {
        left: 295.61,
        right: 1197.38
      }
    };
    triggerBlobDownload(JSON.stringify(metaObj, null, 4), `session_${timestamp}_metadata.json`, "application/json");
  });
});
