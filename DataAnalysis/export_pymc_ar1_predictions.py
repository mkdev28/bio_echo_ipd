"""
DataAnalysis/export_pymc_ar1_predictions.py
==========================================
Exports the 319 per-row LOSO out-of-sample predictions for PyMC_AR1_SET_B ONLY
using the exact architecture, priors, preprocessing, and LOSO splits from
run_v2_complete_benchmark.py / train_pymc_hierarchical_model_v2.py.

Does NOT modify any existing files or benchmark outputs.
Saves output to:
    DataAnalysis/data/pymc_ar1_set_b_loso_predictions.csv

Run manually in terminal (~5-6 minutes with nutpie):
    .venv\\Scripts\\python.exe DataAnalysis\\export_pymc_ar1_predictions.py
"""

from __future__ import annotations
import importlib.util
import os
import sys
import time
import warnings
from pathlib import Path
from typing import List, Tuple

import numpy as np
import pandas as pd
from sklearn.metrics import confusion_matrix
from sklearn.preprocessing import StandardScaler

os.environ["PYTENSOR_FLAGS"] = "cxx="
import pymc as pm

warnings.filterwarnings("ignore")

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent
OUT_CSV = SCRIPT_DIR / "data" / "pymc_ar1_set_b_loso_predictions.csv"

sys.path.insert(0, str(PROJECT_ROOT))
from train_pymc_hierarchical_model_v2 import (
    CONFIG,
    build_model,
    fetch_raw,
    step1_audit,
    step2a_construct_targets,
    step2b_define_feature_sets,
    step2c_qc_gate,
    step3_feature_engineering,
)

CONFIG.setdefault("BETA_SIGMA", 0.5)
CONFIG.setdefault("DRAWS", 1000)
CONFIG.setdefault("TUNE", 1000)
CONFIG.setdefault("CHAINS", 4)
CONFIG.setdefault("TARGET_ACCEPT", 0.95)

HAS_NUTPIE = importlib.util.find_spec("nutpie") is not None
SAMPLER_KWARGS = {"nuts_sampler": "nutpie"} if HAS_NUTPIE else {}


def impute_train_test(X_tr: np.ndarray, X_te: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """Imputes any NaN/Inf in predictors using strictly the training-fold median."""
    X_tr_c = np.where(np.isfinite(X_tr), X_tr, np.nan)
    X_te_c = np.where(np.isfinite(X_te), X_te, np.nan)
    med = np.nanmedian(X_tr_c, axis=0)
    med = np.where(np.isfinite(med), med, 0.0)
    tr_nan = np.isnan(X_tr_c)
    te_nan = np.isnan(X_te_c)
    if tr_nan.any():
        X_tr_c[tr_nan] = np.take(med, np.where(tr_nan)[1])
    if te_nan.any():
        X_te_c[te_nan] = np.take(med, np.where(te_nan)[1])
    return X_tr_c, X_te_c


def pymc_cold_start_predict(idata, X_te: np.ndarray, rng: np.random.Generator):
    """Draws posterior predictive samples for an unseen LOSO subject."""
    post = idata.posterior
    alpha_pop = post["alpha_pop"].values.reshape(-1)
    tau_alpha = post["tau_alpha"].values.reshape(-1)
    beta_pop = post["beta_pop"].values.reshape(-1, X_te.shape[1])
    sigma_y = post["sigma_y"].values.reshape(-1)

    n_s = len(alpha_pop)
    alpha_new = alpha_pop + tau_alpha * rng.standard_normal(n_s)
    mu = alpha_new[:, None] + beta_pop @ X_te.T
    y_pp = mu + sigma_y[:, None] * rng.standard_normal(mu.shape)

    y_pred = np.clip(np.mean(mu, axis=0), 0.0, 10.0)
    ci_lo = np.percentile(y_pp, 5.0, axis=0)
    ci_hi = np.percentile(y_pp, 95.0, axis=0)
    p95 = ci_hi
    prob_ge_40 = np.mean(y_pp >= 4.0, axis=0)
    prob_ge_35 = np.mean(y_pp >= 3.5, axis=0)
    return y_pred, prob_ge_40, prob_ge_35, p95, ci_lo, ci_hi


def main() -> None:
    print(f"PyMC NUTS Sampler: {'nutpie (fast Rust+Numba)' if HAS_NUTPIE else 'default PyMC (cxx=)'}")
    df_raw = fetch_raw()
    df_full = step1_audit(df_raw)
    df_pairs = step2a_construct_targets(df_full)
    df_pairs = df_pairs[df_pairs["subjective_strain_cr10"].notna()].reset_index(drop=True)
    _, SET_B, SET_C = step2b_define_feature_sets()
    step2c_qc_gate(df_full)

    cols: List[str] = ["subjective_strain_cr10"] + SET_B
    users = sorted(df_pairs["user_name"].unique())
    rng = np.random.default_rng(42)

    all_rows = []
    t_total = time.perf_counter()

    for fold_i, test_user in enumerate(users, 1):
        t0 = time.perf_counter()
        train_mask = df_pairs["user_name"] != test_user
        test_mask = df_pairs["user_name"] == test_user

        # Match exact superset causal scaling used in run_v2_complete_benchmark.py
        df_scaled, _ = step3_feature_engineering(df_pairs, SET_C, "LOSO_SUPERSET", train_mask)
        tr_df = df_scaled[train_mask].reset_index(drop=True)
        te_df = df_scaled[test_mask].sort_values(["session_id", "epoch_index"]).reset_index(drop=True)
        if len(te_df) == 0:
            continue

        train_users = sorted(tr_df["user_name"].unique())
        u2idx = {u: i for i, u in enumerate(train_users)}
        u_tr = tr_df["user_name"].map(u2idx).values
        y_tr = tr_df["target_future_strain"].values.astype(float)

        X_tr_m, X_te_m = impute_train_test(tr_df[cols].values.copy(), te_df[cols].values.copy())
        sc_y = StandardScaler()
        X_tr_m[:, 0] = sc_y.fit_transform(X_tr_m[:, [0]]).ravel()
        X_te_m[:, 0] = sc_y.transform(X_te_m[:, [0]]).ravel()

        model = build_model(X_tr_m, y_tr, u_tr, len(train_users), len(cols), use_horseshoe=False)
        with model:
            idata = pm.sample(
                draws=CONFIG["DRAWS"],
                tune=CONFIG["TUNE"],
                chains=CONFIG["CHAINS"],
                target_accept=CONFIG["TARGET_ACCEPT"],
                progressbar=False,
                random_seed=42,
                **SAMPLER_KWARGS,
            )

        yp, p40, p35, p95, lo, hi = pymc_cold_start_predict(idata, X_te_m, rng)
        dt = time.perf_counter() - t0
        print(f"[LOSO {fold_i}/{len(users)}] {test_user:18s} | n_test={len(te_df):2d} | {dt:.1f}s")

        for i in range(len(te_df)):
            r = te_df.iloc[i]
            all_rows.append({
                "loso_fold": fold_i,
                "subject": str(r["user_name"]),
                "session_id": str(r["session_id"]),
                "epoch_index": int(r["epoch_index"]),
                "elapsed_minutes": float(r["elapsed_minutes"]) if "elapsed_minutes" in te_df.columns else np.nan,
                "current_strain_y_t": float(r["subjective_strain_cr10"]),
                "actual_future_strain": float(r["target_future_strain"]),
                "actual_high_strain": int(float(r["target_future_strain"]) >= 4.0),
                "y_pred_mean": float(yp[i]),
                "prob_ge_40": float(p40[i]),
                "prob_ge_35": float(p35[i]),
                "p95": float(p95[i]),
                "ci_lo_5": float(lo[i]),
                "ci_hi_95": float(hi[i]),
            })

    out_df = pd.DataFrame(all_rows)
    OUT_CSV.parent.mkdir(parents=True, exist_ok=True)
    out_df.to_csv(OUT_CSV, index=False)

    # Quick sanity print against benchmark
    y_bin = out_df["actual_high_strain"].values
    alert = ((out_df["prob_ge_40"].values >= 0.85) | (out_df["p95"].values >= 5.5)).astype(int)
    tn, fp, fn, tp = confusion_matrix(y_bin, alert, labels=[0, 1]).ravel()
    print(f"\nSaved {len(out_df)} predictions to {OUT_CSV} in {time.perf_counter() - t_total:.1f}s")
    print(f"High-strain={int(y_bin.sum())}, Low-strain={int((1 - y_bin).sum())}")
    print(f"Reference rule (0.85, 5.5): TP={tp}, TN={tn}, FP={fp}, FN={fn}")


if __name__ == "__main__":
    main()
