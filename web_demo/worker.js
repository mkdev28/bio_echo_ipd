// web_demo/worker.js — Pyodide >= 0.27.5 WebAssembly Worker for TensionBudget
// Loads unmodified chordspy.tensionbudget modules + demo_config.py + epoch_runner.py
// into Pyodide's virtual filesystem and runs the full DSP + epoch assembly pipeline.

const PYODIDE_INDEX_URL = "https://cdn.jsdelivr.net/pyodide/v0.27.5/full/";
const WORKER_BOOT_T0 = performance.now();

importScripts(PYODIDE_INDEX_URL + "pyodide.js");

let pyodide = null;

const PY_FILES = [
  { url: "./demo_config.py", fsPath: "/tb_py/demo_config.py" },
  { url: "./py/epoch_runner.py", fsPath: "/tb_py/epoch_runner.py" },
  { url: "./py/chordspy/__init__.py", fsPath: "/tb_py/chordspy/__init__.py" },
  { url: "./py/chordspy/tensionbudget/__init__.py", fsPath: "/tb_py/chordspy/tensionbudget/__init__.py" },
  { url: "./py/chordspy/tensionbudget/config.py", fsPath: "/tb_py/chordspy/tensionbudget/config.py" },
  { url: "./py/chordspy/tensionbudget/session.py", fsPath: "/tb_py/chordspy/tensionbudget/session.py" },
  { url: "./py/chordspy/tensionbudget/recorder.py", fsPath: "/tb_py/chordspy/tensionbudget/recorder.py" },
  { url: "./py/chordspy/tensionbudget/preprocessing.py", fsPath: "/tb_py/chordspy/tensionbudget/preprocessing.py" },
  { url: "./py/chordspy/tensionbudget/analytics.py", fsPath: "/tb_py/chordspy/tensionbudget/analytics.py" },
  { url: "./py/chordspy/tensionbudget/scoring.py", fsPath: "/tb_py/chordspy/tensionbudget/scoring.py" },
  { url: "./py/chordspy/tensionbudget/spectral.py", fsPath: "/tb_py/chordspy/tensionbudget/spectral.py" },
  { url: "./py/chordspy/tensionbudget/calibration.py", fsPath: "/tb_py/chordspy/tensionbudget/calibration.py" },
  { url: "./py/chordspy/tensionbudget/local_logger.py", fsPath: "/tb_py/chordspy/tensionbudget/local_logger.py" },
];

function ensureParentDirs(fs, filePath) {
  const parts = filePath.split("/").filter(Boolean);
  let cur = "";
  for (let i = 0; i < parts.length - 1; i++) {
    cur += "/" + parts[i];
    try {
      fs.mkdir(cur);
    } catch (_) {
      // already exists
    }
  }
}

postMessage({
  type: "status",
  status: "loading_pyodide",
  message: "Initializing Pyodide >= 0.27.5 (NumPy 2.x + SciPy)..."
});

async function initPyodideRuntime() {
  try {
    pyodide = await loadPyodide({ indexURL: PYODIDE_INDEX_URL });

    postMessage({
      type: "status",
      status: "loading_packages",
      message: "Loading NumPy & SciPy into WebAssembly..."
    });
    await pyodide.loadPackage(["numpy", "scipy"]);

    postMessage({
      type: "status",
      status: "injecting_dsp",
      message: "Mounting unmodified chordspy.tensionbudget into Pyodide FS..."
    });

    const fetched = await Promise.all(
      PY_FILES.map(async (item) => {
        const resp = await fetch(item.url, { cache: "no-cache" });
        if (!resp.ok) {
          throw new Error(`Failed to fetch ${item.url} (HTTP ${resp.status})`);
        }
        return { fsPath: item.fsPath, text: await resp.text() };
      })
    );

    for (const f of fetched) {
      ensureParentDirs(pyodide.FS, f.fsPath);
      pyodide.FS.writeFile(f.fsPath, f.text, { encoding: "utf8" });
    }

    const pkgVersions = pyodide.runPython(`
import sys, json
if "/tb_py" not in sys.path:
    sys.path.insert(0, "/tb_py")

import numpy as np
import scipy
import demo_config
from epoch_runner import EpochRunner

runner = EpochRunner()

def _to_json(obj):
    return json.dumps(obj)

json.dumps({
    "numpy": np.__version__,
    "scipy": scipy.__version__,
    "epoch_duration_s": runner.epoch_duration_s,
    "demo_mode": demo_config.DEMO_MODE
})
    `);

    const coldStartMs = performance.now() - WORKER_BOOT_T0;
    postMessage({
      type: "status",
      status: "ready",
      cold_start_ms: coldStartMs,
      runtime_info: JSON.parse(pkgVersions),
      message: `Pyodide Active (${coldStartMs.toFixed(0)} ms cold start)`
    });
  } catch (err) {
    postMessage({
      type: "status",
      status: "error",
      message: "Wasm Initialization Failed: " + err.toString()
    });
  }
}

initPyodideRuntime();

self.onmessage = async function (e) {
  const data = e.data;
  if (!pyodide) {
    postMessage({ type: "error", message: "Worker not ready yet." });
    return;
  }

  try {
    if (data.type === "init_session") {
      pyodide.globals.set("_cfg_epoch_s", data.epoch_duration_s ?? null);
      pyodide.globals.set("_cfg_ref_l", data.ref_rms_left ?? 1.0);
      pyodide.globals.set("_cfg_ref_r", data.ref_rms_right ?? 1.0);
      pyodide.globals.set("_cfg_notch", data.force_live_notch ?? null);
      const metaJson = pyodide.runPython(`
runner = EpochRunner(
    epoch_duration_s=_cfg_epoch_s,
    ref_rms_left=_cfg_ref_l,
    ref_rms_right=_cfg_ref_r,
    force_live_notch=_cfg_notch
)
_to_json(runner.get_session_metadata())
      `);
      postMessage({ type: "session_initialized", metadata: JSON.parse(metaJson) });
    } else if (data.type === "set_calibration") {
      pyodide.globals.set("_cal_l", data.ref_rms_left);
      pyodide.globals.set("_cal_r", data.ref_rms_right);
      pyodide.runPython(`runner.set_calibration_references(_cal_l, _cal_r)`);
      postMessage({ type: "calibration_updated" });
    } else if (data.type === "calibrate_bilateral") {
      pyodide.globals.set("_js_cal_l", data.left_samples);
      pyodide.globals.set("_js_cal_r", data.right_samples);
      const resJson = pyodide.runPython(`_to_json(runner.calibrate_bilateral(_js_cal_l, _js_cal_r))`);
      postMessage({ type: "calibration_complete", result: JSON.parse(resJson) });
    } else if (data.type === "reset_filters") {
      pyodide.globals.set("_mark_inc", data.mark_epoch_incomplete !== false);
      pyodide.runPython(`runner.reset_filter_state(mark_epoch_incomplete=_mark_inc)`);
      postMessage({ type: "filters_reset" });
    } else if (data.type === "process_chunk") {
      const t0 = performance.now();
      pyodide.globals.set("_js_l", data.left_samples);
      pyodide.globals.set("_js_r", data.right_samples);
      pyodide.globals.set("_do_live", data.compute_live_snapshot !== false);
      const outJson = pyodide.runPython(`
_to_json(runner.process_chunk(_js_l, _js_r, compute_live_snapshot=_do_live))
      `);
      const durationMs = performance.now() - t0;
      const out = JSON.parse(outJson);
      postMessage({
        type: "chunk_processed",
        chunk_id: data.chunk_id,
        duration_ms: durationMs,
        queue_depth: data.queue_depth ?? 0,
        skipped_live_snapshot: data.compute_live_snapshot === false,
        left_filtered: out.filtered_left,
        right_filtered: out.filtered_right,
        live_metrics: out.live_metrics,
        completed_epochs: out.completed_epochs,
        session_sample_count: out.session_sample_count
      });
    } else if (data.type === "attach_strain_rating") {
      pyodide.globals.set("_ep_idx", data.epoch_idx);
      pyodide.globals.set("_ep_rating", data.rating ?? null);
      const rowJson = pyodide.runPython(`_to_json(runner.attach_strain_rating(_ep_idx, _ep_rating))`);
      postMessage({ type: "strain_attached", row: JSON.parse(rowJson) });
    } else if (data.type === "finalize_session") {
      pyodide.globals.set("_final_rating", data.subjective_strain_cr10 ?? null);
      const outJson = pyodide.runPython(`
final_ep = runner.finalize_partial_epoch(subjective_strain_cr10=_final_rating)
_to_json({
    "final_epoch": final_ep,
    "metadata": runner.get_session_metadata(),
    "completed_epochs": runner.completed_epochs
})
      `);
      postMessage({ type: "session_finalized", result: JSON.parse(outJson) });
    } else if (data.type === "run_benchmark") {
      const iterations = data.iterations || 500;
      const chunkSizes = data.chunk_sizes || [data.chunk_size || 10, 25];
      const summaryBySize = {};

      for (const chunkSize of chunkSizes) {
        postMessage({
          type: "benchmark_status",
          message: `Benchmarking ${iterations} chunks x ${chunkSize} samples...`
        });
        pyodide.runPython(`
bench_runner = EpochRunner(epoch_duration_s=60, ref_rms_left=100.0, ref_rms_right=100.0)
        `);
        const durations = [];
        let totalSamples = 0;

        for (let i = 0; i < iterations; i++) {
          const cL = new Float64Array(chunkSize);
          const cR = new Float64Array(chunkSize);
          for (let j = 0; j < chunkSize; j++) {
            const t = (totalSamples + j) / 500.0;
            cL[j] = 150.0 * Math.sin(2 * Math.PI * 18 * t) + 30.0 * Math.sin(2 * Math.PI * 50 * t);
            cR[j] = 120.0 * Math.sin(2 * Math.PI * 22 * t) + 30.0 * Math.sin(2 * Math.PI * 50 * t);
          }
          const t0 = performance.now();
          pyodide.globals.set("_b_l", cL);
          pyodide.globals.set("_b_r", cR);
          pyodide.globals.set("_b_live", (i % 10 === 9));
          pyodide.runPython(`bench_runner.process_chunk(_b_l, _b_r, compute_live_snapshot=_b_live)`);
          durations.push(performance.now() - t0);
          totalSamples += chunkSize;

          if (i % 100 === 0) {
            postMessage({ type: "benchmark_progress", progress: Math.round((i / iterations) * 100) });
          }
        }

        durations.sort((a, b) => a - b);
        const mean = durations.reduce((a, b) => a + b, 0) / durations.length;
        const median = durations[Math.floor(durations.length / 2)];
        const p95 = durations[Math.floor(durations.length * 0.95)];
        const p99 = durations[Math.floor(durations.length * 0.99)];
        const max = durations[durations.length - 1];
        summaryBySize[String(chunkSize)] = {
          total_chunks: iterations,
          samples_per_chunk: chunkSize,
          total_samples_processed: totalSamples,
          mean_ms: mean.toFixed(3),
          median_ms: median.toFixed(3),
          p95_ms: p95.toFixed(3),
          p99_ms: p99.toFixed(3),
          max_ms: max.toFixed(3),
          sub_10ms_compliant: p95 < 10.0
        };
      }

      const primary = summaryBySize[String(chunkSizes[0])];
      postMessage({
        type: "benchmark_complete",
        results: primary,
        by_chunk_size: summaryBySize
      });
    } else if (data.type === "run_parity_replay") {
      const t0 = performance.now();
      pyodide.globals.set("_p_l", data.left_samples);
      pyodide.globals.set("_p_r", data.right_samples);
      pyodide.globals.set("_p_ep_s", data.epoch_duration_s ?? 300);
      pyodide.globals.set("_p_ref_l", data.ref_rms_left ?? 1.0);
      pyodide.globals.set("_p_ref_r", data.ref_rms_right ?? 1.0);
      pyodide.globals.set("_p_chunk", data.chunk_size ?? 10);

      const resJson = pyodide.runPython(`
p_runner = EpochRunner(
    fs=500,
    epoch_duration_s=_p_ep_s,
    ref_rms_left=_p_ref_l,
    ref_rms_right=_p_ref_r,
)
n_tot = len(_p_l)
c_sz = int(_p_chunk)
rows = []
for start in range(0, n_tot, c_sz):
    out = p_runner.process_chunk(_p_l[start:start + c_sz], _p_r[start:start + c_sz], compute_live_snapshot=False)
    for ep in out["completed_epochs"]:
        rows.append(ep["row"])
_to_json({"rows": rows, "n_samples": n_tot})
      `);
      const elapsedMs = performance.now() - t0;
      const parsed = JSON.parse(resJson);
      postMessage({
        type: "parity_replay_complete",
        duration_ms: elapsedMs,
        n_samples: parsed.n_samples,
        rows: parsed.rows
      });
    }
  } catch (err) {
    postMessage({ type: "error", message: "DSP Worker Error: " + err.toString() });
  }
};
