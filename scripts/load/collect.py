#!/usr/bin/env python3
"""Coletor de métricas do cluster (roda na VM, usa kubectl).

Amostra a cada --interval segundos e grava uma linha no CSV com réplicas,
uso de CPU/memória dos pods (kubectl top), requests atuais (mudam com o VPA),
restarts/OOMKilled, estado do HPA e uso do nó. Encerra com Ctrl-C ou SIGTERM.
"""
import argparse
import csv
import json
import signal
import subprocess
import sys
import time

KIND = {"cpu": "deployment", "memory": "deployment", "io": "statefulset"}
COLS = ["ts", "pods_total", "pods_ready", "replicas_spec", "hpa_desired",
        "hpa_cpu_pct", "hpa_mem_pct", "top_cpu_m_sum", "top_cpu_m_max",
        "top_mem_mi_sum", "top_mem_mi_max", "req_cpu_m_mean", "req_mem_mi_mean",
        "restarts", "oomkilled", "node_cpu_pct", "node_mem_pct"]
running = True


def kubectl(*args):
    try:
        r = subprocess.run(["kubectl", *args], capture_output=True, text=True, timeout=25)
        return r.stdout if r.returncode == 0 else ""
    except Exception:
        return ""


def cpu_m(q):
    if q.endswith("n"):
        return float(q[:-1]) / 1e6
    if q.endswith("u"):
        return float(q[:-1]) / 1e3
    if q.endswith("m"):
        return float(q[:-1])
    return float(q) * 1000


def mem_mi(q):
    units = {"Ki": 1 / 1024, "Mi": 1, "Gi": 1024, "K": 1000 / 1048576,
             "M": 1e6 / 1048576, "G": 1e9 / 1048576}
    for u, f in units.items():
        if q.endswith(u):
            return float(q[:-len(u)]) * f
    return float(q) / 1048576


def sample(app):
    row = {c: "" for c in COLS}
    row["ts"] = f"{time.time():.3f}"

    out = kubectl("get", "pods", "-l", f"app={app}", "-o", "json")
    if out:
        pods = json.loads(out)["items"]
        ready = restarts = oom = 0
        rc, rm = [], []
        for p in pods:
            cs = p.get("status", {}).get("containerStatuses", [])
            if cs and all(c.get("ready") for c in cs) and not p["metadata"].get("deletionTimestamp"):
                ready += 1
            for c in cs:
                restarts += c.get("restartCount", 0)
                term = c.get("lastState", {}).get("terminated", {})
                if term.get("reason") == "OOMKilled":
                    oom += 1
            req = p["spec"]["containers"][0].get("resources", {}).get("requests", {})
            if "cpu" in req:
                rc.append(cpu_m(req["cpu"]))
            if "memory" in req:
                rm.append(mem_mi(req["memory"]))
        row.update(pods_total=len(pods), pods_ready=ready, restarts=restarts, oomkilled=oom)
        if rc:
            row["req_cpu_m_mean"] = f"{sum(rc) / len(rc):.0f}"
        if rm:
            row["req_mem_mi_mean"] = f"{sum(rm) / len(rm):.0f}"

    top = kubectl("top", "pods", "-l", f"app={app}", "--no-headers")
    cs_, ms_ = [], []
    for line in top.splitlines():
        parts = line.split()
        if len(parts) >= 3:
            cs_.append(cpu_m(parts[1]))
            ms_.append(mem_mi(parts[2]))
    if cs_:
        row.update(top_cpu_m_sum=f"{sum(cs_):.0f}", top_cpu_m_max=f"{max(cs_):.0f}",
                   top_mem_mi_sum=f"{sum(ms_):.0f}", top_mem_mi_max=f"{max(ms_):.0f}")

    out = kubectl("get", KIND[app.removeprefix("app-")], app, "-o", "json")
    if out:
        row["replicas_spec"] = json.loads(out)["spec"].get("replicas", "")

    out = kubectl("get", "hpa", "-o", "json")
    if out:
        for h in json.loads(out)["items"]:
            if h["spec"]["scaleTargetRef"]["name"] != app:
                continue
            row["hpa_desired"] = h.get("status", {}).get("desiredReplicas", "")
            for m in h.get("status", {}).get("currentMetrics", []) or []:
                res = m.get("resource", {})
                val = res.get("current", {}).get("averageUtilization", "")
                if res.get("name") == "cpu":
                    row["hpa_cpu_pct"] = val
                elif res.get("name") == "memory":
                    row["hpa_mem_pct"] = val

    node = kubectl("top", "node", "--no-headers").split()
    if len(node) >= 5:
        row["node_cpu_pct"] = node[2].rstrip("%")
        row["node_mem_pct"] = node[4].rstrip("%")
    return row


def main():
    global running
    ap = argparse.ArgumentParser()
    ap.add_argument("--app", required=True, choices=KIND, help="cpu | memory | io")
    ap.add_argument("--out", required=True)
    ap.add_argument("--interval", type=float, default=5)
    a = ap.parse_args()
    app = f"app-{a.app}"

    def _stop(*_):
        global running
        running = False
    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)

    with open(a.out, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLS)
        w.writeheader()
        while running:
            t0 = time.time()
            w.writerow(sample(app))
            f.flush()
            while running and time.time() - t0 < a.interval:
                time.sleep(0.2)
    return 0


if __name__ == "__main__":
    sys.exit(main())
