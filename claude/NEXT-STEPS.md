# O que falta (Atividade 5.2, parte do André)

## 1. Terminar a repetição do memory (rodando na VM, tmux `poi`)
Na VM, o usuário iniciou (aprox. 45 min) a repetição de `memory-hpa-ram`, `memory-hpa-hibrido` e `memory-vpa-auto`, log em `results/run_memory_rerun.log`. Antes disso rodou: limpar HPA/VPA, `rollout restart` dos 3 apps, conferir `Allocated resources` do nó, mover os runs contaminados para `results/old/`.

Quando terminar:
```bash
cd ~/demanda-provisionamento-desempenho/k8s-infra
tail -3 results/run_memory_rerun.log
kubectl get pods                       # nenhum Pending
python3 scripts/load/summarize.py results
tar czf results-all.tar.gz results
```
PowerShell local (pasta `POI`):
```powershell
scp -i grupo-18.pem -P 2218 ubuntu@150.165.85.77:~/demanda-provisionamento-desempenho/k8s-infra/results-all.tar.gz .
tar xzf results-all.tar.gz -C k8s-infra
cd k8s-infra
python scripts\load\summarize.py results
python scripts\load\plot.py results
```

Verificar nos novos runs de memory:
- `memory-hpa-*`: `pods_ready` chegou ao `hpa_desired`? Nenhum `Insufficient cpu` em `events.txt` recente?
- `memory-vpa-auto`: dois pods prontos o tempo todo; `after_warmup_vpa.txt` mostra recomendação (esperado ~587m de CPU, ~420Mi de memória); 0 erros 5xx.
- Se alguma execução falhar: repetir só ela com `scripts/load/run_experiment.sh memory <manifesto>` (com `BASE_URL` exportado).

## 2. Possíveis checagens extras
- Se sobrar tempo: o `io-hpa-estabilizado` e o `cpu-hpa-agressivo` terminaram o registro com réplicas ainda acima de 2 (scale-down incompleto em 420 s). Aceitável; anotar na análise (ou repetir com `COOLDOWN=600`).
- Confirmar que os runs do `io` não foram afetados pela contaminação (parecem ok: HPA pediu 5 e teve 5).

## 3. Análise e documentação (próximo trabalho com o Claude)
- Montar as tabelas comparativas (vazão, latência média/p95, réplicas, CPU, memória, requests do VPA) por app e por fase a partir de `results/summary.csv`.
- Revisar os gráficos de `results/plots/` (série temporal e barras por fase) e ajustar se necessário.
- Escrever a seção **8.2 do README** (resultados, gráficos e análises), a metodologia (fases, cooldown, aquecimento do VPA, reinício do recommender, resets entre execuções) e as limitações: nó de 4 vCPU saturando, app CPU-bound single-thread, disco compartilhado no io, histórico do recommender, limit proporcional do VPA, variação entre execuções ~7%, scale-down de ~300 s.
- Incluir como achado o VPA-Auto "ruim" do cpu (`results/old/cpu-vpa-auto`) vs o corrigido.

## 4. Entrega no repositório (feita pelo usuário, não pelo Claude)
O usuário revisa e faz o commit/push em https://github.com/rafa-pb/k8s-infra: `scripts/load/`, `results/` (raw, old, plots, summary.csv, logs), manifestos io corrigidos, `docs/` com prints e a seção 8.2. Avisar o Rafael sobre: `services/` ausente do repositório; porta 8018 vs 30080 do socat; manifestos io corrigidos (`StatefulSet`).

## 5. Prints (opcional, só evidência)
Um print de HPA escalando (`watch -n 2 "kubectl get hpa; kubectl get pods -o wide | grep -v gateway; kubectl top pods; kubectl top node"` na fase high), um de `kubectl describe vpa`/`after_warmup_vpa.txt`, o resumo e os gráficos.

## Comandos úteis
```bash
# sessão nova na VM
cd ~/demanda-provisionamento-desempenho/k8s-infra && tmux attach -t poi || tmux new -s poi
export BASE_URL="http://$(minikube ip):30080"; curl -s $BASE_URL/      # deve responder: online
# um experimento isolado
scripts/load/run_experiment.sh <cpu|memory|io> <baseline|k8s/hpa/x.yaml|k8s/vpa/x.yaml>
# recalibrar rápido (não grava nada útil; apagar results/raw/<app>/baseline depois)
PHASES="low:5:20,high:30:20" scripts/load/run_experiment.sh cpu baseline
```
