---
slug: "agent-governance-microsoft-foundry"
aliases:
  - "/2026/07/28/agent-governance-microsoft-foundry/"
translationKey: "governanca-agentes-microsoft-foundry"
title: "Agent Governance on Microsoft Foundry"
description: "How Microsoft Foundry handles identity, RBAC, tool catalogs, and policy enforcement for AI agents at organizational scale."
date: 2026-07-28T10:00:00-04:00
lastmod: 2026-12-30T17:00:00-05:00
categories:
  - AI
  - Azure
tags:
  - microsoft-foundry
  - governance
  - rbac
  - azure-policy
  - ai-agents
  - entra-id
series:
  - "MCP Agents and Infrastructure"
---
# Chapter 5: Governance on Microsoft Foundry

The previous four posts built agents I designed myself, so I could still keep the whole thing in my head. That arrangement lasts right up until another team stands up its own agent on the same platform. Then the question stops being "is this tool safe" and becomes "how do I know what is running, where, and with which permissions?" That is the point where governance stops being a nice habit and becomes table stakes.

Microsoft's platform for this, now called **Microsoft Foundry**, already covers a good chunk of what I applied by hand in the earlier posts. You may still see the older Azure AI Foundry naming in parts of the portal and in older docs while the rename finishes rolling out. This post is about what the platform handles for you and what it still leaves on your desk, because both matter to whoever has to sign off on the design.

**tl;dr**
- Use Foundry projects as isolation boundaries so teams do not share state and tools by accident.
- Pin the active version in production and keep a separate production project. By default, whoever creates a new version puts it live.
- Use the per-agent identity, grant it little, and remember every new version inherits those grants.
- Set tool policies to `Deny` when you are ready. They start in `Audit`, which blocks nothing.

## Foundry resource and project as the unit of isolation

In the current Foundry model, the top-level resource is the Foundry account itself (`Microsoft.CognitiveServices/accounts`) and projects sit underneath it as isolated workspaces for teams. Older hub-based projects still exist, but they [don't show up in the new portal](https://learn.microsoft.com/azure/foundry/how-to/navigate-from-classic), so I would not start anything there. Files, conversation state, and indexes stay scoped to the project unless you choose to share something explicitly.

Applied to the agents from this series, the token watchdog and the AKS diagnoser could live in the same project because they belong to the same SRE team. The data team's agent goes in a different one. That separation only holds if roles are assigned at the project. Anyone with `Foundry User` on the whole resource can work in every project under it.

Inside a project the boundary is weak: [anyone who can call a prompt agent can reference any project file by ID](https://learn.microsoft.com/azure/foundry/concepts/rbac-foundry#agent-scope-role-assignments), even when their permission covers only that one agent. If two groups must not see each other's files, use separate projects.

## Granular RBAC: who creates isn't who publishes

Foundry has [its own Azure roles](https://learn.microsoft.com/azure/foundry/concepts/rbac-foundry): `Foundry Agent Consumer` can only talk to an agent, `Foundry User` creates and changes agents in the project, and `Foundry Project Manager` is the minimum for publishing. The last two are the former `Azure AI User` and `Azure AI Project Manager`, renamed. In the earlier posts, I was simultaneously the one who wrote, tested, and "published" every agent. In a real organization, those need to be different roles.

What changes the design is what "publish" means today. In the [current model](https://learn.microsoft.com/azure/foundry/agents/how-to/migrate-agent-applications), an agent gets a stable endpoint the moment it is created, and publishing now means distributing it to Teams and Microsoft 365. The endpoint defaults to [`Always use latest`](https://learn.microsoft.com/azure/foundry/agents/how-to/configure-agent#traffic-routing), so whoever creates a new version is already serving users with it, with no approval in between. Pin the active version for anything in production. Changing the pin is also just a change to the agent, so I would not rely on it alone. The control that holds is a production project where developers don't have `Foundry User` and only the pipeline identity changes agents.

Turn off key authentication on the resource too. Whoever has the key bypasses all of these roles.

## Identity per agent, not a shared credential

This is the point that most directly resolves a pain I dragged through the whole series. In the current model, every agent gets its own [Entra Agent Identity](https://learn.microsoft.com/azure/foundry/agents/concepts/agent-identity) at creation. It belongs to the agent, and new versions keep it. What is short-lived is the tokens, which Agent Service obtains without a secret stored in code or prompts. In posts 1 through 4, I kept insisting on least privilege and never sharing credentials between agents as a practice you have to remember to apply. For new agents, this part comes built in.

The identity starts with no permissions on your resources, and you grant the roles. Because it is the same across versions, whatever you granted for version 3 also applies to version 4, even if version 4 has tools nobody reviewed. Three cases don't follow the rule. Agents created before this change share the project identity, and migrating them creates a new identity without carrying the roles over. Connections configured with the project managed identity use that one instead of the agent's. And tools with their own key or OAuth follow the connection's credential.

## A governed tool/MCP catalog, not flags stitched together

Foundry has a tool catalog where you register MCP servers, including remote ones like the Azure DevOps server already available there, and choose which subset of tools each agent can use. It's the platform version of what I applied via `--access-level readonly` on `aks-mcp` back in post 1. The answer to "can this agent scale a deployment?" sits in the version definition, which is immutable and can still be read six months from now.

The catalog organizes, but it doesn't block. For blocking there are [two controls, both in preview](https://learn.microsoft.com/azure/foundry/control-plane/govern-tools), and they act at different moments:

| Control | When it acts | What it doesn't cover |
|---------|--------------|-----------------------|
| Azure Policy for approved tools | When an agent or toolbox is saved | Hosted agent code and prompt agents on the Copilot harness |
| Project `toolControls` | When the tool is called | Network calls that hosted agent code makes on its own |

You need both, with matching lists. With policy alone, a version saved before the assignment keeps running. With `toolControls` alone, the agent saves without errors and breaks at runtime. In the policy, approve each MCP server by address. Adding the `mcp` type to the list allows all of them.

## Policy as a deploy gate, not a manual review

There are built-in policies for [allowed models](https://learn.microsoft.com/azure/foundry/how-to/model-deployment-policy), [agent kinds](https://learn.microsoft.com/azure/foundry/how-to/agent-deployment-policy), tools, and content filters. In the earlier posts, every guardrail I built was my own code, reviewable only by me. Here the rule applies to any team, whether or not they ever read this blog series.

Check the effect before you count on the block. The tools policy defaults to `Audit`, which records the violation and lets the save through. Only `Deny` stops it. A change takes up to 30 minutes to apply, and the compliance report up to 12 hours. Start with `Audit`, see who would be affected, then move to `Deny`. None of these policies reads the system prompt to decide whether the agent handles data properly. That is still review and testing.

## Native observability instead of hand-rolled logging

In post 3, the guardrail I proposed for the watchdog was logging every decision by hand, so you could later audit why something became `info` instead of `urgent`. Foundry has [OpenTelemetry-based tracing](https://learn.microsoft.com/azure/foundry/observability/concepts/trace-agent-concept) that shows model and tool calls, plus evaluators for coherence, relevance, groundedness, and safety.

It only starts recording after you connect an Application Insights resource to the project. From then on, decide who reads that workspace, how long the data stays, and whether message content should go with it, because prompts and responses may carry customer data. LLM-based evaluators consume tokens and make mistakes too, so they work better for pointing at what a person should look at. The trace shows what the agent called. The business rule that decided `info` still has to be logged by your code.

## CI/CD with real versioning

Every change to an agent creates an immutable version, and the endpoint points at one of them. Rollback means pointing back at the previous version, with no re-deploy. The endpoint sends 100% of traffic to a single version, with no [gradual split](https://learn.microsoft.com/azure/foundry/agents/how-to/deploy-hosted-agent-production), so test the candidate by calling that version directly before you switch. The pipeline uses its own identity and one project per environment.

Going back restores the prompt, the model, and the tool list. It doesn't undo the role you granted to the agent identity, the change in the MCP server it calls, or anything it already executed. The old version also stays reachable for whoever can invoke the agent. If it had a security problem, delete it.

## Provisioning a Foundry resource and project via Terraform

For new deployments, use `azurerm_cognitive_account` for the Foundry resource and `azurerm_cognitive_account_project` for the project. The older `azurerm_ai_foundry` resources create the classic hub model, which [the provider docs](https://registry.terraform.io/providers/hashicorp/azurerm/latest/docs/resources/ai_foundry) now call legacy. This example was checked against the `azurerm` 5.16 docs:

```hcl
resource "azurerm_cognitive_account" "foundry" {
  name                = "foundry-sre-ai"
  location            = azurerm_resource_group.ai.location
  resource_group_name = azurerm_resource_group.ai.name
  kind                = "AIServices"
  sku_name            = "S0"

  identity {
    type = "SystemAssigned"
  }

  custom_subdomain_name      = "foundry-sre-ai"
  project_management_enabled = true
  local_auth_enabled         = false # Entra ID only, no API keys
}

resource "azurerm_cognitive_account_project" "watchdog" {
  name                 = "project-watchdog-429"
  location             = azurerm_resource_group.ai.location
  cognitive_account_id = azurerm_cognitive_account.foundry.id

  identity {
    type = "SystemAssigned"
  }
}
```

`custom_subdomain_name` is required for Agent Service and must be unique across Azure, so change the value. Every new team becomes one more reviewable block in a pull request. Terraform creates the resource and the project, but agent definitions stay out of state: they are project data, versioned by your pipeline through the SDK or `azd`.

## What the platform still doesn't solve on its own

There are limits, and "the platform handles that" is still one of the more dangerous sentences in architecture work. [Defender for Cloud's AI services protection](https://learn.microsoft.com/azure/defender-for-cloud/ai-threat-protection) is generally available and alerts on jailbreak attempts and leaked credentials, among others. Detection specific to agents is in preview and [depends on Microsoft Agent 365](https://learn.microsoft.com/defender-xdr/security-for-ai/ai-agent-detection-protection). These are alerts: they arrive after somebody tried.

They also can't tell whether a document written yesterday to your RAG container should be there. Whoever writes to the grounding source can influence the agent's answers, so restrict and audit that write access the way you do with code. And the platform does not do the tool-by-tool thinking for you.

To close with something practical: you can track content filter changes in Log Analytics and treat them as security configuration changes. The Activity Log has to be flowing to the workspace through a subscription diagnostic setting:

```kql
AzureActivity
| where ResourceProviderValue =~ "MICROSOFT.COGNITIVESERVICES"
| where OperationNameValue has_any ("raiPolicies", "raiBlocklists", "deployments")
| where OperationNameValue has_any ("write", "delete")
| where ActivityStatusValue in~ ("Success", "Succeeded")
| project TimeGenerated, Caller, OperationNameValue, _ResourceId, ActivityStatusValue
| order by TimeGenerated desc
```

`deployments` is in the list because swapping the filter attached to a model changes the deployment and leaves the content policy untouched. The query doesn't show new agent versions. Those operations go through the project endpoint, and the Activity Log only records what goes through Azure Resource Manager.

## Wrapping up the series

Five posts, from concept to governance: what MCP is and how an agent decides the sequence of calls on its own; a watchdog that started as a deterministic script and only later gained reasoning, with the guardrail of never gaining the power to act; an orchestrator that correlates two agents without creating a new attack surface; and now the platform layer that formalizes all of it beyond what fits in the memory of whoever wrote the code.

The thread connecting all five is always the same: decision autonomy, yes; autonomy to act on production, no, unless it's an explicit, auditable, reviewed choice rather than a configuration accident. That holds for the `--access-level readonly` on a command-line flag, and it holds for the tool catalog of an entire Microsoft platform, at a completely different scale.

If your company is already at the point where several teams are standing up agents with no shared view, do this design work early. Untangling it later is slower and usually more political.

That answers the opening governance question. You get a place to see what is running, where it lives, and which permissions it carries, without relying on tribal memory.

> **Note on time-sensitivity:** this post was last checked in December 2026. The publishing model and the role names changed this year, and part of the controls above is in preview. In code, use role IDs instead of names, and check the [current documentation](https://learn.microsoft.com/en-us/azure/foundry/) before you design around a feature.

## What can go wrong

1. **Over-governance paralyzes deployment.** If every tool addition requires a Foundry Project Manager approval and an Azure Policy gate, a simple agent update that needs a new MCP tool can take days. Design your approval workflow with an expedited path for low-risk tool additions.
2. **Catalog drift.** The tool catalog shows what's registered, but if someone updates the MCP server to expose new tools without updating the catalog, the agent may gain capabilities nobody reviewed. Pin MCP server versions and treat updates as deploy events.
3. **Identity sprawl.** Each agent gets its own identity, and migrating a legacy agent creates another one. Test agents that nobody deletes keep their role assignments. List agent identities in the Entra admin center and remove the ones without an owner.
4. **Policy bypass via custom code.** Azure Policy only covers what it can see. If hosted agent code calls an external API directly, neither the tools policy nor `toolControls` applies. Enforce network-level controls (virtual network, egress rules) alongside policy.
5. **Audit fatigue.** Full tracing on every agent call generates enormous volumes of telemetry. Define retention policies and sampling rates upfront, or the audit data becomes too expensive to store and too noisy to query.

## Series navigation

1. [MCP and agents 101 for infra engineers](/2026/07/01/mcp-and-agents-101-for-infra-engineers/)
2. [Building a deterministic 429 watchdog](/2026/07/08/deterministic-429-watchdog-azure-openai/)
3. [From script to agent: giving the watchdog decision autonomy](/2026/07/14/agentic-watchdog-decision-autonomy-guardrails/)
4. [Multi-agent orchestration: correlating AKS and Azure OpenAI](/2026/07/21/multi-agent-orchestration-aks-openai-correlation/)
5. **Agent governance on Microsoft Foundry** ← you are here

## Further reading

- [Microsoft Foundry documentation](https://learn.microsoft.com/en-us/azure/foundry/)
- [Create a project in Microsoft Foundry](https://learn.microsoft.com/en-us/azure/foundry/how-to/create-projects)
- [Role-based access control for Microsoft Foundry](https://learn.microsoft.com/en-us/azure/foundry/concepts/rbac-foundry)
- [Overview of Azure Policy](https://learn.microsoft.com/en-us/azure/governance/policy/overview)
- [What is Azure role-based access control (Azure RBAC)?](https://learn.microsoft.com/en-us/azure/role-based-access-control/overview)

**Companion repo**: I put together the Terraform used from post 2 through post 5, covering Cognitive Account and deployment resources, Action Group, Metric Alert, managed identity with RBAC, and the Foundry resource plus project, in a single per-post-commented file at `infra/terraform/main.tf` in [agentic-infra-handbook](https://github.com/ricmmartins/agentic-infra-handbook).

*Leia este post em [Português](https://ricardomartins.com.br/governanca-agentes-microsoft-foundry/).*
