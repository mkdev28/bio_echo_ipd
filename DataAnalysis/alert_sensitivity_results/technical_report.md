# BioEcho Alert Threshold Sensitivity Analysis — Technical Report

## 1. Model, Dataset & Alert Rule
- **Existing Model Identifier:** `PyMC_AR1_SET_B` (Hierarchical Bayesian Random-Intercept AR(1) + 13 EMG features, no Horseshoe, `draws=1000, tune=1000, chains=4, target_accept=0.95`).
- **Dataset Size & Subject Count:** `319` 5-minute forecast pairs across `21` participants (`actual_high_strain >= 4.0`: `90` [28.2%]; `< 4.0`: `229` [71.8%]).
- **Alert Rule Structure:** Trigger alert if `P(future_strain >= 4.0) >= prob_threshold` **OR** `p95 >= upper_bound_threshold`, where `p95` is the **95th percentile** of the posterior predictive distribution `y_pp` (`np.percentile(y_pp, 95.0)`).
- **Current Reference Configuration:** `(prob_threshold = 0.85, upper_bound_threshold = 5.5)`.

## 2. Data Validation & Threshold-Invariant Discrimination
- **Exact Count Check:** `N=319` (319 ✓), High-strain=`90` (90 ✓), Low-strain=`229` (229 ✓).
- **Reference Reproduction:** `TP=26, TN=223, FP=6, FN=64` (`Exact match with 26/223/6/64: True`).
- **Threshold-Invariant Continuous Discrimination (`P(strain >= 4.0)`):**
  - **ROC-AUC:** `0.8706` (constant across all 40 binary threshold pairs)
  - **PR-AUC:** `0.7536` (baseline random precision = `0.2821`; constant across all 40 binary threshold pairs)

## 3. Target Criteria Assessment & Top Operating Points
**NO configuration out of all 40 combinations satisfies all four target criteria simultaneously** (`Recall >= 0.75`, `Specificity >= 0.80`, `Precision >= 0.65`, `F1 >= 0.70`).

_No qualifying rows._

### Key Operating Points Comparison
| Role | prob_threshold | upper_bound_threshold | TP | TN | FP | FN | Precision | Recall | Specificity | F1 | Accuracy | Alerts | Alert_Rate |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Current Reference (0.85 / 5.5) | 0.85 | 5.5 | 26 | 223 | 6 | 64 | 0.8125 | 0.2889 | 0.9738 | 0.4262 | 0.7806 | 32 | 0.1003 |
| Best F1 | 0.5 | 4.5 | 69 | 184 | 45 | 21 | 0.6053 | 0.7667 | 0.8035 | 0.6765 | 0.7931 | 114 | 0.3574 |
| Highest Recall w/ Spec >= 0.80 | 0.5 | 4.5 | 69 | 184 | 45 | 21 | 0.6053 | 0.7667 | 0.8035 | 0.6765 | 0.7931 | 114 | 0.3574 |

### Top 10 Configurations Ranked by F1-Score
| prob_threshold | upper_bound_threshold | TP | TN | FP | FN | Precision | Recall | Specificity | F1 | Alerts |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0.8 | 4.5 | 69 | 184 | 45 | 21 | 0.6053 | 0.7667 | 0.8035 | 0.6765 | 114 |
| 0.85 | 4.5 | 69 | 184 | 45 | 21 | 0.6053 | 0.7667 | 0.8035 | 0.6765 | 114 |
| 0.75 | 4.5 | 69 | 184 | 45 | 21 | 0.6053 | 0.7667 | 0.8035 | 0.6765 | 114 |
| 0.7 | 4.5 | 69 | 184 | 45 | 21 | 0.6053 | 0.7667 | 0.8035 | 0.6765 | 114 |
| 0.6 | 4.5 | 69 | 184 | 45 | 21 | 0.6053 | 0.7667 | 0.8035 | 0.6765 | 114 |
| 0.65 | 4.5 | 69 | 184 | 45 | 21 | 0.6053 | 0.7667 | 0.8035 | 0.6765 | 114 |
| 0.5 | 4.5 | 69 | 184 | 45 | 21 | 0.6053 | 0.7667 | 0.8035 | 0.6765 | 114 |
| 0.55 | 4.5 | 69 | 184 | 45 | 21 | 0.6053 | 0.7667 | 0.8035 | 0.6765 | 114 |
| 0.9 | 4.5 | 69 | 184 | 45 | 21 | 0.6053 | 0.7667 | 0.8035 | 0.6765 | 114 |
| 0.95 | 4.5 | 69 | 184 | 45 | 21 | 0.6053 | 0.7667 | 0.8035 | 0.6765 | 114 |

## 4. Metric Definitions
- **Precision:** `TP / (TP + FP)` — fraction of alerts that were truly high strain (`>= 4.0`).
- **Recall (Sensitivity):** `TP / (TP + FN)` — fraction of true high-strain epochs caught.
- **Specificity:** `TN / (TN + FP)` — fraction of low-strain epochs correctly left unalerted (`1 - FPR`).
- **F1-score:** `2 * Precision * Recall / (Precision + Recall)`.
- **Accuracy:** `(TP + TN) / N`.
- **Alert Rate:** `(TP + FP) / N`; **FPR:** `FP / (FP + TN)`; **FNR:** `FN / (FN + TP)`.

## 5. Validation, Leakage Prevention & Subject-Level Variation
- **Evaluation Split Status:** These 319 rows are **Leave-One-Subject-Out (LOSO) held-out test-fold predictions** (out-of-sample per participant, cold-start on participant random intercept).
- **Exploratory Warning (No Leakage Allowed):** Selecting an operating point (`prob_threshold`, `upper_bound_threshold`) directly on these 319 LOSO predictions is **post-hoc exploratory analysis**. Do **not** present the chosen threshold's metrics as an unbiased prospective test score; confirm the chosen threshold via nested LOSO or a fresh prospective cohort before changing production config.
- **Current (0.85 / 5.5):** Per-subject Alert Count min/median/max = 0/1.0/8; Specificity min/median/max = 0.000/1.000/1.000; Recall (among 16 subjects with >=1 high-strain epoch) min/median/max = 0.000/0.178/1.000.
- **Best F1:** Per-subject Alert Count min/median/max = 0/5.0/14; Specificity min/median/max = 0.000/0.846/1.000; Recall (among 16 subjects with >=1 high-strain epoch) min/median/max = 0.000/0.679/1.000.
- **Max Recall (Spec>=0.80):** Per-subject Alert Count min/median/max = 0/5.0/14; Specificity min/median/max = 0.000/0.846/1.000; Recall (among 16 subjects with >=1 high-strain epoch) min/median/max = 0.000/0.679/1.000.

## 6. Recommended Operating Point & Trade-offs
- **Current `(0.85, 5.5)`:** Ultra-conservative (`Specificity = 0.974`, `FP = 6`), but misses `64/90` high-strain epochs (`Recall = 0.289`).
- **Best F1 `(0.50, 4.5)`:** Raises F1 from `0.426` to `0.676` (`Recall = 0.767`, `Precision = 0.605`, `Specificity = 0.803`, `FP = 45`).
- **Highest Recall with Specificity >= 0.80 `(0.50, 4.5)`:** Achieves `Recall = 0.767` while maintaining `Specificity = 0.803` (`Precision = 0.605`, `F1 = 0.676`).
- **Limitation:** Because predictions are cold-start LOSO (no prior ratings for the held-out user to learn `alpha_u`), uncertainty `sigma` is wider than a personalized model; additionally, only 21 subjects (`90` positive epochs) are represented, and threshold selection here is exploratory.