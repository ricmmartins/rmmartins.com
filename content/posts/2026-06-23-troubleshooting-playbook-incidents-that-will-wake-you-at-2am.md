---
slug: "troubleshooting-playbook-incidents-that-will-wake-you-at-2am"
aliases:
  - "/2026/06/23/troubleshooting-playbook-incidents-that-will-wake-you-at-2am/"
translationKey: "troubleshooting-playbook-os-incidentes-que-vao-te-acordar-as-2am"
title: "Troubleshooting playbook: incidents that will wake you at 2AM"
description: "NVIDIA driver crash, CUDA OOM, pods stuck in Pending, 429 storm, and latency spikes. Symptoms, diagnosis, root cause, and prevention for each real-world scenario."
date: 2026-06-23T10:00:00-04:00
lastmod: 2026-12-30T17:00:00-05:00
categories:
  - AI
  - Azure
tags:
  - ai
  - infrastructure
  - azure
  - troubleshooting
  - kubernetes
  - gpu
  - azure-openai
series:
  - "AI for Infrastructure Engineers"
---

Twelfth post in the series. In the [previous one](/2026/06/19/azure-openai-in-production-tokens-throughput-and-high-availability/), we ran Azure OpenAI with HA and sane retry patterns. This one is for when the nice diagram meets real life.

This post is organized as real-world failure scenarios. Each follows: **Symptoms → Diagnosis → Root Cause → Resolution → Prevention**. Read it once for pattern recognition. Then bookmark it. You will need it again.

**tl;dr**

- Most late-night AI infra incidents come down to driver drift, memory pressure, scheduler mismatch, throttling, or cold starts.
- Start with the first check that rules out the biggest class of failure.

## Scenario 1: NVIDIA driver crash after kernel update

### Symptoms

Monday morning. The ML team reports that all GPU workloads failed over the weekend. Nobody deployed anything. You SSH in:

```bash
$ nvidia-smi
NVIDIA-SMI has failed because it couldn't communicate with the NVIDIA driver.
Make sure that the latest NVIDIA driver is installed and running.
```

GPU containers won't start. Training jobs dead. The VM itself is fine, CPU workloads run normally.

### Diagnosis

```bash
# Check whether the driver module exists for the running kernel
modinfo nvidia
# modinfo: ERROR: Module nvidia not found.

# Current kernel
uname -r
# 6.8.0-1078-azure

# Which kernels DKMS built the module for
dkms status | grep nvidia
# nvidia/580.196.11, 6.8.0-1077-azure, x86_64: installed

# What happened
grep -A 5 "linux-image" /var/log/apt/history.log
# unattended-upgrade installed new kernel

# Whether DKMS tried to build, and what it said
grep -A 3 "dkms: running" /var/log/unattended-upgrades/unattended-upgrades-dpkg.log
# * dkms: running auto installation service for kernel 6.8.0-1078-azure
# Error! Your kernel headers for kernel 6.8.0-1078-azure cannot be found.
```

Read `dkms status` looking for the kernel from `uname -r`. Only 1077 shows up here, and the VM is running 1078. The `installed` is misleading, because it applies to the kernel on that line. For the new kernel DKMS shows no error and no pending entry, the line is simply missing.

If all you see is `nvidia/580.196.11: added`, with no kernel at all, the source is registered and the module hasn't been built for any kernel. Then the problem predates this upgrade.

### Root cause

Ubuntu's `unattended-upgrades` installed a new kernel automatically. The NVIDIA kernel module has to exist for the running kernel version. DKMS tries to rebuild when the new kernel is installed, but it needs the headers for that version. Without them it writes the error to the log and the kernel install still finishes successfully. Nothing looks wrong until the reboot, when the VM comes back on the new kernel without a matching NVIDIA module.

### Resolution

First try rebuilding the module for the running kernel. What's usually missing is the headers package:

```bash
sudo apt-get update
sudo apt-get install -y linux-headers-$(uname -r)
sudo dkms autoinstall
dkms status | grep "$(uname -r)"
sudo modprobe nvidia
nvidia-smi
```

With Ubuntu's DKMS, installing the headers already triggers the build. `dkms autoinstall` is there as a safety net and does nothing if the module is ready. Don't trust its exit code: in DKMS 2.8.7, from Ubuntu 22.04, it returns 0 even when the headers are missing. What confirms the fix is a line with the running kernel in `dkms status`.

To keep this from repeating on the next upgrade, also install the `linux-headers-azure` metapackage, which tracks the kernel from `linux-image-azure`. If your image uses another kernel flavor, use the headers metapackage for that one.

If you need the GPU now and the build fails, boot the previous kernel from GRUB, which still has the module, and investigate without the pressure.

If the Azure extension installed the driver, remove it and install it again. Running `set` over an extension that's already there may not redo anything:

```bash
az vm extension delete \
  --resource-group myRG \
  --vm-name myGPUVM \
  --name NvidiaGpuDriverLinux

az vm extension set \
  --resource-group myRG \
  --vm-name myGPUVM \
  --name NvidiaGpuDriverLinux \
  --publisher Microsoft.HpcCompute
```

If the module exists and still won't load, check Secure Boot with `mokutil --sb-state`. The extension doesn't support Secure Boot.

### Prevention

Disable automatic kernel upgrades on all GPU VMs. Add to `/etc/apt/apt.conf.d/50unattended-upgrades`:

```
Unattended-Upgrade::Package-Blacklist {
    "linux-azure";
    "linux-image";
    "linux-headers";
    "linux-modules";
};
```

This also holds back kernel security fixes. So put a window on the calendar: upgrade a test VM, check `nvidia-smi` after the reboot, and only then roll it out. Don't `apt-mark hold` the kernel that just broke, because you'd pin the machine to the very version with the problem.

The extension installs the driver but doesn't update it afterwards. That part stays with you.

AKS is different. The driver ships with the node image, and the fix is upgrading the node pool, not touching the node over SSH.

> **This failure is silent.** The VM boots normally, passes health checks, responds to SSH. Only GPU workloads fail. If you don't monitor `nvidia-smi` output, you only find out when users complain.

## Scenario 2: CUDA Out of Memory during fine-tuning

### Symptoms

A fine-tuning job starts well, runs for 10-30 minutes, then crashes:

```
RuntimeError: CUDA out of memory. Tried to allocate 2.00 GiB
(GPU 0; 79.15 GiB total capacity; 77.42 GiB already allocated;
1.08 GiB free; 78.02 GiB reserved in total by PyTorch)
```

"But it worked for the first 500 steps."

### Diagnosis

```bash
# Continuous GPU memory monitoring
watch -n 1 nvidia-smi

# Memory log for analysis
nvidia-smi --query-gpu=timestamp,memory.used,memory.free,utilization.gpu \
  --format=csv -l 5 > gpu_memory.csv
```

Calculate expected memory for a 7B model with AdamW. The number depends on how the weights sit in memory:

| Component | Everything in BF16 | Weights in FP32 (`bf16=True` with a model loaded in FP32) |
|-----------|--------|--------|
| Parameters | ~14 GB | ~28 GB |
| Gradients | ~14 GB | ~28 GB |
| Optimizer states (2 per parameter) | ~28 GB | ~56 GB |
| **Subtotal** | **~56 GB** | **~112 GB** |
| Activations | Grow with batch × sequence length | Same |

In the second column the job would die on the first `optimizer.step()` on an 80 GB GPU. Ours got past 500 steps, so we were in the first one: 56 GB fixed and about 23 GB left for activations.

### Root cause

Batch size = 8. At the start of training, short sequences in the dataset produced small activation tensors. As the data loader reached longer sequences, activation memory grew until it exceeded what was left on the GPU. OOM didn't happen at step 1 because the first batches fit.

### Resolution

```python
from peft import LoraConfig, get_peft_model
from transformers import TrainingArguments

# Immediate fix: reduce batch size, maintain effective batch with accumulation
training_args = TrainingArguments(
    output_dir="./out",
    bf16=True,
    per_device_train_batch_size=2,       # Reduced from 8
    gradient_accumulation_steps=4,        # Maintains effective batch = 8
)

# Better fix: gradient checkpointing (trades extra compute for lower activation memory)
model.config.use_cache = False
model.gradient_checkpointing_enable()

# For larger models: LoRA (trains <1% of parameters)
lora_config = LoraConfig(
    r=16,
    lora_alpha=32,
    target_modules=["q_proj", "v_proj"],
    lora_dropout=0.05,
    task_type="CAUSAL_LM",
)
model.enable_input_require_grads()  # needed with gradient checkpointing
model = get_peft_model(model, lora_config)
model.print_trainable_parameters()
# trainable params: 8.4M || all params: 6.75B || trainable%: 0.124%
```

### Prevention

- Always calculate required memory before starting
- Set the maximum sequence length explicitly to cap activation memory (`max_length` in current TRL, `max_seq_length` in older versions)
- Before the long job, run a few steps with only the longest sequences in the dataset. If it's going to blow up, it does so in two minutes
- Use `gradient_accumulation_steps` to maintain effective batch with a small per-GPU batch

> If OOM happens at random steps (not consistently at step N), suspect variable-length sequences. Cap the length and truncate. If memory climbs a little on every step and never stops, that's a leak, like keeping `loss` in a list instead of `loss.item()`.

## Scenario 3: AKS GPU pods stuck in Pending

### Symptoms

```bash
$ kubectl get pods -n ml-team
NAME                        READY   STATUS    RESTARTS   AGE
training-job-7b-xyz         0/1     Pending   0          20m
```

### Diagnosis

```bash
$ kubectl describe pod training-job-7b-xyz -n ml-team
Events:
  Type     Reason            Age   From               Message
  ----     ------            ----  ----               -------
  Warning  FailedScheduling  18m   default-scheduler  0/12 nodes are available:
    3 node(s) had untolerated taint {sku: gpu},
    9 node(s) didn't match Pod's node affinity/selector.
    preemption: 0/12 nodes are available: 12 Preemption is not helpful for scheduling.
```

In the terminal the message comes as a single line. The `preemption` part only says that evicting other pods wouldn't help.

The taint message is the key. In Kubernetes 1.35 it lost the taint name and became `3 node(s) had untolerated taint(s)`. In that case, check the node to see which one it is:

```bash
kubectl describe node <node> | grep -A3 Taints
# Taints:             sku=gpu:NoSchedule
```

AKS GPU node pools are usually created with `sku=gpu:NoSchedule`, the taint used in the AKS docs. The pod needs a matching toleration.

The other 9 are CPU nodes, rejected because this pod has a `nodeSelector` for the GPU pool. Without the `nodeSelector` they would show up as `9 Insufficient nvidia.com/gpu`, and you could conclude you're short on GPUs when what's missing is the toleration.

```bash
# Check if it's a quota issue
az vm list-usage --location eastus -o table | grep -i "Standard NC\|Standard ND"

# Check node pool scaling limits
az aks nodepool show --cluster-name myAKS --resource-group myRG \
  --name gpunp --query '{min:minCount, max:maxCount, current:count}'
```

### Root cause

Pod spec missing the required toleration. The scheduler sees GPU nodes as ineligible.

Other common causes:
- GPU quota exhausted (cluster autoscaler can't provision new nodes)
- Node pool at `maxCount` (autoscaler wants to scale but can't)
- `Insufficient nvidia.com/gpu` event on the GPU node: either another pod already reserved the GPU, or the device plugin isn't running and Kubernetes doesn't know it exists. The text is the same in both cases. Check with `kubectl get node <node> -o jsonpath='{.status.allocatable}'`. If `nvidia.com/gpu` isn't in the list, look at the device plugin. If it's there with 1 or more, find out who is using it
- Quota available but the node won't come up, with `AllocationFailed` or `SkuNotAvailable`: the region has no capacity. Quota is permission, not stock

### Resolution

```yaml
# Add toleration to the pod spec
spec:
  tolerations:
    - key: "sku"
      operator: "Equal"
      value: "gpu"
      effect: "NoSchedule"
  containers:
    - name: training
      resources:
        limits:
          nvidia.com/gpu: 1
```

If quota is the issue, first find the exact family name in the region:

```bash
az extension add --name quota

az quota list \
  --scope "/subscriptions/{sub-id}/providers/Microsoft.Compute/locations/eastus" \
  --query "[].{family:name.value,limit:properties.limit.value}" \
  -o table
```

Then request the increase with the name from that list. The value is in vCPUs, not GPUs. An `NC24ads_A100_v4` has 24 vCPUs, so 48 gives you two VMs:

```bash
az quota update \
  --resource-name "StandardNCADSA100v4Family" \
  --resource-type dedicated \
  --scope "/subscriptions/{sub-id}/providers/Microsoft.Compute/locations/eastus" \
  --limit-object value=48
```

### Prevention

- Template all GPU pod specs with pre-configured tolerations
- Alert at 80% GPU quota usage
- Configure cluster autoscaler with headroom in `maxCount`

> A pod stuck in Pending produces no logs, because no container exists. Always check `kubectl describe pod` for events, not `kubectl logs`.

## Scenario 4: Azure OpenAI 429 storm

### Symptoms

30%+ of requests returning HTTP 429. Users report slowness or timeouts.

```json
{
  "error": {
    "code": "429",
    "message": "Requests to the ChatCompletions_Create Operation under Azure OpenAI API have exceeded the token rate limit..."
  }
}
```

### Diagnosis

Check the `retry-after-ms` header (or `Retry-After`, in seconds). It tells you how long to wait before the next attempt. Honor that value instead of inventing your own.

Then separate the 429s from normal requests, and compare with tokens per minute:

```bash
az monitor metrics list \
  --resource "/subscriptions/{sub}/resourceGroups/{rg}/providers/Microsoft.CognitiveServices/accounts/{account}" \
  --metrics "AzureOpenAIRequests" \
  --interval PT1M \
  --aggregation Total \
  --filter "ModelDeploymentName eq 'chat-prod' and StatusCode eq '*'"
```

```bash
az monitor metrics list \
  --resource "/subscriptions/{sub}/resourceGroups/{rg}/providers/Microsoft.CognitiveServices/accounts/{account}" \
  --metrics "TokenTransaction" \
  --interval PT1M \
  --aggregation Total \
  --filter "ModelDeploymentName eq 'chat-prod'"
```

### Root cause

Standard deployment with 80K TPM. Product launch generated a burst of 200K+ TPM. Standard enforces hard rate limits; every request above gets 429.

### Resolution

1. **Immediate:** Exponential backoff with jitter (code in the previous post), in one place only. The OpenAI SDK already retries. Put another loop on top and the attempts multiply, which makes the storm worse
2. **Short-term:** Second deployment in another region for overflow
3. **Long-term:** Evaluate PTU for predictable, high-volume workloads

### Prevention

- Multi-deployment architecture with APIM load balancing
- Alerts at 80% of the TPM assigned to the deployment
- Token-aware queue on the client (estimate tokens before sending)
- Log token count per request to forecast before launches

> **429 with the metric below the limit?** The requests-per-minute limit is enforced over windows of a few seconds, so a burst trips it even in a quiet minute. An oversized `max_tokens` hurts on PTU, which reserves capacity from an estimate before generating the answer. On Standard, the [Learn quota page](https://learn.microsoft.com/azure/foundry/openai/how-to/quota#understanding-rate-limits) says only input and generated tokens count. Other Learn pages still say `max_tokens` counts, so check the `x-ratelimit-remaining-tokens` header on your deployment.

## Scenario 5: Inference latency spike

### Symptoms

P99 latency jumps from 200ms to 3 seconds. No deployment, no config change. "The AI is slow."

### Diagnosis

```bash
# Queue in the inference server? (vLLM example)
curl -s http://model-serve:8000/metrics | \
  grep -E "vllm:num_requests_(waiting|running)|vllm:.*cache_usage"

# GPU busy? Clocks reduced, and why?
nvidia-smi --query-gpu=utilization.gpu,memory.used,temperature.gpu,clocks.sm,clocks_event_reasons.active \
  --format=csv -l 2

# Container restarted?
kubectl get pods -n inference -w
kubectl describe pod model-serve-abc -n inference | grep -A 5 "Last State"

# Cold start? (model being reloaded)
kubectl logs model-serve-abc -n inference | grep -i "model loaded\|loading model"
# [2026-06-08 08:14:47] Model loaded in 164.2 seconds
```

Start with the queue. If `num_requests_waiting` is above zero and climbing, you don't have a slowness problem, you're short on capacity. Requests spend their time waiting in line, and the GPU shows 100% like it always did.

With 164 seconds to load the model, every container restart leaves that replica unable to answer for almost 3 minutes. On the dashboard it looks like high latency.

If `Last State` shows `OOMKilled`, the restart is probably your root cause. But that's the container's RAM, not GPU memory. Running out of VRAM shows up as `CUDA out of memory` in the log. If the pod falls into `CrashLoopBackOff`, Kubernetes is telling you the container keeps dying faster than the platform can stabilize it.

### Root cause (usually a combination)

1. **Saturation:** More traffic arrived, or prompts got longer. Nobody deployed anything on the platform, but someone started sending 20,000 tokens of context per request
2. **Container cold start:** Pod evicted (OOM, node drain, spot reclaim), model reloading from Blob Storage (14+ GB over network)
3. **GPU thermal throttling:** Rare on Azure VMs, where the datacenter handles cooling, more common on your own hardware. Sustained 100% utilization pushes the card toward its thermal limit, clocks drop, latency follows
4. **Noisy neighbor:** Another pod on the same node consuming CPU/memory/network needed for pre/post-processing

### Resolution

**For saturation:** Scale on queued requests, not on GPU utilization, which sits at 100% with 1 or 50 requests waiting. Cap prompt size and separate long requests from interactive ones.

**For cold starts:** Keep weights on local NVMe, in a volume that survives a pod restart on that node. An init container downloading to `emptyDir` helps when the container restarts, but downloads everything again when the pod is recreated. Set a readiness probe that only marks ready after the model is loaded, and a startup probe with room for those 164 seconds. Without it, liveness kills the container mid-load and you get a loop.

**For thermal throttling:** Confirm the reason for the reduced clock before blaming temperature. On an Azure VM with thermal throttling that won't go away, deallocate and start it again to move to another host, and open a ticket.

**For noisy neighbor:** Use `nodeSelector` or dedicated taints to isolate inference pods on exclusive nodes.

### Prevention

- Alert on the queue and on time to first token, not only total P99
- Readiness probe that checks model loaded (not just container up)
- Model cache on local NVMe (not downloading from Blob on every start)
- GPU temperature monitoring with proactive alerts
- Inference pods on dedicated nodes without sharing

## Further reading

- [Install NVIDIA GPU drivers on N-series VMs](https://learn.microsoft.com/azure/virtual-machines/linux/n-series-driver-setup)
- [Use NVIDIA GPUs on AKS](https://learn.microsoft.com/azure/aks/use-nvidia-gpu)
- [Azure OpenAI quotas and limits](https://learn.microsoft.com/azure/ai-foundry/openai/quotas-limits)
- [Monitor Azure OpenAI](https://learn.microsoft.com/azure/ai-foundry/openai/how-to/monitor-openai)

## In the next post

That covers the failure modes that ruin a quiet night. Next up: **AI use cases for infra teams**. Not AI as the workload this time, but AI as a tool for your own operations, from AIOps to log analysis and capacity planning.