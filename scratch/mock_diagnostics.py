import os
import sys
import pandas as pd
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# Import from the script we just wrote
from step11_mock_data_gen import generate_mock_subject

def main():
    print("==================================================")
    print("MOCK DATA THOROUGH DIAGNOSTICS")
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
        mock_dfs.append(df_mock)
    
    df = pd.concat(mock_dfs, ignore_index=True)
    
    print(f"Total mock records generated: {len(df)}")
    
    print("\n--- 1. STRAIN REPORTED (Constraint Check) ---")
    strains = df['subjective_strain_cr10'].value_counts().sort_index()
    print("Borg Ratings Frequency:")
    print(strains)
    
    max_strain = df['subjective_strain_cr10'].max()
    min_strain = df['subjective_strain_cr10'].min()
    print(f"Strain Range: [{min_strain}, {max_strain}] (Should be exactly as planned, mostly <= 5)")

    print("\n--- 2. EINDEX_LIVE (Bounds Check) ---")
    eindex_l = df['eindex_live_left']
    eindex_r = df['eindex_live_right']
    print(f"Left EIndex Range: [{eindex_l.min():.3f}, {eindex_l.max():.3f}] (Must be in [-2.0, +2.0])")
    print(f"Right EIndex Range: [{eindex_r.min():.3f}, {eindex_r.max():.3f}] (Must be in [-2.0, +2.0])")

    print("\n--- 3. SHORT_SUMA_PENALTY (Bounds Check) ---")
    suma_pen_l = df['short_suma_penalty_left']
    suma_pen_r = df['short_suma_penalty_right']
    print(f"Left SUMA Penalty Range: [{suma_pen_l.min():.3f}, {suma_pen_l.max():.3f}] (Must be in [0.0, 1.0])")
    print(f"Right SUMA Penalty Range: [{suma_pen_r.min():.3f}, {suma_pen_r.max():.3f}] (Must be in [0.0, 1.0])")
    
    print("\n--- 4. GAP FREQUENCY (Realism Check) ---")
    gap_freq_l = df['gap_frequency_left']
    gap_freq_r = df['gap_frequency_right']
    print(f"Left Gap Freq (gaps/min): Mean={gap_freq_l.mean():.2f}, Range=[{gap_freq_l.min():.1f}, {gap_freq_l.max():.1f}]")
    print(f"Right Gap Freq (gaps/min): Mean={gap_freq_r.mean():.2f}, Range=[{gap_freq_r.min():.1f}, {gap_freq_r.max():.1f}]")
    # Expected: "Fidgeter" generates up to ~6 gaps/min (30 gaps / 5 min). "Tense" generates ~0-1 gaps/min.
    
    print("\n--- 5. ASYMMETRY INDEX (Bounds Check) ---")
    ai = df['asymmetry_index_ai']
    print(f"AI Range: [{ai.min():.3f}, {ai.max():.3f}] (Must be in [-1.0, +1.0])")
    
    print("\n--- 6. APDF CONSISTENCY (apdf_10 <= apdf_50 <= apdf_90) ---")
    inconsistent_apdf = df[(df['apdf_10_left'] > df['apdf_50_left']) | (df['apdf_50_left'] > df['apdf_90_left'])]
    if len(inconsistent_apdf) == 0:
        print("PASS: APDF 10 <= 50 <= 90 for all epochs.")
    else:
        print(f"FAIL: Found {len(inconsistent_apdf)} rows with inconsistent APDF.")

    print("\n--- 7. COLLINEARITY (Does APDF correlate with Strain as expected?) ---")
    corr_apdf_strain = df['apdf_50_left'].corr(df['subjective_strain_cr10'])
    corr_eindex_strain = df['eindex_live_left'].corr(df['subjective_strain_cr10'])
    print(f"Correlation (APDF_50, Strain): {corr_apdf_strain:.3f} (Should be moderately positive)")
    print(f"Correlation (EIndex, Strain): {corr_eindex_strain:.3f} (Should be moderately positive)")
    
    print("\n--- SAMPLE ROW (Fidgeter Profile) ---")
    fidgeter_rows = df[df['user_name'].str.contains('Fidgeter')]
    if not fidgeter_rows.empty:
        print(fidgeter_rows[['epoch_index', 'subjective_strain_cr10', 'gap_frequency_left', 'eindex_live_left']].head(3).to_string(index=False))

if __name__ == '__main__':
    main()
