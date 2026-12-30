---
title: "Microsoft Foundry (formerly Azure AI Foundry): from zero to production"
slug: azure-ai-foundry-zero-to-production
aliases:
  - /azure-ai-foundry-zero-to-production/
description: "What I cover when a customer asks how to go from playground to production with Microsoft Foundry (formerly Azure AI Foundry): model selection, Standard vs Priority vs PTU, spillover architecture, APIM as AI Gateway, and production checklist."
date: 2026-07-30
lastmod: 2026-12-30T16:00:00-05:00
categories:
  - Azure
  - AI
tags:
  - azure-ai-foundry
  - openai
  - ptu
  - provisioned-throughput
  - priority-processing
  - apim
  - ai-gateway
  - production
translationKey: "azure-ai-foundry-do-zero-a-producao"
---

*What I cover when a customer asks "we want to build AI applications on Azure, where do we start?"*

> **TL;DR:** Microsoft Foundry, the new name for Azure AI Foundry, is the unified platform for building AI apps on Azure. Start with Standard PAYGO, use Priority Processing selectively when latency matters but traffic is bursty, and move predictable baseline traffic to PTU when you need consistent latency or when the break-even math works. Use [ptucalc.com](https://ptucalc.com) to model your costs before committing.

*This guide is for engineering teams moving from prototype to production on Microsoft Foundry. If you're still evaluating whether Foundry is the right platform, start at [ai.azure.com](https://ai.azure.com).*

---

## The starting point

A few weeks ago, I had a conversation with a customer's engineering team that was ready to build their first AI-powered application on Azure. They had experimented with ChatGPT, prototyped with the OpenAI API directly, and now needed to understand: *how do we go from playground to production at enterprise scale?*

That conversation became a workshop, then a deck, and now this guide. The questions they asked are the same ones I hear from every team making this jump.

## What is Microsoft Foundry?

[Microsoft Foundry](https://ai.azure.com), previously called Azure AI Foundry, is the unified platform for building, deploying, and operating AI applications on Azure. Think of it as the control plane for everything AI in your Azure environment:

- Model Catalog: 1,900+ models (OpenAI, Meta Llama, Mistral, Cohere, Phi, others)
- Prompt Engineering: playground and evaluation tools. Prompt flow retires on April 20, 2027, so don't start new projects on it. The recommended path is Microsoft Agent Framework
- Deployment Options: Standard and Priority pay-per-token processing, Provisioned Throughput (PTU), Global/Data Zone routing
- Safety and Governance: content filters, red teaming tools, model monitoring
- Agent Framework: multi-step AI agents with tool-calling, code interpreter, file search

Foundry is not just another Azure service. It is the layer that ties models, data, compute, and governance together into one development surface.

## The decisions you will face

Every team building on Foundry hits the same questions in roughly the same order.

### 1. Model selection

The model landscape in December 2026:

| Model | Best for | Trade-off |
|-------|----------|-----------|
| **GPT-6.x (astra, sol)** | Orchestration, complex reasoning, multi-step agents | Highest capability, highest cost |
| **gpt-5.4** | Same role, when you don't have GPT-6 quota (some tiers need a request) | Retires in September 2027 |
| **gpt-5.4-mini, gpt-6-luna** | Classification, extraction, summarization | Cheaper per token. Validate quality with your data |
| **GPT-4o, GPT-4.1** | Only what's already running | Retire on April 14, 2027 (gpt-4o 2024-05-13 goes earlier, on January 14) |
| **Open-weight (Llama, Mistral, Phi)** | Fine-tuning, on-prem, control over the runtime | You operate the GPU. On serverless, check the date: Phi-4 retires on January 17, 2027 and Llama 3.3 70B on February 3 |

**My recommendation for agentic workloads:** a large model for the orchestrator, a small one for sub-tasks (classification, extraction, formatting), and fine-tuning only where the small model fails your tests. On GPT-6 models, use the Responses API. Some of them don't accept function tools on Chat Completions, and others only accept them with `reasoning_effort` set to `none`.

### 2. Model lifecycle

A Foundry model moves through Preview, GA, Legacy, Deprecated, and Retired. Not every model goes through every stage.

What matters in practice:
- GA comes with a published retirement date. gpt-5.4 launched in March 2026 and retires in September 2027. Work from the model's date, not from an average.
- Legacy means a replacement is available. Start planning migration.
- Deprecated closes the model to new customers. Existing users keep it until the retirement date.
- Retired is the end. The API returns 410 Gone and your system stops.

The critical detail: on Provisioned Throughput (PTU), model migration is NOT automatic. You choose between updating the same deployment, which takes 20 to 30 minutes with no downtime, or bringing up the new model next to it and shifting traffic gradually. The second is safer when there's capacity, because you can roll back.

On Standard and Global Standard, the deployment's `versionUpgradeOption` property decides:

| Value | What happens |
|---|---|
| `OnceNewDefaultVersionAvailable` | Upgrades when a new default version ships |
| `OnceCurrentVersionExpired` | Upgrades only when the current version retires |
| `NoAutoUpgrade` | Never upgrades. At retirement, the deployment stops working |

For production, `OnceCurrentVersionExpired` is a good default: the version doesn't change behind your back and, if the team misses the deadline, the system stays up. Check what you have configured today.

My recommendation: create a model governance process. Monitor Azure Updates, maintain automated quality tests per model, and start migration planning at least 60 days before retirement.

![Model lifecycle in Microsoft Foundry](/img/foundry-model-lifecycle.svg)

### 3. Deployment type: Standard, Priority, or PTU

Most teams overthink this. The rule is simple:

![Standard, Priority Processing, or PTU decision tree](/img/foundry-paygo-vs-ptu.svg)

**Start with PAYGO (Pay-As-You-Go)** when:
- You're in development/testing
- Traffic is unpredictable or bursty
- You're still figuring out which models you'll use long-term

**Add Priority Processing** when:
- The workload is user-facing and sensitive to latency
- Traffic is bursty or concentrated in business hours
- You want model-specific latency targets without reserving PTU capacity

**Move to PTU (Provisioned Throughput Units)** when:
- You need consistent latency and capacity of your own
- Production traffic is predictable
- Average utilization pays for the reservation (the math is in section 6)

### 4. Where Priority Processing fits

[Priority Processing](https://learn.microsoft.com/en-us/azure/foundry/openai/concepts/priority-processing) is the middle ground between Standard PAYGO and PTU. It keeps pay-per-token billing and requires no reservation, but eligible requests are handled by a priority service tier with a defined, model-specific latency target. You can enable it for an entire Global Standard or US Data Zone Standard deployment, or select it per request with `service_tier: "priority"`.

The benefit is simple: more consistent low latency for interactive agents, copilots, and other time-sensitive paths without paying for dedicated capacity during idle periods. A useful pattern is to reserve Priority Processing for requests users are actively waiting on, while background summarization, extraction, and evaluation stay on Standard. For predictable steady-state traffic, PTU is still the stronger capacity choice, and the cheaper one if average utilization is high.

Priority is not reserved capacity. Azure can process a request on the Standard tier during peak demand, for long-context requests on certain models, or when traffic increases by more than 50% tokens per minute in under 15 minutes. When that happens, the response reports `service_tier: "default"` and the request is billed at the Standard rate. Monitor `ServiceTierRequest` and `ServiceTierResponse` in Azure Monitor so you can see requested versus actual processing instead of assuming every request stayed on Priority.

> **Rule of thumb:** Standard for flexible general traffic, Priority for latency-sensitive bursts, and PTU for predictable baseline throughput. Many production systems will use all three.

### 5. How PTU actually works

Each PTU delivers a number of **input** tokens per minute. Output weighs more, and the weight depends on the model:

| Model | Input TPM per PTU | 1 output token counts as |
|---|---|---|
| gpt-5.4 | 2,400 | 6 |
| gpt-5.4-mini | 7,900 | 6 |
| gpt-5-mini | 23,750 | 8 |
| gpt-4.1 | 3,000 | 4 |

The sizing math looks like this:

```
Normalized TPM = input × (1 - cache rate) + output × weight
PTUs = normalized TPM / input TPM per PTU
```

Example with gpt-5.4-mini: 600,000 input tokens per minute, half of them cached, and 60,000 output. That's 300,000 + 360,000 = 660,000 normalized TPM, or 84 PTUs. Round up to the model's increment, which is 5 on Global (minimum 15). That gives 85.

The 100% cache discount applies to models before GPT-6. Check the table for the model you plan to use.

Go past capacity and the API returns 429 right away, with `retry-after-ms` telling you how long to wait. There's no queue.

### 6. The cost math (this is where it gets interesting)

List price per PTU, in US dollars, East US 2, December 2026:

| Deployment type | Hourly | 1-month reservation | 1-year reservation |
|---|---|---|---|
| Global | $1.00 (~$730/month) | $260/month | $2,652/year (~$221/month) |
| Data Zone | $1.10 (~$803/month) | $286/month | $2,916/year (~$243/month) |
| Regional | $2.00 (~$1,460/month) | $286/month | $2,916/year (~$243/month) |

Regional costs twice as much as Global by the hour, but the reservation is almost the same. And without a reservation, PTU is expensive.

Now the break-even. One PTU of gpt-5.4-mini running at 100% all month processes about 346 million normalized tokens. On Global Standard, at $0.75 per million, that would cost about $260. So, on Global:

- **Hourly ($730):** never breaks even with Standard.
- **1-month reservation ($260):** breaks even near 100% average utilization.
- **1-year reservation ($221):** breaks even near 85%.

With gpt-5.4 and gpt-4.1 the result is practically the same. That's an average over 24 hours a day, seven days a week. A business-hours app doesn't get close. Caching helps the PTU side, because on Standard a cached token still costs 10% of the price.

So at list price, you buy PTU for latency and capacity. Savings are a bonus for whoever keeps the deployment busy. Create the deployment before you buy the reservation: it's only a discount and doesn't guarantee capacity.

> ⚠️ These are reference prices as of December 2026. EA/MCA negotiated rates may differ. Always validate against your specific agreement.

I built [ptucalc.com](https://ptucalc.com) to help with exactly this calculation. It is open source. Plug in your usage patterns and it tells you the optimal tier and PTU count.

### 7. Spillover architecture

The pattern I recommend for production:

![Spillover Architecture](/img/foundry-spillover-architecture.svg)

Configure your deployment with PTU as primary and PAYGO as spillover. You get:
- Consistent latency for your baseline traffic (PTU)
- Fewer rejected requests during spikes (PAYGO absorbs overflow)
- Cost optimization (PTU for steady-state, PAYGO only for peaks)

You configure this on the deployment, with the `spilloverDeploymentName` property, or per request, with the `x-ms-spillover-deployment` header. The first option needs no code changes. Two conditions: the Standard deployment must live in the same Foundry resource and use the same model and version.

PAYGO does have a ceiling, which is your TPM quota. Size that quota for the peak, or spillover returns 429 too. The `x-ms-spillover-from-deployment` header in the response tells you which requests spilled over.

## Part 2: production hardening

Everything above gets you running. The sections below get you running safely, at scale, with governance.

## APIM as your AI Gateway

For any production AI workload, I recommend putting Azure API Management (APIM) between your applications and the models. APIM acts as a centralized AI Gateway with six capabilities in one place, in front of all your Foundry resources:

- Load balancing: round-robin, weighted, or priority-based distribution across multiple PTU/PAYGO backends. Enables DR and capacity distribution across regions.
- Rate limiting by token: unlike traditional rate limiting by request count, APIM counts actual tokens consumed. A request that uses 10,000 tokens weighs differently than one using 100. Much fairer for consumption control.
- Circuit breaker: you configure the rule on the backend (for example, trip on 429 and honor `Retry-After`) and put the backends in a pool with priorities. With the circuit open, traffic goes to the next group. The request that got the 429 isn't replayed by itself, so add a `retry` policy. The Consumption tier doesn't support circuit breakers.
- Semantic caching: caches responses by semantic similarity of the prompt. If someone asked something similar in the last N minutes, it returns from cache. Reduces cost and latency for recurring questions. Be careful with answers that depend on who's asking: partition the cache by user or tenant with `vary-by`, or one customer can get another's answer.
- Token tracking: consumption metrics per app, per team, per user. Emits to Azure Monitor. Essential for chargeback when multiple teams share the same models.
- Content safety: gateway-level policies that block malicious inputs before they reach the model. Defense in depth on top of Foundry's content filters.

The pattern: your applications and agents call APIM, not the model directly. APIM routes, controls, monitors, and protects.

![APIM as AI Gateway architecture](/img/foundry-apim-gateway.svg)

## Reference architecture for agentic workloads

For teams building multi-agent systems, this is the reference architecture I recommend:

1. Orchestration layer: a primary agent (typically using the best tool-calling model available, today the GPT-6 line) that coordinates sub-agents, maintains conversation state, and decides the next action.
2. Specialized agents layer: each agent optimized for a specific task using the right model. Data extraction on a small model, compliance on a reasoning model, UX on a mid-size one. Different models for different tasks, optimizing both cost and quality.
3. Gateway layer (APIM): sits between agents and models. Each agent has different rate limits, routes to different models, and the circuit breaker protects against throttling. This is where you centralize governance.
4. Models layer (Foundry): multiple deployments with PTU for base load and PAYGO for burst. Multi-region for DR. Native spillover covers overflow inside the same resource. APIM covers switching between resources and regions. Pick one owner for each case, or both will try to handle the same 429.

![Agentic reference architecture: 4 layers](/img/foundry-agentic-architecture.svg)

The key point: agents never call models directly. They always go through the gateway. If a misbehaving agent starts consuming too many tokens, you cut it at the gateway without touching the agent's code.

> If you're running Azure SRE Agent alongside your AI workloads, [skill 08 (AI Foundry & OpenAI Posture)](https://github.com/ricmmartins/azure-sre-agent-skills/blob/main/skills/08-ai-foundry-openai-posture/SKILL.md) can audit your Foundry deployment against these architecture patterns on a schedule. See my companion post: [Custom skills for Azure SRE Agent](/azure-sre-agent-proactive-skills/).

## Anti-patterns to avoid

These are mistakes I see repeatedly in production. Most of them seem obvious once pointed out, but they happen all the time:

| Don't do this | Do this instead | Impact if ignored |
|---|---|---|
| API keys in code | Managed Identity + Key Vault | Credential leak, billing attack |
| One endpoint for everything | APIM Gateway + per-app routing | Noisy neighbor, no visibility |
| Provision for peak | Spillover (PTU base + PAYGO burst) | Idle capacity outside the peak |
| Ignore model lifecycle | Test pipeline + migration plan | 410 Gone in production, outage |
| max_tokens too high or missing | Calculate max_tokens per use case | Fewer concurrent requests on PTU |
| Retry without backoff | Exponential backoff + jitter | Retry storm, cascading 429s |

The max_tokens one is subtle. On PTU, when a request arrives, Azure estimates its cost from input tokens PLUS the `max_tokens` you asked for. When it finishes, Azure corrects that with the real value. You get the difference back, but only at the end. While the response is being generated, a limit of 4,096 for a typical 200-token answer holds capacity nobody is using and triggers 429s early. [ptucalc.com](https://ptucalc.com) helps with sizing.

On reasoning models the parameter is `max_completion_tokens` and it includes reasoning tokens. Set it too tight and the answer gets cut before it starts.

## Production checklist

Things I check before any customer goes live:

### Security and network
- [ ] Private endpoints configured (no public internet exposure)
- [ ] Managed Identity for authentication (no API keys in code)
- [ ] Content Safety filters tuned (not just defaults)
- [ ] VNet integration if required by compliance
- [ ] Data residency: model deployment region matches data requirements
- [ ] APIM as AI Gateway (no direct model access from applications)

### Reliability
- [ ] Multi-region deployment (primary + failover)
- [ ] Retry logic with exponential backoff and jitter
- [ ] Circuit breaker pattern for downstream dependencies
- [ ] Health probes and availability monitoring
- [ ] Spillover configured (PTU primary, PAYGO overflow)
- [ ] Priority Processing scoped to latency-sensitive paths, not every request
- [ ] APIM load balancing across PTU backends

### Observability
- [ ] Token consumption metrics in Azure Monitor
- [ ] Latency P50/P95/P99 dashboards
- [ ] Cost allocation tags on all Foundry resources
- [ ] Alerting on 429 rates (throttling indicator)
- [ ] Model performance evaluation pipeline (drift detection)
- [ ] APIM token tracking enabled (per app/team/user)
- [ ] Priority requests split by `ServiceTierRequest` and `ServiceTierResponse`

### Cost governance
- [ ] Budget alerts configured
- [ ] Chargeback tags for multi-team environments
- [ ] PTU utilization monitoring (target: 70-85%)
- [ ] max_tokens tuned per use case (with headroom for reasoning)
- [ ] Regular review cadence (monthly) for tier optimization

### Model governance
- [ ] Model lifecycle monitoring (Azure Updates subscription)
- [ ] Automated quality tests per model version
- [ ] Migration plan documented (60+ days before retirement)
- [ ] `versionUpgradeOption` set on purpose in every Standard deployment
- [ ] PTU migration runbook (it isn't automatic)
- [ ] Semantic caching in APIM only where the answer doesn't depend on the user

## The typical progression

Most teams I work with follow this path:

![POC to Production](/img/foundry-progression.svg)

Don't skip steps. Each phase teaches you something about your workload that informs the next decision.

## Where to start

1. Open the [Foundry Playground](https://ai.azure.com) and test models against your actual use cases
2. Model your costs with [ptucalc.com](https://ptucalc.com) before committing to PTU
3. If you use PTU, turn on spillover from day one. It costs nothing extra when PTU handles the load, but saves you when spikes hit
4. Set up monitoring early. You cannot optimize what you cannot measure

---

## Next steps

1. **Deploy a model in Foundry.** Pick gpt-5.4-mini on PAYGO, wire it to a single endpoint, and run a test prompt through the REST API. Time: 20 minutes.
2. **Run ptucalc against your traffic.** Export your token consumption from Azure Monitor and model the break-even point with the month's average utilization, not the peak.
3. **Add APIM in front.** Even in dev. Configure a single policy with token-rate-limit and emit-token-metric. This gives you per-app limits and observability from day one. Retry is a separate policy.

---

**Resources:**
- [Microsoft Foundry](https://ai.azure.com)
- [Priority Processing documentation](https://learn.microsoft.com/en-us/azure/foundry/openai/concepts/priority-processing)
- [PTU Calculator](https://ptucalc.com)
- [Foundry Documentation](https://learn.microsoft.com/azure/foundry/)
- [Model retirement dates](https://learn.microsoft.com/azure/foundry/openai/concepts/model-retirement-schedule)
- [Spillover for provisioned deployments](https://learn.microsoft.com/azure/foundry/openai/how-to/spillover-traffic-management)
- [Well-Architected Framework for AI](https://learn.microsoft.com/en-us/azure/well-architected/ai/)

---

*Questions about deployment strategy or cost modeling? Leave a comment.*
