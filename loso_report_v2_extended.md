# TensionBudget — Extended Evaluation Report (Steps 6b + 7)
**Date:** 2026-10-09 11:09  |  **Script:** `eval_step6b_7.py`
**Subjects:** 14  |  **Total forecast pairs:** 229

> [!IMPORTANT]
> **SET_C is NON-CONVERGED** (divergences in every LOSO fold). Numbers listed for completeness only — do not use as evidence.

> [!NOTE]
> The pooled Pearson r of the Global Mean baseline (≈ −0.48) is a LOSO artifact: the training mean is biased opposite the held-out subject. Do not interpret pooled correlation of any constant-like predictor.

> [!NOTE]
> All Step 7 analyses are labelled **POST-HOC EXPLORATORY**. The headline result remains the v2 LOSO evaluation.

## SET_A

### Same-Row Comparison Table

| Protocol | N | MAE | RMSE | Pearson r | Within-Subj r | CI Coverage | Global Mean MAE | Persistence MAE | Pers.Mean MAE | Intercept-Only MAE | Cold (same rows) MAE |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Cold Start (all) | 229 | 1.025 | 1.43 | -0.091 | -0.059 | 0.821 | 0.989 | 0.515 | — | — | — |
| Personalized K=3 | 185 | 1.26 | 1.631 | 0.157 | 0.065 | 0.838 | 0.907 | 0.497 | 1.295 | 2.714 | 0.919 |
| Personalized K=5 | 157 | 1.246 | 1.588 | 0.111 | 0.051 | 0.815 | 0.876 | 0.503 | 1.304 | 3.073 | 0.873 |

### Alert Metrics (strain ≥ 4.0)

**Cold Start**: TP=0 TN=186 FP=0 FN=43 | Precision=0.0 Recall=0.0 F1=0.0
**K=3**: TP=9 TN=126 FP=23 FN=27 | Precision=0.281 Recall=0.25 F1=0.265
**K=5**: TP=1 TN=123 FP=1 FN=32 | Precision=0.5 Recall=0.03 F1=0.057

### Per-Subject MAE Table

| Subject | Cold | Persistence | Global Mean | K=3 Model | K=3 Pers.Mean |
|---|---|---|---|---|---|
| Anant Charla | 0.557 | 0.5 | 0.522 | 0.645 | 0.619 |
| Aryan Morya | 2.022 | 0.333 | 1.904 | 0.766 | 0.25 |
| Danish Jain | 0.972 | 0.636 | 0.975 | 1.088 | 1.25 |
| Dipesh | 1.028 | 0.36 | 0.987 | 1.139 | 1.348 |
| Geeta Srivastava | 1.478 | 0.5 | 1.57 | 0.615 | 1.222 |
| Lavish Jain | 1.227 | 0.515 | 1.035 | 1.784 | 0.933 |
| Mohit | 1.315 | 0.793 | 1.344 | 1.868 | 2.154 |
| Namita Pulgam | 0.969 | 0.167 | 0.873 | 1.24 | 1.444 |
| Pratik | 0.389 | 0.138 | 0.41 | 1.144 | 1.256 |
| Rajeev | 1.836 | 1.0 | 1.808 | 1.728 | 1.9 |
| Yash Poladia | 0.684 | 0.429 | 0.707 | 0.822 | 1.091 |
| moko | 0.653 | 0.625 | 0.701 | 1.173 | 1.4 |
| nilesh sir | 0.885 | 0.4 | 0.713 | — | — |
| priyansh | 0.876 | 0.929 | 0.849 | 0.598 | 1.061 |

### Within-Subject Pearson r [Cold Start]

| Subject | r |
|---|---|
| Anant Charla | -0.026 |
| Aryan Morya | -0.458 |
| Danish Jain | 0.073 |
| Dipesh | -0.192 |
| Geeta Srivastava | 0.388 |
| Lavish Jain | -0.322 |
| Mohit | 0.092 |
| Namita Pulgam | -0.547 |
| Pratik | -0.106 |
| Rajeev | 0.442 |
| Yash Poladia | 0.274 |
| moko | 0.457 |
| nilesh sir | 0.441 |
| priyansh | 0.341 |

### Within-Subject Pearson r [K=3]

| Subject | r |
|---|---|
| Anant Charla | -0.231 |
| Aryan Morya | -0.074 |
| Danish Jain | -0.072 |
| Dipesh | -0.202 |
| Geeta Srivastava | 0.291 |
| Lavish Jain | -0.123 |
| Mohit | 0.075 |
| Namita Pulgam | -0.447 |
| Pratik | 0.132 |
| Rajeev | 0.439 |
| Yash Poladia | 0.233 |
| moko | 0.789 |
| priyansh | 0.3 |

## SET_B

### Same-Row Comparison Table

| Protocol | N | MAE | RMSE | Pearson r | Within-Subj r | CI Coverage | Global Mean MAE | Persistence MAE | Pers.Mean MAE | Intercept-Only MAE | Cold (same rows) MAE |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Cold Start (all) | 229 | 1.037 | 1.419 | -0.082 | -0.026 | 0.83 | 0.989 | 0.515 | — | — | — |
| Personalized K=3 | 185 | 1.228 | 1.578 | 0.168 | 0.038 | 0.827 | 0.907 | 0.497 | 1.295 | 2.712 | 0.941 |
| Personalized K=5 | 157 | 1.25 | 1.58 | 0.147 | 0.044 | 0.822 | 0.876 | 0.503 | 1.304 | 3.075 | 0.882 |

### Alert Metrics (strain ≥ 4.0)

**Cold Start**: TP=1 TN=185 FP=1 FN=42 | Precision=0.5 Recall=0.023 F1=0.044
**K=3**: TP=4 TN=133 FP=16 FN=32 | Precision=0.2 Recall=0.111 F1=0.143
**K=5**: TP=1 TN=124 FP=0 FN=32 | Precision=1.0 Recall=0.03 F1=0.059

### Per-Subject MAE Table

| Subject | Cold | Persistence | Global Mean | K=3 Model | K=3 Pers.Mean |
|---|---|---|---|---|---|
| Anant Charla | 0.573 | 0.5 | 0.522 | 0.717 | 0.619 |
| Aryan Morya | 2.001 | 0.333 | 1.904 | 0.799 | 0.25 |
| Danish Jain | 0.979 | 0.636 | 0.975 | 1.041 | 1.25 |
| Dipesh | 1.086 | 0.36 | 0.987 | 1.189 | 1.348 |
| Geeta Srivastava | 1.577 | 0.5 | 1.57 | 0.716 | 1.222 |
| Lavish Jain | 1.187 | 0.515 | 1.035 | 1.488 | 0.933 |
| Mohit | 1.278 | 0.793 | 1.344 | 1.887 | 2.154 |
| Namita Pulgam | 0.941 | 0.167 | 0.873 | 1.252 | 1.444 |
| Pratik | 0.438 | 0.138 | 0.41 | 1.11 | 1.256 |
| Rajeev | 1.879 | 1.0 | 1.808 | 1.81 | 1.9 |
| Yash Poladia | 0.625 | 0.429 | 0.707 | 0.728 | 1.091 |
| moko | 0.806 | 0.625 | 0.701 | 1.402 | 1.4 |
| nilesh sir | 0.989 | 0.4 | 0.713 | — | — |
| priyansh | 0.858 | 0.929 | 0.849 | 0.561 | 1.061 |

### Within-Subject Pearson r [Cold Start]

| Subject | r |
|---|---|
| Anant Charla | 0.116 |
| Aryan Morya | -0.191 |
| Danish Jain | 0.1 |
| Dipesh | -0.613 |
| Geeta Srivastava | 0.401 |
| Lavish Jain | -0.311 |
| Mohit | 0.125 |
| Namita Pulgam | -0.666 |
| Pratik | -0.161 |
| Rajeev | 0.372 |
| Yash Poladia | 0.405 |
| moko | 0.077 |
| nilesh sir | -0.014 |
| priyansh | 0.368 |

### Within-Subject Pearson r [K=3]

| Subject | r |
|---|---|
| Anant Charla | 0.128 |
| Aryan Morya | 0.222 |
| Danish Jain | -0.125 |
| Dipesh | -0.628 |
| Geeta Srivastava | 0.235 |
| Lavish Jain | -0.119 |
| Mohit | 0.133 |
| Namita Pulgam | -0.657 |
| Pratik | -0.11 |
| Rajeev | 0.407 |
| Yash Poladia | 0.277 |
| moko | 0.75 |
| priyansh | 0.321 |

## SET_C_NONCONVERGED **[NON-CONVERGED — DO NOT USE]**

### Same-Row Comparison Table

| Protocol | N | MAE | RMSE | Pearson r | Within-Subj r | CI Coverage | Global Mean MAE | Persistence MAE | Pers.Mean MAE | Intercept-Only MAE | Cold (same rows) MAE |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Cold Start (all) | 229 | 0.988 | 1.346 | -0.121 | 0.024 | 0.825 | 0.989 | 0.515 | — | — | — |
| Personalized K=3 | 185 | 1.114 | 1.458 | 0.232 | 0.089 | 0.849 | 0.907 | 0.497 | 1.295 | 2.678 | 0.898 |
| Personalized K=5 | 157 | 1.178 | 1.528 | 0.169 | 0.067 | 0.828 | 0.876 | 0.503 | 1.304 | 3.046 | 0.859 |

### Alert Metrics (strain ≥ 4.0)

**Cold Start**: TP=0 TN=186 FP=0 FN=43 | Precision=0.0 Recall=0.0 F1=0.0
**K=3**: TP=1 TN=148 FP=1 FN=35 | Precision=0.5 Recall=0.028 F1=0.053
**K=5**: TP=0 TN=124 FP=0 FN=33 | Precision=0.0 Recall=0.0 F1=0.0

### Per-Subject MAE Table

| Subject | Cold | Persistence | Global Mean | K=3 Model | K=3 Pers.Mean |
|---|---|---|---|---|---|
| Anant Charla | 0.56 | 0.5 | 0.522 | 0.628 | 0.619 |
| Aryan Morya | 1.971 | 0.333 | 1.904 | 0.756 | 0.25 |
| Danish Jain | 0.969 | 0.636 | 0.975 | 1.004 | 1.25 |
| Dipesh | 1.049 | 0.36 | 0.987 | 1.16 | 1.348 |
| Geeta Srivastava | 1.57 | 0.5 | 1.57 | 0.735 | 1.222 |
| Lavish Jain | 1.041 | 0.515 | 1.035 | 0.997 | 0.933 |
| Mohit | 1.309 | 0.793 | 1.344 | 1.866 | 2.154 |
| Namita Pulgam | 0.808 | 0.167 | 0.873 | 1.059 | 1.444 |
| Pratik | 0.36 | 0.138 | 0.41 | 1.028 | 1.256 |
| Rajeev | 1.855 | 1.0 | 1.808 | 1.802 | 1.9 |
| Yash Poladia | 0.674 | 0.429 | 0.707 | 0.7 | 1.091 |
| moko | 0.731 | 0.625 | 0.701 | 1.271 | 1.4 |
| nilesh sir | 0.701 | 0.4 | 0.713 | — | — |
| priyansh | 0.849 | 0.929 | 0.849 | 0.673 | 1.061 |

### Within-Subject Pearson r [Cold Start]

| Subject | r |
|---|---|
| Anant Charla | -0.274 |
| Aryan Morya | 0.341 |
| Danish Jain | 0.096 |
| Dipesh | -0.615 |
| Geeta Srivastava | -0.223 |
| Lavish Jain | -0.056 |
| Mohit | 0.267 |
| Namita Pulgam | 0.856 |
| Pratik | -0.126 |
| Rajeev | 0.387 |
| Yash Poladia | 0.638 |
| moko | -0.047 |
| nilesh sir | -0.226 |
| priyansh | 0.231 |

### Within-Subject Pearson r [K=3]

| Subject | r |
|---|---|
| Anant Charla | 0.042 |
| Aryan Morya | 0.359 |
| Danish Jain | 0.084 |
| Dipesh | -0.63 |
| Geeta Srivastava | -0.286 |
| Lavish Jain | 0.427 |
| Mohit | 0.236 |
| Namita Pulgam | 0.772 |
| Pratik | -0.109 |
| Rajeev | 0.374 |
| Yash Poladia | 0.561 |
| moko | 0.337 |
| priyansh | 0.147 |

## Step 6b.7 — Personalized Update Unit Test

Synthetic: 10 training users, new user has true offset = +5 above pop mean, K=3 labels.

| Metric | Value |
|---|---|
| Prior mean (alpha_pop) | 4.27 |
| True alpha_u | 8.5 |
| Posterior mean after K=3 | 8.1 |
| Shrinkage toward true | 90.7% |
| tau_alpha posterior mean | 1.15 |
| sigma_y posterior mean | 0.48 |
| Result | PASS |

**Real-data observation (Personalized K=3 MAE > Cold Start):**
The first K=3 epochs are the earliest session epochs (lowest strain, warmup).
The intercept update learns a low baseline; scored epochs have higher strain.
This is a **temporal confound**, not a numerical bug.
Fix requires randomly sampling K calibration epochs (protocol change; out of scope).

## Step 6b.4 — Scaling Ablation

| Feature Set | Scaler | Cold MAE | K=3 MAE |
|---|---|---|---|
| SET_A | per-subject causal expanding (headline) | 1.016 | 1.196 |
| SET_B | per-subject causal expanding (headline) | 1.038 | 1.163 |
| SET_A_global | global (train-fold stats) | 1.034 | 1.098 |
| SET_B_global | global (train-fold stats) | 1.084 | 1.135 |

## Step 6b.5 — Sensitivity Analysis

### (a) QC-Flagged Sessions
No sessions flagged by QC gate; condition identical to headline.

### (b) Geeta Srivastava
Labels used = raw DB `subjective_strain_cr10` (never overwritten).

| Condition | N Users | N Pairs | Cold MAE | K=3 MAE |
|---|---|---|---|---|
| Geeta INCLUDED (headline, SET_A) | 14 | 229 | 1.016 | 1.196 |
| Geeta EXCLUDED | 13 | 217 | 1.013 | 1.263 |

## Step 7a — Nowcasting (POST-HOC EXPLORATORY)

### SET_A
Concurrent rows: 261  |  Subjects: 14

| Feature | Median Spearman ρ | N subjects |
|---|---|---|
| eindex_live_right | +0.131 | 14 |
| gap_frequency_left | +nan | 14 |
| gap_frequency_right | -0.175 | 14 |
| short_suma_penalty_left | +nan | 14 |
| short_suma_penalty_right | +nan | 14 |
| eindex_live_left | +0.102 | 14 |

### SET_B
Concurrent rows: 258  |  Subjects: 14

| Feature | Median Spearman ρ | N subjects |
|---|---|---|
| gap_frequency_left | +nan | 14 |
| short_suma_penalty_left | +nan | 14 |
| short_suma_penalty_right | +nan | 14 |
| apdf_50_left | +0.345 | 14 |
| fatigue_slope_right | -0.242 | 14 |
| apdf_50_right | +0.214 | 14 |
| fatigue_slope_left | -0.211 | 14 |
| gap_frequency_right | -0.175 | 14 |
| eindex_live_right | +0.111 | 14 |
| eindex_live_left | +0.102 | 14 |
| asymmetry_index_ai | -0.010 | 14 |

## Step 7b — AR(1) Comparison (POST-HOC EXPLORATORY)

### SET_A
AR rows (both labels reported): 227
Delta-strain = 0: 59.9%  |  ±1: 32.6%

| Protocol | MAE | RMSE | Pearson r | Within-Subj r |
|---|---|---|---|---|
| AR(1) Cold Start | 0.598 | 0.893 | 0.739 | 0.667 |
| AR(1)+SET_A Cold | 0.62 | 0.922 | 0.717 | 0.641 |
| AR(1) K=3 | 0.581 | 0.849 | 0.728 | 0.682 |
| AR(1)+SET_A K=3 | 0.618 | 0.868 | 0.71 | 0.661 |

### SET_B
AR rows (both labels reported): 227
Delta-strain = 0: 59.9%  |  ±1: 32.6%

| Protocol | MAE | RMSE | Pearson r | Within-Subj r |
|---|---|---|---|---|
| AR(1) Cold Start | 0.598 | 0.893 | 0.739 | 0.667 |
| AR(1)+SET_B Cold | 0.616 | 0.882 | 0.747 | 0.682 |
| AR(1) K=3 | 0.581 | 0.849 | 0.728 | 0.682 |
| AR(1)+SET_B K=3 | 0.618 | 0.876 | 0.714 | 0.659 |
