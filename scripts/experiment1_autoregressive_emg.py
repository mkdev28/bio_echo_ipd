"""
scripts/experiment1_autoregressive_emg.py
=========================================
BioEcho – Experiment 1: Autoregressive EMG Prediction
Tests whether EMG features provide predictive value beyond previous Borg strain.

Evaluates 7 models under Leave-One-Subject-Out (LOSO) cross-validation:
  1. Persistence baseline: y_pred_next = y_current (predicted_change = 0)
  2. Current rating only: predict delta from y_current
  3. Current rating + live EMG features
  4. Current rating + cumulative EIndex
  5. Current rating + selected EMG features (Set B)
  6. Current rating + elapsed time only
  7. Current rating + elapsed time + cumulative EIndex

Strict evaluation rules:
  - Exact same pairs evaluated across all models (strict same-row comparison).
  - Preprocessing (StandardScaler) fitted strictly on training fold.
  - Zero future data leakage.
  - Output breakdown: overall MAE, RMSE, delta-MAE, per-subject MAE,
    directional accuracy, MAE when changed vs unchanged.
"""
import os
import sys
import json
from pathlib import Path
import numpy as np
import pandas as pd
from scipy import stats
from sklearn.linear_model import Ridge, RidgeCV
from sklearn.preprocessing import StandardScaler
from dotenv import load_dotenv
import requests

# Load environment
ROOT_DIR = Path(__file__).resolve().parent.parent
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

# Sort strictly by (user, session, epoch)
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

# Compute trend features across consecutive epochs
trend_rows = []
for sess_id, grp in df.groupby("session_id"):
    grp = grp.sort_values("epoch_index").reset_index(drop=True)
    for side in ["left", "right"]:
        for col, tname in [
            (f"mdf_hz_{side}", f"mdf_trend_{side}"),
            (f"gap_frequency_{side}", f"gap_freq_trend_{side}"),
            (f"eindex_live_{side}", f"eindex_trend_{side}")
        ]:
            vals = grp[col].values if col in grp.columns else np.zeros(len(grp))
            epo = grp["epoch_index"].values
            tr = np.zeros(len(grp))
            for i in range(1, len(grp)):
                if epo[i] == epo[i-1] + 1:
                    tr[i] = vals[i] - vals[i-1]
                else:
                    tr[i] = 0.0
            grp[tname] = tr
    trend_rows.append(grp)

df_all = pd.concat(trend_rows, ignore_index=True)

# We require BOTH y_current AND y_next to be valid numbers
df_pairs = df_all[
    df_all["target_future_strain"].notna() & 
    df_all["subjective_strain_cr10"].notna()
].copy().reset_index(drop=True)

df_pairs["y_current"] = df_pairs["subjective_strain_cr10"].astype(float)
df_pairs["y_next"] = df_pairs["target_future_strain"].astype(float)
df_pairs["delta_y"] = df_pairs["y_next"] - df_pairs["y_current"]

print(f"Total valid evaluated pairs: {len(df_pairs)} across {df_pairs['user_name'].nunique()} participants and {df_pairs['session_id'].nunique()} sessions.")

# Feature definitions for the 7 models
LIVE_EMG = [
    "eindex_live_left", "eindex_live_right",
    "gap_frequency_left", "gap_frequency_right",
    "short_suma_penalty_left", "short_suma_penalty_right",
    "apdf_50_left", "apdf_50_right",
    "mdf_hz_left", "mdf_hz_right",
    "asymmetry_index_ai"
]

CUMULATIVE_EMG = [
    "eindex_cumulative_left", "eindex_cumulative_right"
]

SELECTED_EMG = [
    "eindex_live_left", "eindex_live_right",
    "gap_frequency_left", "gap_frequency_right",
    "short_suma_penalty_left", "short_suma_penalty_right",
    "mdf_trend_left", "mdf_trend_right",
    "fatigue_slope_left", "fatigue_slope_right",
    "apdf_50_left", "apdf_50_right",
    "asymmetry_index_ai"
]

TIME_ONLY = [
    "elapsed_minutes"
]

TIME_AND_CUMULATIVE = [
    "elapsed_minutes", "eindex_cumulative_left", "eindex_cumulative_right"
]

MODELS_CONFIG = {
    "1. Persistence (Baseline)": None,
    "2. Current Rating Only": ["y_current"],
    "3. Current Rating + Live EMG": ["y_current"] + LIVE_EMG,
    "4. Current Rating + Cumulative EIndex": ["y_current"] + CUMULATIVE_EMG,
    "5. Current Rating + Selected EMG (Set B)": ["y_current"] + SELECTED_EMG,
    "6. Current Rating + Elapsed Time": ["y_current"] + TIME_ONLY,
    "7. Current Rating + Time + Cumulative EI": ["y_current"] + TIME_AND_CUMULATIVE,
}

subjects = sorted(df_pairs["user_name"].unique())
results_by_model = {m: [] for m in MODELS_CONFIG}
preds_by_model = {m: np.zeros(len(df_pairs)) for m in MODELS_CONFIG}

# Run Leave-One-Subject-Out (LOSO)
for held_out_subj in subjects:
    train_mask = (df_pairs["user_name"] != held_out_subj)
    test_mask = (df_pairs["user_name"] == held_out_subj)
    
    test_idx = np.where(test_mask)[0]
    y_test_curr = df_pairs.loc[test_mask, "y_current"].values
    y_test_next = df_pairs.loc[test_mask, "y_next"].values
    delta_test = df_pairs.loc[test_mask, "delta_y"].values
    
    for model_name, feature_list in MODELS_CONFIG.items():
        if feature_list is None:
            # Model 1: Persistence
            pred_delta = np.zeros(len(test_idx))
            pred_next = y_test_curr + pred_delta
        else:
            # Impute any NaN in features with training median
            X_train = df_pairs.loc[train_mask, feature_list].copy()
            X_test = df_pairs.loc[test_mask, feature_list].copy()
            
            med = X_train.median()
            X_train = X_train.fillna(med)
            X_test = X_test.fillna(med)
            
            # Scaler fit on training fold only
            scaler = StandardScaler()
            X_train_scaled = scaler.fit_transform(X_train)
            X_test_scaled = scaler.transform(X_test)
            
            y_train_delta = df_pairs.loc[train_mask, "delta_y"].values
            
            # Simple regularized linear model (Ridge with mild L2 regularization)
            model = Ridge(alpha=10.0, fit_intercept=True)
            model.fit(X_train_scaled, y_train_delta)
            
            pred_delta = model.predict(X_test_scaled)
            pred_next = y_test_curr + pred_delta
            
            # Optional physical clamp to Borg scale [0, 10]
            pred_next = np.clip(pred_next, 0.0, 10.0)
            
        preds_by_model[model_name][test_idx] = pred_next

y_true = df_pairs["y_next"].values
y_curr = df_pairs["y_current"].values
y_delta_true = df_pairs["delta_y"].values

# Evaluate overall performance
summary_rows = []
pers_errors = np.abs(y_true - preds_by_model["1. Persistence (Baseline)"])
pers_mae = np.mean(pers_errors)

for m in MODELS_CONFIG:
    yp = preds_by_model[m]
    errors = np.abs(y_true - yp)
    mae = np.mean(errors)
    rmse = np.sqrt(np.mean((y_true - yp)**2))
    delta_mae = mae - pers_mae
    
    # Correlation with true target
    r_val, _ = stats.pearsonr(y_true, yp) if np.std(yp) > 1e-6 else (0.0, 1.0)
    
    # Uncertainty estimate: standard error of MAE across pairs
    sem_mae = np.std(errors) / np.sqrt(len(errors))
    
    # Changed vs Unchanged subset MAE
    changed_mask = (y_delta_true != 0)
    unchanged_mask = (y_delta_true == 0)
    
    mae_changed = np.mean(errors[changed_mask])
    mae_unchanged = np.mean(errors[unchanged_mask])
    
    # Directional classification
    # True direction: +1 if delta > 0, -1 if delta < 0, 0 if delta == 0
    true_dir = np.sign(y_delta_true)
    pred_delta = yp - y_curr
    
    # Direction with deadband: if |pred_delta| < 0.25 -> 0 (stay unchanged)
    pred_dir_deadband = np.zeros(len(pred_delta))
    pred_dir_deadband[pred_delta > 0.25] = 1
    pred_dir_deadband[pred_delta < -0.25] = -1
    dir_acc_deadband = np.mean(true_dir == pred_dir_deadband) * 100
    
    # Pure sign
    pred_dir_sign = np.sign(pred_delta)
    dir_acc_sign = np.mean(true_dir == pred_dir_sign) * 100
    
    summary_rows.append({
        "Model": m,
        "MAE": round(mae, 4),
        "RMSE": round(rmse, 4),
        "Delta_MAE_vs_Pers": f"{delta_mae:+.4f}",
        "SEM_MAE": round(sem_mae, 4),
        "Pearson_r": round(r_val, 4),
        "MAE_Changed (N=73)": round(mae_changed, 4),
        "MAE_Unchanged (N=154)": round(mae_unchanged, 4),
        "Dir_Acc_Deadband_%": round(dir_acc_deadband, 1),
        "Dir_Acc_Sign_%": round(dir_acc_sign, 1)
    })

df_summary = pd.DataFrame(summary_rows)
print("\n" + "="*80)
print("EXPERIMENT 1: AUTOREGRESSIVE EMG PREDICTION SUMMARY (LOSO, N=227 PAIRS)")
print("="*80)
print(df_summary.to_string(index=False))

# Per-subject MAE breakdown
subj_rows = []
for u in subjects:
    u_mask = (df_pairs["user_name"] == u)
    row = {"Subject": u, "N_Pairs": int(u_mask.sum())}
    u_true = y_true[u_mask]
    for m in MODELS_CONFIG:
        u_pred = preds_by_model[m][u_mask]
        u_mae = np.mean(np.abs(u_true - u_pred))
        row[m] = round(u_mae, 3)
    subj_rows.append(row)

df_subj = pd.DataFrame(subj_rows)
print("\n" + "="*80)
print("PER-SUBJECT MAE BREAKDOWN ACROSS ALL 14 PARTICIPANTS")
print("="*80)
print(df_subj.to_string(index=False))

# Save output to scratch directory for report integration
OUTPUT_DIR = Path(r"C:\Users\mohit\.gemini\antigravity\brain\d127d276-fc22-4fa1-81a0-96b5aabaaad6\scratch")
df_summary.to_csv(OUTPUT_DIR / "exp1_summary_table.csv", index=False)
df_subj.to_csv(OUTPUT_DIR / "exp1_subject_mae_table.csv", index=False)

with open(OUTPUT_DIR / "exp1_metrics.json", "w") as f:
    json.dump({
        "total_pairs": len(df_pairs),
        "total_participants": len(subjects),
        "changed_pairs": int(np.sum(y_delta_true != 0)),
        "unchanged_pairs": int(np.sum(y_delta_true == 0)),
        "summary": summary_rows
    }, f, indent=2)

print("\nExperiment 1 executed successfully.")

