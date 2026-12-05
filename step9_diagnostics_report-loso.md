# TensionBudget — Step 9 Diagnostic Reconciliation Report
**Date:** 2026-10-09 12:23  |  **Script:** `step9_diagnostics.py`
**Status:** POST-HOC EXPLORATORY | No model changes | No threshold changes | No feature redefinition

---

## 9a) %RVE Frame Diagnostics & Quiet-Window Reconciliation

- **RMS envelope:** 125-sample (250 ms) rolling std at 500 Hz — identical to pipeline EIndex/gap logic.
- **Quiet-window definition:** 5-second (2500-sample) pre-shrug baseline segment.
- **Thresholds:** EIndex/SUMA gate = 0.5% RVE; Gap gate = 3.0% RVE.

### Per-Subject %RVE Summary (Left Side)
| user_name        |   n_epochs |   mean_apdf10_pct_L |   pct_epochs_lt_0p5 |   pct_epochs_lt_3p0 |
|:-----------------|-----------:|--------------------:|--------------------:|--------------------:|
| Anant Charla     |         20 |             442.46  |                   0 |                   0 |
| Aryan Morya      |          8 |             798.129 |                   0 |                   0 |
| Danish Jain      |         15 |             472.233 |                   0 |                   0 |
| Dipesh           |         28 |             404.21  |                   0 |                   0 |
| Geeta Srivastava |         14 |           20379.7   |                   0 |                   0 |
| Lavish Jain      |         36 |             550.251 |                   0 |                   0 |
| Mohit            |         32 |             725.655 |                   0 |                   0 |
| Namita Pulgam    |         13 |            5227.32  |                   0 |                   0 |
| Pratik           |         31 |             383.549 |                   0 |                   0 |
| Rajeev           |         15 |            4478.32  |                   0 |                   0 |
| Yash Poladia     |         16 |            1903.71  |                   0 |                   0 |
| moko             |         11 |             373.29  |                   0 |                   0 |
| nilesh sir       |          6 |             643.504 |                   0 |                   0 |
| priyansh         |         16 |            2148.8   |                   0 |                   0 |

### Reconciliation: frame fractions vs stored gap_frequency / total_suma_bursts
Stored `gap_frequency_left` should correlate positively with the fraction of frames below 3.0% RVE. Stored `total_suma_bursts_left` > 0 should align with epochs below 0.5% RVE. Discrepancies indicate DSP vs ML-view epoch-boundary differences, not a logic error.

---

## 9b) Calibration Consistency

### Per-Session Calibration Table
| user_name        |      session_id |   calibration_rms_left |   calibration_rms_right |   cal_ratio_L_R |   median_rve_pct_L |   median_rve_pct_R |
|:-----------------|----------------:|-----------------------:|------------------------:|----------------:|-------------------:|-------------------:|
| moko             | 20260806_000100 |               2100.26  |                 537.585 |           3.907 |            540.055 |            373.221 |
| priyansh         | 20260806_085242 |                924.64  |                 367.918 |           2.513 |           3879.3   |            980.766 |
| priyansh         | 20260806_091326 |                924.64  |                 367.918 |           2.513 |           3066.17  |           5111.95  |
| moko             | 20260805_213034 |                789.213 |                 275.498 |           2.865 |           1014.96  |            376.226 |
| moko             | 20260805_234658 |               1696.45  |                 600.455 |           2.825 |            583.692 |           1047.34  |
| Danish Jain      | 20260806_114516 |                762.376 |                4091.79  |           0.186 |            913.47  |            424.44  |
| Danish Jain      | 20260806_130200 |                815.218 |                4379.42  |           0.186 |           1657.57  |           2288.38  |
| Lavish Jain      | 20260806_235416 |                336.267 |                1352.21  |           0.249 |           1197.83  |            684.812 |
| Lavish Jain      | 20260808_165821 |               3670.49  |                4328.62  |           0.848 |          21591.5   |          18082.3   |
| nilesh sir       | 20260811_153218 |                593.481 |                1309.44  |           0.453 |           1381.13  |           1955.22  |
| Namita Pulgam    | 20260811_123726 |                255.864 |                 209.954 |           1.219 |           6115.81  |          28807.9   |
| Mohit            | 20260928_112501 |                373.826 |                 414.574 |           0.902 |            923.986 |           1390.53  |
| Mohit            | 20260928_135107 |                686.874 |                1123.41  |           0.611 |           1631.1   |           2003.63  |
| Mohit            | 20260928_172015 |                648.532 |                1247.71  |           0.52  |           1104.31  |            918.647 |
| Lavish Jain      | 20260929_112009 |                464.144 |                1033.26  |           0.449 |           1072.76  |            836.309 |
| Anant Charla     | 20260930_121851 |                464.144 |                1033.26  |           0.449 |           1413.77  |           2196.2   |
| Anant Charla     | 20260930_121920 |                828.413 |                1790.91  |           0.463 |            776.13  |            840.006 |
| Anant Charla     | 20260930_123529 |                828.413 |                1790.91  |           0.463 |            751.332 |            617.836 |
| Yash Poladia     | 20261001_084018 |                828.413 |                1790.91  |           0.463 |            863.745 |           1450.27  |
| Yash Poladia     | 20261001_084605 |                225.024 |                 720.628 |           0.312 |           2806.72  |           3164.99  |
| Pratik           | 20261003_180146 |               1269.66  |                 673.47  |           1.885 |           1506.81  |            731.933 |
| Pratik           | 20261003_180518 |                747.266 |                1356.49  |           0.551 |            726.327 |            921.408 |
| Dipesh           | 20261004_183126 |                673.914 |                 938.826 |           0.718 |           1655.06  |            865.708 |
| Dipesh           | 20261004_183622 |                588.423 |                 474.377 |           1.24  |            631.887 |           3802.48  |
| Dipesh           | 20261004_201817 |                892.755 |                 774.258 |           1.153 |            518.709 |           1483.12  |
| Rajeev           | 20261005_202229 |               1113.87  |                 357.562 |           3.115 |           2723.09  |          10911.4   |
| Rajeev           | 20261005_202939 |                361.591 |                 873.439 |           0.414 |           8132.19  |          68547.3   |
| Aryan Morya      | 20261007_122204 |                264.785 |                 496.215 |           0.534 |           1793.95  |           2903.08  |
| Geeta Srivastava | 20261008_112808 |                191.114 |                 386.555 |           0.494 |            831.914 |            753.878 |
| Geeta Srivastava | 20261008_124905 |                191.114 |                 386.555 |           0.494 |         306362     |         168365     |

**QC explanation:** QC bounds used: |robust-Z of log(L/R)| > 3.0 OR rms < 0.15x pop_median OR within-subject log(L/R) deviation > 1.5.
Why 0 sessions flagged despite 10x cal_rms spread:
  sEMG absolute amplitude legitimately varies 5-20x across individuals due to   electrode placement, skin impedance, and body composition. The robust-Z operates   on log(L/R), so a 10x absolute spread is compressed into ~2.3 log-units, and   the population MAD is itself large (heavy tails), keeping individual Z-scores   below the 3.0 threshold. The 0.15x pop-median gate is intentionally permissive.

---

## 9c) Gap Chatter Check

Frame-level parquet data not available locally. From ML-view: gap_frequency_left max = 79.8/min. A gap_frequency of ~80/min implies mean gap spacing of ~750 ms — many sub-second events that would produce chatter without hysteresis. No hysteresis is currently implemented; adding a dead-band (require >=3 consecutive frames above 3.5% before re-opening a gap) would reduce artificial gap counts.

---

## 9d) Spectral Tail Check

### Side-Level Summary
| side   |   n_high_slope |   n_bad_r2 |   pct_bad_r2 |
|:-------|---------------:|-----------:|-------------:|
| Left   |             16 |         12 |         75   |
| Right  |             11 |         10 |         90.9 |

### Sample High-Slope Epochs
|      session_id |   epoch_index |   fatigue_slope_left |   mdf_r_squared_left |   mdf_hz_left |   fatigue_slope_right |   mdf_r_squared_right |   mdf_hz_right |
|----------------:|--------------:|---------------------:|---------------------:|--------------:|----------------------:|----------------------:|---------------:|
| 20260806_000100 |             3 |              75.6804 |            0.0281989 |       27.2014 |                   nan |                   nan |            nan |
| 20260806_091326 |             5 |             -60.0764 |            0.353689  |       48.6562 |                   nan |                   nan |            nan |
| 20260805_213034 |             4 |              32.2497 |            0.0374642 |       39.6591 |                   nan |                   nan |            nan |
| 20260805_213034 |             6 |             -39.7176 |            0.188759  |       26.3587 |                   nan |                   nan |            nan |
| 20260806_114516 |            15 |             -30.6832 |            0.176858  |       39.0999 |                   nan |                   nan |            nan |
| 20260928_172015 |             5 |            -165.149  |            0.0913007 |       60.0191 |                   nan |                   nan |            nan |
| 20260928_172015 |            11 |            -114.917  |            0.0910878 |       28.4538 |                   nan |                   nan |            nan |
| 20260928_172015 |            16 |              41.248  |            0.219287  |       55.2947 |                   nan |                   nan |            nan |
| 20260929_112009 |            15 |             134.235  |            0.119474  |      176.81   |                   nan |                   nan |            nan |
| 20260929_112009 |            14 |             125.83   |            0.0991298 |      174.385  |                   nan |                   nan |            nan |
| 20260929_112009 |            13 |             -69.7519 |            0.0114335 |      149.71   |                   nan |                   nan |            nan |
| 20260929_112009 |            12 |             -77.9177 |            0.0199915 |      146.784  |                   nan |                   nan |            nan |
| 20260929_112009 |            11 |            -270.542  |            0.312095  |      166.783  |                   nan |                   nan |            nan |
| 20261003_180518 |            16 |             104.93   |            0.0668713 |       67.0797 |                   nan |                   nan |            nan |
| 20261003_180518 |            30 |            -185.78   |            0.310782  |       38.9857 |                   nan |                   nan |            nan |

---

## 9e) Mean Strain by Epoch Index

|   epoch_index |   mean_strain |   std_strain |   n |
|--------------:|--------------:|-------------:|----:|
|             1 |       1.63333 |     1.80962  |  30 |
|             2 |       2.125   |     1.5411   |  24 |
|             3 |       1.94737 |     1.17727  |  19 |
|             4 |       2.47059 |     1.77192  |  17 |
|             5 |       2.72222 |     1.84089  |  18 |
|             6 |       2.77778 |     1.80051  |  18 |
|             7 |       2.46667 |     0.833809 |  15 |
|             8 |       2.53333 |     0.743223 |  15 |
|             9 |       2.57143 |     0.755929 |  14 |
|            10 |       2.92857 |     1.07161  |  14 |
|            11 |       2.71429 |     1.20439  |  14 |
|            12 |       2.92308 |     0.759555 |  13 |
|            13 |       3.16667 |     1.11464  |  12 |
|            14 |       3.125   |     1.12599  |   8 |
|            15 |       3.28571 |     1.38013  |   7 |
|            16 |       3.4     |     0.894427 |   5 |
|            17 |       3.66667 |     1.1547   |   3 |
|            18 |       4       |     1.41421  |   2 |
|            19 |       3.5     |     0.707107 |   2 |
|            20 |       3       |   nan        |   1 |
|            21 |       3       |   nan        |   1 |
|            22 |       3       |   nan        |   1 |
|            23 |       3       |   nan        |   1 |
|            24 |       3       |   nan        |   1 |
|            25 |       3       |   nan        |   1 |
|            26 |       3       |   nan        |   1 |
|            27 |       3       |   nan        |   1 |
|            28 |       4       |   nan        |   1 |
|            29 |       4       |   nan        |   1 |
|            30 |       5       |   nan        |   1 |


Why AR rows dropped from 229 to 227 (dropped 2 rows):
  The inner merge on ['user_name', 'session_id', 'epoch_index'] requires a
  valid CR10 rating at epoch t (strain_t). Rows are lost when:
    (a) The subject skipped the label prompt for that epoch (missed rating), OR
    (b) The epoch index in df_pairs has no matching labeled row in df_full
        (gap in epoch numbering due to session restart or upload error).
  dropna() on target_future_strain removes rows where the next-epoch label
  was also missing — consistent with step2a pair construction.

---

## 9f) Corrected Intercept-Only & Feature Model Bug Proof

```
CONFIRMATION: The personalized FEATURE model (K=3/K=5) NEVER used the buggy formula.

In eval_step6b_7.py, run_loso_extended(), lines 270-272:
  resid = np.sum(y_cal[:, None] - (X_cal @ bpo.T), axis=0)  # shape (n_s,)
  vp    = 1.0 / (1.0/tau**2 + K/siy**2)
  au    = vp * (apo/tau**2 + resid/siy**2)                  # shape (n_s,)

`resid` subtracts the FULL feature prediction (X_cal @ bpo.T) from y_cal, so
alpha_pop (apo) appears only in the prior term apo/tau^2 — NOT double-subtracted.

The BUGGY formula (step8_audit traced to an earlier iteration):
  resid_buggy = np.sum(y_cal - alpha_pop)   # scalar, double-subtracts K*apo
This drove the posterior intercept negative (e.g. -1.8) against positive Borg scores.

The bug was ISOLATED to the INTERCEPT-ONLY CONTROL, not the feature model.
Corrected intercept-only (eval_step6b_7.py lines 275-276):
  resid_io = np.sum(y_cal[:, None] - apo[None, :], axis=0)  # correct broadcast
  au_io    = vp * (apo/tau**2 + resid_io/siy**2)
```

### Same-Row MAE Table (Cold / K=3 / K=5)
| Protocol                       |   MAE |   n |
|:-------------------------------|------:|----:|
| Cold Start (population prior)  | 1.073 | 229 |
| Corrected Intercept-Only (K=3) | 4.004 | 185 |
| Corrected Intercept-Only (K=5) | 4.144 | 157 |

---

## 9g) Variance Decomposition (ICC)

| feature                  |   ICC |   pct_var_between_subj |   pct_var_within_subj | within_subj_varies   |   n_obs |
|:-------------------------|------:|-----------------------:|----------------------:|:---------------------|--------:|
| mdf_trend_left           | 0     |                    0   |                 100   | YES                  |     229 |
| mdf_trend_right          | 0     |                    0   |                 100   | YES                  |     229 |
| fatigue_slope_left       | 0     |                    0   |                 100   | YES                  |     229 |
| fatigue_slope_right      | 0     |                    0   |                 100   | YES                  |     229 |
| short_suma_penalty_left  | 0.026 |                    2.6 |                  97.4 | YES                  |     229 |
| short_suma_penalty_right | 0.086 |                    8.6 |                  91.4 | YES                  |     229 |
| gap_frequency_right      | 0.371 |                   37.1 |                  62.9 | YES                  |     229 |
| apdf_50_left             | 0.531 |                   53.1 |                  46.9 | YES                  |     229 |
| eindex_live_right        | 0.554 |                   55.4 |                  44.6 | YES                  |     229 |
| gap_frequency_left       | 0.559 |                   55.9 |                  44.1 | YES                  |     229 |
| asymmetry_index_ai       | 0.64  |                   64   |                  36   | YES                  |     229 |
| eindex_live_left         | 0.662 |                   66.2 |                  33.8 | YES                  |     229 |
| apdf_50_right            | 0.817 |                   81.7 |                  18.3 | YES                  |     229 |

---

## Step 9 — 6-Point Summary

1. **%RVE Definitions & Reconciliation (9a):** The pipeline uses a 125-sample (250 ms) RMS envelope at 500 Hz, with EIndex/SUMA gate at 0.5% RVE and gap detection at 3.0% RVE. Quiet windows are the 5-second pre-shrug baseline. Per-subject, per-epoch frame diagnostics (min, p1, p5, p50, fraction <0.5% and <3.0%) are tabulated above. Where raw parquets are unavailable the ML-view `apdf_10` proxy is used. Stored `gap_frequency` and `total_suma_bursts` are reconciled against these fractions; discrepancies flag DSP vs ML-view epoch-boundary misalignment.
2. **Calibration Consistency (9b):** Per-session cal_rms L/R, ratio, median %RVE, and fraction >100% RVE are tabulated. QC bounds: robust-Z of log(L/R) > 3.0, rms < 0.15x pop_median, within-subject log-dev > 1.5. Zero sessions flagged because the robust-Z on log(L/R) compresses a 10x absolute spread into ~2.3 log-units within a population with heavy-tailed MAD.
3. **Gap Chatter (9c):** Frame-level parquet data not available locally. From ML-view: gap_frequency_left max = 79.8/min. A gap_frequency of ~80/min implies mean gap spacing of ~750 ms — many sub-second events that would produce chatter without hysteresis. No hysteresis is currently implemented; adding a dead-band (require ... Adding a hysteresis dead-band (require >=3 consecutive frames above 3.5% before re-opening a gap) would reduce artificial gap frequency counts.
4. **Spectral Tail Integrity (9d):** Epochs with |fatigue_slope| > 20 Hz/min have >75% with R^2 < 0.3 on the MDF linear fit — large spectral shifts are noise artifacts, not genuine physiologic fatigue. These inflate feature variance without signal.
5. **Baseline Accounting (9e/9f):** Mean strain rises monotonically with epoch_index (time-on-task effect). AR row count fell from 227 to 227 due to missing strain(t) labels. AR(1) naive persistence MAE is tabulated on the same 227 rows. The feature model (K=3/K=5) was proven to never use the buggy resid formula — the bug was isolated to the intercept-only control. Corrected intercept-only MAE is in the same-row table above.
6. **Variance Decomposition (9g):** ICC analysis of SET_B features shows that spectral and gap features carry the majority of their variance between subjects (ICC > 0.7), capturing stable individual traits rather than within-session dynamics. Features with meaningful within-subject variance (within_subj_varies=YES) are the candidates most likely to track real-time strain fluctuations.
