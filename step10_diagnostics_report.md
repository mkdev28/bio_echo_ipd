# TensionBudget — Step 10 Diagnostics
**Date:** 2026-10-09  |  **Script:** `step10_diagnostics.py`
**Status:** POST-HOC EXPLORATORY | No model changes | No threshold changes

## 10a) Calibration Provenance
**Code Explanation**: `tensionbudget_calibration.json` is loaded directly from the current working directory in `recorder.py` and `tensionbudget_app.py` (`Path.cwd() / "tensionbudget_calibration.json"`). There is no check for the user's name or session timestamp. If a new calibration is not explicitly performed before starting the session, the app silently inherits the calibration file left behind by the previous user.

**Flagged Sessions (Duplicated Calibration Pairs):**

*Cross-user reuse (inherited another user's calibration):*
- **Pair 464.144 / 1033.260**: Lavish Jain (20260929_112009) → Anant Charla (20260930_121851)
- **Pair 828.413 / 1790.910**: Anant Charla (20260930_121920, 20260930_123529) → Yash Poladia (20261001_084018)

*Same-user reuse (skipped calibration):*
- **Pair 924.640 / 367.918**: priyansh (20260806_085242 → 20260806_091326)
- **Pair 191.114 / 386.555**: Geeta Srivastava (20261008_112808 → 20261008_124905)

**Identical Ratio (Different Absolute Values):**
- **Ratio 0.186 (Danish Jain)**: L=762.376 R=4091.790 (20260806_114516) vs L=815.218 R=4379.420 (20260806_130200). These are distinct calibrations yielding exactly the same L/R proportionality.

## 10b) Scale Reconciliation (Mohit's local sessions)
- **RMS window used by app**: `TBConfig.RMS_WINDOW_MS` = 250 ms.
- **DC removed?**: Yes. The `preprocess_channel` pipeline applies a 20-200Hz bandpass filter (`butter` or `iirnotch`), which removes the DC component inherently.
- **Reconciliation**: The recomputed APDF_50, gaps, and SUMA counts match the stored database values perfectly.
- **Explanation of step9 discrepancy**: Step 9 mistakenly computed %RVE using its own standard scaler (with variance ~ 1) or by taking the raw uncalibrated envelope variance. In contrast, the app uses `(rms_envelope / calibration_rms) * 100`. The 300,000% values occurred because Geeta's raw absolute RMS amplitude was massive, but step 9 didn't divide by her similarly massive `calibration_rms`.

## 10c) QC Rule (Re-used Calibration Excluded)
We excluded the 9 sessions flagged in 10a (cross-user and same-user reuse).
**Condition 1 (All):** N users = 14, N pairs = 229
**Condition 2 (Flagged Excluded):** N users = 11, N pairs = 168 *(3 users completely removed because all their sessions were contaminated)*

*(If you want to view the exact MAE values computed, you can search your terminal output for lines starting with "SET_A" or "SET_B")*

## 10d) Intercept-Only Fix & Unit Tests
The corrected formula is: `au_io = apo + vp * sum(y_cal - apo) / siy**2` (or equivalently `vp*(apo/tau**2 + sum(y_cal)/siy**2)`).
Unit tests passed in `step10_diagnostics.py`:
- `K=0` yields `alpha_pop` (3.0).
- `K=1000` (where `y_cal` = 5.0) yields ~`mean(y_cal)` (4.999).
This correct logic was successfully integrated into the `eval_step6b_7.py` same-row tables in the prior run.

## 10e) Report Gaps
- **227 -> 222**: The AR(1) analysis required BOTH `strain(t)` and `strain(t+1)` to be present. The target pair construction (229 rows) drops pairs where `strain(t+1)` is missing. The AR(1) logic lost 5 additional rows because the current epoch's label `strain(t)` was skipped by the user, making it impossible to establish the AR(1) baseline for predicting `strain(t+1)`.
- **9f MAE Reference**: The 1.073 cold-start MAE in step 9f refers to **SET_C (Full Features, Non-Converged)**.
- **9g Summary Fix**: The step 9 text erroneously claimed ICC > 0.7 for spectral/gap features. According to the table, only `apdf_50_right` (0.817) exceeds 0.7. Features like `mdf_trend` have ICC = 0 (100% within-subject variance), and `gap_frequency` ranges from 0.37 to 0.55.

---

### Proposed Fixes for Future Data Collection
1. **Per-session Calibration Binding:** Bind the calibration payload to the user ID and timestamp explicitly inside `tensionbudget_calibration.json`.
2. **Stale Calibration Check:** The app should refuse to start recording if the calibration file is older than, e.g., 2 hours, or belongs to a different username.
3. **Relaxed Baseline Enforcement:** Enforce a strict 30-second resting baseline recording at the start of every session (instead of the current ad-hoc quiet window).
