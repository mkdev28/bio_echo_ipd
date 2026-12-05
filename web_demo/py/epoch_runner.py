"""
epoch_runner.py — Headless TensionBudget pipeline runner for Pyodide & native Python.

Replicates the exact epoch-assembly path from chordspy/tensionbudget_app.py
(_log_current_epoch + update_loop + local_logger.log_epoch) using unmodified
chordspy.tensionbudget modules.
"""

from datetime import datetime, timezone
import math
import numpy as np
from scipy.signal import butter, filtfilt

import demo_config
from chordspy.tensionbudget.config import TBConfig
from chordspy.tensionbudget.preprocessing import (
    StreamingChannelProcessor,
    detect_mains_interference,
)
from chordspy.tensionbudget.calibration import compute_reference_rms
from chordspy.tensionbudget.analytics import analyze_channel
from chordspy.tensionbudget.scoring import (
    EIndexAccumulator,
    score_bilateral_window,
    map_composite_to_display_scale,
)
from chordspy.tensionbudget.spectral import analyze_bilateral_spectral_fatigue
from chordspy.tensionbudget.local_logger import CSV_HEADER


def calculate_moving_rms(signal_arr, window_size):
    """
    Verbatim copy of TensionBudgetApp.calculate_moving_rms (Phase 11 edge padding).
    Copied unchanged from chordspy/tensionbudget_app.py lines 837-842.
    """
    if len(signal_arr) < window_size or window_size <= 0:
        return np.abs(signal_arr)
    kernel = np.ones(window_size) / window_size
    rms = np.sqrt(np.convolve(signal_arr**2, kernel, mode='valid'))
    return np.pad(rms, (len(signal_arr) - len(rms), 0), 'edge')


class _NotchOverrideConfig:
    """Thin proxy over TBConfig when FORCE_LIVE_NOTCH overrides NOTCH_ENABLED."""

    def __init__(self, base_cfg, notch_enabled):
        self._base = base_cfg
        self.NOTCH_ENABLED = notch_enabled

    def __getattr__(self, name):
        return getattr(self._base, name)


class EpochRunner:
    """
    Headless bilateral sEMG processor producing live dashboard snapshots and
    exact 38-column epoch_features rows.
    """

    def __init__(
        self,
        fs=None,
        epoch_duration_s=None,
        ref_rms_left=1.0,
        ref_rms_right=1.0,
        force_live_notch=None,
        config=None,
    ):
        self.base_cfg = config or TBConfig
        self.fs = int(fs or demo_config.SAMPLE_RATE_HZ or self.base_cfg.TARGET_SAMPLING_RATE)
        self.epoch_duration_s = float(
            epoch_duration_s
            if epoch_duration_s is not None
            else (
                demo_config.DEMO_EPOCH_DURATION_S
                if demo_config.DEMO_MODE
                else demo_config.PROD_EPOCH_DURATION_S
            )
        )
        self.epoch_target_samples = int(round(self.fs * self.epoch_duration_s))

        self.force_live_notch = (
            demo_config.FORCE_LIVE_NOTCH if force_live_notch is None else bool(force_live_notch)
        )
        # Amendment A1: replicate desktop live StreamingChannelProcessor behaviour by default
        # (TBConfig.NOTCH_ENABLED == "auto" leaves notch_sos = None in StreamingChannelProcessor).
        self.cfg = (
            _NotchOverrideConfig(self.base_cfg, True)
            if self.force_live_notch
            else self.base_cfg
        )

        self.rms_window_size = int(self.cfg.RMS_WINDOW_MS * self.fs / 1000)
        self.step_samples = max(1, int(self.cfg.RMS_STEP_MS * self.fs / 1000))

        # Live display filter (matches tensionbudget_app.py 10s visual window)
        nyq = 0.5 * self.fs
        self._b_band, self._a_band = butter(
            self.cfg.BANDPASS_ORDER,
            [self.cfg.BANDPASS_LOW_HZ / nyq, self.cfg.BANDPASS_HIGH_HZ / nyq],
            btype="bandpass",
        )

        self.ref_rms_left = float(ref_rms_left) if ref_rms_left and ref_rms_left > 0 else 1.0
        self.ref_rms_right = float(ref_rms_right) if ref_rms_right and ref_rms_right > 0 else 1.0

        self.reset_session()

    def reset_session(self):
        """Reset all streaming, accumulator, and epoch buffers for a new session."""
        self.stream_proc_l = StreamingChannelProcessor(fs=self.fs, config=self.cfg)
        self.stream_proc_r = StreamingChannelProcessor(fs=self.fs, config=self.cfg)
        self.accumulator_l = EIndexAccumulator(config=self.cfg)
        self.accumulator_r = EIndexAccumulator(config=self.cfg)

        self.epoch_filt_l = []
        self.epoch_filt_r = []

        self._live_buf_max = int(self.fs * demo_config.LIVE_BUFFER_S)
        self._live_raw_l = []
        self._live_raw_r = []

        self.session_sample_count = 0
        self.last_logged_window = 0
        self.current_epoch_incomplete = False
        self.incomplete_epochs = []
        self.completed_epochs = []

        self.mains_interference_detected = {"left": None, "right": None}
        self._mains_checked = False

        self.last_score_res = None
        self.last_res_l = None
        self.last_res_r = None
        self.last_spec_res = None
        self.last_sub_norm_l = None
        self.last_sub_norm_r = None

    def reset_filter_state(self, mark_epoch_incomplete=True):
        """Reset causal streaming filter state after a long gap (> 50 samples)."""
        self.stream_proc_l = StreamingChannelProcessor(fs=self.fs, config=self.cfg)
        self.stream_proc_r = StreamingChannelProcessor(fs=self.fs, config=self.cfg)
        if mark_epoch_incomplete:
            self.current_epoch_incomplete = True

    def calibrate_bilateral(self, raw_left, raw_right):
        """
        Simultaneous 5s bilateral shrug calibration (Amendment A3), keeping middle 3s
        via calibration.compute_reference_rms(). Also logs mains-interference check
        into metadata without altering default live notch behaviour (Amendment A1).
        """
        arr_l = np.asarray(raw_left, dtype=np.float64)
        arr_r = np.asarray(raw_right, dtype=np.float64)
        if arr_l.size == 0 or arr_r.size == 0:
            raise ValueError("Calibration arrays must be non-empty.")

        ref_l = float(compute_reference_rms(arr_l, fs=self.fs, config=self.base_cfg))
        ref_r = float(compute_reference_rms(arr_r, fs=self.fs, config=self.base_cfg))

        if not np.isnan(ref_l) and ref_l > 0:
            self.ref_rms_left = ref_l
        if not np.isnan(ref_r) and ref_r > 0:
            self.ref_rms_right = ref_r

        mains_l = bool(detect_mains_interference(arr_l, fs=self.fs, freq_hz=self.base_cfg.NOTCH_FREQ_HZ))
        mains_r = bool(detect_mains_interference(arr_r, fs=self.fs, freq_hz=self.base_cfg.NOTCH_FREQ_HZ))
        self.mains_interference_detected = {"left": mains_l, "right": mains_r}
        self._mains_checked = True

        return {
            "left_rms_reference": self.ref_rms_left,
            "right_rms_reference": self.ref_rms_right,
            "mains_interference_detected": dict(self.mains_interference_detected),
            "notch_active_in_live": self.stream_proc_l.notch_sos is not None,
        }

    def set_calibration_references(self, ref_left, ref_right):
        """Directly set calibration reference RMS values (e.g. for replay/parity)."""
        if ref_left is not None and float(ref_left) > 0:
            self.ref_rms_left = float(ref_left)
        if ref_right is not None and float(ref_right) > 0:
            self.ref_rms_right = float(ref_right)

    def _check_mains_once(self):
        if self._mains_checked or len(self._live_raw_l) < self.fs * 2:
            return
        arr_l = np.asarray(self._live_raw_l, dtype=np.float64)
        arr_r = np.asarray(self._live_raw_r, dtype=np.float64)
        self.mains_interference_detected = {
            "left": bool(detect_mains_interference(arr_l, fs=self.fs, freq_hz=self.base_cfg.NOTCH_FREQ_HZ)),
            "right": bool(detect_mains_interference(arr_r, fs=self.fs, freq_hz=self.base_cfg.NOTCH_FREQ_HZ)),
        }
        self._mains_checked = True

    def process_chunk(
        self,
        left_samples,
        right_samples,
        compute_live_snapshot=True,
        timestamp_iso=None,
    ):
        """
        Feed one chunk of raw 500 Hz samples (two independent channels).
        Splits cleanly across epoch boundaries so each completed epoch contains
        exact epoch_target_samples, returning any completed 38-column epoch rows
        and optional live dashboard metrics.
        """
        arr_l = np.asarray(left_samples, dtype=np.float64)
        arr_r = np.asarray(right_samples, dtype=np.float64)
        n = min(len(arr_l), len(arr_r))
        if n == 0:
            return {"completed_epochs": [], "live_metrics": None, "filtered_left": [], "filtered_right": []}

        arr_l = arr_l[:n]
        arr_r = arr_r[:n]

        completed_now = []
        all_filt_l = []
        all_filt_r = []

        offset = 0
        while offset < n:
            samples_into_epoch = self.session_sample_count % self.epoch_target_samples
            space_in_epoch = self.epoch_target_samples - samples_into_epoch
            take = min(n - offset, space_in_epoch)

            sub_l = arr_l[offset:offset + take]
            sub_r = arr_r[offset:offset + take]

            out_l = self.stream_proc_l.process_chunk(sub_l)
            out_r = self.stream_proc_r.process_chunk(sub_r)

            f_l = out_l.get("filtered", np.array([]))
            f_r = out_r.get("filtered", np.array([]))
            if len(f_l) > 0:
                self.epoch_filt_l.extend(f_l.tolist())
                all_filt_l.extend(f_l.tolist())
            if len(f_r) > 0:
                self.epoch_filt_r.extend(f_r.tolist())
                all_filt_r.extend(f_r.tolist())

            if len(self.epoch_filt_l) > self.epoch_target_samples:
                del self.epoch_filt_l[:-self.epoch_target_samples]
            if len(self.epoch_filt_r) > self.epoch_target_samples:
                del self.epoch_filt_r[:-self.epoch_target_samples]

            self._live_raw_l.extend(sub_l.tolist())
            self._live_raw_r.extend(sub_r.tolist())
            if len(self._live_raw_l) > self._live_buf_max:
                del self._live_raw_l[:-self._live_buf_max]
            if len(self._live_raw_r) > self._live_buf_max:
                del self._live_raw_r[:-self._live_buf_max]

            self.session_sample_count += take
            offset += take

            epoch_idx = int(self.session_sample_count // self.epoch_target_samples)
            if epoch_idx > self.last_logged_window:
                self.last_logged_window = epoch_idx
                row = self._finalize_epoch_internal(
                    epoch_idx=epoch_idx,
                    is_final=False,
                    timestamp_iso=timestamp_iso,
                )
                completed_now.append(row)

        self._check_mains_once()
        live_metrics = self.compute_live_metrics() if compute_live_snapshot else None

        return {
            "completed_epochs": completed_now,
            "live_metrics": live_metrics,
            "filtered_left": all_filt_l,
            "filtered_right": all_filt_r,
            "session_sample_count": self.session_sample_count,
        }

    def compute_live_metrics(self):
        """
        Compute live dashboard snapshot on the rolling 10s buffer (matches
        tensionbudget_app.py update_loop step 4-5, without initial zero-padding).
        """
        n_buf = len(self._live_raw_l)
        if n_buf < max(30, self.rms_window_size):
            return None

        raw_l = np.asarray(self._live_raw_l, dtype=np.float64)
        raw_r = np.asarray(self._live_raw_r, dtype=np.float64)

        if n_buf > 18:
            filt_l = filtfilt(self._b_band, self._a_band, raw_l)
            filt_r = filtfilt(self._b_band, self._a_band, raw_r)
        else:
            filt_l = raw_l
            filt_r = raw_r

        rms_l = calculate_moving_rms(np.abs(filt_l), self.rms_window_size)
        rms_r = calculate_moving_rms(np.abs(filt_r), self.rms_window_size)

        norm_l = (rms_l / max(1e-6, self.ref_rms_left)) * 100.0
        norm_r = (rms_r / max(1e-6, self.ref_rms_right)) * 100.0

        sub_norm_l = norm_l[::self.step_samples]
        sub_norm_r = norm_r[::self.step_samples]

        res_l = analyze_channel(sub_norm_l, config=self.cfg, is_live_buffer=True)
        res_r = analyze_channel(sub_norm_r, config=self.cfg, is_live_buffer=True)

        score_res = score_bilateral_window(
            sub_norm_l,
            sub_norm_r,
            res_l.get("suma_bins", {}),
            res_r.get("suma_bins", {}),
            res_l.get("active_apdf", {}).get(50, np.nan),
            res_r.get("active_apdf", {}).get(50, np.nan),
            self.accumulator_l,
            self.accumulator_r,
            config=self.cfg,
        )
        spec_res = analyze_bilateral_spectral_fatigue(filt_l, filt_r, fs=self.fs, config=self.cfg)

        self.last_score_res = score_res
        self.last_res_l = res_l
        self.last_res_r = res_r
        self.last_spec_res = spec_res
        self.last_sub_norm_l = sub_norm_l
        self.last_sub_norm_r = sub_norm_r

        c_score = score_res.get("composite", {}).get("composite_score", 0.0)
        ai = score_res.get("asymmetry_index", None)
        buf_dur_min = max(demo_config.MIN_EPOCH_DUR_MIN_GUARD, (len(sub_norm_l) * self.cfg.RMS_STEP_MS / 1000.0) / 60.0)

        return {
            "composite_score_analytical": float(c_score),
            "composite_score_display": map_composite_to_display_scale(c_score),
            "score_left": float(score_res.get("score_left", 0.0)),
            "score_right": float(score_res.get("score_right", 0.0)),
            "eindex_live_left": float(score_res.get("eindex_live_left", 0.0)),
            "eindex_live_right": float(score_res.get("eindex_live_right", 0.0)),
            "short_suma_penalty_left": float(score_res.get("short_suma_penalty_left", 0.0)),
            "short_suma_penalty_right": float(score_res.get("short_suma_penalty_right", 0.0)),
            "asymmetry_index": None if (ai is None or (isinstance(ai, float) and np.isnan(ai))) else float(ai),
            "gaps_count_left": int(res_l.get("gaps_count", 0)),
            "gaps_count_right": int(res_r.get("gaps_count", 0)),
            "gaps_total_time_s_left": float(res_l.get("gaps_total_time_s", 0.0)),
            "gaps_total_time_s_right": float(res_r.get("gaps_total_time_s", 0.0)),
            "gap_frequency_left": float(res_l.get("gaps_count", 0) / buf_dur_min),
            "gap_frequency_right": float(res_r.get("gaps_count", 0) / buf_dur_min),
            "rve_pct_left": float(norm_l[-1]) if len(norm_l) else 0.0,
            "rve_pct_right": float(norm_r[-1]) if len(norm_r) else 0.0,
            "fatigue_slope_left": _clean_float(spec_res.get("left", {}).get("slope_hz_per_min")),
            "fatigue_slope_right": _clean_float(spec_res.get("right", {}).get("slope_hz_per_min")),
            "epoch_progress_pct": min(
                100.0,
                100.0 * (self.session_sample_count % self.epoch_target_samples) / max(1, self.epoch_target_samples),
            ),
            "elapsed_seconds": self.session_sample_count / float(self.fs),
        }

    def finalize_partial_epoch(self, timestamp_iso=None, subjective_strain_cr10=None):
        """Flush any trailing samples at session end as the final epoch row."""
        if not self.epoch_filt_l and not self.epoch_filt_r:
            return None
        elapsed_min = (self.session_sample_count / max(1, self.fs)) / 60.0
        epoch_dur_min = self.epoch_duration_s / 60.0
        if elapsed_min > (self.last_logged_window * epoch_dur_min) or self.last_logged_window == 0:
            epoch_idx = self.last_logged_window + 1
            self.last_logged_window = epoch_idx
        else:
            epoch_idx = self.last_logged_window
        return self._finalize_epoch_internal(
            epoch_idx=epoch_idx,
            is_final=True,
            timestamp_iso=timestamp_iso,
            subjective_strain_cr10=subjective_strain_cr10,
        )

    def _finalize_epoch_internal(
        self,
        epoch_idx,
        is_final=False,
        timestamp_iso=None,
        subjective_strain_cr10=None,
    ):
        """
        Assemble one 38-column epoch row following tensionbudget_app._log_current_epoch
        and local_logger.LocalSessionLogger.log_epoch.
        """
        elapsed_min = (self.session_sample_count / max(1, self.fs)) / 60.0

        if (
            len(self.epoch_filt_l) >= demo_config.MIN_SPECTRAL_SAMPLES
            and len(self.epoch_filt_r) >= demo_config.MIN_SPECTRAL_SAMPLES
        ):
            arr_l = np.asarray(self.epoch_filt_l, dtype=np.float64)
            arr_r = np.asarray(self.epoch_filt_r, dtype=np.float64)
            spec_res = analyze_bilateral_spectral_fatigue(arr_l, arr_r, fs=self.fs, config=self.cfg)

            rms_l = calculate_moving_rms(np.abs(arr_l), self.rms_window_size)
            rms_r = calculate_moving_rms(np.abs(arr_r), self.rms_window_size)
            norm_l = (rms_l / max(1e-6, self.ref_rms_left)) * 100.0
            norm_r = (rms_r / max(1e-6, self.ref_rms_right)) * 100.0

            sub_l = norm_l[::self.step_samples]
            sub_r = norm_r[::self.step_samples]

            res_l = analyze_channel(sub_l, config=self.cfg, is_live_buffer=False)
            res_r = analyze_channel(sub_r, config=self.cfg, is_live_buffer=False)
            score_res = score_bilateral_window(
                sub_l,
                sub_r,
                res_l.get("suma_bins", {}),
                res_r.get("suma_bins", {}),
                res_l.get("active_apdf", {}).get(50, np.nan),
                res_r.get("active_apdf", {}).get(50, np.nan),
                self.accumulator_l,
                self.accumulator_r,
                config=self.cfg,
            )
        else:
            spec_res = self.last_spec_res or {"left": {}, "right": {}}
            score_res = self.last_score_res or {"composite": {}}
            res_l = self.last_res_l or {}
            res_r = self.last_res_r or {}
            sub_l = self.last_sub_norm_l
            sub_r = self.last_sub_norm_r

        if sub_l is not None and sub_r is not None:
            self.accumulator_l.submit_completed_window(sub_l)
            self.accumulator_r.submit_completed_window(sub_r)

        epoch_dur_min = (
            (len(sub_l) * self.cfg.RMS_STEP_MS / 1000.0) / 60.0
            if (sub_l is not None and len(sub_l) > 0)
            else max(demo_config.MIN_EPOCH_DUR_MIN_GUARD, elapsed_min)
        )

        score_left_dict = {
            "eindex_live": score_res.get("eindex_live_left", 0.0),
            "eindex_cumulative": self.accumulator_l.eindex_session_cumulative,
            "short_suma_penalty": score_res.get("short_suma_penalty_left", 0.0),
            "suma_count": sum(res_l.get("suma_bins", {}).values()) if isinstance(res_l.get("suma_bins"), dict) else 0,
            "gap_frequency_per_min": res_l.get("gaps_count", 0) / max(demo_config.MIN_EPOCH_DUR_MIN_GUARD, epoch_dur_min),
            "apdf_10": res_l.get("active_apdf", {}).get(10, ""),
            "apdf_50": res_l.get("active_apdf", {}).get(50, ""),
            "apdf_90": res_l.get("active_apdf", {}).get(90, ""),
        }
        score_right_dict = {
            "eindex_live": score_res.get("eindex_live_right", 0.0),
            "eindex_cumulative": self.accumulator_r.eindex_session_cumulative,
            "short_suma_penalty": score_res.get("short_suma_penalty_right", 0.0),
            "suma_count": sum(res_r.get("suma_bins", {}).values()) if isinstance(res_r.get("suma_bins"), dict) else 0,
            "gap_frequency_per_min": res_r.get("gaps_count", 0) / max(demo_config.MIN_EPOCH_DUR_MIN_GUARD, epoch_dur_min),
            "apdf_10": res_r.get("active_apdf", {}).get(10, ""),
            "apdf_50": res_r.get("active_apdf", {}).get(50, ""),
            "apdf_90": res_r.get("active_apdf", {}).get(90, ""),
        }

        spec_l = spec_res.get("left", {})
        spec_r = spec_res.get("right", {})
        mdf_l = _get_spec_mean(spec_l, "mdf_hz")
        mnf_l = _get_spec_mean(spec_l, "mnf_hz")
        mdf_r = _get_spec_mean(spec_r, "mdf_hz")
        mnf_r = _get_spec_mean(spec_r, "mnf_hz")

        composite_val = score_res.get("composite", {}).get("composite_score", 0.0)
        ai = score_res.get("asymmetry_index", None)
        # Amendment 4: read asymmetry_penalty_applied from score_res, not hardcoded 0.5
        ai_penalty_applied = bool(score_res.get("composite", {}).get("asymmetry_penalty_applied", False))

        strain_valid = (
            subjective_strain_cr10 is not None
            and not (isinstance(subjective_strain_cr10, float) and (math.isnan(subjective_strain_cr10) or subjective_strain_cr10 < 0))
        )
        now_iso = timestamp_iso or datetime.now(timezone.utc).isoformat()

        row = {
            "epoch_index": int(epoch_idx),
            "timestamp": now_iso,
            "elapsed_minutes": round(elapsed_min, 2),
            "composite_score": round(float(composite_val), 4) if composite_val is not None and not math.isnan(composite_val) else "",
            "eindex_live_left": _clean_csv_val(score_left_dict, "eindex_live"),
            "eindex_live_right": _clean_csv_val(score_right_dict, "eindex_live"),
            "eindex_cumulative_left": _clean_csv_val(score_left_dict, "eindex_cumulative"),
            "eindex_cumulative_right": _clean_csv_val(score_right_dict, "eindex_cumulative"),
            "short_suma_penalty_left": _clean_csv_val(score_left_dict, "short_suma_penalty"),
            "short_suma_penalty_right": _clean_csv_val(score_right_dict, "short_suma_penalty"),
            "total_suma_bursts_left": _clean_csv_val(score_left_dict, "suma_count"),
            "total_suma_bursts_right": _clean_csv_val(score_right_dict, "suma_count"),
            "gap_frequency_left": _clean_csv_val(score_left_dict, "gap_frequency_per_min"),
            "gap_frequency_right": _clean_csv_val(score_right_dict, "gap_frequency_per_min"),
            "apdf_10_left": _clean_csv_val(score_left_dict, "apdf_10"),
            "apdf_50_left": _clean_csv_val(score_left_dict, "apdf_50"),
            "apdf_90_left": _clean_csv_val(score_left_dict, "apdf_90"),
            "apdf_10_right": _clean_csv_val(score_right_dict, "apdf_10"),
            "apdf_50_right": _clean_csv_val(score_right_dict, "apdf_50"),
            "apdf_90_right": _clean_csv_val(score_right_dict, "apdf_90"),
            "asymmetry_index_ai": round(float(ai), 4) if ai is not None and not math.isnan(ai) else "",
            "asymmetry_penalty_applied": 1 if ai_penalty_applied else 0,
            "mdf_hz_left": mdf_l,
            "mnf_hz_left": mnf_l,
            "fatigue_slope_left": _clean_csv_val(spec_l, "slope_hz_per_min"),
            "mdf_r_squared_left": _clean_csv_val(spec_l, "r_squared"),
            "n_windows_left": _clean_csv_val(spec_l, "n_windows"),
            "mdf_computed_left": 1 if mdf_l != "" else 0,
            "is_fatiguing_left": 1 if spec_l.get("is_fatiguing", False) else 0,
            "mdf_hz_right": mdf_r,
            "mnf_hz_right": mnf_r,
            "fatigue_slope_right": _clean_csv_val(spec_r, "slope_hz_per_min"),
            "mdf_r_squared_right": _clean_csv_val(spec_r, "r_squared"),
            "n_windows_right": _clean_csv_val(spec_r, "n_windows"),
            "mdf_computed_right": 1 if mdf_r != "" else 0,
            "is_fatiguing_right": 1 if spec_r.get("is_fatiguing", False) else 0,
            "strain_reported": 1 if strain_valid else 0,
            "subjective_strain_cr10": round(float(subjective_strain_cr10), 1) if strain_valid else "",
        }
        # Assert exact 38-column schema alignment
        assert list(row.keys()) == CSV_HEADER, "Row keys drifted from CSV_HEADER"

        incomplete = self.current_epoch_incomplete
        if incomplete:
            self.incomplete_epochs.append(int(epoch_idx))

        self.completed_epochs.append({
            "row": row,
            "incomplete": incomplete,
            "is_final": bool(is_final),
        })

        self.epoch_filt_l.clear()
        self.epoch_filt_r.clear()
        self.current_epoch_incomplete = False

        return {
            "row": row,
            "incomplete": incomplete,
            "is_final": bool(is_final),
        }

    def attach_strain_rating(self, epoch_idx, rating):
        """Update subjective Borg CR-10 rating on an already-logged epoch (non-blocking popup)."""
        for entry in self.completed_epochs:
            row = entry["row"]
            if row["epoch_index"] == int(epoch_idx):
                valid = rating is not None and not (isinstance(rating, float) and (math.isnan(rating) or rating < 0))
                row["strain_reported"] = 1 if valid else 0
                row["subjective_strain_cr10"] = round(float(rating), 1) if valid else ""
                return row
        return None

    def get_session_metadata(self):
        return {
            "demo_mode": demo_config.DEMO_MODE,
            "epoch_duration_s": self.epoch_duration_s,
            "sampling_rate_hz": self.fs,
            "calibration": {
                "left_rms_reference": self.ref_rms_left,
                "right_rms_reference": self.ref_rms_right,
            },
            "mains_interference_detected": dict(self.mains_interference_detected),
            "notch_active_in_live": self.stream_proc_l.notch_sos is not None,
            "incomplete_epochs": list(self.incomplete_epochs),
        }


def _clean_csv_val(d, key, default=""):
    v = d.get(key, default)
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return ""
    return v


def _get_spec_mean(d, key):
    series = d.get("spectral_series", {}).get(key, [])
    valid = [x for x in series if x is not None and not (isinstance(x, float) and math.isnan(x))]
    if valid:
        return round(float(sum(valid) / len(valid)), 4)
    return ""


def _clean_float(v):
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return None
    return float(v)
