#!/usr/bin/env python3
"""
Generate publication-quality static PNG figures for embedding into markdown reports.
"""
import sys
import argparse
from pathlib import Path
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches

STRAIN_PALETTE = {
    "N2": "#7FB3D5",
    "rde-4(db2038)": "#D3928F",
    "mut-16(pk710)": "#408468",
    "npr-1(ad609)": "#3A75A4",
    "rde-4(db2039); npr-1(ad609)": "#D55E00",
}

CONDITION_ORDER = [
    "N2",
    "rde-4(db2038)",
    "mut-16(pk710)",
    "npr-1(ad609)",
    "rde-4(db2039); npr-1(ad609)",
]

plt.rcParams.update({
    "font.family": "sans-serif",
    "font.sans-serif": ["Arial", "Helvetica", "DejaVu Sans"],
    "figure.dpi": 300,
    "savefig.dpi": 300,
    "axes.edgecolor": "#333333",
    "axes.linewidth": 1.2,
    "axes.labelsize": 10.5,
    "axes.labelweight": "bold",
    "axes.titlesize": 11.5,
    "axes.titleweight": "bold",
    "xtick.labelsize": 9.5,
    "ytick.labelsize": 9.5,
})

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("parquet", nargs="?", default="aerotaxis_results.parquet",
                    help="Path to the pipeline's aerotaxis_results.parquet")
    ap.add_argument("--outdir", default=None,
                    help="Directory for the output PNGs (default: <parquet parent>/analysis)")
    args = ap.parse_args()
    parquet_path = Path(args.parquet).resolve()
    outdir = Path(args.outdir).resolve() if args.outdir else parquet_path.parent / "analysis"
    outdir.mkdir(parents=True, exist_ok=True)

    df = pd.read_parquet(
        parquet_path,
        columns=[
            "Condition", "Recording", "Crop_ID", "Time_Seconds",
            "O2_State", "Cycle_Index", "Time_In_Phase_s", "Forward_Velocity",
            "Reversal_Active", "Turn_Active", "Bend_Frequency", "Occluded"
        ]
    )
    df = df[df["Occluded"] == 0].copy()
    df["_abs_speed"] = df["Forward_Velocity"].abs()
    df["_fwd_run_speed"] = df["Forward_Velocity"].where(
        (df["Reversal_Active"] == 0) & (df["Turn_Active"] == 0) & (df["Forward_Velocity"] > 0), np.nan
    )
    
    # ----------------------------------------------------
    # Fig 1: Continuous Timeline for npr-1 vs rde-4;npr-1
    # ----------------------------------------------------
    sub_ts = df[(df["Time_Seconds"] >= 0) & (df["Time_Seconds"] <= 1080) & df["Condition"].isin(["npr-1(ad609)", "rde-4(db2039); npr-1(ad609)"])].copy()
    sub_ts["time_bin"] = (sub_ts["Time_Seconds"] // 3) * 3
    sub_ts["time_min"] = sub_ts["time_bin"] / 60.0
    
    # Two-stage aggregation so the SEM ribbon reflects BIOLOGICAL replicates (plates/Recordings),
    # not autocorrelated frames: average within each plate x time-bin first, then take the mean and
    # SEM ACROSS plates. Pooling raw frames understated the SEM by ~sqrt(frames/plates) (10-30x).
    per_plate = sub_ts.groupby(["Condition", "time_bin", "time_min", "Recording"], observed=True).agg({
        "_fwd_run_speed": "mean",
        "_abs_speed": "mean",
        "Bend_Frequency": "mean",
        "O2_State": "first",
    }).reset_index()
    ts_agg = per_plate.groupby(["Condition", "time_bin", "time_min"], observed=True).agg({
        "_fwd_run_speed": ["mean", "sem"],
        "_abs_speed": ["mean", "sem"],
        "Bend_Frequency": ["mean", "sem"],
        "O2_State": "first"
    }).reset_index()
    ts_agg.columns = [f"{c[0]}_{c[1]}" if c[1] else c[0] for c in ts_agg.columns]
    
    fig, (ax1, ax2, ax3) = plt.subplots(3, 1, figsize=(11, 6.5), sharex=True)
    
    # Pulses
    state_s = sub_ts.groupby("time_bin", observed=True)["O2_State"].first()
    t_bins = state_s.index.to_numpy() / 60.0
    st_vals = state_s.to_numpy()
    
    pulse_ranges = []
    in_p = False
    p_start = 0.0
    for t, s in zip(t_bins, st_vals):
        if s == "21pct_O2" and not in_p:
            in_p = True
            p_start = t
        elif s != "21pct_O2" and in_p:
            in_p = False
            pulse_ranges.append((p_start, t))
    if in_p:
        pulse_ranges.append((p_start, t_bins[-1]))
        
    for c_name, color, label in [("npr-1(ad609)", "#3A75A4", "npr-1(ad609)"), ("rde-4(db2039); npr-1(ad609)", "#D55E00", "rde-4(db2039); npr-1(ad609)")]:
        c_sub = ts_agg[ts_agg["Condition"] == c_name].sort_values("time_min")
        t = c_sub["time_min"]
        
        # Panel 1: Run speed
        y1, sem1 = c_sub["_fwd_run_speed_mean"], c_sub["_fwd_run_speed_sem"]
        ax1.plot(t, y1, color=color, linewidth=1.8, label=label)
        ax1.fill_between(t, y1 - sem1, y1 + sem1, color=color, alpha=0.2)
        
        # Panel 2: Crawling speed
        y2, sem2 = c_sub["_abs_speed_mean"], c_sub["_abs_speed_sem"]
        ax2.plot(t, y2, color=color, linewidth=1.8, label=label)
        ax2.fill_between(t, y2 - sem2, y2 + sem2, color=color, alpha=0.2)
        
        # Panel 3: Bend frequency
        y3, sem3 = c_sub["Bend_Frequency_mean"], c_sub["Bend_Frequency_sem"]
        ax3.plot(t, y3, color=color, linewidth=1.8, label=label)
        ax3.fill_between(t, y3 - sem3, y3 + sem3, color=color, alpha=0.2)
        
    for ax in [ax1, ax2, ax3]:
        for s_t, e_t in pulse_ranges:
            ax.axvspan(s_t, e_t, color="#FDE8E8", alpha=0.8, zorder=0)
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
        ax.yaxis.grid(True, linestyle=":", alpha=0.5, color="#999999")
        
    ax1.set_ylabel("Run Speed\n(mm/s)")
    ax2.set_ylabel("Crawling Speed\n(mm/s)")
    ax3.set_ylabel("Bend Frequency\n(Hz)")
    ax3.set_xlabel("Recording Time (minutes)")
    ax3.set_xlim(0, 18)
    
    pulse_patch = mpatches.Patch(facecolor="#FDE8E8", edgecolor="#E74C3C", alpha=0.8, label="21% O2 Pulse")
    handles, labels = ax1.get_legend_handles_labels()
    handles.append(pulse_patch)
    labels.append("21% O2 Pulse")
    fig.legend(handles, labels, loc="upper center", bbox_to_anchor=(0.5, 1.02), ncol=3, frameon=False, fontsize=10)
    fig.suptitle("Continuous Whole-Assay Locomotor Timeline (npr-1 vs rde-4;npr-1)", fontweight="bold", fontsize=12, y=1.06)
    fig.tight_layout()
    
    fig1_path = outdir / "npr1_speed_timeline_continuous.png"
    fig.savefig(fig1_path, dpi=300, bbox_inches="tight")
    plt.close(fig)
    print(f"[OK] Saved {fig1_path}")
    
    # ----------------------------------------------------
    # Fig 2: 2x2 Factorial Epistasis Reaction Norms
    # ----------------------------------------------------
    plate_df = df[df["O2_State"].isin(["7pct_O2", "21pct_O2"])].groupby(["Condition", "Recording", "O2_State"], observed=True).agg({
        "_fwd_run_speed": "mean",
        "_abs_speed": "mean",
        "Bend_Frequency": "mean",
        "Reversal_Active": "mean"
    }).reset_index()
    
    piv_fwd = plate_df.pivot(index=["Condition", "Recording"], columns="O2_State", values="_fwd_run_speed").reset_index()
    piv_fwd["delta_speed"] = piv_fwd["21pct_O2"] - piv_fwd["7pct_O2"]
    
    piv_freq = plate_df.pivot(index=["Condition", "Recording"], columns="O2_State", values="Bend_Frequency").reset_index()
    
    fig, axes = plt.subplots(1, 4, figsize=(14, 3.8))
    panels = [
        (axes[0], piv_fwd, "7pct_O2", "Baseline 7% O2: Run Speed", "Run Speed (mm/s)"),
        (axes[1], piv_fwd, "21pct_O2", "Pulse 21% O2: Run Speed", "Run Speed (mm/s)"),
        (axes[2], piv_fwd, "delta_speed", "Speed Surge Δ (21% - 7%)", "Δ Run Speed (mm/s)"),
        (axes[3], piv_freq, "7pct_O2", "Baseline 7% O2: Bend Freq", "Bend Frequency (Hz)")
    ]
    
    mapping = {
        "N2": (-0.08, 0, "#7FB3D5"),
        "rde-4(db2038)": (0.08, 0, "#D3928F"),
        "npr-1(ad609)": (-0.08, 1, "#3A75A4"),
        "rde-4(db2039); npr-1(ad609)": (0.08, 1, "#D55E00"),
    }
    
    for ax, data_df, col_name, title, ylabel in panels:
        means = data_df.groupby("Condition", observed=True)[col_name].mean()
        sems = data_df.groupby("Condition", observed=True)[col_name].sem()
        
        # Plot individual plate dots
        for cond, (shift, x_bg, pt_color) in mapping.items():
            pts = data_df[data_df["Condition"] == cond][col_name].dropna().values
            jitter = (np.random.RandomState(42).rand(len(pts)) - 0.5) * 0.08
            ax.scatter(np.full_like(pts, x_bg + shift) + jitter, pts, color=pt_color, alpha=0.6, s=24, edgecolors="none")
            
        # Draw lines
        if "N2" in means and "npr-1(ad609)" in means:
            ax.plot([0 - 0.08, 1 - 0.08], [means["N2"], means["npr-1(ad609)"]],
                    color="#3A75A4", linewidth=2.2, marker="o", markersize=6, label="rde-4(+) Allele")
            ax.errorbar([0 - 0.08, 1 - 0.08], [means["N2"], means["npr-1(ad609)"]],
                        yerr=[sems["N2"], sems["npr-1(ad609)"]], fmt="none", ecolor="#3A75A4", elinewidth=1.8, capsize=4)
                        
        if "rde-4(db2038)" in means and "rde-4(db2039); npr-1(ad609)" in means:
            ax.plot([0 + 0.08, 1 + 0.08], [means["rde-4(db2038)"], means["rde-4(db2039); npr-1(ad609)"]],
                    color="#D55E00", linewidth=2.2, marker="s", markersize=6, label="rde-4(mut) Allele")
            ax.errorbar([0 + 0.08, 1 + 0.08], [means["rde-4(db2038)"], means["rde-4(db2039); npr-1(ad609)"]],
                        yerr=[sems["rde-4(db2038)"], sems["rde-4(db2039); npr-1(ad609)"]], fmt="none", ecolor="#D55E00", elinewidth=1.8, capsize=4)
                        
        ax.set_xticks([0, 1])
        ax.set_xticklabels(["WT\n(Solitary)", "npr-1(ad609)\n(Social)"], fontweight="bold")
        ax.set_ylabel(ylabel, fontweight="bold")
        ax.set_title(title, fontweight="bold", pad=8)
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
        ax.yaxis.grid(True, linestyle=":", alpha=0.5, color="#999999")
        ax.set_xlim(-0.35, 1.35)
        
    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="upper center", bbox_to_anchor=(0.5, 1.08), ncol=2, frameon=False, fontsize=10.5)
    fig.suptitle("Genetic Epistasis & Interaction Analysis (rde-4 × npr-1)", fontweight="bold", fontsize=12.5, y=1.14)
    fig.tight_layout()
    
    fig2_path = outdir / "npr1_speed_genetic_epistasis.png"
    fig.savefig(fig2_path, dpi=300, bbox_inches="tight")
    plt.close(fig)
    print(f"[OK] Saved {fig2_path}")

if __name__ == "__main__":
    main()
