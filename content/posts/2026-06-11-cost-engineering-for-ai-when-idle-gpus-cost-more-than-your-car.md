---
slug: "cost-engineering-for-ai-when-idle-gpus-cost-more-than-your-car"
aliases:
  - "/2026/06/11/cost-engineering-for-ai-when-idle-gpus-cost-more-than-your-car/"
translationKey: "cost-engineering-para-ai-quando-gpu-idle-custa-mais-que-seu-carro"
title: "Cost engineering for AI: when idle GPUs cost more than your car"
description: "Idle GPU time can turn into a serious Azure bill fast. Spot VMs, PTU vs pay-per-token, right-sizing, tagging, and FinOps to keep the CFO happy without killing innovation."
date: 2026-06-11T10:00:00-04:00
categories:
  - AI
  - Azure
tags:
  - ai
  - infrastructure
  - azure
  - finops
  - costs
  - spot-vms
  - reserved-instances
  - azure-openai
series:
  - "AI for Infrastructure Engineers"
---

Ninth post in the series. In the [previous one](/2026/06/07/security-for-ai-threats-your-firewall-wont-catch/), we hardened the platform against prompt injection and data leakage. Now for the part Finance notices first: how not to go bankrupt in the process.

**tl;dr**

- AI cost control starts with lifecycle policy, model choice, and quota discipline.
- Shut down idle GPUs, use cheaper models where quality allows, and treat every exact cost number as time-sensitive.

## The $127,000 Monday

Monday morning. Coffee in hand, email from Finance with the subject line: "URGENT: Azure invoice $127,000, please explain." Forecast was $42,000. Two ND96isr_H100_v5 VMs, provisioned three weeks ago for a "quick experiment," never shut down. At about $98/hour each, running 24/7 for three weeks: roughly $99,000 in idle GPU compute. Nobody was using them. Nobody remembered they existed.

This isn't hypothetical. Some version of this happens all the time. The ML engineer who provisioned them wasn't negligent. They were iterating fast, which is what you want. The failure was systemic: no auto-shutdown policy, no budget alerts, and no tags linking the VMs to a project or owner.

## Why cost engineering for AI is different

| Factor | Traditional infra | AI workloads |
|--------|-------------------|--------------|
| **Cost per VM** | ~$0.19/hour (D4s_v5) | ~$98/hour (ND96isr_H100_v5) |
| **VM idle over a weekend** | ~$9 | ~$4,700 |
| **Usage pattern** | Steady-state | Bursty (0 → 64 GPUs → 0) |
| **Pricing model** | Per hour/second | Per hour + per token |
| **Margin of error** | Hundreds of dollars | Tens of thousands |

**Infra ↔ AI translation:** An idle GPU is like leaving all the lights in a stadium on after the game. The power bill is enormous, nobody benefits, and the fix is a simple timer. But someone needs to install the timer before the first game.

## Cost formulas

### Training (GPU VMs)

```
Training Cost = (VM count × Hours × Price/VM-hour) + Storage + Networking
```

**Example: fine-tuning a 7B model with QLoRA**

| Component | Calculation | Cost |
|-----------|-------------|------|
| Compute | 1× `NC24ads_A100_v4` × 18h × $3.67/h | ~$66 |
| Storage | 500 GB Premium SSD × 18h | ~$3 |
| Networking | Negligible (single VM) | ~$0 |
| **Total** | | **~$69** |

**Example: full fine-tuning of a 70B model on 64 H100 GPUs**

| Component | Calculation | Cost |
|-----------|-------------|------|
| Compute | 8× `ND96isr_H100_v5` × 72h × $98.32/h | ~$56,632 |
| Storage | 10 TB × 72h | ~$85 |
| **Total** | | **~$56,717** |

That's fine-tuning, not pre-training. It adds up to 4,608 GPU-hours. Pre-training Llama 3 70B took [6.4 million H100 hours](https://huggingface.co/meta-llama/Meta-Llama-3-70B), which would be about $78 million at Azure list price. If someone asks you for a budget to "train a 70B", find out which of the two they mean first.

The math shows why right-sizing matters. Per GPU, H100 costs $12.29 an hour on ND96isr and A100 costs $3.67 on NC24ads. That's 3.3 times more. It only pays off if the job finishes more than 3.3 times faster.

### Inference (Azure OpenAI, pay-per-token)

```
Inference Cost = Requests × (Input Tokens × Input Price + Output Tokens × Output Price) / 1M
```

The examples use Global Standard prices from December 2026.

**Example: chatbot with gpt-5.4 (10K requests/day)**

| Component | Calculation | Cost |
|-----------|-------------|------|
| Input tokens | 10,000 req × 800 tokens × $2.50/1M | $20/day |
| Output tokens | 10,000 req × 400 tokens × $15/1M | $60/day |
| **Monthly** | $80/day × 30 | **~$2,400/month** |

**Same chatbot with gpt-5.4-mini:**

| Component | Calculation | Cost |
|-----------|-------------|------|
| Input tokens | 10,000 req × 800 tokens × $0.75/1M | $6/day |
| Output tokens | 10,000 req × 400 tokens × $4.50/1M | $18/day |
| **Monthly** | $24/day × 30 | **~$720/month** |

70% reduction. Output is a third of the tokens and three quarters of the bill. On reasoning models, reasoning tokens are billed as output too, even though they never show up in the response. Measure real `usage` before you commit to an estimate.

For many customer support scenarios, mini is good enough. Test it with your real questions before switching.

## Purchasing models

| Factor | Pay-as-you-go | Reserved 1 year | Reserved 3 years | Spot VMs |
|--------|--------------|-----------------|-------------------|----------|
| **Discount** | 0% (baseline) | ~30-40% | ~50-60% | ~60-90% |
| **Commitment** | None | 1 year | 3 years | None |
| **Eviction risk** | None | None | None | High |
| **Best for** | Experimentation | Stable inference | Long-term training clusters | Fault-tolerant training |
| **Predictability** | Low | High | High | Low |

These discounts are ranges. Not every GPU has every option, so check the SKU before building the business case. A 1-year reservation for `ND96isr_H100_v5` in East US costs $551,221, about 36% below pay-as-you-go, and it only pays off if the VM runs more than 64% of the hours in the year. I covered the mechanics in [Azure Reservations and Savings Plans](/maximizing-cost-efficiency-in-azure-navigating-azure-reservations-and-savings-plans/).

> **Don't reserve before you have data.** Wait 2-3 months of real utilization before committing to reserved instances. Many organizations reserve too early and end up paying for GPUs they don't use.

## Spot VMs: 60-90% discount with a catch

Azure Spot VMs offer the same GPU hardware at a steep discount, but Azure can reclaim them with 30 seconds' notice. This works when your framework supports **checkpoint-and-resume**.

### When Spot is safe

- Framework saves state periodically (weights, optimizer state, current epoch)
- Checkpoints go to durable storage (Blob Storage, not local disk)
- Examples: PyTorch Lightning (`ModelCheckpoint`), DeepSpeed (automatic checkpointing), Hugging Face Transformers (`save_steps` + `resume_from_checkpoint`)

### When Spot isn't safe

- Non-negotiable deadline (repeated evictions can cause delays)
- Checkpointing not implemented (each eviction restarts from zero, may cost more than pay-as-you-go)
- Very short jobs (< 1 hour; checkpoint/resume overhead doesn't pay off)
- Production inference (needs availability guarantees)

### Real savings

East US prices from December 2026, with Spot 81% below pay-as-you-go on both SKUs:

| Scenario | Pay-as-you-go | Spot | Savings |
|----------|--------------|---------------------|---------|
| 8× `NC24ads_A100_v4` (8 A100 GPUs), 72 hours | ~$2,116 | ~$391 | ~$1,725 |
| 1× `ND96isr_H100_v5` (8 H100 GPUs), 72 hours | ~$7,079 | ~$1,308 | ~$5,771 |

Spot prices move with region and demand. Add the time you redo after each eviction.

> **Checkpoint frequency:** If training costs $50/hour, checkpointing every 15 minutes caps re-work at $12.50 per eviction. And the checkpoint must go to Blob Storage, not local disk (which is lost on eviction).

## Right-sizing: don't use H100 when T4 will do

Use this table as a starting baseline, not a default. Validate memory footprint, quantization, batch size, latency SLOs, and interconnect needs before picking a GPU SKU.

Start with memory. The weights alone take parameters × bytes per parameter: a 13B model in FP16 is 26 GB, a 70B is 140 GB. In INT4, about 6.5 GB and 35 GB. KV cache and overhead come on top.

| Workload | Starting SKU | Why |
|----------|----------------|-----|
| Inference up to 13B in INT4 | NC-series T4 (16 GB) | Weights fit with room for KV cache. In FP16, 13B doesn't fit |
| Inference 13B FP16, or 70B in INT4 | NC-series A100 (80 GB) | 70B in FP16 doesn't fit on one GPU, it needs at least two |
| Fine-tuning up to 13B | NC-series A100 (1-2 GPUs) | Sufficient with LoRA/QLoRA |
| Fine-tuning 70B with LoRA/QLoRA | ND-series A100 (8 GPUs) | Multi-GPU with NVLink. Full fine-tuning needs several nodes |
| Pre-training | ND-series H100 | NVLink inside the node, InfiniBand between nodes |

### Auto-shutdown for dev/test (mandatory)

```bash
# Configure auto-shutdown for 19:00 UTC
az vm auto-shutdown \
  --resource-group rg-ai-dev \
  --name gpu-vm-experiment-01 \
  --time 1900

# Turn it off again if you need an overnight run
az vm auto-shutdown \
  --resource-group rg-ai-dev \
  --name gpu-vm-experiment-01 \
  --off
```

An ND96isr_H100_v5 left running for a 48-hour weekend costs about $4,700. Auto-shutdown removes most of that.

It works on standalone VMs and deallocates the machine, which is what stops compute billing. Shutting down from inside the operating system doesn't deallocate. On AKS, the equivalent is the autoscaler with a GPU node pool at `min-count 0`.

## Azure OpenAI: Standard vs PTU

| Factor | Standard (pay-per-token) | Provisioned Throughput (PTU) |
|--------|--------------------------|------------------------------|
| **Pricing** | Per token consumed | Per PTU-hour, used or not |
| **Commitment** | None | None. A 1-month or 1-year reservation is optional and discounted |
| **Best for** | Variable/unpredictable traffic | High, consistent traffic |
| **Latency** | Shared (variable) | Dedicated (consistent) |
| **High-volume cost** | Scales linearly | Fixed, depends on average utilization |
| **Scale to zero** | Yes | No (minimum PTU) |

**Do the math, don't use a rule of thumb.** One PTU of gpt-5.4-mini delivers 7,900 input tokens per minute, and each output token counts as 6. Running at 100% all month, that equals about $260 on Standard. The same Global PTU costs:

| How you pay for the Global PTU | Cost per PTU/month | Average utilization to break even |
|---|---|---|
| Hourly ($1/h) | $730 | Never breaks even |
| 1-month reservation | $260 | ~100% |
| 1-year reservation | $221 | ~85% |

That average is 24 hours a day, seven days a week. Business-hours traffic rarely gets there. Prompt caching helps PTU, because on gpt-5.4-mini cached tokens don't consume capacity, while on Standard they still cost 10% of the price. At list price, the main reason to buy PTU is consistent latency and reserved capacity. Savings come second, if utilization is really that high.

### Token optimizations

- **Prompt caching:** Azure OpenAI supports automatic caching for repeated prefixes. Static system prompt at the beginning = cached tokens at reduced price
- **Shorter system prompts:** A 3,000-token prompt that could be 800 wastes 2,200 tokens per request. At 10,000 req/day with gpt-5.4 = ~$55/day in unnecessary tokens, or ~$5.50 if all of them come from cache
- **`max_tokens`:** If the app needs 200-word responses, don't allow 2,000 tokens. On reasoning models the parameter is `max_completion_tokens` and the limit includes reasoning, so leave headroom or the answer comes back empty
- **Multi-model routing:** Simple queries (classification, extraction, FAQ) to gpt-5.4-mini, complex ones to gpt-5.4. If 70% of traffic can go to mini, the bill drops about 49%

## FinOps: mandatory tagging

Every AI resource needs at minimum:

| Tag | Purpose | Example |
|-----|---------|---------|
| `project` | Cost attribution | `project:chatbot-v2` |
| `team` | Responsible party | `team:ml-engineering` |
| `environment` | Lifecycle | `environment:dev` |
| `owner` | Accountable person | `owner:jane.smith` |
| `expected-end-date` | When to decommission | `expected-end-date:2026-06-15` |

```bash
# Find GPU VMs missing the owner tag
az vm list \
  --query "[?starts_with(hardwareProfile.vmSize, 'Standard_N') && tags.owner == null].[name, resourceGroup, hardwareProfile.vmSize]" \
  --output table
```

This command only sees standalone VMs. AKS nodes are scale set instances, so check your node pools with `az aks nodepool list` too.

### Budget alerts (configure before provisioning)

`az consumption budget create` creates the budget, but it has no parameter for alerts. Bicep lets you version both together:

```bicep
param contactEmails array = [
  'finops@contoso.com'
]

resource budget 'Microsoft.Consumption/budgets@2023-11-01' = {
  name: 'ai-gpu-monthly'
  properties: {
    category: 'Cost'
    amount: 50000
    timeGrain: 'Monthly'
    timePeriod: {
      startDate: '2027-01-01'
      endDate: '2027-12-31'
    }
    notifications: {
      actual80: {
        enabled: true
        operator: 'GreaterThan'
        threshold: 80
        thresholdType: 'Actual'
        contactEmails: contactEmails
      }
      forecast100: {
        enabled: true
        operator: 'GreaterThan'
        threshold: 100
        thresholdType: 'Forecasted'
        contactEmails: contactEmails
      }
    }
  }
}
```

```bash
az deployment group create \
  --resource-group rg-ai-prod \
  --template-file budget.bicep
```

The second alert uses `Forecasted`, so it fires when the month's projection crosses the limit, before the money is spent. A budget only warns. It doesn't shut anything down, and cost data arrives hours late. What prevents the spend is quota, policy, and auto-shutdown.

## Further reading

- [Azure VM sizes overview](https://learn.microsoft.com/azure/virtual-machines/sizes/overview)
- [Azure Spot Virtual Machines](https://learn.microsoft.com/azure/virtual-machines/spot-vms)
- [Create budgets in Azure Cost Management](https://learn.microsoft.com/azure/cost-management-billing/costs/tutorial-acm-create-budgets)
- [Azure OpenAI quotas and limits](https://learn.microsoft.com/azure/ai-foundry/openai/quotas-limits)

## In the next post

Once the cost controls are in place, the next problem is platform sprawl. The next post covers **platform ops**: how to move from "GPU provisioner on demand" to building a self-service AI platform with multi-tenancy, quotas, GPU queues, and governance.