# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) and other AI agents when working with code in this repository.

---

## ⚡ Context Sparing Rules (Mandatory)
1. **Windowed / Sliced Reading**: Never view massive files in full. Specify `StartLine` and `EndLine` (30–80 lines) or use targeted `grep_search`.
2. **Large File Warning**:
   - `README_AEROTAXIS_PIPELINE.md` is >620 lines. Read only specific numbered sections.
   - `Snakefile` is >850 lines. Use grep search for specific rules (`rule sam2`, `rule centerline`, `rule curvature`).
   - `extract_temporal_features.py` is >600 lines. Focus on specific functions.
3. **No Heavy Array / Parquet Dumps**: Never print multi-megabyte Parquet DataFrames, raw skeleton coordinates, or 100-point curvature arrays to console. Summarize with `.head(5)` or column lists.
4. **Never Crawl Project Data**: Project directories (`Croppings/`, `*_new/`) contain thousands of crop directories and heavy Parquet tables. Do not perform broad recursive directory sweeps.
5. **Autonomous Subagent Offloading**: Delegate multi-file surveys, literature research, and remote cluster share access (`Z:\...` or `/lisc/...`) to subagents (`research` or `self`).

---

## Project Overview

This is the **Centerline Behavior Annotation & Aerotaxis Pipeline**, the Zimmer Lab framework for high-throughput behavioral quantification of *C. elegans*. It processes single-worm crops (from SimpleWormCropper), performs SAM2 segmentation seeded by DeepLabCut keypoints, extracts 100-point centerline skeletons, computes 5-eigenworm PCA curvature, annotates behavioral states (forward, reversal, turn, coil, Hilbert body bends), and locks all temporal dynamics to global gas-shift protocols (e.g. 21% O₂ ↔ 7% O₂ aerotaxis assays).

---

## Environment & Commands

### 1. Active Environments
- **Local Windows Workstation**:
  `C:\Users\Zim_Admin\Miniforge3\envs\gui_only\python.exe`
- **LISC Cluster**:
  - Environment: `/lisc/data/scratch/neurobiology/zimmer/.conda/envs/autoscope_behaviour_shared`
  - Activation: `conda activate autoscope_behaviour_shared`

### 2. Execution Commands

```powershell
# 1. Dispatch Aerotaxis Pipeline on LISC (auto-detects Croppings or specify folder):
centerline_behavior

# Or specify cropped dataset directory directly:
centerline_behavior "Z:\neurobiology\zimmer\LeonK\rde4_behavior\Croppings"

# 2. Check Live Slurm Status & Controller Logs:
centerline_behavior status "Z:\neurobiology\zimmer\LeonK\rde4_behavior\Croppings"

# 3. Verify Final Deliverables (aerotaxis_results.parquet + analysis/ figures):
centerline_behavior verify "Z:\neurobiology\zimmer\LeonK\rde4_behavior\Croppings"
```

---

## Architecture & Pipeline Flow

The maintained aerotaxis pipeline lives in:
`pipeline_cluster/centerline_pipeline/population_recordings/SAM2_population_aerotaxis/`

### 1. Dataset Preparation (`tool_scripts/`)
- **`rename_tracks.py`**: Normalizes SWC crops to pipeline-standard `track.tif` and `track.txt`.
- **`setup_aerotaxis_dataset.py`**: Creates nested `<rec>_new/` workflow directories, populates symlinks, stamps personal clone path into `config.yaml`, and parses the Alicat `.txt` gas script into the `aerotaxis:` config block.

### 2. Cluster Workflow Execution (`SAM2_population_aerotaxis/`)
- **SAM2 Segmentation (GPU)**: Segments high-contrast binary silhouettes using DLC keypoint bounding prompts.
- **Centerline Skeletonization**: Extracts 100-point smooth 2D spline skeletons with automated head/tail identification.
- **Curvature Analysis (`curvature/`)**: Computes segment angles and projects posture onto a 5-eigenworm PCA space (`1738_20230403_eigenworm_PCA_bodypart_30_to_80.pkl`).
- **Behavioral State Annotation**: Identifies reversal onsets, omega turns, coils, and calculates Hilbert instantaneous body-bend frequency and amplitude.
- **Temporal Feature Extraction (`extract_temporal_features.py`)**: Locks every crop's frames to the global plate clock (`time_imputed_seconds` from `track.txt`), assigns `O2_State`, `Cycle_Index`, and `Time_In_Phase_s`, and computes signed `Forward_Velocity` (mm/s). Outputs `output/temporal_features.csv` per crop.

### 3. Dataset Aggregation & Analysis
- **`create_results_dict_server.py`**: Concatenates all crop tables into a unified `aerotaxis_results.parquet` table.
- **`finalize_aerotaxis_dataset.sh` / `aerotaxis_analysis.py`**: Computes transition-triggered averages, speed spikes, reversal latencies, and exports publication figures to `analysis/`.

---

## Critical Domain Invariants & Gotchas ("Antigens")

1. **The Absolute Global Clock Invariant**:
   - Each worm crop is only a short segment starting at an arbitrary time.
   - **Never use relative frame numbers for gas alignment**. All temporal gas transitions MUST be aligned using `time_imputed_seconds` from `track.txt`.
2. **The Clone Isolation Rule**:
   - Run from developer clone (`LeonK/centerline_behavior_annotation` on `aerotaxis-temporal-pipeline` branch), NEVER the shared lab checkout (`.../autoscope/...`).
   - `setup_aerotaxis_dataset.py` stamps `centerline_repo_path` into `config.yaml` to ensure personal fork fixes take precedence on `sys.path`.
3. **Millimeter vs. Pixel Thresholds (`min_worm_length_mm`)**:
   - `min_worm_length_mm` (default 0.4 mm) is a **junk floor** to discard debris, not a biological size gate. Raising it towards the adult median silently voids thousands of frames.
4. **SWC Parameter Ingestion**:
   - Do NOT hand-tune `fps`, `pixel_size_mm`, or `worm_area` in `config.yaml`. The pipeline automatically extracts them from SWC's `parameters.yaml`.
5. **Camera vs. Gas Start Offset (`t0_offset_s`)**:
   - If camera acquisition starts before or after the mass flow controller script, `t0_offset_s` must reflect this delay (e.g. 15.0s) to keep transition averages aligned.
6. **Cluster Concurrency Limit**:
   - Keep total concurrent Slurm jobs $\le 200$ (e.g., `--folders 4 --jobs 50` or `--folders 20 --jobs 10`).
7. **Slurm Resource Sizing & Waste Prevention (LiSC Audit Invariant)**:
   - Over-allocation on LiSC is heavily audited and depresses FairShare queue priority (Oct 2026 audit: 79% RAM wasted, 76% CPU cores wasted).
   - In `cluster_config.yaml` / pipeline steps, do NOT allocate 256 GB RAM and 40 cores for segmentation tasks. Real measurements show peak consumption of only **13.2 GB RAM** (95% memory waste!) and **8.3 cores** (79% CPU waste) across ~12 hours.
   - Right-size segmentation rules to `--mem=32G` (max 48G), `--cpus-per-task=10` to `12`, and `--time=16:00:00`.
   - Before launching large sweeps or array batches, verify usage on a single worm using `seff <job_id>`.
