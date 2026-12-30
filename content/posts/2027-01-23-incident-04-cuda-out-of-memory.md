---
slug: "incident-04-cuda-out-of-memory"
translationKey: "incidente-04-cuda-out-of-memory"
title: "Lab: the model fits on the GPU, but the server crashes"
description: "Free AI infrastructure lab: find out why an LLM server crashes with CUDA out of memory and fix it without a bigger GPU. All you need is Python."
date: 2027-01-23T08:00:00-05:00
categories:
  - AI
tags:
  - ai
  - infrastructure
  - gpu
  - cuda
  - llm
  - lab
  - troubleshooting
---

This is incident 4 of a series of five. You get a broken server, investigate it, and fix it. A script checks the result.

All you need is Python 3. The GPU is simulated: a program tracks the memory of an 8B model on a 24 GiB card and computes nothing. The memory math is the same as for a real model of that size.

**Time:** 30 minutes. **Level:** you can read and change a short Python class.

## The ticket

> **From:** Platform team
> **Priority:** high
>
> The model server starts fine and crashes every day with CUDA out of memory. We restart it and it comes back. The model takes 15 GiB and the card has 24, so there's memory to spare. Do we need a bigger GPU?

## Set up the environment

```bash
mkdir incident-04 && cd incident-04
for f in gpu.py traffic.py server.py check.py; do
  curl -fsSLO https://rmmartins.com/labs/incident-04/$f
done
python3 server.py
```

| File | What it is |
|---|---|
| `server.py` | The broken server. The only file you change |
| `gpu.py` | The simulated GPU and the KV cache |
| `traffic.py` | 160 requests: short prompts in the morning, whole documents in the afternoon |
| `check.py` | Checks your fix |

The summary shows memory climbing until the error:

```
  step    queued  running     done  memory
     0         0        0        0  16.0 GiB ################
  1000        12       10       11  18.9 GiB ###################
  2000        26       10       28  21.8 GiB ######################
  2500        34       10       36  23.3 GiB #######################

 torch.OutOfMemoryError: CUDA out of memory. Tried to allocate 167.38 MiB. ...
```

## Your mission

Serve all 160 requests, with these conditions:

- the GPU stays at 24 GiB;
- no prompt is truncated;
- nobody waits more than 9,000 steps in the queue;
- memory returns to the starting point when everything finishes.

One step is the time to generate one token for each running request. When you think it's fixed:

```bash
python3 check.py
```

## Hints

Try first. They go from the lightest to the most direct.

<details><summary>Hint 1: 10 running, and memory climbs</summary>

There are never more than 10 running requests, but memory only grows. What happens to the cache of the ones that finished?

</details>

<details><summary>Hint 2: now it crashes in the afternoon</summary>

Ten requests of 500 tokens and ten of 14,000 don't take the same memory. The server counts requests. What should it count?

</details>

<details><summary>Hint 3: I counted the prompt tokens and it still crashes</summary>

The cache grows while the answer is generated. Requests already running will take more memory than they do now.

</details>

## Solution

<details><summary>Open the full solution</summary>

**1. Release the cache of finished requests**

`finish` removes the request from the active list, but its cache stays reserved. That's a leak:

```python
    def finish(self, req):
        del self.active[req.id]
        self.caches.pop(req.id).release()
```

Run it again. The server survives the morning and crashes in the afternoon, around step 5,000.

**2. Work out what fits**

Each token takes 131,072 bytes in the KV cache, or 128 KiB. A 14,000-token request takes about 1.7 GiB. Ten of them need 17 GiB, and only 8 are left after the weights and the runtime.

Lowering the limit from 10 to 5 avoids the crash, but the queue grows too much: small requests wait for a slot that would have fit them.

**3. Admit requests by memory**

Reserve the most each request can take, prompt plus answer. Also set aside what the running requests have yet to grow:

```python
    def can_start(self, req):
        """Can the next request in the queue start now?"""
        still_to_grow = sum(
            r.prompt + r.max_output - self.caches[r.id].tokens
            for r in self.active.values())
        tokens = still_to_grow + req.prompt + req.max_output
        return tokens * BYTES_PER_TOKEN <= self.gpu.free()
```

**4. Check it**

```bash
python3 check.py
```

All 160 requests finish with a peak of 23.5 GiB. The same GPU handles it.

</details>

## What to take to work

**A model that fits doesn't mean the traffic fits.** The weights are fixed. The KV cache grows with the number of conversations and with their length.

**Look at the shape of the graph.** Memory that only climbs under steady load suggests a leak. Memory that jumps with one kind of request suggests missing admission control. Here it was both.

**Limit tokens as well as requests.** A concurrency limit treats a 300-token prompt the same as a 14,000-token one.

**A ready-made engine handles much of this.** vLLM reserves the KV cache space at startup. When that space runs out, it [preempts requests and recomputes them later](https://docs.vllm.ai/en/v0.11.0/configuration/optimization.html) instead of crashing. That avoids the outage, but it shows up as latency.

The lab simplifies a lot. A real server also has fragmentation and temporary compute memory, so leave more headroom than this one does.

To clean up, delete the `incident-04` folder.

For out of memory during training, see the [troubleshooting playbook](/troubleshooting-playbook-incidents-that-will-wake-you-at-2am/). The previous lab is the [broken GPU driver](/incident-03-broken-gpu-driver/).

*The scenario is fictional, but the type of problem is real.*
