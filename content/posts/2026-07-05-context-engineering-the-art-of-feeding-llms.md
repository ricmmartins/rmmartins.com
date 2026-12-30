---
slug: "context-engineering-the-art-of-feeding-llms"
aliases:
  - "/2026/07/05/context-engineering-the-art-of-feeding-llms/"
translationKey: "context-engineering-a-arte-de-alimentar-llms"
title: "Context engineering: the art of feeding LLMs"
description: "Most of an LLM application's quality comes from how you assemble the input. Here's how to design context, prompts, tools, and token budgets like an infrastructure engineer."
date: 2026-07-05T10:00:00-04:00
lastmod: 2026-12-30T17:00:00-05:00
categories:
  - AI
  - Azure
tags:
  - ai
  - context-engineering
  - prompt-engineering
  - azure-openai
  - llm
  - infrastructure
---

You build a RAG pipeline, connect it to Azure OpenAI, and the answers come back... meh. Generic. Sometimes it ignores the context you sent. Sometimes it makes things up. The model may be excellent, but the way you assemble the input weighs heavily on the result.

Context engineering is the discipline of assembling that input so the model gives you what you actually need. It is not just "prompt engineering" with a fresher label. It is engineering: structure, constraints, and trade-offs.

**tl;dr**
- Context engineering is the work of deciding what the model sees, in what format, and within what token budget.
- Good results usually come from better structure, better examples, and tighter tool definitions, not from bigger prompts.
- Treat tokens like capacity: limited, billable, and worth budgeting.

## The map for infra engineers

| Concept | What it does | Infra equivalent |
|---|---|---|
| **System prompt** | Persistent instructions for the model | Service configuration file |
| **User message** | User input | The HTTP request |
| **Context window** | Total space available for input + output | Process RAM |
| **Few-shot examples** | Examples of the desired format | Response templates |
| **Tool definitions** | Functions the model can call | API contracts/OpenAPI specs |
| **Retrieval context** | Docs fetched through RAG | Database data in the response |
| **Token budget** | How much space each part uses | Capacity planning |

## The anatomy of an LLM request

Every request to a chat LLM is an array of messages. Each message has a role and content. The order matters.

```json
{
  "messages": [
    {"role": "system", "content": "...system instructions..."},
    {"role": "user", "content": "first user message"},
    {"role": "assistant", "content": "previous model response"},
    {"role": "user", "content": "second user message"},
    {"role": "user", "content": "...with injected RAG context..."}
  ],
  "max_completion_tokens": 2000
}
```

If your older example had `max_tokens` and `temperature`, be careful when you migrate. Azure OpenAI reasoning models, such as the GPT-5 family, accept neither of them on Chat Completions. The limit becomes `max_completion_tokens`, and it also counts reasoning tokens, which you pay for and never see. With a tight limit, the model can spend all of it thinking and return an empty answer with `finish_reason: "length"`.

Think of this like building the body of a POST request. The payload structure determines what the service returns.

## Token budget: capacity planning for context

The context window is finite. GPT-4o has 128K tokens. `gpt-5.4-mini` has 400K, split into up to 272K of input and 128K of output, and `gpt-5.4` goes past 1 million (check the [reasoning models documentation](https://learn.microsoft.com/azure/foundry/openai/how-to/reasoning) for current limits). That does not mean you should use all of them. Input tokens cost money and increase latency, because the model processes the whole prompt before it generates the first token.

A split to start from, with a 128K window:

```text
Context Window (128K tokens)
├── System prompt:    500-2000 tokens
├── History:          variable
├── RAG docs:         2K-10K tokens
└── Output reserved:  2K-4K tokens
```

In practice, plenty of serious applications run well below the ceiling. Filling the window gets expensive, and quality does not improve proportionally: an important detail buried in a lot of irrelevant text tends to weigh less in the answer. History is the slice that grows on its own, since on Chat Completions every turn resends all the previous ones. Decide early when to trim or summarize it, or the context-exceeded error will decide for you.

### Doing capacity planning

```python
import json
import tiktoken

# Approximation of what each message spends on role and delimiters
MSG_OVERHEAD = 4

def calculate_budget(system_prompt, history, rag_chunks, tools=(), max_output=2000,
                     input_limit=272_000, max_output_model=128_000):
    """Estimate context usage. The number that counts is usage in the response."""
    enc = tiktoken.get_encoding("o200k_base")

    def count(text):
        return len(enc.encode(text))

    parts = {
        "System prompt": count(system_prompt) + MSG_OVERHEAD,
        "History": sum(count(m["content"]) + MSG_OVERHEAD for m in history),
        "RAG": sum(count(c) for c in rag_chunks),
        "Tools": sum(count(json.dumps(t, ensure_ascii=False)) for t in tools),
    }
    total = sum(parts.values())

    for name, tokens in parts.items():
        print(f"{name:<14} {tokens:>8,} ({tokens/input_limit*100:.1f}%)")
    print(f"{'Input':<14} {total:>8,} / {input_limit:,}")
    print(f"{'Output':<14} {max_output:>8,} / {max_output_model:,}")

    if total > input_limit or max_output > max_output_model:
        print("OVERFLOW: reduce the context or the output")

    return total
```

For a very new model, tiktoken may not know the name yet, which is why the code asks for the encoding directly. Treat the result as an estimate and compare it with the `usage.prompt_tokens` the API returns. A big gap is almost always a tool definition or an image left out of the math.

## System prompt: the service configuration

The system prompt is the most important and most neglected part. It is where you define persona, constraints, output format, and safety rules.

### Principles of a good system prompt

**1. Be specific about the role**

```
Bad:  "You are a helpful assistant."
Good: "You are a technical assistant for infrastructure engineers
       at Acme. Answer questions about our runbooks and
       operating procedures. If the information is not in the
       provided documents, say clearly that you could not find it."
```

**2. Define explicit constraints**

```
- Answer ONLY based on the documents provided in the context.
- If you cannot find the information, reply: "I could not find that information in the available runbooks."
- Never invent procedures or commands.
- Include the source document name in the answer.
- Format: direct answer first, then the steps if applicable.
```

**3. Give examples of the desired format (few-shot)**

```
Example:
Question: "How do I restart the DNS service?"
Answer: According to runbook NET-007 (DNS Management), the procedure is:
1. Connect to server ns1.acme.corp via SSH
2. Run: sudo systemctl restart named
3. Verify: dig @localhost acme.corp

If the service does not come back up, escalate to L3 according to SOP-001.
```

**4. Handle edge cases**

```
If the user requests something involving root access or production changes:
- Confirm that they have change management approval
- Include the warning: "This procedure requires an approved change request"
```

## Few-shot examples: showing instead of explaining

Instead of describing the output format in words, show examples. The model learns patterns very well that way.

```json
{
  "messages": [
    {"role": "system", "content": "Classify support tickets into categories."},
    {"role": "user", "content": "I can't access the VPN since yesterday"},
    {"role": "assistant", "content": "{\"category\": \"network\", \"priority\": \"high\", \"component\": \"vpn\"}"},
    {"role": "user", "content": "I need more space in my home directory"},
    {"role": "assistant", "content": "{\"category\": \"storage\", \"priority\": \"low\", \"component\": \"nfs\"}"},
    {"role": "user", "content": "Jenkins is not building, permission error on the Docker socket"}
  ]
}
```

Start with two or three examples and add more only if your evaluation improves, because each one is billed on every request. Variety matters more than quantity. If every example has the same category or priority, the model tends to repeat that value. Include at least one ambiguous case, the kind you know it gets wrong.

## Retrieval context: what to send and how

When you implement RAG (as in the previous post), the retrieved chunks become part of the context. How you format those chunks matters.

### Bad format

```
Context: postgresql failover verify replication run select pg_last_wal_receive_lsn execute pg_promote on standby update dns to point to new primary verify application connections
```

### Good format

```
--- Document: DR-003 - PostgreSQL Failover (updated: 2024-11-15) ---

Prerequisites:
- Streaming replication active (check with pg_stat_replication)
- Standby lag < 1MB

Procedure:
1. Verify that the primary is truly unavailable (not just a network issue)
2. On the standby: SELECT pg_promote();
3. Update DNS: db-primary.acme.corp → IP of the new primary
4. Verify connections: SELECT count(*) FROM pg_stat_activity;

Rollback: if the original primary comes back, it rejoins as a standby via pg_rewind.
---
```

Clear structure, metadata (doc name, date), and formatting the model can parse. The model understands the context better when it is well organized. The document name and date also let you ask for the source in the answer and find out which chunk caused an error.

One caution: a delimiter helps with separation, but it is not a security boundary. If a retrieved document carries an instruction written by an attacker, the model may follow it. Permission to execute an action has to be checked in code, outside the prompt.

## Tool definitions: giving the model hands

Function calling (or tool use) lets the model "call functions" instead of only generating text. You define the available tools, and the model decides when and how to use them.

```json
{
  "tools": [
    {
      "type": "function",
      "function": {
        "name": "get_server_status",
        "description": "Returns the current status of a server by hostname",
        "parameters": {
          "type": "object",
          "properties": {
            "hostname": {"type": "string", "description": "Server name (for example: web-prod-01)"}
          },
          "required": ["hostname"]
        }
      }
    },
    {
      "type": "function",
      "function": {
        "name": "create_incident",
        "description": "Creates an incident in PagerDuty",
        "parameters": {
          "type": "object",
          "properties": {
            "severity": {"type": "string", "enum": ["P1", "P2", "P3", "P4"]},
            "title": {"type": "string"},
            "service": {"type": "string"}
          },
          "required": ["severity", "title", "service"]
        }
      }
    }
  ]
}
```

Each tool definition consumes tokens from the context window. The two above add up to about 140 tokens as JSON. With 20 tools and more careful descriptions, that is a few thousand tokens on every request, just for definitions. That is capacity planning: the more tools you give the model, the less space remains for context and output. The other cost is choice: tools with similar descriptions make the model call the wrong one, and that happens long before the window fills up.

## Advanced techniques

### Explicit decomposition

For problems that need reasoning, ask for a stepwise analysis or a structured diagnosis instead of a one-shot answer. That usually improves consistency and gives you something to audit, especially in troubleshooting flows. With reasoning models, which already work through steps internally, ask for the evidence and the conclusion you want to see, and skip "think step by step".

```
System prompt:
"When analyzing infrastructure problems, first list the possible causes,
then eliminate them one by one based on the symptoms, and only then give the recommendation."
```

### Structured output

When you need to parse the response programmatically:

```bash
curl -X POST "$AZURE_OPENAI_ENDPOINT/openai/v1/chat/completions" \
  -H "Content-Type: application/json" \
  -H "api-key: $AZURE_OPENAI_KEY" \
  -d '{
    "model": "gpt-5.4-mini",
    "messages": [
      {"role": "system", "content": "Analyze the log and classify the incident."},
      {"role": "user", "content": "Error: OOMKilled pod api-server-7f8d9 in namespace production. Memory limit 512Mi exceeded."}
    ],
    "max_completion_tokens": 2000,
    "response_format": {
      "type": "json_schema",
      "json_schema": {
        "name": "incident",
        "strict": true,
        "schema": {
          "type": "object",
          "properties": {
            "severity": {"type": "string", "enum": ["low", "medium", "high"]},
            "component": {"type": "string"},
            "root_cause": {"type": "string"},
            "action": {"type": "string"}
          },
          "required": ["severity", "component", "root_cause", "action"],
          "additionalProperties": false
        }
      }
    }
  }'
```

`model` is the name of your deployment. The response content comes in this format:

```json
{
  "severity": "high",
  "component": "api-server",
  "root_cause": "Pod exceeded the 512Mi memory limit",
  "action": "Increase the memory limit or investigate a memory leak"
}
```

With `json_schema` and `strict: true`, fields and types follow the schema. The older mode, `json_object`, only guarantees valid JSON: a field can come back under another name and your parser breaks just the same. Either way, two failures are left for you to handle: a response cut by the token limit, which arrives as incomplete JSON, and a model refusal, which comes in the `refusal` field. And a schema guarantees form, not truth. A wrong `root_cause` passes validation without complaint.

### Prompt caching

Recent models support caching of the prompt prefix. If the system prompt, tool definitions, and the start of the history stay the same across requests, the service reuses the computation it already did for those tokens. That reduces latency and cost without changing the answer.

```
Request 1: [system_prompt + tools + user_msg_1] → cache miss (process everything)
Request 2: [system_prompt + tools + user_msg_2] → prefix cache hit (process what comes after the prefix)
```

On Azure OpenAI it is on by default for supported models, but it only kicks in for prompts of at least 1,024 tokens whose first 1,024 are identical. Two practical consequences:

- A lean 600-token system prompt never gets a cache hit by itself. Tool definitions and the output schema are part of the prefix too, and they help you get past the minimum.
- A timestamp or request ID at the start of the system prompt kills the cache on every call. Fixed content goes first, variable content goes last.

To know whether it is working, look at `usage.prompt_tokens_details.cached_tokens` in the response. The in-memory cache is usually cleared after 5 to 10 minutes of inactivity, so sparse traffic gets little out of it. Before GPT-5.6, writing to the cache has no extra cost. From GPT-5.6 on, writes can be billed, and a prefix that changes all the time ends up costing more than it saves.

## Anti-patterns: what not to do

**Huge prompt with everything mixed together**
```
Bad: one 5,000-token system prompt covering every possible scenario
Good: lean system prompt (500-1000 tokens) + RAG to bring relevant context on demand
```

**Ignoring the output limit**
```
Bad: not setting max_completion_tokens (the model may generate huge responses)
Good: set it from the p95 of your real usage, with room for reasoning,
      and treat finish_reason "length" as an error
```

**Trusting that "the model will understand"**
```
Bad: "Answer well."
Good: "Answer in no more than 3 paragraphs. Include the exact command.
       Indicate the risk (low/medium/high)."
```

**Not versioning system prompts**
```
Bad: editing the prompt directly in the code
Good: versioned system prompt files, with changelog
```

## Monitoring context quality

After you put it in production, monitor:

- **Context utilization**: % of the context window used per request (if too low, you may be underusing it; if too high, you may truncate)
- **RAG retrieval score**: relevance of the retrieved chunks (sample manually on a regular basis)
- **Cache hit**: `cached_tokens` divided by `prompt_tokens` (a sudden drop means someone touched the start of the prompt)
- **Hallucination rate**: responses that contain information not present in the context
- **Token cost per query**: growth trend (conversation history keeps getting larger)

## What to take into Monday

- Context engineering is one of the biggest quality levers you have without retraining the model. Before moving to a bigger or more expensive model, optimize the input.
- System prompt is configuration, not code. Version it, test it, A/B test it. Changes to the system prompt change behavior as much as code changes do.
- Token budget is capacity planning. Treat the context window like RAM: finite, expensive, and in need of management.
- Few-shot usually beats abstract description. Showing an example removes a lot of ambiguity.
- Tools cost tokens. Every tool definition takes space. Only expose the tools that are relevant to the current context.

The natural next step is **LLM Evals**: measuring whether the model is actually responding well. Without metrics, context engineering turns into educated superstition.

## What can go wrong

1. **System prompt bloat.** As the product evolves, the system prompt accumulates instructions, constraints, and edge-case patches until it consumes a significant fraction of the context window. Regularly audit and prune system prompts; treat them with the same rigor as code.
2. **Few-shot examples that anchor the wrong pattern.** If your examples are biased toward a specific format or domain, the model may refuse to generalize beyond them. Test with adversarial inputs that differ from the examples to ensure flexibility.
3. **RAG retrieval poisoning the context.** If the retrieval step returns irrelevant or outdated chunks, the model treats them as ground truth and generates confidently wrong answers. Monitor retrieval quality separately from generation quality.
4. **Token budget underestimation.** Developers focus on prompt tokens and forget that tool definitions, conversation history, and retrieval chunks all compete for the same window. Track total context usage per request, not just the user message size.
5. **Prompt caching invalidation.** Azure OpenAI's prompt caching only works when the prefix is identical. One changed character within the first 1,024 tokens means a full miss, and a change after that loses the cache from that point on. Be deliberate about when and how often you modify the cached prefix.

## Related posts

- [How RAG works: from theory to pipeline](/2026/07/02/how-rag-works-from-theory-to-pipeline/): the retrieval side of context engineering
- [Visual glossary: your Rosetta Stone for infra and AI](/2026/07/05/visual-glossary-infra-ai-your-rosetta-stone/): terminology reference for the concepts in this post
- [MCP and agents 101 for infra engineers](/2026/07/01/mcp-and-agents-101-for-infra-engineers/): how agents use tools, which consume context window tokens

## Further reading

- [Work with chat completion models - Microsoft Foundry](https://learn.microsoft.com/en-us/azure/foundry/openai/how-to/chatgpt)
- [Prompt caching with Azure OpenAI in Microsoft Foundry Models](https://learn.microsoft.com/en-us/azure/foundry/openai/how-to/prompt-caching)
- [How RAG works: from theory to pipeline](/2026/07/02/how-rag-works-from-theory-to-pipeline/)
- *This post is also available in [Portuguese](https://ricardomartins.com.br/context-engineering-a-arte-de-alimentar-llms/).*
