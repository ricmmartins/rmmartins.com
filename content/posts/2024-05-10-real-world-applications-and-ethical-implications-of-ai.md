---
slug: "real-world-applications-and-ethical-implications-of-ai"
title: "What AI use cases demand from infrastructure, and from the law"
description: "Fraud, medical imaging, recruiting, chatbots: what each AI use case requires in latency, logs, and human review, and which EU AI Act dates apply to it."
date: 2024-05-10T10:00:00-04:00
lastmod: 2026-12-30T11:00:00-05:00
categories:
  - AI
tags:
  - AI
  - Ethics
  - Healthcare
  - Finance
  - Cybersecurity
  - Education
aliases:
  - "/2024/05/10/real-world-applications-and-ethical-implications-of-ai/"
---

Lists of AI use cases usually stop at "AI detects fraud" and "AI helps doctors." For whoever runs the platform, the useful question comes next: what does that use case need from me, and what happens when the model is wrong?

The answer changes a lot from one to the next. A bad product recommendation costs a click. A bad candidate ranking can cost someone a job, and there's a law about it.

*Rewritten in December 2026, with the EU AI Act dates after the Digital Omnibus amendment. This is an engineering view, not legal advice.*

## The same word, very different systems

| Use case | How fast it has to answer | When it's wrong | What you need to build |
|----------|---------------------------|-----------------|------------------------|
| Card fraud scoring | Inside the payment authorization | A real customer is declined, or a fraud goes through | Low-latency serving, a rule-based fallback, a review queue |
| Medical image triage | Minutes | A finding is missed or a patient is scared for nothing | A clinician in the flow, a record of model version per exam |
| Recruiting filter | Hours | A qualified person is dropped and never finds out | Decision logs, bias tests, a way to contest |
| Security alert triage | Seconds to minutes | An attack is dismissed as noise | The raw alert kept, sampling of what was dismissed |
| Support chatbot | A few seconds to first token | The company promises something it doesn't offer | Source citations, handoff to a person, disclosure that it's AI |
| Demand forecasting | Overnight batch | Too much or too little stock | Cheap compute, monitoring against actual sales |

The chatbot needs a GPU online all day, yours or a provider's. Demand forecasting runs fine on CPUs at 3 AM. Fraud, medical triage, and recruiting can hurt a specific person, and those need a paper trail. "We're doing AI" doesn't tell you which one you have.

## Accuracy won't tell you if it works

Take fraud. Say you process 1 million transactions a day and 0.1% are fraud, so 1,000. The model catches 99% of fraud and is right about 99% of legitimate transactions. That sounds excellent. Now count the alerts:

```
Fraud caught:            1,000 × 99%   =    990
Legitimate but flagged:  999,000 × 1%  =  9,990
Total alerts:                            10,980

Alerts that are really fraud: 990 / 10,980 = 9%
```

**Nine out of ten alerts are wrong**, with a "99% accurate" model. That happens whenever the event you're looking for is rare: fraud, intrusion, disease, equipment failure.

This number sizes your system more than the model does. Somebody has to look at about 11,000 alerts a day. If the team can handle 500, the model needs a different threshold, or a second stage, or a cheap automatic check such as confirming with the customer by push notification. Ask for precision and recall at the threshold you'll use, and for the number of alerts per day. "Accuracy" hides both.

## Human review only works if it's designed

"A human reviews it" appears in almost every AI project, and often means a person clicking *approve* 400 times a day. For the review to count:

- **The reviewer sees the evidence**, not just the score.
- **The reviewer has time.** Divide alerts by people by hours before launch.
- **The reviewer can disagree**, and the disagreement is recorded. If nobody has disagreed in a month, either the model is perfect or no one is reading.
- **Somebody reviews what the model rejected.** A recruiting filter that drops good candidates never generates a complaint, because no one sees them. Sample the rejected pile.

## What to log

When someone asks "why did the system decide that?" six months later, the answer depends on what was stored on the day. For each decision that affects a person, record:

- Model name, version, and prompt or configuration version
- The input, or a reference to it if it contains personal data
- The output and the score
- The threshold in use at that moment
- Who reviewed it, when, and what they decided

Personal data in these logs is still personal data. Set access control and a retention period, and decide how a deletion request reaches this store. Logging everything forever solves the audit and creates a privacy problem.

## What the EU AI Act requires, and when

The law applies if you place an AI system on the EU market or if its output is used in the EU, even when the company is elsewhere. Obligations depend on the use, not on the technology. The dates changed in July 2026, when the Digital Omnibus (Regulation 2026/1744) postponed the high-risk rules:

| Date | What applies |
|------|--------------|
| February 2, 2025 | Prohibited practices and AI literacy |
| August 2, 2025 | Rules for general-purpose model providers |
| August 2, 2026 | Transparency: tell people they're talking to an AI, label deepfakes |
| December 2, 2026 | End of the grace period for marking synthetic content, for generative systems already on the market before August 2026 |
| **December 2, 2027** | High-risk uses listed in Annex III |
| August 2, 2028 | High-risk AI inside regulated products, such as medical devices |

Applied to the table from the beginning:

- **Recruiting filter:** high-risk. So are credit scoring, life and health insurance pricing, and grading or admissions in education.
- **Fraud detection:** Annex III explicitly leaves it out of the credit scoring item.
- **Medical imaging:** usually high-risk through the medical device rules, with the 2028 date.
- **Support chatbot:** transparency obligations, already in force.
- **Demand forecasting:** no specific obligation in most cases.

For high-risk systems, the company **using** the system has duties too, not only the one that built it. It must assign human oversight to people with the competence and authority to do it, keep the automatic logs for at least six months, tell workers before using the system on them, and inform the people affected by its decisions.

December 2027 looks far away. The logs, the review process, and the model inventory take longer to build than the model did, and they're useful even where the law doesn't apply.

## Five questions before you approve the project

1. What happens to a specific person when the model is wrong?
2. How many alerts or decisions per day, and who looks at them?
3. What does the system do when the model is down?
4. Can we reconstruct a decision from six months ago?
5. Does the use fall under Annex III, and does it reach anyone in the EU?

If nobody can answer the first one, the project isn't ready for infrastructure yet.

For the platform side, see [monitoring and observability for AI](/monitoring-and-observability-for-ai/) and [security for AI](/security-for-ai-threats-your-firewall-wont-catch/).

## Sources

- [EU AI Act timeline after the Digital Omnibus](https://www.dpcert.org/en/learn/guides/eu-ai-act-deadlines)
- [Annex III: high-risk uses](https://artificialintelligenceact.eu/annex/3/)
- [Article 26: obligations of deployers](https://artificialintelligenceact.eu/article/26/)
- [Article 50: transparency](https://artificialintelligenceact.eu/article/50/)
