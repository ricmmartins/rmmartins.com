---
slug: "infrastructure-as-code-for-ai-automating-gpu-clusters"
aliases:
  - "/2026/05/26/infrastructure-as-code-for-ai-automating-gpu-clusters/"
translationKey: "infrastructure-as-code-para-ai-automatizando-gpu-clusters"
title: "Infrastructure as Code for AI: automating GPU clusters"
description: "A typo in a VM SKU cost $4,000 in three days. IaC isn't nice-to-have for AI infra. It's survival. Terraform, Bicep, and CI/CD for GPU clusters."
date: 2026-05-26T10:00:00-04:00
categories:
  - AI
  - Azure
tags:
  - ai
  - infrastructure
  - azure
  - terraform
  - bicep
  - iac
  - aks
  - github-actions
series:
  - "AI for Infrastructure Engineers"
---

Fifth post in the series. In the [previous one](/2026/05/22/gpu-deep-dive-what-happens-inside-the-silicon/), we went inside the GPU. This time we automate everything around it. Understanding GPUs is useful. Provisioning them consistently and at scale is where infrastructure engineering actually meets AI.

**tl;dr**

- IaC is the only sane way to provision expensive GPU infrastructure repeatedly.
- Validate SKU choices, remote state, and deployment guardrails before apply.
- If the pipeline uses OIDC, Terraform and GitHub Actions both need explicit OIDC settings.

## The $4,000 typo

I started the week with a win. I manually provisioned a GPU cluster in East US 2 for an ML experiment: AKS with a `Standard_NC4as_T4_v3` node pool, accelerated networking, GPU drivers, correct taints. It took most of a day, but it worked.

Three weeks later, the same team needed the setup in West US 3. I figured it would be quick. I opened the portal, glanced at a Slack thread for the SKU, a wiki page for the network config, and trusted my memory for the rest.

Someone fat-fingered the SKU. Instead of `Standard_NC4as_T4_v3`, the autoscaling node pool template pointed at `Standard_D64s_v5`. The training job launched, could not find a CUDA device, and fell back to CPU. The team queued more workers to compensate, and the cluster autoscaler kept adding nodes for them. Nobody noticed for three days because the job never failed. It just crawled. By the time someone checked, the cluster had burned **about $4,000** on CPU nodes that could not do the job.

That was the last time I provisioned AI infra manually.

## Why IaC is non-negotiable for AI

Traditional web application infra is forgiving. A misconfigured App Service costs you an extra $50/month. A misconfigured GPU cluster costs **thousands per day**.

| Reason | Why it matters for AI |
|--------|----------------------|
| **Complexity** | GPU quotas per region, driver versions, taints, InfiniBand, NVMe ephemeral storage, private endpoints. No human can keep all that in their head |
| **Cost** | One ND A100 node is roughly $650/day. Four nodes are about $2,600/day. Every minute of misconfiguration is money burning |
| **Reproducibility** | ML experiments need to be repeatable. Same SKU, driver, network topology |
| **Compliance** | Who changed what, when, why. Git gives you an audit trail for free |

When the ML engineer says "I need the same environment from last week," they are asking for infrastructure reproducibility. When compliance asks "what changed," they want an audit trail. IaC answers both with the same artifact: a versioned configuration file.

## The IaC landscape for AI

| Criteria | Terraform | Bicep | Azure CLI | Pulumi |
|----------|-----------|-------|-----------|--------|
| **Paradigm** | Declarative | Declarative | Imperative | Declarative (code) |
| **Multi-cloud** | ✅ | ❌ Azure only | ❌ Azure only | ✅ |
| **State management** | Remote state file | None (ARM manages) | None | Remote state file |
| **Language** | HCL | Bicep DSL | Bash/PowerShell | Python, TS, Go, C# |
| **Learning curve** | Moderate | Low (Azure users) | Low | Moderate-High |
| **Best for** | Multi-cloud platforms | Azure-native teams | Quick automation, glue | Developer-first teams |

**When to use which:** Terraform when you need multi-cloud or platform engineering at scale. Bicep when you're 100% Azure and want the simplest path. Azure CLI for glue, prototyping, and ad-hoc operations. Many teams use more than one: Terraform/Bicep for provisioning, Azure CLI for operations, GitHub Actions to orchestrate it all.

## Terraform for AI infrastructure

### Variables with validation (prevents typos)

```hcl
variable "gpu_vm_size" {
  description = "VM SKU for GPU node pool"
  type        = string
  default     = "Standard_NC4as_T4_v3"

  validation {
    condition = contains([
      "Standard_NC4as_T4_v3",
      "Standard_NC24ads_A100_v4",
      "Standard_NC40ads_H100_v5",
    ], var.gpu_vm_size)
    error_message = "GPU VM size is not on the approved list."
  }
}

variable "kubernetes_version" {
  description = "AKS version. Check: az aks get-versions --location eastus2 -o table"
  type        = string
  default     = "1.36"
}

variable "gpu_max_nodes" {
  description = "Maximum number of GPU nodes for autoscaling"
  type        = number
  default     = 5
}
```

That `validation` block isn't decorative. It catches exactly the mistake from the opening story. Caught at `terraform plan`, not on the invoice. And it's an approved list, not a regex like `^Standard_N`. The regex would accept a retired SKU, an NP-series FPGA, or a $98-per-hour node.

### AKS with GPU node pool

This example uses the `azurerm` 5.x provider, which now requires the `node_provisioning_profile` block. Pin the version. Without that, a `terraform init` on a fresh machine can pull a different major and break the plan for someone who changed nothing:

```hcl
terraform {
  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 5.16"
    }
  }
}
```

```hcl
resource "azurerm_kubernetes_cluster" "ai" {
  name                = "aks-ai-${var.environment}"
  location            = azurerm_resource_group.ai.location
  resource_group_name = azurerm_resource_group.ai.name
  dns_prefix          = "aks-ai-${var.environment}"
  kubernetes_version  = var.kubernetes_version

  default_node_pool {
    name            = "system"
    vm_size         = "Standard_D4s_v5"
    node_count      = 2
    os_disk_size_gb = 128

    upgrade_settings {
      max_surge = "33%"
    }
  }

  identity {
    type = "SystemAssigned"
  }

  node_provisioning_profile {
    mode = "Manual"
  }

  network_profile {
    network_plugin = "azure"
    network_policy = "calico"
  }
}

resource "azurerm_kubernetes_cluster_node_pool" "gpu" {
  name                  = "gpu"
  kubernetes_cluster_id = azurerm_kubernetes_cluster.ai.id
  vm_size               = var.gpu_vm_size
  mode                  = "User"
  os_disk_size_gb       = 256
  auto_scaling_enabled  = true
  min_count             = 0
  max_count             = var.gpu_max_nodes

  node_taints = [
    "sku=gpu:NoSchedule"
  ]

  node_labels = {
    "hardware" = "gpu"
    "gpu-type" = "nvidia"
    "workload" = "ai"
  }
}
```

The `sku=gpu:NoSchedule` taint is essential. Without it, Kubernetes schedules monitoring DaemonSets and log collectors onto your expensive GPU nodes.

### Remote state (mandatory)

Never store Terraform state locally for GPU infrastructure. Corrupted or lost state = Terraform can't track or destroy resources that cost real money every hour.

```hcl
terraform {
  backend "azurerm" {
    resource_group_name  = "rg-terraform-state"
    storage_account_name = "stterraformstate"
    container_name       = "tfstate"
    key                  = "ai-platform.terraform.tfstate"
    use_oidc             = true
    use_azuread_auth     = true
  }
}
```

Storage setup (one-time):

```bash
az group create --name rg-terraform-state --location eastus2

az storage account create \
  --name stterraformstate \
  --resource-group rg-terraform-state \
  --sku Standard_ZRS \
  --allow-blob-public-access false \
  --allow-shared-key-access false

az storage account blob-service-properties update \
  --account-name stterraformstate \
  --resource-group rg-terraform-state \
  --enable-versioning true \
  --enable-delete-retention true \
  --delete-retention-days 30

az storage container create \
  --name tfstate \
  --account-name stterraformstate \
  --auth-mode login
```

State holds sensitive values in plain text, including passwords Terraform generated. That's why access goes through Entra ID only (`use_azuread_auth`), with no storage account key. The pipeline identity needs the **Storage Blob Data Contributor** role on the container. Versioning is what saves you when state gets corrupted. Storage account names are global, so use your own.

## Bicep for AI infrastructure

Bicep's advantage: no state file, no backend, no locking. ARM manages everything. For teams that are 100% Azure, this removes an entire category of operational complexity.

### GPU VM with NVIDIA Driver Extension

```bicep
@allowed([
  'Standard_NC4as_T4_v3'
  'Standard_NC64as_T4_v3'
  'Standard_NC24ads_A100_v4'
  'Standard_NC48ads_A100_v4'
  'Standard_NC96ads_A100_v4'
])
@description('GPU VM size: must be an N-series SKU')
param vmSize string = 'Standard_NC4as_T4_v3'

param vmName string = 'vm-gpu-ai'
param location string = resourceGroup().location
param adminUsername string = 'azureuser'
param sshPublicKey string
param subnetId string

resource nic 'Microsoft.Network/networkInterfaces@2024-05-01' = {
  name: '${vmName}-nic'
  location: location
  properties: {
    ipConfigurations: [
      {
        name: 'ipconfig1'
        properties: {
          privateIPAllocationMethod: 'Dynamic'
          subnet: {
            id: subnetId
          }
        }
      }
    ]
  }
}

resource vm 'Microsoft.Compute/virtualMachines@2024-07-01' = {
  name: vmName
  location: location
  properties: {
    hardwareProfile: {
      vmSize: vmSize
    }
    securityProfile: {
      securityType: 'TrustedLaunch'
      uefiSettings: {
        secureBootEnabled: false // the NVIDIA extension doesn't support Secure Boot
        vTpmEnabled: true
      }
    }
    osProfile: {
      computerName: vmName
      adminUsername: adminUsername
      linuxConfiguration: {
        disablePasswordAuthentication: true
        ssh: {
          publicKeys: [
            {
              path: '/home/${adminUsername}/.ssh/authorized_keys'
              keyData: sshPublicKey
            }
          ]
        }
      }
    }
    storageProfile: {
      imageReference: {
        publisher: 'Canonical'
        offer: '0001-com-ubuntu-server-jammy'
        sku: '22_04-lts-gen2'
        version: 'latest'
      }
      osDisk: {
        createOption: 'FromImage'
        managedDisk: {
          storageAccountType: 'Premium_LRS'
        }
        diskSizeGB: 256
      }
    }
    networkProfile: {
      networkInterfaces: [
        {
          id: nic.id
        }
      ]
    }
  }
}

resource nvidiaExtension 'Microsoft.Compute/virtualMachines/extensions@2024-07-01' = {
  parent: vm
  name: 'NvidiaGpuDriverLinux'
  location: location
  properties: {
    publisher: 'Microsoft.HpcCompute'
    type: 'NvidiaGpuDriverLinux'
    typeHandlerVersion: '1.9'
    autoUpgradeMinorVersion: true
  }
}
```

The `@allowed` decorator does the same job as Terraform's `validation`: it keeps non-GPU SKUs out of the deployment before ARM touches anything.

### Modular structure for production

```
infra/
├── main.bicep              # Orchestrator
├── modules/
│   ├── network.bicep       # VNet, subnets, NSGs, private endpoints
│   ├── aks.bicep           # AKS cluster with GPU node pool
│   ├── storage.bicep       # Storage account for models and data
│   ├── monitoring.bicep    # Log Analytics, alerts, dashboards
│   └── keyvault.bicep      # Key Vault for secrets
└── parameters/
    ├── dev.bicepparam
    ├── staging.bicepparam
    └── prod.bicepparam
```

A new team spins up a complete, compliant environment by creating a single parameter file.

## CI/CD: plan → approve → apply

AI infrastructure changes should never be applied from a laptop. The pipeline provides review gates, automated validation, and an audit trail.

### GitHub Actions with OIDC

```yaml
name: "AI Infrastructure: Plan and Apply"

on:
  push:
    branches: [main]
    paths: ["infra/**"]
  pull_request:
    branches: [main]
    paths: ["infra/**"]

permissions:
  id-token: write
  contents: read

env:
  ARM_CLIENT_ID: ${{ secrets.AZURE_CLIENT_ID }}
  ARM_TENANT_ID: ${{ secrets.AZURE_TENANT_ID }}
  ARM_SUBSCRIPTION_ID: ${{ secrets.AZURE_SUBSCRIPTION_ID }}
  ARM_USE_OIDC: true

jobs:
  plan:
    name: "Terraform Plan"
    runs-on: ubuntu-latest
    environment: ai-infrastructure
    steps:
      - uses: actions/checkout@v4
      - uses: hashicorp/setup-terraform@v3
        with:
          terraform_version: "1.14.0"
      - uses: azure/login@v2
        with:
          client-id: ${{ secrets.AZURE_CLIENT_ID }}
          tenant-id: ${{ secrets.AZURE_TENANT_ID }}
          subscription-id: ${{ secrets.AZURE_SUBSCRIPTION_ID }}
      - run: terraform init
        working-directory: infra
      - run: terraform plan -out=tfplan -input=false
        working-directory: infra
      - uses: actions/upload-artifact@v4
        with:
          name: tfplan
          path: infra/tfplan
          retention-days: 1

  apply:
    name: "Terraform Apply"
    runs-on: ubuntu-latest
    needs: plan
    if: github.ref == 'refs/heads/main' && github.event_name == 'push'
    environment:
      name: ai-infrastructure-prod
    steps:
      - uses: actions/checkout@v4
      - uses: hashicorp/setup-terraform@v3
        with:
          terraform_version: "1.14.0"
      - uses: azure/login@v2
        with:
          client-id: ${{ secrets.AZURE_CLIENT_ID }}
          tenant-id: ${{ secrets.AZURE_TENANT_ID }}
          subscription-id: ${{ secrets.AZURE_SUBSCRIPTION_ID }}
      - uses: actions/download-artifact@v4
        with:
          name: tfplan
          path: infra
      - run: terraform init
        working-directory: infra
      - run: terraform apply -auto-approve tfplan
        working-directory: infra
```

The flow is simple: a PR generates a `plan` for review. The merge to `main` generates **another** `plan`, and that is the one `apply` uses.

That detail matters. Between PR approval and merge, someone else may have changed the infrastructure. Set required reviewers on the `ai-infrastructure-prod` environment and read the plan from `main` before approving. That's the one that gets applied, byte for byte. And treat the `tfplan` file as a secret, because it can hold sensitive values too.

**Always pin action versions.** A tag like `@v4` protects you from a new major, but it's mutable: whoever controls the action's repository can point it at different code. In a pipeline that can create and destroy infrastructure, pin to the commit SHA and let Dependabot update it.

## Governance: guardrails for GPUs

Azure Policy can enforce rules at the subscription level. For AI infra, the highest-impact policy: block provisioning of GPU VMs without a `cost-center` tag:

```json
{
  "mode": "All",
  "policyRule": {
    "if": {
      "allOf": [
        {
          "field": "type",
          "equals": "Microsoft.Compute/virtualMachines"
        },
        {
          "field": "Microsoft.Compute/virtualMachines/sku.name",
          "like": "Standard_N*"
        },
        {
          "field": "tags['cost-center']",
          "exists": "false"
        }
      ]
    },
    "then": {
      "effect": "deny"
    }
  }
}
```

No cost-center tag, no GPU. The `like` covers the whole N-series, so new SKUs fall under the rule from day one.

But this policy only sees **standalone VMs**. AKS nodes are VM Scale Set instances and go right past it. To cover node pools, write a rule for the `Microsoft.ContainerService/managedClusters/agentPools` type, and another for `Microsoft.Compute/virtualMachineScaleSets` if you use scale sets directly. This command lists the fields available for each type:

```bash
az provider show --namespace Microsoft.ContainerService \
  --expand "resourceTypes/aliases" \
  --query "resourceTypes[?resourceType=='managedClusters/agentPools'].aliases[].name"
```

Start with the `audit` effect, see what would have been blocked, and only then switch to `deny`.

## Closing the loop

The typo at the top of the post happened because memory, portal clicks, and chat threads are not deployment systems. IaC is. Catching the wrong SKU at review time is much cheaper than discovering it on the invoice.

## Further reading

- [Store Terraform state in Azure Storage](https://learn.microsoft.com/en-us/azure/developer/terraform/store-state-in-azure-storage)
- [Authenticate to Azure from GitHub Actions by OpenID Connect](https://learn.microsoft.com/en-us/azure/developer/github/connect-from-azure-openid-connect)
- [Use GPUs on Azure Kubernetes Service (AKS)](https://learn.microsoft.com/en-us/azure/aks/use-nvidia-gpu)

## In the next post

Now that infrastructure is automated and governed, we'll cover the model lifecycle: **MLOps**. How a model goes from "works on my notebook" to "running in production with an SLA." What changes for infra engineers, and what the ML team expects from you in the process.