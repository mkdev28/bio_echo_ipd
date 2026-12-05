"""
scratch/audit_exp1_full_verification.py
=======================================
Audit and recalculate all metrics of Experiment 1:
- Recompute overall MAE, RMSE, Pearson r, SEM.
- Recompute MAE on Unchanged (N=136) and Changed (N=91).
- Mathematically verify: Overall MAE == (136 * MAE_unchanged + 91 * MAE_changed) / 227.
- Recompute three-class Direction Accuracy (Deadband 0.25):
    True class vs Predicted class.
- Recompute participant-averaged MAE vs pooled MAE.
- Investigate the discrepancy between 229 pairs / 30 sessions and 227 pairs / 24 sessions.
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np
import pandas as pd
from scipy import stats

import scripts.experiment1_autoregressive_emg as exp

df_pairs = exp.df_pairs
preds_by_model = exp.preds_by_model
MODELS = list(exp.MODELS_CONFIG.keys())

y_true = df_pairs["y_next"].values
y_curr = df_pairs["y_current"].values
y_delta_true = df_pairs["delta_y"].values

N_total = len(df_pairs)
changed_mask = (y_delta_true != 0)
unchanged_mask = (y_delta_true == 0)

N_changed = np.sum(changed_mask)
N_unchanged = np.sum(unchanged_mask)

print("="*80)
print(f"AUDIT 1: SAMPLE SIZES")
print(f"Total N = {N_total}")
print(f"Unchanged (delta y == 0): N = {N_unchanged} ({N_unchanged/N_total*100:.2f}%)")
print(f"Changed (delta y != 0): N = {N_changed} ({N_changed/N_total*100:.2f}%)")
print(f"  - Increases (delta y > 0): N = {np.sum(y_delta_true > 0)} ({np.sum(y_delta_true > 0)/N_total*100:.2f}%)")
print(f"  - Decreases (delta y < 0): N = {np.sum(y_delta_true < 0)} ({np.sum(y_delta_true < 0)/N_total*100:.2f}%)")
print("="*80)

audit_rows = []
for m in MODELS:
    yp = preds_by_model[m]
    errors = np.abs(y_true - yp)
    
    # 1. Overall metrics
    mae_pooled = np.mean(errors)
    rmse_pooled = np.sqrt(np.mean((y_true - yp)**2))
    sem_pooled = np.std(errors, ddof=1) / np.sqrt(N_total)
    r_val, p_val = stats.pearsonr(y_true, yp) if np.std(yp) > 1e-6 else (0.0, 1.0)
    
    # 2. Changed and Unchanged MAE
    mae_unchanged = np.mean(errors[unchanged_mask])
    mae_changed = np.mean(errors[changed_mask])
    
    # 3. Weighted identity check
    weighted_mae = (N_unchanged * mae_unchanged + N_changed * mae_changed) / N_total
    discrepancy = abs(mae_pooled - weighted_mae)
    
    # 4. Direction Accuracy (Three-Class with 0.25 deadband)
    # Classes: +1 = increase (>0.25), -1 = decrease (<-0.25), 0 = unchanged (|delta| <= 0.25)
    true_class = np.zeros(N_total, dtype=int)
    true_class[y_delta_true > 0.25] = 1
    true_class[y_delta_true < -0.25] = -1
    
    pred_delta = yp - y_curr
    pred_class = np.zeros(N_total, dtype=int)
    pred_class[pred_delta > 0.25] = 1
    pred_class[pred_delta < -0.25] = -1
    
    dir_acc_deadband = np.mean(true_class == pred_class) * 100.0
    
    # Pure Sign Direction Accuracy (increase > 0, decrease < 0, unchanged == 0)
    true_sign = np.sign(y_delta_true).astype(int)
    pred_sign = np.sign(np.round(pred_delta, 6)).astype(int)
    dir_acc_sign = np.mean(true_sign == pred_sign) * 100.0
    
    # 5. Participant-averaged MAE (macro-average)
    subj_maes = []
    for u in df_pairs["user_name"].unique():
        u_mask = (df_pairs["user_name"] == u)
        subj_maes.append(np.mean(errors[u_mask]))
    mae_macro = np.mean(subj_maes)
    
    audit_rows.append({
        "Model": m,
        "MAE_Pooled": round(mae_pooled, 4),
        "MAE_Weighted_Calc": round(weighted_mae, 4),
        "Math_Check_Diff": f"{discrepancy:.2e}",
        "RMSE": round(rmse_pooled, 4),
        "SEM": round(sem_pooled, 4),
        "Pearson_r": round(r_val, 4),
        "MAE_Unchanged (N=136)": round(mae_unchanged, 4),
        "MAE_Changed (N=91)": round(mae_changed, 4),
        "Dir_Acc_Deadband_%": round(dir_acc_deadband, 2),
        "Dir_Acc_Sign_%": round(dir_acc_sign, 2),
        "MAE_Macro_Subject_Avg": round(mae_macro, 4)
    })

df_audit = pd.DataFrame(audit_rows)
print("\nAUDIT 2: RECALCULATED MODEL METRICS & MATHEMATICAL VERIFICATION")
print(df_audit.to_string(index=False))

# AUDIT 3: 229 pairs / 30 sessions vs 227 pairs / 24 sessions
print("\n" + "="*80)
print("AUDIT 3: INVESTIGATION OF 229 PAIRS / 30 SESSIONS vs 227 PAIRS / 24 SESSIONS")
print("="*80)

# Load full v_ml_training_pairs
df_raw_full = exp.df
print(f"Total rows in df after test user removal: {len(df_raw_full)}")
print(f"Total unique sessions in raw dataset: {df_raw_full['session_id'].nunique()}")

# Group by session_id in df_raw_full
sess_summary = []
for sess, grp in df_raw_full.groupby("session_id"):
    user = grp["user_name"].iloc[0]
    n_epochs = len(grp)
    n_labeled = grp["subjective_strain_cr10"].notna().sum()
    n_pairs_cons = 0
    grp_sorted = grp.sort_values("epoch_index")
    epochs = grp_sorted["epoch_index"].values
    strains = grp_sorted["subjective_strain_cr10"].values
    
    # Check valid forward pairs
    lookup = {e: s for e, s in zip(epochs, strains) if not pd.isna(s)}
    valid_pairs_both = 0
    valid_target_only = 0
    for e, s in zip(epochs, strains):
        if (e + 1) in lookup:
            valid_target_only += 1
            if not pd.isna(s):
                valid_pairs_both += 1
                
    sess_summary.append({
        "session_id": sess,
        "user_name": user,
        "n_epochs": n_epochs,
        "n_labeled": n_labeled,
        "pairs_with_target_t+1": valid_target_only,
        "pairs_with_both_yt_and_yt+1": valid_pairs_both
    })

df_sess_summary = pd.DataFrame(sess_summary)
print(f"Total sessions examined: {len(df_sess_summary)}")
zero_pair_sessions = df_sess_summary[df_sess_summary["pairs_with_both_yt_and_yt+1"] == 0]
print(f"Sessions with 0 valid consecutive pairs: {len(zero_pair_sessions)}")
print(zero_pair_sessions.to_string(index=False))

print(f"\nSum of pairs_with_target_t+1 across all sessions: {df_sess_summary['pairs_with_target_t+1'].sum()}")
print(f"Sum of pairs_with_both_yt_and_yt+1 across all sessions: {df_sess_summary['pairs_with_both_yt_and_yt+1'].sum()}")
print(f"Number of sessions contributing pairs: {(df_sess_summary['pairs_with_both_yt_and_yt+1'] > 0).sum()}")

# Inspect the 2 pairs that exist in 229 pairs but not in 227 pairs
print("\n--- Inspecting the 2 missing pairs between 229 and 227 ---")
diff_pairs = []
for sess, grp in df_raw_full.groupby("session_id"):
    grp_sorted = grp.sort_values("epoch_index")
    epochs = grp_sorted["epoch_index"].values
    strains = grp_sorted["subjective_strain_cr10"].values
    lookup = {e: s for e, s in zip(epochs, strains) if not pd.isna(s)}
    for e, s in zip(epochs, strains):
        if (e + 1) in lookup:
            if pd.isna(s):
                diff_pairs.append({
                    "session_id": sess,
                    "user_name": grp["user_name"].iloc[0],
                    "epoch_index": e,
                    "y_current": s,
                    "target_future_strain": lookup[e+1],
                    "reason": "y_current is NaN/missing at epoch t, but target exists at t+1"
                })
print(pd.DataFrame(diff_pairs).to_string(index=False))

