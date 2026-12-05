import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import numpy as np
import pandas as pd

import scripts.experiment1_autoregressive_emg as exp

print("len(df_pairs):", len(exp.df_pairs))
print("y_true == y_next?", np.all(exp.y_true == exp.df_pairs["y_next"].values))
print("y_curr == y_current?", np.all(exp.y_curr == exp.df_pairs["y_current"].values))

pred_pers = exp.preds_by_model["1. Persistence (Baseline)"]
print("pred_pers == y_curr?", np.all(pred_pers == exp.y_curr))

diff = np.abs(exp.y_true - pred_pers)
print("np.mean(diff):", np.mean(diff))

y_delta_true = exp.y_delta_true
print("np.abs(y_delta_true) == diff?", np.all(np.abs(y_delta_true) == diff))

changed_mask = (y_delta_true != 0)
unchanged_mask = (y_delta_true == 0)

print("changed_mask.sum():", changed_mask.sum())
print("unchanged_mask.sum():", unchanged_mask.sum())
print("diff on unchanged:", diff[unchanged_mask][:10], "max:", np.max(diff[unchanged_mask]))
print("diff on changed:", np.mean(diff[changed_mask]))

print("Weighted sum:", (unchanged_mask.sum() * np.mean(diff[unchanged_mask]) + changed_mask.sum() * np.mean(diff[changed_mask])) / len(diff))
