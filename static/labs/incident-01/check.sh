#!/usr/bin/env bash
# Checks that the incident was solved without shortcuts.
set -uo pipefail
CLUSTER=incident-01
K="kubectl --context kind-$CLUSTER"
NODE="$CLUSTER-worker"
failures=0
ok()  { echo "  ok      $1"; }
bad() { echo "  fail    $1"; failures=$((failures+1)); }

$K get ns ml-team >/dev/null 2>&1 || { echo "Environment not found. Run ./create.sh first."; exit 1; }

if $K -n ml-team wait --for=condition=complete job/training-7b --timeout=30s >/dev/null 2>&1; then
  ok "the training finished"
else
  bad "the training has not finished yet"
fi

if $K get node "$NODE" -o jsonpath='{range .spec.taints[*]}{.key}={.value}:{.effect}{"\n"}{end}' | grep -qx 'sku=gpu:NoSchedule'; then
  ok "the GPU node is still reserved"
else
  bad "the node taint is gone, so any pod can now take the GPU"
fi

if [ "$($K get node "$NODE" -o jsonpath='{.status.capacity.nvidia\.com/gpu}')" = "1" ]; then
  ok "the node still has one GPU"
else
  bad "the number of GPUs on the node was changed"
fi

if [ "$($K -n ml-team get job training-7b -o jsonpath='{.spec.template.spec.containers[0].resources.limits.nvidia\.com/gpu}' 2>/dev/null)" = "1" ]; then
  ok "the training still requests a GPU"
else
  bad "the training no longer requests a GPU, so it would run on CPU"
fi

echo
if [ "$failures" -eq 0 ]; then echo "Incident solved."; else echo "Still failing: $failures"; exit 1; fi
