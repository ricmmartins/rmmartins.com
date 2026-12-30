#!/usr/bin/env bash
# Incident 1: GPU pod stuck in Pending.
# Creates a disposable kind cluster and pretends one node has a GPU.
set -euo pipefail

CLUSTER=incident-01
K="kubectl --context kind-$CLUSTER"
cd "$(dirname "$0")"

for c in docker kind kubectl; do
  command -v "$c" >/dev/null || { echo "Please install: $c"; exit 1; }
done
if kind get clusters 2>/dev/null | grep -qx "$CLUSTER"; then
  echo "Cluster $CLUSTER already exists. Run ./cleanup.sh before creating it again."; exit 1
fi

kind create cluster --name "$CLUSTER" --wait 120s --config - <<'YAML'
kind: Cluster
apiVersion: kind.x-k8s.io/v1alpha4
nodes:
  - role: control-plane
  - role: worker
YAML

NODE="$CLUSTER-worker"
$K wait --for=condition=Ready "node/$NODE" --timeout=120s >/dev/null

# Advertises a GPU that does not exist. The scheduler only counts resource units.
$K patch node "$NODE" --subresource=status --type=json \
  -p '[{"op":"add","path":"/status/capacity/nvidia.com~1gpu","value":"1"}]' >/dev/null
$K label node "$NODE" accelerator=nvidia >/dev/null
$K taint node "$NODE" sku=gpu:NoSchedule >/dev/null

for _ in $(seq 1 30); do
  [ "$($K get node "$NODE" -o jsonpath='{.status.allocatable.nvidia\.com/gpu}')" = "1" ] && break
  sleep 2
done

$K create namespace ml-team >/dev/null
$K apply -f environment.yaml >/dev/null
$K -n ml-team rollout status deploy/notebook-ana --timeout=180s >/dev/null
$K apply -f training.yaml >/dev/null

cat <<TXT

Environment ready. The ticket:

  "training-7b has been stuck for 20 minutes and I need the result today."

Start here:

  kubectl --context kind-$CLUSTER -n ml-team get pods

When you think it is fixed, run ./check.sh
TXT
