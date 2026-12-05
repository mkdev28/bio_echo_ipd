"""
scripts/experiment2_cumulative_load_analysis.py
==============================================
BioEcho Experiment 2: Cumulative Muscle Load and Recovery Analysis
Audits whether cumulative sEMG load adds information beyond elapsed working time.

Includes:
  - Experiment A: Time-only baseline (elapsed_minutes vs Borg strain).
  - Experiment B: Cumulative EIndex tracking & partial correlation controlling for time.
  - Experiment C: Dose and recovery model: Dose(t) = lambda * Dose(t-1) + EIndex(t)
                  across predeclared lambda in [0.0, 0.5, 0.7, 0.8, 0.85, 0.9, 0.95, 0.98, 1.0].
  - Experiment D: Strict LOSO comparison of all approaches.
  - Rest period EMG activity audit on strain decreases (Delta y < 0).
  - Publication-quality visualization generation saved to artifact directory.
"""
import os
import sys
import json
from pathlib import Path
import numpy as np
import pandas as pd
from scipy import stats
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from sklearn.linear_model import Ridge, LinearRegression
from sklearn.preprocessing import StandardScaler
from dotenv import load_dotenv
import requests

# Set output directories
ROOT_DIR = Path(__file__).resolve().parent.parent
ARTIFACT_DIR = Path(r"C:\Users\mohit\.gemini\antigravity\brain\d127d276-fc22-4fa1-81a0-96b5aabaaad6")
SCRATCH_DIR = ARTIFACT_DIR / "scratch"
SCRATCH_DIR.mkdir(parents=True, exist_ok=True)

load_dotenv(ROOT_DIR / ".env")
SUPABASE_URL = os.getenv("SUPABASE_URL")
SUPABASE_KEY = os.getenv("SUPABASE_KEY")

if not SUPABASE_URL or not SUPABASE_KEY:
    print("FATAL: SUPABASE_URL or SUPABASE_KEY missing.")
    sys.exit(1)

headers = {
    "apikey": SUPABASE_KEY,
    "Authorization": f"Bearer {SUPABASE_KEY}",
}

print("Fetching data from Supabase...")
r = requests.get(f"{SUPABASE_URL}/rest/v1/v_ml_training_pairs?select=*&limit=1000", headers=headers)
r.raise_for_status()
df_raw = pd.DataFrame(r.json())

TESTER_USERS = [
    "FeatureTester", 
    "PayloadTester", 
    "SchemaTester", 
    "cloud_smoke_desktop_subject", 
    "cloud_smoke_web_subject"
]

df = df_raw[~df_raw["user_name"].isin(TESTER_USERS)].copy()
df["user_name"] = df["user_name"].replace({"Lavish": "Lavish Jain"})
df["session_id"] = df["session_id"].astype(str)
df["epoch_index"] = df["epoch_index"].astype(int)
df = df.sort_values(["user_name", "session_id", "epoch_index"]).reset_index(drop=True)

# Build strict forward consecutive pairs (t -> t+1)
strain_lookup = {}
for _, row in df.iterrows():
    if row["strain_reported"] == 1 and not pd.isna(row["subjective_strain_cr10"]):
        strain_lookup[(row["session_id"], row["epoch_index"])] = float(row["subjective_strain_cr10"])

targets = []
for _, row in df.iterrows():
    next_epoch = row["epoch_index"] + 1
    key = (row["session_id"], next_epoch)
    if key in strain_lookup:
        targets.append(strain_lookup[key])
    else:
        targets.append(np.nan)

df["target_future_strain"] = targets

# Full labeled epochs dataset (N=261) for concurrent load analysis
df_labeled = df[(df["strain_reported"] == 1) & (df["subjective_strain_cr10"].notna())].copy().reset_index(drop=True)
df_labeled["y"] = df_labeled["subjective_strain_cr10"].astype(float)
df_labeled["eindex_live_mean"] = 0.5 * (df_labeled["eindex_live_left"] + df_labeled["eindex_live_right"])
df_labeled["eindex_cumulative_mean"] = 0.5 * (df_labeled["eindex_cumulative_left"] + df_labeled["eindex_cumulative_right"])

# Consecutive 5-minute forecasting pairs (N=227) for predictive evaluation
df_pairs = df[
    df["target_future_strain"].notna() & 
    df["subjective_strain_cr10"].notna()
].copy().reset_index(drop=True)
df_pairs["y_current"] = df_pairs["subjective_strain_cr10"].astype(float)
df_pairs["y_next"] = df_pairs["target_future_strain"].astype(float)
df_pairs["delta_y"] = df_pairs["y_next"] - df_pairs["y_current"]
df_pairs["eindex_live_mean"] = 0.5 * (df_pairs["eindex_live_left"] + df_pairs["eindex_live_right"])
df_pairs["eindex_cumulative_mean"] = 0.5 * (df_pairs["eindex_cumulative_left"] + df_pairs["eindex_cumulative_right"])

print(f"Dataset ready: Labeled Epochs={len(df_labeled)}, Consecutive Pairs={len(df_pairs)}, Users={df_pairs['user_name'].nunique()}")

# ---------------------------------------------------------------------------
# EXPERIMENT A: TIME-ONLY BASELINE
# ---------------------------------------------------------------------------
print("\n" + "="*80)
print("EXPERIMENT A: TIME-ONLY BASELINE (ELAPSED_MINUTES vs BORG STRAIN)")
print("="*80)

# Across subjects correlation
r_time_across, p_time_across = stats.pearsonr(df_labeled["elapsed_minutes"], df_labeled["y"])
rho_time_across, p_rho_across = stats.spearmanr(df_labeled["elapsed_minutes"], df_labeled["y"])

# Within subject correlation (demeaned)
df_labeled["time_demeaned"] = df_labeled.groupby("user_name")["elapsed_minutes"].transform(lambda s: s - s.mean())
df_labeled["y_demeaned"] = df_labeled.groupby("user_name")["y"].transform(lambda s: s - s.mean())
r_time_within, p_time_within = stats.pearsonr(df_labeled["time_demeaned"], df_labeled["y_demeaned"])

# Per-subject within-subject correlations
time_subj_corrs = []
for u, grp in df_labeled.groupby("user_name"):
    if len(grp) >= 5 and grp["elapsed_minutes"].std() > 1e-6 and grp["y"].std() > 1e-6:
        ru, pu = stats.pearsonr(grp["elapsed_minutes"], grp["y"])
        time_subj_corrs.append({"user_name": u, "n": len(grp), "r": ru, "p": pu})
df_time_subj = pd.DataFrame(time_subj_corrs)

print(f"Across-Subject: Pearson r = {r_time_across:.4f} (p = {p_time_across:.4e}), Spearman rho = {rho_time_across:.4f}")
print(f"Pooled Within-Subject: Pearson r_w = {r_time_within:.4f} (p = {p_time_within:.4e})")
print(f"Mean Within-Subject r across participants: {df_time_subj['r'].mean():.4f} (Median: {df_time_subj['r'].median():.4f})")

# ---------------------------------------------------------------------------
# EXPERIMENT B: CUMULATIVE EINDEX & PARTIAL CORRELATION
# ---------------------------------------------------------------------------
print("\n" + "="*80)
print("EXPERIMENT B: CUMULATIVE EINDEX vs BORG STRAIN & PARTIAL CORRELATION")
print("="*80)

# Across and within correlations for Cumulative EIndex
r_cumei_across, p_cumei_across = stats.pearsonr(df_labeled["eindex_cumulative_mean"], df_labeled["y"])
df_labeled["cumei_demeaned"] = df_labeled.groupby("user_name")["eindex_cumulative_mean"].transform(lambda s: s - s.mean())
r_cumei_within, p_cumei_within = stats.pearsonr(df_labeled["cumei_demeaned"], df_labeled["y_demeaned"])

# Correlation between Elapsed Time and Cumulative EIndex itself!
r_time_cumei_across, _ = stats.pearsonr(df_labeled["elapsed_minutes"], df_labeled["eindex_cumulative_mean"])
r_time_cumei_within, _ = stats.pearsonr(df_labeled["time_demeaned"], df_labeled["cumei_demeaned"])

print(f"Cumulative EIndex Across-Subject: r = {r_cumei_across:.4f} (p = {p_cumei_across:.4e})")
print(f"Cumulative EIndex Pooled Within-Subject: r_w = {r_cumei_within:.4f} (p = {p_cumei_within:.4e})")
print(f"Collinearity between Elapsed Time and Cumulative EIndex:")
print(f"  - Across: r = {r_time_cumei_across:.4f}")
print(f"  - Within: r_w = {r_time_cumei_within:.4f}")

# Partial correlation: r(y, cumei | time)
# Formula: r_xy_z = (r_xy - r_xz * r_yz) / sqrt((1 - r_xz^2) * (1 - r_yz^2))
def partial_corr(x, y, z):
    r_xy, _ = stats.pearsonr(x, y)
    r_xz, _ = stats.pearsonr(x, z)
    r_yz, _ = stats.pearsonr(y, z)
    num = r_xy - r_xz * r_yz
    den = np.sqrt((1 - r_xz**2) * (1 - r_yz**2))
    return num / den

partial_across = partial_corr(df_labeled["eindex_cumulative_mean"], df_labeled["y"], df_labeled["elapsed_minutes"])
partial_within = partial_corr(df_labeled["cumei_demeaned"], df_labeled["y_demeaned"], df_labeled["time_demeaned"])

print(f"\n--- Partial Correlation: Cumulative EIndex vs Strain (Controlling for Time) ---")
print(f"Partial r (Across subjects): {partial_across:.4f}")
print(f"Partial r_w (Within subjects): {partial_within:.4f}")

# Multiple Regression: Strain ~ Time + Cumulative EIndex (within subject demeaned)
reg_time = LinearRegression(fit_intercept=False).fit(df_labeled[["time_demeaned"]], df_labeled["y_demeaned"])
r2_time = reg_time.score(df_labeled[["time_demeaned"]], df_labeled["y_demeaned"])

reg_cumei = LinearRegression(fit_intercept=False).fit(df_labeled[["cumei_demeaned"]], df_labeled["y_demeaned"])
r2_cumei = reg_cumei.score(df_labeled[["cumei_demeaned"]], df_labeled["y_demeaned"])

reg_both = LinearRegression(fit_intercept=False).fit(df_labeled[["time_demeaned", "cumei_demeaned"]], df_labeled["y_demeaned"])
r2_both = reg_both.score(df_labeled[["time_demeaned", "cumei_demeaned"]], df_labeled["y_demeaned"])

print(f"\n--- Within-Subject Explained Variance (R^2 on Demeaned Strain) ---")
print(f"1. Elapsed Time alone       : R^2 = {r2_time:.4f}")
print(f"2. Cumulative EIndex alone  : R^2 = {r2_cumei:.4f}")
print(f"3. Elapsed Time + Cum. EIndex: R^2 = {r2_both:.4f} (Delta R^2 over Time alone = {r2_both - r2_time:+.4f})")
print(f"Coefficients in joint model: Beta_Time = {reg_both.coef_[0]:.4f}, Beta_CumEI = {reg_both.coef_[1]:.4f}")

# ---------------------------------------------------------------------------
# EXPERIMENT C: DOSE AND RECOVERY MODEL
# ---------------------------------------------------------------------------
print("\n" + "="*80)
print("EXPERIMENT C: DOSE AND RECOVERY MODEL SENSITIVITY SCAN")
print("="*80)

LAMBDA_VALS = [0.0, 0.50, 0.70, 0.80, 0.85, 0.90, 0.95, 0.98, 1.00]

# Compute Dose(t, lambda) per session for both df_labeled and df_pairs
# Dose(0) = 0; Dose(t) = lambda * Dose(t-1) + EIndex_live(t)
dose_results = []

for lam in LAMBDA_VALS:
    doses = []
    for sess, grp in df_labeled.groupby("session_id"):
        grp = grp.sort_values("epoch_index")
        d = 0.0
        for val in grp["eindex_live_mean"].values:
            d = lam * d + val
            doses.append(d)
    df_labeled[f"dose_{lam}"] = doses
    
    # Across correlation
    r_ac, _ = stats.pearsonr(df_labeled[f"dose_{lam}"], df_labeled["y"])
    
    # Within correlation
    dose_dm = df_labeled.groupby("user_name")[f"dose_{lam}"].transform(lambda s: s - s.mean())
    r_wi, _ = stats.pearsonr(dose_dm, df_labeled["y_demeaned"])
    
    # Partial correlation controlling for time
    part_wi = partial_corr(dose_dm, df_labeled["y_demeaned"], df_labeled["time_demeaned"])
    
    dose_results.append({
        "lambda": lam,
        "half_life_min": round(5.0 * np.log(0.5) / np.log(lam), 1) if (0.0 < lam < 1.0) else (0.0 if lam == 0 else np.inf),
        "r_across": round(r_ac, 4),
        "r_within": round(r_wi, 4),
        "partial_r_within_controlling_time": round(part_wi, 4)
    })

df_dose = pd.DataFrame(dose_results)
print(df_dose.to_string(index=False))

# ---------------------------------------------------------------------------
# EXPERIMENT D: STRICT LOSO EVALUATION OF ALL APPROACHES
# ---------------------------------------------------------------------------
print("\n" + "="*80)
print("EXPERIMENT D: STRICT LOSO CROSS-VALIDATION COMPARISON (N=227 PAIRS)")
print("="*80)

# Compute dose features on df_pairs per session
for lam in LAMBDA_VALS:
    doses_p = []
    for sess, grp in df_pairs.groupby("session_id"):
        grp = grp.sort_values("epoch_index")
        d = 0.0
        for val in grp["eindex_live_mean"].values:
            d = lam * d + val
            doses_p.append(d)
    df_pairs[f"dose_{lam}"] = doses_p

EXP_D_MODELS = {
    "1. Persistence Baseline": None,
    "2. Elapsed Time Alone": ["elapsed_minutes"],
    "3. Cumulative EIndex Alone": ["eindex_cumulative_mean"],
    "4. Elapsed Time + Cumulative EIndex": ["elapsed_minutes", "eindex_cumulative_mean"],
    "5. Dose-Recovery (CV-selected lambda)": "DOSE_CV"
}

subjects = sorted(df_pairs["user_name"].unique())
preds_d = {m: np.zeros(len(df_pairs)) for m in EXP_D_MODELS}

for held_out in subjects:
    train_mask = (df_pairs["user_name"] != held_out)
    test_mask = (df_pairs["user_name"] == held_out)
    test_idx = np.where(test_mask)[0]
    
    y_test_curr = df_pairs.loc[test_mask, "y_current"].values
    y_test_next = df_pairs.loc[test_mask, "y_next"].values
    
    for mname, feats in EXP_D_MODELS.items():
        if feats is None:
            # Persistence
            preds_d[mname][test_idx] = y_test_curr
        elif feats == "DOSE_CV":
            # Select best lambda strictly inside training fold using internal cross-validation or correlation
            best_lam = 1.0
            best_train_r = -1.0
            for l_cand in [0.70, 0.85, 0.90, 0.95, 0.98, 1.00]:
                tr_x = df_pairs.loc[train_mask, f"dose_{l_cand}"].values
                tr_y = df_pairs.loc[train_mask, "y_next"].values
                r_cand, _ = stats.pearsonr(tr_x, tr_y)
                if r_cand > best_train_r:
                    best_train_r = r_cand
                    best_lam = l_cand
            
            # Fit model on training fold with best lambda
            X_tr = df_pairs.loc[train_mask, [f"dose_{best_lam}"]].values
            y_tr = df_pairs.loc[train_mask, "y_next"].values
            X_te = df_pairs.loc[test_mask, [f"dose_{best_lam}"]].values
            
            scaler = StandardScaler()
            X_tr_s = scaler.fit_transform(X_tr)
            X_te_s = scaler.transform(X_te)
            
            mod = Ridge(alpha=10.0)
            mod.fit(X_tr_s, y_tr)
            preds_d[mname][test_idx] = np.clip(mod.predict(X_te_s), 0.0, 10.0)
        else:
            X_tr = df_pairs.loc[train_mask, feats].values
            y_tr = df_pairs.loc[train_mask, "y_next"].values
            X_te = df_pairs.loc[test_mask, feats].values
            
            scaler = StandardScaler()
            X_tr_s = scaler.fit_transform(X_tr)
            X_te_s = scaler.transform(X_te)
            
            mod = Ridge(alpha=10.0)
            mod.fit(X_tr_s, y_tr)
            preds_d[mname][test_idx] = np.clip(mod.predict(X_te_s), 0.0, 10.0)

y_true_pairs = df_pairs["y_next"].values
pers_mae = np.mean(np.abs(y_true_pairs - preds_d["1. Persistence Baseline"]))

exp_d_summary = []
for mname in EXP_D_MODELS:
    yp = preds_d[mname]
    errs = np.abs(y_true_pairs - yp)
    mae = np.mean(errs)
    rmse = np.sqrt(np.mean((y_true_pairs - yp)**2))
    delta_mae = mae - pers_mae
    r_val, _ = stats.pearsonr(y_true_pairs, yp) if np.std(yp) > 1e-6 else (0.0, 1.0)
    
    # Subsets
    changed_m = (df_pairs["delta_y"] != 0)
    unchanged_m = (df_pairs["delta_y"] == 0)
    mae_chg = np.mean(errs[changed_m])
    mae_unchg = np.mean(errs[unchanged_m])
    
    exp_d_summary.append({
        "Model": mname,
        "MAE": round(mae, 4),
        "RMSE": round(rmse, 4),
        "Delta_MAE_vs_Pers": f"{delta_mae:+.4f}",
        "Pearson_r": round(r_val, 4),
        "MAE_Unchanged (N=136)": round(mae_unchg, 4),
        "MAE_Changed (N=91)": round(mae_chg, 4)
    })

df_exp_d = pd.DataFrame(exp_d_summary)
print(df_exp_d.to_string(index=False))

# Per-subject breakdown table for Experiment D
exp_d_subj = []
for u in subjects:
    u_mask = (df_pairs["user_name"] == u)
    row = {"Subject": u, "N_Pairs": int(u_mask.sum())}
    u_yt = y_true_pairs[u_mask]
    for mname in EXP_D_MODELS:
        u_yp = preds_d[mname][u_mask]
        row[mname] = round(np.mean(np.abs(u_yt - u_yp)), 3)
    exp_d_subj.append(row)
df_exp_d_subj = pd.DataFrame(exp_d_subj)

# ---------------------------------------------------------------------------
# REST PERIOD & EMG REDUCTION ANALYSIS
# ---------------------------------------------------------------------------
print("\n" + "="*80)
print("AUDIT: DO REST PERIODS PRODUCE MEASURABLE EMG REDUCTION DURING STRAIN DROPS?")
print("="*80)

# Check transitions: Increases (delta y > 0), Unchanged (delta y == 0), Decreases (delta y < 0)
df_pairs["apdf_50_mean"] = 0.5 * (df_pairs["apdf_50_left"] + df_pairs["apdf_50_right"])
df_pairs["gap_freq_mean"] = 0.5 * (df_pairs["gap_frequency_left"] + df_pairs["gap_frequency_right"])

strain_groups = {
    "Strain Decreased (delta y < 0, N=34)": df_pairs["delta_y"] < 0,
    "Strain Unchanged (delta y == 0, N=136)": df_pairs["delta_y"] == 0,
    "Strain Increased (delta y > 0, N=57)": df_pairs["delta_y"] > 0
}

rest_audit_rows = []
for gname, gmask in strain_groups.items():
    sub = df_pairs[gmask]
    rest_audit_rows.append({
        "Group": gname,
        "Mean_Delta_Strain": round(sub["delta_y"].mean(), 2),
        "Mean_EIndex_Live": round(sub["eindex_live_mean"].mean(), 3),
        "Median_APDF50_%RVE": round(sub["apdf_50_mean"].median(), 2),
        "Mean_Gap_Freq": round(sub["gap_freq_mean"].mean(), 2),
        "Pct_Zero_Gaps": round((sub["gap_freq_mean"] == 0).mean() * 100, 1),
    })

df_rest_audit = pd.DataFrame(rest_audit_rows)
print(df_rest_audit.to_string(index=False))

# Statistical test: Is EIndex lower or Gap Frequency higher during strain drops?
eindex_dec = df_pairs.loc[df_pairs["delta_y"] < 0, "eindex_live_mean"]
eindex_inc = df_pairs.loc[df_pairs["delta_y"] > 0, "eindex_live_mean"]
ttest_ei = stats.ttest_ind(eindex_dec, eindex_inc)
print(f"\nTwo-sample t-test on EIndex (Decreases vs Increases): t = {ttest_ei.statistic:.3f}, p = {ttest_ei.pvalue:.4f}")

gap_dec = df_pairs.loc[df_pairs["delta_y"] < 0, "gap_freq_mean"]
gap_inc = df_pairs.loc[df_pairs["delta_y"] > 0, "gap_freq_mean"]
ttest_gap = stats.ttest_ind(gap_dec, gap_inc)
print(f"Two-sample t-test on Gap Freq (Decreases vs Increases): t = {ttest_gap.statistic:.3f}, p = {ttest_gap.pvalue:.4f}")

# ---------------------------------------------------------------------------
# VISUALIZATIONS GENERATION
# ---------------------------------------------------------------------------
print("\n" + "="*80)
print("GENERATING VISUALIZATION FIGURES")
print("="*80)

plt.style.use("seaborn-v0_8-whitegrid" if "seaborn-v0_8-whitegrid" in plt.style.available else "default")

# Plot 1: Trajectory plot for representative sessions (Mohit session 20260928_172015 and Lavish Jain 20260929_112009)
rep_session = "20260928_172015"
sub_sess = df_labeled[df_labeled["session_id"] == rep_session].sort_values("epoch_index")

fig, ax1 = plt.subplots(figsize=(10, 5), dpi=300)
color1 = "#1f77b4"
ax1.set_xlabel("Elapsed Working Time (Minutes)", fontsize=11, fontweight="bold")
ax1.set_ylabel("Borg CR-10 Strain Rating", color=color1, fontsize=11, fontweight="bold")
line1 = ax1.plot(sub_sess["elapsed_minutes"], sub_sess["y"], "o-", color=color1, lw=2.5, label="Borg CR-10 Strain (y)")
ax1.tick_params(axis='y', labelcolor=color1)
ax1.set_ylim(-0.5, 6.0)

ax2 = ax1.twinx()
color2 = "#ff7f0e"
color3 = "#2ca02c"
ax2.set_ylabel("Exposure Index (EIndex)", color="#333333", fontsize=11, fontweight="bold")
line2 = ax2.plot(sub_sess["elapsed_minutes"], sub_sess["eindex_live_mean"], "s--", color=color2, alpha=0.7, lw=1.8, label="Live EIndex (Rolling 10-min)")
line3 = ax2.plot(sub_sess["elapsed_minutes"], sub_sess["eindex_cumulative_mean"], "^-", color=color3, lw=2.0, label="Cumulative EIndex (Discrete Sum)")
ax2.tick_params(axis='y', labelcolor="#333333")

lines = line1 + line2 + line3
labels = [l.get_label() for l in lines]
ax1.legend(lines, labels, loc="upper left", frameon=True)
plt.title(f"BioEcho Trajectory: Live vs. Cumulative EIndex vs. Borg Strain\nSubject: Mohit | Session: {rep_session}", fontsize=12, fontweight="bold")
fig.tight_layout()
plot1_path = ARTIFACT_DIR / "exp2_trajectories.png"
fig.savefig(plot1_path)
plt.close(fig)
print(f"Saved Plot 1: {plot1_path}")

# Plot 2: Dose-Recovery Sensitivity Curve (Lambda vs Within-Subject r)
fig, ax = plt.subplots(figsize=(8, 4.5), dpi=300)
lams = [d["lambda"] for d in dose_results]
r_withins = [d["r_within"] for d in dose_results]
part_withins = [d["partial_r_within_controlling_time"] for d in dose_results]

ax.plot(lams, r_withins, "o-", color="#1f77b4", lw=2.5, label="Pooled Within-Subject Correlation (r_w)")
ax.plot(lams, part_withins, "s--", color="#d62728", lw=2.0, label="Partial r_w (Controlling for Elapsed Time)")
ax.axhline(0.0, color="gray", linestyle=":", lw=1.2)
ax.set_xlabel(r"Decay / Memory Parameter $\lambda$ in $\text{Dose}(t) = \lambda \cdot \text{Dose}(t-1) + \text{EIndex}(t)$", fontsize=11, fontweight="bold")
ax.set_ylabel("Correlation with Borg Strain", fontsize=11, fontweight="bold")
ax.set_title(r"Dose-Recovery Sensitivity: $\lambda$ vs. Within-Subject Correlation with Strain", fontsize=12, fontweight="bold")
ax.set_ylim(-0.1, 0.6)
ax.legend(frameon=True, loc="upper left")
fig.tight_layout()
plot2_path = ARTIFACT_DIR / "exp2_dose_recovery_sensitivity.png"
fig.savefig(plot2_path)
plt.close(fig)
print(f"Saved Plot 2: {plot2_path}")

# Plot 3: Scatter & Partial Regression Plot
fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11, 4.5), dpi=300)

# Uncontrolled: Cumulative EIndex vs Strain
ax1.scatter(df_labeled["eindex_cumulative_mean"], df_labeled["y"], alpha=0.5, color="#1f77b4", edgecolors="none")
m_un, b_un = np.polyfit(df_labeled["eindex_cumulative_mean"], df_labeled["y"], 1)
x_line = np.linspace(df_labeled["eindex_cumulative_mean"].min(), df_labeled["eindex_cumulative_mean"].max(), 100)
ax1.plot(x_line, m_un * x_line + b_un, color="#d62728", lw=2.0, label=f"Uncontrolled Fit (r = {r_cumei_across:.2f})")
ax1.set_xlabel("Cumulative EIndex (Mean L/R)", fontsize=10, fontweight="bold")
ax1.set_ylabel("Borg CR-10 Strain", fontsize=10, fontweight="bold")
ax1.set_title("A: Raw Association (Confounded by Time)", fontsize=11, fontweight="bold")
ax1.legend(frameon=True)

# Partial Residual Plot: Strain residual vs CumEI residual after regressing out Elapsed Time
res_y = df_labeled["y"] - LinearRegression().fit(df_labeled[["elapsed_minutes"]], df_labeled["y"]).predict(df_labeled[["elapsed_minutes"]])
res_cumei = df_labeled["eindex_cumulative_mean"] - LinearRegression().fit(df_labeled[["elapsed_minutes"]], df_labeled["eindex_cumulative_mean"]).predict(df_labeled[["elapsed_minutes"]])
ax2.scatter(res_cumei, res_y, alpha=0.5, color="#2ca02c", edgecolors="none")
m_res, b_res = np.polyfit(res_cumei, res_y, 1)
x_res_line = np.linspace(res_cumei.min(), res_cumei.max(), 100)
ax2.plot(x_res_line, m_res * x_res_line + b_res, color="#d62728", lw=2.0, label=f"Partial Fit (Partial r = {partial_across:.2f})")
ax2.set_xlabel("Cumulative EIndex Residual | Time", fontsize=10, fontweight="bold")
ax2.set_ylabel("Borg Strain Residual | Time", fontsize=10, fontweight="bold")
ax2.set_title("B: True Muscle Load (After Removing Time)", fontsize=11, fontweight="bold")
ax2.legend(frameon=True)

fig.tight_layout()
plot3_path = ARTIFACT_DIR / "exp2_partial_regression.png"
fig.savefig(plot3_path)
plt.close(fig)
print(f"Saved Plot 3: {plot3_path}")

# Plot 4: LOSO Comparison Bar Chart
fig, ax = plt.subplots(figsize=(9, 4.5), dpi=300)
mnames_short = [
    "Persistence\n(Baseline)", 
    "Elapsed Time\nAlone", 
    "Cum. EIndex\nAlone", 
    "Time +\nCum. EIndex", 
    "Dose-Recovery\n(CV Lambda)"
]
maes = [d["MAE"] for d in exp_d_summary]
colors = ["#2ca02c", "#1f77b4", "#ff7f0e", "#9467bd", "#8c564b"]
bars = ax.bar(mnames_short, maes, color=colors, width=0.55, edgecolor="black", alpha=0.85)

for bar, mae_val in zip(bars, maes):
    yval = bar.get_height()
    ax.text(bar.get_x() + bar.get_width()/2.0, yval + 0.02, f"{mae_val:.3f}", ha='center', va='bottom', fontweight='bold', fontsize=10)

ax.axhline(pers_mae, color="#2ca02c", linestyle="--", lw=1.5, label=f"Persistence Baseline (MAE = {pers_mae:.3f})")
ax.set_ylabel("Leave-One-Subject-Out MAE", fontsize=11, fontweight="bold")
ax.set_title("Experiment D: Model Comparison under Strict LOSO Cross-Validation", fontsize=12, fontweight="bold")
ax.set_ylim(0.0, 1.25)
ax.legend(frameon=True, loc="upper right")
fig.tight_layout()
plot4_path = ARTIFACT_DIR / "exp2_loso_comparison.png"
fig.savefig(plot4_path)
plt.close(fig)
print(f"Saved Plot 4: {plot4_path}")

# Save metrics to JSON and CSV
df_exp_d.to_csv(SCRATCH_DIR / "exp2_model_comparison_loso.csv", index=False)
df_exp_d_subj.to_csv(SCRATCH_DIR / "exp2_subject_mae_breakdown.csv", index=False)
df_dose.to_csv(SCRATCH_DIR / "exp2_dose_sensitivity.csv", index=False)

summary_json = {
    "exp_a_time_across_r": float(r_time_across),
    "exp_a_time_within_r": float(r_time_within),
    "exp_b_cumei_across_r": float(r_cumei_across),
    "exp_b_cumei_within_r": float(r_cumei_within),
    "time_cumei_collinearity_within": float(r_time_cumei_within),
    "partial_r_across": float(partial_across),
    "partial_r_within": float(partial_within),
    "r2_time": float(r2_time),
    "r2_cumei": float(r2_cumei),
    "r2_both": float(r2_both),
    "loso_persistence_mae": float(pers_mae),
    "loso_summary": exp_d_summary
}

with open(SCRATCH_DIR / "exp2_metrics_summary.json", "w") as f:
    json.dump(summary_json, f, indent=2)

print("\nExperiment 2 execution completed successfully.")

