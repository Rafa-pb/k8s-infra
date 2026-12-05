#!/usr/bin/env python3
"""Gera gráficos a partir de results/raw (rodar no seu PC: pip install matplotlib).

Para cada aplicação, compara as políticas em: réplicas, CPU total, memória
total e latência p95 ao longo do tempo, além de barras de vazão e p95 por fase.
Uso: python plot.py [results_dir]   ->  results/plots/<app>_*.png
"""
import csv
import json
import sys
from collections import defaultdict
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt


def pct(v, p):
    v = sorted(v)
    if not v:
        return float("nan")
    k = (len(v) - 1) * p / 100
    lo, hi = int(k), min(int(k) + 1, len(v) - 1)
    return v[lo] + (v[hi] - v[lo]) * (k - lo)


def f(x):
    try:
        return float(x)
    except ValueError:
        return float("nan")


def load_runs(root):
    runs = defaultdict(dict)  # app -> política -> dados (execução mais recente)
    for run in sorted(root.glob("raw/*/*/*")):
        if not (run / "requests.csv").exists():
            continue
        meta = json.loads((run / "meta.json").read_text())
        runs[meta["app"]][meta["policy"]] = {
            "meta": meta,
            "phases": json.loads((run / "phases.json").read_text()),
            "reqs": list(csv.DictReader(open(run / "requests.csv"))),
            "cl": list(csv.DictReader(open(run / "cluster.csv"))),
        }
    return runs


def p95_series(reqs, t0, bucket=10):
    b = defaultdict(list)
    for r in reqs:
        if 200 <= int(r["status"]) < 300:
            b[int((float(r["ts_start"]) - t0) // bucket)].append(float(r["latency_s"]))
    xs = sorted(b)
    return [x * bucket for x in xs], [pct(b[x], 95) for x in xs]


def main():
    root = Path(sys.argv[1] if len(sys.argv) > 1 else "results")
    out = root / "plots"
    out.mkdir(parents=True, exist_ok=True)
    for app, pols in load_runs(root).items():
        fig, ax = plt.subplots(4, 1, figsize=(11, 13), sharex=True)
        for name, d in sorted(pols.items()):
            t0 = d["phases"][0]["start"]
            cl = d["cl"]
            t = [f(r["ts"]) - t0 for r in cl]
            ax[0].plot(t, [f(r["pods_ready"]) for r in cl], label=name, drawstyle="steps-post")
            ax[1].plot(t, [f(r["top_cpu_m_sum"]) for r in cl], label=name)
            ax[2].plot(t, [f(r["top_mem_mi_sum"]) for r in cl], label=name)
            x, y = p95_series(d["reqs"], t0)
            ax[3].plot(x, y, label=name)
        for a, title in zip(ax, ["Réplicas prontas", "CPU total (m)",
                                 "Memória total (Mi)", "Latência p95 (s, janelas de 10s)"]):
            a.set_ylabel(title)
            a.grid(alpha=.3)
            a.legend(fontsize=8)
        ax[3].set_xlabel("tempo desde o início da carga (s)")
        # fronteiras das fases (da primeira política)
        first = next(iter(pols.values()))
        for ph in first["phases"]:
            for a in ax:
                a.axvline(ph["start"] - first["phases"][0]["start"], color="gray", ls=":", lw=.8)
        fig.suptitle(f"{app}: comparação de políticas")
        fig.tight_layout()
        fig.savefig(out / f"{app}_timeseries.png", dpi=130)
        plt.close(fig)

        # barras por fase com carga
        phase_names = [p["name"] for p in first["phases"] if p["concurrency"] > 0]
        fig, ax = plt.subplots(1, 2, figsize=(12, 4.5))
        w = 0.8 / max(len(pols), 1)
        for i, (name, d) in enumerate(sorted(pols.items())):
            rps, p95 = [], []
            for pn in phase_names:
                ph = next((p for p in d["phases"] if p["name"] == pn), None)
                r = [x for x in d["reqs"] if x["phase"] == pn and 200 <= int(x["status"]) < 300]
                rps.append(len(r) / (ph["end"] - ph["start"]) if ph else 0)
                p95.append(pct([float(x["latency_s"]) for x in r], 95))
            xs = [k + i * w for k in range(len(phase_names))]
            ax[0].bar(xs, rps, w, label=name)
            ax[1].bar(xs, p95, w, label=name)
        for a, t in zip(ax, ["Vazão (req/s)", "Latência p95 (s)"]):
            a.set_xticks([k + 0.4 - w / 2 for k in range(len(phase_names))])
            a.set_xticklabels(phase_names)
            a.set_title(t)
            a.grid(axis="y", alpha=.3)
        ax[0].legend(fontsize=8)
        fig.suptitle(f"{app}: desempenho por nível de carga")
        fig.tight_layout()
        fig.savefig(out / f"{app}_phases.png", dpi=130)
        plt.close(fig)
        print(f"{app}: gráficos em {out}")


if __name__ == "__main__":
    main()
