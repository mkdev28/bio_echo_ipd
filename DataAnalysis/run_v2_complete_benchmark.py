"""
DataAnalysis/run_v2_complete_benchmark.py
=========================================
Unified 13-Metric Model Benchmark & Temporal Holdout Pipeline (v2 Branch).

Reuses train_pymc_hierarchical_model_v2.py (live Supabase fetch, QC gate,
causal scaling, PyMC hierarchical model builder) without modifying it, and
evaluates all candidate models & baselines on the exact same rows to produce
all 13 requested metrics:
  1. N subjects, N epochs, epochs per subject (min/median/max)
  2. MAE, RMSE (Borg points)
  3. Pearson r, plus R^2 (if positive)
  4. % of forecasts within +-1.0 Borg point
  5. Class balance: % of epochs with strain >= 4.0
  6. Confusion matrix counts at primary alert rule: P(strain >= 4) >= 0.85 OR p95 >= 5.5
  7. Precision, recall, F1 at primary alert rule + supplementary sweep (0.5, 0.6, 0.7, 0.85 x 3.5, 4.0)
  8. ROC-AUC and Precision-Recall curve for strain >= 4.0
  9. 90% credible-interval coverage
 10. Baselines: persistence, per-user mean, old composite score, pooled regression
 11. Per-subject MAE
 12. Temporal holdout curve: MAE vs K in {0, 1, 2, 3, 5, 8} on a fixed test set (boundary leak dropped)
 13. Convergence: max R-hat, min ESS_bulk, divergences

Run manually in terminal:
    .venv\\Scripts\\python.exe DataAnalysis\\run_v2_complete_benchmark.py
"""

from __future__ import annotations
import json
import os
import sys
import warnings
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy.stats import norm, pearsonr
from sklearn.linear_model import BayesianRidge, Ridge, RidgeCV
from sklearn.metrics import (
    auc,
    average_precision_score,
    confusion_matrix,
    mean_absolute_error,
    precision_recall_curve,
    r2_score,
    roc_auc_score,
    root_mean_squared_error,
)
from sklearn.preprocessing import StandardScaler

os.environ["PYTENSOR_FLAGS"] = "cxx="
import importlib.util
import time
import arviz as az
import pymc as pm

HAS_NUTPIE = importlib.util.find_spec("nutpie") is not None
SAMPLER_KWARGS = {"nuts_sampler": "nutpie"} if HAS_NUTPIE else {}

warnings.filterwarnings("ignore")

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent
PLOTS_DIR = SCRIPT_DIR / "plots"
REPORT_PATH = SCRIPT_DIR / "v2_complete_benchmark_report.md"
JSON_PATH = SCRIPT_DIR / "v2_complete_benchmark.json"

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
PRIMARY_LABEL_CUTOFF = 4.0
PRIMARY_PROB_CUTOFF = 0.85
PRIMARY_P95_CUTOFF = 5.5
SWEEP_PROB_CUTOFFS = [0.50, 0.60, 0.70, 0.85]
SWEEP_LABEL_CUTOFFS = [3.5, 4.0]


# ---------------------------------------------------------------------------
# Helpers: Markdown & Metrics
# ---------------------------------------------------------------------------
def df_to_md(df: pd.DataFrame) -> str:
    if df.empty:
        return "_No data._"
    cols = [str(c) for c in df.columns]
    header = "| " + " | ".join(cols) + " |"
    sep = "| " + " | ".join(["---"] * len(cols)) + " |"
    rows = ["| " + " | ".join(str(v) for v in r) + " |" for r in df.itertuples(index=False, name=None)]
    return "\n".join([header, sep, *rows])


def impute_train_test(X_tr: np.ndarray, X_te: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """Imputes any NaN/Inf in predictors using strictly the training-fold median (zero leakage)."""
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


def evaluate_predictions(
    y_true: np.ndarray,
    y_pred: np.ndarray,
    prob_ge_40: Optional[np.ndarray] = None,
    prob_ge_35: Optional[np.ndarray] = None,
    p95: Optional[np.ndarray] = None,
    ci_lo: Optional[np.ndarray] = None,
    ci_hi: Optional[np.ndarray] = None,
) -> Dict:
    """Computes Items 2-9 for a single model's predictions."""
    yt = np.asarray(y_true, dtype=float)
    yp = np.asarray(y_pred, dtype=float)
    mask = ~np.isnan(yt) & ~np.isnan(yp)
    yt, yp = yt[mask], yp[mask]

    mae = float(mean_absolute_error(yt, yp))
    rmse = float(root_mean_squared_error(yt, yp))
    pr = float(pearsonr(yt, yp)[0]) if len(yt) > 1 and np.std(yp) > 1e-9 else float("nan")
    r2 = float(r2_score(yt, yp)) if len(yt) > 1 else float("nan")
    within_1 = float(100.0 * np.mean(np.abs(yt - yp) <= 1.0))

    # CI coverage
    cov = float("nan")
    if ci_lo is not None and ci_hi is not None:
        lo_m = np.asarray(ci_lo, dtype=float)[mask]
        hi_m = np.asarray(ci_hi, dtype=float)[mask]
        cov = float(100.0 * np.mean((yt >= lo_m) & (yt <= hi_m)))

    # Alerting at primary rule: P(strain >= 4) >= 0.85 OR p95 >= 5.5
    # For deterministic baselines without predictive distributions, fallback to yp >= 4.0
    y_bin_40 = (yt >= PRIMARY_LABEL_CUTOFF).astype(int)
    if prob_ge_40 is not None and p95 is not None:
        p40 = np.asarray(prob_ge_40, dtype=float)[mask]
        p95_m = np.asarray(p95, dtype=float)[mask]
        alert_pred = ((p40 >= PRIMARY_PROB_CUTOFF) | (p95_m >= PRIMARY_P95_CUTOFF)).astype(int)
        score_for_auc = p40
    else:
        alert_pred = (yp >= PRIMARY_LABEL_CUTOFF).astype(int)
        score_for_auc = yp

    tn, fp, fn, tp = confusion_matrix(y_bin_40, alert_pred, labels=[0, 1]).ravel()
    prec = float(tp / (tp + fp)) if (tp + fp) > 0 else 0.0
    rec = float(tp / (tp + fn)) if (tp + fn) > 0 else 0.0
    f1 = float(2 * prec * rec / (prec + rec)) if (prec + rec) > 0 else 0.0

    roc_auc = float(roc_auc_score(y_bin_40, score_for_auc)) if len(np.unique(y_bin_40)) == 2 else float("nan")
    pr_auc = float(average_precision_score(y_bin_40, score_for_auc)) if len(np.unique(y_bin_40)) == 2 else float("nan")

    # Supplementary sweep (prob cutoffs x label cutoffs)
    sweep = []
    if prob_ge_40 is not None:
        p35 = np.asarray(prob_ge_35, dtype=float)[mask] if prob_ge_35 is not None else p40
        for l_cut in SWEEP_LABEL_CUTOFFS:
            yb = (yt >= l_cut).astype(int)
            ps = p40 if l_cut == 4.0 else p35
            for p_cut in SWEEP_PROB_CUTOFFS:
                ap = (ps >= p_cut).astype(int)
                s_tn, s_fp, s_fn, s_tp = confusion_matrix(yb, ap, labels=[0, 1]).ravel()
                sp = float(s_tp / (s_tp + s_fp)) if (s_tp + s_fp) > 0 else 0.0
                sr = float(s_tp / (s_tp + s_fn)) if (s_tp + s_fn) > 0 else 0.0
                sf1 = float(2 * sp * sr / (sp + sr)) if (sp + sr) > 0 else 0.0
                sweep.append({
                    "label_cutoff": l_cut, "prob_cutoff": p_cut,
                    "tp": int(s_tp), "tn": int(s_tn), "fp": int(s_fp), "fn": int(s_fn),
                    "precision": round(sp, 3), "recall": round(sr, 3), "f1": round(sf1, 3),
                })

    return {
        "n": int(len(yt)),
        "mae": round(mae, 3),
        "rmse": round(rmse, 3),
        "pearson_r": round(pr, 3) if not np.isnan(pr) else None,
        "r2_positive": round(r2, 3) if (not np.isnan(r2) and r2 > 0) else "N/A (<=0)",
        "within_1_borg_pct": round(within_1, 1),
        "ci_90_coverage_pct": round(cov, 1) if not np.isnan(cov) else None,
        "tp": int(tp), "tn": int(tn), "fp": int(fp), "fn": int(fn),
        "precision": round(prec, 3), "recall": round(rec, 3), "f1": round(f1, 3),
        "roc_auc": round(roc_auc, 3) if not np.isnan(roc_auc) else None,
        "pr_auc": round(pr_auc, 3) if not np.isnan(pr_auc) else None,
        "sweep": sweep,
    }


def extract_pymc_convergence(idata) -> Dict:
    """Extracts max R-hat, min ESS_bulk, and divergence count from InferenceData."""
    summ = az.summary(idata, var_names=["alpha_pop", "tau_alpha", "sigma_y", "beta_pop"], round_to=4)
    max_rhat = float(summ["r_hat"].max()) if "r_hat" in summ.columns else float("nan")
    min_ess = float(summ["ess_bulk"].min()) if "ess_bulk" in summ.columns else float("nan")
    divs = int(idata.sample_stats["diverging"].sum().item()) if "diverging" in idata.sample_stats else 0
    return {"max_rhat": max_rhat, "min_ess": min_ess, "divergences": divs}


def pymc_cold_start_predict(idata, X_te: np.ndarray, rng: np.random.Generator) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Draws posterior predictive samples for an unseen user (alpha_new ~ Normal(alpha_pop, tau_alpha))."""
    post = idata.posterior
    alpha_pop = post["alpha_pop"].values.reshape(-1)
    tau_alpha = post["tau_alpha"].values.reshape(-1)
    beta_pop = post["beta_pop"].values.reshape(-1, X_te.shape[1])
    sigma_y = post["sigma_y"].values.reshape(-1)

    n_s = len(alpha_pop)
    alpha_new = alpha_pop + tau_alpha * rng.standard_normal(n_s)
    # Shape: (n_s, n_test)
    mu = alpha_new[:, None] + beta_pop @ X_te.T
    y_pp = mu + sigma_y[:, None] * rng.standard_normal(mu.shape)

    y_pred = np.clip(np.mean(mu, axis=0), 0.0, 10.0)
    ci_lo = np.percentile(y_pp, 5.0, axis=0)
    ci_hi = np.percentile(y_pp, 95.0, axis=0)
    p95 = ci_hi
    prob_ge_40 = np.mean(y_pp >= 4.0, axis=0)
    prob_ge_35 = np.mean(y_pp >= 3.5, axis=0)
    return y_pred, prob_ge_40, prob_ge_35, p95, ci_lo, ci_hi


def pymc_known_user_predict(idata, u_idx: int, X_te: np.ndarray, rng: np.random.Generator) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Draws posterior predictive samples for a user present in training (using learned alpha_u[u_idx])."""
    post = idata.posterior
    alpha_u = post["alpha_u"].values.reshape(-1, post["alpha_u"].shape[-1])[:, u_idx]
    beta_pop = post["beta_pop"].values.reshape(-1, X_te.shape[1])
    sigma_y = post["sigma_y"].values.reshape(-1)

    mu = alpha_u[:, None] + beta_pop @ X_te.T
    y_pp = mu + sigma_y[:, None] * rng.standard_normal(mu.shape)

    y_pred = np.clip(np.mean(mu, axis=0), 0.0, 10.0)
    ci_lo = np.percentile(y_pp, 5.0, axis=0)
    ci_hi = np.percentile(y_pp, 95.0, axis=0)
    p95 = ci_hi
    prob_ge_40 = np.mean(y_pp >= 4.0, axis=0)
    prob_ge_35 = np.mean(y_pp >= 3.5, axis=0)
    return y_pred, prob_ge_40, prob_ge_35, p95, ci_lo, ci_hi


# ---------------------------------------------------------------------------
# Part A: Full LOSO Benchmark (Baselines + BayesianRidge + PyMC Models)
# ---------------------------------------------------------------------------
def run_full_loso_benchmark(df_pairs: pd.DataFrame, SET_A: List[str], SET_B: List[str], SET_C: List[str]) -> Tuple[Dict, Dict, pd.DataFrame]:
    rng = np.random.default_rng(42)
    users = sorted(df_pairs["user_name"].unique())

    # Define PyMC variants to test under identical LOSO folds
    pymc_specs = [
        ("PyMC_SET_A", SET_A, False),
        ("PyMC_SET_B", SET_B, False),
        ("PyMC_AR1_SET_B", ["subjective_strain_cr10"] + SET_B, False),
        ("PyMC_SET_C_Horseshoe", SET_C, True),
    ]

    model_names = [
        "Baseline_Persistence",
        "Baseline_PerUser_GlobalMean",
        "Baseline_OldCompositeScore",
        "Baseline_Pooled_Ridge",
        "BayesianRidge_SET_B",
        "BayesianRidge_AR1_SET_B",
        *[spec[0] for spec in pymc_specs],
    ]

    store = {m: {"y_true": [], "y_pred": [], "p40": [], "p35": [], "p95": [], "lo": [], "hi": [], "subj": []} for m in model_names}
    conv_logs = {spec[0]: [] for spec in pymc_specs}

    for fold_i, test_user in enumerate(users, 1):
        print(f"\n[LOSO {fold_i}/{len(users)}] Held-out subject: {test_user}")
        train_mask = df_pairs["user_name"] != test_user
        test_mask = df_pairs["user_name"] == test_user

        # Causal feature engineering using SET_C (superset) fitted strictly on train_mask
        all_needed = list(dict.fromkeys(SET_C + ["composite_score", "subjective_strain_cr10"]))
        df_scaled, _ = step3_feature_engineering(df_pairs, SET_C, "LOSO_SUPERSET", train_mask)

        tr_df = df_scaled[train_mask].reset_index(drop=True)
        te_df = df_scaled[test_mask].sort_values(["session_id", "epoch_index"]).reset_index(drop=True)
        if len(te_df) == 0:
            continue

        y_tr = tr_df["target_future_strain"].values.astype(float)
        y_te = te_df["target_future_strain"].values.astype(float)
        subj_te = te_df["user_name"].values

        # 1. Baseline: Persistence (y_t)
        pers_pred = te_df["subjective_strain_cr10"].values.astype(float)
        store["Baseline_Persistence"]["y_true"].extend(y_te)
        store["Baseline_Persistence"]["y_pred"].extend(pers_pred)
        store["Baseline_Persistence"]["subj"].extend(subj_te)

        # 2. Baseline: Global / Per-User Mean (in cold-start LOSO, training mean)
        gmean_pred = np.full(len(y_te), y_tr.mean())
        store["Baseline_PerUser_GlobalMean"]["y_true"].extend(y_te)
        store["Baseline_PerUser_GlobalMean"]["y_pred"].extend(gmean_pred)
        store["Baseline_PerUser_GlobalMean"]["subj"].extend(subj_te)

        # 3. Baseline: Old Composite Score
        comp_tr = tr_df[["composite_score"]].fillna(0.0).values
        comp_te = te_df[["composite_score"]].fillna(0.0).values
        comp_reg = Ridge(alpha=1.0).fit(comp_tr, y_tr)
        store["Baseline_OldCompositeScore"]["y_true"].extend(y_te)
        store["Baseline_OldCompositeScore"]["y_pred"].extend(np.clip(comp_reg.predict(comp_te), 0.0, 10.0))
        store["Baseline_OldCompositeScore"]["subj"].extend(subj_te)

        # 4. Baseline: Pooled Ridge Regression (SET_B)
        X_tr_b, X_te_b = impute_train_test(tr_df[SET_B].values, te_df[SET_B].values)
        pooled_ridge = RidgeCV(alphas=np.logspace(-2, 3, 20)).fit(X_tr_b, y_tr)
        store["Baseline_Pooled_Ridge"]["y_true"].extend(y_te)
        store["Baseline_Pooled_Ridge"]["y_pred"].extend(np.clip(pooled_ridge.predict(X_te_b), 0.0, 10.0))
        store["Baseline_Pooled_Ridge"]["subj"].extend(subj_te)

        # 5 & 6. BayesianRidge (SET_B and AR1 + SET_B)
        for br_name, cols in [("BayesianRidge_SET_B", SET_B), ("BayesianRidge_AR1_SET_B", ["subjective_strain_cr10"] + SET_B)]:
            sc_y = StandardScaler()
            X_tr_br, X_te_br = impute_train_test(tr_df[cols].values.copy(), te_df[cols].values.copy())
            if "subjective_strain_cr10" in cols:
                idx_y = cols.index("subjective_strain_cr10")
                X_tr_br[:, idx_y] = sc_y.fit_transform(X_tr_br[:, [idx_y]]).ravel()
                X_te_br[:, idx_y] = sc_y.transform(X_te_br[:, [idx_y]]).ravel()
            br = BayesianRidge().fit(X_tr_br, y_tr)
            mu_br, std_br = br.predict(X_te_br, return_std=True)
            mu_br_clip = np.clip(mu_br, 0.0, 10.0)
            store[br_name]["y_true"].extend(y_te)
            store[br_name]["y_pred"].extend(mu_br_clip)
            store[br_name]["lo"].extend(mu_br - 1.64485 * std_br)
            store[br_name]["hi"].extend(mu_br + 1.64485 * std_br)
            store[br_name]["p95"].extend(mu_br + 1.64485 * std_br)
            store[br_name]["p40"].extend(1.0 - norm.cdf(4.0, loc=mu_br, scale=np.maximum(std_br, 1e-6)))
            store[br_name]["p35"].extend(1.0 - norm.cdf(3.5, loc=mu_br, scale=np.maximum(std_br, 1e-6)))
            store[br_name]["subj"].extend(subj_te)

        # 7-10. PyMC Hierarchical Models
        train_users = sorted(tr_df["user_name"].unique())
        u2idx = {u: i for i, u in enumerate(train_users)}
        u_tr = tr_df["user_name"].map(u2idx).values

        for m_name, cols, use_hs in pymc_specs:
            X_tr_m, X_te_m = impute_train_test(tr_df[cols].values.copy(), te_df[cols].values.copy())
            if "subjective_strain_cr10" in cols:
                sc_y = StandardScaler()
                idx_y = cols.index("subjective_strain_cr10")
                X_tr_m[:, idx_y] = sc_y.fit_transform(X_tr_m[:, [idx_y]]).ravel()
                X_te_m[:, idx_y] = sc_y.transform(X_te_m[:, [idx_y]]).ravel()

            model = build_model(X_tr_m, y_tr, u_tr, len(train_users), len(cols), use_hs)
            t0 = time.perf_counter()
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
            print(f"    {m_name}: {time.perf_counter() - t0:.1f}s")
            conv_logs[m_name].append(extract_pymc_convergence(idata))
            yp, p40, p35, p95, lo, hi = pymc_cold_start_predict(idata, X_te_m, rng)
            store[m_name]["y_true"].extend(y_te)
            store[m_name]["y_pred"].extend(yp)
            store[m_name]["p40"].extend(p40)
            store[m_name]["p35"].extend(p35)
            store[m_name]["p95"].extend(p95)
            store[m_name]["lo"].extend(lo)
            store[m_name]["hi"].extend(hi)
            store[m_name]["subj"].extend(subj_te)

    # Aggregate metrics
    metrics_summary = {}
    per_subj_rows = []
    for m in model_names:
        d = store[m]
        has_dist = len(d["p40"]) > 0
        res = evaluate_predictions(
            d["y_true"], d["y_pred"],
            prob_ge_40=d["p40"] if has_dist else None,
            prob_ge_35=d["p35"] if has_dist else None,
            p95=d["p95"] if has_dist else None,
            ci_lo=d["lo"] if has_dist else None,
            ci_hi=d["hi"] if has_dist else None,
        )
        if m in conv_logs and conv_logs[m]:
            res["max_rhat"] = round(max(c["max_rhat"] for c in conv_logs[m]), 4)
            res["min_ess"] = round(min(c["min_ess"] for c in conv_logs[m]), 1)
            res["total_divergences"] = int(sum(c["divergences"] for c in conv_logs[m]))
            res["converged"] = bool(res["max_rhat"] <= 1.05 and res["min_ess"] >= 400 and res["total_divergences"] == 0)
        metrics_summary[m] = res

        # Per-subject MAE
        df_sub = pd.DataFrame({"subj": d["subj"], "yt": d["y_true"], "yp": d["y_pred"]}).dropna(subset=["yt", "yp"])
        for s_name, grp in df_sub.groupby("subj"):
            if len(grp) > 0:
                per_subj_rows.append({"subject": s_name, "model": m, "mae": round(float(mean_absolute_error(grp["yt"], grp["yp"])), 3)})

    per_subj_pivot = pd.DataFrame(per_subj_rows).pivot(index="subject", columns="model", values="mae").reset_index()
    return metrics_summary, store, per_subj_pivot


# ---------------------------------------------------------------------------
# Part B: Strict Temporal Holdout Curve (K in {0, 1, 2, 3, 5, 8})
# ---------------------------------------------------------------------------
def run_temporal_holdout_curve(df_pairs: pd.DataFrame, SET_B: List[str]) -> Tuple[pd.DataFrame, int, int]:
    """
    Implements the 5 strict temporal holdout rules:
      1. Fixed test set per user: epochs from index K_max + 1 onward.
      2. Boundary leak dropped: epoch K_max is skipped between revealed [0..K-1] and test [K_max+1..].
      3. K = 0 equals cold-start on the same fixed test set.
      4. Subjects with < K_max + 3 pairs excluded; if < 5 remain, cap K_max = 5.
      5. Refit PyMC SET_B for each K with identical priors & NUTS settings + report convergence.
    """
    rng = np.random.default_rng(123)
    counts = df_pairs.groupby("user_name").size()
    k_candidates = [0, 1, 2, 3, 5, 8]
    eligible_8 = counts[counts >= 11].index.tolist()
    if len(eligible_8) >= 5:
        k_max = 8
        eligible_users = sorted(eligible_8)
    else:
        k_max = 5
        k_candidates = [0, 1, 2, 3, 5]
        eligible_users = sorted(counts[counts >= 8].index.tolist())

    print(f"\n[Temporal Holdout] K_max={k_max}, Eligible subjects={len(eligible_users)}: {eligible_users}")

    # Collect predictions across all eligible users for each K
    curve_rows = []
    for k in k_candidates:
        y_true_all, y_pymc_all, y_kmean_all, y_pers_all = [], [], [], []
        rhats, esss, divs = [], [], []

        for test_user in eligible_users:
            other_mask = df_pairs["user_name"] != test_user
            df_scaled, _ = step3_feature_engineering(df_pairs, SET_B, f"TH_K{k}", other_mask)

            other_df = df_scaled[other_mask].copy()
            user_df = df_scaled[df_scaled["user_name"] == test_user].sort_values(["session_id", "epoch_index"]).reset_index(drop=True)

            # Fixed test set: index K_max + 1 onward (boundary row at K_max dropped!)
            test_df = user_df.iloc[k_max + 1 :].reset_index(drop=True)
            revealed_df = user_df.iloc[:k].reset_index(drop=True)

            train_df = pd.concat([other_df, revealed_df], ignore_index=True)
            train_users = sorted(train_df["user_name"].unique())
            u2idx = {u: i for i, u in enumerate(train_users)}
            u_tr = train_df["user_name"].map(u2idx).values

            X_tr, X_te = impute_train_test(train_df[SET_B].values, test_df[SET_B].values)
            y_tr = train_df["target_future_strain"].values.astype(float)
            y_te = test_df["target_future_strain"].values.astype(float)

            model = build_model(X_tr, y_tr, u_tr, len(train_users), len(SET_B), use_horseshoe=False)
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
            conv = extract_pymc_convergence(idata)
            rhats.append(conv["max_rhat"])
            esss.append(conv["min_ess"])
            divs.append(conv["divergences"])

            if k == 0:
                yp, _, _, _, _, _ = pymc_cold_start_predict(idata, X_te, rng)
                k_mean = float(other_df["target_future_strain"].mean())
            else:
                yp, _, _, _, _, _ = pymc_known_user_predict(idata, u2idx[test_user], X_te, rng)
                k_mean = float(revealed_df["target_future_strain"].mean())

            y_true_all.extend(y_te)
            y_pymc_all.extend(yp)
            y_kmean_all.extend(np.full(len(y_te), k_mean))
            y_pers_all.extend(test_df["subjective_strain_cr10"].values.astype(float))

        curve_rows.append({
            "K_revealed": k,
            "n_test_epochs": len(y_true_all),
            "PyMC_SET_B_MAE": round(float(mean_absolute_error(y_true_all, y_pymc_all)), 3),
            "K_Revealed_Mean_MAE": round(float(mean_absolute_error(y_true_all, y_kmean_all)), 3),
            "Persistence_MAE": round(float(mean_absolute_error(y_true_all, y_pers_all)), 3),
            "max_rhat": round(max(rhats), 4),
            "min_ess": round(min(esss), 1),
            "total_divergences": int(sum(divs)),
        })

    return pd.DataFrame(curve_rows), k_max, len(eligible_users)


# ---------------------------------------------------------------------------
# Plotting & Report Generation
# ---------------------------------------------------------------------------
def generate_plots(metrics_summary: Dict, store: Dict, curve_df: pd.DataFrame) -> None:
    PLOTS_DIR.mkdir(parents=True, exist_ok=True)

    # 09. Model Comparison MAE
    df_m = pd.DataFrame([{"Model": k, "MAE": v["mae"], "RMSE": v["rmse"]} for k, v in metrics_summary.items()])
    plt.figure(figsize=(10, 5.5))
    df_m_sorted = df_m.sort_values("MAE")
    plt.barh(df_m_sorted["Model"], df_m_sorted["MAE"], color="steelblue")
    plt.xlabel("LOSO MAE (Borg CR-10 points)")
    plt.title("LOSO Forecast MAE Comparison (Identical Rows)")
    plt.tight_layout()
    plt.savefig(PLOTS_DIR / "09_v2_model_comparison.png", dpi=200)
    plt.close()

    # 10. Precision-Recall Curve (strain >= 4.0) with Primary Operating Point Marked
    plt.figure(figsize=(7.5, 6))
    for m_name in ["PyMC_SET_A", "PyMC_SET_B", "PyMC_AR1_SET_B", "BayesianRidge_AR1_SET_B"]:
        d = store[m_name]
        if not d["p40"]:
            continue
        yt = (np.asarray(d["y_true"]) >= PRIMARY_LABEL_CUTOFF).astype(int)
        p40 = np.asarray(d["p40"])
        prec_c, rec_c, _ = precision_recall_curve(yt, p40)
        ap = average_precision_score(yt, p40)
        plt.plot(rec_c, prec_c, label=f"{m_name} (PR-AUC={ap:.3f})")
        # Mark primary operating point: P>=0.85 OR p95>=5.5
        m_res = metrics_summary[m_name]
        plt.scatter([m_res["recall"]], [m_res["precision"]], s=80, zorder=5, edgecolors="black")

    plt.xlabel("Recall (strain >= 4.0)")
    plt.ylabel("Precision (strain >= 4.0)")
    plt.title("Precision-Recall Curve (Dots = Primary Alert Rule: P>=0.85 OR p95>=5.5)")
    plt.legend()
    plt.grid(True, alpha=0.3)
    plt.tight_layout()
    plt.savefig(PLOTS_DIR / "10_v2_pr_curve.png", dpi=200)
    plt.close()

    # 11. Temporal Holdout Curve
    plt.figure(figsize=(8.5, 5))
    plt.plot(curve_df["K_revealed"], curve_df["PyMC_SET_B_MAE"], marker="o", linewidth=2, label="PyMC SET_B (Personalized)")
    plt.plot(curve_df["K_revealed"], curve_df["K_Revealed_Mean_MAE"], marker="s", linestyle="--", label="Per-User Mean of K Revealed")
    plt.plot(curve_df["K_revealed"], curve_df["Persistence_MAE"], marker="^", linestyle=":", label="Persistence (y_t)")
    plt.xlabel("K Revealed Epochs per User")
    plt.ylabel("MAE on Fixed Test Set (K_max+1 onward)")
    plt.title("Temporal Holdout: MAE vs. Epochs Logged per User")
    plt.legend()
    plt.grid(True, alpha=0.3)
    plt.tight_layout()
    plt.savefig(PLOTS_DIR / "11_v2_temporal_holdout_curve.png", dpi=200)
    plt.close()


def main() -> None:
    print(f"PyMC NUTS Sampler: {'nutpie (fast Rust+Numba)' if HAS_NUTPIE else 'default PyMC (cxx=)'}")
    df_raw = fetch_raw()
    df_full = step1_audit(df_raw)
    df_pairs = step2a_construct_targets(df_full)
    # Require valid current strain y_t as well as y_{t+1} so Persistence, AR(1), and all models run on strictly identical rows
    n_before_yt = len(df_pairs)
    df_pairs = df_pairs[df_pairs["subjective_strain_cr10"].notna()].reset_index(drop=True)
    print(f"Filtered missing current-epoch y_t rows for strict same-row comparison: {n_before_yt} -> {len(df_pairs)} pairs")
    SET_A, SET_B, SET_C = step2b_define_feature_sets()
    flagged_session_ids, bounds_rationale = step2c_qc_gate(df_full)
    print(f"QC gate flagged {len(flagged_session_ids)} sessions (retained per v2 policy).")

    # Item 1 & Item 5: Dataset & class balance stats
    ep_counts = df_pairs.groupby("user_name").size()
    n_subjects = int(df_pairs["user_name"].nunique())
    n_epochs = int(len(df_pairs))
    ep_min, ep_med, ep_max = int(ep_counts.min()), float(ep_counts.median()), int(ep_counts.max())
    pct_ge_4 = float(100.0 * (df_pairs["target_future_strain"] >= 4.0).mean())

    metrics_summary, store, per_subj_pivot = run_full_loso_benchmark(df_pairs, SET_A, SET_B, SET_C)
    # Checkpoint Part A immediately before Temporal Holdout
    (SCRIPT_DIR / "v2_loso_checkpoint.json").write_text(json.dumps(metrics_summary, indent=2), encoding="utf-8")
    curve_df, k_max, n_elig = run_temporal_holdout_curve(df_pairs, SET_B)
    generate_plots(metrics_summary, store, curve_df)

    # Build summary DataFrame for Items 2-10 & 13
    summary_rows = []
    for m_name, r in metrics_summary.items():
        summary_rows.append({
            "Model": m_name, "N": r["n"], "MAE": r["mae"], "RMSE": r["rmse"],
            "Pearson_r": r["pearson_r"], "R2": r["r2_positive"], "Within_1_Borg%": r["within_1_borg_pct"],
            "CI90_Cov%": r["ci_90_coverage_pct"],
            "TP": r["tp"], "TN": r["tn"], "FP": r["fp"], "FN": r["fn"],
            "Prec": r["precision"], "Rec": r["recall"], "F1": r["f1"],
            "ROC_AUC": r["roc_auc"], "PR_AUC": r["pr_auc"],
            "Max_Rhat": r.get("max_rhat", "-"), "Min_ESS": r.get("min_ess", "-"),
            "Divergences": r.get("total_divergences", "-"), "Converged": r.get("converged", "-"),
        })
    summary_df = pd.DataFrame(summary_rows)

    # Sweep table for primary PyMC models
    sweep_rows = []
    for m_name in ["PyMC_SET_A", "PyMC_SET_B", "PyMC_AR1_SET_B", "PyMC_SET_C_Horseshoe"]:
        for sw in metrics_summary[m_name]["sweep"]:
            sweep_rows.append({"Model": m_name, **sw})
    sweep_df = pd.DataFrame(sweep_rows)

    lines = [
        "# TensionBudget v2 — Complete 13-Metric Model Benchmark Report\n",
        "## 1. Dataset & Class Balance (Items 1 & 5)",
        f"- **N subjects:** {n_subjects}",
        f"- **N forecast pairs (epochs):** {n_epochs}",
        f"- **Epochs per subject (min / median / max):** {ep_min} / {ep_med:.1f} / {ep_max}",
        f"- **Class balance (`target_future_strain >= 4.0`):** {pct_ge_4:.1f}%\n",
        "## 2. Full LOSO Benchmark & Primary Alert Rule (Items 2–10 & 13)",
        f"**Primary Alert Rule (fixed in advance):** `P(strain >= 4.0) >= {PRIMARY_PROB_CUTOFF} OR p95 >= {PRIMARY_P95_CUTOFF}`\n",
        df_to_md(summary_df),
        "\n## 3. Per-Subject MAE Breakdown (Item 11)",
        df_to_md(per_subj_pivot.round(3)),
        f"\n## 4. Temporal Holdout Curve (Item 12 — Fixed Test Set from `K_max+1`, `K_max={k_max}`, `N_eligible={n_elig}`)",
        df_to_md(curve_df),
        "\n## 5. Supplementary Alert Threshold Sweep (Q&A Backup)",
        df_to_md(sweep_df),
        "\n## 6. Plots",
        "- `DataAnalysis/plots/09_v2_model_comparison.png`",
        "- `DataAnalysis/plots/10_v2_pr_curve.png`",
        "- `DataAnalysis/plots/11_v2_temporal_holdout_curve.png`",
    ]
    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")
    JSON_PATH.write_text(json.dumps({"summary": metrics_summary, "temporal_holdout": curve_df.to_dict("records")}, indent=2), encoding="utf-8")
    print(f"\nSaved complete 13-metric report to: {REPORT_PATH}")


if __name__ == "__main__":
    main()
