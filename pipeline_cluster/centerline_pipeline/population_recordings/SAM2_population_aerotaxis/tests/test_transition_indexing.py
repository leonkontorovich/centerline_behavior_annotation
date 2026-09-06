"""
Per-crop lookup into the gas-transition table.

`reversal_reaction` and `transition_triggered_average` used to re-filter the GLOBAL transition
table once per crop (three full boolean scans + three intermediate frames each). They now index it
once. These tests pin the two behaviours that matters: the lookup must agree with the old
equality-filter semantics, and a recording that never changes gas state must yield no rows rather
than raising.
"""
import importlib.util
from pathlib import Path

import numpy as np
import pandas as pd

_MOD = (Path(__file__).resolve().parents[1] / "toolscripts" / "utils" / "aerotaxis_analysis.py")
_spec = importlib.util.spec_from_file_location("aerotaxis_analysis", _MOD)
aa = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(aa)


def _df(n=600, alternate=True, ncrops=3):
    """Frames for a few crops; gas state flips every 30 s when `alternate`."""
    out = []
    for crop in range(ncrops):
        f = np.arange(n)
        t = f / 10.0
        state = (np.where(((t // 30).astype(int) % 2) == 1, "21pct_O2", "7pct_O2")
                 if alternate else np.full(n, "7pct_O2", dtype=object))
        out.append(pd.DataFrame({
            "Condition": "A", "Recording": "r0", "Crop_ID": f"c{crop}",
            "Frame": f, "Time_Seconds": t, "O2_State": state,
            "Forward_Velocity": np.zeros(n), "Reversal_Onset": np.zeros(n, dtype=int),
        }))
    return pd.concat(out, ignore_index=True)


def test_index_matches_the_equality_filter_it_replaces():
    trans = aa.find_transitions(_df())
    by_crop, empty = aa._index_transitions_by_crop(trans)

    for keys, _ in _df().groupby(aa.GROUP_KEYS, sort=False):
        key = keys if isinstance(keys, tuple) else (keys,)
        # the old per-crop filter, verbatim
        expected = trans
        for k, v in zip(aa.GROUP_KEYS, key):
            expected = expected[expected[k] == v]
        got = by_crop.get(key, empty)
        pd.testing.assert_frame_equal(got.reset_index(drop=True),
                                      expected.reset_index(drop=True))


def test_recording_with_no_gas_transition_yields_no_rows_instead_of_raising():
    """find_transitions returns a column-less frame when no crop ever changes state; the old
    per-crop filter raised KeyError('Condition') on it."""
    df = _df(alternate=False)
    trans = aa.find_transitions(df)
    assert trans.empty

    by_crop, empty = aa._index_transitions_by_crop(trans)
    assert by_crop == {}
    assert list(empty.columns) == aa.TRANSITION_COLUMNS

    assert len(aa.transition_triggered_average(df, feature="Forward_Velocity")) == 0
    assert len(aa.reversal_reaction(df, to_state="21pct_O2")) == 0
