# Centerline Behavior Annotation Agent Guide

## Overview
This repository contains the **Centerline Behavior Annotation & Aerotaxis Pipeline**, the Zimmer Lab framework for high-throughput behavioral quantification of *C. elegans*. It processes single-worm crops (produced by SimpleWormCropper), performs SAM2 segmentation seeded by DeepLabCut keypoints, extracts 100-point centerline skeletons, computes 5-eigenworm PCA curvature, annotates behavioral states (forward, reversal, turn, coil, Hilbert body bends), and locks all temporal dynamics to global gas-shift protocols (e.g. 21% O₂ ↔ 7% O₂ aerotaxis assays).

---

## ⚡ Token Efficiency & Context Sparing Rules (Mandatory)
To maximize reasoning capacity and prevent context degradation:
1. **Windowed / Sliced File Reading**: When inspecting Python scripts, Snakefiles, or markdown guides, **always specify line windows (30–80 lines at a time)** or use targeted `grep_search`. Never dump full 500+ line files into context.
2. **Large File Warnings**:
   - `README_AEROTAXIS_PIPELINE.md` is >620 lines. Read only specific numbered sections.
   - `Snakefile` is >850 lines. Use grep search for specific rules (`rule sam2`, `rule centerline`, `rule curvature`).
   - `extract_temporal_features.py` is >600 lines. Focus on specific feature extraction functions.
3. **No Heavy Array, Coordinate, or Parquet Dumps**: Never dump raw skeleton coordinates, 100-point curvature arrays, or full Parquet tables into context. Inspect shapes, `.head(5)`, or column lists.
4. **Never Crawl Remote Dataset Trees**: Dataset folders (`Croppings/`, `*_new/`) contain thousands of crop directories and multi-gigabyte Parquet tables. Never run broad recursive directory sweeps over cluster scratch directories.
5. **Autonomous Subagent Offloading**: Mandatory delegation to subagents (`research` or `self`) for any exploration involving >3 files, remote cluster share access (`Z:\...` or `/lisc/...`), or trial-and-error debugging.

---

## Architecture & Pipeline Flow

The maintained aerotaxis pipeline lives in:
`pipeline_cluster/centerline_pipeline/population_recordings/SAM2_population_aerotaxis/`

### 1. Stage 1: Dataset Preparation (`tool_scripts/`)
- **`rename_tracks.py`**: Normalizes SWC crop directories from `<rec>_track_N.tif` / `<rec>_track_N.txt` to pipeline-standard `track.tif` and `track.txt`.
- **`setup_aerotaxis_dataset.py`**: Creates nested `<rec>_new/` workflow directories, populates symlinks, stamps the developer's personal clone path into `config.yaml`, and automatically parses the Alicat `.txt` gas script into the `aerotaxis:` config block.

### 2. Stage 2: Cluster Workflow Execution (`SAM2_population_aerotaxis/`)
- **SAM2 Segmentation (GPU)**: Uses Segment Anything 2 seeded by DLC keypoint bounding prompts to segment high-contrast binary silhouettes.
- **Centerline Skeletonization**: Thins masks into 100-point smooth 2D spline skeletons with automated head-versus-tail identification.
- **Curvature Analysis (`centerline_behavior_annotation/curvature/`)**: Computes segment angles and projects posture onto a 5-eigenworm PCA space (`1738_20230403_eigenworm_PCA_bodypart_30_to_80.pkl`).
- **Behavioral State Annotation**: Identifies reversal onsets, omega turns, coils, and calculates Hilbert instantaneous body-bend frequency and amplitude.
- **Temporal Feature Extraction (`extract_temporal_features.py`)**: Locks every crop's frames to the global plate clock (`time_imputed_seconds` from `track.txt`), assigns `O2_State`, `Cycle_Index`, and `Time_In_Phase_s`, and computes signed `Forward_Velocity` (mm/s). Outputs `output/temporal_features.csv` per crop.

### 3. Stage 3: Dataset Aggregation & Analysis
- **`create_results_dict_server.py`**: Concatenates all individual crop tables across all plates and genotypes into a unified `aerotaxis_results.parquet` table.
- **`finalize_aerotaxis_dataset.sh` / `aerotaxis_analysis.py`**: Computes transition-triggered speed averages, reversal reaction latencies, aliveness QC filtering, and exports publication figures to `analysis/`.

---

## Execution Environments & Verification

### 1. Execution Environments
- **Local Windows Workstation (Orchestration & Verification)**:
  `C:\Users\Zim_Admin\Miniforge3\envs\gui_only\python.exe`
- **LISC Cluster (Slurm Execution)**:
  - Repository: `/lisc/data/scratch/neurobiology/zimmer/LeonK/centerline_behavior_annotation`
  - Active Branch: `aerotaxis-temporal-pipeline`
  - Conda Environment: `/lisc/data/scratch/neurobiology/zimmer/.conda/envs/autoscope_behaviour_shared`
  - Activation: `conda activate autoscope_behaviour_shared`

### 2. Pipeline Execution Commands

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

## Critical Domain Invariants ("Antigens")

1. **The Absolute Global Clock Invariant**:
   - Each worm crop is only a short segment of the overall experiment starting at an arbitrary time.
   - **Never use relative crop frame numbers for gas alignment**. All temporal gas transitions MUST be aligned using `time_imputed_seconds` from `track.txt`.
2. **The Clone Isolation Rule**:
   - Active development occurs on `LeonK`'s personal clone (`aerotaxis-temporal-pipeline` branch).
   - **Never run code from the shared lab directory** (`/lisc/.../autoscope/...`).
   - The setup script stamps `centerline_repo_path` into `config.yaml` to ensure Python `sys.path` loads the personal fork before any environment-installed packages.
3. **Millimeter vs. Pixel Thresholds (`min_worm_length_mm`)**:
   - `min_worm_length_mm` (default 0.4 mm) is converted to pixels dynamically per recording using SWC's `pixel_size_mm`.
   - It is a **junk floor** to discard debris, not a biological size gate. Raising it towards the adult median silently voids thousands of frames and causes `annotate_reversals` crashes.
4. **SWC Parameter Ingestion**:
   - Do NOT hand-tune `fps`, `pixel_size_mm`, or `worm_area` in `config.yaml`. The pipeline automatically extracts them from the cropper's `parameters.yaml`.
5. **Camera vs. Gas Start Offset (`t0_offset_s`)**:
   - If the camera acquisition started before or after the Alicat mass flow controller script was triggered, `t0_offset_s` must reflect this delay (e.g. 15.0s) to keep transition-triggered averages razor-sharp.
6. **Cluster Parallelism Ceiling**:
   - Keep total concurrent Slurm jobs $\le 200$ (e.g., `--folders 4 --jobs 50` or `--folders 20 --jobs 10`) to avoid flooding the cluster queue.
7. **Slurm Resource Sizing & Waste Prevention (LiSC Audit Invariant)**:
   - Over-allocation on LiSC is heavily audited and depresses FairShare queue priority (Oct 2026 audit: 79% RAM wasted, 76% CPU cores wasted).
   - In `cluster_config.yaml` / pipeline steps, do NOT allocate 256 GB RAM and 40 cores for segmentation tasks. Real measurements show peak consumption of only **13.2 GB RAM** (95% memory waste!) and **8.3 cores** (79% CPU waste) across ~12 hours.
   - Right-size segmentation rules to `--mem=32G` (max 48G), `--cpus-per-task=10` to `12`, and `--time=16:00:00`.
   - Before launching large sweeps or array batches, verify usage on a single worm using `seff <job_id>`.

---

## Deliverables & Output Schema

The finalized dataset produces `aerotaxis_results.parquet` with the following authoritative schema:
- `Condition`: Experimental grouping key (Genotype)
- `Genotype`, `Plate`, `Recording`, `Crop_ID`
- `Frame`, `Time_Seconds`: Absolute plate clock
- `O2_State`: Current gas condition (`7pct_O2`, `21pct_O2`, `pre_protocol`, `post_protocol`)
- `Cycle_Index`: Repeating pulse/return cycle counter (for habituation analyses)
- `Time_In_Phase_s`: Time elapsed since the most recent gas transition
- `Forward_Velocity`: Signed speed in mm/s (negative during reversals)
- `Reversal_Active`, `Turn_Active`, `Reversal_Onset`
- `Bend_Frequency` (Hz), `Bend_Amplitude`
- `Occluded`: 1 if worm was lost or occluded (from SWC ledger), 0 if clean
- `X_mm`, `Y_mm`: Absolute arena coordinates for spatial trajectory QC
