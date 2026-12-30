---
slug: "incident-05-llm-p99-latency"
translationKey: "incidente-05-latencia-p99-llm"
title: "Lab: the average looks great and users are complaining"
description: "Free AI infrastructure lab: find out what causes high P99 latency on an LLM server and fix the scheduler. All you need is Python."
date: 2027-01-25T08:00:00-05:00
categories:
  - AI
tags:
  - ai
  - infrastructure
  - gpu
  - llm
  - vllm
  - lab
  - troubleshooting
---

This is incident 5, the last one in the series. You get a slow server, investigate it, and fix it. A script checks the result.

All you need is Python 3. The inference engine is simulated, with made-up timings. The mechanism is the same as in real engines: prompts and answers share the GPU's steps.

**Time:** 30 to 40 minutes. **Level:** you can read and change a short Python function.

## The ticket

> **From:** Support
> **Priority:** high
>
> Several users say the chat freezes in the middle of an answer and sometimes takes long to start. The dashboard shows an average of 157 ms to the first token, all green. Who is right?

## Set up the environment

```bash
mkdir incident-05 && cd incident-05
for f in engine.py scheduler.py check.py; do
  curl -fsSLO https://rmmartins.com/labs/incident-05/$f
done
python3 scheduler.py
```

| File | What it is |
|---|---|
| `scheduler.py` | Decides the work in each step. The only file you change |
| `engine.py` | The simulated engine and the traffic of 1,200 requests |
| `check.py` | Checks your fix |

The summary shows both sides of the story:

```
                                       mean     P50     P99
 time to first token (ms)               157      92    1943
 longest pause in answer (ms)           190     106    1938
```

Half the users wait up to 92 ms. One in a hundred waits almost 2 seconds or more.

## Your mission

Reach these numbers without refusing any request:

- P99 longest pause in an answer within 150 ms;
- P99 time to first token within 1,000 ms;
- no long prompt waits more than 6 seconds.

When you think it's fixed:

```bash
python3 check.py
```

## Hints

Try first. They go from the lightest to the most direct.

<details><summary>Hint 1: who is in the traffic</summary>

Open `engine.py` and look at `create_requests`. Almost every prompt has up to 800 tokens. A few are very different. How long does a step with one of them take?

</details>

<details><summary>Hint 2: the step is shared</summary>

A request that is generating only gets its next token when the step ends. A prompt doesn't have to be processed whole in a single step.

</details>

<details><summary>Hint 3: the pauses are gone, but the start is still slow</summary>

If the long prompt uses the whole budget of each step, whoever arrives later waits for it to finish. Can both move forward in the same step?

</details>

## Solution

<details><summary>Open the full solution</summary>

**1. Find what the slow cases have in common**

One in every 150 requests carries a 16,000-token prompt. In the simulated engine, each prompt token costs 0.12 ms. A step with that prompt takes close to 2 seconds, and everyone in the step waits with it.

It's only 8 requests in 1,200, but each one stalls the answers of several others.

**2. Split the prompt into chunks**

Give each step a budget of 512 prompt tokens. Whatever doesn't fit goes to the next step:

```
budget = 512
for each request, oldest first:
    process whatever fits in the budget
```

The P99 pause drops from 1,938 to 81 ms. Time to first token gets worse: 2,382 ms. The long prompt now takes the whole budget for more than 30 steps, and the short ones wait behind it.

**3. Cap how much one request uses per step**

With at most 256 tokens per request, there is always room for another one to move forward:

```python
def build_step(queue, active):
    budget = 512
    per_request = 256

    pending = [r for r in active if r.prompt_left]
    slots = MAX_ACTIVE - len(active)
    work = []
    for req in pending + list(queue[:slots]):
        if budget == 0:
            break
        tokens = min(req.prompt_left, per_request, budget)
        work.append((req, tokens))
        budget -= tokens
    return work
```

**4. Check it**

```bash
python3 check.py
```

The P99 pause stays at 81 ms and the P99 time to first token lands at 816 ms. The cost shows up in the long prompts: their worst case goes from 2 to 3.9 seconds. Someone pays the bill, and here it's whoever sent 16,000 tokens.

Serving the prompts with the fewest tokens left first also works. In that case, make sure a long prompt can't wait forever.

</details>

## What to take to work

**The average hid the problem.** Track P50 and P99 separately, and measure two things: time to first token (TTFT) and inter-token latency (ITL). A freeze in the middle of an answer doesn't show up in TTFT.

**Look for what the slow ones have in common.** Break latency down by prompt size before you think about more GPUs. A second GPU would dilute the problem, and the long prompt would still stall whoever shared a step with it.

**In vLLM, this is configuration.** [Chunked prefill is on by default](https://docs.vllm.ai/en/v0.11.0/configuration/optimization.html) in current versions. `--max-num-batched-tokens` is the step budget: smaller values shorten the pauses, and larger ones speed up the first token. `--long-prefill-token-threshold` limits how much a long prompt uses per step and is [off by default](https://github.com/vllm-project/vllm/blob/v0.36.0/vllm/config/scheduler.py).

The values 512 and 256 suit this simulated engine. On your server, measure with your own traffic.

To clean up, delete the `incident-05` folder.

## The full series

1. [GPU pod stuck in Pending](/incident-01-gpu-pod-pending/)
2. [Azure OpenAI 429](/incident-02-azure-openai-429/)
3. [Broken GPU driver](/incident-03-broken-gpu-driver/)
4. [CUDA out of memory](/incident-04-cuda-out-of-memory/)
5. P99 latency, this one

*The scenario is fictional, but the type of problem is real.*
