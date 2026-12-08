"""
DataAnalysis/alert_threshold_sensitivity_analysis.py
====================================================
Offline Alert Threshold Sensitivity Analysis for PyMC_AR1_SET_B (NO MODEL RETRAINING).

Reads saved per-row LOSO predictions from:
    DataAnalysis/data/pymc_ar1_set_b_loso_predictions.csv

Outputs all tables, 8 threshold plots, confusion matrices, subject-level variation,
and technical report into a NEW directory:
    DataAnalysis/alert_sensitivity_results/

Run after export_pymc_ar1_predictions.py completes:
    .venv\\Scripts\\python.exe DataAnalysis\\alert_threshold_sensitivity_analysis.py
"""

from __future__ import annotations
import json
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import seaborn as sns
from sklearn.metrics import average_precision_score, confusion_matrix, roc_auc_score

SCRIPT_DIR = Path(__file__).resolve().parent
PRED_CSV = SCRIPT_DIR / "data" / "pymc_ar1_set_b_loso_predictions.csv"
BENCHMARK_JSON = SCRIPT_DIR / "v2_complete_benchmark.json"

OUT_DIR = SCRIPT_DIR / "alert_sensitivity_results"
PLOTS_DIR = OUT_DIR / "plots"

PROB_THRESHOLDS = [0.50, 0.55, 0.60, 0.65, 0.70, 0.75, 0.80, 0.85, 0.90, 0.95]
UPPER_THRESHOLDS = [4.0, 4.5, 5.0, 5.5]
REF_PROB = 0.85
REF_UPPER = 5.5

# Engineering target criteria (Section 6B)
TARGET_RECALL = 0.75
TARGET_SPEC = 0.80
TARGET_PREC = 0.65
TARGET_F1 = 0.70

sns.set_theme(style="whitegrid")


def df_to_md(df: pd.DataFrame) -> str:
    if df.empty:
        return "_None._"
    cols = [str(c) for c in df.columns]
    header = "| " + " | ".join(cols) + " |"
    sep = "| " + " | ".join(["---"] * len(cols)) + " |"
    rows = ["| " + " | ".join(str(v) for v in r) + " |" for r in df.itertuples(index=False, name=None)]
    return "\n".join([header, sep, *rows])


def compute_binary_metrics(y_true: np.ndarray, alert_pred: np.ndarray) -> Dict:
    tn, fp, fn, tp = confusion_matrix(y_true, alert_pred, labels=[0, 1]).ravel()
    n = len(y_true)
    prec = float(tp / (tp + fp)) if (tp + fp) > 0 else 0.0
    rec = float(tp / (tp + fn)) if (tp + fn) > 0 else 0.0
    spec = float(tn / (tn + fp)) if (tn + fp) > 0 else 0.0
    f1 = float(2 * prec * rec / (prec + rec)) if (prec + rec) > 0 else 0.0
    acc = float((tp + tn) / n) if n > 0 else 0.0
    n_alerts = int(tp + fp)
    alert_rate = float(n_alerts / n) if n > 0 else 0.0
    fpr = float(fp / (fp + tn)) if (fp + tn) > 0 else 0.0
    fnr = float(fn / (fn + tp)) if (fn + tp) > 0 else 0.0
    return {
        "TP": int(tp),
        "TN": int(tn),
        "FP": int(fp),
        "FN": int(fn),
        "Precision": round(prec, 4),
        "Recall": round(rec, 4),
        "Specificity": round(spec, 4),
        "F1": round(f1, 4),
        "Accuracy": round(acc, 4),
        "Alerts": n_alerts,
        "Alert_Rate": round(alert_rate, 4),
        "FPR": round(fpr, 4),
        "FNR": round(fnr, 4),
    }


def validate_predictions(df: pd.DataFrame) -> Dict:
    """Section 7: Validate row counts, class balance, and current (0.85, 5.5) operating point."""
    n = len(df)
    y_true = df["actual_high_strain"].values.astype(int)
    n_pos = int(y_true.sum())
    n_neg = int((1 - y_true).sum())

    ref_alert = ((df["prob_ge_40"].values >= REF_PROB) | (df["p95"].values >= REF_UPPER)).astype(int)
    ref_m = compute_binary_metrics(y_true, ref_alert)

    checks = {
        "n_ok": (n == 319),
        "pos_ok": (n_pos == 90),
        "neg_ok": (n_neg == 229),
        "cm_exact_match": (
            ref_m["TP"] == 26
            and ref_m["TN"] == 223
            and ref_m["FP"] == 6
            and ref_m["FN"] == 64
        ),
        "n": n,
        "n_pos": n_pos,
        "n_neg": n_neg,
        "ref_metrics": ref_m,
    }

    print("=== DATA VALIDATION (Section 7) ===")
    print(f"Forecast pairs: {n} (expected 319) -> {'PASS' if checks['n_ok'] else 'FAIL'}")
    print(f"Class balance : high={n_pos} (expected 90), low={n_neg} (expected 229) -> {'PASS' if (checks['pos_ok'] and checks['neg_ok']) else 'FAIL'}")
    print(
        f"Ref rule (0.85, 5.5): TP={ref_m['TP']}, TN={ref_m['TN']}, FP={ref_m['FP']}, FN={ref_m['FN']} "
        f"(expected TP=26, TN=223, FP=6, FN=64) -> {'PASS' if checks['cm_exact_match'] else 'DIFF'}"
    )
    print(
        f"Ref Precision={ref_m['Precision']:.4f} (expected 0.8125), "
        f"Recall={ref_m['Recall']:.4f} (expected 0.2889), "
        f"Specificity={ref_m['Specificity']:.4f} (expected 0.9738)"
    )

    if not (checks["n_ok"] and checks["pos_ok"] and checks["neg_ok"]):
        raise RuntimeError("Data validation failed on row count or class balance! Stopping.")

    if not checks["cm_exact_match"]:
        print(
            "[WARNING] Reference confusion matrix differs slightly from TP=26, TN=223, FP=6, FN=64 "
            "(likely Monte Carlo posterior-predictive draw variance if RNG sequence differed). "
            "Proceeding with explicit notation in technical_report.md."
        )
    return checks


def run_sweep(df: pd.DataFrame) -> Tuple[pd.DataFrame, float, float]:
    """Evaluates all 10 x 4 = 40 (prob_threshold, upper_bound_threshold) combinations."""
    y_true = df["actual_high_strain"].values.astype(int)
    p40 = df["prob_ge_40"].values.astype(float)
    p95 = df["p95"].values.astype(float)

    roc_auc = float(roc_auc_score(y_true, p40))
    pr_auc = float(average_precision_score(y_true, p40))

    rows = []
    for u_thr in UPPER_THRESHOLDS:
        for p_thr in PROB_THRESHOLDS:
            alert_pred = ((p40 >= p_thr) | (p95 >= u_thr)).astype(int)
            m = compute_binary_metrics(y_true, alert_pred)
            meets_all = (
                m["Recall"] >= TARGET_RECALL
                and m["Specificity"] >= TARGET_SPEC
                and m["Precision"] >= TARGET_PREC
                and m["F1"] >= TARGET_F1
            )
            rows.append({
                "prob_threshold": p_thr,
                "upper_bound_threshold": u_thr,
                "is_current_ref": bool(np.isclose(p_thr, REF_PROB) and np.isclose(u_thr, REF_UPPER)),
                **m,
                "meets_recall_075": m["Recall"] >= TARGET_RECALL,
                "meets_spec_080": m["Specificity"] >= TARGET_SPEC,
                "meets_prec_065": m["Precision"] >= TARGET_PREC,
                "meets_f1_070": m["F1"] >= TARGET_F1,
                "meets_all_targets": meets_all,
            })

    sweep_df = pd.DataFrame(rows)
    return sweep_df, roc_auc, pr_auc


def plot_line_curves(sweep_df: pd.DataFrame) -> None:
    """Generates visualizations 1-4: metric vs prob_threshold for each upper bound."""
    specs = [
        ("Recall", "01_recall_vs_prob_threshold.png", "Recall (Sensitivity) vs. Probability Threshold", TARGET_RECALL),
        ("Precision", "02_precision_vs_prob_threshold.png", "Precision vs. Probability Threshold", TARGET_PREC),
        ("F1", "03_f1_vs_prob_threshold.png", "F1-Score vs. Probability Threshold", TARGET_F1),
        ("Specificity", "04_specificity_vs_prob_threshold.png", "Specificity vs. Probability Threshold", TARGET_SPEC),
    ]
    ref_row = sweep_df[sweep_df["is_current_ref"]].iloc[0]

    for col, fname, title, target_val in specs:
        plt.figure(figsize=(8.5, 5.5))
        for u_thr in UPPER_THRESHOLDS:
            sub = sweep_df[sweep_df["upper_bound_threshold"] == u_thr].sort_values("prob_threshold")
            plt.plot(sub["prob_threshold"], sub[col], marker="o", linewidth=2, label=f"p95 >= {u_thr:.1f}")

        plt.axhline(target_val, color="gray", linestyle="--", linewidth=1.2, label=f"Target >= {target_val:.2f}")
        plt.scatter(
            [REF_PROB], [ref_row[col]],
            s=160, color="red", zorder=6, edgecolors="black", linewidths=1.5,
            label=f"Current (0.85, 5.5): {ref_row[col]:.3f}",
        )
        plt.xlabel("Probability Threshold P(strain >= 4.0)")
        plt.ylabel(col)
        plt.title(title)
        plt.ylim(-0.03, 1.05)
        plt.xticks(PROB_THRESHOLDS)
        plt.legend(loc="best", fontsize=9)
        plt.grid(True, alpha=0.3)
        plt.tight_layout()
        plt.savefig(PLOTS_DIR / fname, dpi=200)
        plt.close()


def plot_heatmaps(sweep_df: pd.DataFrame) -> None:
    """Generates visualizations 5-8: 2D heatmaps across both thresholds."""
    specs = [
        ("F1", "05_heatmap_f1.png", "F1-Score Across Alert Thresholds", "YlGnBu"),
        ("Recall", "06_heatmap_recall.png", "Recall (Sensitivity) Across Alert Thresholds", "YlOrRd"),
        ("Precision", "07_heatmap_precision.png", "Precision Across Alert Thresholds", "BuGn"),
        ("Specificity", "08_heatmap_specificity.png", "Specificity Across Alert Thresholds", "PuBu"),
    ]
    for col, fname, title, cmap in specs:
        piv = sweep_df.pivot(index="upper_bound_threshold", columns="prob_threshold", values=col)
        piv = piv.sort_index(ascending=False)
        plt.figure(figsize=(10.5, 4.5))
        ax = sns.heatmap(piv, annot=True, fmt=".3f", cmap=cmap, vmin=0.0, vmax=1.0, linewidths=0.5)
        # Highlight current operating point (prob=0.85, upper=5.5)
        col_idx = list(piv.columns).index(REF_PROB)
        row_idx = list(piv.index).index(REF_UPPER)
        ax.add_patch(plt.Rectangle((col_idx, row_idx), 1, 1, fill=False, edgecolor="red", lw=3))
        plt.title(f"{title} (Red Box = Current 0.85 / 5.5)")
        plt.xlabel("Probability Threshold P(strain >= 4.0)")
        plt.ylabel("Upper Bound Threshold (p95)")
        plt.tight_layout()
        plt.savefig(PLOTS_DIR / fname, dpi=200)
        plt.close()


def plot_confusion_matrices(configs: List[Tuple[str, pd.Series]]) -> None:
    """Section 6D: Plots side-by-side confusion matrices for key operating points."""
    n_cfg = len(configs)
    fig, axes = plt.subplots(1, n_cfg, figsize=(4.5 * n_cfg, 4.2))
    if n_cfg == 1:
        axes = [axes]
    for ax, (label, row) in zip(axes, configs):
        mat = np.array([[row["TN"], row["FP"]], [row["FN"], row["TP"]]])
        sns.heatmap(
            mat, annot=True, fmt="d", cmap="Blues", cbar=False, ax=ax,
            xticklabels=["Pred Low (<4)", "Pred High (>=4)"],
            yticklabels=["Actual Low (<4)", "Actual High (>=4)"],
        )
        ax.set_title(
            f"{label}\n(p>={row['prob_threshold']:.2f} OR p95>={row['upper_bound_threshold']:.1f})\n"
            f"F1={row['F1']:.3f} | Rec={row['Recall']:.3f} | Spec={row['Specificity']:.3f}",
            fontsize=10,
        )
    plt.tight_layout()
    plt.savefig(PLOTS_DIR / "09_confusion_matrices.png", dpi=200)
    plt.close()


def compute_subject_variation(df: pd.DataFrame, configs: List[Tuple[str, pd.Series]]) -> pd.DataFrame:
    """Section 8: Per-subject LOSO variation for selected operating points."""
    rows = []
    for label, cfg in configs:
        p_thr = float(cfg["prob_threshold"])
        u_thr = float(cfg["upper_bound_threshold"])
        for subj, grp in df.groupby("subject"):
            yt = grp["actual_high_strain"].values.astype(int)
            ap = ((grp["prob_ge_40"].values >= p_thr) | (grp["p95"].values >= u_thr)).astype(int)
            m = compute_binary_metrics(yt, ap)
            rows.append({
                "Config": label,
                "subject": subj,
                "n_epochs": len(grp),
                "n_high_strain": int(yt.sum()),
                **{k: m[k] for k in ["TP", "TN", "FP", "FN", "Precision", "Recall", "Specificity", "F1", "Alerts"]},
            })
    return pd.DataFrame(rows)


def write_technical_report(
    df: pd.DataFrame,
    checks: Dict,
    sweep_df: pd.DataFrame,
    roc_auc: float,
    pr_auc: float,
    ref_row: pd.Series,
    best_f1_row: pd.Series,
    best_qual_row: Optional[pd.Series],
    best_rec_spec80_row: pd.Series,
    qualifying_df: pd.DataFrame,
    subj_var_df: pd.DataFrame,
) -> None:
    n_subj = df["subject"].nunique()
    n_rows = len(df)

    # Summary of subject-level variation for Current vs Recommended
    subj_summary_lines = []
    for cfg_name in subj_var_df["Config"].unique():
        sub = subj_var_df[subj_var_df["Config"] == cfg_name]
        pos_sub = sub[sub["n_high_strain"] > 0]
        subj_summary_lines.append(
            f"- **{cfg_name}:** Per-subject Alert Count min/median/max = "
            f"{int(sub['Alerts'].min())}/{sub['Alerts'].median():.1f}/{int(sub['Alerts'].max())}; "
            f"Specificity min/median/max = {sub['Specificity'].min():.3f}/{sub['Specificity'].median():.3f}/{sub['Specificity'].max():.3f}; "
            f"Recall (among {len(pos_sub)} subjects with >=1 high-strain epoch) min/median/max = "
            f"{pos_sub['Recall'].min():.3f}/{pos_sub['Recall'].median():.3f}/{pos_sub['Recall'].max():.3f}."
        )

    qual_text = (
        f"**{len(qualifying_df)} configuration(s) satisfy all four targets** (`Recall >= 0.75`, `Specificity >= 0.80`, `Precision >= 0.65`, `F1 >= 0.70`):"
        if len(qualifying_df) > 0
        else "**NO configuration out of all 40 combinations satisfies all four target criteria simultaneously** (`Recall >= 0.75`, `Specificity >= 0.80`, `Precision >= 0.65`, `F1 >= 0.70`)."
    )

    lines = [
        "# BioEcho Alert Threshold Sensitivity Analysis — Technical Report\n",
        "## 1. Model, Dataset & Alert Rule",
        "- **Existing Model Identifier:** `PyMC_AR1_SET_B` (Hierarchical Bayesian Random-Intercept AR(1) + 13 EMG features, no Horseshoe, `draws=1000, tune=1000, chains=4, target_accept=0.95`).",
        f"- **Dataset Size & Subject Count:** `{n_rows}` 5-minute forecast pairs across `{n_subj}` participants (`actual_high_strain >= 4.0`: `{checks['n_pos']}` [{100*checks['n_pos']/n_rows:.1f}%]; `< 4.0`: `{checks['n_neg']}` [{100*checks['n_neg']/n_rows:.1f}%]).",
        "- **Alert Rule Structure:** Trigger alert if `P(future_strain >= 4.0) >= prob_threshold` **OR** `p95 >= upper_bound_threshold`, where `p95` is the **95th percentile** of the posterior predictive distribution `y_pp` (`np.percentile(y_pp, 95.0)`).",
        "- **Current Reference Configuration:** `(prob_threshold = 0.85, upper_bound_threshold = 5.5)`.\n",
        "## 2. Data Validation & Threshold-Invariant Discrimination",
        f"- **Exact Count Check:** `N={checks['n']}` (319 ✓), High-strain=`{checks['n_pos']}` (90 ✓), Low-strain=`{checks['n_neg']}` (229 ✓).",
        f"- **Reference Reproduction:** `TP={ref_row['TP']}, TN={ref_row['TN']}, FP={ref_row['FP']}, FN={ref_row['FN']}` (`Exact match with 26/223/6/64: {checks['cm_exact_match']}`).",
        f"- **Threshold-Invariant Continuous Discrimination (`P(strain >= 4.0)`):**",
        f"  - **ROC-AUC:** `{roc_auc:.4f}` (constant across all 40 binary threshold pairs)",
        f"  - **PR-AUC:** `{pr_auc:.4f}` (baseline random precision = `{checks['n_pos']/n_rows:.4f}`; constant across all 40 binary threshold pairs)\n",
        "## 3. Target Criteria Assessment & Top Operating Points",
        qual_text,
        "",
        df_to_md(qualifying_df) if len(qualifying_df) > 0 else "_No qualifying rows._",
        "\n### Key Operating Points Comparison",
    ]

    key_rows = [
        {"Role": "Current Reference (0.85 / 5.5)", **ref_row.to_dict()},
        {"Role": "Best F1", **best_f1_row.to_dict()},
        {"Role": "Highest Recall w/ Spec >= 0.80", **best_rec_spec80_row.to_dict()},
    ]
    if best_qual_row is not None:
        key_rows.append({"Role": "Best Qualifying Targets", **best_qual_row.to_dict()})

    key_cols = ["Role", "prob_threshold", "upper_bound_threshold", "TP", "TN", "FP", "FN", "Precision", "Recall", "Specificity", "F1", "Accuracy", "Alerts", "Alert_Rate"]
    lines.append(df_to_md(pd.DataFrame(key_rows)[key_cols]))

    lines.extend([
        "\n### Top 10 Configurations Ranked by F1-Score",
        df_to_md(sweep_df.sort_values("F1", ascending=False).head(10)[["prob_threshold", "upper_bound_threshold", "TP", "TN", "FP", "FN", "Precision", "Recall", "Specificity", "F1", "Alerts"]]),
        "\n## 4. Metric Definitions",
        "- **Precision:** `TP / (TP + FP)` — fraction of alerts that were truly high strain (`>= 4.0`).",
        "- **Recall (Sensitivity):** `TP / (TP + FN)` — fraction of true high-strain epochs caught.",
        "- **Specificity:** `TN / (TN + FP)` — fraction of low-strain epochs correctly left unalerted (`1 - FPR`).",
        "- **F1-score:** `2 * Precision * Recall / (Precision + Recall)`.",
        "- **Accuracy:** `(TP + TN) / N`.",
        "- **Alert Rate:** `(TP + FP) / N`; **FPR:** `FP / (FP + TN)`; **FNR:** `FN / (FN + TP)`.\n",
        "## 5. Validation, Leakage Prevention & Subject-Level Variation",
        "- **Evaluation Split Status:** These 319 rows are **Leave-One-Subject-Out (LOSO) held-out test-fold predictions** (out-of-sample per participant, cold-start on participant random intercept).",
        "- **Exploratory Warning (No Leakage Allowed):** Selecting an operating point (`prob_threshold`, `upper_bound_threshold`) directly on these 319 LOSO predictions is **post-hoc exploratory analysis**. Do **not** present the chosen threshold's metrics as an unbiased prospective test score; confirm the chosen threshold via nested LOSO or a fresh prospective cohort before changing production config.",
        *subj_summary_lines,
        "\n## 6. Recommended Operating Point & Trade-offs",
        f"- **Current `(0.85, 5.5)`:** Ultra-conservative (`Specificity = {ref_row['Specificity']:.3f}`, `FP = {ref_row['FP']}`), but misses `{ref_row['FN']}/{checks['n_pos']}` high-strain epochs (`Recall = {ref_row['Recall']:.3f}`).",
        f"- **Best F1 `({best_f1_row['prob_threshold']:.2f}, {best_f1_row['upper_bound_threshold']:.1f})`:** Raises F1 from `{ref_row['F1']:.3f}` to `{best_f1_row['F1']:.3f}` (`Recall = {best_f1_row['Recall']:.3f}`, `Precision = {best_f1_row['Precision']:.3f}`, `Specificity = {best_f1_row['Specificity']:.3f}`, `FP = {best_f1_row['FP']}`).",
        f"- **Highest Recall with Specificity >= 0.80 `({best_rec_spec80_row['prob_threshold']:.2f}, {best_rec_spec80_row['upper_bound_threshold']:.1f})`:** Achieves `Recall = {best_rec_spec80_row['Recall']:.3f}` while maintaining `Specificity = {best_rec_spec80_row['Specificity']:.3f}` (`Precision = {best_rec_spec80_row['Precision']:.3f}`, `F1 = {best_rec_spec80_row['F1']:.3f}`).",
        "- **Limitation:** Because predictions are cold-start LOSO (no prior ratings for the held-out user to learn `alpha_u`), uncertainty `sigma` is wider than a personalized model; additionally, only 21 subjects (`90` positive epochs) are represented, and threshold selection here is exploratory.",
    ])

    (OUT_DIR / "technical_report.md").write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    if not PRED_CSV.exists():
        print(f"ERROR: Saved predictions file not found: {PRED_CSV}")
        print("Run `DataAnalysis\\export_pymc_ar1_predictions.py` first to generate the saved PyMC_AR1_SET_B predictions.")
        sys.exit(1)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    PLOTS_DIR.mkdir(parents=True, exist_ok=True)

    df = pd.read_csv(PRED_CSV)
    checks = validate_predictions(df)
    sweep_df, roc_auc, pr_auc = run_sweep(df)

    # Save 40-config table
    sweep_df.to_csv(OUT_DIR / "threshold_sweep_40_configs.csv", index=False)

    # Qualifying configurations (Section 6B)
    qualifying_df = sweep_df[sweep_df["meets_all_targets"]].sort_values("F1", ascending=False).reset_index(drop=True)
    qualifying_df.to_csv(OUT_DIR / "qualifying_targets_configs.csv", index=False)

    ref_row = sweep_df[sweep_df["is_current_ref"]].iloc[0]
    best_f1_row = sweep_df.sort_values(["F1", "Recall"], ascending=False).iloc[0]
    best_qual_row = qualifying_df.iloc[0] if len(qualifying_df) > 0 else None

    spec80 = sweep_df[sweep_df["Specificity"] >= TARGET_SPEC]
    best_rec_spec80_row = spec80.sort_values(["Recall", "F1"], ascending=False).iloc[0]

    cm_configs = [
        ("Current (0.85 / 5.5)", ref_row),
        ("Best F1", best_f1_row),
        ("Max Recall (Spec>=0.80)", best_rec_spec80_row),
    ]
    if best_qual_row is not None:
        cm_configs.append(("Best Qualifying Targets", best_qual_row))

    plot_line_curves(sweep_df)
    plot_heatmaps(sweep_df)
    plot_confusion_matrices(cm_configs)

    subj_var_df = compute_subject_variation(df, cm_configs)
    subj_var_df.to_csv(OUT_DIR / "subject_level_variation.csv", index=False)

    write_technical_report(
        df, checks, sweep_df, roc_auc, pr_auc,
        ref_row, best_f1_row, best_qual_row, best_rec_spec80_row,
        qualifying_df, subj_var_df,
    )

    print(f"\nOffline sensitivity analysis complete! Results written to: {OUT_DIR}")
    print(f"ROC-AUC = {roc_auc:.4f} | PR-AUC = {pr_auc:.4f}")
    print(f"All 4 targets met by any config? {'YES (' + str(len(qualifying_df)) + ')' if len(qualifying_df) else 'NO (0 of 40)'}")


if __name__ == "__main__":
    main()
