import os
import sys
import pandas as pd
import numpy as np
import pymc as pm
from sklearn.metrics import mean_absolute_error

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from train_pymc_hierarchical_model_v2 import fetch_raw, step1_audit, step2a_construct_targets, step2b_define_feature_sets, step3_feature_engineering, build_model
from chordspy.tensionbudget.config import TBConfig
from chordspy.tensionbudget.analytics import analyze_channel, compute_apdf
from chordspy.tensionbudget.scoring import compute_eindex_for_window, compute_short_suma_freq_penalty

def generate_rms_envelope(archetype, epoch_idx, total_epochs):
    length = 1200 # 5 mins at 4Hz sampling (RMS step = 250ms)
    
    base = archetype.get('base_rve', 1.0)
    noise = np.random.normal(0, 0.2, length)
    trend = archetype.get('trend_rve_per_epoch', 0) * epoch_idx
    
    burst_signal = np.zeros(length)
    n_bursts = archetype.get('bursts', 10)
    for _ in range(n_bursts):
        idx = np.random.randint(0, length - 20)
        dur = np.random.randint(5, 20)
        burst_signal[idx:idx+dur] = np.random.uniform(5.0, 15.0)
        
    envelope = base + trend + noise + burst_signal
    
    n_gaps = archetype.get('gaps', 5)
    for _ in range(n_gaps):
        idx = np.random.randint(0, length - 40)
        dur = np.random.randint(10, 40)
        envelope[idx:idx+dur] = 0.01
        
    envelope[envelope < 0.01] = 0.01
    return envelope

def generate_mock_subject(user_id, archetype):
    rows = []
    n_epochs = archetype['epochs']
    
    strain_start = archetype['strain_start']
    strain_end = archetype['strain_end']
    strains = np.linspace(strain_start, strain_end, n_epochs) + np.random.normal(0, 0.3, n_epochs)
    strains = np.clip(np.round(strains), 0, 10).astype(int)
    
    for epoch_idx in range(n_epochs):
        env_l = generate_rms_envelope(archetype, epoch_idx, n_epochs)
        env_r = generate_rms_envelope(archetype, epoch_idx, n_epochs) * np.random.uniform(0.9, 1.1)
        
        ana_l = analyze_channel(env_l, config=TBConfig, is_live_buffer=False)
        ana_r = analyze_channel(env_r, config=TBConfig, is_live_buffer=False)
        
        eindex_l = compute_eindex_for_window(env_l, config=TBConfig)
        eindex_r = compute_eindex_for_window(env_r, config=TBConfig)
        
        ss_penalty_l = compute_short_suma_freq_penalty(ana_l['suma_bins'], config=TBConfig)
        ss_penalty_r = compute_short_suma_freq_penalty(ana_r['suma_bins'], config=TBConfig)
        
        denom = (ana_r['session_apdf'][50] + ana_l['session_apdf'][50])
        ai = (ana_r['session_apdf'][50] - ana_l['session_apdf'][50]) / denom if denom > 0 else 0.0
        
        row = {
            "user_name": f"MockUser_{user_id:02d}_{archetype['name']}",
            "session_id": f"mock_session_{user_id:02d}",
            "epoch_index": epoch_idx + 1,
            "subjective_strain_cr10": strains[epoch_idx],
            "strain_reported": 1,
            "elapsed_minutes": (epoch_idx + 1) * 5,
            
            "eindex_live_left": eindex_l,
            "eindex_live_right": eindex_r,
            "gap_frequency_left": ana_l['gaps_count'] / 5.0,
            "gap_frequency_right": ana_r['gaps_count'] / 5.0,
            "short_suma_penalty_left": ss_penalty_l,
            "short_suma_penalty_right": ss_penalty_r,
            
            "apdf_50_left": ana_l['session_apdf'][50],
            "apdf_50_right": ana_r['session_apdf'][50],
            "asymmetry_index_ai": ai,
            
            "mdf_trend_left": 0.0,
            "mdf_trend_right": 0.0,
            "fatigue_slope_left": 0.0,
            "fatigue_slope_right": 0.0,
            "apdf_10_left": ana_l['session_apdf'][10],
            "apdf_10_right": ana_r['session_apdf'][10],
            "apdf_90_left": ana_l['session_apdf'][90],
            "apdf_90_right": ana_r['session_apdf'][90],
            "total_suma_bursts_left": ana_l['suma_count'],
            "total_suma_bursts_right": ana_r['suma_count'],
            "mdf_hz_left": 0.0,
            "mdf_hz_right": 0.0,
            "gap_freq_trend_left": 0.0,
            "gap_freq_trend_right": 0.0,
            "eindex_trend_left": 0.0,
            "eindex_trend_right": 0.0,
        }
        
        if epoch_idx < n_epochs - 1:
            row["target_future_strain"] = strains[epoch_idx + 1]
        else:
            row["target_future_strain"] = np.nan
            
        rows.append(row)
        
    return pd.DataFrame(rows)

def main():
    print("==================================================")
    print("STEP 11 — MOCK DATA SIMULATION (HYPOTHESIS 1)")
    print("==================================================")
    
    archetypes = [
        {"name": "Tough", "epochs": 15, "strain_start": 0, "strain_end": 2, "base_rve": 0.5, "trend_rve_per_epoch": 0.0, "bursts": 5, "gaps": 2},
        {"name": "Tough", "epochs": 15, "strain_start": 0, "strain_end": 1, "base_rve": 0.5, "trend_rve_per_epoch": 0.0, "bursts": 4, "gaps": 3},
        {"name": "Tense", "epochs": 10, "strain_start": 2, "strain_end": 4, "base_rve": 4.0, "trend_rve_per_epoch": 0.2, "bursts": 20, "gaps": 1},
        {"name": "Tense", "epochs": 12, "strain_start": 2, "strain_end": 4, "base_rve": 3.5, "trend_rve_per_epoch": 0.1, "bursts": 15, "gaps": 1},
        {"name": "Tense", "epochs": 11, "strain_start": 1, "strain_end": 3, "base_rve": 4.5, "trend_rve_per_epoch": 0.1, "bursts": 18, "gaps": 0},
        {"name": "Fidgeter", "epochs": 12, "strain_start": 1, "strain_end": 3, "base_rve": 2.0, "trend_rve_per_epoch": 0.0, "bursts": 10, "gaps": 25},
        {"name": "Fidgeter", "epochs": 14, "strain_start": 2, "strain_end": 3, "base_rve": 1.5, "trend_rve_per_epoch": 0.0, "bursts": 12, "gaps": 30},
        {"name": "Fidgeter", "epochs": 10, "strain_start": 1, "strain_end": 2, "base_rve": 2.2, "trend_rve_per_epoch": 0.0, "bursts": 8, "gaps": 20},
        {"name": "Average", "epochs": 16, "strain_start": 1, "strain_end": 5, "base_rve": 1.0, "trend_rve_per_epoch": 0.15, "bursts": 12, "gaps": 5},
        {"name": "Average", "epochs": 15, "strain_start": 0, "strain_end": 4, "base_rve": 1.2, "trend_rve_per_epoch": 0.1, "bursts": 10, "gaps": 4},
        {"name": "Average", "epochs": 14, "strain_start": 1, "strain_end": 4, "base_rve": 0.8, "trend_rve_per_epoch": 0.15, "bursts": 15, "gaps": 6},
        {"name": "Average", "epochs": 16, "strain_start": 2, "strain_end": 5, "base_rve": 1.5, "trend_rve_per_epoch": 0.2, "bursts": 14, "gaps": 3},
        {"name": "Short", "epochs": 8, "strain_start": 2, "strain_end": 4, "base_rve": 2.5, "trend_rve_per_epoch": 0.3, "bursts": 15, "gaps": 2},
        {"name": "Short", "epochs": 9, "strain_start": 1, "strain_end": 4, "base_rve": 2.0, "trend_rve_per_epoch": 0.4, "bursts": 18, "gaps": 1},
    ]
    
    mock_dfs = []
    for i, arch in enumerate(archetypes):
        df_mock = generate_mock_subject(i+1, arch)
        df_mock = df_mock.dropna(subset=['target_future_strain'])
        mock_dfs.append(df_mock)
        
    df_mock_all = pd.concat(mock_dfs, ignore_index=True)
    print(f"\nGenerated {len(df_mock_all)} mock pairs across 14 mock subjects.")
    
    print("\nFetching real data...")
    df_raw = fetch_raw()
    df_full = step1_audit(df_raw)
    
    calib = df_full[['user_name', 'session_id', 'calibration_rms_left', 'calibration_rms_right']].drop_duplicates()
    calib['L_R_pair'] = calib.apply(lambda r: f"{r['calibration_rms_left']:.3f}_{r['calibration_rms_right']:.3f}", axis=1)
    pc = calib['L_R_pair'].value_counts()
    dup = pc[pc > 1].index
    flagged = set(calib[calib['L_R_pair'].isin(dup)]['session_id'])
    
    df_pairs_real = step2a_construct_targets(df_full)
    df_pairs_clean = df_pairs_real[~df_pairs_real['session_id'].isin(flagged)].copy()
    
    print(f"Loaded {len(df_pairs_clean)} clean pairs from {df_pairs_clean['user_name'].nunique()} real subjects.")
    
    df_hybrid = pd.concat([df_pairs_clean, df_mock_all], ignore_index=True)
    print(f"\nHybrid Dataset: {len(df_hybrid)} pairs, {df_hybrid['user_name'].nunique()} subjects.")
    
    # Save to CSV so you can inspect the data
    output_file = "hybrid_mock_dataset.csv"
    df_hybrid.to_csv(output_file, index=False)
    print(f"--> Saved generated data to: {output_file}")
    
    SET_A, SET_B, _ = step2b_define_feature_sets()
    
    def quick_eval(df_p, feature_set, feature_set_name, use_k3=False):
        df_p = df_p.reset_index(drop=True)
        users = sorted(df_p["user_name"].unique())
        yt_c, yp_c = [], []
        
        # Suppress PyMC progress bars and output temporarily
        import logging
        logger = logging.getLogger("pymc")
        logger.setLevel(logging.ERROR)
        
        for i, test_user in enumerate(users):
            print(f"  [{i+1}/{len(users)}] Evaluating user {test_user} (LOSO)...")
            tm = df_p["user_name"] != test_user
            te = df_p["user_name"] == test_user
            
            # Monkeypatch stdout to prevent step3_feature_engineering from spamming logs 25 times
            old_stdout = sys.stdout
            sys.stdout = open(os.devnull, 'w')
            try:
                df_sc, _ = step3_feature_engineering(df_p, feature_set, feature_set_name, tm)
            finally:
                sys.stdout.close()
                sys.stdout = old_stdout
                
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
            
            if len(X_tr) == 0: continue
            
            m = build_model(X_tr, y_tr, u_tr, len(u2i), len(feature_set), use_horseshoe=False)
            with m:
                # Keep it fast!
                id_ = pm.sample(draws=200, tune=200, chains=1, target_accept=0.95, progressbar=False, random_seed=42)
                
            apo = id_.posterior["alpha_pop"].values.flatten()
            bpo = id_.posterior["beta_pop"].values.reshape(len(apo), len(feature_set))
            tau = id_.posterior["tau_alpha"].values.flatten()
            siy = id_.posterior["sigma_y"].values.flatten()
            
            if not use_k3:
                cp = [float(np.mean(apo + bpo @ X_te[j])) for j in range(len(ts))]
                yt_c.extend(y_te.tolist()); yp_c.extend(cp)
            else:
                K = 3
                if len(ts) >= K + 1:
                    X_c, y_c = X_te[:K], y_te[:K]
                    res = np.sum(y_c[:, None] - (X_c @ bpo.T), axis=0)
                    vp = 1.0 / (1.0/tau**2 + K/siy**2)
                    au = vp * (apo/tau**2 + res/siy**2)
                    kp = [float(np.mean(au + bpo @ X_te[K:][j])) for j in range(len(X_te[K:]))]
                    yt_c.extend(y_te[K:].tolist()); yp_c.extend(kp)
                    
        if not yt_c: return float('nan')
        return round(float(mean_absolute_error(yt_c, yp_c)), 3)
    
    print("\nEvaluating SET_B with K=3 Personalization on Hybrid Dataset...")
    mae_hybrid_k3 = quick_eval(df_hybrid, SET_B, 'SET_B', True)
    
    print("\n==================================================")
    print("                FINAL RESULTS                     ")
    print("==================================================")
    print(f"Hybrid Dataset (25 users) SET_B K=3 MAE: {mae_hybrid_k3}")
    
    print("\nSample Mock User (Tense Archetype) Raw Values:")
    sample = df_hybrid[df_hybrid['user_name'] == 'MockUser_03_Tense'].head()
    print(sample[['epoch_index', 'subjective_strain_cr10', 'target_future_strain', 'eindex_live_left', 'gap_frequency_left', 'apdf_50_left']].to_string(index=False))

if __name__ == '__main__':
    main()
