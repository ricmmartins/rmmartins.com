---
slug: "introduction-to-ai-and-comparing-openai-with-azure-openai"
title: "OpenAI or Azure OpenAI: what actually changes for your infrastructure"
description: "Same models, different service. How OpenAI and Azure OpenAI differ in code, identity, network, data handling, quota, and model lifecycle, and how to choose."
date: 2024-05-10T10:00:00-04:00
lastmod: 2026-12-30T11:00:00-05:00
categories:
  - AI
tags:
  - AI
  - Azure
  - OpenAI
  - Azure OpenAI
  - LLM
  - GPT
aliases:
  - "/2024/05/10/introduction-to-ai-and-comparing-openai-with-azure-openai/"
---

You can call the same GPT model through two different services. OpenAI runs one. Microsoft runs the other, inside Azure, and it is now part of Microsoft Foundry. The model gives similar answers in both. What changes is everything around it: who authenticates the call, which network it crosses, where it's processed, what gets stored, and when the model is retired.

This post is about those differences, because they decide the choice for most infrastructure teams.

*Rewritten in December 2026. I work at Microsoft, so weigh that as you read. The documentation for both services is linked at the end.*

## The code is almost the same

Since the v1 API, both services work with the same Python client. This is OpenAI:

```python
from openai import OpenAI

client = OpenAI()  # reads OPENAI_API_KEY

response = client.responses.create(
    model="<model-name>",
    input="Explain what a 429 is in one sentence.",
)
```

And this is Azure OpenAI, with no API key:

```python
from azure.identity import DefaultAzureCredential, get_bearer_token_provider
from openai import OpenAI

token_provider = get_bearer_token_provider(
    DefaultAzureCredential(), "https://ai.azure.com/.default"
)

client = OpenAI(
    base_url="https://<your-resource>.openai.azure.com/openai/v1/",
    api_key=token_provider,
)

response = client.responses.create(
    model="<deployment-name>",
    input="Explain what a 429 is in one sentence.",
)
```

Look at the `model` field. In OpenAI it is the name of a model. In Azure it is the name of a **deployment** that you created, which points to a model and a version. That's the most common cause of a 404 when moving code from one to the other. It's also useful: you can change the model behind a deployment without touching the application.

Matching syntax doesn't mean matching features. New models and API features don't always arrive in both at the same time, so check the one you depend on.

## What changes around the model

| | OpenAI | Azure OpenAI |
|---|--------|--------------|
| **Identity** | API keys, organized by project | Entra ID with managed identity, or keys |
| **Permissions** | Project and organization roles | Azure RBAC, same as your other resources |
| **Network** | Public endpoint | Public endpoint, or private endpoint inside your VNet |
| **Where it's processed** | Data residency is a separate, optional setting | You choose per deployment: global, data zone (US, EU, APAC), or one region |
| **Capacity** | Rate limits by usage tier | TPM quota per region, model, and deployment type. PTUs for dedicated capacity |
| **Logs and metrics** | OpenAI dashboard | Azure Monitor, next to the rest of your stack |
| **Billing** | OpenAI account | Azure invoice, with your existing agreement |
| **Setup** | An account and a key | Subscription, resource, deployment, quota, role assignment |

The last row matters. For a prototype on a Saturday, OpenAI gets you there faster. The Azure column pays off when the company already has rules about identity, network, and audit, because the service follows the same ones.

## What happens to your data

Start with what is the same: **neither trains models on your API data by default**. That applies to the APIs. Consumer ChatGPT has its own settings and its own terms.

The differences are in the details:

- **Who sees it.** In Azure, prompts and completions aren't available to OpenAI. Microsoft hosts the models in its own environment.
- **Abuse monitoring.** Both services watch for misuse. OpenAI keeps abuse monitoring logs for up to 30 days by default. In Azure, content flagged by the system can be stored for review by Microsoft employees, in the geography of your resource.
- **Opting out of that storage.** OpenAI has Zero Data Retention, with prior approval. Azure has Modified Abuse Monitoring, also with approval. **This is changing:** for models first released on or after **January 15, 2027**, Modified Abuse Monitoring won't be available in Azure, even for customers who already have it. If a contract of yours depends on it, talk to your legal team before adopting a new model.
- **Stateful features.** The Responses API stores conversation history so it can continue a conversation. Threads, files, and vector stores persist data too. "The model is stateless" is true about the model, not about every feature around it.

Processing location is a separate question from storage. A Global deployment in Azure keeps data at rest in your geography, but can process the request in any region that hosts the model. If the requirement is "processed in the EU," the deployment type has to be Data Zone or regional.

## Models retire, and on different schedules

Each service has its own retirement calendar. In Azure, every model version has a published date, and calls to a retired version fail. As of December 2026, the `gpt-4o` versions still running retire between January and April 2027.

So the model name can't live in your code. Put it in configuration, keep a small set of test questions with expected answers, and run it against the replacement before you switch. A model change alters tone, format, and token count even when the API stays the same.

Availability also varies by region. New models usually show up first as Global deployments, and some never get a regional one. Check the region table before promising data residency for a specific model.

## How to choose

Go with **OpenAI** when:

- You need a new model or feature as soon as it ships.
- The team is small, there's no Azure in the picture, and API keys in a vault are acceptable.

Go with **Azure OpenAI** when:

- The application already runs in Azure and can use a managed identity.
- Security requires private network access or central audit logs.
- You have to control where requests are processed, per workload.
- You need dedicated capacity with a latency target (PTU).

Some companies use both: OpenAI to explore, Azure for production. If you go that way, isolate the client creation in one function. The two snippets above differ by a few lines, and that is the whole migration, as long as you didn't build on a feature that only one of them has.

## Next step

If you pick Azure, the first production problem is usually HTTP 429. I covered quota, retries, PTU, and failover in [Azure OpenAI in production](/azure-openai-in-production-tokens-throughput-and-high-availability/).

## Sources

- [Azure OpenAI v1 API](https://learn.microsoft.com/azure/foundry/openai/api-version-lifecycle)
- [Data, privacy, and security for models sold by Azure](https://learn.microsoft.com/azure/foundry/responsible-ai/openai/data-privacy)
- [Deployment types](https://learn.microsoft.com/azure/foundry/foundry-models/concepts/deployment-types)
- [Model retirement schedule](https://learn.microsoft.com/azure/foundry/openai/concepts/model-retirement-schedule)
- [OpenAI: your data in the API](https://developers.openai.com/api/docs/guides/your-data)
