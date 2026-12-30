---
slug: "mcp-and-agents-101-for-infra-engineers"
aliases:
  - "/2026/07/01/mcp-and-agents-101-for-infra-engineers/"
translationKey: "mcp-e-agentes-101-para-engenheiros-de-infra"
title: "MCP and AI Agents 101 for Infrastructure Engineers"
description: "What MCP is, how AI agents work, and what changes operationally, explained for infra/SRE engineers with a real AKS example."
date: 2026-07-01T10:00:00-04:00
lastmod: 2026-12-30T17:00:00-05:00
categories:
  - AI
  - Azure
tags:
  - mcp
  - ai-agents
  - azure
  - aks
  - infrastructure
  - tool-calling
series:
  - "MCP Agents and Infrastructure"
---
# Chapter 1: MCP and AI Agents 101

At some point in the last few months, someone on your team probably showed up talking about an "AI agent" or an "MCP server" and asked for cluster access, a deployment, or an explanation for the CISO. I wish I'd had a clean mental model before I touched any of this. That's what this post is: no hype, and the official AKS MCP server as the example so this does not stay in slideware.

**tl;dr**
- An agent is a model plus tools, execution logic, and memory.
- MCP standardizes how hosts connect models to tools and data.
- The operational risk is not the protocol. It is the credentials and permissions behind the server.

## What an agent actually is

In practice, an agent is the combination of four things: a model that decides what to do next, a set of tools it can invoke, an execution loop that orchestrates the back-and-forth between the two, and some kind of memory that holds state through the process.

The difference between an agent and a traditional automation script is where the decision lives. In a script, you wrote the flow: "if X, do Y." In an agent, you describe the goal and the available tools, and the model decides the sequence of calls in real time, based on what each tool returns. The loop is usually this:

<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 720 220" style="width:100%;height:auto" role="img" aria-label="Agent execution loop: prompt enters, model decides, requests tool call, host executes, result goes back to model">
<defs>
<marker id="arr" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
<path d="M 0 0 L 10 5 L 0 10 z" fill="#555"/>
</marker>
</defs>
<g font-family="Segoe UI, Arial, sans-serif">
<rect x="20" y="45" width="135" height="44" rx="7" fill="#dae8fc" stroke="#6c8ebf" stroke-width="2"/>
<text x="87" y="64" text-anchor="middle" font-size="10" fill="#1a3a5c">User Prompt +</text>
<text x="87" y="78" text-anchor="middle" font-size="10" fill="#1a3a5c">Available Tools</text>
<line x1="155" y1="67" x2="195" y2="67" stroke="#555" stroke-width="2" marker-end="url(#arr)"/>
<rect x="200" y="45" width="120" height="44" rx="7" fill="#e1d5e7" stroke="#9673a6" stroke-width="2"/>
<text x="260" y="71" text-anchor="middle" font-size="11" font-weight="bold" fill="#4a235a">Model Decides</text>
<line x1="320" y1="67" x2="365" y2="67" stroke="#555" stroke-width="2" marker-end="url(#arr)"/>
<text x="342" y="59" font-size="9" fill="#555">tool call</text>
<rect x="370" y="45" width="130" height="44" rx="7" fill="#fff2cc" stroke="#d6b656" stroke-width="2"/>
<text x="435" y="64" text-anchor="middle" font-size="10" fill="#7c6200">Requests</text>
<text x="435" y="78" text-anchor="middle" font-size="10" fill="#7c6200">Tool Call</text>
<line x1="500" y1="67" x2="540" y2="67" stroke="#555" stroke-width="2" marker-end="url(#arr)"/>
<rect x="545" y="45" width="135" height="44" rx="7" fill="#d5e8d4" stroke="#82b366" stroke-width="2"/>
<text x="612" y="64" text-anchor="middle" font-size="10" fill="#1b5e20">Host Executes</text>
<text x="612" y="78" text-anchor="middle" font-size="10" fill="#1b5e20">the Tool</text>
<path d="M 612 89 L 612 120 C 612 135, 600 140, 580 140 L 280 140 C 265 140, 260 135, 260 125 L 260 95" stroke="#555" stroke-width="2" fill="none" marker-end="url(#arr)"/>
<text x="430" y="155" text-anchor="middle" font-size="10" fill="#555">result goes back</text>
<line x1="260" y1="89" x2="260" y2="170" stroke="#9673a6" stroke-width="2" stroke-dasharray="5,3" marker-end="url(#arr)"/>
<text x="275" y="130" font-size="9" fill="#9673a6">done</text>
<rect x="195" y="177" width="130" height="36" rx="7" fill="#f8cecc" stroke="#b85450" stroke-width="1.5"/>
<text x="260" y="193" text-anchor="middle" font-size="10" fill="#7a2020">Final Response</text>
<text x="260" y="206" text-anchor="middle" font-size="9" fill="#7a2020">or iteration limit</text>
</g>
</svg>

Think of it as a runbook executed by an LLM instead of a human staring at Confluence. That is useful because you do not need a bespoke script for every scenario. It is also the risk. The path is shaped at runtime, and it will not be perfectly predictable.

## Tool calling: the mechanism behind everything

When you give a model the definition of a tool (name, description, parameter schema), it doesn't execute anything. It emits a data structure saying "I'd like to call `get_pod_logs` with `namespace=prod, pod=checkout-7f9c`." Whoever actually executes that is your code (the "host"), which takes that JSON, runs the real function, and hands the result back to the model to keep reasoning. The model never touches anything directly. It only suggests calls.

That detail sounds minor, but it's why a tool's **description** matters as much as the code behind it. A scenario that is easy to reproduce: you stand up an agent with a logs tool whose description doesn't mention a line limit or pagination. In production, a crash-looping pod generates 40,000 lines. The model calls the tool, gets back a payload too large to reason about properly, tries again with a different time window, then switches pods, then goes back to the first one. Every result stays in the history and is sent again on the next call. At 50,000 tokens per result, ten rounds add up to 2.75 million input tokens, about $7 on `gpt-5.4` at list price without caching, and nobody is any closer to understanding why the pod crashed. The defect is in the tool: it does not state the limit in its description and does not enforce one in code. The second part matters more, because the model can ignore a description but cannot get past a cap applied by the server.

## And this is where MCP comes in

MCP (Model Context Protocol) is an open protocol, created by Anthropic in November 2024 and donated in December 2025 to the Agentic AI Foundation, under the Linux Foundation umbrella, meaning it's now a neutral-governance standard, not a proprietary feature of a single vendor. It standardizes **how** an LLM-powered application connects to external data sources and tools, using JSON-RPC 2.0 under the hood.

The analogy that lands best for infra folks is LSP (the Language Server Protocol). Before LSP, every code editor needed its own integration for every language. LSP solved that by creating a common protocol: any editor that speaks LSP talks to any language server that speaks LSP. MCP does the same for agents: before it, every AI application that wanted to integrate with GitHub, a database, or Azure needed a proprietary integration. With MCP, you write **one** server, and any compatible host, including Claude, Copilot, Cursor, and VS Code, can talk to it without custom code.

The architecture has three pieces:

<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 700 400" style="width:100%;height:auto" role="img" aria-label="MCP Architecture: Host with multiple MCP Clients, each connected 1:1 to a different MCP Server">
<defs>
<marker id="arr2" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
<path d="M 0 0 L 10 5 L 0 10 z" fill="#555"/>
</marker>
</defs>
<g font-family="Segoe UI, Arial, sans-serif">
<rect x="30" y="15" width="640" height="105" rx="10" fill="#dae8fc" stroke="#6c8ebf" stroke-width="2"/>
<text x="350" y="38" text-anchor="middle" font-size="13" font-weight="bold" fill="#1a3a5c">HOST (Claude, Copilot, Cursor, your agent)</text>
<rect x="60" y="52" width="170" height="42" rx="6" fill="#ffffff" stroke="#6c8ebf" stroke-width="1.5" stroke-dasharray="4,3"/>
<text x="145" y="77" text-anchor="middle" font-size="11" fill="#1a3a5c">MCP Client 1</text>
<rect x="265" y="52" width="170" height="42" rx="6" fill="#ffffff" stroke="#6c8ebf" stroke-width="1.5" stroke-dasharray="4,3"/>
<text x="350" y="77" text-anchor="middle" font-size="11" fill="#1a3a5c">MCP Client 2</text>
<rect x="470" y="52" width="170" height="42" rx="6" fill="#ffffff" stroke="#6c8ebf" stroke-width="1.5" stroke-dasharray="4,3"/>
<text x="555" y="77" text-anchor="middle" font-size="11" fill="#1a3a5c">MCP Client 3</text>
<line x1="145" y1="125" x2="145" y2="188" stroke="#555" stroke-width="1.5" marker-end="url(#arr2)"/>
<line x1="350" y1="125" x2="350" y2="188" stroke="#555" stroke-width="1.5" marker-end="url(#arr2)"/>
<line x1="555" y1="125" x2="555" y2="188" stroke="#555" stroke-width="1.5" marker-end="url(#arr2)"/>
<text x="350" y="160" text-anchor="middle" font-size="10" fill="#555">JSON-RPC 2.0 via stdio / Streamable HTTP</text>
<rect x="60" y="195" width="170" height="75" rx="8" fill="#d5e8d4" stroke="#82b366" stroke-width="2"/>
<text x="145" y="220" text-anchor="middle" font-size="12" font-weight="bold" fill="#1b5e20">GitHub MCP</text>
<text x="145" y="250" text-anchor="middle" font-size="9" fill="#1b5e20">tools · resources · prompts</text>
<rect x="265" y="195" width="170" height="75" rx="8" fill="#d5e8d4" stroke="#82b366" stroke-width="2"/>
<text x="350" y="220" text-anchor="middle" font-size="12" font-weight="bold" fill="#1b5e20">AKS-MCP</text>
<text x="350" y="250" text-anchor="middle" font-size="9" fill="#1b5e20">tools · resources · prompts</text>
<rect x="470" y="195" width="170" height="75" rx="8" fill="#d5e8d4" stroke="#82b366" stroke-width="2"/>
<text x="555" y="220" text-anchor="middle" font-size="12" font-weight="bold" fill="#1b5e20">Postgres MCP</text>
<text x="555" y="250" text-anchor="middle" font-size="9" fill="#1b5e20">tools · resources · prompts</text>
<line x1="145" y1="275" x2="145" y2="328" stroke="#555" stroke-width="1.5" marker-end="url(#arr2)"/>
<line x1="350" y1="275" x2="350" y2="328" stroke="#555" stroke-width="1.5" marker-end="url(#arr2)"/>
<line x1="555" y1="275" x2="555" y2="328" stroke="#555" stroke-width="1.5" marker-end="url(#arr2)"/>
<rect x="60" y="335" width="170" height="42" rx="6" fill="#fff2cc" stroke="#d6b656" stroke-width="1.5"/>
<text x="145" y="360" text-anchor="middle" font-size="11" fill="#7c6200">GitHub REST API</text>
<rect x="265" y="335" width="170" height="42" rx="6" fill="#fff2cc" stroke="#d6b656" stroke-width="1.5"/>
<text x="350" y="360" text-anchor="middle" font-size="11" fill="#7c6200">Azure / K8s API</text>
<rect x="470" y="335" width="170" height="42" rx="6" fill="#fff2cc" stroke="#d6b656" stroke-width="1.5"/>
<text x="555" y="360" text-anchor="middle" font-size="11" fill="#7c6200">PostgreSQL</text>
<text x="350" y="395" text-anchor="middle" font-size="10" fill="#666">Each client maintains a 1:1 connection to its server</text>
</g>
</svg>

- **Host**: the application that orchestrates the loop and shows the interface to the user.
- **MCP Client**: lives inside the host, keeps a 1-to-1 connection with each server.
- **MCP Server**: the process that exposes capabilities, either local over `stdio` or remote over Streamable HTTP, usually with TLS and auth in front of it.

The [July 28, 2026 specification](https://modelcontextprotocol.io/specification/2026-07-28/changelog) made the protocol stateless. Each request carries the protocol version and the client's capabilities, and the server advertises what it supports (`tools`, `resources`, `prompts`) through `server/discover`. In earlier versions this was negotiated once per connection, with `initialize` and `notifications/initialized`. You will keep running into that handshake for a while, because clients and servers migrate at different speeds. When a new client cannot connect to an old server, check the protocol version first.

And what a server exposes are three kinds of primitives: **tools** (actions, verbs like `scale_deployment`), **resources** (data that can become context, nouns like a log or a document), and **prompts** (reusable templates the server suggests the model use for a specific task).

## A concrete example: an SRE agent talking to AKS via MCP

To leave theory behind: Microsoft itself maintains an open-source MCP server for AKS, `aks-mcp`, in the Azure GitHub organization. It exposes components you toggle individually. In v0.0.24 there are seven: `aks`, `kubernetes`, `monitor`, `advisor`, `detectors`, `fleet`, and `gadget`. You spin it up like this:

```bash
./aks-mcp --transport stdio \
  --access-level readonly \
  --enabled-components monitor,detectors,kubernetes \
  --default-aks-resource-id "$AKS_RESOURCE_ID"
```

The `monitor` and `detectors` components query Azure, so they need the cluster's resource ID. The `kubernetes` component uses the current context in your kubeconfig, which may point at a different cluster. Check both before you trust the diagnosis.

> **The version matters here.** [v0.0.24](https://github.com/Azure/aks-mcp) rewrote the contract. The old components `az_cli`, `kubectl`, `helm`, `network`, `compute`, `cilium`, and `hubble` are rejected at startup, and `stdio` is the only transport left. Tutorials that mention `call_az` and `call_kubectl` describe earlier versions. Pin the version you validated.

From there, any MCP-compatible host, including the official AKS extension for VS Code, Claude, Copilot Chat, and Cursor, sees those capabilities as tools available to the model.

Scenario: 3 a.m., a crash-looping pod alert in production. Instead of opening five tabs (Azure Monitor, a terminal with `kubectl`, Resource Health, and Advisor), you ask the agent "why did the checkout pod crash again?" The model, seeing the available tools, decides the sequence on its own: it uses the `kubernetes` tools to read the pod's events and logs, the `detectors` tools to see if AKS has already flagged a known issue in the cluster, and the `monitor` tools to pull node metrics. You never wrote that script. It emerged from the combination of the question and the tools available at the time.

The detail that matters most on the operations side is `--access-level readonly`. It is the default, and it is worth spelling out so nobody changes it without noticing. With `readwrite` or `admin`, this same agent could decide to "fix" the problem by changing the deployment on its own.

The flag limits the tools the server offers, not what the credential can do. If the kubeconfig belongs to a cluster-admin, the MCP process is your only protection. Give it an identity with read-only RBAC, and writes fail even if someone flips the flag. Reading has its own risk: logs and environment variables can hold secrets, and whatever the tool reads goes to the model.

## Building an agent from scratch

Set framework choices aside for a minute. The architecture is basically the same whether you use LangChain, an agent SDK, or raw API calls.

It starts with model choice, a trade-off between cost, latency, and reasoning quality. That matters more here than in a simple chatbot, because an agent makes multiple calls per task, not one. On top of that comes the system prompt, which defines the role, the limits of what the agent can do, and the expected response format. It's the onboarding document for your non-deterministic "employee."

The part that most decides whether the agent works well or poorly, though, is the tool definitions. Each tool's description is literally the instruction manual the model reads to decide whether and how to use it, as we saw in the giant-log example above. "Update resource" leads to misuse; "scale a Kubernetes deployment to N replicas, requires namespace and deployment name, do not use on StatefulSets" leads to correct use.

```python
# pip install "mcp>=2,<3" kubernetes
from kubernetes import client, config
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

mcp = MCPServer("k8s-ops")
MAX_REPLICAS = 20  # enforced by the server, not by the description


@mcp.tool()
def scale_deployment(
    namespace: str, deployment: str, replicas: int, dry_run: bool = True
) -> str:
    """Scales a Kubernetes Deployment to the given number of replicas.
    Do not use on StatefulSets. Requires the exact namespace and name.
    With dry_run=true the API server validates the change without applying it."""
    if not 1 <= replicas <= MAX_REPLICAS:
        raise ToolError(f"replicas must be between 1 and {MAX_REPLICAS}")
    config.load_config()  # local kubeconfig or the pod's service account
    client.AppsV1Api().patch_namespaced_deployment_scale(
        name=deployment,
        namespace=namespace,
        body={"spec": {"replicas": replicas}},
        dry_run="All" if dry_run else None,
        _request_timeout=10,
    )
    action = "validated" if dry_run else "requested"  # accepted by the API, not converged yet
    return f"{action}: {deployment} in {namespace} with {replicas} replicas"


if __name__ == "__main__":
    mcp.run(transport="stdio")
```

That's the pattern from the official Python SDK in version 2.x (`mcp.server.MCPServer`). In 1.x the same class was called `FastMCP` and lived in `mcp.server.fastmcp`, an import that fails if you install the current version. The decorator pulls the function's name, type hints, and docstring automatically to generate the JSON schema the model reads, which is why the docstring isn't a comment but the interface. You register the function, pick a transport (`stdio` for local use, `streamable-http` for remote, multi-user use, with OAuth if exposed externally), and any compatible host automatically sees that capability.

Look at what the return value claims. The Kubernetes API accepts the change and answers before the new pods exist. If the tool returned "scaled successfully," the model would move on with a rollout that may be stuck waiting for a node. The text says "requested," and confirming the result is the job of a read tool.

`ToolError` is deliberate too. In SDK 2.x, the text of an ordinary exception stays in the server log and the model only gets "Error executing tool". With `ToolError`, it reads the reason and can fix the argument.

On top of all that sits the execution loop itself: the orchestrator that sends the prompt and tools to the model, receives the intent to call something, executes it for real, returns the result, and repeats, always with an iteration limit, because without one a confused agent can loop calling the same tool over and over and every call is a billed API request. And finally, memory: how much of the conversation fits in the context window, whether you need to fetch outside information (RAG), whether you need to persist state across sessions.

## Building an MCP server

Building a server is simpler than it sounds, and in practice you'll rarely start from zero. Today there are [official SDKs](https://modelcontextprotocol.io/docs/sdk) in Python, TypeScript, C#, Go, Rust, Ruby, Swift, Java, PHP, and Kotlin, and a large ecosystem of public servers: databases, GitHub, Slack, and in your specific case, Azure, with `aks-mcp` and the Azure MCP Server. Before writing a single line of code, it's worth checking whether what you need already exists. Check who maintains it too: a third-party MCP server runs with whatever credential you give it.

When it's genuinely worth building one yourself, the work is repeating the pattern above for each operation and enforcing the limits in code. This is the logs tool from the earlier scenario, now with a cap. It goes in the same file, before `mcp.run`:

```python
@mcp.tool()
def get_pod_logs(
    namespace: str, pod: str, tail_lines: int = 200, previous: bool = False
) -> str:
    """Returns the last log lines of a pod, at most 500 lines or 64 KB.
    Set previous=true to read the container that crashed before the last restart.
    To see older lines, narrow the search with another tool. Do not repeat this call
    with the same arguments."""
    config.load_config()
    return client.CoreV1Api().read_namespaced_pod_log(
        name=pod,
        namespace=namespace,
        tail_lines=max(1, min(tail_lines, 500)),  # the model can ask for 40,000; it gets 500
        limit_bytes=65536,  # log lines have no fixed size
        previous=previous,
        _request_timeout=10,
    )
```

`previous` is there because of the crash loop: without it, you read the logs of the container that just started, not the one that died.

If you want to test this tonight without standing up a host at all, the fastest path is the MCP Inspector: `npx @modelcontextprotocol/inspector` points at any server, yours or a ready-made one like `aks-mcp`, and lets you browse its tools, call each one manually, and watch the raw JSON-RPC go back and forth. It's the most direct way to understand the protocol before you put a model in the loop.

## Agent teams (multi-agent systems)

A single agent starts to break down when the task is too big for one context window, or when it would benefit from specialization. Back to the crash-loop scenario: instead of one agent with access to everything, you can have an orchestrator that delegates to specialized sub-agents: one calling `aks-mcp` for cluster diagnosis, another checking Azure DevOps deployment history to see if a recent change lines up with the incident, a third just writing up the incident summary in the format your team uses. The orchestrator pulls the results together at the end.

The most honest analogy for your day job is microservices vs. monolith. Splitting into sub-agents gives you context isolation and a smaller blast radius per component, but it adds latency, cost (more API calls per task), and coordination complexity. Debugging "why did the agent team reach this conclusion" is harder than debugging a single agent, for the same reason debugging a chain of microservices is harder than debugging a monolith. The complexity is only worth it when the task genuinely benefits from parallelism or specialization that a single system prompt can't cover well; otherwise, it's overhead.

One side note: there's also A2A (the Agent-to-Agent Protocol), which solves a different problem from MCP: communication between agents, not between agent and tool. MCP gives an agent hands; A2A lets agents talk to each other without a central orchestrator. For the orchestrator-worker pattern described above, you don't even need it. An orchestrator calling sub-agents as functions already solves it. A2A comes into play when the agents belong to different systems or teams and need to negotiate without a shared hierarchy.

## What this changes operationally

The `aks-mcp` example already hinted at what changes on your side: an MCP server frequently carries real credentials, such as kubeconfig, API keys, and database tokens, and deserves exactly the same rigor as any other service with privileged access: secrets in a vault, rotation, minimum necessary scope per tool. The `--access-level readonly` and `--enabled-components` flags on the server, together with a read-only identity, are the literal application of that principle: you don't give the agent more capability than the task requires, the same way you wouldn't give a service principal more than it needs.

There's also an attack vector that doesn't exist in traditional automation: if a tool returns outside content, such as a log, an email, or the body of a web page, that content can contain instructions the model tries to follow as if they came from the user. Treat all external data as untrusted, the same way you'd treat user input in a web application. And any tool with the power to destroy something, like `delete_resource`, `scale_to_zero`, or restarting a node, shouldn't be autonomous; think of it as an approval gate in a pipeline, not a button the agent presses on its own.

Finally, cost is an operational metric, not just a financial one. Every loop iteration is a model call, and a model call is tokens, and tokens are money; without an iteration limit and a cost alert, the giant-log scenario described above stops being an exception and becomes routine. And none of this is debuggable unless you log every tool call with the same rigor you'd log any API call: who asked, what the model decided, what actually ran, what came back.

## Wrapping up

MCP standardizes how agents connect to tools and data: LSP for the agent world, now under neutral governance in the Linux Foundation ecosystem. An agent is model, tools, execution loop, and guardrails. Nothing mystical. Just architecture with a non-deterministic component in the middle. Agent teams are the same story at a larger scale: specialization buys you focus, but it also buys you latency, cost, and debugging pain. And as `aks-mcp` shows, this is not lab-demo material anymore. It is official tooling pointed at production clusters, which means it deserves the same least-privilege rules, observability, cost controls, and approval gates you would demand from any other privileged service.

If you're into applied infrastructure content like this, I keep writing about Azure, AKS, and SRE at [rmmartins.com](https://rmmartins.com), and you'll find more hands-on Kubernetes material at [k8shackathon.com](https://k8shackathon.com) and [fromservertocluster.com](https://fromservertocluster.com).

If that teammate asks for cluster access or the CISO asks what this thing actually is, the short answer is now clear: MCP is the protocol, the host enforces the guardrails, and `--access-level readonly` is not optional.

## Further reading

- [What is MCP?](https://modelcontextprotocol.io/docs/getting-started/intro)
- [What is Azure Kubernetes Service (AKS)?](https://learn.microsoft.com/en-us/azure/aks/what-is-aks)
- [How MCP works: the protocol connecting agents to the world](/2026/07/29/how-mcp-works-the-protocol-connecting-agents-to-the-world/)
- [Companion repository: agentic-infra-handbook](https://github.com/ricmmartins/agentic-infra-handbook)
- *Leia este post em [Português](https://ricardomartins.com.br/mcp-e-agentes-101-para-engenheiros-de-infra/).*
