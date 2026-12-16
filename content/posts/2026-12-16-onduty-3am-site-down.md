---
title: "It's 3am, the site is down, and the logs say nothing"
slug: onduty-3am-site-down
description: "Why I built onduty: a read-only Linux diagnostic tool with evidence-backed findings, optional AI explanations, and documented blind spots."
summary: "Years of weekend on-call became onduty, a single binary that diagnoses Linux servers and shows the evidence behind every claim."
date: 2026-12-16
draft: false
categories:
  - Linux
  - AI
tags:
  - onduty
  - on-call
  - troubleshooting
  - open-source
translationKey: onduty-3-da-manha-site-caiu
---

If you've done on-call, you know the sequence. The phone buzzes, you wake up not sure where you are, you open the laptop with one eye and type `ssh` before you remember the VPN password.

I spent years doing weekend coverage for Rimu Hosting, a hosting company in New Zealand. Weekends, an upside-down time zone, customer servers I had never seen before, and always the same question: where do I even start?

After enough of those shifts, one thing became obvious. It was almost never something new. It was the same dozen problems in a different order:

- the disk filled up (or was filling fast and nobody noticed);
- the OOM killer took nginx down, and nginx doesn't tell you why it died;
- someone edited `nginx.conf` on Friday afternoon;
- the certificate expired because renewal had been failing quietly for months;
- MySQL ran out of connections, PHP-FPM ran out of workers;
- fail2ban banned the admin.

And the first 20 minutes were always the same: `df -h`, `free -m`, `dmesg | tail`, `journalctl -xe`, `ss -ltnp`, find the right log, connect the dots.

## Why not one of the AI tools that already exist?

I looked at several. The good ones assume Kubernetes, Prometheus, an SRE team and an observability stack already in place. But most servers I've seen in my career are a VPS or a cloud VM with none of that. That's exactly where nobody has a real on-call rotation.

So I wrote **onduty**.

## What it does

One binary, about 10 MB. You run it on the server and it tells you what's wrong, why, and the evidence behind every claim.

```text
   broken server
         │
         ▼
 ┌────────────────┐   read-only: /proc, /sys, journald,
 │    collect     │   logs, ss, df, systemctl
 └───────┬────────┘
         ▼
 ┌────────────────┐   deterministic checks,
 │   playbooks    │   every finding with evidence [E1]
 └───────┬────────┘
         ▼
 ┌────────────────┐   passwords, tokens, keys
 │      mask      │   never leave the box
 └───────┬────────┘
         ▼
 ┌────────────────┐   optional: verdict, cause
 │  LLM explains  │   chain, 3 next steps
 └────────────────┘
```

Three rules shaped all of it:

1. **It looks, it never touches.** Commands come from a closed list of read-only operations. Next steps are suggested, never run.
2. **No evidence, no claim.** The playbooks find the facts. The AI only explains and connects them, and if it cites evidence that doesn't exist, the report says so.
3. **It tells you what it couldn't see.** Not running as root? The report lists the blind spots instead of calling the box healthy.

The AI is optional, and you pick the model: Claude by default, any OpenAI-compatible API (OpenAI, Azure OpenAI, Gemini, Groq, OpenRouter), or a local model on Ollama. With a local model, the report tells you nothing left your network. With `--offline`, nothing leaves the machine at all.

## How I know it works

Every problem became a container that breaks itself the way a real server does. There are 39 scenarios, tested on Ubuntu 24.04, Debian 12, AlmaLinux 9 and Rocky 9, plus older releases back to CentOS 7 and an arm64 build. Ten of them are healthy servers with noisy logs, and there onduty has to stay quiet.

The test that matters most is the **blind** one: failures written separately and never used to tune onduty. There are two sets, both written by a separate AI agent that never saw the code. The first, built from the spec only, scores **12 out of 12** today.

The second was a reality check: **2 out of 11**. The nine it misses (a root filesystem remounted read-only, a crashed MariaDB table, a user at its process limit, a certificate with the wrong name, and others) are listed in the README by name, and they're the v0.3 list. A tool that hides its blind spots is not a tool you trust at 3am.

## Try it

```sh
curl -fsSL https://raw.githubusercontent.com/opsonduty/onduty/main/install.sh | sudo sh
sudo onduty diagnose
```

It's free and open source (Apache-2.0): [github.com/opsonduty/onduty](https://github.com/opsonduty/onduty). What I want to hear most is this: **what breaks on your servers that it doesn't catch yet?** Tell me in [Discussions](https://github.com/opsonduty/onduty/discussions).
