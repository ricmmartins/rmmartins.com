---
slug: "building-a-secure-and-scalable-foundation-for-your-environment-on-azure"
title: "Building an Azure foundation: what to decide before the first workload"
description: "Tenant, admin access, subscriptions, and guardrails on Azure, in the order that avoids rework, with commands and a clear point where a landing zone is worth it."
date: 2024-05-20T10:00:00-04:00
lastmod: 2026-12-30T11:00:00-05:00
categories:
  - Azure
tags:
  - Azure
  - Entra ID
  - Landing Zones
  - Subscriptions
  - Cloud Architecture
aliases:
  - "/2024/05/20/building-a-secure-and-scalable-foundation-for-your-environment-on-azure/"
---

Most Azure environments start with one subscription, one person with Owner, and a VM that had to be up by Friday. That works until the second team shows up.

Some of those early choices are easy to change later. Others aren't, and those are the ones to settle first:

| Decision | How hard it is to change later |
|----------|--------------------------------|
| VM size, tags, budgets | Easy |
| Splitting prod out of a shared subscription | Hard: many resources can't be moved, or need downtime |
| Region | Hard: usually means redeploying |
| Which Entra tenant holds the subscriptions | Very hard: moving a subscription to another tenant drops its role assignments |
| IP address ranges that overlap with on-premises | Very hard once peering or VPN depends on them |

*Rewritten in December 2026 with current rules for MFA and landing zones.*

## How the pieces fit

```
Entra tenant                    who you are
└── Management groups           rules that apply to many subscriptions
    └── Subscriptions           billing, limits, and blast radius
        └── Resource groups     things that live and die together
            └── Resources
```

Policy and role assignments inherit from top to bottom. A role you grant at the management group reaches every subscription below it. That is why the order in this post is identity, subscriptions, guardrails.

One thing confuses almost everyone at first: **Entra roles and Azure roles are separate systems**. Global Administrator manages the directory: users, groups, apps. It doesn't manage VMs. Owner manages Azure resources. It can't reset anyone's password. The bridge is a switch that lets a Global Administrator elevate itself to manage every subscription, so treat that role as if it already had everything.

## Step 1: lock down identity

**Know that MFA is not optional.** Azure enforces MFA for the portal, and since late 2025 also for the CLI, PowerShell, and IaC tools when a *user* creates, updates, or deletes something. Two things tend to break:

- Pipelines that sign in with a user account. Move them to a managed identity or a service principal with federated credentials, which aren't affected.
- Emergency accounts with only a password. They need MFA too.

**Create two emergency accounts.** They should be cloud-only, on the `*.onmicrosoft.com` domain, with permanent Global Administrator, and protected by a FIDO2 key or a certificate. Keep the keys in two different places. Exclude these accounts from Conditional Access policies that can block sign-in, alert on every use, and test them every 90 days. Without them, one bad Conditional Access policy can lock everyone out, including the person who would fix it.

**Give access to groups, not people:**

```bash
az ad group create \
  --display-name "az-prod-readers" \
  --mail-nickname "az-prod-readers"

az role assignment create \
  --assignee-object-id "$(az ad group show --group az-prod-readers --query id -o tsv)" \
  --assignee-principal-type Group \
  --role "Reader" \
  --scope "/subscriptions/<prod-subscription-id>"
```

When someone changes teams, you remove them from a group instead of hunting for role assignments.

**Keep Owner rare.** Owner can grant access to others. Contributor can't, and it is enough for most engineers. If you have Entra ID P2, use Privileged Identity Management so that Owner is something people activate for a few hours, with a reason, instead of something they have all day.

## Step 2: split subscriptions by blast radius

A subscription is a billing unit, a limits unit, and an access boundary at the same time. Microsoft's guidance is to start with three:

| Subscription | What goes there | Who can write |
|--------------|-----------------|---------------|
| Production | Live workloads | Pipelines, plus people through PIM |
| Non-production | Dev, test, staging | The engineering team |
| Sandbox | Experiments, with a small budget and no network path to the others | Anyone |

Separating prod with resource groups inside one subscription looks simpler, and it fails in two ways. Quotas are per subscription and region, so a load test in dev can use up the vCPUs that production needs to scale. And a Contributor at subscription level reaches everything in it.

More subscriptions come later, when a workload needs its own limits, its own budget, or a different owner. Subscriptions cost nothing by themselves.

## Step 3: set the guardrails

Create a management group above the subscriptions, even if you have only three. It gives you one place to assign rules, and it keeps you from using the tenant root group, which affects everything and is hard to undo.

```bash
az account management-group create --name contoso --display-name "Contoso"

az account management-group subscription add \
  --name contoso --subscription "<prod-subscription-id>"
```

Then start with a handful of policies. This one limits regions:

```bash
az policy assignment create \
  --name allowed-locations \
  --scope "/providers/Microsoft.Management/managementGroups/contoso" \
  --policy "e56962a6-4747-49cd-b67b-bf8b01975c4c" \
  --params '{"listOfAllowedLocations": {"value": ["eastus2", "centralus"]}}' \
  --enforcement-mode DoNotEnforce
```

`DoNotEnforce` reports what would be blocked without blocking it. Look at the compliance report for a week, fix the surprises, then switch to `Default`. Turning on a deny policy on a Friday without that step is how a policy becomes an incident.

Don't create a management group for each environment. Dev and prod belong in different subscriptions, and usually under the same management group, so both are tested against the same rules.

Two more things belong on day one because they are cheap now and painful to reconstruct later:

- **Send the activity log of every subscription to one Log Analytics workspace.** Azure keeps it for 90 days on its own. The question "who deleted this?" often comes later than that.
- **Create a budget with an alert on each subscription.** A budget doesn't stop spending, it only warns. The sandbox is where you'll need it.

## Step 4: decide whether you need a landing zone

A landing zone is the previous three steps plus networking, logging, and security, done in a standard way and deployed as code. The full version is the [Azure landing zone](https://learn.microsoft.com/azure/cloud-adoption-framework/ready/landing-zone/) (older material calls it "enterprise-scale"). It has a hierarchy of management groups, dedicated subscriptions for connectivity, identity, management, and security, and a large set of policies. Microsoft recommends deploying it with the [IaC accelerator](https://aka.ms/alz/accelerator), in Bicep or Terraform.

It's a good fit when several of these are true:

- You have, or will soon have, more than a handful of workload teams asking for subscriptions.
- You need hybrid connectivity, with ExpressRoute or VPN to on-premises.
- An auditor or a regulator asks for evidence of central controls.
- You have people whose job is to run the platform.

That last one gets skipped the most. A landing zone is software: its policies, modules, and network need someone to maintain them. Without that person, the team works around it.

For a startup with one or two products, the full version is more platform than product. That gap is the reason for the [Startup-Scale Landing Zone](https://techcommunity.microsoft.com/blog/startupsatmicrosoftblog/introducing-the-startup-scale-landing-zone-get-azure-right-from-day-one/4501566), a project I work on. The four steps in this post are a reasonable minimum if you'd rather do it by hand.

## A checklist for the first week

- [ ] Two emergency accounts created, tested, and alerting
- [ ] No pipeline signs in with a user account
- [ ] Roles assigned to groups, Owner limited to very few people
- [ ] Production, non-production, and sandbox in separate subscriptions
- [ ] Management group with allowed regions in audit mode
- [ ] Activity logs going to a central workspace
- [ ] Budget with an alert on each subscription
- [ ] IP plan written down, with no overlap with on-premises

If you come from AWS, part of the friction is that accounts and subscriptions look alike and behave differently. I wrote about that in [Why Azure feels harder than AWS](/why-azure-feels-harder-than-aws/).

## Further reading

- [Create and scale Azure subscriptions](https://learn.microsoft.com/azure/cloud-adoption-framework/ready/azure-setup-guide/initial-subscriptions)
- [Manage emergency access accounts](https://learn.microsoft.com/entra/identity/role-based-access-control/security-emergency-access)
- [Mandatory MFA for Azure](https://learn.microsoft.com/entra/identity/authentication/concept-mandatory-multifactor-authentication)
- [Management group recommendations](https://learn.microsoft.com/azure/cloud-adoption-framework/ready/landing-zone/design-area/resource-org-management-groups)
