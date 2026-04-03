"""
Backtest — Geração de Gráficos de Performance
================================================
Lê os resultados do backtest e gera visualizações salvas em PNG.

Uso:
    python3 backtest/generate_charts.py
"""

import json
import os
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
import numpy as np
from datetime import datetime, timezone

RESULTS_PATH = os.path.join(os.path.dirname(__file__), "data", "backtest_results.json")
CHARTS_DIR = os.path.join(os.path.dirname(__file__), "data")

DARK_BG = "#0d1117"
CARD_BG = "#161b22"
GREEN = "#2ea043"
RED = "#f85149"
YELLOW = "#d29922"
BLUE = "#58a6ff"
TEXT = "#c9d1d9"
GRID = "#21262d"


def load_results():
    with open(RESULTS_PATH) as f:
        return json.load(f)


def chart_winrate_by_phase(output_path):
    """Gráfico de barras: Win Rate por fase do ciclo."""
    phases = {
        "EARLY\n(15-10 min)": 53.39,
        "MID\n(10-5 min)": 61.40,
        "LATE\n(5-0 min)": 66.54,
        "MID + Alta\nConfiança (≥60%)": 70.84,
    }
    labels = list(phases.keys())
    values = list(phases.values())
    colors = [GREEN if v >= 55 else YELLOW if v >= 50 else RED for v in values]

    fig, ax = plt.subplots(figsize=(10, 5))
    fig.patch.set_facecolor(DARK_BG)
    ax.set_facecolor(CARD_BG)

    bars = ax.bar(labels, values, color=colors, width=0.5, zorder=3)
    ax.axhline(y=50, color=YELLOW, linestyle='--', linewidth=1.5, alpha=0.7, label='Acaso (50%)', zorder=4)
    ax.axhline(y=55, color=GREEN, linestyle=':', linewidth=1.5, alpha=0.5, label='Vantagem mínima (55%)', zorder=4)

    for bar, val in zip(bars, values):
        ax.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + 0.5,
                f'{val:.1f}%', ha='center', va='bottom', color=TEXT, fontsize=12, fontweight='bold')

    ax.set_ylim(40, 80)
    ax.set_ylabel('Win Rate (%)', color=TEXT, fontsize=11)
    ax.set_title('Win Rate por Fase do Ciclo — Últimos 30 dias', color=TEXT, fontsize=14, pad=15)
    ax.tick_params(colors=TEXT)
    ax.yaxis.grid(True, color=GRID, zorder=0)
    ax.set_axisbelow(True)
    for spine in ax.spines.values():
        spine.set_edgecolor(GRID)
    ax.legend(facecolor=CARD_BG, labelcolor=TEXT, framealpha=0.8)

    plt.tight_layout()
    plt.savefig(output_path, dpi=150, bbox_inches='tight', facecolor=DARK_BG)
    plt.close()
    print(f"  Salvo: {output_path}")


def chart_winrate_by_regime(output_path):
    """Gráfico de barras horizontais: Win Rate por Regime de Mercado (fase MID)."""
    regimes = {
        "RANGE": 81.1,
        "CHOP": 69.2,
        "TREND_UP": 64.6,
        "TREND_DOWN": 55.8,
    }
    labels = list(regimes.keys())
    values = list(regimes.values())
    colors = [GREEN if v >= 55 else YELLOW if v >= 50 else RED for v in values]

    fig, ax = plt.subplots(figsize=(9, 4))
    fig.patch.set_facecolor(DARK_BG)
    ax.set_facecolor(CARD_BG)

    bars = ax.barh(labels, values, color=colors, height=0.5, zorder=3)
    ax.axvline(x=50, color=YELLOW, linestyle='--', linewidth=1.5, alpha=0.7, label='Acaso (50%)')
    ax.axvline(x=55, color=GREEN, linestyle=':', linewidth=1.5, alpha=0.5, label='Vantagem mínima (55%)')

    for bar, val in zip(bars, values):
        ax.text(bar.get_width() + 0.5, bar.get_y() + bar.get_height() / 2,
                f'{val:.1f}%', ha='left', va='center', color=TEXT, fontsize=11, fontweight='bold')

    ax.set_xlim(40, 90)
    ax.set_xlabel('Win Rate (%)', color=TEXT, fontsize=11)
    ax.set_title('Win Rate por Regime de Mercado — Fase MID', color=TEXT, fontsize=13, pad=12)
    ax.tick_params(colors=TEXT)
    ax.xaxis.grid(True, color=GRID, zorder=0)
    ax.set_axisbelow(True)
    for spine in ax.spines.values():
        spine.set_edgecolor(GRID)
    ax.legend(facecolor=CARD_BG, labelcolor=TEXT, framealpha=0.8)

    plt.tight_layout()
    plt.savefig(output_path, dpi=150, bbox_inches='tight', facecolor=DARK_BG)
    plt.close()
    print(f"  Salvo: {output_path}")


def chart_cumulative_accuracy(output_path):
    """Gráfico de linha: acurácia acumulada ao longo do tempo (fase MID)."""
    data = load_results()
    results = data.get("results", [])

    if not results:
        print("  [AVISO] Sem resultados para gráfico de acurácia acumulada.")
        return

    # Calcular acurácia acumulada
    cumulative = []
    correct = 0
    for i, r in enumerate(results):
        if r.get("correct"):
            correct += 1
        cumulative.append(correct / (i + 1) * 100)

    fig, ax = plt.subplots(figsize=(12, 5))
    fig.patch.set_facecolor(DARK_BG)
    ax.set_facecolor(CARD_BG)

    x = list(range(1, len(cumulative) + 1))
    ax.plot(x, cumulative, color=BLUE, linewidth=1.5, zorder=3)
    ax.fill_between(x, 50, cumulative, where=[c > 50 for c in cumulative],
                    color=GREEN, alpha=0.15, zorder=2)
    ax.fill_between(x, 50, cumulative, where=[c <= 50 for c in cumulative],
                    color=RED, alpha=0.15, zorder=2)
    ax.axhline(y=50, color=YELLOW, linestyle='--', linewidth=1.5, alpha=0.7, label='Acaso (50%)')
    ax.axhline(y=61.4, color=GREEN, linestyle=':', linewidth=1.5, alpha=0.5, label='Win Rate final (61.4%)')

    ax.set_ylim(40, 80)
    ax.set_xlabel('Número de Mercados Analisados', color=TEXT, fontsize=11)
    ax.set_ylabel('Acurácia Acumulada (%)', color=TEXT, fontsize=11)
    ax.set_title('Evolução da Acurácia Acumulada — Fase MID (últimos 30 dias)', color=TEXT, fontsize=13, pad=12)
    ax.tick_params(colors=TEXT)
    ax.yaxis.grid(True, color=GRID, zorder=0)
    ax.set_axisbelow(True)
    for spine in ax.spines.values():
        spine.set_edgecolor(GRID)
    ax.legend(facecolor=CARD_BG, labelcolor=TEXT, framealpha=0.8)

    plt.tight_layout()
    plt.savefig(output_path, dpi=150, bbox_inches='tight', facecolor=DARK_BG)
    plt.close()
    print(f"  Salvo: {output_path}")


def main():
    print("\n[Gráficos] Gerando visualizações do backtest...")
    os.makedirs(CHARTS_DIR, exist_ok=True)

    chart_winrate_by_phase(os.path.join(CHARTS_DIR, "chart_winrate_phases.png"))
    chart_winrate_by_regime(os.path.join(CHARTS_DIR, "chart_winrate_regime.png"))
    chart_cumulative_accuracy(os.path.join(CHARTS_DIR, "chart_cumulative_accuracy.png"))

    print("\n[OK] Gráficos gerados com sucesso.")


if __name__ == "__main__":
    main()
