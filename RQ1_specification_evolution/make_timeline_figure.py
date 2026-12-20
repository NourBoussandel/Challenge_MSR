"""Timeline figure: feature adoption and spec-file patterns per month (2026).

Rebuilt from csv_filtered/kiro_commits_feature_VF.csv, with the colours of the
paper's pgfplots figures (xcolor mixes with white: c!p = p% c + (100-p)% white).

  line : cumulative % of features, by month of their first commit
  bars : % of all features with at least one commit of each spec-file pattern
         in the month (distinct features per month and pattern)

Output (in the specmine folder, next to the original figure):
  kiro_rq1_timeline_vf_paper_colors.png / .pdf
"""
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
IN_CSV = ROOT / "csv_filtered" / "kiro_commits_feature_VF.csv"
OUT = ROOT / "results" / "fig_rq1_timeline"

PATTERNS = ["B+T+D+O", "T", "B+T+D", "T+D", "Other"]
# paper colours; T+D has no colour in the paper's palette: teal!40 in the same style
COLORS = {
    "B+T+D+O": "#C68CC6",   # violet!45
    "T": "#BFBFFF",         # blue!25
    "B+T+D": "#FFB366",     # orange!60
    "T+D": "#99CCCC",       # teal!40
    "Other": "#D9D9D9",     # gray!30
}
EDGES = {   # darker step of each hue, so that the small bars stay visible
    "B+T+D+O": "#8C3C8C", "T": "#6666CC", "B+T+D": "#CC7A29",
    "T+D": "#3D8080", "Other": "#8C8C8C",
}
LINE = "#141B2D"
MONTHS = [f"2026-{m:02d}" for m in range(1, 12)]


def main():
    df = pd.read_csv(IN_CSV)
    df["month"] = pd.to_datetime(df["committed_at"], utc=True).dt.strftime("%Y-%m")
    n_features = df.groupby(["repo_name", "feature"]).ngroups

    # line: cumulative share of features by month of first commit
    first = df.sort_values("committed_at").groupby(["repo_name", "feature"])["month"].first()
    cumulative = (first.value_counts().sort_index().cumsum() / n_features * 100)
    cumulative = cumulative.reindex(sorted(set(cumulative.index) | set(MONTHS))).ffill().fillna(0)
    cumulative = cumulative.reindex(MONTHS)

    # bars: % of features with at least one commit of that pattern in the month
    df["pattern"] = df["spec_files_pattern"].where(df["spec_files_pattern"].isin(PATTERNS[:-1]), "Other")
    distinct = df.drop_duplicates(["repo_name", "feature", "month", "pattern"])
    bars = (pd.crosstab(distinct["month"], distinct["pattern"]) / n_features * 100)
    bars = bars.reindex(index=MONTHS, columns=PATTERNS, fill_value=0)

    fig, ax = plt.subplots(figsize=(11, 5.2))
    x = np.arange(len(MONTHS))
    width = 0.8 / len(PATTERNS)
    handles = [ax.plot(x, cumulative.values, color=LINE, linewidth=3, marker="o", markersize=8,
                       label="Cumulative % of Features", zorder=3)[0]]
    for i, pattern in enumerate(PATTERNS):
        handles.append(ax.bar(x - 0.4 + width * (i + 0.5), bars[pattern], width=width,
                              color=COLORS[pattern], edgecolor=EDGES[pattern], linewidth=0.6,
                              label=f"Pattern: {pattern}", zorder=2))

    ax.set_xticks(x)
    ax.set_xticklabels(MONTHS, rotation=30, ha="right")
    ax.set_ylim(0, 108)
    ax.set_ylabel("Number of Features (%)", fontweight="bold", fontsize=12)
    ax.set_xlabel("Time (Month) & Spec File Combinations", fontweight="bold", fontsize=12)
    ax.set_title("Feature Adoption & Spec File Combination Frequency Over Time (2026)",
                 fontweight="bold", fontsize=14)
    ax.yaxis.grid(True, linestyle="--", color="#dddddd", zorder=0)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)

    # legend: line first, then the patterns, as in the original figure
    ax.legend(handles, [h.get_label() for h in handles], loc="upper left", ncol=2, fontsize=10)

    fig.tight_layout()
    for ext in ("png", "pdf"):
        fig.savefig(f"{OUT}.{ext}", dpi=300)
    print(f"written: {OUT.name}.png / .pdf  ({n_features} features)")
    print("cumulative:", cumulative.round(1).to_dict())


if __name__ == "__main__":
    main()
