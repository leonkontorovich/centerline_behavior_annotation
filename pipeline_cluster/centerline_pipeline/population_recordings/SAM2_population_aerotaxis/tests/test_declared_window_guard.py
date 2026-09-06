"""
The frozen QC windows in create_results_dict_server must be VERIFIED against the recorded gas
state, not trusted.

The declared estimand windows are frozen absolute-clock constants (p_start = 240 + i*90) so the
estimand cannot drift between datasets. That silently assumes the default protocol
(t0_offset_s = 0, 240 s baseline, 90 s cycle). A dataset with a different Alicat gas script, or a
camera/MFC start offset, puts the "21 % peak" window inside 7 % O2 - inverting the reported O2
response with nothing raised anywhere. These tests pin the guard that catches that.
"""
import importlib.util
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

_MOD_PATH = (Path(__file__).resolve().parents[1]
             / "toolscripts" / "utils" / "create_results_dict_server.py")
_spec = importlib.util.spec_from_file_location("create_results_dict_server", _MOD_PATH)
crd = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(crd)

BASELINE_S, CYCLE_S, PULSE_S = 240.0, 90.0, 30.0


def _tidy(shift_s=0.0, n_pulses=6, fps=10.0):
    """Frames on the absolute clock. The gas state is labelled from the TRUE protocol, shifted by
    `shift_s` - i.e. what extract_temporal_features would emit for a recording whose gas script
    started late (t0_offset_s = shift_s)."""
    t = np.arange(0.0, BASELINE_S + n_pulses * CYCLE_S, 1.0 / fps)
    protocol_t = t - shift_s
    state = np.full(t.shape, "7pct_O2", dtype=object)
    for i in range(n_pulses):
        lo = BASELINE_S + i * CYCLE_S
        state[(protocol_t >= lo) & (protocol_t < lo + PULSE_S)] = "21pct_O2"
    state[protocol_t < 0] = "7pct_O2"
    return pd.DataFrame({"Time_Seconds": t, "O2_State": state})


def _frozen_windows(tidy, n_pulses=6):
    """The frozen absolute-clock windows exactly as `collect` builds them."""
    in7 = np.zeros(len(tidy), dtype=bool)
    in21 = np.zeros(len(tidy), dtype=bool)
    for i in range(n_pulses):
        ps, pe = BASELINE_S + i * CYCLE_S, BASELINE_S + PULSE_S + i * CYCLE_S
        in7 |= (tidy["Time_Seconds"] >= ps - 30.0) & (tidy["Time_Seconds"] < ps)
        in21 |= (tidy["Time_Seconds"] >= pe - 10.0) & (tidy["Time_Seconds"] < pe)
    return in7, in21


def test_guard_passes_on_the_default_protocol():
    """This is the real rde4 configuration (t0_offset_s = 0, 240 s baseline, 90 s cycle), which the
    frozen windows were written for - the guard must not cry wolf on it."""
    tidy = _tidy(shift_s=0.0)
    in7, in21 = _frozen_windows(tidy)
    crd.check_declared_windows_match_gas_state(tidy, in7, in21)   # must not raise


def test_guard_fires_when_the_gas_script_is_offset():
    """A 45 s camera/MFC offset drags the frozen 'peak' window off the pulse. Without the guard the
    21 % mean would silently be computed from 7 % O2 frames."""
    tidy = _tidy(shift_s=45.0)
    in7, in21 = _frozen_windows(tidy)
    with pytest.raises(SystemExit, match="gas phase|O2_State"):
        crd.check_declared_windows_match_gas_state(tidy, in7, in21)


def test_guard_fires_when_both_windows_land_in_one_phase():
    """Degenerate case: a protocol where the frozen windows cannot separate baseline from peak."""
    tidy = _tidy(shift_s=0.0)
    tidy["O2_State"] = "7pct_O2"          # e.g. the pulse never fired
    in7, in21 = _frozen_windows(tidy)
    with pytest.raises(SystemExit, match="same gas phase"):
        crd.check_declared_windows_match_gas_state(tidy, in7, in21)


def test_guard_is_inert_without_a_gas_state_column():
    """Older tables that predate O2_State must still be processable."""
    tidy = _tidy().drop(columns=["O2_State"])
    in7, in21 = _frozen_windows(tidy)
    crd.check_declared_windows_match_gas_state(tidy, in7, in21)   # must not raise
