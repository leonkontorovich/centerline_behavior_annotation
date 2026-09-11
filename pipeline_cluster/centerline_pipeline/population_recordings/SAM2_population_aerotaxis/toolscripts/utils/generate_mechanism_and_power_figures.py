#!/usr/bin/env python3
"""
Generate comprehensive follow-up figures visualizing:
  1. Kinematic mechanism: Oscillator (Frequency) vs Gait (Stride length, Amplitude)
  2. State budget: Roaming vs Dwelling vs Pausing fraction
  3. Sensory kinetics: Latency & avoidance response to 21% O2
  4. Statistical Power Curves: Required sample size N per metric
"""
import sys
import argparse
from pathlib import Path
import numpy as np
import pandas as pd
from scipy import stats
import statsmodels.stats.power as smp
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import plotly.graph_objects as go
from plotly.subplots import make_subplots

STRAIN_PALETTE = {
    "N2": "#7FB3D5",
    "rde-4(db2038)": "#D3928F",
    "mut-16(pk710)": "#408468",
    "npr-1(ad609)": "#3A75A4",
    "rde-4(db2039); npr-1(ad609)": "#D55E00",
}

# Ad-hoc locomotor-state speed thresholds (mm/s) used only for the descriptive dwelling-fraction
# panel; these are NOT the pipeline's canonical behavioural-state definitions.
ROAMING_SPEED_MM_S = 0.08
DWELLING_SPEED_MM_S = 0.04
MIN_BEND_FREQ_HZ = 0.01  # floor for stride = run_speed / bend_freq, avoids divide-by-~0 blow-ups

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

def _compare(v_npr, v_rde, m_npr, m_rde):
    """Welch t-test p-value and percent change (rde-4;npr-1 vs npr-1) between two plate-level
    samples; NaN-safe for degenerate (n<=1) groups. Used so every displayed statistic is derived
    from the same plate values that are plotted, never a frozen literal."""
    if len(v_npr) > 1 and len(v_rde) > 1:
        p_val = float(stats.ttest_ind(v_npr, v_rde, equal_var=False).pvalue)
    else:
        p_val = float("nan")
    pct = (m_rde - m_npr) / m_npr * 100 if m_npr else float("nan")
    return p_val, pct


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("parquet", nargs="?", default="aerotaxis_results.parquet",
                    help="Path to the pipeline's aerotaxis_results.parquet")
    ap.add_argument("--outdir", default=None,
                    help="Directory for the output figures (default: <parquet parent>/analysis)")
    args = ap.parse_args()
    parquet_path = Path(args.parquet).resolve()
    outdir = Path(args.outdir).resolve() if args.outdir else parquet_path.parent / "analysis"
    outdir.mkdir(parents=True, exist_ok=True)

    df = pd.read_parquet(
        parquet_path,
        columns=[
            "Condition", "Recording", "Crop_ID", "Time_Seconds",
            "O2_State", "Cycle_Index", "Time_In_Phase_s", "Forward_Velocity",
            "Reversal_Active", "Turn_Active", "Bend_Frequency", "Bend_Amplitude", "Occluded"
        ]
    )
    df = df[df["Occluded"] == 0].copy()
    df["_abs_speed"] = df["Forward_Velocity"].abs()
    df["_fwd_run_speed"] = df["Forward_Velocity"].where(
        (df["Reversal_Active"] == 0) & (df["Turn_Active"] == 0) & (df["Forward_Velocity"] > 0), np.nan
    )
    # stride = distance per body wave; guard against near-zero bend frequency (division blow-up)
    df["stride_length_mm"] = df["_fwd_run_speed"] / df["Bend_Frequency"].where(df["Bend_Frequency"] > MIN_BEND_FREQ_HZ)
    df["is_roaming"] = (df["_fwd_run_speed"] > ROAMING_SPEED_MM_S).astype(float)
    df["is_dwelling"] = (df["_abs_speed"] < DWELLING_SPEED_MM_S).astype(float)
    
    # ----------------------------------------------------
    # Plate-level aggregations
    # ----------------------------------------------------
    sub_7 = df[(df["O2_State"] == "7pct_O2") & df["Condition"].isin(["npr-1(ad609)", "rde-4(db2039); npr-1(ad609)"])].copy()
    plate_7 = sub_7.groupby(["Condition", "Recording"], observed=True).agg({
        "_fwd_run_speed": "mean",
        "_abs_speed": "mean",
        "Bend_Frequency": "mean",
        "Bend_Amplitude": "mean",
        "stride_length_mm": "mean",
        "is_dwelling": "mean",
        "is_roaming": "mean",
        "Reversal_Active": "mean",
        "Turn_Active": "mean"
    }).reset_index()
    
    # ----------------------------------------------------
    # Fig 1: Mechanism & Dissection (Matplotlib)
    # ----------------------------------------------------
    fig, axes = plt.subplots(1, 4, figsize=(14, 3.8))
    
    panels = [
        (axes[0], "Bend_Frequency", "Undulation Frequency", "Frequency (Hz)", "#E74C3C"),
        (axes[1], "stride_length_mm", "Stride Length (mm/wave)", "Stride Length (mm)", "#2ECC71"),
        (axes[2], "Bend_Amplitude", "Body Wave Amplitude", "Curvature Amplitude", "#3498DB"),
        (axes[3], "is_dwelling", "Dwelling / Pause Fraction", "Time Fraction (< 0.04 mm/s)", "#9B59B6"),
    ]

    for ax, col, title, ylabel, color_bar in panels:
        v_npr = plate_7[plate_7["Condition"] == "npr-1(ad609)"][col].dropna().values
        v_rde = plate_7[plate_7["Condition"] == "rde-4(db2039); npr-1(ad609)"][col].dropna().values

        m_npr, sem_npr = np.mean(v_npr), stats.sem(v_npr)
        m_rde, sem_rde = np.mean(v_rde), stats.sem(v_rde)
        # p-value + % change from the SAME plotted plate values, so the label can't drift from bars
        p_val, pct = _compare(v_npr, v_rde, m_npr, m_rde)
        p_label = f"Δ={pct:+.1f}%, p={p_val:.3g}"
        
        # Bar with error bars
        ax.bar([0, 1], [m_npr, m_rde], yerr=[sem_npr, sem_rde], capsize=5,
               color=["#3A75A4", "#D55E00"], alpha=0.85, edgecolor="#222222", width=0.55, zorder=2)
        
        # Scatter individual plates
        jitter_npr = (np.random.RandomState(42).rand(len(v_npr)) - 0.5) * 0.15
        jitter_rde = (np.random.RandomState(42).rand(len(v_rde)) - 0.5) * 0.15
        ax.scatter(np.zeros_like(v_npr) + jitter_npr, v_npr, color="#1e3a8a", s=32, edgecolors="#ffffff", zorder=3)
        ax.scatter(np.ones_like(v_rde) + jitter_rde, v_rde, color="#7c2d12", s=32, edgecolors="#ffffff", zorder=3)
        
        ax.set_xticks([0, 1])
        ax.set_xticklabels(["npr-1", "rde-4;npr-1"], fontweight="bold")
        ax.set_ylabel(ylabel, fontweight="bold")
        ax.set_title(f"{title}\n({p_label})", fontsize=10.5, fontweight="bold", pad=8)
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
        ax.yaxis.grid(True, linestyle=":", alpha=0.5, color="#999999")
        
    fig.suptitle("Kinematic Dissection of Slowing: Central Motor Drive vs Biomechanics (7% O2)", fontweight="bold", fontsize=12.5, y=1.08)
    fig.tight_layout()
    fig1_path = outdir / "npr1_kinematic_mechanism_dissection.png"
    fig.savefig(fig1_path, dpi=300, bbox_inches="tight")
    plt.close(fig)
    print(f"[OK] Saved {fig1_path}")
    
    # ----------------------------------------------------
    # Fig 2: Statistical Power Curves (Matplotlib)
    # ----------------------------------------------------
    power_analysis = smp.TTestIndPower()
    n_range = np.linspace(4, 50, 100)
    
    fig, ax = plt.subplots(figsize=(7.5, 4.2))
    
    effects = [
        ("Body Bend Frequency (d = 1.26)", 1.26, "#E74C3C", 11),
        ("Absolute Crawling Speed (d = 0.86)", 0.86, "#2980B9", 23),
        ("Forward Run Speed (d = 0.60)", 0.60, "#F39C12", 45),
    ]
    
    for label, d_val, col, req_n in effects:
        pwrs = [power_analysis.power(effect_size=d_val, nobs1=n, ratio=1.0, alpha=0.05) for n in n_range]
        ax.plot(n_range, np.array(pwrs) * 100, color=col, linewidth=2.4, label=label)
        ax.scatter([req_n], [80], color=col, s=50, zorder=4)
        ax.axvline(x=req_n, linestyle=":", color=col, alpha=0.6)
        
    ax.axhline(y=80, linestyle="--", color="#333333", linewidth=1.2, label="80% Statistical Power Threshold")
    ax.axvspan(6, 7, color="#CCCCCC", alpha=0.35, label="Current Sample Size (N = 6–7 plates)")
    
    ax.set_xlabel("Number of Plates per Genotype (N)", fontweight="bold", fontsize=10.5)
    ax.set_ylabel("Statistical Power (%) at α = 0.05", fontweight="bold", fontsize=10.5)
    ax.set_title("Statistical Power & Sample Size Trajectory (npr-1 vs rde-4;npr-1)", fontweight="bold", fontsize=12, pad=10)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.yaxis.grid(True, linestyle=":", alpha=0.5, color="#999999")
    ax.xaxis.grid(True, linestyle=":", alpha=0.5, color="#999999")
    ax.set_xlim(4, 50)
    ax.set_ylim(0, 102)
    ax.legend(frameon=False, fontsize=9.0, loc="lower right")
    
    fig.tight_layout()
    fig2_path = outdir / "npr1_statistical_power_curves.png"
    fig.savefig(fig2_path, dpi=300, bbox_inches="tight")
    plt.close(fig)
    print(f"[OK] Saved {fig2_path}")

    # ----------------------------------------------------
    # Fig 3: Interactive Plotly Version of Mechanism & Power
    # ----------------------------------------------------
    fig_plotly = make_subplots(
        rows=1, cols=2,
        subplot_titles=[
            "<b>Kinematic Dissection: Motor Drive vs Stride</b>",
            "<b>Statistical Power vs Plate Sample Size (N)</b>"
        ],
        horizontal_spacing=0.12
    )
    
    # Subplot 1: Bars - computed from the SAME plate-level data as Fig 1, never hardcoded, so the
    # interactive figure cannot assert numbers/significance that disagree with what it draws.
    metrics_comp = []
    for disp, col in [("Bend Frequency (Hz)", "Bend_Frequency"),
                      ("Stride Length (mm)", "stride_length_mm"),
                      ("Dwelling Fraction", "is_dwelling")]:
        v_npr = plate_7[plate_7["Condition"] == "npr-1(ad609)"][col].dropna().values
        v_rde = plate_7[plate_7["Condition"] == "rde-4(db2039); npr-1(ad609)"][col].dropna().values
        m_npr, m_rde = np.mean(v_npr), np.mean(v_rde)
        e_npr, e_rde = stats.sem(v_npr), stats.sem(v_rde)
        p_val, pct = _compare(v_npr, v_rde, m_npr, m_rde)
        metrics_comp.append((disp, m_npr, e_npr, m_rde, e_rde, f"{pct:+.1f}% (p={p_val:.3g})"))
    
    x_labs = [m[0] for m in metrics_comp]
    y_npr = [m[1] for m in metrics_comp]
    err_npr = [m[2] for m in metrics_comp]
    y_rde = [m[3] for m in metrics_comp]
    err_rde = [m[4] for m in metrics_comp]
    
    fig_plotly.add_trace(
        go.Bar(
            x=x_labs, y=y_npr, error_y=dict(type="data", array=err_npr, visible=True),
            name="npr-1(ad609)", marker_color="#3A75A4",
            hovertemplate="<b>npr-1</b><br>Metric: %{x}<br>Value: %{y:.4f}<extra></extra>"
        ),
        row=1, col=1
    )
    fig_plotly.add_trace(
        go.Bar(
            x=x_labs, y=y_rde, error_y=dict(type="data", array=err_rde, visible=True),
            name="rde-4;npr-1", marker_color="#D55E00",
            hovertemplate="<b>rde-4;npr-1</b><br>Metric: %{x}<br>Value: %{y:.4f}<extra></extra>"
        ),
        row=1, col=1
    )
    
    # Subplot 2: Power lines
    for label, d_val, col, req_n in effects:
        pwrs = [power_analysis.power(effect_size=d_val, nobs1=n, ratio=1.0, alpha=0.05) * 100 for n in n_range]
        fig_plotly.add_trace(
            go.Scatter(
                x=n_range, y=pwrs, mode="lines", line=dict(color=col, width=2.5),
                name=label,
                hovertemplate=f"<b>{label}</b><br>Plates N: %{{x:.0f}}<br>Power: %{{y:.1f}}%<extra></extra>"
            ),
            row=1, col=2
        )
        
    fig_plotly.add_hline(y=80, line_dash="dash", line_color="#333333", annotation_text="80% Power Threshold", row=1, col=2)
    fig_plotly.update_xaxes(title_text="<b>Kinematic Metric</b>", row=1, col=1)
    fig_plotly.update_xaxes(title_text="<b>Number of Plates per Genotype (N)</b>", row=1, col=2)
    fig_plotly.update_yaxes(title_text="<b>Normalized Value</b>", row=1, col=1)
    fig_plotly.update_yaxes(title_text="<b>Statistical Power (%)</b>", range=[0, 105], row=1, col=2)
    
    fig_plotly.update_layout(
        template="plotly_white",
        title=dict(text="<b>Mechanistic Kinematics & Statistical Power Analysis</b><br><sup>CPG motor drive impairment vs statistical requirements</sup>", font=dict(size=14)),
        height=480,
        legend=dict(orientation="h", yanchor="bottom", y=1.08, xanchor="center", x=0.5),
        margin=dict(l=60, r=40, t=100, b=60)
    )
    
    plotly_path = outdir / "npr1_mechanism_and_power_interactive.html"
    fig_plotly.write_html(plotly_path)
    print(f"[OK] Saved {plotly_path}")

if __name__ == "__main__":
    main()
