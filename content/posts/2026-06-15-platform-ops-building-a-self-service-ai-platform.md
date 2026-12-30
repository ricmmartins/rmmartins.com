---
slug: "platform-ops-building-a-self-service-ai-platform"
aliases:
  - "/2026/06/15/platform-ops-building-a-self-service-ai-platform/"
translationKey: "platform-ops-construindo-uma-plataforma-ai-self-service"
title: "Platform ops: building a self-service AI platform"
description: "You've become the bottleneck. Multi-tenancy, GPU scheduling, Kueue, quotas, priority classes, and how to stop being a help desk and become a platform engineer."
date: 2026-06-15T10:00:00-04:00
lastmod: 2026-12-30T17:00:00-05:00
categories:
  - AI
  - Azure
tags:
  - ai
  - infrastructure
  - azure
  - platform-engineering
  - kubernetes
  - kueue
  - multi-tenancy
  - gpu-scheduling
series:
  - "AI for Infrastructure Engineers"
---

Tenth post in the series. In the [previous one](/2026/06/11/cost-engineering-for-ai-when-idle-gpus-cost-more-than-your-car/), we controlled costs with Spot VMs, right-sizing, and FinOps. Now for the next problem: how to stop being a human help desk for GPU access.

**tl;dr**

- Self-service AI platforms need isolation, quotas, and scheduling together.
- The goal is fewer tickets, not faster manual provisioning.

## The Slack channel that ate your calendar

Six months ago, you provisioned a single GPU VM for the ML team. Configured drivers, mounted storage, closed the ticket. Felt like any other infrastructure request.

Today, you have four teams, three AKS clusters, dozens of GPU node pools, and a growing collection of Azure OpenAI endpoints. Each team wants their own resources, their own quotas, and their own SLAs. Your DMs have turned into a help desk: "Can we get more GPUs?" "Why is my training job Pending?" "Who's using all the A100s?"

This is the inflection point. You're no longer "supporting AI projects." You are the bottleneck of an AI platform. The fix isn't working harder. It's building the systems, policies, and automation that let teams self-serve without turning the place into chaos.

## From AI project to AI platform

Platform engineering isn't new. You've been doing it for years with web apps, databases, and CI/CD. It means reusable, self-service infrastructure that teams can consume without filing tickets. Golden paths. Opinionated workflows that are tested end to end.

AI infra follows the same principle. Instead of provisioning GPU VMs ad hoc, you build templates. Instead of creating namespaces manually, you offer a self-service portal. Instead of answering "how do I deploy a model?", you offer a pipeline that does it.

**Infra ↔ AI translation:** Platform engineering is the same discipline you already know, now applied to GPU compute, model registries, and inference endpoints instead of web apps and SQL databases. The abstraction layers change; the reasoning doesn't.

## What to automate vs. what to gate

| Category | Self-service | Requires approval |
|----------|:---:|:---:|
| Dev/test namespaces | ✅ | |
| Small GPU allocations (1-2 GPUs) | ✅ | |
| Production inference endpoints | | ✅ |
| Large training jobs (8+ GPUs) | | ✅ |
| New cluster provisioning | | ✅ |
| Jupyter notebook environments | ✅ | |
| Azure OpenAI endpoint creation | | ✅ |
| Storage volumes for datasets | ✅ | |

**Rule:** If a mistake costs less than a few hundred dollars and can be reverted in minutes, make it self-service. If it involves expensive resources, production traffic, or cross-team impact, put a gate on it.

## Multi-tenancy: isolation vs. efficiency

| Isolation level | Cost efficiency | Security boundary | Operational overhead | Best for |
|----------------|----------------|-------------------|---------------------|----------|
| **Namespace** | ⭐⭐⭐⭐⭐ | Low | Low | Trusted teams sharing a cluster |
| **Node pool** | ⭐⭐⭐⭐ | Medium | Medium | Teams needing dedicated GPU types |
| **Cluster** | ⭐⭐⭐ | High | High | Teams with different compliance requirements |
| **Subscription** | ⭐⭐ | Very high | Very high | Regulated workloads, separate billing |

Most organizations land on a hybrid: one or two shared clusters with per-team namespaces and dedicated GPU node pools, plus separate clusters for production inference and regulated workloads.

### RBAC scoping by namespace

```yaml
# team-data-science-role.yaml
apiVersion: rbac.authorization.k8s.io/v1
kind: Role
metadata:
  namespace: team-data-science
  name: gpu-workload-role
rules:
  - apiGroups: [""]
    resources: ["pods", "services", "configmaps", "persistentvolumeclaims"]
    verbs: ["get", "list", "watch", "create", "update", "patch", "delete"]
  - apiGroups: [""]
    resources: ["pods/log", "events"]
    verbs: ["get", "list", "watch"]
  - apiGroups: ["batch"]
    resources: ["jobs"]
    verbs: ["get", "list", "watch", "create", "update", "patch", "delete"]
  - apiGroups: ["batch.volcano.sh"]
    resources: ["jobs"]
    verbs: ["get", "list", "watch", "create", "update", "patch", "delete"]
  - apiGroups: ["apps"]
    resources: ["deployments"]
    verbs: ["get", "list", "watch", "create", "update", "patch", "delete"]
  - apiGroups: ["kueue.x-k8s.io"]
    resources: ["localqueues", "workloads"]
    verbs: ["get", "list", "watch"]
---
apiVersion: rbac.authorization.k8s.io/v1
kind: RoleBinding
metadata:
  namespace: team-data-science
  name: gpu-workload-binding
subjects:
  - kind: Group
    name: <entra-group-object-id>
    apiGroup: rbac.authorization.k8s.io
roleRef:
  kind: Role
  name: gpu-workload-role
  apiGroup: rbac.authorization.k8s.io
```

The binding points to the object ID of the team's Entra ID group, which requires a cluster with [Entra integration](https://learn.microsoft.com/azure/aks/kubernetes-rbac-entra-id). They deploy workloads in their namespace, but can't touch other teams' resources or cluster-level objects. `patch` is there because `kubectl apply` needs it to change something that already exists, and `pods/log` because without it every failed job comes back to you as a ticket.

RBAC controls which objects the team creates, not what is inside them. Someone who can create a pod can ask for a privileged container or mount a node directory, and use that to get out of the namespace. Close that door with Pod Security Admission, by labeling the namespace `pod-security.kubernetes.io/enforce: baseline`. Containers still share the node's kernel, which is why the table marks namespace isolation as low.

### Resource quotas (without this, one team eats all the GPUs)

```yaml
# team-data-science-quota.yaml
apiVersion: v1
kind: ResourceQuota
metadata:
  namespace: team-data-science
  name: gpu-quota
spec:
  hard:
    requests.cpu: "64"
    requests.memory: 256Gi
    requests.nvidia.com/gpu: "8"
    limits.cpu: "128"
    limits.memory: 512Gi
    pods: "50"
```

This limits the team to 8 GPUs, 64 CPU cores, and 256 GiB of memory. They can distribute across pods however they want (one job with 8 GPUs or eight jobs with 1 GPU each), but can't exceed the total. For extended resources such as GPUs, quota only works with the [`requests.` prefix](https://kubernetes.io/docs/concepts/policy/resource-quotas/). The API accepts `limits.nvidia.com/gpu` without complaint, but it blocks nothing.

There is a side effect. Once the quota covers CPU and memory, any pod that doesn't declare those values is rejected. A `LimitRange` fills in defaults:

```yaml
# team-data-science-limitrange.yaml
apiVersion: v1
kind: LimitRange
metadata:
  namespace: team-data-science
  name: container-defaults
spec:
  limits:
    - type: Container
      defaultRequest:
        cpu: "1"
        memory: 4Gi
      default:
        cpu: "2"
        memory: 8Gi
```

> **Watch out:** ResourceQuotas act at admission time, not in the scheduler. A Deployment or Job over quota is created normally, and the error shows up in its events when it tries to create the pods. If you lower a quota below current usage, existing pods aren't evicted. New pods will be rejected. Plan quota changes during maintenance windows.

### Network isolation between namespaces

```yaml
# deny-cross-namespace.yaml
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  namespace: team-data-science
  name: deny-other-namespaces
spec:
  podSelector: {}
  policyTypes:
    - Ingress
    - Egress
  ingress:
    - from:
        - podSelector: {}
  egress:
    - to:
        - podSelector: {}
    - to:
        - namespaceSelector:
            matchLabels:
              kubernetes.io/metadata.name: kube-system
          podSelector:
            matchLabels:
              k8s-app: kube-dns
      ports:
        - protocol: UDP
          port: 53
        - protocol: TCP
          port: 53
```

Pods within the namespace can talk to each other, and this policy restricts both ingress and egress to the same namespace. The DNS rule is there because without it the pods can't resolve any name. Everything else outside the namespace is blocked, including Blob Storage, the model registry, and Azure OpenAI, so add those rules before using it in production.

On AKS, NetworkPolicy only works if the cluster has a [policy engine](https://learn.microsoft.com/azure/aks/use-network-policies), such as Cilium. Without one, the object is created and nothing is blocked. Test it with a `curl` between two namespaces.

## GPU scheduling and queues

### The fundamental problem

GPU is finite and expensive. In East US, pay-as-you-go Linux, a node with one A100 (`Standard_NC24ads_A100_v4`) costs about $3.67 per hour and one with four (`Standard_NC96ads_A100_v4`) about $14.69, as of December 2026. With 20 nodes and 4 teams, first-come-first-served scheduling creates friction fast. Training jobs monopolize GPUs for hours. Inference gets starved. Scientists submit 10 jobs at once and wonder why only 2 are running.

### Priority classes

```yaml
# priority-classes.yaml
apiVersion: scheduling.k8s.io/v1
kind: PriorityClass
metadata:
  name: production-inference
value: 1000000
globalDefault: false
preemptionPolicy: PreemptLowerPriority
description: "Production inference - never preempted by training."
---
apiVersion: scheduling.k8s.io/v1
kind: PriorityClass
metadata:
  name: scheduled-training
value: 100000
globalDefault: false
preemptionPolicy: PreemptLowerPriority
description: "Training jobs with deadlines."
---
apiVersion: scheduling.k8s.io/v1
kind: PriorityClass
metadata:
  name: exploratory
value: 1000
globalDefault: true
preemptionPolicy: Never
description: "Notebooks, experiments - can be preempted."
```

With this hierarchy: production inference preempts training if GPUs are scarce. Training preempts exploratory notebooks. But exploratory workloads never preempt anything; they wait in line.

Preemption kills the pod. A training job without checkpoints loses everything since it started, so make checkpointing a requirement for the `scheduled-training` class. Also, `globalDefault: true` applies to every new pod in the cluster without a class, including ones that have nothing to do with AI.

By default, any team can put `production-inference` in its own pod and jump the line. Block it with a quota in each team's namespace:

```yaml
# priority-guard.yaml
apiVersion: v1
kind: ResourceQuota
metadata:
  namespace: team-data-science
  name: no-production-priority
spec:
  hard:
    pods: "0"
  scopeSelector:
    matchExpressions:
      - scopeName: PriorityClass
        operator: In
        values: ["production-inference"]
```

> **Tip:** Use `preemptionPolicy: Never` for exploratory workloads. This prevents a stampede where 50 notebook pods try to preempt each other.

### Kueue: fair scheduling for batch AI

Native Kubernetes doesn't understand job queuing. If you submit 100 jobs and have capacity for 10, Kubernetes creates 100 pending pods. Kueue adds a queue layer that keeps each job suspended until there is quota for it.

```yaml
# resource-flavors.yaml
apiVersion: kueue.x-k8s.io/v1beta2
kind: ResourceFlavor
metadata:
  name: a100-spot
spec:
  nodeLabels:
    kubernetes.azure.com/scalesetpriority: spot
  tolerations:
    - key: kubernetes.azure.com/scalesetpriority
      operator: Equal
      value: spot
      effect: NoSchedule
---
apiVersion: kueue.x-k8s.io/v1beta2
kind: ResourceFlavor
metadata:
  name: a100-ondemand
spec:
  nodeLabels:
    gpu-tier: a100-ondemand   # az aks nodepool add --labels gpu-tier=a100-ondemand
---
# cluster-queue.yaml
apiVersion: kueue.x-k8s.io/v1beta2
kind: ClusterQueue
metadata:
  name: gpu-cluster-queue
spec:
  namespaceSelector: {}
  resourceGroups:
    - coveredResources: ["cpu", "memory", "nvidia.com/gpu"]
      flavors:
        - name: a100-spot
          resources:
            - name: "cpu"
              nominalQuota: 128
            - name: "memory"
              nominalQuota: 512Gi
            - name: "nvidia.com/gpu"
              nominalQuota: 16
        - name: a100-ondemand
          resources:
            - name: "cpu"
              nominalQuota: 64
            - name: "memory"
              nominalQuota: 256Gi
            - name: "nvidia.com/gpu"
              nominalQuota: 8
  preemption:
    withinClusterQueue: LowerPriority
---
# local-queue.yaml
apiVersion: kueue.x-k8s.io/v1beta2
kind: LocalQueue
metadata:
  namespace: team-nlp
  name: team-nlp-queue
spec:
  clusterQueue: gpu-cluster-queue
```

Teams submit jobs to their LocalQueue; the ClusterQueue enforces global capacity. The job picks the queue with a label:

```yaml
# kueue-job.yaml
apiVersion: batch/v1
kind: Job
metadata:
  name: train-classifier
  namespace: team-nlp
  labels:
    kueue.x-k8s.io/queue-name: team-nlp-queue
spec:
  suspend: true
  template:
    spec:
      restartPolicy: Never
      containers:
        - name: trainer
          image: myregistry.azurecr.io/trainer:v1.0
          resources:
            requests:
              cpu: "8"
              memory: 32Gi
            limits:
              nvidia.com/gpu: "1"
```

Without the `queue-name` label, Kueue ignores the job by default and it goes straight to the scheduler, outside the queue. Enforce the label with an admission policy, or the queue is optional.

Three limits of this example:

- Kueue's quota is a number you type, not the number of GPUs that exist. If it says 16 and Spot capacity only delivered 6, Kueue admits the jobs and the pods go back to `Pending`.
- If every team shares one ClusterQueue, the first to fill it still takes everything. To guarantee a share, create one ClusterQueue per team and put them in the same cohort (`cohortName`), so idle quota can be borrowed and taken back with `reclaimWithinCohort`.
- `ResourceQuota` still applies. If it is lower than what Kueue admits, the job leaves the queue and fails to create its pods. Choose one as the main GPU limit and leave the other as a looser ceiling.

The manifests use `v1beta2`. Older tutorials use `v1beta1`, which the current CRDs no longer serve. AKS also has a [managed Kueue extension](https://learn.microsoft.com/azure/aks/install-the-managed-kueue-extension-on-aks), in preview.

### Volcano: gang scheduling for distributed training

Distributed training needs multiple GPUs across multiple nodes starting simultaneously. Default Kubernetes scheduling may place 3 of 4 required pods, leaving all of them waiting for the fourth.

Volcano's gang scheduling solves this: it only places the pods when it can place the minimum number together.

```yaml
# distributed-training-volcano.yaml
apiVersion: batch.volcano.sh/v1alpha1
kind: Job
metadata:
  name: distributed-llm-training
  namespace: team-nlp
spec:
  minAvailable: 4
  schedulerName: volcano
  maxRetry: 3
  policies:
    - event: PodFailed
      action: RestartJob
    - event: PodEvicted
      action: RestartJob
  tasks:
    - replicas: 4
      name: worker
      template:
        spec:
          containers:
            - name: trainer
              image: myregistry.azurecr.io/llm-trainer:v1.0
              resources:
                requests:
                  cpu: "64"
                  memory: 512Gi
                  nvidia.com/gpu: "4"
                limits:
                  memory: 512Gi
                  nvidia.com/gpu: "4"
          restartPolicy: Never
```

`minAvailable: 4` tells Volcano: don't schedule any worker unless you can schedule all four. This prevents partial allocation, where some workers hold GPUs while they wait for the rest.

Gang scheduling covers the start, not the rest of the run. If a worker dies in the middle, the others usually hang on a collective operation, holding their GPUs. That is what the `RestartJob` policies are for: they restart the whole group, which resumes from the last checkpoint. Without checkpoints, it starts from zero.

Kueue and Volcano overlap. Kueue decides **when** a job may start and leaves placement to the scheduler; Volcano replaces the scheduler for its jobs and has queues of its own. Running both with independent quotas makes it hard to explain why a job is waiting. Microsoft's guidance is to [pick one as the main queue](https://learn.microsoft.com/azure/aks/best-practices-ml-ops#use-gang-scheduling-and-workload-queues). Start with Kueue if the problem is sharing between teams, and with Volcano if it is multi-node training.

> **GPU requests = limits, always.** GPUs can't be overcommitted the way CPU can. You can declare only `limits`, and Kubernetes copies the value to `requests`. If you declare both with different values, the API rejects the pod. Sharing one GPU between pods takes time-slicing, MPS, or MIG, configured on the node.

## Quota and capacity management

### The quota stack

| Layer | Mechanism | Who manages |
|-------|-----------|-------------|
| Azure subscription | Regional vCPU quotas | Cloud admin (portal or support request) |
| AKS cluster | Node pool scaling limits | Platform team |
| Kubernetes namespace | ResourceQuota objects | Platform team |
| Kueue | ClusterQueue nominal quotas | Platform team |
| Team-level | LocalQueue admission | Self-service within limits |

### Capacity reservation for production

```bash
# Reserve guaranteed capacity for inference
az capacity reservation group create \
  --resource-group rg-ai-platform \
  --name crg-inference-prod \
  --location eastus

az capacity reservation create \
  --resource-group rg-ai-platform \
  --capacity-reservation-group crg-inference-prod \
  --name cr-a100-inference \
  --sku Standard_NC24ads_A100_v4 \
  --capacity 4

CRG_ID=$(az capacity reservation group show \
  --resource-group rg-ai-platform \
  --capacity-reservation-group crg-inference-prod \
  --query id -o tsv)

# Without this link, the node pool doesn't use the reservation
az aks nodepool add \
  --resource-group rg-ai-platform \
  --cluster-name aks-ai-prod \
  --name infgpu \
  --node-vm-size Standard_NC24ads_A100_v4 \
  --node-count 4 \
  --crg-id $CRG_ID
```

You pay for reserved capacity whether you're using it or not, in exchange for having the VMs when you need them. Compare the cost of the idle reservation with the cost of not being able to scale or replace a node at peak. For low-traffic inference, it may not pay off.

Check a few things first:

- The reservation uses your vCPU quota and can only be created if the region has capacity at that moment.
- Not every GPU size is supported. NC A100 v4 is on the [list](https://learn.microsoft.com/azure/virtual-machines/capacity-reservation-overview), while the ND series and NCads H100 v5 are not, as of December 2026.
- The AKS cluster needs a [user-assigned identity](https://learn.microsoft.com/azure/aks/use-capacity-reservation-groups) with `Contributor` on the resource group of the reservation.
- Nodes beyond the reserved quantity run as ordinary on-demand, without the guarantee. Upgrades with surge create extra nodes, so count them.

### Quota monitoring

```bash
# Check N-series quota usage in the region
az vm list-usage \
  --location eastus \
  --query "[?contains(localName, 'NC') || contains(localName, 'ND')].{Family:localName, Used:currentValue, Limit:limit}" \
  --output table
```

Quota is permission, not capacity. With quota left, creation can still fail with `AllocationFailed` or `SkuNotAvailable` because the region has no free machines. The limit counts vCPUs per family, so divide by the vCPUs of the size: 96 vCPUs of NC A100 v4 are four `Standard_NC24ads_A100_v4` nodes or one `Standard_NC96ads_A100_v4`.

## Further reading

- [Use network policies in AKS](https://learn.microsoft.com/azure/aks/use-network-policies)
- [Kueue overview for AKS](https://learn.microsoft.com/azure/aks/kueue-overview)
- [Deploy batch jobs with Kueue on AKS](https://learn.microsoft.com/azure/aks/deploy-batch-jobs-with-kueue)
- [AKS quotas, SKU availability, and regions](https://learn.microsoft.com/azure/aks/quotas-skus-regions)
- [Scale an AKS cluster](https://learn.microsoft.com/azure/aks/scale-cluster)

## In the next post

Once the platform is self-service, the next failure mode moves up the stack. Next, we dive into **Azure OpenAI in production**: deployments, rate limiting, multi-region failover, content filtering, and production-readiness patterns.