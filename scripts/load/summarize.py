#!/usr/bin/env python3
"""Consolida results/raw/<app>/<política>/<execução>/ em results/summary.csv.

Uma linha por (app, política, fase): vazão, latências, erros, réplicas,
CPU/memória e requests médios. Uso: python summarize.py [results_dir]
"""
import csv
import json
import sys
from pathlib import Path


def pct(v, p):
    if not v:
        return float("nan")
    v = sorted(v)
    k = (len(v) - 1) * p / 100
    lo, hi = int(k), min(int(k) + 1, len(v) - 1)
    return v[lo] + (v[hi] - v[lo]) * (k - lo)


def num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def avg(v):
    v = [x for x in v if x is not None]
    return sum(v) / len(v) if v else float("nan")


def mx(v):
    v = [x for x in v if x is not None]
    return max(v) if v else float("nan")


def main():
    root = Path(sys.argv[1] if len(sys.argv) > 1 else "results")
    rows_out = []
    for run in sorted(root.glob("raw/*/*/*")):
        if not (run / "requests.csv").exists():
            continue
        meta = json.loads((run / "meta.json").read_text())
        phases = json.loads((run / "phases.json").read_text())
        reqs = list(csv.DictReader(open(run / "requests.csv")))
        cl = list(csv.DictReader(open(run / "cluster.csv"))) if (run / "cluster.csv").exists() else []
        for ph in phases:
            dur = ph["end"] - ph["start"]
            r = [x for x in reqs if x["phase"] == ph["name"]]
            ok = [float(x["latency_s"]) for x in r if 200 <= int(x["status"]) < 300]
            c = [x for x in cl if ph["start"] <= float(x["ts"]) <= ph["end"]]
            rows_out.append({
                "app": meta["app"], "policy": meta["policy"], "run": run.name,
                "phase": ph["name"], "concurrency": ph["concurrency"],
                "duration_s": round(dur, 1), "requests": len(r), "ok": len(ok),
                "errors": len(r) - len(ok),
                "rps": round(len(ok) / dur, 3) if dur else "",
                "lat_mean_s": round(avg(ok), 4), "lat_p50_s": round(pct(ok, 50), 4),
                "lat_p95_s": round(pct(ok, 95), 4), "lat_p99_s": round(pct(ok, 99), 4),
                "lat_max_s": round(max(ok), 4) if ok else "",
                "replicas_avg": round(avg([num(x["pods_ready"]) for x in c]), 2),
                "replicas_max": mx([num(x["pods_total"]) for x in c]),
                "cpu_m_total_avg": round(avg([num(x["top_cpu_m_sum"]) for x in c]), 1),
                "cpu_m_total_max": mx([num(x["top_cpu_m_sum"]) for x in c]),
                "mem_mi_total_avg": round(avg([num(x["top_mem_mi_sum"]) for x in c]), 1),
                "mem_mi_total_max": mx([num(x["top_mem_mi_sum"]) for x in c]),
                "req_cpu_m_end": c[-1]["req_cpu_m_mean"] if c else "",
                "req_mem_mi_end": c[-1]["req_mem_mi_mean"] if c else "",
                "node_cpu_pct_max": mx([num(x["node_cpu_pct"]) for x in c]),
                "restarts_end": c[-1]["restarts"] if c else "",
                "oomkilled_end": c[-1]["oomkilled"] if c else "",
            })
    if not rows_out:
        sys.exit(f"nenhum resultado em {root}/raw")
    dest = root / "summary.csv"
    with open(dest, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows_out[0]))
        w.writeheader()
        w.writerows(rows_out)
    print(f"{len(rows_out)} linhas em {dest}")


if __name__ == "__main__":
    main()
