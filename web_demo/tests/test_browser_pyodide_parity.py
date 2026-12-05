"""
test_browser_pyodide_parity.py — Real browser (headless Chrome + Pyodide >= 0.27.5)
parity & latency verification for Layer 3.

Run with .venv\\Scripts\\python.exe (uses websocket-client + Chrome CDP):
  .\\.venv\\Scripts\\python.exe web_demo\\tests\\test_browser_pyodide_parity.py
"""

import csv
import functools
import http.server
import json
import os
import shutil
import socket
import socketserver
import subprocess
import tempfile
import threading
import time
import urllib.request
from pathlib import Path
import websocket

REPO_ROOT = Path(__file__).resolve().parents[2]
WEB_DEMO = REPO_ROOT / "web_demo"
SESSION_DIR = REPO_ROOT / "output_logs" / "Default2" / "session_20261008_172155"
RAW_PATH = SESSION_DIR / "session_20261008_172155_raw.csv"
FEAT_PATH = SESSION_DIR / "session_20261008_172155_features.csv"
META_PATH = SESSION_DIR / "session_20261008_172155_metadata.json"

CHROME_PATHS = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
]


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class _TestHandler(http.server.SimpleHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/__fixture_raw.csv":
            data = RAW_PATH.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/csv")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        if self.path == "/__fixture_meta.json":
            data = META_PATH.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        super().do_GET()

    def log_message(self, format, *args):
        pass


def cdp_eval(ws, msg_id: int, expr: str, await_promise: bool = False):
    payload = {
        "id": msg_id,
        "method": "Runtime.evaluate",
        "params": {
            "expression": expr,
            "returnByValue": True,
            "awaitPromise": await_promise,
        },
    }
    ws.send(json.dumps(payload))
    while True:
        raw = ws.recv()
        msg = json.loads(raw)
        if msg.get("id") == msg_id:
            if "error" in msg:
                raise RuntimeError(f"CDP error: {msg['error']}")
            res = msg.get("result", {}).get("result", {})
            if res.get("subtype") == "error":
                raise RuntimeError(f"JS error: {res.get('description')}")
            return res.get("value")


def main():
    chrome_exe = next((p for p in CHROME_PATHS if os.path.exists(p)), None)
    if not chrome_exe:
        raise RuntimeError("Chrome/Edge not found for browser parity test")
    if not RAW_PATH.exists():
        raise RuntimeError(f"Fixture not found: {RAW_PATH}")

    http_port = _free_port()
    cdp_port = _free_port()
    handler = functools.partial(_TestHandler, directory=str(WEB_DEMO))
    httpd = socketserver.ThreadingTCPServer(("127.0.0.1", http_port), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    user_data = tempfile.mkdtemp(prefix="tb_chrome_cdp_")
    proc = subprocess.Popen(
        [
            chrome_exe,
            "--headless=new",
            "--disable-gpu",
            f"--remote-debugging-port={cdp_port}",
            "--remote-allow-origins=*",
            f"--user-data-dir={user_data}",
            "--no-first-run",
            "--no-default-browser-check",
            f"http://127.0.0.1:{http_port}/index.html",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    ws = None
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        ws_url = None
        deadline = time.time() + 15.0
        while time.time() < deadline:
            try:
                with opener.open(f"http://127.0.0.1:{cdp_port}/json/list", timeout=1.0) as r:
                    targets = json.loads(r.read().decode("utf-8"))
                    page = next((t for t in targets if t.get("type") == "page" and "webSocketDebuggerUrl" in t), None)
                    if page:
                        ws_url = page["webSocketDebuggerUrl"]
                        break
            except Exception:
                time.sleep(0.25)

        if not ws_url:
            raise RuntimeError("Timed out waiting for Chrome DevTools target")

        ws = websocket.create_connection(ws_url, timeout=180, http_no_proxy=["127.0.0.1", "localhost"])
        msg_id = 1

        # Wait for Pyodide worker ready (up to 90s for CDN download)
        t0 = time.time()
        ready = False
        while time.time() - t0 < 90.0:
            state = cdp_eval(
                ws,
                msg_id,
                '(() => { const dot = document.getElementById("status-dot"); if (!dot) return JSON.stringify({loading: true}); return JSON.stringify({ready: dot.classList.contains("ready"), err: dot.classList.contains("error"), status: document.getElementById("status-label").textContent, cold: document.getElementById("val-cold-start").textContent}); })()',
            )
            msg_id += 1
            info = json.loads(state)
            if info.get("loading"):
                time.sleep(0.25)
                continue
            if info["err"]:
                raise RuntimeError(f"Pyodide init failed: {info['status']}")
            if info["ready"]:
                ready = True
                print(f"[BROWSER] Pyodide Ready: {info['status']} | Cold start: {info['cold']}")
                break
            time.sleep(0.5)

        if not ready:
            raise RuntimeError("Timed out waiting for Pyodide worker ready")

        # Run 10 & 25 sample benchmark in Chrome
        cdp_eval(ws, msg_id, 'document.getElementById("btn-run-benchmark").click()')
        msg_id += 1
        bench_10 = bench_25 = "-"
        b_deadline = time.time() + 90.0
        while time.time() < b_deadline:
            b_json = cdp_eval(
                ws,
                msg_id,
                'JSON.stringify({b10: document.getElementById("bench-10").textContent, b25: document.getElementById("bench-25").textContent})',
            )
            msg_id += 1
            b_data = json.loads(b_json)
            if b_data["b10"] != "-" and b_data["b25"] != "-":
                bench_10, bench_25 = b_data["b10"], b_data["b25"]
                break
            time.sleep(0.5)
        print(f"[BROWSER] Benchmark 10-sample (mean/p95/max): {bench_10} | 25-sample: {bench_25}")

        # Run Pyodide parity replay on exact 10-minute session fixture
        parity_json = cdp_eval(
            ws,
            msg_id,
            """
            (async () => {
              const [csvRes, metaRes] = await Promise.all([
                fetch('/__fixture_raw.csv'),
                fetch('/__fixture_meta.json')
              ]);
              const csvText = await csvRes.text();
              const meta = await metaRes.json();
              const lines = csvText.split(/\\r?\\n/);
              const left = [];
              const right = [];
              for (let i = 1; i < lines.length; i++) {
                const ln = lines[i].trim();
                if (!ln) continue;
                const p = ln.split(',');
                left.push(parseFloat(p[3]));
                right.push(parseFloat(p[4]));
              }
              const res = await window.__runPyodideParityFromArrays(
                left,
                right,
                300,
                meta.calibration_baselines_mv.left,
                meta.calibration_baselines_mv.right,
                10
              );
              return JSON.stringify(res);
            })()
            """,
            await_promise=True,
        )
        msg_id += 1
        parity_res = json.loads(parity_json)
        print(f"[BROWSER] Pyodide processed {parity_res['n_samples']} samples in {parity_res['duration_ms']:.1f} ms")

        with open(FEAT_PATH, "r", encoding="utf-8") as f:
            expected_rows = list(csv.DictReader(f))

        prod_rows = parity_res["rows"]
        assert len(prod_rows) == len(expected_rows) == 2, f"Expected 2 epochs, got {len(prod_rows)}"

        max_rel = 0.0
        worst_col = None
        for exp_r, prod_r in zip(expected_rows, prod_rows):
            for col, exp_str in exp_r.items():
                if col == "timestamp":
                    continue
                prod_val = prod_r[col]
                if exp_str == "":
                    assert prod_val == "", f"Col {col} expected empty, got {prod_val!r}"
                    continue
                exp_num = float(exp_str)
                prod_num = float(prod_val)
                rel = abs(prod_num - exp_num) / max(1e-12, abs(exp_num))
                if rel > max_rel:
                    max_rel = rel
                    worst_col = col
                assert rel <= 1e-6, f"Browser parity mismatch on {col}: exp={exp_num}, got={prod_num}, rel={rel}"

        print(f"[BROWSER PARITY PASSED] 37 columns x 2 epochs matched! Worst rel diff: {worst_col}={max_rel:.3e}")
    finally:
        if ws is not None:
            try:
                ws.close()
            except Exception:
                pass
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()
        httpd.shutdown()
        shutil.rmtree(user_data, ignore_errors=True)


if __name__ == "__main__":
    main()
