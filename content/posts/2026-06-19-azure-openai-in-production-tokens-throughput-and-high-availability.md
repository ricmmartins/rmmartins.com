---
slug: "azure-openai-in-production-tokens-throughput-and-high-availability"
aliases:
  - "/2026/06/19/azure-openai-in-production-tokens-throughput-and-high-availability/"
translationKey: "azure-openai-em-producao-tokens-throughput-e-alta-disponibilidade"
title: "Azure OpenAI in production: tokens, throughput, and high availability"
description: "HTTP 429 isn't a bug, it's bad capacity planning. Deployment types, PTU vs Standard, multi-region, retry patterns, and how not to take down your chatbot on launch day."
date: 2026-06-19T10:00:00-04:00
categories:
  - AI
  - Azure
tags:
  - ai
  - infrastructure
  - azure
  - azure-openai
  - ptu
  - rate-limiting
  - high-availability
series:
  - "AI for Infrastructure Engineers"
---

Eleventh post in the series. In the [previous one](/2026/06/15/platform-ops-building-a-self-service-ai-platform/), we built the self-service AI platform with multi-tenancy and scheduling. This time it's the service everybody wants to consume: Azure OpenAI, and how to run it without getting slapped by 429s.

**tl;dr**

- Azure OpenAI capacity is a token problem before it is a scaling problem.
- Design around TPM and RPM, back off on 429s, and route across deployments instead of betting everything on one endpoint.

## The 429 that changed everything

Your team launched an internal chatbot on Monday. Day 1 was demos for leadership and Slack praise. Day 3 brought "the bot is slow." Day 5 brought HTTP 429 on 30% of requests. You open Azure Monitor and find the 80K TPM ceiling waiting for you.

The data science team's response is predictable: "Increase the limit." Sometimes that is the answer. Often it isn't. Quota changes are not instant, and more TPM does nothing for a bad prompt, a bloated system message, or retry code that hammers the same endpoint until throttling turns into a pileup.

Before you ask for more capacity, understand how Azure OpenAI measures it, limits it, and bills it.

## Tokens: the unit that matters

A token is a chunk of a word. LLMs do not process text character by character. They break it into subwords. In English, 1 token is roughly 4 characters or 0.75 words.

**Everything in Azure OpenAI is measured in tokens:** billing, throughput limits, context windows, rate limiting.

```
Total Tokens = System Prompt + User Input + Output (completion)
```

Typical chatbot: 500 tokens (system) + 300 (user) + 800 (response) = 1,600 tokens/request. Multiply by concurrent users and requests per minute: that's your throughput requirement.

Run the numbers on Monday's chatbot: 80,000 TPM divided by 1,600 tokens is **50 requests per minute**. That is less than one per second for the whole company. No retry logic fixes that.

With reasoning models, add the tokens the model spends thinking. They never show up in the answer, but they are billed and counted as output.

**Infra ↔ AI translation:** Tokens are the payload packets of the AI world. TPM is your bandwidth ceiling. RPM is your request rate cap. Same diagnostic reasoning, different units.

### Context windows

| Model | Total window | Max input | Azure retirement |
|-------|--------------|-----------|------------------|
| `gpt-5.4` | 1.05M | 922K | Sep 2, 2027 |
| `gpt-5.4-mini` | 400K | 272K | Sep 21, 2027 |
| `gpt-5-mini` | 400K | 272K | Jul 13, 2027 |
| `gpt-4o` (2024-11-20) | 128K | 128K | Apr 14, 2027 |

*Checked in December 2026. Models on Azure have an end date, and a deployment pinned to a retired version starts returning errors. Put the [retirement schedule](https://learn.microsoft.com/azure/foundry/openai/concepts/model-retirement-schedule) on the same calendar as your certificates.*

A large context window doesn't mean you should fill it. A 100K-token request consumes the same TPM as 62 requests of 1,600 tokens.

## Deployment types: the architectural decision

These are two separate choices: how you pay (per token or for provisioned capacity) and where the request is processed.

| Where it's processed | Pay per token | Provisioned capacity (PTU) |
|----------------------|---------------|----------------------------|
| Only in the resource's region | `Standard` | `ProvisionedManaged` |
| Inside the data zone (US, EU, or APAC) | `DataZoneStandard` | `DataZoneProvisionedManaged` |
| Any Azure region that hosts the model | `GlobalStandard` | `GlobalProvisionedManaged` |

| Characteristic | Pay per token | PTU |
|---------------|---------------|-----|
| **Billing** | Per input and output token | Per PTU per hour, with or without traffic. A 1-month or 1-year reservation gives a discount |
| **Throughput** | Quota-limited (TPM/RPM) | Capacity dedicated to the deployment |
| **Latency** | Variable, shared infrastructure | More predictable, with a defined target per model |
| **429** | When you exceed quota, or when shared capacity gets tight | At 100% utilization |

Two details are easy to miss:

- **Data at rest stays in the resource's geography for every type.** What changes is where inference runs. For the compliance team, that difference decides the deployment type.
- **Quota is not capacity.** Approved PTU quota doesn't mean the region has room. Create the deployment first and buy the reservation second, because the reservation is a billing discount and doesn't hold any hardware.

### When to use each

1. **Variable, low volume, experimental?** → Global Standard. It has the highest default quota and gets new models first.
2. **Processing has to stay in the US or the EU?** → Data Zone Standard
3. **Processing has to stay in one region?** → Regional Standard, after checking that the model exists there. Many of the new ones don't.
4. **High, steady volume with a latency target?** → PTU, at whatever scope your data residency rules allow
5. **Mission-critical production with overflow?** → PTU primary + a pay-per-token deployment as overflow

### Creating deployments via CLI

```bash
# Create the Azure OpenAI resource
az cognitiveservices account create \
  --name aoai-prod \
  --resource-group rg-ai-prod \
  --kind OpenAI \
  --sku S0 \
  --location eastus \
  --custom-domain aoai-prod \
  --yes

# Create a pay-per-token deployment
az cognitiveservices account deployment create \
  --name aoai-prod \
  --resource-group rg-ai-prod \
  --deployment-name chat-prod \
  --model-name gpt-5.4-mini \
  --model-version "2026-03-17" \
  --model-format OpenAI \
  --sku-name "GlobalStandard" \
  --sku-capacity 80
```

On pay-per-token, `sku-capacity` is TPM in thousands. 80 = 80K TPM.

The deployment is called `chat-prod`, not the model name, on purpose. The application calls the deployment. When the model retires, you swap what sits behind the name and leave the code alone.

> **PTU throughput varies.** Each model has its own TPM per PTU and its own PTU minimum, and output tokens weigh more than input tokens. Use the [Foundry capacity calculator](https://ai.azure.com/nextgen/goto/build/models/ptu-calculator) with your actual traffic patterns and validate with load testing before committing.

## Rate limiting: understanding the two axes

On pay-per-token, Azure OpenAI enforces two independent limits:

- **TPM** (Tokens Per Minute): total tokens (input + output) processed
- **RPM** (Requests Per Minute): number of API calls, regardless of tokens

You can hit TPM with a few large requests (RAG with long documents) or RPM with many small requests (single-line classification). They're different constraints that need different solutions.

RPM has a catch: it is evaluated over short windows, 1 or 10 seconds. A 600 RPM deployment accepts about 10 requests per second. A batch job that fires 50 at once gets 429s while the per-minute chart looks almost empty.

And not every 429 is quota. Pay-per-token capacity is shared, and the service can lower your effective limit for a few hours when demand is high. To tell the cases apart, compare the `x-ratelimit-limit-tokens` header with the TPM you configured. If the header is lower, asking for more quota won't help. I covered these cases in [Azure OpenAI 429 errors: why they happen and how to fix them](https://devblogs.microsoft.com/all-things-azure/azure-openai-429-errors-why-they-happen-and-how-to-fix-them/).

### Checking deployment rate limits

```bash
az cognitiveservices usage list \
  --location eastus \
  --query "[?limit > \`0\`].{Quota:name.value, Used:currentValue, Limit:limit}" \
  --output table
```

This shows how much quota is **allocated** to deployments, per region, model, and type. It doesn't show live consumption. For that, read the `x-ratelimit-remaining-tokens` and `x-ratelimit-remaining-requests` headers, which come back on every response.

## The correct retry pattern (and the wrong one)

The most common mistake: immediate retry in a tight loop. This turns occasional throttling into a storm that takes down the system.

The `openai` SDK already does the right thing on its own: it retries 429s, honors `Retry-After`, and adds jitter. The default is two retries. For most applications, raising that number is enough:

```python
client = OpenAI(base_url=..., api_key=..., max_retries=5)
```

Write your own loop only when you need more control, such as logging each attempt or switching to another deployment. When you do, turn off the SDK's retry:

```python
import random
import time

import openai
from azure.identity import DefaultAzureCredential, get_bearer_token_provider
from openai import OpenAI

token_provider = get_bearer_token_provider(
    DefaultAzureCredential(), "https://ai.azure.com/.default"
)

client = OpenAI(
    base_url="https://aoai-prod.openai.azure.com/openai/v1/",
    api_key=token_provider,  # Entra ID identity, no key
    max_retries=0,           # turns off the SDK's built-in retry
)


def call_with_backoff(client, messages, max_retries=5, max_wait=60):
    for attempt in range(max_retries):
        try:
            return client.chat.completions.create(
                model="chat-prod",  # deployment name
                messages=messages,
            )
        except openai.RateLimitError as e:
            if attempt == max_retries - 1:
                raise
            headers = e.response.headers
            if "retry-after-ms" in headers:
                wait = float(headers["retry-after-ms"]) / 1000
            elif "retry-after" in headers:
                wait = float(headers["retry-after"])
            else:
                wait = 2 ** attempt
            if wait > max_wait:
                raise
            time.sleep(wait + random.uniform(0, 1))
```

Without `max_retries=0`, the two retry layers multiply. Five attempts of yours with two SDK retries inside each one become **15 calls**. Failed requests still count against the per-minute limit, so throttling gets worse.

`max_wait` is there for a reason too. Sometimes `Retry-After` comes back in hours, not seconds. Holding a user's thread that long is worse than returning the error or switching routes.

**Always respect the `Retry-After` or `retry-after-ms` header** and add random jitter to avoid thundering herd (all clients retrying at the same instant).

### Content filtering still spends capacity

Content filtering is separate from rate limiting, but it shows up in the same operational picture. A blocked prompt can return `400` with `content_filter`. A generated answer can stop with `finish_reason=content_filter`. Either way, the request still consumed work up to the point where filtering happened, so track filtered calls next to 429s instead of treating them as some unrelated product quirk.

## High availability: multi-deployment

For production, never depend on a single deployment in a single region.

### Architecture with APIM as gateway

Azure API Management in front of multiple Azure OpenAI deployments:

```
                       ┌──────────────────────────────┐
 app ──► APIM ──► pool │ priority 1: PTU (East US)    │
                       │ priority 2: Standard (W US)  │
                       │ priority 3: Global Standard  │
                       └──────────────────────────────┘
   circuit open on priority 1 → traffic moves to 2
```

1. **Primary:** PTU deployment in East US (guaranteed capacity, no 429s while traffic stays within purchased capacity)
2. **Secondary:** Standard deployment in West US (overflow, pay-per-token)
3. **Tertiary:** Global Standard (catch-all when primaries are under pressure)

You no longer have to write all of that logic in policy. APIM has **backend pools** with priorities and a **circuit breaker** that honors `Retry-After`:

```bicep
// apim, ptuUrl, and paygoUrl come from template parameters
var backends = [
  { name: 'aoai-ptu', url: ptuUrl }
  { name: 'aoai-paygo', url: paygoUrl }
]

resource backend 'Microsoft.ApiManagement/service/backends@2024-05-01' = [for b in backends: {
  parent: apim
  name: b.name
  properties: {
    url: b.url
    protocol: 'http'
    circuitBreaker: {
      rules: [
        {
          name: 'throttle-or-down'
          failureCondition: {
            count: 1
            interval: 'PT10S'
            statusCodeRanges: [
              { min: 429, max: 429 }
              { min: 500, max: 599 }
            ]
          }
          tripDuration: 'PT10S'
          acceptRetryAfter: true
        }
      ]
    }
  }
}]

resource pool 'Microsoft.ApiManagement/service/backends@2024-05-01' = {
  parent: apim
  name: 'aoai-pool'
  properties: {
    type: 'Pool'
    pool: {
      services: [
        { id: backend[0].id, priority: 1 }
        { id: backend[1].id, priority: 2 }
      ]
    }
  }
}
```

Priority 2 only gets traffic when every backend in priority 1 has its circuit open. The circuit breaker protects the next requests, but the one that hit the 429 still returns an error. For that one, add a short retry to the policy:

```xml
<inbound>
  <base />
  <set-backend-service backend-id="aoai-pool" />
</inbound>
<backend>
  <retry condition="@(context.Response.StatusCode == 429 || context.Response.StatusCode >= 500)"
         count="1" interval="1" first-fast-retry="true">
    <forward-request buffer-request-body="true" />
  </retry>
</backend>
```

Three things to check before you turn this on:

- **Same deployment name in every resource.** The name goes in the call. If each region uses a different one, failover becomes a 404.
- **Data residency applies to the fallback too.** If the primary is regional for legal reasons, Global Standard as the last route breaks that requirement on the day of the incident. Use Data Zone or another permitted region.
- **The circuit breaker isn't available in the Consumption tier**, and it's approximate, because each gateway instance counts failures on its own.

If your only problem is spikes on top of PTU, look at native **spillover** first. It sends the overflow from a provisioned deployment to a pay-per-token one in the same resource, with no gateway. It doesn't cover a regional outage.

### Capacity monitoring

```bash
RES="/subscriptions/{sub}/resourceGroups/rg-ai-prod/providers/Microsoft.CognitiveServices/accounts/aoai-prod"

# Tokens processed per minute
az monitor metrics list --resource "$RES" \
  --metrics "TokenTransaction" \
  --interval PT1M --aggregation Total \
  --filter "ModelDeploymentName eq 'chat-prod'"

# Requests by status code: this is where the 429 rate shows up
az monitor metrics list --resource "$RES" \
  --metrics "AzureOpenAIRequests" \
  --interval PT1M --aggregation Total \
  --filter "ModelDeploymentName eq 'chat-prod' and StatusCode eq '*'"
```

For PTU, the metric that matters is `AzureOpenAIProvisionedManagedUtilizationV2`. At 100%, the service starts returning 429s.

### Alerts that matter

These values are a starting point. Tune them to your traffic.

| Metric | Threshold | Action |
|--------|-----------|--------|
| TPM > 80% of allocation | Sustained 5 min | Evaluate scale or routing |
| PTU utilization > 90% | Sustained 5 min | Check spillover, consider more PTUs |
| HTTP 429 rate > 1% | Sustained 2 min | Activate overflow deployment |
| TTFT P95 > 3s | Sustained 5 min | Investigate capacity |
| Error rate > 5% | Immediate | Incident response |

Azure Monitor gives you minimum, maximum, and average for time to first token (`AzureOpenAITimeToResponse`). It doesn't compute P95. If your target is a percentile, measure it in the application or the gateway.

## Cost and performance optimization

### Prompt caching

Repeated prefixes are billed at a reduced rate, with two conditions: the prompt needs at least **1,024 tokens**, and the first 1,024 have to be identical. One different character in there means zero cache. Putting the date and time at the top of the system prompt is the easiest way to lose the discount without noticing.

The chatbot in this example, with a 500-token system prompt, only benefits once the conversation history pushes it past that minimum. Put the static part first, the variable part last, and check `cached_tokens` in the response `usage`. Starting with the GPT-5.6 family, writing to the cache can be billed too.

### Multi-model routing

Not every request needs the most capable (and most expensive) model. Route accordingly:

| Request type | Model | Rationale |
|-------------|-------|-----------|
| Simple FAQ, classification | `gpt-5.4-nano` or `gpt-5.4-mini` | Costs a fraction of the price and is usually good enough |
| Short summarization | `gpt-5.4-mini` | Good quality for simple texts |
| Complex reasoning | `gpt-5.4` | Needs the full model |
| Code generation | `gpt-5.4` | Accuracy matters more than cost |

A simple router based on input length, intent, or a cheap first-pass classifier can take a real bite out of inference costs.

## Further reading

- [Azure OpenAI deployment types](https://learn.microsoft.com/azure/foundry/foundry-models/concepts/deployment-types)
- [Azure OpenAI quotas and limits](https://learn.microsoft.com/azure/ai-foundry/openai/quotas-limits)
- [API Management retry policy](https://learn.microsoft.com/azure/api-management/retry-policy)
- [Backends, pools, and circuit breaker in API Management](https://learn.microsoft.com/azure/api-management/backends)
- [Spillover for provisioned deployments](https://learn.microsoft.com/azure/foundry/openai/how-to/spillover-traffic-management)

## In the next post

Azure OpenAI is running with HA, sane retries, and model routing that does not burn money for sport. Next comes the **troubleshooting playbook**: NVIDIA driver crashes, CUDA OOM, pods stuck in Pending, and latency spikes that look mysterious until you dig.