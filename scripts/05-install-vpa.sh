#!/bin/bash
set -e

echo "1. Garantindo que o metrics-server está ativo..."
minikube addons enable metrics-server

echo "2. Clonando repositório oficial do Kubernetes Autoscaler..."
rm -rf /tmp/autoscaler
git clone --depth 1 https://github.com/kubernetes/autoscaler.git /tmp/autoscaler

echo "3. Instalando CRDs e controladores do VPA no cluster..."
cd /tmp/autoscaler/vertical-pod-autoscaler/
./hack/vpa-up.sh

echo "4. Verificando pods do VPA no namespace kube-system..."
kubectl get pods -n kube-system | grep vpa