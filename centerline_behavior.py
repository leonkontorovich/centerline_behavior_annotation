#!/usr/bin/env python3
"""
Centerline Behavior Pipeline Runner ('centerline_behavior')
===========================================================

Automates aerotaxis / O2-shift behavioral analysis on LISC cluster:
  1. Standardizes SWC crop filenames via rename_tracks.py.
  2. Sets up nested *_new folders and configures gas protocol via setup_aerotaxis_dataset.py.
  3. Dispatches the multi-workflow Slurm array controller (run_aerotaxis_population_pipeline.sh)
     with --finalize to automatically build the tidy aerotaxis_results.parquet table and analysis figures.
  4. Monitors live Slurm execution and verifies deliverables.

Usage:
  centerline_behavior [dataset_folder] [--gas-script PATH] [--folders NUM] [--jobs NUM] [--pulse-state STATE]
  centerline_behavior status [dataset_folder]
  centerline_behavior verify [dataset_folder]
"""

import os
import sys
import argparse
import subprocess
from pathlib import Path
from typing import Optional, Dict, Any, List

SCRATCH_WIN_ROOT = Path(r"Z:\neurobiology\zimmer")
SCRATCH_LINUX_ROOT = "/lisc/data/scratch/neurobiology/zimmer"
CLUSTER_SSH_HOST = "lisc"
CLUSTER_CENTERLINE_REPO = f"{SCRATCH_LINUX_ROOT}/LeonK/centerline_behavior_annotation"
CLUSTER_ENV = f"{SCRATCH_LINUX_ROOT}/.conda/envs/autoscope_behaviour_shared"
DEFAULT_CROPPINGS_ROOT = SCRATCH_WIN_ROOT / "LeonK" / "rde4_behavior" / "Croppings"
DEFAULT_GAS_SCRIPT = DEFAULT_CROPPINGS_ROOT / "7_21_gasscript.txt"


def win_to_linux_path(win_path: Path) -> str:
    """Convert Windows scratch path to cluster Linux path."""
    p_str = str(win_path).replace("\\", "/")
    if p_str.lower().startswith("z:/neurobiology/zimmer"):
        return SCRATCH_LINUX_ROOT + p_str[len("z:/neurobiology/zimmer"):]
    if "//samba.lisc.univie.ac.at/scratch/neurobiology/zimmer" in p_str:
        idx = p_str.find("/neurobiology/zimmer")
        return SCRATCH_LINUX_ROOT + p_str[idx + len("/neurobiology/zimmer"):]
    if p_str.startswith("/lisc/"):
        return p_str
    return p_str


def run_ssh_cmd(cmd: str, check: bool = True) -> subprocess.CompletedProcess:
    """Run remote command on LISC cluster using OpenSSH."""
    full_cmd = ["ssh", CLUSTER_SSH_HOST, cmd]
    res = subprocess.run(full_cmd, capture_output=True, text=True)
    if check and res.returncode != 0:
        raise RuntimeError(f"Remote command failed (code {res.returncode}): {res.stderr.strip()}")
    return res


def find_latest_croppings_folder() -> Path:
    """Find the default croppings dataset folder."""
    if DEFAULT_CROPPINGS_ROOT.exists():
        return DEFAULT_CROPPINGS_ROOT
    raise FileNotFoundError(f"Croppings root not found: {DEFAULT_CROPPINGS_ROOT}")


def locate_gas_script(dataset_dir: Path, user_script: Optional[str] = None) -> Path:
    """Locate the Alicat gas script for the dataset."""
    if user_script:
        p = Path(user_script)
        if p.exists():
            return p

    # Look inside dataset directory
    txt_candidates = list(dataset_dir.glob("*gas*.txt")) + list(dataset_dir.glob("*.txt"))
    for c in txt_candidates:
        if not c.name.startswith(".") and "summary" not in c.name.lower() and "log" not in c.name.lower():
            return c

    if DEFAULT_GAS_SCRIPT.exists():
        return DEFAULT_GAS_SCRIPT

    raise FileNotFoundError(f"No valid Alicat gas script found in {dataset_dir} or {DEFAULT_GAS_SCRIPT}")


def run_pipeline(dataset_dir: Path, gas_script_path: Path, folders: int = 4, jobs: int = 50, pulse_state: str = "21pct_O2"):
    """Execute complete centerline aerotaxis pipeline on LISC."""
    dataset_linux = win_to_linux_path(dataset_dir)
    gas_linux = win_to_linux_path(gas_script_path)

    print("================================================================")
    print("       CENTERLINE BEHAVIOR PIPELINE: DISPATCHING ON LISC       ")
    print("================================================================")
    print(f"Dataset (Win):   {dataset_dir}")
    print(f"Dataset (LISC):  {dataset_linux}")
    print(f"Gas Script:      {gas_linux}")
    print(f"Concurrency:     {folders} folders × {jobs} jobs")
    print(f"Pulse State:     {pulse_state}")
    print("----------------------------------------------------------------")

    remote_cmd = f"""
export CONDA_PREFIX={CLUSTER_ENV}
export PATH="$CONDA_PREFIX/bin:$PATH"
cd "{dataset_linux}"

echo "[1/3] Standardizing track filenames (rename_tracks.py)..."
python "{CLUSTER_CENTERLINE_REPO}/pipeline_cluster/centerline_pipeline/tool_scripts/rename_tracks.py" "$PWD"

echo "[2/3] Setting up dataset & populating gas protocol (setup_aerotaxis_dataset.py)..."
python "{CLUSTER_CENTERLINE_REPO}/pipeline_cluster/centerline_pipeline/tool_scripts/setup_aerotaxis_dataset.py" "$PWD" "{gas_linux}"

echo "[3/3] Submitting Slurm controller with --finalize..."
bash "{CLUSTER_CENTERLINE_REPO}/pipeline_cluster/centerline_pipeline/population_recordings/SAM2_population_aerotaxis/bash_scripts/run_aerotaxis_population_pipeline.sh" \\
    --folders {folders} --jobs {jobs} --finalize --pulse_state {pulse_state}
"""

    res = run_ssh_cmd(remote_cmd)
    print(res.stdout)
    print("================================================================")
    print("Pipeline successfully launched!")
    print(f"Check live progress: centerline_behavior status \"{dataset_dir}\"")
    print(f"Verify deliverables: centerline_behavior verify \"{dataset_dir}\"")
    print("================================================================")


def check_status(dataset_dir: Path):
    """Check live status of the running pipeline."""
    res = run_ssh_cmd("squeue -u $USER -o '%.10i %.14j %.8T %.10M %.8m %.4C %R' | grep -E 'snake_|sam2|dlc|centerline|finalize'")
    active_jobs = [line.strip() for line in res.stdout.splitlines() if line.strip()]

    # Find latest controller log
    controller_logs = list(dataset_dir.glob("controller_*.log"))
    tail = ""
    if controller_logs:
        latest_log = max(controller_logs, key=lambda p: p.stat().st_mtime)
        try:
            with open(latest_log, "r", errors="ignore") as f:
                lines = f.readlines()
                tail = "".join(lines[-20:])
        except Exception:
            pass

    print(f"\nDataset:     {dataset_dir.name}")
    print(f"Active Jobs: {len(active_jobs)}")
    for j in active_jobs:
        print(f"  {j}")
    if tail:
        print("\n--- Latest Controller Log ---")
        print(tail)


def verify_outputs(dataset_dir: Path) -> Dict[str, Any]:
    """Verify centerline behavior deliverables."""
    parquet = dataset_dir / "aerotaxis_results.parquet"
    parquet_v2 = dataset_dir / "aerotaxis_results_v2.parquet"
    analysis_dir = dataset_dir / "analysis"
    new_folders = list(dataset_dir.glob("*_new"))

    has_parquet = (parquet.exists() and parquet.stat().st_size > 0) or (parquet_v2.exists() and parquet_v2.stat().st_size > 0)
    has_analysis = analysis_dir.exists() and any(analysis_dir.iterdir())

    return {
        "Cropping folders (_new)": len(new_folders),
        "Combined Tidy Parquet (aerotaxis_results.parquet)": has_parquet,
        "Analysis Directory & Figures (analysis/)": has_analysis,
    }


def main():
    parser = argparse.ArgumentParser(description="Centerline Behavior Pipeline Runner ('centerline_behavior')")
    subparsers = parser.add_subparsers(dest="command")

    # default or run
    parser.add_argument("dataset_folder", nargs="?", default=None, help="Folder containing cropped recordings")
    parser.add_argument("--gas-script", default=None, help="Path to Alicat gas script .txt")
    parser.add_argument("--folders", type=int, default=4, help="Max concurrent recordings (default: 4)")
    parser.add_argument("--jobs", type=int, default=50, help="Max parallel jobs per workflow (default: 50)")
    parser.add_argument("--pulse-state", default="21pct_O2", help="Gas state for reversal analysis")

    # status
    p_stat = subparsers.add_parser("status", help="Check live status of the pipeline")
    p_stat.add_argument("dataset_folder", nargs="?", default=None, help="Dataset folder")

    # verify
    p_ver = subparsers.add_parser("verify", help="Verify deliverables")
    p_ver.add_argument("dataset_folder", nargs="?", default=None, help="Dataset folder")

    if len(sys.argv) > 1 and sys.argv[1] == "status":
        folder = Path(sys.argv[2]) if len(sys.argv) > 2 else find_latest_croppings_folder()
        check_status(folder)
        return
    elif len(sys.argv) > 1 and sys.argv[1] == "verify":
        folder = Path(sys.argv[2]) if len(sys.argv) > 2 else find_latest_croppings_folder()
        v = verify_outputs(folder)
        print(f"\nCenterline Deliverables for: {folder.name}")
        for k, ok in v.items():
            print(f"  {k:<50} : {'[OK]' if ok else '[MISSING / PENDING]'}")
        return

    args, _ = parser.parse_known_args()
    target_folder = Path(args.dataset_folder) if args.dataset_folder else find_latest_croppings_folder()
    gas_script = locate_gas_script(target_folder, args.gas_script)

    run_pipeline(target_folder, gas_script, args.folders, args.jobs, args.pulse_state)


if __name__ == "__main__":
    main()
