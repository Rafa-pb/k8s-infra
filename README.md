Aqui está o arquivo completo formatado em um único bloco de código Markdown (delimitado por quatro crases ` ` ```` para que os blocos internos de bash e texto não quebrem a renderização):

```markdown
# Infraestrutura Kubernetes: Provisionamento Dinâmico com HPA e VPA (POI)

**Disciplina:** Provisionamento e Otimização de Infraestrutura (POI), UFCG / LSD
**Grupo:** Grupo 18
**Integrantes:**
* Rafael Alencar Adelino de Lima
* Heitor de Souza Alves - 123110811
* André Tharssys Marques Soares - 123110543

```

---

## 1. Visão geral e arquitetura

Este repositório contém o código das três aplicações (CPU-bound, Memory-bound e I/O-bound), os Dockerfiles, os manifestos Kubernetes (Deployments, StatefulSet, Services, HPA e VPA) e os scripts usados para executá-las em um cluster **Minikube** hospedado em uma VM da nuvem **OpenStack** do LSD/UFCG. As imagens são construídas a partir do código deste repositório, e não baixadas de registries externos.

### Fluxo de tráfego externo

```text
Cliente externo
      │
      ▼  http://150.165.85.77:8018/{cpu|memory|io}
OpenStack Load Balancer (poi-atividades)
      │  Listener TCP :8018 -> pool-app-grupo-18 -> 10.5.8.252:8018
      ▼
VM OpenStack (vm-k8s-grupo-18, 10.5.8.252)
      │  socat (serviço systemd): :8018 -> <minikube-ip>:30080
      ▼
Service app-gateway (NodePort 30080)
      │
      ▼
Pods app-gateway (nginx, 2 réplicas)
      ├── /cpu    ──► Service app-cpu    (ClusterIP :8080) ──► Deployment app-cpu    (2 réplicas iniciais)
      ├── /memory ──► Service app-memory (ClusterIP :8080) ──► Deployment app-memory (2 réplicas iniciais)
      └── /io     ──► Service app-io     (ClusterIP :8080) ──► StatefulSet app-io    (2 réplicas iniciais, PVC 2Gi cada)

```

Somente o gateway é exposto fora do cluster. Os três backends são acessíveis apenas por Services `ClusterIP`.

---

## 2. Infraestrutura na nuvem OpenStack

### 2.1 Limpeza de recursos anteriores

Antes de criar o novo ambiente, foram removidos os recursos do Grupo 18 das atividades anteriores (VMs, volumes, snapshots e members de pool que apontavam para a VM antiga). Recursos de outros grupos e do professor não foram alterados.

### 2.2 Criação da VM `vm-k8s-grupo-18`

* **Flavor:** `general.large` (4 vCPUs, 8 GB de RAM)
* **Imagem:** `ubuntu-24.04` LTS
* **Keypair:** `grupo-18`
* **Security group:** `sg-grupo-18`
* **Rede:** `provider`
* **IP privado:** `10.5.8.252`

A primeira VM foi criada com o flavor `general.medium` (IP `10.5.10.15`) e substituída por uma `general.large`, para atender o mínimo de 4 vCPUs e 8 GB de RAM.

```bash
openstack server create \
  --flavor general.large \
  --image ubuntu-24.04 \
  --key-name grupo-18 \
  --security-group sg-grupo-18 \
  --network provider \
  --wait vm-k8s-grupo-18

openstack server show vm-k8s-grupo-18 -c addresses

```

### 2.3 Security group

Além do SSH (22), foi liberada a porta TCP **8018**, usada pelo Load Balancer para alcançar a VM:

```bash
openstack security group rule create --proto tcp --dst-port 8018 --ingress sg-grupo-18

```

### 2.4 Acesso SSH pelo Load Balancer

As VMs da rede `provider` possuem apenas IP interno. O acesso administrativo é feito pelo Load Balancer compartilhado `poi-atividades` (`150.165.85.77`):

* **Listener:** `listener-ssh-grupo18`, TCP, porta externa `2218`
* **Pool:** `8328d252-36c7-4124-84f9-846a98db4b42`
* **Member:** `10.5.8.252:22`

```bash
openstack loadbalancer member create \
  --subnet-id 17de9c72-e5dc-4da0-ae0a-013f7e42400e \
  --address 10.5.8.252 \
  --protocol-port 22 \
  --wait 8328d252-36c7-4124-84f9-846a98db4b42

ssh -i grupo-18.pem -p 2218 ubuntu@150.165.85.77

```

---

## 3. Instalação e configuração do cluster Kubernetes

Os scripts ficam em `scripts/`:

| Script | Função |
| --- | --- |
| `01-install.sh` | Instala Docker, kubectl, Minikube, socat e git e adiciona o usuário ao grupo `docker` |
| `02-start-minikube.sh` | Cria o cluster com `minikube start --driver=docker --cpus=4 --memory=6144` |
| `03-build-deploy.sh` | Constrói as 4 imagens com `minikube image build` e aplica os manifestos de `k8s/` |
| `04-forward.sh` | Cria o serviço systemd com `socat`, encaminhando a porta 8018 da VM ao NodePort 30080 |
| `05-install-vpa.sh` | Habilita o `metrics-server`, clona o `kubernetes/autoscaler` e instala os CRDs e controladores do VPA |

---

## 4. Deploy das aplicações e justificativa dos workloads

As imagens são construídas no próprio Minikube a partir do código do repositório (`services/`), com `imagePullPolicy: Never`:

* `app-cpu:1.0`: calcula a soma de `i * i` para `n` iterações (CPU-bound), `GET /cpu?n=`
* `app-memory:1.0`: aloca e soma uma matriz `size x size` em RAM (memory-bound), `GET /memory?size=`
* `app-io:1.0`: executa ciclos de escrita com `fsync` e leitura de blocos de 1 MB em disco (I/O-bound), `GET /io?size=`
* `app-gateway:1.0`: nginx que roteia `/cpu`, `/memory` e `/io` para os Services internos

### 4.1 Objetos Kubernetes e justificativas (`k8s/`)

| Aplicação | Objeto | Réplicas | requests | limits |
| --- | --- | --- | --- | --- |
| app-cpu | Deployment | 2 | 250m / 64Mi | 1 CPU / 256Mi |
| app-memory | Deployment | 2 | 100m / 256Mi | 500m / 1Gi |
| app-io | StatefulSet + PVC | 2 | 100m / 128Mi | 500m / 512Mi |
| app-gateway | Deployment | 2 | 50m / 32Mi | 200m / 128Mi |

1. **`Deployment` para `app-cpu` e `app-memory`.** As duas aplicações não dependem de estado persistente: cada requisição é independente e os logs em `/data` são auxiliares (volume `emptyDir`). O Deployment fornece self-healing, rolling update e escala simples, e as 2 réplicas dão disponibilidade caso um pod seja recriado.
2. **`StatefulSet` com `volumeClaimTemplates` para `app-io`.** É a aplicação que grava dados em disco de forma relevante (arquivos de 1 MB com `fsync` e logs). Cada réplica recebe seu próprio PVC de 2Gi (`data-app-io-0`, `data-app-io-1`) e uma identidade estável (`app-io-0`, `app-io-1`). Assim, os logs e o volume sobrevivem a reinícios do pod e não se misturam entre réplicas. O Service headless `app-io-headless` dá o nome DNS estável a cada pod.
3. **`requests` e `limits` em todos os containers.** O limite de memória do `app-memory` (1Gi) faz com que um `size` muito grande cause apenas o OOMKill do pod, e não do nó. O `app-cpu` tem teto de 1 CPU, que é o máximo aproveitável por um processo Python limitado pelo GIL. Além disso, a definição explícita de `requests` é pré-requisito para o cálculo percentual do HPA e para a linha de base do VPA.
4. **Probes de readiness e liveness com `timeoutSeconds` e `failureThreshold` folgados.** Requisições pesadas (CPU, memória e I/O com `fsync`) podem bloquear o pod por bastante tempo. Probes agressivas fariam o Kubernetes matar pods saudáveis durante a carga.
5. **Services `ClusterIP` para os backends e `NodePort` (30080) só para o gateway.** Uma única porta de entrada simplifica o Load Balancer e evita abrir portas desnecessárias. Os nomes `app-cpu`, `app-memory` e `app-io` são usados pelo `nginx.conf` do gateway.
6. **Gateway nginx como Deployment.** Faz o roteamento por caminho (`/cpu`, `/memory`, `/io`) com o `nginx.conf` versionado em `services/gateway/`, e responde `online` na raiz `/` (usada também como readiness probe). O `proxy_read_timeout` de 300 s sustenta requisições longas.

---

## 5. Exposição externa e Load Balancer

### 5.1 Encaminhamento na VM (`socat` + systemd)

Com o driver `docker`, o IP do Minikube (`minikube ip`, ex.: `192.168.49.2`) só é alcançável de dentro da VM. O script `scripts/04-forward.sh` cria o serviço `minikube-fwd`, que escuta na porta **8018** da VM e encaminha para `<minikube-ip>:30080`:

```bash
sudo systemctl status minikube-fwd --no-pager
sudo ss -tlnp | grep 8018
curl "http://localhost:8018/"

```

### 5.2 Load Balancer `poi-atividades`

O pool da aplicação do Grupo 18 (`pool-app-grupo-18`) aponta para a VM na porta 8018:

```bash
openstack loadbalancer member create \
  --subnet-id 17de9c72-e5dc-4da0-ae0a-013f7e42400e \
  --address 10.5.8.252 \
  --protocol-port 8018 \
  --wait pool-app-grupo-18

openstack loadbalancer member list pool-app-grupo-18

```

O member deve ficar com `operating_status: ONLINE` após o health check.

### 5.3 Validação remota

```bash
curl "http://150.165.85.77:8018/"
curl "http://150.165.85.77:8018/cpu?n=20000000"
curl "http://150.165.85.77:8018/memory?size=1000"
curl "http://150.165.85.77:8018/io?size=10"

```

Respostas esperadas: `online`, e JSON com `"type": "CPU-bound"`, `"memory-bound"` e `"I/O-bound"`.

---

## 6. Instalação e Configuração de HPA e VPA

Para suportar o provisionamento dinâmico horizontal e vertical no cluster Minikube, foram instalados os serviços de coleta de métricas e os controladores do Vertical Pod Autoscaler.

### 6.1 Instalação do Metrics Server e VPA (`scripts/05-install-vpa.sh`)

O **Metrics Server** fornece métricas em tempo real via Metrics API (`kubectl top`), exigidas pelo HPA. Como o **VPA** não acompanha o Minikube nativamente, sua instalação foi automatizada no script `scripts/05-install-vpa.sh`:

```bash
chmod +x scripts/05-install-vpa.sh
./scripts/05-install-vpa.sh

```

**O que o script executa:**

1. Habilita o addon oficial `metrics-server` no Minikube (`minikube addons enable metrics-server`).
2. Clona o repositório oficial `kubernetes/autoscaler` contendo os manifestos e geradores de certificados TLS da release estável do VPA (`vertical-pod-autoscaler-1.8.1`).
3. Executa `./hack/vpa-up.sh` em `vertical-pod-autoscaler/`, implantando os CRDs (`VerticalPodAutoscaler` e `VerticalPodAutoscalerCheckpoint`), regras RBAC, certificados webhook e os três controladores no namespace `kube-system`:
* `vpa-recommender`: monitora o histórico de uso de recursos e calcula recomendações (`Target`, `Lower Bound` e `Upper Bound`).
* `vpa-updater`: verifica pods cujos recursos divergem da recomendação e realiza a evicção controlada para recriação.
* `vpa-admission-controller`: intercepta a criação de novos pods via webhook e injeta os `requests`/`limits` recomendados.



**Validação dos serviços ativos (`kubectl get pods -n kube-system`):**

```text
NAME                                        READY   STATUS    RESTARTS   AGE
metrics-server-768f9f6999-9m475             1/1     Running   0          45m
vpa-admission-controller-54bf55d747-jvqwh   1/1     Running   0          6m56s
vpa-recommender-785f59768d-q6cms            1/1     Running   0          6m58s
vpa-updater-7d644d7885-z6wsr                1/1     Running   0          6m59s

```

---

## 7. Políticas de Provisionamento Configuradas

Foram definidas **duas políticas distintas de HPA** (`k8s/hpa/`) e **duas políticas distintas de VPA** (`k8s/vpa/`) para cada uma das três aplicações (`app-cpu`, `app-memory` e `app-io`), totalizando **12 manifestos YAML**.

### 7.1 Políticas de Provisionamento Horizontal (HPA — `k8s/hpa/`)

| Aplicação | Alvo (`scaleTargetRef`) | Arquivo | Perfil | Métrica Alvo | Réplicas (Min / Max) | Comportamento Esperado |
| --- | --- | --- | --- | --- | --- | --- |
| `app-cpu` | `Deployment/app-cpu` | `k8s/hpa/cpu-hpa-conservador.yaml` | Conservador | CPU `80%` | `2` / `4` | Escala apenas sob saturação elevada, priorizando economia de recursos. |
| `app-cpu` | `Deployment/app-cpu` | `k8s/hpa/cpu-hpa-agressivo.yaml` | Agressivo | CPU `40%` | `2` / `8` | Escala preventivamente antes da saturação para manter baixa latência. |
| `app-memory` | `Deployment/app-memory` | `k8s/hpa/memory-hpa-ram.yaml` | Foco em RAM | Memória `60%` | `2` / `6` | Escala exclusivamente pelo consumo de memória das matrizes alocadas. |
| `app-memory` | `Deployment/app-memory` | `k8s/hpa/memory-hpa-hibrido.yaml` | Híbrida (RAM + CPU) | Mem `80%` ou CPU `50%` | `2` / `8` | Reage tanto ao crescimento de alocação em RAM quanto ao esforço de soma na CPU. |
| `app-io` | `StatefulSet/app-io` | `k8s/hpa/io-hpa-rapido.yaml` | Reação Rápida | CPU `45%` | `2` / `6` | Aumenta réplicas rapidamente (provisionando novos PVCs) para dividir concorrência de disco. |
| `app-io` | `StatefulSet/app-io` | `k8s/hpa/io-hpa-estabilizado.yaml` | Estabilizado | CPU `75%` (`scaleDown: 120s`) | `2` / `5` | Evita oscilação (*flapping*) mantendo réplicas ativas por 2 minutos após pico de I/O. |

### 7.2 Políticas de Provisionamento Vertical (VPA — `k8s/vpa/`)

| Aplicação | Alvo (`targetRef`) | Arquivo | Modo (`updateMode`) | Limites (`minAllowed` / `maxAllowed`) | Comportamento Esperado |
| --- | --- | --- | --- | --- | --- |
| `app-cpu` | `Deployment/app-cpu` | `k8s/vpa/cpu-vpa-off.yaml` | `"Off"` | Sem alteração automática | Apenas observa o uso histórico e calcula recomendações (`Target`, `Lower`, `Upper`). |
| `app-cpu` | `Deployment/app-cpu` | `k8s/vpa/cpu-vpa-auto.yaml` | `"Auto"` | CPU `100m`–`2000m`, RAM `64Mi`–`512Mi` | Recria os pods automaticamente ajustando `requests`/`limits` conforme a carga de CPU. |
| `app-memory` | `Deployment/app-memory` | `k8s/vpa/memory-vpa-off.yaml` | `"Off"` | Sem alteração automática | Modo passivo de recomendação para dimensionamento de memória. |
| `app-memory` | `Deployment/app-memory` | `k8s/vpa/memory-vpa-auto.yaml` | `"Auto"` | CPU `100m`–`1000m`, RAM `64Mi`–`1Gi` | Ajusta verticalmente CPU e RAM para evitar *OOMKilled* sob matrizes maiores. |
| `app-io` | `StatefulSet/app-io` | `k8s/vpa/io-vpa-off.yaml` | `"Off"` | Sem alteração automática | Modo passivo de recomendação para operações de disco. |
| `app-io` | `StatefulSet/app-io` | `k8s/vpa/io-vpa-auto.yaml` | `"Auto"` | CPU `100m`–`1500m`, RAM `64Mi`–`512Mi` | Redimensiona verticalmente os pods do StatefulSet preservando seus PVCs. |

---

## 8. Metodologia de Testes de Carga e Coleta de Métricas

> **Regra operacional:** Aplique e remova **apenas uma política por aplicação de cada vez** (`kubectl apply -f ...` antes do teste e `kubectl delete -f ...` após a coleta). Nunca ative dois HPAs simultaneamente sobre o mesmo workload, nem combine HPA e VPA em modo `"Auto"` na mesma métrica.

### 8.1 Execução dos experimentos

Com o gateway exposto (`[http://150.165.85.77:8018](http://150.165.85.77:8018)` externamente ou `http://localhost:8018` na VM):

1. **Monitoramento em tempo real (terminal secundário na VM):**
```bash
watch -n 2 "kubectl get hpa; echo '---'; kubectl top pods"

```


2. **Exemplo de ciclo para HPA:**
```bash
kubectl apply -f k8s/hpa/cpu-hpa-agressivo.yaml
ab -n 3000 -c 50 "http://150.165.85.77:8018/cpu?n=3000000"
kubectl describe hpa hpa-cpu-agressivo
kubectl delete -f k8s/hpa/cpu-hpa-agressivo.yaml

```


3. **Exemplo de ciclo para VPA:**
```bash
kubectl apply -f k8s/vpa/cpu-vpa-auto.yaml
ab -n 3000 -c 50 "http://150.165.85.77:8018/cpu?n=3000000"
kubectl describe vpa vpa-cpu-auto
kubectl get pods -o custom-columns="NAME:.metadata.name,CPU_REQ:.spec.containers[0].resources.requests.cpu,MEM_REQ:.spec.containers[0].resources.requests.memory"
kubectl delete -f k8s/vpa/cpu-vpa-auto.yaml

```



### 8.2 Resultados, Gráficos e Análises Comparativas

*(Seção reservada para inclusão das tabelas comparativas de vazão, tempo de resposta, utilização de CPU/memória, quantidade de réplicas atingida e gráficos dos experimentos).*

---

## 9. Limitações conhecidas e melhorias futuras

* O `socat` guarda o IP do Minikube no arquivo do serviço. Se o IP mudar, é preciso rodar `04-forward.sh` novamente.
* Após reiniciar a VM, o Minikube precisa de `minikube start` manual, e o `minikube-fwd` só funciona depois disso.
* O gateway nginx faz o papel de um Ingress. Uma evolução natural é usar o recurso nativo `Ingress` com o addon do Minikube.
* O StatefulSet do I/O usa o storage class `standard` do Minikube (`hostPath`), adequado a um ambiente de laboratório, não de produção.
* Em cenários onde `app-io` escala horizontalmente via HPA, cada nova réplica (`app-io-2`, `app-io-3`, etc.) cria automaticamente um novo `PersistentVolumeClaim` de 2Gi, o que exige atenção ao espaço em disco alocado no nó Minikube.

---

## 10. Estrutura do repositório

```text
.
├── services/
│   ├── cpu/            # server.py + Dockerfile
│   ├── memory/         # server.py + Dockerfile
│   ├── io/             # server.py + Dockerfile
│   └── gateway/        # nginx.conf + Dockerfile
├── k8s/
│   ├── cpu.yaml        # Deployment + Service
│   ├── memory.yaml     # Deployment + Service
│   ├── io.yaml         # StatefulSet + PVCs + Services (ClusterIP e headless)
│   ├── gateway.yaml    # Deployment + Service NodePort 30080
│   ├── hpa/            # 6 políticas de HorizontalPodAutoscaler (2 por aplicação)
│   └── vpa/            # 6 políticas de VerticalPodAutoscaler (2 por aplicação)
├── scripts/
│   ├── 01-install.sh
│   ├── 02-start-minikube.sh
│   ├── 03-build-deploy.sh
│   ├── 04-forward.sh
│   └── 05-install-vpa.sh
├── openstack/          # comandos do Load Balancer e do security group
├── docs/               # documentação, gráficos e prints
└── requirements.txt

```

```

```
