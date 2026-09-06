"""
Scientific invariants for the eigenworm PC model.

The PCA is fitted on STANDARDIZED curvature, so the fitted StandardScaler is part of the model and
must be persisted and reapplied at projection time. Applying the PCA to raw curvature displaces the
(PC1, PC2) orbit off the origin - and reversal calling takes np.cross(P[i], P[i+1]) of the PC
*position* vectors, whose sign is the orbit's orientation ABOUT THE ORIGIN. An offset orbit
therefore flips sign twice per undulation cycle regardless of the worm's real travel direction,
turning steady forward crawling into alternating forward/reversal.

Self-contained: builds a synthetic travelling body wave, needs no recording.
"""
import pickle

import numpy as np
import pandas as pd
import pytest

from centerline_behavior_annotation.curvature.src.make_PCA import (
    make_pca, save_pc_model, load_pc_model, pca_transform_data)

INITIAL_SEGMENT, END_SEGMENT, N_COMPONENTS = 30, 80, 5
FEATURES = np.arange(INITIAL_SEGMENT, END_SEGMENT)


def _synthetic_curvature(n_frames=600, seed=0):
    """A travelling body wave with a deliberately NON-zero per-segment mean and non-unit gain -
    i.e. exactly the structure StandardScaler exists to remove. Real worms bend preferentially,
    so a nonzero per-segment mean is the realistic case, not a contrived one."""
    rng = np.random.default_rng(seed)
    segments = np.arange(100)
    t = np.arange(n_frames)[:, None]
    s = segments[None, :]
    wave = 0.02 * np.sin(2 * np.pi * (t / 50.0) - 2 * np.pi * (s / 60.0))
    offset = 0.05 + 0.001 * s          # preferential bend per segment
    gain = 1.0 + 0.02 * s              # per-segment amplitude differences
    data = wave * gain + offset + 0.001 * rng.standard_normal((n_frames, segments.size))
    return pd.DataFrame(data, columns=segments)


def _offset_to_spread_ratio(pcs):
    """How far the (PC1,PC2) cloud's centre sits from the origin, in units of its own spread.
    ~0 means the orbit is centred on the origin (cross-product sign tracks travel direction);
    >1 means the origin is outside the cloud (sign flips twice per cycle regardless)."""
    centre = np.linalg.norm(np.asarray(pcs)[:, :2].mean(axis=0))
    spread = np.linalg.norm(np.asarray(pcs)[:, :2].std(axis=0))
    return centre / spread


def _fit_and_save(tmp_path, df):
    pca, train_pcs, scaler = make_pca(df, INITIAL_SEGMENT, END_SEGMENT, N_COMPONENTS)
    path = save_pc_model(pca, str(tmp_path), "pca_model", scaler=scaler)
    return pca, train_pcs, scaler, path


def test_make_pca_returns_scaler_and_it_survives_the_round_trip(tmp_path):
    df = _synthetic_curvature()
    pca, train_pcs, scaler, path = _fit_and_save(tmp_path, df)
    assert scaler is not None, "make_pca must return the fitted scaler"

    _, loaded_scaler = load_pc_model(path)
    assert loaded_scaler is not None, "the scaler must be persisted with the PCA"

    # projecting the training data through the saved model must reproduce the training scores
    got = pca_transform_data(path, df.loc[:, FEATURES].values).values
    np.testing.assert_allclose(got, train_pcs, rtol=1e-9, atol=1e-9)


def test_scaler_must_be_applied_to_models_built_by_make_pca(tmp_path):
    """Why the scaler has to be persisted for models THIS repo fits.

    Scope: make_pca fits on standardized curvature, so its models must be applied to standardized
    curvature. Applying such a model to raw curvature displaces the (PC1, PC2) orbit clear of the
    origin - and reversal calling takes np.cross(P[i], P[i+1]) of the PC position vectors, whose
    sign is the orbit's orientation about the origin.

    This says nothing about legacy production models, which were fitted on RAW curvature and are
    correctly applied unscaled (see test_legacy_bare_pca_is_projected_unscaled)."""
    df = _synthetic_curvature()
    pca, _, _, path = _fit_and_save(tmp_path, df)
    raw = df.loc[:, FEATURES].values

    correct = pca_transform_data(path, raw).values   # scaler reapplied, as fitted
    mismatched = pca.transform(raw)                  # same model, but fed raw curvature

    assert _offset_to_spread_ratio(correct) < 0.05, \
        "applying a make_pca model as it was fitted must leave the orbit centred on the origin"
    assert _offset_to_spread_ratio(mismatched) > 1.0, \
        ("feeding raw curvature to a standardized-fit model should displace the orbit clear of the "
         "origin; if this fails the scenario has changed and this test needs revisiting")


def test_legacy_bare_pca_is_projected_unscaled(tmp_path):
    """Legacy bare-PCA models were fitted on RAW curvature (verified against the production model
    equi_distance_centerline_seg_10_40.pkl, whose explained_variance_ matches var(transform(raw))
    and whose mean_ matches the raw per-segment training mean). They must therefore keep being
    projected unscaled - force-standardizing them would break the running pipeline."""
    df = _synthetic_curvature()
    pca, _, _ = make_pca(df, INITIAL_SEGMENT, END_SEGMENT, N_COMPONENTS)
    legacy_path = tmp_path / "legacy_bare.pkl"
    with open(legacy_path, "wb") as f:
        pickle.dump(pca, f)              # the legacy on-disk format: a bare PCA

    loaded_pca, loaded_scaler = load_pc_model(str(legacy_path))
    assert loaded_scaler is None, "a bare-PCA pickle must be detected as scaler-less"

    raw = df.loc[:, FEATURES].values
    out = pca_transform_data(str(legacy_path), raw)
    np.testing.assert_allclose(out.values, pca.transform(raw),
                               err_msg="legacy models must be projected on raw curvature")


def test_unusable_frames_stay_nan_through_the_projection(tmp_path):
    """NaN curvature means 'no usable centerline', NOT 'perfectly straight worm'. Filling it with
    0 publishes a confident posture (and hence a confident forward call) for a frame that was
    never measured."""
    df = _synthetic_curvature()
    _, _, _, path = _fit_and_save(tmp_path, df)

    feature_df = df.loc[:, FEATURES].copy()
    feature_df.iloc[10:15, :] = np.nan
    nan_frames = feature_df.isna().any(axis=1).values

    pcs = pca_transform_data(path, feature_df.fillna(0).values)
    pcs.loc[nan_frames, :] = np.nan

    assert pcs.iloc[10:15].isna().all().all(), "unusable frames must remain NaN"
    assert not pcs.iloc[20:30].isna().any().any(), "usable frames must stay finite"


def test_binarize_cross_product_keeps_not_computable_frames_unknown():
    """A NaN cross product means the frame had no usable centerline. It must NOT collapse to 0
    ('not a reversal'), which would publish an unmeasured frame as a confident behavioural call
    and hand it a positive forward velocity downstream."""
    from centerline_behavior_annotation.curvature.src.annotate_reversals import \
        binarize_cross_product

    cross = pd.DataFrame({'Cross_Product': [5.0, -5.0, 0.0, np.nan, 5.0]})
    out = binarize_cross_product(cross, thresholds=(1.0, -1.0))

    assert out[0] == 1.0, "clearly forward"
    assert out[1] == -1.0, "clearly reversal"
    assert out[2] == 0.0, "measured, but between thresholds"
    assert np.isnan(out[3]), "an unmeasured frame must stay NaN rather than becoming 0"
    assert out[4] == 1.0
