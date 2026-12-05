import os
import sys
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from train_pymc_hierarchical_model_v2 import run_loso_evaluation, step2b_define_feature_sets

def main():
    print("==================================================")
    print("STEP 11 — RUN ML MODEL ON HYBRID DATASET")
    print("==================================================")
    
    hybrid_file = "hybrid_mock_dataset.csv"
    if not os.path.exists(hybrid_file):
        print(f"Error: {hybrid_file} not found. Please generate it first.")
        sys.exit(1)
        
    print(f"Loading {hybrid_file}...")
    df_hybrid = pd.read_csv(hybrid_file)
    print(f"Loaded {len(df_hybrid)} pairs from {df_hybrid['user_name'].nunique()} subjects.")
    
    # We define the feature sets exactly as the original pipeline did
    SET_A, SET_B, SET_C = step2b_define_feature_sets()
    
    results = {}
    
    # Let's run just SET_B first for faster evaluation, or all if you prefer
    print("\nStarting Full LOSO Evaluation Protocol on Hybrid Data (This will take a while)...")
    
    print("\n--- Testing SET_B (13 features, No Horseshoe) ---")
    results["SET_B"] = run_loso_evaluation(df_hybrid, SET_B, "SET_B", use_horseshoe=False)
    
    print("\n--- Testing SET_C (25 features, Horseshoe Regularized) ---")
    results["SET_C"] = run_loso_evaluation(df_hybrid, SET_C, "SET_C", use_horseshoe=True)
    
    # Output report
    report_file = "loso_report_hybrid.md"
    with open(report_file, "w") as f:
        f.write("# TensionBudget PyMC Pipeline Results on HYBRID MOCK DATASET\n\n")
        for sname, sres in results.items():
            f.write(f"### {sname}\n")
            f.write("| Protocol | MAE | Corr | N |\n|---|---|---|---|\n")
            for k, v in sres.items():
                if v:
                    f.write(f"| {k} | {v['mae']:.3f} | {v['corr']:.3f} | {v['n']} |\n")
            f.write("\n")
            
    print(f"\nSaved {report_file}")

if __name__ == '__main__':
    main()
