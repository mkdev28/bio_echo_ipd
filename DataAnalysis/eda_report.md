# TensionBudget / BioEcho — Automated Supabase EDA Report

## Phase 1: Data Audit & Preprocessing Summary
- **Raw Supabase rows:** `user_profiles`=29, `sessions`=68, `epoch_features`=399
- **Removed test/null-user epochs:** 28
- **Clean analytical dataset:** 371 epochs across 40 sessions and 24 subjects
- **Labeled strain epochs (`strain_reported == 1`):** 361 (97.3%)
- **Valid consecutive `t -> t+5 min` pairs:** 319
- **MDF valid (active muscle) rate:** Left=100.0%, Right=100.0%
- **Phase 12 buffer integrity (`n_windows >= 300`):** Left=85.2%, Right=85.2%
- **Processing versions:** {'phase11_edge_padding': 371}

### Epochs per Subject
| user_name | sessions | total_epochs | labeled_epochs | max_minutes |
| --- | --- | --- | --- | --- |
| Aaditya | 1 | 15 | 15 | 70.13 |
| Anant Charla | 3 | 21 | 20 | 84.4 |
| Aryan Morya | 1 | 8 | 8 | 35.56 |
| Danish Jain | 2 | 15 | 15 | 70.75 |
| Dhruv | 2 | 13 | 13 | 50.85 |
| Dipesh | 3 | 28 | 28 | 65.18 |
| Geeta Srivastava | 2 | 14 | 14 | 60.23 |
| Laksh | 1 | 17 | 14 | 80.85 |
| Lavish | 1 | 1 | 1 | 3.68 |
| Lavish Jain | 2 | 35 | 35 | 90.97 |
| Mohit | 3 | 33 | 32 | 76.87 |
| Namita Pulgam | 1 | 13 | 13 | 60.28 |
| Pratik | 2 | 31 | 31 | 145.25 |
| Punya Mehta | 1 | 16 | 16 | 75.58 |
| Raj | 1 | 10 | 10 | 47.25 |
| Rajeev | 2 | 15 | 15 | 60.38 |
| Vatsal | 1 | 15 | 15 | 70.26 |
| Yash Poladia | 2 | 17 | 16 | 73.76 |
| cloud_smoke_desktop_subject | 1 | 1 | 0 | 5.0 |
| cloud_smoke_web_subject | 1 | 1 | 0 | 5.0 |
| heeth | 1 | 17 | 17 | 80.17 |
| moko | 3 | 12 | 11 | 30.75 |
| nilesh sir | 1 | 6 | 6 | 27.79 |
| priyansh | 2 | 17 | 16 | 61.38 |

## Phase 2: Subject-Level Demographic Distributions
| Variable | N_subjects | Mean | SD | Median | IQR | Min | Max |
| --- | --- | --- | --- | --- | --- | --- | --- |
| age_years | 22 | 26.11 | 13.81 | 20.48 | 1.52 | 17.15 | 72.15 |
| height_cm | 22 | 172.95 | 6.45 | 173.0 | 4.5 | 157.8 | 187.0 |
| weight_kg | 22 | 66.64 | 10.11 | 65.0 | 11.0 | 51.0 | 90.0 |
| bmi | 22 | 22.25 | 2.84 | 22.44 | 4.43 | 17.79 | 27.18 |

- Subject sex distribution: M=20, F=2, Unknown=2
- Mean CR-10 by sex (F median=3.66 vs M median=2.75): Mann-Whitney U=29.0, p=0.3315
- Subject-level Spearman(age_years, mean_strain): rho=+0.063, p=0.7797 (n=22)
- Subject-level Spearman(age_years, mean_composite): rho=+0.144, p=0.5226 (n=22)
- Subject-level Spearman(age_years, cal_rms_left): rho=-0.434, p=0.0435 (n=22)
- Subject-level Spearman(height_cm, mean_strain): rho=-0.306, p=0.1659 (n=22)
- Subject-level Spearman(height_cm, mean_composite): rho=-0.062, p=0.7836 (n=22)
- Subject-level Spearman(height_cm, cal_rms_left): rho=+0.302, p=0.1719 (n=22)
- Subject-level Spearman(weight_kg, mean_strain): rho=-0.254, p=0.2537 (n=22)
- Subject-level Spearman(weight_kg, mean_composite): rho=+0.036, p=0.8746 (n=22)
- Subject-level Spearman(weight_kg, cal_rms_left): rho=-0.231, p=0.3001 (n=22)
- Subject-level Spearman(bmi, mean_strain): rho=-0.172, p=0.4442 (n=22)
- Subject-level Spearman(bmi, mean_composite): rho=+0.112, p=0.6199 (n=22)
- Subject-level Spearman(bmi, cal_rms_left): rho=-0.452, p=0.0348 (n=22)

## Phase 3: Minute-Wise Temporal Distributions
| minute_bin | n_epochs | n_labeled | strain_mean | strain_median | composite_mean | composite_iqr | eindex_cum_left | eindex_cum_right | mdf_left_mean | mdf_right_mean |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0 | 4 | 4 | 1.25 | 0.0 | 2.01 | 0.16 | 2.46 | 2.23 | 46.56 | 49.51 |
| 5 | 35 | 32 | 2.09 | 1.5 | 1.76 | 0.48 | 12.08 | 14.72 | 48.81 | 50.66 |
| 10 | 28 | 28 | 2.39 | 2.0 | 1.73 | 0.53 | 16.23 | 19.57 | 44.06 | 46.05 |
| 15 | 30 | 26 | 2.23 | 2.5 | 1.7 | 0.64 | 17.15 | 20.4 | 42.75 | 46.95 |
| 20 | 27 | 25 | 2.52 | 3.0 | 1.8 | 0.52 | 17.57 | 20.86 | 46.19 | 46.14 |
| 25 | 24 | 24 | 2.75 | 3.0 | 1.76 | 0.53 | 16.44 | 19.06 | 45.97 | 44.99 |
| 30 | 29 | 28 | 3.07 | 3.0 | 1.69 | 0.52 | 24.03 | 27.63 | 42.86 | 45.89 |
| 35 | 20 | 20 | 2.85 | 3.0 | 1.73 | 0.62 | 26.28 | 30.72 | 42.13 | 44.44 |
| 40 | 23 | 23 | 2.91 | 3.0 | 1.77 | 0.51 | 25.86 | 29.86 | 44.35 | 43.86 |
| 45 | 21 | 21 | 3.05 | 3.0 | 1.79 | 0.37 | 32.6 | 38.25 | 46.18 | 45.21 |
| 50 | 24 | 24 | 3.17 | 3.0 | 1.76 | 0.53 | 29.39 | 33.46 | 45.33 | 45.27 |
| 55 | 15 | 15 | 2.8 | 3.0 | 1.74 | 0.83 | 21.61 | 23.75 | 44.64 | 45.29 |
| 60 | 24 | 24 | 3.21 | 3.0 | 1.87 | 0.59 | 27.34 | 30.9 | 44.41 | 45.74 |
| 65 | 12 | 12 | 3.25 | 3.0 | 1.8 | 0.33 | 27.08 | 32.83 | 47.83 | 43.51 |
| 70 | 14 | 14 | 3.07 | 3.0 | 1.6 | 0.51 | 28.06 | 31.8 | 41.92 | 42.58 |
| 75 | 11 | 11 | 3.82 | 3.0 | 1.6 | 0.58 | 30.75 | 34.41 | 40.59 | 41.54 |
| 80 | 10 | 10 | 4.3 | 4.0 | 1.87 | 0.3 | 38.72 | 46.11 | 90.6 | 82.12 |
| 85 | 3 | 3 | 4.0 | 4.0 | 1.8 | 0.35 | 28.57 | 26.95 | 115.54 | 89.91 |
| 90 | 5 | 5 | 3.6 | 3.0 | 1.79 | 0.13 | 24.49 | 29.05 | 49.49 | 48.73 |
| 95 | 1 | 1 | 3.0 | 3.0 | 2.0 | 0.0 | 22.94 | 33.48 | 40.18 | 48.93 |
| 100 | 1 | 1 | 3.0 | 3.0 | 2.0 | 0.0 | 24.14 | 35.48 | 40.11 | 48.41 |
| 105 | 1 | 1 | 3.0 | 3.0 | 1.61 | 0.0 | 25.37 | 37.09 | 43.56 | 47.27 |
| 110 | 1 | 1 | 3.0 | 3.0 | 1.74 | 0.0 | 26.61 | 38.83 | 40.6 | 46.86 |
| 115 | 1 | 1 | 3.0 | 3.0 | 1.92 | 0.0 | 27.89 | 40.75 | 41.71 | 48.99 |
| 120 | 1 | 1 | 3.0 | 3.0 | 2.0 | 0.0 | 29.17 | 42.75 | 41.8 | 48.26 |
| 125 | 1 | 1 | 3.0 | 3.0 | 1.99 | 0.0 | 30.44 | 44.74 | 41.85 | 49.26 |
| 130 | 1 | 1 | 3.0 | 3.0 | 1.78 | 0.0 | 31.89 | 46.51 | 43.33 | 48.81 |
| 135 | 1 | 1 | 3.0 | 3.0 | 1.54 | 0.0 | 33.18 | 48.06 | 41.27 | 49.08 |
| 140 | 1 | 1 | 4.0 | 4.0 | 1.95 | 0.0 | 34.35 | 50.01 | 40.35 | 49.2 |
| 145 | 2 | 2 | 4.5 | 4.5 | 1.44 | 0.1 | 36.4 | 52.16 | 40.59 | 45.91 |

### 5-Minute Strain Change (`delta_strain`)
- Total consecutive labeled pairs: 319
- Zero change (`delta == 0`): 57.4%
- Strain increased (`delta > 0`): 26.0%
- Strain decreased (`delta < 0`): 16.6%
- Mean ± SD delta: +0.147 ± 0.876

## Phase 4: Correlations, Bilateral Symmetry & Multicollinearity (VIF)
### Top Correlations with Current & Future (+5 min) Strain
| feature | pooled_rho_current | pooled_p_current | within_rho_current | within_p_current | pooled_rho_future5m | within_rho_future5m |
| --- | --- | --- | --- | --- | --- | --- |
| eindex_cumulative_right | 0.502 | 0.0 | 0.533 | 0.0 | 0.476 | 0.478 |
| eindex_cumulative_left | 0.514 | 0.0 | 0.522 | 0.0 | 0.489 | 0.463 |
| elapsed_minutes | 0.334 | 0.0 | 0.511 | 0.0 | 0.295 | 0.462 |
| mdf_hz_left | 0.034 | 0.515 | 0.191 | 0.0 | 0.02 | 0.194 |
| mnf_hz_left | 0.046 | 0.388 | 0.179 | 0.001 | 0.071 | 0.172 |
| total_suma_bursts_left | -0.039 | 0.466 | -0.178 | 0.001 | 0.028 | -0.068 |
| apdf_50_left | -0.039 | 0.456 | 0.173 | 0.001 | -0.079 | 0.053 |
| apdf_10_left | -0.01 | 0.855 | 0.172 | 0.001 | -0.049 | 0.105 |
| apdf_50_right | -0.026 | 0.617 | 0.171 | 0.001 | -0.039 | 0.157 |
| total_suma_bursts_right | -0.174 | 0.001 | -0.161 | 0.002 | -0.046 | -0.083 |
| composite_score | -0.003 | 0.955 | 0.141 | 0.007 | -0.02 | 0.148 |
| apdf_10_right | -0.008 | 0.88 | 0.14 | 0.008 | -0.019 | 0.107 |
| eindex_live_right | 0.017 | 0.752 | 0.135 | 0.01 | -0.008 | 0.156 |
| apdf_90_right | -0.044 | 0.401 | 0.12 | 0.023 | -0.064 | 0.146 |
| eindex_live_left | -0.048 | 0.364 | 0.099 | 0.059 | -0.045 | 0.073 |
| mdf_hz_right | 0.017 | 0.75 | 0.074 | 0.163 | 0.0 | 0.152 |
| gap_frequency_right | -0.042 | 0.427 | -0.072 | 0.171 | -0.014 | -0.147 |
| mnf_hz_right | 0.024 | 0.648 | 0.06 | 0.255 | 0.017 | 0.138 |
| gap_frequency_left | 0.002 | 0.968 | -0.059 | 0.26 | 0.029 | -0.088 |
| fatigue_slope_right | -0.04 | 0.457 | 0.057 | 0.287 | 0.023 | 0.104 |
| calibration_rms_left | -0.237 | 0.0 | -0.054 | 0.305 | -0.22 | -0.027 |
| short_suma_penalty_right | -0.063 | 0.231 | -0.048 | 0.364 | -0.127 | -0.108 |
| short_suma_penalty_left | 0.069 | 0.191 | -0.041 | 0.432 | 0.03 | -0.065 |
| fatigue_slope_left | -0.021 | 0.698 | -0.04 | 0.455 | 0.02 | 0.03 |
| calibration_rms_right | -0.163 | 0.002 | -0.032 | 0.548 | -0.115 | -0.025 |
| asymmetry_index_ai | -0.035 | 0.513 | -0.008 | 0.873 | -0.04 | 0.092 |
| apdf_90_left | -0.013 | 0.81 | 0.003 | 0.955 | -0.017 | -0.042 |

### Bilateral Symmetry (Left vs Right Spearman ρ)
| metric | n | spearman_rho | p_value |
| --- | --- | --- | --- |
| eindex_live | 371 | 0.635 | 0.0 |
| eindex_cumulative | 371 | 0.985 | 0.0 |
| apdf_10 | 371 | 0.655 | 0.0 |
| apdf_50 | 371 | 0.584 | 0.0 |
| apdf_90 | 371 | 0.582 | 0.0 |
| gap_frequency | 371 | 0.449 | 0.0 |
| short_suma_penalty | 371 | 0.596 | 0.0 |
| total_suma_bursts | 371 | 0.265 | 0.0 |
| mdf_hz | 371 | 0.512 | 0.0 |
| mnf_hz | 371 | 0.329 | 0.0 |
| fatigue_slope | 363 | 0.177 | 0.001 |

### Multicollinearity (Variance Inflation Factor)
| feature | VIF |
| --- | --- |
| apdf_50_left | 199.45 |
| apdf_10_left | 167.72 |
| eindex_cumulative_right | 147.95 |
| eindex_cumulative_left | 147.85 |
| apdf_50_right | 109.04 |
| apdf_10_right | 78.84 |
| mdf_hz_left | 25.54 |
| apdf_90_left | 21.07 |
| mdf_hz_right | 15.84 |
| mnf_hz_left | 14.1 |
| mnf_hz_right | 12.5 |
| eindex_live_right | 6.59 |
| eindex_live_left | 6.07 |
| composite_score | 5.59 |
| total_suma_bursts_left | 5.4 |
| short_suma_penalty_right | 5.36 |
| total_suma_bursts_right | 5.29 |
| short_suma_penalty_left | 4.84 |
| apdf_90_right | 4.8 |
| asymmetry_index_ai | 4.23 |
| gap_frequency_left | 2.73 |
| gap_frequency_right | 2.55 |
| calibration_rms_right | 1.93 |
| calibration_rms_left | 1.89 |
| elapsed_minutes | 1.37 |
| fatigue_slope_left | 1.22 |
| fatigue_slope_right | 1.14 |

## Generated Plots
All 8 plots are saved in `DataAnalysis/plots/`.