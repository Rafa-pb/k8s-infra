#!/usr/bin/env python3
"""Gerador de carga closed-loop (sem dependências externas).

Cada fase mantém N clientes concorrentes, cada um disparando uma requisição
logo após receber a resposta da anterior. Uma fase com concorrência 0 fica
ociosa (usada para observar o scale-down).

Exemplo:
  python3 loadgen.py --url "http://localhost:8018/cpu?n=3000000" \
      --phases low:5:60,medium:20:90,high:50:120,idle:0:300 \
      --out requests.csv --meta phases.json
"""
import argparse
import csv
import json
import sys
import threading
import time
import urllib.error
import urllib.request

stop = threading.Event()


def parse_phases(spec):
    phases = []
    for item in spec.split(","):
        name, conc, secs = item.strip().split(":")
        phases.append((name, int(conc), float(secs)))
    return phases


def worker(url, deadline, phase, out, timeout):
    while not stop.is_set() and time.time() < deadline:
        t0 = time.time()
        p0 = time.perf_counter()
        status, err = 0, ""
        try:
            with urllib.request.urlopen(url, timeout=timeout) as r:
                r.read()
                status = r.status
        except urllib.error.HTTPError as e:
            status, err = e.code, "HTTPError"
        except Exception as e:  # timeout, conexão recusada, reset...
            err = type(e).__name__
        out.append((t0, phase, time.perf_counter() - p0, status, err))


def pct(sorted_vals, p):
    if not sorted_vals:
        return float("nan")
    k = (len(sorted_vals) - 1) * p / 100
    lo, hi = int(k), min(int(k) + 1, len(sorted_vals) - 1)
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (k - lo)


def report(name, rows, secs):
    ok = sorted(r[2] for r in rows if 200 <= r[3] < 300)
    err = len(rows) - len(ok)
    if not rows:
        return f"[{name}] sem requisições"
    mean = sum(ok) / len(ok) if ok else float("nan")
    return (f"[{name}] req={len(rows)} ok={len(ok)} erros={err} "
            f"rps={len(ok) / secs:.2f} média={mean:.3f}s "
            f"p50={pct(ok, 50):.3f}s p95={pct(ok, 95):.3f}s p99={pct(ok, 99):.3f}s")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", required=True)
    ap.add_argument("--phases", required=True, help="nome:concorrência:segundos,...")
    ap.add_argument("--out", required=True, help="CSV por requisição")
    ap.add_argument("--meta", help="JSON com início/fim de cada fase")
    ap.add_argument("--timeout", type=float, default=120)
    ap.add_argument("--report-every", type=float, default=10)
    a = ap.parse_args()

    out, threads, meta = [], [], []
    seen = 0
    print(f"URL: {a.url}")
    try:
        for name, conc, secs in parse_phases(a.phases):
            start = time.time()
            deadline = start + secs
            print(f"\n=== fase '{name}': {conc} clientes por {secs:.0f}s ===", flush=True)
            for _ in range(conc):
                t = threading.Thread(target=worker,
                                     args=(a.url, deadline, name, out, a.timeout),
                                     daemon=True)
                t.start()
                threads.append(t)
            phase_start_idx = len(out)
            while time.time() < deadline:
                time.sleep(min(a.report_every, max(0.1, deadline - time.time())))
                chunk = out[seen:]
                seen += len(chunk)
                ok = [r[2] for r in chunk if 200 <= r[3] < 300]
                el = int(time.time() - start)
                avg = sum(ok) / len(ok) if ok else float("nan")
                print(f"  t={el:>4}s  req={len(chunk):>4}  erros={len(chunk) - len(ok):>3}  "
                      f"média={avg:.3f}s", flush=True)
            meta.append({"name": name, "concurrency": conc,
                         "start": start, "end": time.time()})
            rows = [r for r in out[phase_start_idx:] if r[1] == name]
            print(report(name, rows, secs), flush=True)
    except KeyboardInterrupt:
        print("\nInterrompido; salvando o que foi coletado...")
        stop.set()
    stop.set()
    for t in threads:  # drena requisições em voo
        t.join(timeout=a.timeout + 5)

    with open(a.out, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["ts_start", "phase", "latency_s", "status", "error"])
        for r in sorted(out):
            w.writerow([f"{r[0]:.3f}", r[1], f"{r[2]:.4f}", r[3], r[4]])
    if a.meta:
        with open(a.meta, "w") as f:
            json.dump(meta, f, indent=2)
    print(f"\n{len(out)} requisições gravadas em {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
