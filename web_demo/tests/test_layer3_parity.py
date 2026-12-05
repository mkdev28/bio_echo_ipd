"""
test_layer3_parity.py — Native Python verification for Layer 3 (web_demo/py/epoch_runner.py).

Verifies:
  1. Copied chordspy/tensionbudget files inside web_demo/py/ are byte-identical to chordspy/.
  2. calculate_moving_rms in epoch_runner.py matches TensionBudgetApp.calculate_moving_rms verbatim.
  3. Amendment A1: default live notch behaviour matches desktop (notch_sos=None when "auto"),
     while mains detection is recorded in session metadata.
  4. Task 5 Parity: feeding an existing recorded 5-column raw CSV through EpochRunner
     matches the session's existing _features.csv within 1e-6 (reporting per-col max rel diff).
"""

import csv
import hashlib
import json
import sys
from pathlib import Path
from types import SimpleNamespace
import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
WEB_DEMO = REPO_ROOT / "web_demo"


def _load_web_demo_modules():
    """
    Temporarily resolve chordspy.tensionbudget from web_demo/py/chordspy/
    and restore sys.path / sys.modules afterwards so other pytest modules
    in the same process still resolve the root chordspy package.
    """
    saved_path = list(sys.path)
    saved_mods = {
        k: v for k, v in sys.modules.items()
        if k == "chordspy" or k.startswith("chordspy.") or k in ("demo_config", "epoch_runner")
    }
    try:
        for k in list(saved_mods.keys()):
            sys.modules.pop(k, None)
        sys.path.insert(0, str(WEB_DEMO))
        sys.path.insert(0, str(WEB_DEMO / "py"))
        import demo_config as dc
        import epoch_runner as er
        return dc, er
    finally:
        for k in [k for k in list(sys.modules.keys()) if k == "chordspy" or k.startswith("chordspy.") or k in ("demo_config", "epoch_runner")]:
            sys.modules.pop(k, None)
        sys.modules.update(saved_mods)
        sys.path[:] = saved_path


@pytest.fixture(scope="module")
def web_demo_runtime():
    sys.path.insert(0, str(REPO_ROOT))
    from chordspy.tensionbudget_app import TensionBudgetApp  # noqa: E402

    dc, er = _load_web_demo_modules()
    return SimpleNamespace(
        demo_config=dc,
        EpochRunner=er.EpochRunner,
        calculate_moving_rms=er.calculate_moving_rms,
        orig_calc_rms=TensionBudgetApp.calculate_moving_rms,
    )


def test_copied_tensionbudget_files_are_unmodified():
    orig_dir = REPO_ROOT / "chordspy" / "tensionbudget"
    copy_dir = WEB_DEMO / "py" / "chordspy" / "tensionbudget"
    copied_files = sorted(copy_dir.glob("*.py"))
    assert len(copied_files) >= 9
    for cp in copied_files:
        op = orig_dir / cp.name
        assert op.exists(), f"Missing original for {cp.name}"
        h_orig = hashlib.sha256(op.read_bytes()).hexdigest()
        h_copy = hashlib.sha256(cp.read_bytes()).hexdigest()
        assert h_orig == h_copy, f"Modified copy detected: {cp.name}"


def test_calculate_moving_rms_matches_app_verbatim(web_demo_runtime):
    rng = np.random.default_rng(12345)
    for win in (1, 10, 50, 128):
        for n in (5, 49, 50, 500, 3000):
            sig = rng.normal(0.0, 25.0, size=n)
            actual = web_demo_runtime.calculate_moving_rms(sig, win)
            expected = web_demo_runtime.orig_calc_rms(None, sig, win)
            np.testing.assert_allclose(actual, expected, rtol=0.0, atol=0.0)


def test_live_notch_default_matches_desktop_and_logs_mains(web_demo_runtime):
    runner = web_demo_runtime.EpochRunner(fs=500, epoch_duration_s=60)
    assert runner.stream_proc_l.notch_sos is None
    assert runner.stream_proc_r.notch_sos is None

    t = np.arange(2500) / 500.0
    mains_sig = 100.0 * np.sin(2.0 * np.pi * 50.0 * t)
    clean_sig = 20.0 * np.sin(2.0 * np.pi * 80.0 * t)
    cal = runner.calibrate_bilateral(mains_sig, clean_sig)
    assert cal["mains_interference_detected"]["left"] is True
    assert cal["mains_interference_detected"]["right"] is False
    assert cal["notch_active_in_live"] is False


def test_parity_against_recorded_10min_session(web_demo_runtime):
    session_dir = REPO_ROOT / "output_logs" / "Default2" / "session_20261008_172155"
    raw_path = session_dir / "session_20261008_172155_raw.csv"
    feat_path = session_dir / "session_20261008_172155_features.csv"
    meta_path = session_dir / "session_20261008_172155_metadata.json"

    if not raw_path.exists():
        pytest.skip("Fixture session_20261008_172155 not present")

    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    calib = meta["calibration_baselines_mv"]

    with open(feat_path, "r", encoding="utf-8") as f:
        expected_rows = list(csv.DictReader(f))

    raw_l = []
    raw_r = []
    with open(raw_path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for r in reader:
            raw_l.append(float(r["raw_adc_left"]))
            raw_r.append(float(r["raw_adc_right"]))

    runner = web_demo_runtime.EpochRunner(
        fs=500,
        epoch_duration_s=web_demo_runtime.demo_config.PROD_EPOCH_DURATION_S,
        ref_rms_left=calib["left"],
        ref_rms_right=calib["right"],
    )

    produced_rows = []
    chunk_size = 10  # matches tensionbudget_app.py offline replay chunking
    for idx in range(0, len(raw_l), chunk_size):
        res = runner.process_chunk(
            raw_l[idx:idx + chunk_size],
            raw_r[idx:idx + chunk_size],
            compute_live_snapshot=False,
        )
        for ep in res["completed_epochs"]:
            produced_rows.append(ep["row"])

    assert len(produced_rows) == len(expected_rows) == 2

    max_rel_diffs = {}
    for exp_r, prod_r in zip(expected_rows, produced_rows):
        for col, exp_str in exp_r.items():
            if col == "timestamp":
                continue  # wall-clock ISO string
            prod_val = prod_r[col]
            if exp_str == "":
                assert prod_val == "", f"Col {col} expected empty, got {prod_val!r}"
                max_rel_diffs[col] = 0.0
                continue
            exp_num = float(exp_str)
            prod_num = float(prod_val)
            denom = max(1e-12, abs(exp_num))
            rel = abs(prod_num - exp_num) / denom
            max_rel_diffs[col] = max(max_rel_diffs.get(col, 0.0), rel)
            assert rel <= 1e-6, f"Col {col} parity mismatch: exp={exp_num}, got={prod_num}, rel={rel}"

    worst_col = max(max_rel_diffs, key=max_rel_diffs.get)
    print(f"\n[PARITY] Checked {len(max_rel_diffs)} columns across {len(produced_rows)} epochs. Worst rel diff: {worst_col}={max_rel_diffs[worst_col]:.3e}")


def test_demo_60s_epoch_assembly_and_asymmetry_flag(web_demo_runtime):
    t = np.arange(30000) / 500.0
    # Strong left signal, minimal right signal -> |AI| > 0.5 triggers asymmetry penalty
    sig_l = 120.0 * np.sin(2.0 * np.pi * 45.0 * t)
    sig_r = 2.0 * np.sin(2.0 * np.pi * 45.0 * t)

    runner = web_demo_runtime.EpochRunner(
        fs=500,
        epoch_duration_s=web_demo_runtime.demo_config.DEMO_EPOCH_DURATION_S,
        ref_rms_left=20.0,
        ref_rms_right=20.0,
    )
    res = runner.process_chunk(sig_l, sig_r, compute_live_snapshot=True)
    assert len(res["completed_epochs"]) == 1
    ep = res["completed_epochs"][0]
    row = ep["row"]
    assert len(row) == 38
    assert row["epoch_index"] == 1
    assert row["elapsed_minutes"] == 1.0
    assert row["asymmetry_penalty_applied"] == 1
    assert res["live_metrics"] is not None
    assert 0.0 <= res["live_metrics"]["composite_score_display"] <= 3.25


def test_60s_epoch_replay_smoke(web_demo_runtime):
    """Amendment A10: 60s-epoch replay smoke test on recorded 10-min raw CSV."""
    session_dir = REPO_ROOT / "output_logs" / "Default2" / "session_20261008_172155"
    raw_path = session_dir / "session_20261008_172155_raw.csv"
    meta_path = session_dir / "session_20261008_172155_metadata.json"
    if not raw_path.exists():
        pytest.skip("Fixture session_20261008_172155 not present")

    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    calib = meta["calibration_baselines_mv"]

    raw_l, raw_r = [], []
    with open(raw_path, "r", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            raw_l.append(float(r["raw_adc_left"]))
            raw_r.append(float(r["raw_adc_right"]))

    runner = web_demo_runtime.EpochRunner(
        fs=500,
        epoch_duration_s=web_demo_runtime.demo_config.DEMO_EPOCH_DURATION_S,
        ref_rms_left=calib["left"],
        ref_rms_right=calib["right"],
    )

    epochs = []
    batch = 50  # 100 ms chunks per Amendment A6
    for i in range(0, len(raw_l), batch):
        out = runner.process_chunk(
            raw_l[i:i + batch],
            raw_r[i:i + batch],
            compute_live_snapshot=(i % 500 == 0),
        )
        epochs.extend(out["completed_epochs"])

    assert len(epochs) == 10  # 600 s / 60 s = 10 demo epochs
    for idx, ep in enumerate(epochs, start=1):
        row = ep["row"]
        assert row["epoch_index"] == idx
        assert len(row) == 38
        # 60 s @ 500 Hz with 1.0 s Welch window & 0.5 s overlap -> 119 windows
        assert 115 <= int(row["n_windows_left"]) <= 120
        assert 115 <= int(row["n_windows_right"]) <= 120
        assert row["mdf_computed_left"] in (0, 1)
        assert row["mdf_computed_right"] in (0, 1)
        if row["mdf_computed_left"] == 1:
            assert 20.0 <= float(row["mdf_hz_left"]) <= 240.0
        if row["mdf_computed_right"] == 1:
            assert 20.0 <= float(row["mdf_hz_right"]) <= 240.0

