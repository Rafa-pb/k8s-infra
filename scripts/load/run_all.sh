#!/usr/bin/env bash
# Roda a matriz completa (baseline, 2 HPA, 2 VPA) para as apps informadas.
# Uso: scripts/load/run_all.sh cpu [memory] [io]
# Se uma execução falhar, segue para a próxima e lista as falhas no final.
cd "$(dirname "$0")/../.."
[[ $# -ge 1 ]] || { echo "uso: $0 <cpu|memory|io> [...]"; exit 1; }
declare -A POL=(
  [cpu]="baseline k8s/hpa/cpu-hpa-conservador.yaml k8s/hpa/cpu-hpa-agressivo.yaml k8s/vpa/cpu-vpa-off.yaml k8s/vpa/cpu-vpa-auto.yaml"
  [memory]="baseline k8s/hpa/memory-hpa-ram.yaml k8s/hpa/memory-hpa-hibrido.yaml k8s/vpa/memory-vpa-off.yaml k8s/vpa/memory-vpa-auto.yaml"
  [io]="baseline k8s/hpa/io-hpa-rapido.yaml k8s/hpa/io-hpa-estabilizado.yaml k8s/vpa/io-vpa-off.yaml k8s/vpa/io-vpa-auto.yaml"
)
FAILED=()
for app in "$@"; do
  for p in ${POL[$app]:?app inválida: $app}; do
    echo; echo "################ $app / $p  ($(date +%T)) ################"
    scripts/load/run_experiment.sh "$app" "$p" || FAILED+=("$app/$p")
  done
done
echo; echo "Fim: $(date +%T). Falhas: ${FAILED[*]:-nenhuma}"
