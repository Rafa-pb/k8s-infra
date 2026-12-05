# Contexto para o Claude (handoff entre PCs): Atividade 5.2 POI, Grupo 18

Leia este arquivo e o `NEXT-STEPS.md` antes de agir. Escrito em 2026-12-03.

## Quem e o quê
- Disciplina POI (UFCG/LSD), grupo 18. Usuário: André (parte dele: **testes de carga e coleta de métricas**; o restante do grupo cuida de infra/README/análise).
- Atividade 5.1 (feita): VM OpenStack `vm-k8s-grupo-18` (4 vCPU/8 GB, Ubuntu 24.04, IP privado 10.5.8.252) com Minikube (driver docker, 4 CPU/6 GB), 3 apps (cpu, memory, io) + gateway nginx, exposição por NodePort 30080.
- Atividade 5.2 (em andamento): HPA e VPA, 2 políticas de cada por app, testes de carga, métricas, gráficos e análise. Enunciado completo: ver pedido do usuário (HPA ≥2 políticas/app, VPA ≥2 políticas/app, instalação documentada, testes de carga, métricas: tempo de resposta, vazão, CPU, memória, réplicas; comparação, gráficos, documentação, tudo no repositório).
- Repositório do grupo: https://github.com/rafa-pb/k8s-infra (clone local: `C:\Users\andretmsoares\Documents\POI\k8s-infra`). Na VM: `~/demanda-provisionamento-desempenho/k8s-infra`.

## Regras do usuário (importante)
- **Não fazer commits**: ele revisa antes. Pode desenvolver scripts/arquivos localmente.
- Responder em português do Brasil.
- Ele quer sequências de comandos prontas para rodar (e tirar prints quando necessário). Prints só como evidência: um por tipo de política já basta; os dados vêm dos CSVs.
- Nunca rodar `server stop/delete` no OpenStack (aviso do grupo). Não expor senhas/credenciais (há credenciais do OpenStack em arquivos fora do repo; não copiar).

## Acesso
- SSH pelo Load Balancer: `ssh -i grupo-18.pem -p 2218 ubuntu@150.165.85.77` (pem em `C:\Users\andretmsoares\Documents\POI\grupo-18.pem`; no outro PC é preciso copiar o pem com segurança).
- Chave do host mudou após recriação da VM: se aparecer o aviso, `ssh-keygen -R "[150.165.85.77]:2218"`.
- Porta 8018 da VM NÃO escuta (o `socat` do 04-forward.sh usa 30080). Para os testes usa-se `BASE_URL="http://$(minikube ip):30080"` (minikube ip = 192.168.49.2), exportado em cada sessão tmux nova. (Possível problema da 5.1: o Load Balancer aponta para 8018; avisar o Rafael, fora do escopo da 5.2.)
- Sempre usar `tmux` na VM (`tmux new -s poi` / `tmux attach -t poi`).

## O que foi criado (tudo local em `k8s-infra`, NÃO commitado)
- `scripts/load/loadgen.py`: gerador de carga closed-loop por fases (`nome:clientes:segundos`), grava `requests.csv` e `phases.json`.
- `scripts/load/collect.py`: coletor (na VM) de réplicas, kubectl top, requests, OOM/restarts, HPA, nó; `cluster.csv` a cada 5 s.
- `scripts/load/run_experiment.sh <cpu|memory|io> <baseline|manifesto>`: reseta o estado (apaga HPA/VPA, aplica manifesto, scale 2, rollout restart), aplica a política, coleta, roda a carga e salva em `results/raw/<app>/<política>/<timestamp>/`. Para VPA: reinicia o `vpa-recommender` antes (zera o histórico) e faz aquecimento (600 s auto, 300 s off); para HPA: cooldown de 420 s; ao fim de um VPA recria os pods do app. Aborta se `BASE_URL` não responde.
- `scripts/load/run_all.sh <apps...>`: roda baseline + 2 HPA + 2 VPA de cada app.
- `scripts/load/summarize.py results` -> `results/summary.csv` (1 linha por app/política/fase).
- `scripts/load/plot.py results` -> `results/plots/*.png` (rodar no PC com matplotlib).
- **Correção em manifestos**: `k8s/hpa/io-*.yaml` e `k8s/vpa/io-*.yaml` apontavam `kind: Deployment`, mas `app-io` é StatefulSet. Trocado para `StatefulSet` (já copiado para a VM).
- Resultados baixados em `k8s-infra/results/` (raw, old, plots, summary.csv, logs). Tars em `C:\Users\andretmsoares\Documents\POI\results-*.tar.gz`.

Carga por padrão (por app): fases low/medium/high = cpu 5/20/50 clientes (`/cpu?n=3000000`), memory 5/20/40 (`/memory?size=1500`), io 5/15/30 (`/io?size=10`), com 60/90/120 s.

## Políticas (já existem em `k8s/hpa` e `k8s/vpa`)
- cpu: HPA conservador (80%, 2–4), agressivo (40%, 2–8); VPA off e auto (CPU 100m–2, RAM 64–512Mi).
- memory: HPA ram (60%, 2–6), híbrido (mem 80% ou cpu 50%, 2–8); VPA off e auto.
- io (StatefulSet): HPA rápido (cpu 45%, 2–6), estabilizado (cpu 75%, scaleDown 120 s, 2–5); VPA off e auto.
- Regra: uma política por vez por app; nunca HPA e VPA Auto juntos na mesma métrica.

## Estado dos experimentos (2026-12-03)
Válidos e completos: **cpu** (5 configs), **io** (5 configs), **memory baseline** e **memory vpa-off**.
**Contaminados** (repetição em andamento na VM): `memory-hpa-ram`, `memory-hpa-hibrido`, `memory-vpa-auto`. Causa: pods do `app-cpu` ficaram com o request do VPA-Auto (1101m cada) e ocuparam a capacidade de CPU do nó -> `FailedScheduling: Insufficient cpu` (HPA híbrido pediu 8 réplicas, só 3 ficaram prontas; VPA auto ficou com 1 pod Pending, 31 erros 502). Os runs antigos estão/devem ficar em `results/old/`.

## Resultados principais já obtidos
| App | Achado |
|---|---|
| cpu baseline | 2,5/2,9/2,9 req/s (low/med/high), latência média 2/7/18,5 s |
| cpu HPA | conservador até 4 réplicas (4,5 req/s); agressivo até 8 (5,9 req/s; p95 high 33 s por atraso de escala). Scale-down só ocorre ~372 s depois do fim da carga (janela de estabilização 300 s). O agressivo escala já na fase low (utilização é calculada sobre request 250m, enquanto o limit é 1 CPU). O nó satura (83% CPU). |
| cpu VPA | 1ª tentativa: recomendação 25m (histórico ocioso do recommender dominava) -> request 100m/limit 400m -> vazão caiu para 1,1 req/s (guardado em `results/old/cpu-vpa-*`, útil como achado). Após reiniciar o recommender: recomendação 1101m (limit 4404m, ratio mantido), ganho pequeno (3,3 req/s) porque o app é single-thread (GIL). Memória request subiu 64Mi -> 250Mi (piso do VPA), uso real ~70Mi. |
| io | vazão trava em ~3,5 req/s em todas as configs (disco compartilhado/fsync). HPA escala (rápido até 5, estabilizado até 3) sem ganho. VPA: cpu 100m->104m, mem 128->250Mi. |
| memory | baseline ~9-10 req/s; vpa-off igual ao baseline. HPA/VPA: aguardando repetição. |

Observações para a análise: o `events.txt` de cada run é do cluster inteiro (acumula eventos de runs anteriores). Variação entre execuções idênticas ~7%. `pods_ready`/`hpa_desired` são as métricas confiáveis de réplicas.

## Pendências
Ver `NEXT-STEPS.md`.
