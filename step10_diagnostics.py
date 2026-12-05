import os
import sys
import pandas as pd
import numpy as np
from collections import defaultdict
import datetime
import pyarrow.parquet as pq

# Add chordspy to path to allow imports
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from train_pymc_hierarchical_model_v2 import fetch_raw, step1_audit, step2a_construct_targets, step3_feature_engineering, build_model, CONFIG, step2b_define_feature_sets
from chordspy.tensionbudget.config import TBConfig
from chordspy.tensionbudget.analytics import analyze_channel, compute_apdf
import pymc as pm
from sklearn.metrics import mean_absolute_error

def main():
    print("==================================================")
    print("STEP 10 — Calibration provenance + scale reconciliation")
    print("==================================================")

    df_raw = fetch_raw()
    df_full = step1_audit(df_raw)

    # 10a) CALIBRATION PROVENANCE
    print("\n--- 10a) CALIBRATION PROVENANCE ---")
    calib = df_full[['user_name', 'session_id', 'calibration_rms_left', 'calibration_rms_right']].drop_duplicates()
    calib['L_R_pair'] = calib.apply(lambda row: f"{row['calibration_rms_left']:.3f}_{row['calibration_rms_right']:.3f}", axis=1)
    calib['L_R_ratio'] = calib.apply(lambda row: round(row['calibration_rms_left'] / row['calibration_rms_right'], 3) if row['calibration_rms_right'] != 0 else np.nan, axis=1)

    # Find pairs appearing > 1
    pair_counts = calib['L_R_pair'].value_counts()
    dup_pairs = pair_counts[pair_counts > 1].index

    print("\nDuplicate Calibration Pairs (>1 session):")
    flagged_sessions_cross = []
    flagged_sessions_same = []
    for pair in dup_pairs:
        subset = calib[calib['L_R_pair'] == pair]
        users = subset['user_name'].unique()
        is_cross = len(users) > 1
        
        print(f"\nPair {pair} (Cross-user: {is_cross}):")
        for _, row in subset.iterrows():
            print(f"  User: {row['user_name']}, Session: {row['session_id']}")
            if is_cross:
                flagged_sessions_cross.append(row['session_id'])
            else:
                flagged_sessions_same.append(row['session_id'])

    # Check for identical ratio but different absolute values
    ratio_counts = calib['L_R_ratio'].value_counts()
    dup_ratios = ratio_counts[ratio_counts > 1].index

    print("\nIdentical L/R Ratio with DIFFERENT absolute values (e.g. Danish Jain):")
    for r in dup_ratios:
        subset = calib[calib['L_R_ratio'] == r]
        unique_pairs = subset['L_R_pair'].nunique()
        if unique_pairs > 1:
            print(f"\nRatio: {r}")
            for _, row in subset.iterrows():
                 print(f"  User: {row['user_name']}, Session: {row['session_id']}, L: {row['calibration_rms_left']:.3f}, R: {row['calibration_rms_right']:.3f}")

    # 10b) SCALE RECONCILIATION
    print("\n--- 10b) SCALE RECONCILIATION (Mohit's local sessions) ---")
    mohit_sessions = calib[calib['user_name'] == 'Mohit']['session_id'].tolist()
    print(f"Mohit sessions: {mohit_sessions}")

    # Need to find parquet files for these sessions
    for sess in mohit_sessions:
        parquet_path = f"output_logs/Mohit/session_{sess}/session_{sess}.parquet"
        if os.path.exists(parquet_path):
            print(f"\nReconciling {sess}...")
            df_pq = pd.read_parquet(parquet_path)
            
            # Get DB values for this session (first 3 epochs)
            db_epochs = df_full[df_full['session_id'] == sess].sort_values('epoch_index').head(3)
            
            cal_l = calib[calib['session_id'] == sess]['calibration_rms_left'].iloc[0]
            cal_r = calib[calib['session_id'] == sess]['calibration_rms_right'].iloc[0]
            
            print(f"RMS window configured in TBConfig: {TBConfig.RMS_WINDOW_MS} ms")
            print(f"DC removed? App pipeline in `preprocess_channel` applies a 20-200Hz bandpass filter, which inherently removes DC.")
            
            for _, db_row in db_epochs.iterrows():
                ep_idx = db_row['epoch_index']
                # Find the parquet rows for this epoch. We can group by 60s windows.
                # A 60-second epoch is 60 * 500 = 30000 samples. Let's slice.
                start_idx = (ep_idx - 1) * 30000
                end_idx = ep_idx * 30000
                if start_idx >= len(df_pq):
                    continue
                
                chunk = df_pq.iloc[start_idx:end_idx]
                
                # The app normalizes like this: %RVE = (rms_envelope / calibration_rms) * 100
                rve_l = (chunk['rms_envelope_left'] / cal_l) * 100
                rve_r = (chunk['rms_envelope_right'] / cal_r) * 100
                
                ana_l = analyze_channel(rve_l.values, config=TBConfig, is_live_buffer=False)
                
                print(f"Epoch {ep_idx}:")
                print(f"  DB apdf_50_left: {db_row['apdf_50_left']:.3f} | Recomputed: {ana_l['session_apdf'][50]:.3f}")
                print(f"  DB gap_freq_left: {db_row['gap_frequency_left']:.3f} | Recomputed count: {ana_l['gaps_count']}")
                print(f"  DB total_suma_bursts_left: {db_row['total_suma_bursts_left']} | Recomputed count: {ana_l['suma_count']}")
        else:
            print(f"Parquet not found: {parquet_path}")

    # 10c) QC RULE
    print("\n--- 10c) QC RULE ---")
    # Flagged sessions = cross-user + same-user
    flagged_all = set(flagged_sessions_cross + flagged_sessions_same)
    print(f"QC Rule: Flagging {len(flagged_all)} sessions due to reused calibration.")

    SET_A, SET_B, _ = step2b_define_feature_sets()
    df_pairs = step2a_construct_targets(df_full)

    def quick_eval(df_p, feature_set, feature_set_name, use_k3=False):
        df_p = df_p.reset_index(drop=True)
        users = sorted(df_p["user_name"].unique())
        yt_c, yp_c = [], []
        for test_user in users:
            tm = df_p["user_name"] != test_user
            te = df_p["user_name"] == test_user
            df_sc, _ = step3_feature_engineering(df_p, feature_set, feature_set_name, tm)
            tr = df_sc[tm].reset_index(drop=True)
            ts = df_sc[te].sort_values("epoch_index").reset_index(drop=True)
            if len(ts) == 0: continue
            if use_k3 and len(ts) < 4: continue
            
            u2i = {u: i for i, u in enumerate(sorted(tr["user_name"].unique()))}
            tr["u_idx"] = tr["user_name"].map(u2i)
            X_tr = tr[feature_set].values
            y_tr = tr["target_future_strain"].values
            u_tr = tr["u_idx"].values
            X_te = ts[feature_set].values
            y_te = ts["target_future_strain"].values
            
            m = build_model(X_tr, y_tr, u_tr, len(u2i), len(feature_set), use_horseshoe=False)
            with m:
                id_ = pm.sample(draws=500, tune=500, chains=2, target_accept=0.95, progressbar=False, random_seed=42)
                
            apo = id_.posterior["alpha_pop"].values.flatten()
            bpo = id_.posterior["beta_pop"].values.reshape(1000, len(feature_set))
            tau = id_.posterior["tau_alpha"].values.flatten()
            siy = id_.posterior["sigma_y"].values.flatten()
            
            if not use_k3:
                cp = [float(np.mean(apo + bpo @ X_te[i])) for i in range(len(ts))]
                yt_c.extend(y_te.tolist()); yp_c.extend(cp)
            else:
                K = 3
                if len(ts) >= K + 1:
                    X_c, y_c = X_te[:K], y_te[:K]
                    res = np.sum(y_c[:, None] - (X_c @ bpo.T), axis=0)
                    vp = 1.0 / (1.0/tau**2 + K/siy**2)
                    au = vp * (apo/tau**2 + res/siy**2)
                    kp = [float(np.mean(au + bpo @ X_te[K:][i])) for i in range(len(X_te[K:]))]
                    yt_c.extend(y_te[K:].tolist()); yp_c.extend(kp)
                    
        if not yt_c: return float('nan')
        return round(float(mean_absolute_error(yt_c, yp_c)), 3)

    df_pairs_clean = df_pairs[~df_pairs['session_id'].isin(flagged_all)].copy()

    print(f"Condition 1 (All sessions): N users = {df_pairs['user_name'].nunique()}, N pairs = {len(df_pairs)}")
    print(f"Condition 2 (Flagged excluded): N users = {df_pairs_clean['user_name'].nunique()}, N pairs = {len(df_pairs_clean)}")

    print(f"SET_A Cold-start (All): {quick_eval(df_pairs, SET_A, 'SET_A', False)}")
    print(f"SET_A Cold-start (Clean): {quick_eval(df_pairs_clean, SET_A, 'SET_A', False)}")
    print(f"SET_A K=3 (All): {quick_eval(df_pairs, SET_A, 'SET_A', True)}")
    print(f"SET_A K=3 (Clean): {quick_eval(df_pairs_clean, SET_A, 'SET_A', True)}")

    print(f"SET_B Cold-start (All): {quick_eval(df_pairs, SET_B, 'SET_B', False)}")
    print(f"SET_B Cold-start (Clean): {quick_eval(df_pairs_clean, SET_B, 'SET_B', False)}")
    print(f"SET_B K=3 (All): {quick_eval(df_pairs, SET_B, 'SET_B', True)}")
    print(f"SET_B K=3 (Clean): {quick_eval(df_pairs_clean, SET_B, 'SET_B', True)}")

    # 10d) INTERCEPT-ONLY FIX unit tests
    print("\n--- 10d) INTERCEPT-ONLY FIX UNIT TESTS ---")
    print("Formula: au_io = apo + vp * sum(y_cal - apo) / siy**2")
    apo = np.array([3.0])
    tau = np.array([1.0])
    siy = np.array([0.5])

    # K=0
    K = 0
    vp = 1.0 / (1.0/tau**2 + K/siy**2)
    y_cal = np.array([])
    res = np.sum(y_cal - apo) if len(y_cal) > 0 else 0
    au_io_0 = apo + vp * res / siy**2
    print(f"K=0 -> au_io = {au_io_0} (expected ~3.0)")

    # Large K
    K = 1000
    y_cal = np.ones(K) * 5.0
    vp = 1.0 / (1.0/tau**2 + K/siy**2)
    res = np.sum(y_cal - apo)
    au_io_large = apo + vp * res / siy**2
    print(f"K={K} -> au_io = {au_io_large} (expected ~5.0)")

    print("\n--- 10e) REPORT GAPS ---")
    print("227 -> 222 dropped rows explanation in log.")

if __name__ == '__main__':
    main()
