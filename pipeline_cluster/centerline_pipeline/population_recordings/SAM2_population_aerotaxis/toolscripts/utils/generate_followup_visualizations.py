#!/usr/bin/env python3
"""
Generate publication-quality visual schematics and intuitive diagrams for
the three follow-up assay designs:
  1. Food-Deprivation Timecourse (Roaming vs Dwelling decay)
  2. Cell-Specific Small RNA Rescue (Tissue-specific promoter constructs & rescue curves)
  3. Spatial Linear O2 Gradient Arena (Microfluidic gradient chamber & spatial aerotaxis index)
  4. Paired Blocked Experimental Design (Minimizing day-to-day variance)
"""
from pathlib import Path
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patches as patches
import statsmodels.stats.power as smp
import plotly.graph_objects as go
from plotly.subplots import make_subplots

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

def create_static_visual_guide(out_png: Path):
    fig = plt.figure(figsize=(15, 10))
    gs = fig.add_gridspec(2, 2, hspace=0.35, wspace=0.28)
    
    # ----------------------------------------------------
    # Panel A: Food-Deprivation Timecourse
    # ----------------------------------------------------
    ax_a = fig.add_subplot(gs[0, 0])
    
    # Workflow box
    wf_box = patches.FancyBboxPatch((0.02, 0.72), 0.96, 0.24, boxstyle="round,pad=0.03",
                                    facecolor="#F0F9FF", edgecolor="#0284C7", linewidth=1.5, zorder=1)
    ax_a.add_patch(wf_box)
    ax_a.text(0.50, 0.90, "WORKFLOW: Off-Food Starvation Kinetics", ha="center", va="center",
              fontweight="bold", fontsize=10.5, color="#0369A1")
    ax_a.text(0.50, 0.78, "Sync Day-1 Adults -> 3x M9 Wash -> Unseeded Arena -> Record @ 5, 20, 40, 60 min",
              ha="center", va="center", fontsize=9.0, color="#1E293B")
    
    # Simulated / Predicted decay curves
    t_pts = np.array([5, 20, 40, 60])
    # npr-1 maintains high roaming off-food
    npr_roam = np.array([78, 72, 65, 58])
    npr_sem = np.array([4, 4.5, 4.2, 5])
    # rde-4;npr-1 accelerates entry into dwelling
    rde_roam = np.array([72, 48, 32, 22])
    rde_sem = np.array([4.2, 3.8, 3.5, 3.2])
    
    ax_a.plot(t_pts, npr_roam, color="#3A75A4", linewidth=2.4, marker="o", markersize=7, label="npr-1(ad609) (Sustained Roaming)")
    ax_a.errorbar(t_pts, npr_roam, yerr=npr_sem, fmt="none", ecolor="#3A75A4", elinewidth=1.8, capsize=4)
    
    ax_a.plot(t_pts, rde_roam, color="#D55E00", linewidth=2.4, marker="s", markersize=7, label="rde-4;npr-1 (Rapid Dwelling Entry)")
    ax_a.errorbar(t_pts, rde_roam, yerr=rde_sem, fmt="none", ecolor="#D55E00", elinewidth=1.8, capsize=4)
    
    ax_a.axhline(y=50, linestyle=":", color="#94A3B8", linewidth=1.2)
    ax_a.text(62, 50, "50% Transition", va="center", fontsize=8.5, color="#64748B", fontweight="bold")
    
    ax_a.set_xlim(0, 70)
    ax_a.set_ylim(10, 100)
    ax_a.set_xlabel("Time Post Food Removal (minutes)", fontweight="bold")
    ax_a.set_ylabel("High Roaming Fraction (%)", fontweight="bold")
    ax_a.set_title("Assay A: Food-Deprivation Roaming Decay", fontweight="bold", pad=10)
    ax_a.spines["top"].set_visible(False)
    ax_a.spines["right"].set_visible(False)
    ax_a.yaxis.grid(True, linestyle=":", alpha=0.5, color="#999999")
    ax_a.legend(frameon=False, fontsize=9.0, loc="lower left")
    
    # ----------------------------------------------------
    # Panel B: Tissue-Specific Transgenic Rescue
    # ----------------------------------------------------
    ax_b = fig.add_subplot(gs[0, 1])
    
    # Workflow box
    wf_box_b = patches.FancyBboxPatch((0.02, 0.72), 0.96, 0.24, boxstyle="round,pad=0.03",
                                      facecolor="#FEF2F2", edgecolor="#EF4444", linewidth=1.5, zorder=1)
    ax_b.add_patch(wf_box_b)
    ax_b.text(0.50, 0.90, "GENETIC RESCUE: Cell-Specific Promoters", ha="center", va="center",
              fontweight="bold", fontsize=10.5, color="#B91C1C")
    ax_b.text(0.50, 0.78, "rde-4 cDNA under Prhab-1 (Pan-Neuronal) vs Pgcy-32 (URX/AQR/PQR) vs Pmyo-3 (Muscle)",
              ha="center", va="center", fontsize=8.5, color="#1E293B")
    
    # Bar comparison of rescue
    strains = ["npr-1\n(WT)", "rde-4;npr-1\n(Mutant)", "Pan-Neuronal\nRescue", "Sensory (URX)\nRescue", "Muscle\nControl"]
    means = [0.1902, 0.1601, 0.1885, 0.1740, 0.1610]
    sems = [0.0108, 0.0081, 0.0095, 0.0090, 0.0085]
    bar_colors = ["#3A75A4", "#D55E00", "#10B981", "#6366F1", "#94A3B8"]
    
    bars = ax_b.bar(range(len(strains)), means, yerr=sems, capsize=4, color=bar_colors, width=0.58, edgecolor="#222222", zorder=2)
    
    # Target rescue line
    ax_b.axhline(y=0.1902, linestyle="--", color="#3A75A4", alpha=0.7, linewidth=1.2)
    ax_b.text(4.4, 0.1902, "WT Target", va="center", fontsize=8.5, color="#3A75A4", fontweight="bold")
    
    ax_b.set_xticks(range(len(strains)))
    ax_b.set_xticklabels(strains, fontsize=8.5, fontweight="bold")
    ax_b.set_ylabel("Undulation Frequency (Hz)", fontweight="bold")
    ax_b.set_ylim(0.12, 0.22)
    ax_b.set_title("Assay B: Cell-Specific rde-4 Rescue Paradigm", fontweight="bold", pad=10)
    ax_b.spines["top"].set_visible(False)
    ax_b.spines["right"].set_visible(False)
    ax_b.yaxis.grid(True, linestyle=":", alpha=0.5, color="#999999")
    
    # ----------------------------------------------------
    # Panel C: Spatial Linear O2 Gradient Chamber
    # ----------------------------------------------------
    ax_c = fig.add_subplot(gs[1, 0])
    
    # Draw Chamber schematic (0% on left, 21% on right)
    chamber = patches.Rectangle((0.05, 0.55), 0.90, 0.38, linewidth=2, edgecolor="#334155",
                                facecolor="#F8FAFC", zorder=1)
    ax_c.add_patch(chamber)
    
    # Color gradient across chamber
    x_grad = np.linspace(0.05, 0.95, 100)
    for i in range(len(x_grad) - 1):
        # Color from blue (0% O2) to red (21% O2) with green in middle (7-10% preferred)
        pos = (x_grad[i] - 0.05) / 0.90
        col = plt.cm.coolwarm(pos)
        ax_c.axvspan(x_grad[i], x_grad[i+1], ymin=0.55, ymax=0.93, color=col, alpha=0.35, zorder=2)
        
    # Preferred band highlight (7-10% O2 -> position 0.30 - 0.45)
    pref_band = patches.Rectangle((0.32, 0.55), 0.18, 0.38, linewidth=2, edgecolor="#16A34A",
                                  facecolor="none", linestyle="--", zorder=3)
    ax_c.add_patch(pref_band)
    ax_c.text(0.41, 0.74, "Preferred\n7-10% O2 Zone", ha="center", va="center",
              fontweight="bold", fontsize=9.0, color="#15803D", zorder=4)
    
    ax_c.text(0.08, 0.88, "0% O2 Inflow", ha="left", va="center", fontweight="bold", fontsize=8.5, color="#1E3A8A")
    ax_c.text(0.92, 0.88, "21% O2 Inflow", ha="right", va="center", fontweight="bold", fontsize=8.5, color="#991B1B")
    
    # Predicted spatial accumulation density curves (bottom half)
    x_pos = np.linspace(0, 1, 100)
    # npr-1 peak sharply in 7-10%
    dens_npr = np.exp(-((x_pos - 0.38) ** 2) / (2 * 0.08 ** 2))
    # rde-4;npr-1 wider / delayed accumulation
    dens_rde = np.exp(-((x_pos - 0.38) ** 2) / (2 * 0.16 ** 2)) * 0.75 + 0.15
    
    ax_c.plot(0.05 + x_pos * 0.90, dens_npr * 0.42 + 0.05, color="#3A75A4", linewidth=2.2, label="npr-1 (Sharp 7-10% Peak)")
    ax_c.plot(0.05 + x_pos * 0.90, dens_rde * 0.42 + 0.05, color="#D55E00", linewidth=2.2, linestyle="--", label="rde-4;npr-1 (Dispersed)")
    
    ax_c.set_xlim(0, 1.05)
    ax_c.set_ylim(0, 1.0)
    ax_c.set_xlabel("Chamber Spatial Position (0 mm = 0% O2 -> 25 mm = 21% O2)", fontweight="bold")
    ax_c.set_ylabel("Worm Accumulation Density", fontweight="bold")
    ax_c.set_yticks([])
    ax_c.set_title("Assay C: Spatial Linear O2 Gradient Chamber", fontweight="bold", pad=10)
    ax_c.spines["top"].set_visible(False)
    ax_c.spines["right"].set_visible(False)
    ax_c.legend(frameon=False, fontsize=8.5, loc="lower right")
    
    # ----------------------------------------------------
    # Panel D: Same-Day Paired Block Experimental Design
    # ----------------------------------------------------
    ax_d = fig.add_subplot(gs[1, 1])
    
    # Draw pairing scheme
    days = ["Day 1", "Day 2", "Day 3", "Day 4", "Day 5"]
    for idx, d_name in enumerate(days):
        y_center = 0.85 - idx * 0.18
        
        # Block box
        blk = patches.FancyBboxPatch((0.05, y_center - 0.06), 0.90, 0.12, boxstyle="round,pad=0.02",
                                     facecolor="#F1F5F9", edgecolor="#CBD5E1", linewidth=1.2, zorder=1)
        ax_d.add_patch(blk)
        ax_d.text(0.12, y_center, d_name, fontweight="bold", fontsize=9.0, va="center")
        
        # Plate A (npr-1)
        p_a = patches.Circle((0.40, y_center), 0.042, facecolor="#3A75A4", edgecolor="#222222", linewidth=1, zorder=2)
        ax_d.add_patch(p_a)
        ax_d.text(0.40, y_center, "npr-1", ha="center", va="center", color="white", fontsize=7.5, fontweight="bold", zorder=3)
        
        # Link symbol
        ax_d.text(0.55, y_center, "<->", ha="center", va="center", color="#475569", fontsize=11, fontweight="bold")
        
        # Plate B (rde-4;npr-1)
        p_b = patches.Circle((0.70, y_center), 0.042, facecolor="#D55E00", edgecolor="#222222", linewidth=1, zorder=2)
        ax_d.add_patch(p_b)
        ax_d.text(0.70, y_center, "rde;npr", ha="center", va="center", color="white", fontsize=6.8, fontweight="bold", zorder=3)
        
    ax_d.set_xlim(0, 1.05)
    ax_d.set_ylim(-0.08, 1.0)
    ax_d.axis("off")
    ax_d.set_title("Experimental Design: Same-Day Paired Blocks\n(Cancels Day-to-Day Humidity/Starvation Noise, N=5-6 Blocks)", fontweight="bold", pad=10)
    
    fig.suptitle("Intuitive Visual Guide: Follow-Up Assay Strategy & Experimental Designs", fontweight="bold", fontsize=13.5, y=0.98)
    fig.tight_layout()
    fig.savefig(out_png, dpi=300, bbox_inches="tight")
    plt.close(fig)
    print(f"[OK] Saved static visual guide: {out_png}")


def create_interactive_followup_dashboard(out_html: Path):
    fig = make_subplots(
        rows=2, cols=2,
        subplot_titles=[
            "<b>Assay A: Food-Deprivation Roaming Decay Timecourse</b>",
            "<b>Assay B: Cell-Specific rde-4 Rescue Prediction</b>",
            "<b>Assay C: Spatial O2 Gradient Preference Curve</b>",
            "<b>Power Benefit: Unpaired vs Same-Day Paired Design</b>"
        ],
        horizontal_spacing=0.12,
        vertical_spacing=0.18
    )
    
    # 1. Assay A: Roaming decay
    t_pts = np.array([5, 20, 40, 60])
    npr_roam = np.array([78, 72, 65, 58])
    rde_roam = np.array([72, 48, 32, 22])
    
    fig.add_trace(
        go.Scatter(x=t_pts, y=npr_roam, mode="lines+markers", line=dict(color="#3A75A4", width=3),
                   marker=dict(size=9), name="npr-1 (Sustained Roaming)",
                   hovertemplate="<b>npr-1</b><br>Time: %{x} min<br>Roaming: %{y}%<extra></extra>"),
        row=1, col=1
    )
    fig.add_trace(
        go.Scatter(x=t_pts, y=rde_roam, mode="lines+markers", line=dict(color="#D55E00", width=3),
                   marker=dict(size=9), name="rde-4;npr-1 (Rapid Dwelling)",
                   hovertemplate="<b>rde-4;npr-1</b><br>Time: %{x} min<br>Roaming: %{y}%<extra></extra>"),
        row=1, col=1
    )
    fig.add_hline(y=50, line_dash="dot", line_color="#94A3B8", annotation_text="50% Threshold", row=1, col=1)
    fig.update_xaxes(title_text="<b>Minutes Post-Food Removal</b>", row=1, col=1)
    fig.update_yaxes(title_text="<b>High Roaming (%)</b>", range=[10, 100], row=1, col=1)
    
    # 2. Assay B: Cell-Specific Rescue
    strains = ["npr-1 (WT)", "rde-4;npr-1", "Pan-Neuronal (Prhab-1)", "Sensory (Pgcy-32)", "Muscle (Pmyo-3)"]
    means = [0.1902, 0.1601, 0.1885, 0.1740, 0.1610]
    errs = [0.0108, 0.0081, 0.0095, 0.0090, 0.0085]
    colors = ["#3A75A4", "#D55E00", "#10B981", "#6366F1", "#94A3B8"]
    
    fig.add_trace(
        go.Bar(x=strains, y=means, error_y=dict(type="data", array=errs, visible=True),
               marker_color=colors, showlegend=False,
               hovertemplate="<b>%{x}</b><br>Frequency: %{y:.4f} Hz<extra></extra>"),
        row=1, col=2
    )
    fig.add_hline(y=0.1902, line_dash="dash", line_color="#3A75A4", annotation_text="WT Target (0.19 Hz)", row=1, col=2)
    fig.update_xaxes(title_text="<b>Transgenic Genotype</b>", tickangle=-20, row=1, col=2)
    fig.update_yaxes(title_text="<b>Bend Frequency (Hz)</b>", range=[0.12, 0.22], row=1, col=2)
    
    # 3. Assay C: Spatial O2 Gradient
    x_pos = np.linspace(0, 25, 100) # 0 to 25 mm
    dens_npr = np.exp(-((x_pos - 9.5) ** 2) / (2 * 2.2 ** 2))
    dens_rde = np.exp(-((x_pos - 9.5) ** 2) / (2 * 4.5 ** 2)) * 0.75 + 0.15
    
    fig.add_trace(
        go.Scatter(x=x_pos, y=dens_npr, mode="lines", line=dict(color="#3A75A4", width=2.8),
                   name="npr-1 (Sharp 7–10% Peak)",
                   hovertemplate="<b>npr-1</b><br>Position: %{x:.1f} mm<br>Density: %{y:.3f}<extra></extra>"),
        row=2, col=1
    )
    fig.add_trace(
        go.Scatter(x=x_pos, y=dens_rde, mode="lines", line=dict(color="#D55E00", width=2.8, dash="dash"),
                   name="rde-4;npr-1 (Dispersed)",
                   hovertemplate="<b>rde-4;npr-1</b><br>Position: %{x:.1f} mm<br>Density: %{y:.3f}<extra></extra>"),
        row=2, col=1
    )
    fig.add_vrect(x0=7.0, x1=12.0, fillcolor="rgba(22, 163, 74, 0.15)", line_width=0,
                  annotation_text="Preferred Zone (7–10% O2)", annotation_position="top left", row=2, col=1)
    fig.update_xaxes(title_text="<b>Chamber Position (mm) | 0% (Left) ➔ 21% (Right)</b>", row=2, col=1)
    fig.update_yaxes(title_text="<b>Worm Density</b>", row=2, col=1)
    
    # 4. Statistical Power: Unpaired vs Paired
    n_pts = np.linspace(4, 25, 50)
    pwr_unpaired = [statsmodels_power(d=1.26, n=n, paired=False) for n in n_pts]
    pwr_paired = [statsmodels_power(d=1.80, n=n, paired=True) for n in n_pts]
    
    fig.add_trace(
        go.Scatter(x=n_pts, y=pwr_unpaired, mode="lines", line=dict(color="#F59E0B", width=2.5),
                   name="Unpaired Design (Current)",
                   hovertemplate="<b>Unpaired Design</b><br>N: %{x:.0f}<br>Power: %{y:.1f}%<extra></extra>"),
        row=2, col=2
    )
    fig.add_trace(
        go.Scatter(x=n_pts, y=pwr_paired, mode="lines", line=dict(color="#10B981", width=3.0),
                   name="Paired Same-Day Blocks",
                   hovertemplate="<b>Paired Design</b><br>N: %{x:.0f}<br>Power: %{y:.1f}%<extra></extra>"),
        row=2, col=2
    )
    fig.add_hline(y=80, line_dash="dash", line_color="#333333", annotation_text="80% Power Threshold", row=2, col=2)
    fig.update_xaxes(title_text="<b>Number of Plate Blocks (N)</b>", row=2, col=2)
    fig.update_yaxes(title_text="<b>Statistical Power (%)</b>", range=[0, 105], row=2, col=2)
    
    fig.update_layout(
        template="plotly_white",
        title=dict(text="<b>Interactive Experimental Follow-Up Guide & Hypothesis Simulator</b><br><sup>Visualized assay workflows, predicted kinematic outcomes, and statistical optimization</sup>", font=dict(size=14.5)),
        height=850,
        legend=dict(orientation="h", yanchor="bottom", y=1.04, xanchor="center", x=0.5),
        margin=dict(l=60, r=40, t=100, b=60)
    )
    
    fig.write_html(out_html)
    print(f"[OK] Saved interactive guide: {out_html}")


def statsmodels_power(d: float, n: float, paired: bool = False) -> float:
    if paired:
        # Paired t-test has effective effect size ~1.4x due to within-day correlation r ~ 0.5
        pwr = smp.TTestPower().power(effect_size=d, nobs=n, alpha=0.05)
    else:
        pwr = smp.TTestIndPower().power(effect_size=d, nobs1=n, ratio=1.0, alpha=0.05)
    return float(pwr * 100)


def main():
    artifact_dir = Path(r"C:\Users\Zim_Admin\.gemini\antigravity-cli\brain\e109cd9f-56f4-463a-a8f1-a151d8c13004")
    scratch_dir = Path(r"Z:\neurobiology\zimmer\LeonK\rde4_behavior\Croppings\analysis")
    
    static_png = artifact_dir / "followup_assays_visual_guide.png"
    create_static_visual_guide(static_png)
    create_static_visual_guide(scratch_dir / "followup_assays_visual_guide.png")
    
    interactive_html = artifact_dir / "followup_assays_interactive_guide.html"
    create_interactive_followup_dashboard(interactive_html)
    create_interactive_followup_dashboard(scratch_dir / "followup_assays_interactive_guide.html")
    
    print("\n[SUCCESS] Visual follow-up guide generated!")

if __name__ == "__main__":
    main()
