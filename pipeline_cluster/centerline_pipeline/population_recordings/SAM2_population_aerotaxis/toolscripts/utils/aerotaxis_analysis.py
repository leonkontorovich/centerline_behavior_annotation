#!/usr/bin/env python3
"""
Reusable temporal-analysis helpers for the aerotaxis (global gas-shift) pipeline.

Operates on the tidy per-frame table produced by create_results_dict_server.py
(aerotaxis_results.{parquet,csv,pkl}) with columns:
    Condition, Recording, Crop_ID, Frame, Time_Seconds, O2_State,
    Forward_Velocity, Reversal_Active, Turn_Active, ... , Occluded
Occluded frames (SWC-flagged animal loss) are dropped on load by default.

Everything here is plain Pandas / Seaborn so it drops straight into a notebook,
a script, or an R hand-off (the summary tables are tidy CSVs).

Adapted from the reusable scaffolding of the old chemotaxis grouped notebook
(population aggregation + per-crop viewing), but reframed around temporal state
locked to global gas shifts instead of spatial gradients.

CLI:
    python aerotaxis_analysis.py aerotaxis_results.parquet --outdir analysis
produces per-state summary + gas-transition-triggered averages as CSV + PNG.
"""

import argparse
import os
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd

# Reuse the provenance parsing (Condition/Genotype/Recording/Plate + `_new`
# stripping) from the table builder so both agree on how folders map to columns.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    from create_results_dict_server import _strip_new, parse_recording_name, DEFAULT_NAME_RE
    _NAME_RE = re.compile(DEFAULT_NAME_RE)
except Exception:  # pragma: no cover - fallback if run in isolation
    _NAME_RE = None

    def _strip_new(name):
        return name[:-4] if name.endswith("_new") else name

    def parse_recording_name(recording, name_re):
        return recording, ""

# continuous per-frame features suitable for transition-triggered averaging
FEATURES = ["Forward_Velocity", "Reversal_Active", "Turn_Active", "Bend_Frequency", "Bend_Amplitude"]
GROUP_KEYS = ["Condition", "Recording", "Crop_ID"]

# IMPORTANT -- what a Crop_ID actually is (drives the replication unit below).
# A `Crop_ID` (SWC `<recording>_track_N`) is ONE continuous trajectory fragment,
# NOT a guaranteed-unique animal. SWC tracks by greedy nearest-centroid proximity
# (gate ~max_dist=5 px) with NO re-identification: short occlusions are bridged
# within a track (the `Occluded` frames), but once a worm is lost long enough for
# its track to end -- or two blobs merge, or it leaves/re-enters the gate -- the
# re-detection gets a BRAND-NEW track id. So one physical worm can appear as
# several crops, and two worms that swap within the gate can swap ids. Therefore:
#   * `n_crops` counts track fragments, not animals (it over-counts worms);
#   * crop-weighting (per_state_summary crop_level=True) removes the frame-level
#     pseudoreplication that lets a long recording dominate, but it is per-FRAGMENT,
#     not strictly per-animal;
#   * the only fragmentation-robust replication unit is the RECORDING (plate) --
#     which is exactly what compare_conditions_per_state uses for inference.
# Report crop/fragment counts descriptively; do formal condition tests at the
# Recording level.

# The extractor now embeds the TRUE per-recording frame rate as an `fps` column.
# Analysis reads it from the data; the scalar `fps=` arguments below are only a
# FALLBACK for legacy tables that predate the column. DEFAULT_FPS is that legacy
# assumption -- using it silently miscalibrates any recording that was not 10 fps,
# so `_resolve_fps` warns loudly whenever the column is missing.
FPS_COL = "fps"
DEFAULT_FPS = 10.0


def _resolve_fps(df, fps_fallback=DEFAULT_FPS, verbose=True):
    """Single frame rate for the whole table, preferring the per-recording `fps`
    column the extractor writes over the caller-supplied fallback.

    Used where one shared rate is needed (the transition-triggered-average time
    grid). Per-crop computations use each crop's own fps via `_crop_fps` instead.
    Returns (fps, source) with source in {"data", "fallback"} and warns if the
    column is absent (legacy 10-fps assumption) or carries multiple rates.
    """
    if FPS_COL in df.columns:
        vals = pd.to_numeric(df[FPS_COL], errors="coerce").dropna().to_numpy()
        vals = np.unique(vals[vals > 0])
        if len(vals) == 1:
            return float(vals[0]), "data"
        if len(vals) > 1:
            if verbose:
                print(f"[fps] WARNING: multiple frame rates in one table "
                      f"({[round(float(v), 3) for v in vals]}); per-crop stats use "
                      f"each crop's fps, but transition-triggered averages assume a "
                      f"single grid -> using the median {float(np.median(vals)):.3f} fps.",
                      file=sys.stderr)
            return float(np.median(vals)), "data"
    if verbose:
        print(f"[fps] WARNING: no `fps` column in the results table; assuming "
              f"{fps_fallback} fps. If any recording was not {fps_fallback} fps, its "
              f"rates/durations/latencies are miscalibrated -- re-run the extractor "
              f"to embed the true fps (or pass --fps).", file=sys.stderr)
    return float(fps_fallback), "fallback"


def _crop_fps(sub, fallback):
    """The frame rate for a single crop: its `fps` column value if present and
    valid, else the fallback scalar."""
    if FPS_COL in sub.columns:
        v = pd.to_numeric(sub[FPS_COL], errors="coerce").dropna()
        if len(v) and v.iloc[0] > 0:
            return float(v.iloc[0])
    return float(fallback)


def _per_frame_dt(df, fps_fallback):
    """Per-frame time step (seconds) as a Series aligned to df: 1/fps using the
    per-recording `fps` column when present, else 1/fallback. Summing this over a
    group gives that group's true observation time even with per-crop rates."""
    if FPS_COL in df.columns:
        rate = pd.to_numeric(df[FPS_COL], errors="coerce")
        rate = rate.where(rate > 0)
        return (1.0 / rate).fillna(1.0 / float(fps_fallback))
    return pd.Series(1.0 / float(fps_fallback), index=df.index)


def _bh_fdr(pvals):
    """Benjamini-Hochberg FDR-adjusted p-values (dependency-free so it runs on
    any scipy). NaNs pass through as NaN and are excluded from the correction."""
    p = np.asarray(pvals, dtype=float)
    out = np.full(p.shape, np.nan)
    idx = np.where(np.isfinite(p))[0]
    if len(idx) == 0:
        return out
    ps = p[idx]
    order = np.argsort(ps)
    m = len(ps)
    adj = ps[order] * m / np.arange(1, m + 1)
    adj = np.minimum.accumulate(adj[::-1])[::-1]  # enforce monotonic non-decreasing
    adj = np.clip(adj, 0.0, 1.0)
    restored = np.empty(m)
    restored[order] = adj
    out[idx] = restored
    return out

# ----------------------------------------------------------------------------
# Aliveness QC (deliberately LENIENT) -- the goal is to keep every real worm,
# slow OR fast, and remove only inert objects (dead animals, bubbles, debris).
#
# A crop is kept if it was tracked long enough to trust AND shows ANY sign of
# life. "Sign of life" is a UNION of independent signals so a dwelling-but-alive
# worm (little net travel, but it still bends its body and occasionally reverses)
# is kept just like a fast roamer:
#   * it moved              -- integrated path OR net absolute displacement
#   * it changed posture    -- mean body-bend amplitude (Hilbert)
#   * it did something      -- >= 1 reversal or turn event
# Only a crop that is flat on ALL of these -- the definitive dead/bubble/debris
# signature -- is dropped. This is the non-destructive, duration-aware,
# analysis-time replacement for the irreversible step-5 bubble filter: it never
# deletes files, the thresholds are tunable, and every cut is logged with its
# reason. Because it is a union of cheap signals with small thresholds, it errs
# strongly toward keeping borderline crops (tighten only if you see junk).
#
# Thresholds are intentionally small; set require_alive=False to disable.
MIN_TRACK_SECONDS = 5.0    # a crop shorter than this (post-occlusion) is too brief to trust
MIN_PATH_MM = 0.3          # integrated |velocity| path above this = it moved
MIN_DISPLACEMENT_MM = 0.3  # net distance from the start position above this = it went somewhere
MIN_BEND_AMPLITUDE = 0.02  # mean Hilbert bend amplitude above this = it bent its body (alive)
MIN_EVENTS = 1             # >= this many reversal+turn onsets = it behaved


# ----------------------------------------------------------------------
# Loading
# ----------------------------------------------------------------------
def load_results(path, drop_occluded=True, require_alive=True, fps=DEFAULT_FPS,
                 min_track_seconds=MIN_TRACK_SECONDS, min_path_mm=MIN_PATH_MM,
                 min_displacement_mm=MIN_DISPLACEMENT_MM,
                 min_bend_amplitude=MIN_BEND_AMPLITUDE, min_events=MIN_EVENTS,
                 strict=False, require_motile=None, verbose=True):
    """
    Load the tidy results table.

    `path` may be a combined results file (.parquet/.csv/.pkl) OR a dataset
    folder, in which case every */output/temporal_features.csv is concatenated
    (Condition/Genotype/Recording/Plate recovered from the folder tree, with the
    setup `_new` wrapper stripped -- see create_results_dict_server).

    `drop_occluded` (default True): if the SWC-derived `Occluded` column is
    present, drop frames where the animal was lost/occluded -- their behaviour
    values come from a blank crop frame and would bias per-state means. Pass
    False to keep every frame (e.g. to inspect occlusion itself). No-op for data
    from older SWC versions that lacks the column.

    `require_alive` (default True): keep only crops that look like LIVE worms --
    tracked for at least `min_track_seconds` AND showing any sign of life
    (movement, body bends, or a behavioural event). This is a LENIENT union that
    keeps slow dwelling worms as readily as fast roamers and removes only inert
    dead/bubble/debris crops. Runs AFTER the occlusion filter, on real frames
    only. See `filter_alive`. Pass False to keep every crop.

    `require_motile` is the old name for `require_alive`; if given it wins (kept
    for backward compatibility).
    """
    if require_motile is not None:
        require_alive = require_motile
    path = Path(path)
    if path.is_file():
        if path.suffix == ".parquet":
            df = pd.read_parquet(path)
        elif path.suffix == ".csv":
            df = pd.read_csv(path)
        elif path.suffix in (".pkl", ".pickle"):
            df = pd.read_pickle(path)
        else:
            raise ValueError(f"Unsupported results file type: {path.suffix}")
    else:
        # directory: scan per-crop CSVs, recovering provenance the same way the
        # table builder does (so the two code paths never disagree).
        frames = []
        for csv in sorted(path.rglob("*/output/temporal_features.csv")):
            d = pd.read_csv(csv)
            crop_dir = csv.parents[1]
            recording = _strip_new(crop_dir.parent.name)
            condition_raw = _strip_new(crop_dir.parents[1].name)
            genotype, plate = parse_recording_name(recording, _NAME_RE) if _NAME_RE else (recording, "")
            condition = genotype if condition_raw == recording else condition_raw
            d.insert(0, "Plate", plate)
            d.insert(0, "Recording", recording)
            d.insert(0, "Genotype", genotype)
            d.insert(0, "Condition", condition)
            frames.append(d)
        if not frames:
            raise SystemExit(f"No temporal_features.csv found under {path}")
        df = pd.concat(frames, ignore_index=True)

    df = _apply_occlusion_filter(df, drop_occluded)
    if require_alive:
        df = filter_alive(df, fps=fps, min_track_seconds=min_track_seconds,
                          min_path_mm=min_path_mm, min_displacement_mm=min_displacement_mm,
                          min_bend_amplitude=min_bend_amplitude, min_events=min_events,
                          strict=strict, verbose=verbose)
    return df


def _apply_occlusion_filter(df, drop_occluded):
    """Drop occluded frames if requested and the `Occluded` column exists."""
    if drop_occluded and "Occluded" in df.columns:
        return df[df["Occluded"] == 0].reset_index(drop=True)
    return df


# ----------------------------------------------------------------------
# Aliveness QC -- keep every real worm (slow or fast), drop inert junk
# ----------------------------------------------------------------------
def _event_count(binary_series):
    """Number of 0->1 onsets in a per-frame 0/1 series (event count, not frames).

    Counts only observed rising edges. A crop that begins already in the active
    state is NOT credited with an onset -- that transition happened before the
    crop started, so counting it (as the old code did) inflated `n_events` for
    every crop that opened mid-reversal/turn.
    """
    a = pd.to_numeric(binary_series, errors="coerce").fillna(0).to_numpy() > 0.5
    return int(np.count_nonzero(a[1:] & ~a[:-1])) if len(a) else 0


def _nanmean(series):
    """nanmean that quietly returns NaN for an all-NaN/empty slice (no warning)."""
    a = pd.to_numeric(series, errors="coerce").to_numpy()
    return float(np.nanmean(a)) if np.isfinite(a).any() else np.nan


def crop_qc(df, fps=DEFAULT_FPS):
    """Per-crop QC summary from the (already occlusion-filtered) table.

    One row per crop with the signals the aliveness gate uses, so you can eyeball
    the cropper's output and choose thresholds from data rather than by faith:
      n_frames, duration_s,
      total_path_mm       -- integral of |Forward_Velocity| (distance travelled),
      mean_speed_mm_s,
      net_displacement_mm -- max distance from the start position (needs X_mm/Y_mm),
      pos_spread_mm       -- sqrt(var(X)+var(Y)), the analysis-time analogue of the
                             bubble filter's positional SD (needs X_mm/Y_mm),
      mean_bend_amplitude, mean_bend_frequency_hz,
      n_events            -- reversal + turn onsets,
      pct_frames_clipped  -- % of frames SWC flagged the animal as exceeding the
                             crop box (needs Animal_Clipped). A TECHNICAL crop-
                             quality flag only: it is NOT a life signal and is
                             deliberately absent from the aliveness gate, since a
                             clipped worm still locomotes normally. Reported so
                             downstream QC can spot crop-box-too-small artifacts.
    Position-derived columns are NaN for tables without X_mm/Y_mm (older runs);
    pct_frames_clipped is NaN for tables without Animal_Clipped (older runs).
    The clipped % is over the frames present at QC time -- i.e. observed
    (non-occluded) frames, since occluded frames are dropped before this runs.
    """
    have_pos = {"X_mm", "Y_mm"}.issubset(df.columns)
    have_clip = "Animal_Clipped" in df.columns
    rows = []
    for keys, sub in df.groupby(GROUP_KEYS, sort=False):
        crop_fps = _crop_fps(sub, fps)
        v = np.abs(pd.to_numeric(sub.get("Forward_Velocity"), errors="coerce").to_numpy())
        n = len(sub)
        total_path = np.nansum(v) / crop_fps
        mean_speed = np.nanmean(v) if np.isfinite(v).any() else 0.0
        if have_pos:
            x = pd.to_numeric(sub["X_mm"], errors="coerce").to_numpy()
            y = pd.to_numeric(sub["Y_mm"], errors="coerce").to_numpy()
            ok = np.isfinite(x) & np.isfinite(y)
            if ok.any():
                x0, y0 = x[ok][0], y[ok][0]
                net_disp = float(np.nanmax(np.sqrt((x[ok] - x0) ** 2 + (y[ok] - y0) ** 2)))
                pos_spread = float(np.sqrt(np.nanvar(x[ok]) + np.nanvar(y[ok])))
            else:
                net_disp = pos_spread = np.nan
        else:
            net_disp = pos_spread = np.nan
        bend_amp = _nanmean(sub["Bend_Amplitude"]) if "Bend_Amplitude" in sub else np.nan
        bend_freq = _nanmean(sub["Bend_Frequency"]) if "Bend_Frequency" in sub else np.nan
        n_events = 0
        if "Reversal_Onset" in sub:
            n_events += int(pd.to_numeric(sub["Reversal_Onset"], errors="coerce").fillna(0).sum())
        elif "Reversal_Active" in sub:
            n_events += _event_count(sub["Reversal_Active"])
        if "Turn_Active" in sub:
            n_events += _event_count(sub["Turn_Active"])
        if have_clip:
            c = pd.to_numeric(sub["Animal_Clipped"], errors="coerce").to_numpy()
            pct_clipped = float(100.0 * np.nanmean(c)) if np.isfinite(c).any() else np.nan
        else:
            pct_clipped = np.nan
        rows.append((*keys, n, n / crop_fps, total_path, mean_speed, net_disp, pos_spread,
                     bend_amp, bend_freq, n_events, pct_clipped))
    return pd.DataFrame(rows, columns=GROUP_KEYS + [
        "n_frames", "duration_s", "total_path_mm", "mean_speed_mm_s",
        "net_displacement_mm", "pos_spread_mm", "mean_bend_amplitude",
        "mean_bend_frequency_hz", "n_events", "pct_frames_clipped"])


def filter_alive(df, fps=DEFAULT_FPS, min_track_seconds=MIN_TRACK_SECONDS,
                 min_path_mm=MIN_PATH_MM, min_displacement_mm=MIN_DISPLACEMENT_MM,
                 min_bend_amplitude=MIN_BEND_AMPLITUDE, min_events=MIN_EVENTS,
                 strict=False, verbose=True, return_qc=False):
    """Drop crops that show NO sign of life; keep every real worm, slow or fast.

    KEEP a crop iff it was tracked for >= `min_track_seconds` AND at least one
    life signal clears its (small) threshold:
        moved   : total_path_mm >= min_path_mm  OR  net_displacement_mm >= min_displacement_mm
        bent    : mean_bend_amplitude >= min_bend_amplitude
        behaved : n_events (reversal+turn onsets) >= min_events
    Only crops flat on ALL signals (dead / bubble / debris) are removed. This is
    a deliberately LENIENT union -- a dwelling worm that barely translocates but
    keeps bending is kept, and so is a fast roamer. Non-destructive (filters the
    loaded table, deletes nothing) and duration-aware. Logs what was dropped and
    why. Set `return_qc=True` to also get the per-crop QC table (with an `alive`
    column) for inspection.

    `strict` (default False): drop the `moved` branch, keeping a crop only if it
    shows a WORM-SPECIFIC signal -- `bent OR behaved`. Passive translation cannot
    tell a drifting bubble/debris from a crawling worm (both trip `moved`), so on
    noisy plates the lenient union lets motile artifacts through. Strict gating
    rejects them, at the cost of dropping any genuinely quiet worm that neither
    bends detectably nor reverses/turns. NOTE `bent` needs the (optional) Hilbert
    `Bend_Amplitude` column; if it is absent/all-NaN, strict mode reduces to
    events-only (`behaved`) gating and warns.
    """
    if df.empty:
        return (df, crop_qc(df, fps=fps)) if return_qc else df
    m = crop_qc(df, fps=fps)
    long_enough = m.duration_s >= min_track_seconds
    moved = (m.total_path_mm >= min_path_mm) | (m.net_displacement_mm.fillna(-np.inf) >= min_displacement_mm)
    bent = m.mean_bend_amplitude.fillna(-np.inf) >= min_bend_amplitude
    behaved = m.n_events >= min_events
    if strict:
        # worm-specific signals only; translation alone cannot separate a worm
        # from a drifting bubble, so it is not counted here.
        if verbose and not m.mean_bend_amplitude.notna().any():
            print("[aliveness QC] WARNING: --strict-qc set but no usable "
                  "Bend_Amplitude (Hilbert missing/all-NaN); strict gate reduces "
                  "to events-only (reversal/turn onsets) and may over-cull smooth "
                  "crawlers.", file=sys.stderr)
        life = bent | behaved
    else:
        life = moved | bent | behaved
    alive = long_enough & life
    m = m.assign(alive=alive.to_numpy())

    kept_keys = set(map(tuple, m.loc[alive, GROUP_KEYS].to_numpy()))
    mask = df.set_index(GROUP_KEYS).index.isin(kept_keys)
    out = df[mask].reset_index(drop=True)
    if verbose:
        too_short = int((~long_enough).sum())
        inert = int((long_enough & ~life).sum())
        reason = ("no bending/events — strict: translation alone not counted"
                  if strict else "no movement/bending/events")
        print(f"[aliveness QC{' (strict)' if strict else ''}] "
              f"kept {int(alive.sum())}/{len(m)} crops "
              f"(dropped {int((~alive).sum())}: {too_short} too short <{min_track_seconds}s, "
              f"{inert} inert — {reason}); "
              f"{len(df) - len(out):,} of {len(df):,} frames removed")
    return (out, m) if return_qc else out


# Backward-compatible aliases (older code / notebooks used these names).
crop_motility = crop_qc
filter_motile = filter_alive


# ----------------------------------------------------------------------
# Per-state summary (reversal / turn rates + mean speed per O2 state)
# ----------------------------------------------------------------------
def per_state_summary(df, by=("Condition", "O2_State"), fps=DEFAULT_FPS,
                      crop_level=True):
    """
    Mean behaviour per gas state (and condition). Reversal_Active / Turn_Active
    are 0/1 so their means are fractions of time spent in that state; bend metrics
    and reversal-onset rate are included when present.

    crop_level=True (default, RECOMMENDED): each crop is summarised once per group,
    then those crop values are averaged -- so a single crop gets equal weight and a
    long recording no longer dominates the mean (frames within a crop are pseudo-
    replicates). NOTE a crop is a trajectory FRAGMENT, not a guaranteed unique
    animal (see the GROUP_KEYS note), so this removes frame-level pseudoreplication
    but is not strictly per-animal; treat `n_crops` as a fragment count and run
    formal condition tests at the Recording level (compare_conditions_per_state).
    The output carries a `<metric>_sem` (spread across crops), `n_crops`, and
    `n_recordings` per row. Observation time (for the onset rate) uses each crop's
    true fps.

    crop_level=False reproduces the old frame-pooled behaviour (every frame equal
    weight) for comparison; not recommended for reporting.
    """
    by = list(by)
    df = df.assign(
        _dt=_per_frame_dt(df, fps),
        _abs_speed=df["Forward_Velocity"].abs(),
        _fwd_run_speed=df["Forward_Velocity"].where((df.get("Reversal_Active", 0) == 0) & (df.get("Turn_Active", 0) == 0) & (df["Forward_Velocity"] > 0), np.nan)
    )

    if not crop_level:
        g = df.groupby(by, observed=True)
        agg = dict(
            mean_forward_velocity=("Forward_Velocity", "mean"),
            mean_crawling_speed=("_abs_speed", "mean"),
            mean_forward_run_speed=("_fwd_run_speed", "mean"),
            reversal_fraction=("Reversal_Active", "mean"),
            turn_fraction=("Turn_Active", "mean"),
            n_frames=("Frame", "size"),
        )
        if "Bend_Frequency" in df:
            agg["mean_bend_frequency_hz"] = ("Bend_Frequency", "mean")
        if "Reversal_Onset" in df:
            agg["reversal_onsets"] = ("Reversal_Onset", "sum")
        out = g.agg(**agg).reset_index()
        out["n_crops"] = g[GROUP_KEYS[-1]].nunique().values
        obs = df.groupby(by, observed=True)["_dt"].sum()
        out = out.merge(obs.rename("obs_seconds").reset_index(), on=by, how="left")
        if "reversal_onsets" in out:
            out["reversal_onsets_per_min"] = out["reversal_onsets"] / (out["obs_seconds"] / 60.0)
        return out

    metric_cols = ["mean_forward_velocity", "mean_crawling_speed", "mean_forward_run_speed", "reversal_fraction", "turn_fraction"]

    # crop-level: one row per crop first (the biological replication unit).
    crop_keys = list(dict.fromkeys(by + GROUP_KEYS))
    agg = dict(
        mean_forward_velocity=("Forward_Velocity", "mean"),
        mean_crawling_speed=("_abs_speed", "mean"),
        mean_forward_run_speed=("_fwd_run_speed", "mean"),
        reversal_fraction=("Reversal_Active", "mean"),
        turn_fraction=("Turn_Active", "mean"),
        n_frames=("Frame", "size"),
        obs_seconds=("_dt", "sum"),
    )
    if "Bend_Frequency" in df:
        agg["mean_bend_frequency_hz"] = ("Bend_Frequency", "mean")
        metric_cols.append("mean_bend_frequency_hz")
    if "Reversal_Onset" in df:
        agg["reversal_onsets"] = ("Reversal_Onset", "sum")
    per_crop = df.groupby(crop_keys, observed=True).agg(**agg).reset_index()
    if "reversal_onsets" in per_crop:
        per_crop["reversal_onsets_per_min"] = (
            per_crop["reversal_onsets"] / (per_crop["obs_seconds"] / 60.0))
        metric_cols.append("reversal_onsets_per_min")

    g = per_crop.groupby(by, observed=True)
    out = g[metric_cols].mean().reset_index()
    sem = (g[metric_cols].sem().reset_index()
           .rename(columns={c: f"{c}_sem" for c in metric_cols}))
    out = out.merge(sem, on=by, how="left")
    out["n_crops"] = g.size().values
    out["n_frames"] = df.groupby(by, observed=True)["Frame"].size().values
    if "Recording" in df.columns:
        out["n_recordings"] = df.groupby(by, observed=True)["Recording"].nunique().values
    return out


def reversal_reaction(df, to_state, window_s=15.0, fps=DEFAULT_FPS):
    """
    Reversal reaction to a gas shift: for every transition INTO `to_state`
    (e.g. the 21% O2 pulse onset), per crop, measure the latency (s) from the
    shift to the first reversal onset within `window_s`. Generalises the
    LED-specific curvature/src/rev_reaction.py to the config-driven protocol.

    Returns one tidy row per (crop, transition):
        [<GROUP_KEYS>, Time_Seconds, latency_s, reacted]
    latency_s is NaN when no reversal onset occurs within the window (reacted=0).

    DENOMINATOR (important): a row is produced only for fragments that actually
    WITNESSED the shift -- `find_transitions` detects the change within the crop's
    own frames, so a fragment that first appears AFTER the onset (already in
    `to_state`) has no within-crop transition and contributes nothing. This is by
    design: a late fragment cannot yield an onset-locked latency, and counting it
    from its own start would fabricate an artificially short one. Consequently the
    `reacted` fraction and median `latency_s` are conditioned on fragments present
    ACROSS the transition, not on all fragments seen during `to_state`.
    """
    if "Reversal_Onset" not in df:
        raise KeyError("Reversal_Onset column required (re-run the extractor).")
    trans = find_transitions(df)
    # `trans` is column-less when no crop ever changes gas state, so guard the attribute access
    # before filtering on it (trans.to_state would raise AttributeError).
    trans = trans[trans.to_state == to_state] if len(trans) else trans
    # Index the transition table by crop ONCE. The per-crop filter this replaces
    # (ev = trans; for k, v in key_dict.items(): ev = ev[ev[k] == v]) ran three full boolean scans
    # over the GLOBAL transition table, allocating three intermediate frames, for every crop.
    # The empty case is handled explicitly: find_transitions returns a column-less frame when no
    # crop ever changes gas state, and both the old per-crop filter and a bare groupby raise
    # KeyError on it - a recording with no transitions should yield no rows, not crash.
    trans_by_crop, empty_trans = _index_transitions_by_crop(trans)

    rows = []
    for keys, sub in df.groupby(GROUP_KEYS, sort=False):
        sub = sub.sort_values("Frame").reset_index(drop=True)
        crop_fps = _crop_fps(sub, fps)  # true rate for this crop -> window + latency
        win_f = int(round(window_s * crop_fps))
        onset_frames = sub.loc[sub.Reversal_Onset == 1, "Frame"].to_numpy()
        key_dict = dict(zip(GROUP_KEYS, keys if isinstance(keys, tuple) else (keys,)))
        ev = trans_by_crop.get(keys if isinstance(keys, tuple) else (keys,), empty_trans)
        for _, e in ev.iterrows():
            f0 = e["Frame"]
            after = onset_frames[(onset_frames >= f0) & (onset_frames <= f0 + win_f)]
            latency = (after[0] - f0) / crop_fps if len(after) else np.nan
            rows.append({**key_dict, "Time_Seconds": e["Time_Seconds"],
                         "latency_s": latency, "reacted": int(len(after) > 0)})
    return pd.DataFrame(rows)


# ----------------------------------------------------------------------
# Gas-transition-triggered averages (the core aerotaxis analysis)
# ----------------------------------------------------------------------
TRANSITION_COLUMNS = [*GROUP_KEYS, "Frame", "Time_Seconds", "from_state", "to_state"]


def _index_transitions_by_crop(trans):
    """
    Index a transition table by crop once, for O(1) per-crop lookup.

    Callers used to re-filter the GLOBAL transition table for every crop
    (``ev = trans; for k, v in key_dict.items(): ev = ev[ev[k] == v]``), i.e. three full boolean
    scans and three intermediate frames per crop.

    Also handles the empty case: find_transitions returns a column-less DataFrame when no crop ever
    changes gas state (a recording that never saw a gas shift, or a single-phase fragment). Both
    the old per-crop filter and a bare ``groupby(GROUP_KEYS)`` raise KeyError on such a frame; that
    should produce no rows, not crash.

    :return: (dict keyed by the GROUP_KEYS tuple, an empty frame to use as the lookup default)
    """
    if trans is None or len(trans) == 0:
        return {}, pd.DataFrame(columns=TRANSITION_COLUMNS)
    return {k: g for k, g in trans.groupby(GROUP_KEYS, sort=False)}, trans.iloc[:0]


def find_transitions(df):
    """
    Per crop, find frames where O2_State changes. Returns a DataFrame with one
    row per transition: [<GROUP_KEYS>, Frame, Time_Seconds, from_state, to_state].
    """
    rows = []
    for keys, sub in df.groupby(GROUP_KEYS, sort=False):
        sub = sub.sort_values("Frame")
        state = sub["O2_State"].to_numpy()
        change = np.where(state[1:] != state[:-1])[0] + 1  # index of first frame of new state
        for i in change:
            row = dict(zip(GROUP_KEYS, keys if isinstance(keys, tuple) else (keys,)))
            row.update(
                Frame=int(sub["Frame"].iloc[i]),
                Time_Seconds=float(sub["Time_Seconds"].iloc[i]),
                from_state=state[i - 1],
                to_state=state[i],
            )
            rows.append(row)
    return pd.DataFrame(rows)


def transition_triggered_average(df, feature="Forward_Velocity",
                                 pre_s=10.0, post_s=30.0, fps=DEFAULT_FPS,
                                 transition=None):
    """
    Align `feature` to gas transitions and return a long tidy DataFrame with a
    relative-time axis (t=0 at the transition), suitable for seaborn.lineplot
    (which will show mean +/- 95% CI across crops).

    transition: optional "from->to" filter, e.g. "7pct_O2->21pct_O2".

    All events share ONE relative-time grid so seaborn can average them, so this
    uses a single dataset frame rate (the true `fps` column when present, else the
    `fps` fallback). A dataset that genuinely mixes frame rates would need
    resampling to a common grid -- `_resolve_fps` warns in that case.
    """
    grid_fps, _ = _resolve_fps(df, fps_fallback=fps, verbose=False)
    pre_f, post_f = int(round(pre_s * grid_fps)), int(round(post_s * grid_fps))
    rel_time = np.arange(-pre_f, post_f + 1) / grid_fps
    trans = find_transitions(df)
    if transition is not None:
        f, t = transition.split("->")
        trans = trans[(trans.from_state == f) & (trans.to_state == t)]

    # Index the transition table by crop ONCE, for the same reason as in reversal_reaction.
    trans_by_crop, empty_trans = _index_transitions_by_crop(trans)

    # index each crop's series by Frame for fast slicing
    records = []
    for keys, sub in df.groupby(GROUP_KEYS, sort=False):
        sub = sub.sort_values("Frame")
        s = sub.set_index("Frame")[feature]
        key_dict = dict(zip(GROUP_KEYS, keys if isinstance(keys, tuple) else (keys,)))
        ev = trans_by_crop.get(keys if isinstance(keys, tuple) else (keys,), empty_trans)
        for _, e in ev.iterrows():
            f0 = e["Frame"]
            window = s.reindex(range(f0 - pre_f, f0 + post_f + 1))
            rec = pd.DataFrame({
                "rel_time_s": rel_time,
                feature: window.to_numpy(),
                "transition": f"{e['from_state']}->{e['to_state']}",
                **key_dict,
            })
            records.append(rec)
    if not records:
        return pd.DataFrame(columns=["rel_time_s", feature, "transition", *GROUP_KEYS])
    return pd.concat(records, ignore_index=True)


# ----------------------------------------------------------------------
# Habituation / adaptation across successive gas pulses (uses Cycle_Index)
# ----------------------------------------------------------------------
def per_cycle_summary(df, feature="Forward_Velocity", state=None,
                      by=("Condition",), fps=DEFAULT_FPS):
    """
    Mean `feature` per successive cycle, to test whether the O2 response
    habituates/adapts over repeated pulses.

    Uses the `Cycle_Index` column (0-based repeat number; -1 for baseline/pre/
    post) added by the extractor. Restrict to one phase with `state` (e.g.
    "21pct_O2" for the pulse response only). Returns a tidy frame
    [<by>, Cycle_Index, <feature>_mean, n_crops] — feed to seaborn.lineplot with
    x="Cycle_Index" to see the habituation curve.

    CAVEAT (fragment tracking): this is a POPULATION habituation curve, not a
    within-animal one. A crop is a trajectory fragment, not a tracked individual
    (see the GROUP_KEYS note), and most fragments span only a few cycles, so the
    per-cycle means aggregate DIFFERENT (overlapping) sets of fragments at each
    Cycle_Index rather than following the same worms across all pulses. It shows
    whether the population response fades with successive pulses; it cannot
    attribute that to individual adaptation. True within-animal habituation would
    need track stitching / re-ID, which the cropper does not do.
    """
    if "Cycle_Index" not in df.columns:
        raise KeyError("Cycle_Index column required (re-run the extractor).")
    by = list(by)
    sub = df[df["Cycle_Index"] >= 0]
    if state is not None:
        sub = sub[sub["O2_State"] == state]
    if sub.empty:
        return pd.DataFrame(columns=by + ["Cycle_Index", f"{feature}_mean", "n_crops"])
    # crop-level mean first (so each crop/fragment contributes once per cycle),
    # then group mean. Dedupe keys so a `by` column that is also a GROUP_KEY (e.g.
    # Condition) is not listed twice.
    crop_keys = list(dict.fromkeys(by + ["Cycle_Index"] + GROUP_KEYS))
    per_crop = sub.groupby(crop_keys, observed=True)[feature].mean().reset_index()
    g = per_crop.groupby(by + ["Cycle_Index"], observed=True)
    out = g[feature].mean().reset_index().rename(columns={feature: f"{feature}_mean"})
    out["n_crops"] = g[GROUP_KEYS[-1]].nunique().values
    return out


# ----------------------------------------------------------------------
# Statistics: compare conditions per gas state, at the right replication unit
# ----------------------------------------------------------------------
def _crop_state_means(df, metric, state=None):
    """One `metric` value per crop (optionally within one O2_State).

    GROUP_KEYS already carries Condition/Recording/Crop_ID, so the grouped frame
    keeps everything the caller needs (Condition + the replication unit).
    """
    sub = df if state is None else df[df["O2_State"] == state]
    return sub.groupby(GROUP_KEYS, observed=True)[metric].mean().reset_index()


def compare_conditions_per_state(df, metric="Forward_Velocity",
                                 states=None, unit="Recording"):
    """
    Nonparametric comparison of `metric` across Conditions, within each gas
    state, at a sensible replication unit.

    Frames within a crop (and crops within a plate) are pseudo-replicates, so by
    default the metric is first averaged per crop, then per `unit` (Recording),
    and the test runs across those unit-level values — Kruskal–Wallis for >2
    Conditions, Mann–Whitney U for exactly 2. Returns a tidy table
    [O2_State, metric, test, statistic, p_value, n_units, n_per_condition].
    p-values are RAW here; the CLI adds a Benjamini-Hochberg `p_adj` across the
    whole metric×state family (see `_bh_fdr`). Requires scipy; raises a clear
    error if it is unavailable.
    """
    try:
        from scipy import stats
    except ImportError as e:  # pragma: no cover
        raise ImportError("compare_conditions_per_state needs scipy "
                          "(conda/pip install scipy).") from e
    if states is None:
        states = [s for s in df["O2_State"].unique() if s not in ("pre_protocol", "post_protocol")]
    rows = []
    for state in states:
        cm = _crop_state_means(df, metric, state=state)
        # collapse crop -> unit (e.g. recording) means so replicates are independent
        unit_means = cm.groupby(["Condition", unit], observed=True)[metric].mean().reset_index()
        groups = [g[metric].dropna().to_numpy() for _, g in unit_means.groupby("Condition", observed=True)]
        groups = [g for g in groups if len(g) > 0]
        labels = [c for c, g in unit_means.groupby("Condition", observed=True) if len(g[metric].dropna())]
        n_by = {c: int(len(g[metric].dropna())) for c, g in unit_means.groupby("Condition", observed=True)}
        # machine-readable replication counts: a total int + a "cond=n; cond=n"
        # string (a dict-in-a-cell serialises unpredictably to CSV/parquet).
        n_units = int(sum(n_by.values()))
        n_per_condition = "; ".join(f"{c}={n}" for c, n in sorted(n_by.items()))
        if len(groups) < 2 or all(len(g) < 2 for g in groups):
            rows.append(dict(O2_State=state, metric=metric, test="n/a",
                             statistic=np.nan, p_value=np.nan,
                             n_units=n_units, n_per_condition=n_per_condition))
            continue
        if len(groups) == 2:
            stat, p = stats.mannwhitneyu(groups[0], groups[1], alternative="two-sided")
            test = f"Mann-Whitney U ({unit}-level)"
        else:
            stat, p = stats.kruskal(*groups)
            test = f"Kruskal-Wallis ({unit}-level)"
        rows.append(dict(O2_State=state, metric=metric, test=test,
                         statistic=float(stat), p_value=float(p),
                         n_units=n_units, n_per_condition=n_per_condition))
    return pd.DataFrame(rows)


# ----------------------------------------------------------------------
# ----------------------------------------------------------------------
# Plot helpers & authoritative off-food styling
# ----------------------------------------------------------------------
OFF_FOOD_PALETTE = {
    "N2": "#7FB3D5",
    "rde-4(db2038)": "#D3928F",
    "rde-4(db2036)": "#D3928F",
    "rde-4": "#D3928F",
    "npr-1(ad609)": "#3A75A4",
    "rde-4(db2039); npr-1(ad609)": "#D55E00",
    "rde-4(ne299);npr-1(ad609)": "#D55E00",
    "rde-4;npr-1": "#D55E00",
    "mut-16(pk710)": "#408468",
    "mut-16": "#408468",
}

CONDITION_ORDER = [
    "N2",
    "rde-4(db2038)",
    "mut-16(pk710)",
    "npr-1(ad609)",
    "rde-4(db2039); npr-1(ad609)",
]


def plot_per_state_summary(summary, metric="reversal_fraction", ax=None,
                           palette=None, hue_order=None):
    import seaborn as sns
    import matplotlib.pyplot as plt
    ax = ax or plt.gca()
    pal = palette or OFF_FOOD_PALETTE
    order = hue_order or [c for c in CONDITION_ORDER if c in summary["Condition"].unique()]
    if not order:
        order = sorted(summary["Condition"].unique())
    sns.barplot(data=summary, x="O2_State", y=metric, hue="Condition",
                hue_order=order, palette=pal, ax=ax)
    clean_title = metric.replace("_", " ").title()
    ax.set_title(clean_title, fontsize=11, fontweight="bold")
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    return ax


def plot_transition_triggered(tta, feature="Forward_Velocity", ax=None,
                              palette=None, hue_order=None):
    import seaborn as sns
    import matplotlib.pyplot as plt
    ax = ax or plt.gca()
    pal = palette or OFF_FOOD_PALETTE
    if "Condition" in tta and tta["Condition"].nunique() > 1:
        order = hue_order or [c for c in CONDITION_ORDER if c in tta["Condition"].unique()]
        if not order:
            order = sorted(tta["Condition"].unique())
        style_var = "transition" if tta["transition"].nunique() > 1 else None
        sns.lineplot(data=tta, x="rel_time_s", y=feature, hue="Condition",
                     style=style_var, hue_order=order, palette=pal,
                     errorbar=("ci", 95), ax=ax)
    else:
        sns.lineplot(data=tta, x="rel_time_s", y=feature, hue="transition",
                     errorbar=("ci", 95), ax=ax)
    ax.axvline(0, color="k", ls="--", lw=1, alpha=0.6)
    ax.set_xlabel("Time relative to gas shift (s)", fontsize=10, fontweight="bold")
    clean_feat = feature.replace("_", " ").title()
    ax.set_ylabel(clean_feat, fontsize=10, fontweight="bold")
    ax.set_title(f"{clean_feat} locked to gas shift", fontsize=11, fontweight="bold")
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    return ax


def plot_per_cycle_summary(pc, feature="Forward_Velocity", ax=None,
                           palette=None, hue_order=None):
    import seaborn as sns
    import matplotlib.pyplot as plt
    ax = ax or plt.gca()
    pal = palette or OFF_FOOD_PALETTE
    order = hue_order or [c for c in CONDITION_ORDER if c in pc["Condition"].unique()]
    if not order:
        order = sorted(pc["Condition"].unique())
    sns.lineplot(data=pc, x="Cycle_Index", y=f"{feature}_mean", hue="Condition",
                 hue_order=order, palette=pal, marker="o", ax=ax)
    ax.set_xlabel("Cycle Index (Pulse #)", fontsize=10, fontweight="bold")
    clean_feat = feature.replace("_", " ").title()
    ax.set_ylabel(f"Mean {clean_feat}", fontsize=10, fontweight="bold")
    ax.set_title(f"Habituation across pulses ({clean_feat})", fontsize=11, fontweight="bold")
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    return ax


# ----------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("results", help="aerotaxis_results.{parquet,csv,pkl} or a dataset folder")
    ap.add_argument("--outdir", default="analysis")
    ap.add_argument("--fps", type=float, default=DEFAULT_FPS,
                    help="FALLBACK frame rate only. The true per-recording fps is "
                         "read from the `fps` column the extractor now writes; this "
                         f"value is used only for legacy tables that lack it (default {DEFAULT_FPS}).")
    ap.add_argument("--frame_pooled", action="store_true",
                    help="per-state summary: pool all frames (legacy behaviour) instead "
                         "of the default crop-weighted mean (each crop/fragment counts once).")
    ap.add_argument("--pre_s", type=float, default=10.0)
    ap.add_argument("--post_s", type=float, default=30.0)
    ap.add_argument("--pulse_state", default=None,
                    help="gas state whose onset triggers the reversal-reaction analysis, e.g. 21pct_O2")
    ap.add_argument("--keep_all", "--keep_immotile", dest="keep_all", action="store_true",
                    help="disable the aliveness QC (by default only live worms are analysed)")
    ap.add_argument("--strict-qc", dest="strict_qc", action="store_true",
                    help="stricter aliveness gate for noisy datasets: keep a crop only if "
                         "it BENT or BEHAVED (worm-specific signals), dropping the "
                         "translation-only branch. Rejects drifting bubbles/debris that "
                         "the lenient default keeps, at the cost of dropping genuinely "
                         "quiet worms. Needs the Hilbert Bend_Amplitude column for the "
                         "bend signal (else it is events-only; a warning is printed).")
    ap.add_argument("--min_track_seconds", type=float, default=MIN_TRACK_SECONDS,
                    help=f"aliveness QC: min tracked duration to keep a crop (default {MIN_TRACK_SECONDS})")
    ap.add_argument("--min_path_mm", type=float, default=MIN_PATH_MM,
                    help=f"aliveness QC: min integrated path to count as 'moved' (default {MIN_PATH_MM})")
    ap.add_argument("--min_displacement_mm", type=float, default=MIN_DISPLACEMENT_MM,
                    help=f"aliveness QC: min net displacement to count as 'moved' (default {MIN_DISPLACEMENT_MM})")
    ap.add_argument("--min_bend_amplitude", type=float, default=MIN_BEND_AMPLITUDE,
                    help=f"aliveness QC: min mean bend amplitude to count as 'bent' (default {MIN_BEND_AMPLITUDE})")
    ap.add_argument("--min_events", type=int, default=MIN_EVENTS,
                    help=f"aliveness QC: min reversal+turn onsets to count as 'behaved' (default {MIN_EVENTS})")
    args = ap.parse_args()

    outdir = Path(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)

    # Load raw (no aliveness filter yet) so we can WRITE the full per-crop QC
    # table, then apply the lenient gate. The QC CSV lets you eyeball the
    # cropper's output and retune thresholds without re-running the pipeline.
    raw = load_results(args.results, require_alive=False, fps=args.fps)
    _, qc = filter_alive(raw, fps=args.fps, min_track_seconds=args.min_track_seconds,
                         min_path_mm=args.min_path_mm, min_displacement_mm=args.min_displacement_mm,
                         min_bend_amplitude=args.min_bend_amplitude, min_events=args.min_events,
                         strict=args.strict_qc, verbose=True, return_qc=True)
    qc.to_csv(outdir / "crop_qc.csv", index=False)
    df = raw if args.keep_all else raw[raw.set_index(GROUP_KEYS).index.isin(
        set(map(tuple, qc.loc[qc.alive, GROUP_KEYS].to_numpy())))].reset_index(drop=True)
    print(f"Loaded {len(df):,} rows, {df.groupby(GROUP_KEYS).ngroups} crops, "
          f"states={sorted(df.O2_State.unique())}")

    # Resolve the frame rate ONCE up front so the operator sees where it came
    # from (the embedded per-recording `fps` column, or the fallback) before any
    # rate/duration is computed. Per-crop functions still use each crop's own fps.
    fps_used, fps_source = _resolve_fps(df, fps_fallback=args.fps, verbose=True)
    print(f"[fps] using {fps_used:g} fps ({'from data' if fps_source == 'data' else 'FALLBACK'})")

    summary = per_state_summary(df, fps=args.fps, crop_level=not args.frame_pooled)
    summary.to_csv(outdir / "per_state_summary.csv", index=False)
    print(summary.to_string(index=False))

    # transition-triggered averages for every continuous feature present + populated
    ttas = {}
    for feat in ["Forward_Velocity", "Bend_Frequency", "Reversal_Active"]:
        if feat in df and df[feat].notna().any():
            t = transition_triggered_average(df, feature=feat, pre_s=args.pre_s,
                                             post_s=args.post_s, fps=args.fps)
            t.to_csv(outdir / f"transition_triggered_{feat.lower()}.csv", index=False)
            ttas[feat] = t

    # reversal reaction to the pulse onset (generalises rev_reaction.py)
    if args.pulse_state and "Reversal_Onset" in df:
        rr = reversal_reaction(df, to_state=args.pulse_state, fps=args.fps)
        rr.to_csv(outdir / "reversal_reaction.csv", index=False)
        if len(rr):
            # Denominator transparency: latency is conditioned on fragments that
            # WITNESSED the shift. Report how many fragments were seen in the
            # pulse state but arrived after its onset (no within-crop transition),
            # so they are excluded from the reacted-fraction/median by design.
            n_present = df[df["O2_State"] == args.pulse_state].groupby(GROUP_KEYS).ngroups
            n_witnessed = rr.groupby(GROUP_KEYS).ngroups
            n_late = max(0, n_present - n_witnessed)
            print(f"\nReversal reaction to {args.pulse_state} onset "
                  f"(fragments present ACROSS the shift only: {n_witnessed} of "
                  f"{n_present} fragments seen in {args.pulse_state}; {n_late} "
                  f"arrived after onset and were excluded): "
                  f"{rr.reacted.mean()*100:.0f}% reacted, "
                  f"median latency {rr.latency_s.median():.2f}s")

    # habituation: mean feature per successive cycle (pulse phase if given)
    pc = None
    if "Cycle_Index" in df and (df["Cycle_Index"] >= 0).any():
        pc = per_cycle_summary(df, feature="Forward_Velocity",
                               state=args.pulse_state, fps=args.fps)
        pc.to_csv(outdir / "per_cycle_summary.csv", index=False)

    # statistics across conditions (only meaningful with >1 condition)
    if df["Condition"].nunique() > 1:
        stats_rows = []
        for metric in ["Forward_Velocity", "Reversal_Active", "Turn_Active", "Bend_Frequency"]:
            if metric in df and df[metric].notna().any():
                try:
                    stats_rows.append(compare_conditions_per_state(df, metric=metric))
                except ImportError:
                    print("[warn] scipy not available; skipping condition statistics")
                    stats_rows = []
                    break
        if stats_rows:
            stats_tbl = pd.concat(stats_rows, ignore_index=True)
            # Benjamini-Hochberg across the WHOLE metric x state family (these are
            # many simultaneous tests; a raw p<0.05 among dozens is not evidence).
            stats_tbl["p_adj"] = _bh_fdr(stats_tbl["p_value"].to_numpy())
            stats_tbl["reject_fdr_0.05"] = stats_tbl["p_adj"] < 0.05
            stats_tbl.to_csv(outdir / "condition_stats.csv", index=False)
            n_tests = int(stats_tbl["p_value"].notna().sum())
            print(f"\nCondition comparison (Recording-level nonparametric tests; "
                  f"Benjamini-Hochberg FDR across {n_tests} tests):")
            print(stats_tbl.to_string(index=False))

    # figures (best-effort; skip if plotting libs unavailable)
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        metrics = [m for m in ["mean_forward_velocity", "reversal_fraction", "turn_fraction",
                               "mean_bend_frequency_hz", "reversal_onsets_per_min"] if m in summary]
        fig, axes = plt.subplots(1, len(metrics), figsize=(4.2 * len(metrics), 4.2))
        for ax, m in zip(np.atleast_1d(axes), metrics):
            plot_per_state_summary(summary, metric=m, ax=ax)
        # Position legend nicely
        handles, labels = axes[0].get_legend_handles_labels() if len(axes) else ([], [])
        for ax in axes:
            if ax.get_legend():
                ax.get_legend().remove()
        if handles:
            fig.legend(handles, labels, loc="upper center", bbox_to_anchor=(0.5, 1.05),
                       ncol=min(len(handles), 5), frameon=False, fontsize=10)
        fig.tight_layout(rect=[0, 0, 1, 0.93])
        fig.savefig(outdir / "per_state_summary.png", dpi=300, bbox_inches="tight")

        for feat, t in ttas.items():
            if len(t):
                fig2, ax2 = plt.subplots(figsize=(7, 4.5))
                plot_transition_triggered(t, feature=feat, ax=ax2)
                fig2.tight_layout()
                fig2.savefig(outdir / f"transition_triggered_{feat.lower()}.png", dpi=300, bbox_inches="tight")

        if pc is not None and len(pc):
            fig3, ax3 = plt.subplots(figsize=(7, 4.5))
            plot_per_cycle_summary(pc, feature="Forward_Velocity", ax=ax3)
            fig3.tight_layout()
            fig3.savefig(outdir / "habituation_forward_velocity.png", dpi=300, bbox_inches="tight")

        print(f"Wrote summaries + figures to {outdir}/")
    except Exception as e:  # noqa: BLE001
        print(f"[warn] plotting skipped ({e}); CSV summaries still written to {outdir}/")


if __name__ == "__main__":
    main()
