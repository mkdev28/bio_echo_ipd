"""
DataAnalysis/full_eda_report.py
===============================
Pulls live telemetry from Supabase (user_profiles, sessions, epoch_features),
applies TensionBudget preprocessing guardrails, runs Phases 1-4 EDA
(audit, demographics, minute-wise trajectories, pooled vs within-subject
correlations, bilateral symmetry, VIF multicollinearity), and generates
plots + a quantitative markdown report in DataAnalysis/.
"""

import os
import sys
import warnings
from pathlib import Path
from typing import Dict, List, Tuple

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import seaborn as sns
import requests
from dotenv import load_dotenv
from scipy import stats
from sklearn.linear_model import LinearRegression
from sklearn.preprocessing import StandardScaler

warnings.filterwarnings("ignore", category=FutureWarning)

# ---------------------------------------------------------------------------
# Paths & Constants
# ---------------------------------------------------------------------------
SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent
DATA_DIR = SCRIPT_DIR / "data"
PLOTS_DIR = SCRIPT_DIR / "plots"
REPORT_PATH = SCRIPT_DIR / "eda_report.md"

TESTER_USERS = {"FeatureTester", "PayloadTester", "SchemaTester"}

NUMERIC_FEATURES = [
    "composite_score",
    "eindex_live_left", "eindex_live_right",
    "eindex_cumulative_left", "eindex_cumulative_right",
    "short_suma_penalty_left", "short_suma_penalty_right",
    "total_suma_bursts_left", "total_suma_bursts_right",
    "gap_frequency_left", "gap_frequency_right",
    "apdf_10_left", "apdf_10_right",
    "apdf_50_left", "apdf_50_right",
    "apdf_90_left", "apdf_90_right",
    "asymmetry_index_ai",
    "mdf_hz_left", "mdf_hz_right",
    "mnf_hz_left", "mnf_hz_right",
    "fatigue_slope_left", "fatigue_slope_right",
    "calibration_rms_left", "calibration_rms_right",
    "elapsed_minutes",
]

BILATERAL_PAIRS = [
    ("eindex_live_left", "eindex_live_right"),
    ("eindex_cumulative_left", "eindex_cumulative_right"),
    ("apdf_10_left", "apdf_10_right"),
    ("apdf_50_left", "apdf_50_right"),
    ("apdf_90_left", "apdf_90_right"),
    ("gap_frequency_left", "gap_frequency_right"),
    ("short_suma_penalty_left", "short_suma_penalty_right"),
    ("total_suma_bursts_left", "total_suma_bursts_right"),
    ("mdf_hz_left", "mdf_hz_right"),
    ("mnf_hz_left", "mnf_hz_right"),
    ("fatigue_slope_left", "fatigue_slope_right"),
]

sns.set_theme(style="whitegrid", palette="muted")


# ---------------------------------------------------------------------------
# 1. Supabase Extraction (via PostgREST API)
# ---------------------------------------------------------------------------
def fetch_all_rows(url: str, key: str, table_name: str, batch_size: int = 1000) -> pd.DataFrame:
    """Paginates through a Supabase table via PostgREST to bypass the 1000-row API cap."""
    endpoint = f"{url.rstrip('/')}/rest/v1/{table_name}"
    headers = {
        "apikey": key,
        "Authorization": f"Bearer {key}",
        "Accept": "application/json",
    }
    rows: List[dict] = []
    offset = 0
    while True:
        params = {"select": "*", "limit": batch_size, "offset": offset}
        resp = requests.get(endpoint, headers=headers, params=params, timeout=30)
        resp.raise_for_status()
        batch = resp.json()
        if not batch:
            break
        rows.extend(batch)
        if len(batch) < batch_size:
            break
        offset += batch_size
    return pd.DataFrame(rows)


def load_from_supabase() -> Tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Connects to Supabase using .env credentials and exports raw tables."""
    load_dotenv(PROJECT_ROOT / ".env")
    url = os.getenv("SUPABASE_URL")
    key = os.getenv("SUPABASE_KEY")
    if not url or not key:
        raise RuntimeError("SUPABASE_URL or SUPABASE_KEY is missing in .env")

    print("Fetching user_profiles, sessions, and epoch_features from Supabase...")
    profiles = fetch_all_rows(url, key, "user_profiles")
    sessions = fetch_all_rows(url, key, "sessions")
    epochs = fetch_all_rows(url, key, "epoch_features")

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    profiles.to_csv(DATA_DIR / "raw_user_profiles.csv", index=False)
    sessions.to_csv(DATA_DIR / "raw_sessions.csv", index=False)
    epochs.to_csv(DATA_DIR / "raw_epoch_features.csv", index=False)
    print(f"Exported raw tables: profiles={len(profiles)}, sessions={len(sessions)}, epochs={len(epochs)}")
    return profiles, sessions, epochs


# ---------------------------------------------------------------------------
# 2. Preprocessing & Phase 1: Data Audit
# ---------------------------------------------------------------------------
def preprocess_and_audit(
    profiles: pd.DataFrame, sessions: pd.DataFrame, epochs: pd.DataFrame
) -> Tuple[pd.DataFrame, Dict]:
    """Merges tables, removes test accounts, derives Age/BMI/targets, and audits quality."""
    audit: Dict = {}
    audit["raw_profiles"] = len(profiles)
    audit["raw_sessions"] = len(sessions)
    audit["raw_epochs"] = len(epochs)

    # Merge epoch_features -> sessions -> user_profiles
    df = epochs.merge(sessions, on="session_id", how="left", suffixes=("", "_sess"))
    df = df.merge(profiles, on="user_name", how="left", suffixes=("", "_prof"))

    # Remove test accounts
    test_mask = df["user_name"].isin(TESTER_USERS) | df["user_name"].isna()
    audit["removed_test_or_null_user_epochs"] = int(test_mask.sum())
    df = df[~test_mask].copy()

    # Sort chronologically within each session
    df["session_id"] = df["session_id"].astype(str)
    df["epoch_index"] = pd.to_numeric(df["epoch_index"], errors="coerce")
    df = df.sort_values(["session_id", "epoch_index"]).reset_index(drop=True)

    # Derive Age (years) and BMI (kg/m^2)
    birth_dt = pd.to_datetime(df["birth_date"], errors="coerce")
    # Invalid placeholder birth_date like '1900-01-01' -> NaT
    birth_dt = birth_dt.where(birth_dt.dt.year > 1920)
    sess_dt = pd.to_datetime(df["start_time"], unit="s", errors="coerce")
    df["age_years"] = (sess_dt - birth_dt).dt.days / 365.25
    df["height_cm"] = pd.to_numeric(df["height_cm"], errors="coerce")
    df["weight_kg"] = pd.to_numeric(df["weight_kg"], errors="coerce")
    valid_hw = (df["height_cm"] > 50) & (df["weight_kg"] > 20)
    df["bmi"] = np.where(valid_hw, df["weight_kg"] / ((df["height_cm"] / 100.0) ** 2), np.nan)

    # Enforce spectral missingness guardrail: nullify MDF/MNF/slope when mdf_computed == 0
    for side in ("left", "right"):
        flag_col = f"mdf_computed_{side}"
        if flag_col in df.columns:
            not_computed = df[flag_col].fillna(0) != 1
            for prefix in ("mdf_hz", "mnf_hz", "fatigue_slope"):
                col = f"{prefix}_{side}"
                if col in df.columns:
                    df.loc[not_computed, col] = np.nan

    # Create t+5 min future target and delta_strain within each session (consecutive epochs)
    df["next_epoch_index"] = df.groupby("session_id")["epoch_index"].shift(-1)
    df["next_strain"] = df.groupby("session_id")["subjective_strain_cr10"].shift(-1)
    consecutive = (df["next_epoch_index"] - df["epoch_index"]) == 1
    df["target_future_strain"] = np.where(consecutive, df["next_strain"], np.nan)
    df["delta_strain"] = df["target_future_strain"] - df["subjective_strain_cr10"]

    # Audit metrics
    audit["clean_epochs"] = len(df)
    audit["clean_sessions"] = df["session_id"].nunique()
    audit["clean_subjects"] = df["user_name"].nunique()
    audit["labeled_epochs"] = int((df["strain_reported"] == 1).sum())
    audit["labeled_pct"] = 100.0 * audit["labeled_epochs"] / max(len(df), 1)
    audit["future_pairs"] = int(
        (df["subjective_strain_cr10"].notna() & df["target_future_strain"].notna()).sum()
    )
    audit["mdf_valid_left_pct"] = 100.0 * df["mdf_computed_left"].fillna(0).eq(1).mean()
    audit["mdf_valid_right_pct"] = 100.0 * df["mdf_computed_right"].fillna(0).eq(1).mean()
    audit["n_windows_ge_300_left_pct"] = 100.0 * (df["n_windows_left"].fillna(0) >= 300).mean()
    audit["n_windows_ge_300_right_pct"] = 100.0 * (df["n_windows_right"].fillna(0) >= 300).mean()
    audit["processing_versions"] = df["processing_version"].fillna("unknown").value_counts().to_dict()
    audit["epochs_per_subject"] = (
        df.groupby("user_name")
        .agg(
            sessions=("session_id", "nunique"),
            total_epochs=("epoch_index", "count"),
            labeled_epochs=("subjective_strain_cr10", lambda s: int(s.notna().sum())),
            max_minutes=("elapsed_minutes", "max"),
        )
        .reset_index()
    )

    df.to_csv(DATA_DIR / "cleaned_merged_dataset.csv", index=False)
    return df, audit


# ---------------------------------------------------------------------------
# 3. Phase 2: Demographic Analysis
# ---------------------------------------------------------------------------
def analyze_demographics(df: pd.DataFrame) -> Tuple[pd.DataFrame, pd.DataFrame, List[str]]:
    """Computes subject-level demographic summaries and demographic-vs-strain tests."""
    subj = (
        df.groupby("user_name")
        .agg(
            gender_sex=("gender_sex", "first"),
            age_years=("age_years", "median"),
            height_cm=("height_cm", "median"),
            weight_kg=("weight_kg", "median"),
            bmi=("bmi", "median"),
            cal_rms_left=("calibration_rms_left", "median"),
            cal_rms_right=("calibration_rms_right", "median"),
            mean_apdf50_left=("apdf_50_left", "mean"),
            mean_apdf50_right=("apdf_50_right", "mean"),
            mean_composite=("composite_score", "mean"),
            mean_strain=("subjective_strain_cr10", "mean"),
            n_epochs=("epoch_index", "count"),
        )
        .reset_index()
    )

    demo_cols = ["age_years", "height_cm", "weight_kg", "bmi"]
    summary_rows = []
    for col in demo_cols:
        s = subj[col].dropna()
        if len(s) > 0:
            summary_rows.append({
                "Variable": col,
                "N_subjects": len(s),
                "Mean": s.mean(),
                "SD": s.std(),
                "Median": s.median(),
                "IQR": s.quantile(0.75) - s.quantile(0.25),
                "Min": s.min(),
                "Max": s.max(),
            })
    demo_summary = pd.DataFrame(summary_rows)

    notes: List[str] = []
    # Sex breakdown
    sex_counts = subj["gender_sex"].fillna("Unknown").value_counts()
    notes.append("Subject sex distribution: " + ", ".join(f"{k}={v}" for k, v in sex_counts.items()))

    # Sex comparison on mean_strain (if >=2 groups with >=2 subjects)
    valid_sex = subj.dropna(subset=["gender_sex", "mean_strain"])
    groups = [g["mean_strain"].values for _, g in valid_sex.groupby("gender_sex") if len(g) >= 2]
    group_names = [k for k, g in valid_sex.groupby("gender_sex") if len(g) >= 2]
    if len(groups) == 2:
        stat, p = stats.mannwhitneyu(groups[0], groups[1], alternative="two-sided")
        notes.append(
            f"Mean CR-10 by sex ({group_names[0]} median={np.median(groups[0]):.2f} vs "
            f"{group_names[1]} median={np.median(groups[1]):.2f}): Mann-Whitney U={stat:.1f}, p={p:.4f}"
        )

    # Spearman correlations: demographics vs mean_strain & mean_composite
    for dcol in demo_cols:
        for target in ("mean_strain", "mean_composite", "cal_rms_left"):
            sub = subj[[dcol, target]].dropna()
            if len(sub) >= 4 and sub[dcol].nunique() > 1:
                rho, p = stats.spearmanr(sub[dcol], sub[target])
                notes.append(f"Subject-level Spearman({dcol}, {target}): rho={rho:+.3f}, p={p:.4f} (n={len(sub)})")

    # Plot 1: Subject-level demographic distributions
    fig, axes = plt.subplots(2, 2, figsize=(11, 8))
    for ax, col, title in zip(
        axes.flat,
        demo_cols,
        ["Age (years)", "Height (cm)", "Weight (kg)", "BMI (kg/m²)"],
    ):
        vals = subj[col].dropna()
        if len(vals) > 0:
            sns.histplot(vals, kde=len(vals) >= 4, ax=ax, color="steelblue", bins=min(10, max(3, len(vals))))
        ax.set_title(title)
        ax.set_xlabel(title)
    plt.suptitle("Subject-Level Demographic Distributions", fontsize=14, y=1.02)
    plt.tight_layout()
    plt.savefig(PLOTS_DIR / "01_demographics_distribution.png", dpi=200, bbox_inches="tight")
    plt.close()

    # Plot 2: Demographics vs Mean Strain & Sex Breakdown
    fig, axes = plt.subplots(1, 3, figsize=(14, 4.5))
    sns.boxplot(data=subj, x="gender_sex", y="mean_strain", ax=axes[0], palette="Set2")
    sns.stripplot(data=subj, x="gender_sex", y="mean_strain", ax=axes[0], color="black", alpha=0.6)
    axes[0].set_title("Mean CR-10 Strain by Sex")

    sns.regplot(data=subj, x="age_years", y="mean_strain", ax=axes[1], scatter_kws={"s": 60}, ci=None)
    axes[1].set_title("Age vs Subject Mean CR-10")

    sns.regplot(data=subj, x="bmi", y="mean_strain", ax=axes[2], scatter_kws={"s": 60}, ci=None)
    axes[2].set_title("BMI vs Subject Mean CR-10")

    plt.tight_layout()
    plt.savefig(PLOTS_DIR / "02_demographics_vs_strain.png", dpi=200, bbox_inches="tight")
    plt.close()

    return subj, demo_summary, notes


# ---------------------------------------------------------------------------
# 4. Phase 3: Minute-Wise Temporal Distributions
# ---------------------------------------------------------------------------
def analyze_temporal(df: pd.DataFrame) -> Tuple[pd.DataFrame, Dict]:
    """Analyzes minute-wise trajectories, time-binned distributions, and delta_strain."""
    # Round elapsed_minutes to nearest 5-min mark for clean epoch alignment
    df = df.copy()
    df["minute_bin"] = (np.round(df["elapsed_minutes"] / 5.0) * 5).astype("Int64")

    temporal_tbl = (
        df.groupby("minute_bin")
        .agg(
            n_epochs=("epoch_index", "count"),
            n_labeled=("subjective_strain_cr10", lambda s: int(s.notna().sum())),
            strain_mean=("subjective_strain_cr10", "mean"),
            strain_median=("subjective_strain_cr10", "median"),
            composite_mean=("composite_score", "mean"),
            composite_iqr=("composite_score", lambda s: s.quantile(0.75) - s.quantile(0.25)),
            eindex_cum_left=("eindex_cumulative_left", "mean"),
            eindex_cum_right=("eindex_cumulative_right", "mean"),
            mdf_left_mean=("mdf_hz_left", "mean"),
            mdf_right_mean=("mdf_hz_right", "mean"),
        )
        .reset_index()
    )

    # Delta strain stats
    deltas = df["delta_strain"].dropna()
    delta_stats = {
        "n_deltas": len(deltas),
        "pct_zero_change": float(100.0 * (deltas == 0).mean()) if len(deltas) else 0.0,
        "pct_increase": float(100.0 * (deltas > 0).mean()) if len(deltas) else 0.0,
        "pct_decrease": float(100.0 * (deltas < 0).mean()) if len(deltas) else 0.0,
        "mean_delta": float(deltas.mean()) if len(deltas) else 0.0,
        "std_delta": float(deltas.std()) if len(deltas) else 0.0,
    }

    # Plot 3: Minute-wise trajectories (keep bins with >= 3 epochs for stability)
    plot_bins = temporal_tbl[temporal_tbl["n_epochs"] >= 3]["minute_bin"]
    df_p = df[df["minute_bin"].isin(plot_bins)].copy()

    fig, axes = plt.subplots(2, 2, figsize=(13, 9))
    sns.lineplot(data=df_p, x="minute_bin", y="subjective_strain_cr10", estimator="mean", errorbar=("ci", 95), marker="o", ax=axes[0, 0])
    axes[0, 0].set_title("Subjective Strain (CR-10) over Session Time")
    axes[0, 0].set_xlabel("Elapsed Minutes")

    sns.lineplot(data=df_p, x="minute_bin", y="composite_score", estimator="mean", errorbar=("ci", 95), marker="o", ax=axes[0, 1], color="darkorange")
    axes[0, 1].set_title("Composite Ergonomic Score over Time")
    axes[0, 1].set_xlabel("Elapsed Minutes")

    sns.lineplot(data=df_p, x="minute_bin", y="eindex_cumulative_left", label="Left", marker="o", ax=axes[1, 0])
    sns.lineplot(data=df_p, x="minute_bin", y="eindex_cumulative_right", label="Right", marker="s", ax=axes[1, 0])
    axes[1, 0].set_title("Cumulative EIndex over Time")
    axes[1, 0].set_xlabel("Elapsed Minutes")

    sns.lineplot(data=df_p, x="minute_bin", y="mdf_hz_left", label="Left MDF", marker="o", ax=axes[1, 1])
    sns.lineplot(data=df_p, x="minute_bin", y="mdf_hz_right", label="Right MDF", marker="s", ax=axes[1, 1])
    axes[1, 1].set_title("Median Frequency (MDF Hz, Active Epochs) over Time")
    axes[1, 1].set_xlabel("Elapsed Minutes")

    plt.tight_layout()
    plt.savefig(PLOTS_DIR / "03_minute_wise_trajectories.png", dpi=200, bbox_inches="tight")
    plt.close()

    # Plot 4: Minute-wise score distributions (boxplots by 15-min blocks)
    df["time_block"] = pd.cut(
        df["elapsed_minutes"],
        bins=[-0.1, 15, 30, 45, 60, 999],
        labels=["0-15m", "15-30m", "30-45m", "45-60m", "60m+"],
    )
    fig, axes = plt.subplots(1, 2, figsize=(13, 5))
    sns.boxplot(data=df, x="time_block", y="composite_score", ax=axes[0], palette="Blues")
    axes[0].set_title("Composite Score Distribution by Time Block")
    sns.boxplot(data=df, x="time_block", y="subjective_strain_cr10", ax=axes[1], palette="Oranges")
    axes[1].set_title("Subjective Strain (CR-10) by Time Block")
    plt.tight_layout()
    plt.savefig(PLOTS_DIR / "04_minute_wise_score_boxplots.png", dpi=200, bbox_inches="tight")
    plt.close()

    # Plot 5: CR-10 distribution & Delta CR-10 distribution
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.5))
    sns.histplot(df["subjective_strain_cr10"].dropna(), bins=20, ax=axes[0], color="cornflowerblue")
    axes[0].set_title("Distribution of Subjective Strain (CR-10)")
    axes[0].set_xlabel("CR-10")

    if len(deltas) > 0:
        sns.histplot(deltas, bins=21, ax=axes[1], color="teal")
    axes[1].set_title("5-Min Strain Change (Delta CR-10 = y[t+1] - y[t])")
    axes[1].set_xlabel("Delta CR-10")
    plt.tight_layout()
    plt.savefig(PLOTS_DIR / "05_strain_and_delta_distribution.png", dpi=200, bbox_inches="tight")
    plt.close()

    return temporal_tbl, delta_stats


# ---------------------------------------------------------------------------
# 5. Phase 4: Correlations, Bilateral Symmetry & VIF
# ---------------------------------------------------------------------------
def analyze_correlations_and_vif(df: pd.DataFrame) -> Tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Computes pooled vs within-subject Spearman correlations, bilateral symmetry, and VIF."""
    available_feats = [c for c in NUMERIC_FEATURES if c in df.columns]

    # Demean numeric features & targets per user_name for within-subject correlation
    df_ws = df.copy()
    for col in available_feats + ["subjective_strain_cr10", "target_future_strain"]:
        if col in df_ws.columns:
            df_ws[col] = df_ws[col] - df_ws.groupby("user_name")[col].transform("mean")

    corr_rows = []
    for feat in available_feats:
        # Pooled vs current strain
        sub_c = df[[feat, "subjective_strain_cr10"]].dropna()
        rho_pool_c, p_pool_c = (
            stats.spearmanr(sub_c[feat], sub_c["subjective_strain_cr10"])
            if len(sub_c) >= 5 and sub_c[feat].nunique() > 1
            else (np.nan, np.nan)
        )
        # Within-subject vs current strain
        sub_wc = df_ws[[feat, "subjective_strain_cr10"]].dropna()
        rho_ws_c, p_ws_c = (
            stats.spearmanr(sub_wc[feat], sub_wc["subjective_strain_cr10"])
            if len(sub_wc) >= 5 and sub_wc[feat].nunique() > 1
            else (np.nan, np.nan)
        )
        # Pooled vs future strain (t+5m)
        sub_f = df[[feat, "target_future_strain"]].dropna()
        rho_pool_f, _ = (
            stats.spearmanr(sub_f[feat], sub_f["target_future_strain"])
            if len(sub_f) >= 5 and sub_f[feat].nunique() > 1
            else (np.nan, np.nan)
        )
        # Within-subject vs future strain (t+5m)
        sub_wf = df_ws[[feat, "target_future_strain"]].dropna()
        rho_ws_f, _ = (
            stats.spearmanr(sub_wf[feat], sub_wf["target_future_strain"])
            if len(sub_wf) >= 5 and sub_wf[feat].nunique() > 1
            else (np.nan, np.nan)
        )

        corr_rows.append({
            "feature": feat,
            "pooled_rho_current": rho_pool_c,
            "pooled_p_current": p_pool_c,
            "within_rho_current": rho_ws_c,
            "within_p_current": p_ws_c,
            "pooled_rho_future5m": rho_pool_f,
            "within_rho_future5m": rho_ws_f,
        })

    corr_df = pd.DataFrame(corr_rows).sort_values("within_rho_current", key=lambda s: s.abs(), ascending=False)

    # Bilateral symmetry
    sym_rows = []
    for l_col, r_col in BILATERAL_PAIRS:
        if l_col in df.columns and r_col in df.columns:
            sub = df[[l_col, r_col]].dropna()
            if len(sub) >= 5:
                rho, p = stats.spearmanr(sub[l_col], sub[r_col])
                sym_rows.append({"metric": l_col.replace("_left", ""), "n": len(sub), "spearman_rho": rho, "p_value": p})
    sym_df = pd.DataFrame(sym_rows)

    # VIF on standardized complete-case predictors (exclude mnf/fatigue_slope if sparse, or median-impute for VIF)
    vif_feats = [c for c in available_feats if df[c].notna().mean() > 0.5 and df[c].nunique() > 1]
    X_vif = df[vif_feats].copy()
    X_vif = X_vif.fillna(X_vif.median())
    X_scaled = StandardScaler().fit_transform(X_vif)

    vif_rows = []
    for i, col in enumerate(vif_feats):
        y_i = X_scaled[:, i]
        X_other = np.delete(X_scaled, i, axis=1)
        r2 = LinearRegression().fit(X_other, y_i).score(X_other, y_i)
        vif = 1.0 / max(1.0 - r2, 1e-6)
        vif_rows.append({"feature": col, "VIF": vif})
    vif_df = pd.DataFrame(vif_rows).sort_values("VIF", ascending=False)

    # Plot 6: Pooled vs Within-Subject Correlation Comparison
    top_corr = corr_df.head(15).melt(
        id_vars="feature",
        value_vars=["pooled_rho_current", "within_rho_current"],
        var_name="Type",
        value_name="Spearman_rho",
    )
    plt.figure(figsize=(10, 6.5))
    sns.barplot(data=top_corr, y="feature", x="Spearman_rho", hue="Type", palette="Set1")
    plt.axvline(0, color="black", linewidth=0.8)
    plt.title("Top 15 Features: Pooled vs. Within-Subject Spearman Correlation with CR-10")
    plt.tight_layout()
    plt.savefig(PLOTS_DIR / "06_correlation_pooled_vs_within.png", dpi=200, bbox_inches="tight")
    plt.close()

    # Plot 7: Feature Correlation Heatmap (key features)
    heat_cols = [
        c for c in [
            "composite_score", "eindex_live_left", "eindex_live_right",
            "eindex_cumulative_left", "eindex_cumulative_right",
            "apdf_50_left", "apdf_50_right", "gap_frequency_left", "gap_frequency_right",
            "mdf_hz_left", "mdf_hz_right", "asymmetry_index_ai",
            "elapsed_minutes", "subjective_strain_cr10"
        ] if c in df.columns
    ]
    plt.figure(figsize=(12, 9.5))
    sns.heatmap(df[heat_cols].corr(method="spearman"), annot=True, fmt=".2f", cmap="coolwarm", vmin=-1, vmax=1)
    plt.title("Spearman Correlation Matrix (Key Physiological Features & Strain)")
    plt.tight_layout()
    plt.savefig(PLOTS_DIR / "07_feature_correlation_heatmap.png", dpi=200, bbox_inches="tight")
    plt.close()

    # Plot 8: VIF Multicollinearity Barplot
    plt.figure(figsize=(10, 6.5))
    sns.barplot(data=vif_df.head(15), y="feature", x="VIF", color="indianred")
    plt.axvline(5, color="orange", linestyle="--", label="VIF = 5 (Moderate)")
    plt.axvline(10, color="red", linestyle="--", label="VIF = 10 (Severe)")
    plt.xscale("log")
    plt.legend()
    plt.title("Top 15 Features by Variance Inflation Factor (VIF, log scale)")
    plt.tight_layout()
    plt.savefig(PLOTS_DIR / "08_vif_multicollinearity.png", dpi=200, bbox_inches="tight")
    plt.close()

    return corr_df, sym_df, vif_df


# ---------------------------------------------------------------------------
# 6. Markdown Report Writer
# ---------------------------------------------------------------------------
def df_to_md(df: pd.DataFrame) -> str:
    """Formats a DataFrame as a GitHub-flavored Markdown table without requiring tabulate."""
    if df.empty:
        return "_No data available._"
    cols = [str(c) for c in df.columns]
    header = "| " + " | ".join(cols) + " |"
    sep = "| " + " | ".join(["---"] * len(cols)) + " |"
    rows = [
        "| " + " | ".join(str(v) for v in row) + " |"
        for row in df.itertuples(index=False, name=None)
    ]
    return "\n".join([header, sep, *rows])


def write_markdown_report(
    audit: Dict,
    demo_summary: pd.DataFrame,
    demo_notes: List[str],
    temporal_tbl: pd.DataFrame,
    delta_stats: Dict,
    corr_df: pd.DataFrame,
    sym_df: pd.DataFrame,
    vif_df: pd.DataFrame,
) -> None:
    lines = [
        "# TensionBudget / BioEcho — Automated Supabase EDA Report\n",
        "## Phase 1: Data Audit & Preprocessing Summary",
        f"- **Raw Supabase rows:** `user_profiles`={audit['raw_profiles']}, `sessions`={audit['raw_sessions']}, `epoch_features`={audit['raw_epochs']}",
        f"- **Removed test/null-user epochs:** {audit['removed_test_or_null_user_epochs']}",
        f"- **Clean analytical dataset:** {audit['clean_epochs']} epochs across {audit['clean_sessions']} sessions and {audit['clean_subjects']} subjects",
        f"- **Labeled strain epochs (`strain_reported == 1`):** {audit['labeled_epochs']} ({audit['labeled_pct']:.1f}%)",
        f"- **Valid consecutive `t -> t+5 min` pairs:** {audit['future_pairs']}",
        f"- **MDF valid (active muscle) rate:** Left={audit['mdf_valid_left_pct']:.1f}%, Right={audit['mdf_valid_right_pct']:.1f}%",
        f"- **Phase 12 buffer integrity (`n_windows >= 300`):** Left={audit['n_windows_ge_300_left_pct']:.1f}%, Right={audit['n_windows_ge_300_right_pct']:.1f}%",
        f"- **Processing versions:** {audit['processing_versions']}\n",
        "### Epochs per Subject",
        df_to_md(audit["epochs_per_subject"]),
        "\n## Phase 2: Subject-Level Demographic Distributions",
        df_to_md(demo_summary.round(2)),
        "",
        *[f"- {n}" for n in demo_notes],
        "\n## Phase 3: Minute-Wise Temporal Distributions",
        df_to_md(temporal_tbl.round(2)),
        "\n### 5-Minute Strain Change (`delta_strain`)",
        f"- Total consecutive labeled pairs: {delta_stats['n_deltas']}",
        f"- Zero change (`delta == 0`): {delta_stats['pct_zero_change']:.1f}%",
        f"- Strain increased (`delta > 0`): {delta_stats['pct_increase']:.1f}%",
        f"- Strain decreased (`delta < 0`): {delta_stats['pct_decrease']:.1f}%",
        f"- Mean ± SD delta: {delta_stats['mean_delta']:+.3f} ± {delta_stats['std_delta']:.3f}",
        "\n## Phase 4: Correlations, Bilateral Symmetry & Multicollinearity (VIF)",
        "### Top Correlations with Current & Future (+5 min) Strain",
        df_to_md(corr_df.round(3)),
        "\n### Bilateral Symmetry (Left vs Right Spearman ρ)",
        df_to_md(sym_df.round(3)),
        "\n### Multicollinearity (Variance Inflation Factor)",
        df_to_md(vif_df.round(2)),
        "\n## Generated Plots",
        "All 8 plots are saved in `DataAnalysis/plots/`.",
    ]
    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")
    print(f"Saved report to {REPORT_PATH}")


def main() -> None:
    PLOTS_DIR.mkdir(parents=True, exist_ok=True)
    profiles, sessions, epochs = load_from_supabase()
    df, audit = preprocess_and_audit(profiles, sessions, epochs)
    _, demo_summary, demo_notes = analyze_demographics(df)
    temporal_tbl, delta_stats = analyze_temporal(df)
    corr_df, sym_df, vif_df = analyze_correlations_and_vif(df)
    write_markdown_report(audit, demo_summary, demo_notes, temporal_tbl, delta_stats, corr_df, sym_df, vif_df)
    print("Done! All data, plots, and report generated in DataAnalysis/.")


if __name__ == "__main__":
    main()
