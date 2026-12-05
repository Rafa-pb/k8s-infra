#!/usr/bin/env bash
# Executa UM experimento: uma aplicação + uma política (ou baseline).
#
# Uso (na VM, a partir da raiz do repositório):
#   scripts/load/run_experiment.sh <cpu|memory|io> <baseline|caminho-do-yaml>
# Exemplos:
#   scripts/load/run_experiment.sh cpu baseline
#   scripts/load/run_experiment.sh cpu k8s/hpa/cpu-hpa-agressivo.yaml
#   scripts/load/run_experiment.sh cpu k8s/vpa/cpu-vpa-auto.yaml
#
# Variáveis opcionais: BASE_URL, PHASES, COOLDOWN, WARMUP, INTERVAL, REQ_PATH, RESULTS_DIR
set -euo pipefail

APP="${1:?uso: $0 <cpu|memory|io> <baseline|k8s/hpa/x.yaml|k8s/vpa/x.yaml>}"
POLICY="${2:-baseline}"
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT"

BASE_URL="${BASE_URL:-http://localhost:8018}"
RESULTS_DIR="${RESULTS_DIR:-$ROOT/results/raw}"
INTERVAL="${INTERVAL:-5}"

case "$APP" in
  cpu)    KIND=deploy;      DEF_PATH="/cpu?n=3000000"; DEF_PHASES="low:5:60,medium:20:90,high:50:120" ;;
  memory) KIND=deploy;      DEF_PATH="/memory?size=1500"; DEF_PHASES="low:5:60,medium:20:90,high:40:120" ;;
  io)     KIND=statefulset; DEF_PATH="/io?size=10"; DEF_PHASES="low:5:60,medium:15:90,high:30:120" ;;
  *) echo "app inválida: $APP (use cpu, memory ou io)"; exit 1 ;;
esac
curl -fsS --max-time 5 "$BASE_URL/" >/dev/null \
  || { echo "ERRO: $BASE_URL não responde. Faça: export BASE_URL=\"http://\$(minikube ip):30080\""; exit 1; }
REQ_PATH="${REQ_PATH:-$DEF_PATH}"
PHASES="${PHASES:-$DEF_PHASES}"

if [[ "$POLICY" == "baseline" ]]; then
  LABEL="baseline"; DEF_COOLDOWN=0; DEF_WARMUP=0
else
  [[ -f "$POLICY" ]] || { echo "manifesto não encontrado: $POLICY"; exit 1; }
  LABEL="$(basename "$POLICY" .yaml)"
  case "$POLICY" in
    *hpa*)        DEF_COOLDOWN=420; DEF_WARMUP=0 ;;    # janela de scale-down padrão: 300 s + folga
    *vpa*auto*)   DEF_COOLDOWN=0;   DEF_WARMUP=600 ;;  # recommender precisa de histórico
    *vpa*)        DEF_COOLDOWN=0;   DEF_WARMUP=300 ;;
    *) echo "não reconheci o tipo da política"; exit 1 ;;
  esac
fi
COOLDOWN="${COOLDOWN:-$DEF_COOLDOWN}"
WARMUP="${WARMUP:-$DEF_WARMUP}"
[[ "$COOLDOWN" -gt 0 ]] && PHASES="$PHASES,cooldown:0:$COOLDOWN"

OUT="$RESULTS_DIR/$APP/$LABEL/$(date +%Y%m%d-%H%M%S)"
mkdir -p "$OUT"
echo "Saída: $OUT"

echo ">> 1/6 Reset: removendo HPAs/VPAs e restaurando $APP (2 réplicas, requests originais)"
kubectl delete hpa --all --ignore-not-found
kubectl delete vpa --all --ignore-not-found
kubectl apply -f "k8s/$APP.yaml"
kubectl scale "$KIND/app-$APP" --replicas=2
kubectl rollout restart "$KIND/app-$APP"   # descarta requests alterados por um VPA anterior
kubectl rollout status  "$KIND/app-$APP" --timeout=300s
sleep 30

if [[ "$POLICY" == *vpa* ]]; then
  # O recommender acumula histórico de TODOS os pods (mesmo sem VPA). Horas de ociosidade
  # dominariam o histograma e a recomendação ficaria em 25m. Reiniciar zera esse histórico.
  echo ">> 2a/6 Reiniciando o vpa-recommender para zerar o histórico"
  kubectl rollout restart deploy/vpa-recommender -n kube-system
  kubectl rollout status deploy/vpa-recommender -n kube-system --timeout=120s
fi

if [[ "$POLICY" != "baseline" ]]; then
  echo ">> 2/6 Aplicando política: $POLICY"
  kubectl apply -f "$POLICY"
  sleep 20
fi

echo ">> 3/6 Estado inicial"
{
  date -u +%FT%TZ
  kubectl get pods -l app=app-$APP -o wide
  kubectl get pods -l app=app-$APP \
    -o custom-columns="NAME:.metadata.name,CPU_REQ:.spec.containers[0].resources.requests.cpu,MEM_REQ:.spec.containers[0].resources.requests.memory,CPU_LIM:.spec.containers[0].resources.limits.cpu,MEM_LIM:.spec.containers[0].resources.limits.memory"
  kubectl get hpa,vpa 2>/dev/null || true
} | tee "$OUT/before.txt"
cp "$POLICY" "$OUT/policy.yaml" 2>/dev/null || true

echo ">> 4/6 Iniciando coletor de métricas (a cada ${INTERVAL}s)"
python3 scripts/load/collect.py --app "$APP" --out "$OUT/cluster.csv" --interval "$INTERVAL" &
COLLECTOR=$!
trap 'kill $COLLECTOR 2>/dev/null || true' EXIT

if [[ "$WARMUP" -gt 0 ]]; then
  echo ">> 5a/6 Aquecimento de ${WARMUP}s (carga média, NÃO entra nos resultados)"
  MED="$(echo "$PHASES" | cut -d, -f2)"
  python3 scripts/load/loadgen.py --url "$BASE_URL$REQ_PATH" \
    --phases "warmup:$(echo "$MED" | cut -d: -f2):$WARMUP" \
    --out "$OUT/warmup_requests.csv" --meta "$OUT/warmup_phases.json" | tee "$OUT/warmup.log"
  kubectl get vpa -o wide | tee "$OUT/after_warmup_vpa.txt" || true
  kubectl get pods -l app=app-$APP \
    -o custom-columns="NAME:.metadata.name,CPU_REQ:.spec.containers[0].resources.requests.cpu,MEM_REQ:.spec.containers[0].resources.requests.memory" \
    | tee -a "$OUT/after_warmup_vpa.txt"
fi

echo ">> 5/6 Teste de carga: $PHASES"
START=$(date +%s)
python3 scripts/load/loadgen.py --url "$BASE_URL$REQ_PATH" --phases "$PHASES" \
  --out "$OUT/requests.csv" --meta "$OUT/phases.json" | tee "$OUT/loadgen.log"
END=$(date +%s)

echo ">> 6/6 Estado final"
kill $COLLECTOR 2>/dev/null || true; wait $COLLECTOR 2>/dev/null || true
{
  date -u +%FT%TZ
  kubectl get pods -l app=app-$APP -o wide
  kubectl get pods -l app=app-$APP \
    -o custom-columns="NAME:.metadata.name,CPU_REQ:.spec.containers[0].resources.requests.cpu,MEM_REQ:.spec.containers[0].resources.requests.memory,CPU_LIM:.spec.containers[0].resources.limits.cpu,MEM_LIM:.spec.containers[0].resources.limits.memory,RESTARTS:.status.containerStatuses[0].restartCount"
  kubectl get hpa,vpa 2>/dev/null || true
} | tee "$OUT/after.txt"
kubectl describe hpa 2>/dev/null > "$OUT/describe_hpa.txt" || true
kubectl describe vpa 2>/dev/null > "$OUT/describe_vpa.txt" || true
kubectl get events --sort-by=.lastTimestamp > "$OUT/events.txt" || true
cat > "$OUT/meta.json" <<EOF
{"app":"$APP","policy":"$LABEL","manifest":"$POLICY","url":"$BASE_URL$REQ_PATH",
 "phases":"$PHASES","warmup_s":$WARMUP,"start":$START,"end":$END}
EOF

# deixa o cluster limpo para o próximo experimento
kubectl delete hpa --all --ignore-not-found >/dev/null
kubectl delete vpa --all --ignore-not-found >/dev/null
if [[ "$POLICY" == *vpa* ]]; then
  # o VPA altera os requests dos pods em execução; recriar devolve os valores do manifesto
  # (senão os requests inflados ocupam o nó e atrapalham os próximos experimentos)
  kubectl rollout restart "$KIND/app-$APP" >/dev/null
  kubectl rollout status "$KIND/app-$APP" --timeout=300s >/dev/null || true
fi
echo "Concluído: $OUT"
