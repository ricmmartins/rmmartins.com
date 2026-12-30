---
slug: "maximizing-cost-efficiency-in-azure-navigating-azure-reservations-and-savings-plans"
translationKey: "desvendando-azure-reservations-e-savings-plans"
title: "Azure Reservations or Savings Plans: the math that decides"
description: "When a reservation beats a savings plan on Azure, which month it pays off, what happens to unused hours, and what changes for exchanges in February 2027."
date: 2024-05-15T10:00:00-04:00
lastmod: 2026-12-30T11:00:00-05:00
categories:
  - Azure
tags:
  - Azure
  - Cost Optimization
  - Reservations
  - Savings Plans
  - FinOps
aliases:
  - "/2024/05/15/maximizing-cost-efficiency-in-azure-navigating-azure-reservations-and-savings-plans/"
---

Both give you a discount in exchange for a one-year or three-year commitment. The difference is what you promise:

- With a **reservation**, you promise to use a resource: this VM family, in this region, this many units.
- With a **savings plan**, you promise to spend an amount per hour on compute, in any family and region.

The more you promise, the bigger the discount. This post shows how much bigger, when the commitment pays off, and how to get out if it goes wrong.

*Rewritten in December 2026 with current prices and rules.*

> **Deadline coming up:** starting **February 1, 2027**, new reservations for services covered by savings plans (VMs, App Service, SQL Database, and others) can't be exchanged anymore. Reservations bought before that date keep one final exchange. If your plan was "buy now, switch families later," read the section on getting out before you buy.

## The numbers for a real VM

One `Standard_D4s_v5` Linux VM in East US, at public prices from December 2026:

| Option | Effective cost per hour | Discount | Total commitment |
|--------|-------------------------|----------|------------------|
| Pay-as-you-go | $0.1920 | - | none |
| 1-year savings plan | $0.1317 | 31% | $1,153 |
| 1-year reservation | $0.1185 | 38% | $1,038 |
| 3-year savings plan | $0.0884 | 54% | $2,322 |
| 3-year reservation | $0.0758 | 61% | $1,993 |

The "up to 72%" for reservations and "up to 65%" for savings plans on Microsoft's pages are ceilings. The discount changes by SKU, region, and term. Look up your own case in the [Azure Retail Prices API](https://learn.microsoft.com/rest/api/cost-management/retail-prices/azure-retail-prices), which is public and needs no login.

## When the reservation pays off

The VM in this example costs about $140 per month on pay-as-you-go. The one-year reservation costs $1,038 and the three-year one costs $1,993. Divide:

```
1-year reservation: 1,038 / 140 =  7.4 months
3-year reservation: 1,993 / 140 = 14.2 months
```

If the VM goes away before the seventh month, pay-as-you-go would have been cheaper than the one-year reservation. The three-year one needs a little over 14 months of use. Everything after that is savings.

The same math in hours: the one-year reservation only makes sense if the VM runs more than **62% of the time**. A dev environment that runs 10 hours a day on weekdays is on 30% of the time. For that one, shutting it down after hours saves more than any reservation.

## When the savings plan wins

Going by the table alone, the reservation always wins. But it depends on you still using exactly what you reserved.

For three years, the reservation costs 86% of what the savings plan costs. If the reservation goes without a matching VM for more than **14% of the hours**, a fully used savings plan is cheaper. For one year, that margin is 10%.

So the question is: over the next three years, how likely is this team to move from Dsv5 to another family, change regions, or go to containers? If the answer is "likely," 14% isn't much room.

Reservations do have some slack built in, called **instance size flexibility**. A `D4s_v5` reservation covers two `D2s_v5` or half of a `D8s_v5`, because they are in the same group. It doesn't cover a `D4s_v6` or an `E4s_v5`.

## What happens to the hour you don't use

In both cases, it's gone. The benefit is calculated hour by hour and doesn't roll over.

Here is an example with a savings plan. You run ten `D4s_v5` VMs and buy a three-year commitment of $0.884 per hour, exactly the cost of those ten:

| Hour | VMs running | Covered by the plan | Result |
|------|-------------|---------------------|--------|
| 2 PM | 10 | $0.884 | Fully used |
| 8 PM | 12 | $0.884 | The two extras go to pay-as-you-go: $0.384 |
| 3 AM | 4 | $0.353 | $0.530 lost |

The two extra VMs at 8 PM can't use what was left over at 3 AM. That's why you size the commitment to the **floor** of your usage, not the average. Size it to the average and you lose money at night and pay full price during the day.

## The order Azure applies discounts

1. Reservations first, because they are more restrictive.
2. Then the savings plan, starting with the usage that gets the highest discount percentage.
3. Whatever is left goes to pay-as-you-go.

This lets you combine them without waste: reservations for the base that doesn't change, a savings plan for the layer that moves between families or regions, pay-as-you-go for peaks.

## What neither one does

- **Neither guarantees capacity.** They are billing discounts. To make sure a VM will start, use [On-demand Capacity Reservation](https://learn.microsoft.com/azure/virtual-machines/capacity-reservation-overview), a separate product you can combine with a reservation.
- **A VM reservation doesn't cover Windows licenses, disks, or networking.** For licenses, look at Azure Hybrid Benefit.
- **Not every SKU has a savings plan.** In the prices API, `ND96isr_H100_v5` in East US has reservation prices but no savings plan price. Check before counting on one for GPUs.
- **Not every subscription qualifies for savings plans.** They work with Enterprise Agreement, Microsoft Customer Agreement, and Microsoft Partner Agreement.

Savings plans aren't only for compute anymore, either. There is one for databases, with discounts of up to 35%, bought separately.

## How to get out

| | Reservation | Savings plan |
|---|-------------|--------------|
| Cancel | Yes, with a prorated refund, up to $50,000 of canceled commitment per 12 months | No |
| Exchange | Yes for those bought through January 31, 2027, one last time. After that, no, if the service has a savings plan | No |
| Convert | Can become a savings plan (*trade-in*) | Can't become a reservation |

Three details:

- The $50,000 counts the commitment you have **left**, not what you already paid. A reservation of $3,000 per month for three years can only be canceled after $58,000 has been spent.
- Microsoft doesn't charge an early termination fee today, but the documentation warns it may start charging 12%.
- In a trade-in, the new savings plan's commitment has to be equal to or greater than what was left on the reservation.

The 2027 rule changes how you pick the term. With exchanges available, a three-year reservation carried little risk. Without them, you are left with cancellation, which has a cap, and the trade-in to a savings plan, which is one-way.

## An order that works

1. **Right-size before you buy.** Reserving an oversized VM locks in the waste for three years.
2. **Shut down what doesn't need to run 24 hours.** That removes usage that would never reach 62%.
3. **Look at 30 to 60 days of hourly usage and find the floor.** Azure Advisor runs the simulation for you: `az advisor recommendation list --category Cost`.
4. **Reserve what won't change.** Databases, domain controllers, AKS system nodes.
5. **Cover part of the rest with a savings plan.** Start below the recommendation and add later. You can buy a second plan, but you can't shrink the first.
6. **Wait seven days between purchases**, so the recommendations take the previous one into account.
7. **Set a utilization alert.** A reservation below 100% for weeks is lost money that nobody sees on the invoice.

GPUs change this math a lot, because an idle hour costs so much more. I went through that in [Cost engineering for AI](/cost-engineering-for-ai-when-idle-gpus-cost-more-than-your-car/).

## Further reading

- [Self-service exchanges and refunds for Azure Reservations](https://learn.microsoft.com/azure/cost-management-billing/reservations/exchange-and-refund-azure-reservations)
- [How a savings plan discount is applied](https://learn.microsoft.com/azure/cost-management-billing/savings-plan/discount-application)
- [Decide between a savings plan and a reservation](https://learn.microsoft.com/azure/cost-management-billing/savings-plan/decide-between-savings-plan-reservation)
- [Instance size flexibility](https://learn.microsoft.com/azure/cost-management-billing/reservations/instance-size-flexibility)
