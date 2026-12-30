---
slug: "incident-01-gpu-pod-pending"
translationKey: "incidente-01-pod-gpu-pending"
title: "Lab: the training is Pending and the GPU looks free"
description: "Free AI infrastructure lab: diagnose a GPU pod stuck in Pending on Kubernetes, on your own computer and without a GPU."
date: 2027-01-17T08:00:00-05:00
lastmod: 2026-12-30T17:00:00-05:00
categories:
  - AI
tags:
  - ai
  - infrastructure
  - gpu
  - kubernetes
  - lab
  - troubleshooting
---

This is incident 1 of a series of five. You get a broken cluster, investigate it, and fix it. A script checks the result.

You don't need a GPU or a cloud account. The lab creates a Kubernetes cluster on your computer and makes one node advertise a GPU that doesn't exist. The scheduler behaves the same way, because it only counts units of the resource.

**Time:** 20 to 30 minutes. **Level:** you already use `kubectl`.

## The ticket

> **From:** ML team
> **Priority:** high
>
> training-7b has been stuck for 20 minutes and I need the result today. Our GPU node is there, I saw it. Can you take a look?

## Set up the environment

You need [Docker](https://docs.docker.com/get-docker/), [kind](https://kind.sigs.k8s.io/), and `kubectl`. On Windows, use WSL.

```bash
mkdir incident-01 && cd incident-01
for f in create.sh environment.yaml training.yaml check.sh cleanup.sh; do
  curl -fsSLO https://rmmartins.com/labs/incident-01/$f
done
chmod +x *.sh
./create.sh
```

Read the scripts before you run them. They are short, and it's a good habit. They create a separate cluster called `incident-01` and touch nothing else. `kind` also switches your current `kubectl` context to that cluster.

## Your mission

Get the training to finish, with three conditions:

- the GPU node stays reserved for workloads that need a GPU;
- the training still requests a GPU;
- you don't invent a second GPU.

Start here:

```bash
kubectl -n ml-team get pods
```

When you think it's fixed:

```bash
./check.sh
```

## Hints

Try first. They go from the lightest to the most direct.

<details><summary>Hint 1: where to look</summary>

The pod has no logs, because the container never existed. The scheduler knows why, and it writes the reason in the pod's events.

</details>

<details><summary>Hint 2: I fixed it and it's still Pending</summary>

Read the event again. Did the message change? Then the first problem is solved and another one showed up.

</details>

<details><summary>Hint 3: is the GPU really free?</summary>

Kubernetes reserves the GPU based on what a pod requested, whether or not it's being used. Find out who requested it.

</details>

## Solution

<details><summary>Open the full solution</summary>

**1. Read the event**

```bash
kubectl -n ml-team describe pod -l app=training-7b
```

```
0/2 nodes are available:
1 node(s) had untolerated taint {node-role.kubernetes.io/control-plane: },
1 node(s) had untolerated taint {sku: gpu}.
```

The GPU node rejects pods that don't tolerate the `sku=gpu` taint. The other node is the control plane and doesn't matter here.

If your `kind` created a Kubernetes 1.35 cluster, the message doesn't say which taint it is. You only get `2 node(s) had untolerated taint(s)`. In that case, ask the node:

```bash
kubectl describe node incident-01-worker | grep -A3 Taints
```

**2. Add the toleration**

In `training.yaml`, right above `containers:`, with the same indentation:

```yaml
      tolerations:
        - key: sku
          operator: Equal
          value: gpu
          effect: NoSchedule
```

A Job's template can't be changed after it's created, so `kubectl apply` fails. Recreate it:

```bash
kubectl replace --force -f training.yaml
```

**3. Read the event again**

```
0/2 nodes are available: 1 Insufficient nvidia.com/gpu, ...
```

The GPU node's taint is no longer the problem, and the one still at the end of the line belongs to the control plane. Now there's no free GPU.

**4. Find out who has it**

```bash
kubectl get pods -A -o custom-columns='NS:.metadata.namespace,POD:.metadata.name,GPU:.spec.containers[*].resources.limits.nvidia\.com/gpu' | grep -v '<none>$'
```

`notebook-ana` holds the only GPU. Before you shut down someone's work, check whose it is:

```bash
kubectl -n ml-team get deploy notebook-ana -o yaml | head -20
```

The annotation says the test is over and it can be shut down. Without it, the right move would be to ask.

**5. Free the GPU**

```bash
kubectl -n ml-team scale deploy notebook-ana --replicas=0
./check.sh
```

The training gets scheduled on its own and finishes in a few seconds.

</details>

## What to take to work

Two problems were stacked, and the second one only appeared after the first was solved. When a fix doesn't seem to work, check whether the message changed before you undo everything.

Removing the taint would also have cleared the first part. The checker rejects that shortcut because it lets any pod take the GPU later.

The question left over isn't technical: who on your team is allowed to shut down an idle notebook?

To delete the environment:

```bash
./cleanup.sh
```

For the other failures you are likely to meet, see the [troubleshooting playbook](/troubleshooting-playbook-incidents-that-will-wake-you-at-2am/).

*The scenario is fictional, but the type of problem is real.*
