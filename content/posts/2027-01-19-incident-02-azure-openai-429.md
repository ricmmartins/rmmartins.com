---
slug: "incident-02-azure-openai-429"
translationKey: "incidente-02-azure-openai-429"
title: "Lab: 90 asks, 600 requests, and a pile of 429s"
description: "Free AI infrastructure lab: find out why an application gets 429 errors from Azure OpenAI and fix it without more quota. All you need is Python."
date: 2027-01-19T08:00:00-05:00
categories:
  - AI
tags:
  - ai
  - infrastructure
  - azure
  - azure-openai
  - lab
  - troubleshooting
---

This is incident 2 of a series of five. You get a broken application, investigate it, and fix it. A script checks the result.

All you need is Python 3. No GPU, Docker, or cloud account. A simulated API runs on your computer and rejects requests much like an Azure OpenAI deployment does.

**Time:** 20 to 30 minutes. **Level:** you can read and change a short Python script.

## The ticket

> **From:** Product team
> **Priority:** high
>
> The chat gets slow and sometimes fails when the document summaries start. The log is full of 429s. I already asked for more quota, but it hasn't come through. Can we fix this before then?

## Set up the environment

```bash
mkdir incident-02 && cd incident-02
for f in server.py client.py app.py check.py; do
  curl -fsSLO https://rmmartins.com/labs/incident-02/$f
done
python3 app.py
```

Read the scripts before you run them. The server only listens on `127.0.0.1` and stops when the program ends.

| File | What it is |
|---|---|
| `app.py` | The broken application. The only file you change |
| `client.py` | Mimics the OpenAI SDK's automatic retries |
| `server.py` | The simulated API, limited to 300 requests per minute (RPM) |
| `check.py` | Checks your fix |

After about 30 seconds you get a summary. It starts like this:

```
 sec  accepted  429
   2         1     0
   3         5    56  ########################################################
   4         5    52  ####################################################
   5         5    94  ############################################################
```

The totals come at the end. The application had 90 things to ask and sent more than 600 requests. The numbers change a little on each run.

## Your mission

Serve all 30 chat questions and all 60 documents, with these conditions:

- the service limit stays the same;
- no document is left out;
- no chat user waits more than 5 seconds;
- the total stays within 150 requests;
- if the service goes down, each ask retries a few times and gives up.

When you think it's fixed:

```bash
python3 check.py
```

## Hints

Try first. They go from the lightest to the most direct.

<details><summary>Hint 1: 90 asks fit in 300 per minute</summary>

On average they do. But the limit doesn't wait for the minute to end before it counts. Look at how many requests arrive in second 3.

</details>

<details><summary>Hint 2: where the other 500 come from</summary>

Look for whoever repeats a failed call. There is more than one place.

</details>

<details><summary>Hint 3: I fixed the retries and the batch still fails</summary>

Sixty documents leave at the same instant and the service accepts 5 per second. Someone has to wait, and it can't be the chat.

</details>

## Solution

<details><summary>Open the full solution</summary>

**1. Count the attempts for one ask**

`client.py` makes 1 call and retries up to 2 times. That's 3 requests. The `call` function in `app.py` repeats that 5 times. One ask can turn into 15 requests.

Rejected requests count against the limit too. The harder the application pushes, the less room is left.

**2. Let only one layer retry**

The client already waits for the time the server gives in `retry-after-ms`. Keep it and drop the application's loop:

```python
def create_client(base_url):
    return Client(base_url, max_retries=5)


def call(client, text, source, ident):
    """Return True if a response came back."""
    try:
        client.ask(text, source=source, ident=ident)
        return True
    except RateLimitError:
        return False
```

Run the checker. The total drops to about 330, but the batch still loses documents.

**3. Pace the batch**

The service accepts 5 requests per second and the chat uses 1. That leaves 4 for the batch at most. With one every 0.4 seconds, it uses 2.5 and leaves some slack:

```python
def run_batch(client, results):
    """Summarize every document."""
    threads = []
    for n in range(DOCUMENTS):
        t = threading.Thread(target=lambda n=n: results.__setitem__(
            n, call(client, f"Summarize document {n}", "batch", n)))
        t.start()
        threads.append(t)
        time.sleep(0.4)
    for t in threads:
        t.join()
```

**4. Check it**

```bash
python3 check.py
```

The total lands near 112. You still see a few 429s between seconds 14 and 20, because the simulated API lowers the limit on purpose there. The retries absorb it and everyone gets an answer.

</details>

## What to take to work

**The per-minute limit is enforced in smaller windows.** Microsoft says Azure OpenAI evaluates requests over [1 or 10 seconds, typically](https://learn.microsoft.com/azure/foundry/openai/how-to/quota). A burst can get 429s even when the minute's average is within the limit.

**Pick one layer to retry.** The OpenAI SDK for Python already retries 2 times by default. If you use `tenacity` or your own loop, pass `max_retries=0` to the client. If you don't, tune `max_retries` and stop there.

**Batch work shouldn't compete with users.** Pacing the calls is enough here. In production, a separate deployment for the batch or a rate-controlled queue is safer.

**More quota helps when real demand exceeds the limit.** In this case it fit. Count your asks and your requests before you open that ticket.

The lab simplifies two things. It only limits requests, and the real service also limits tokens per minute (TPM). And when many clients retry at once, add a random delay to the wait, the jitter, so they don't all come back together.

To clean up, delete the `incident-02` folder.

Diagnosis on a real deployment is in the [troubleshooting playbook](/troubleshooting-playbook-incidents-that-will-wake-you-at-2am/). For limits, regions, and PTU, see [Azure OpenAI in production](/azure-openai-in-production-tokens-throughput-and-high-availability/). The previous lab is the [GPU pod stuck in Pending](/incident-01-gpu-pod-pending/).

*The scenario is fictional, but the type of problem is real.*
