---
slug: "agentic-watchdog-decision-autonomy-guardrails"
aliases:
  - "/2026/07/14/agentic-watchdog-decision-autonomy-guardrails/"
translationKey: "watchdog-agente-autonomia-decisao-guardrails"
title: "From Script to Agent: Giving the Watchdog Decision Autonomy"
description: "Adding a reasoning layer to the 429 watchdog so it can tell a benign batch spike from a runaway agent, with explicit guardrails."
date: 2026-07-14T10:00:00-04:00
lastmod: 2026-12-30T17:00:00-05:00
categories:
  - AI
  - Azure
tags:
  - ai-agents
  - azure-openai
  - mcp
  - guardrails
  - sre
  - alert-fatigue
series:
  - "MCP Agents and Infrastructure"
---
# Chapter 3: From Script to Agent

In the previous post, the Azure OpenAI quota watchdog was a script with `if pct_of_tpm > 0.8: alert`. That works, but it has the same flaw every blunt monitoring rule has: context does not exist. A batch job that predictably eats 90% of TPM for 10 minutes every Friday night looks identical to an agent gone feral and burning tokens all afternoon. Both cross the threshold. Only one should wake somebody up.

This post is about closing that gap: giving the watchdog a reasoning layer, without giving up any of the guardrails we've already set.

**tl;dr**
- The one-minute watchdog stays deterministic and only calls the model after the TPM threshold is crossed.
- The agent gets historical usage and priority-based alerting tools, not production write access.
- The model decides whether the event is `info`, `warning`, or `urgent` by comparing the current spike with past patterns.
- Audit the reasoning, rate-limit alerts, and review low-priority decisions so the watchdog stays useful.

## What changes (and what doesn't)

What does **not** change is the part that matters most: the server still only reads telemetry and only writes to notification channels. No new tool gets to act on the resource. Giving autonomy over *how to alert* is one thing. Giving autonomy to *change production* is a different class of problem, and two blog posts do not buy you that much operational maturity.

What changes is what happens between detecting the threshold and deciding what to do. Two new tools join the server:

```python
from collections import defaultdict
from datetime import timedelta
from typing import Literal

import httpx


@mcp.tool()
def get_token_usage_history(deployment_name: str, days_back: int = 30) -> dict[str, object]:
    """Returns the deployment's consumption pattern over the last N days (7 to 30),
    as average TPM in 5-minute bins, grouped by UTC day of week and hour.
    samples is the number of distinct days behind each bucket."""
    _validate_deployment_name(deployment_name)  # the same validation as post 2
    if not 7 <= days_back <= 30:
        raise ValueError("days_back must be between 7 and 30")
    response = _get_metrics_client().query_resource(
        resource_uri=OPENAI_RESOURCE_ID,
        metric_names=["TokenTransaction"],
        timespan=timedelta(days=days_back),
        granularity=timedelta(minutes=5),
        aggregations=["Total"],
        filter=f"ModelDeploymentName eq '{deployment_name}'",
    )
    peaks: dict[str, dict] = defaultdict(dict)  # bucket -> {day: peak}
    for series in response.metrics[0].timeseries:
        for point in series.data:
            bucket = point.timestamp.strftime("%a-%H")
            day = point.timestamp.date()
            tpm = (point.total or 0) / 5
            peaks[bucket][day] = max(tpm, peaks[bucket].get(day, 0))
    return {
        "unit": "peak 5-minute average TPM per day, UTC",
        "pattern": {
            bucket: {
                "typical": round(sum(days.values()) / len(days)),
                "max": round(max(days.values())),
                "samples": len(days),
            }
            for bucket, days in peaks.items()
        },
    }


@mcp.tool()
def send_priority_alert(message: str, priority: Literal["info", "warning", "urgent"]) -> str:
    """Posts an alert to the right notification path for its priority."""
    webhook_url = {
        "info": SLACK_INFO_WEBHOOK_URL,
        "warning": SLACK_INFO_WEBHOOK_URL,
        "urgent": SLACK_URGENT_WEBHOOK_URL,
    }[priority]
    prefix = {
        "info": "ℹ️",
        "warning": "⚠️",
        "urgent": f"🚨 <!subteam^{ONCALL_SLACK_GROUP_ID}>",
    }[priority]
    response = httpx.post(webhook_url, json={"text": f"{prefix} {message}"}, timeout=10.0)
    response.raise_for_status()
    return "sent"
```

(`mcp` here is the same `FastMCP` instance created in post 2; these two tools join the same `watchdog429` server, not a separate one.)

Pin the versions: `pip install "mcp<2" "azure-monitor-query<2"`. In `mcp` 2.x, `FastMCP` became `MCPServer`, and `azure-monitor-query` 2.0 removed `MetricsQueryClient`. The replacement, `azure-monitor-querymetrics`, uses a [batch API that requires `Monitoring Reader` on the whole subscription](https://learn.microsoft.com/azure/azure-monitor/metrics/migrate-to-batch-api). If you watch a single account, staying on 1.x keeps the permission scoped to it, at the cost of depending on a version that no longer evolves.

The 5-minute interval is deliberate. With hourly totals, a 10-minute spike at 90% turns into an hourly average around 15% and disappears from the baseline. And comparing an hourly total with a per-minute limit is comparing different units.

The first one gives the agent a baseline for comparison: "has this happened before at this same time?" The second separates the act of notifying from the urgency level. The reasoning layer decides the level, not the tool. The mention uses the group ID (`<!subteam^ID>`) because an `@oncall-ai` typed into webhook text shows up as text and notifies nobody. A Slack message does not wake anyone up either: if `urgent` means waking somebody, that destination has to be your paging tool.

## Where the model comes in (and where it doesn't)

One thing to get right here: **the model does not run every minute**. The deterministic script from post 2 stays the poller: it runs on the cron, once a minute, at zero LLM cost, and only starts the agent once the threshold is crossed. One agent run is at least two model calls: one that asks for the history and one that decides and sends the alert. Putting an LLM in the loop on every iteration of a monitoring cycle is wasting money on a path that, the overwhelming majority of the time, needs no reasoning at all. It's only worth paying the cost of a model call to decide the response level in the minutes the threshold actually gets crossed.

1. The cron poller runs once a minute with zero LLM cost.
2. If `get_token_usage_trend` stays at or below `0.8`, the loop ends and the next minute starts.
3. If the threshold is crossed and there was no alert in the last 10 minutes, the host runs the agent once.
4. The agent calls `get_token_usage_history`, reasons over the spike, and calls `send_priority_alert` with `info`, `warning`, or `urgent`.

The agent's system prompt stays small and direct: it doesn't need much more than this:

```
You are an Azure OpenAI quota watchdog. You were triggered because TPM
consumption passed 80%. Your only decision is the alert's priority
level: info, warning, or urgent.

The user message brings the deployment, the current TPM, the limit, the last
10 minutes of TPM and the current UTC time. Use get_token_usage_history to
compare it against the same UTC day of week and hour in the last 30 days.

- If the bucket has fewer than 3 samples, history is not evidence: do not use info.
- If the current pattern is consistent with past spikes at this same time: info.
- If it's an unprecedented spike but the curve is leveling off: warning.
- If it's an unprecedented spike AND the curve keeps climbing fast: urgent.

You have no tool that can act on the deployment. Your only possible
output is calling send_priority_alert exactly once.
```

Notice the last line: it exists to reinforce, in the prompt itself, the limit that's already baked into the architecture. Intentional redundancy. The real guardrail is the absence of the tool; the prompt is just the second layer.

The prompt's "exactly once" needs backing in code too, because the model can miss in both directions. The host counts the calls to `send_priority_alert`: it refuses the second one and, if the agent finishes, fails, or times out without sending anything, it sends the flat alert from post 2. This matters more than it looks. The watchdog fires when quota is running out, and if the agent uses the same deployment it is watching, its own call gets a 429 right when the alert is needed. Use a separate deployment with its own quota.

**Where this actually runs**: the schedule from post 2 and the conditional model invocation fit comfortably in an Azure Container Apps Job with a `*/1 * * * *` cron schedule. It starts a Python container, runs `get_token_usage_trend`, decides whether to invoke the model, and exits. Since every execution starts from scratch, the cooldown and the alert count have to live outside the container, for example in a blob or a table. No always-on server. No VM to babysit. The job's managed identity (`azurerm_user_assigned_identity` plus an `azurerm_role_assignment` for `Monitoring Reader` on the Cognitive Services account, and `Cognitive Services OpenAI User` to call the model) replaces any fixed API key; the full Terraform is in the series companion repo.

## Two scenarios side by side

**Scenario A**: Friday, 11 p.m., TPM at 87%. The agent calls `get_token_usage_history` and sees this same deployment has hit 80-90% at this hour on the last four Fridays. Decision: `info`. A message in the channel, no mention, no page.

**Scenario B**: a random Tuesday, 2 p.m., TPM at 84% and climbing fast over the last three minutes. The agent checks history, finds no similar pattern for this day of week or time, and the curve shows no sign of leveling off. Decision: `urgent`. Same tool, different priority, and this time someone actually gets paged.

A month-end close would not be recognized this way. Thirty days hold one or two closes at most, they fall on different days of the week, and Azure Monitor [keeps platform metrics for 93 days](https://learn.microsoft.com/azure/azure-monitor/metrics/data-platform-metrics). For monthly events, pass a calendar of known workloads along with the history, or export the metrics and keep them longer.

The difference between the two scenarios wasn't in any fixed threshold; it was in comparing the present against history, which is exactly the kind of judgment a simple `if` doesn't handle well and an agent handles reasonably well, as long as the right tools are available.

## The extra guardrails this step requires

Giving decision autonomy, even just over an alert's level, opens a new risk category the pure script didn't have: the alert with the wrong priority. A poorly calibrated agent can either over-alert (everything becomes "urgent" and the team learns to ignore it) or under-alert (a real incident gets classified as "info" because history had a coincidental false match). Three things handle most of this.

First, a rate limit on the alert itself: at most N calls to `send_priority_alert` per hour, regardless of what the agent decides, to keep a once-a-minute reassessment from turning into a flood. Keep `urgent` outside that cap or give it its own, otherwise a run of unimportant notices blocks the one that matters. Second, logging every decision with the signals used in the classification and a short justification, not just the outcome. That's what lets you, in a retro after an incident, answer "why was this classified as info" without guessing. Third, periodic human review of decisions classified as `info`: not to approve each one in real time (that would defeat the point of automating it), but to audit in batches, weekly, whether the classification pattern still makes sense.

History also creates a risk of its own. An agent that loops every Tuesday afternoon, if nobody fixes it, becomes a pattern in three weeks and starts coming out as `info`. History says something is recurring, not that it is acceptable. A deterministic ceiling such as "above 95% is never `info`" covers that case without relying on the model.

And ask the uncomfortable question before you ship this: with that history at hand, "is the current spike more than 1.2 times the maximum for this hour?" fits in an `if`. Run that rule in parallel for a few weeks. The model earns its cost if it gets right the cases the rule gets wrong, or if the explanation it writes saves the on-call time.

One difference from the risk in post 1 matters here. There, the agent reasoned over outside text like logs, which can be tampered with. Here, the input is numeric telemetry from Azure Monitor. The prompt-injection surface is tiny because there is no arbitrary third-party text entering the context. Not every agent carries the same risk profile, so the checklist should change with the workload.

## What this step buys you

This is the point where the watchdog stops being a threshold alarm and starts being an operator aid. It still cannot fix anything, and that is the right call. In the next post, I wire it to the AKS diagnoser so the alert comes with a candidate cause instead of a shrug.

That closes the gap from the opening scenario. The predictable Friday batch still gets logged, but the runaway agent is the one that wakes somebody up.

## What can go wrong

1. **Under-alerting on novel patterns.** If the model sees a superficial similarity between a current spike and historical data (e.g., "this hour of day had high usage once before"), it may classify a genuine incident as `info`. Audit `info` decisions weekly.
2. **Over-alerting during ramp-up.** When the watchdog starts with limited historical data, nearly every spike looks unprecedented. Seed the history window with at least 30 days of data before enabling `urgent` classification.
3. **Model hallucination in reasoning.** The model might fabricate a pattern match ("this is consistent with your usual Tuesday batch") when no such pattern exists. Log the history bucket it received next to its justification, so you can catch this in review.
4. **Rate limit on the watchdog itself.** If the threshold is crossed for an extended period (e.g., 30 consecutive minutes), the once-a-minute cron fires the model 30 times. Set a cooldown: after the first classification, suppress re-evaluation for at least 10 minutes unless usage gets clearly worse, for example from 80% to 95%.
5. **Slack notification fatigue.** Even with priority levels, multiple `warning` messages in quick succession can train the team to ignore the channel. Aggregate: one message per incident window, updated in place if the classification changes. Updating needs a Slack app with `chat.update`; an incoming webhook can only post new messages.

## Estimated operational cost

The LLM reasoning call only fires when the threshold is crossed, which should be rare. The full history has up to 168 buckets, close to 10 KB of JSON or a few thousand tokens, and it goes into the second call. At $0.75 per million input tokens and $4.50 per million output tokens (`gpt-5.4-mini`, Global Standard, December 2026), a run with 8K input and 500 output tokens costs just under a cent. Returning only the bucket for the current hour and its neighbors cuts most of that.

The dominant cost is the Azure Container Apps Job. At 0.25 vCPU, 0.5 GiB, and 15 seconds per execution, 43,200 executions a month come to about $5 at list price, and they fit in the monthly free grant if nothing else in the subscription uses it. Measure your own execution time, since image pull and Python startup weigh more than the query.

## Series navigation

1. [MCP and agents 101 for infra engineers](/2026/07/01/mcp-and-agents-101-for-infra-engineers/)
2. [Building a deterministic 429 watchdog](/2026/07/08/deterministic-429-watchdog-azure-openai/)
3. **From script to agent: giving the watchdog decision autonomy** ← you are here
4. [Multi-agent orchestration: correlating AKS and Azure OpenAI](/2026/07/21/multi-agent-orchestration-aks-openai-correlation/)
5. [Agent governance on Microsoft Foundry](/2026/07/28/agent-governance-microsoft-foundry/)

## Further reading

- [Monitoring data reference for Azure OpenAI in Microsoft Foundry](https://learn.microsoft.com/en-us/azure/foundry/openai/monitor-openai-reference)
- [Jobs in Azure Container Apps](https://learn.microsoft.com/en-us/azure/container-apps/jobs)
- [Overview of Azure Monitor alerts](https://learn.microsoft.com/en-us/azure/azure-monitor/alerts/alerts-overview)
- [What is Azure role-based access control (Azure RBAC)?](https://learn.microsoft.com/en-us/azure/role-based-access-control/overview)

*Companion repository: [agentic-infra-handbook](https://github.com/ricmmartins/agentic-infra-handbook)*

*Leia este post em [Português](https://ricardomartins.com.br/watchdog-agente-autonomia-decisao-guardrails/).*
