---
slug: "data-and-storage-for-ai-workloads"
aliases:
  - "/2026/05/14/data-and-storage-for-ai-workloads/"
translationKey: "dados-e-storage-para-workloads-de-ai"
title: "Data and storage for AI workloads: the bottleneck nobody sees"
description: "Expensive GPUs often sit idle waiting for slow storage. Learn how to diagnose data starvation, choose the right storage, and build a pipeline that keeps GPUs fed."
date: 2026-05-14T10:00:00-04:00
lastmod: 2026-12-30T17:00:00-05:00
categories:
  - AI
  - Azure
tags:
  - ai
  - infrastructure
  - azure
  - storage
  - gpu
  - blobfuse2
  - azcopy
series:
  - "AI for Infrastructure Engineers"
---

This is the second post in the series where I translate AI into the language of infrastructure engineers. In the [first post](/2026/05/10/ai-for-infrastructure-engineers-why-ai-needs-you/), I showed that AI is just another workload and that your infra skills already prepare you more than you think.

Now for a bottleneck that is easy to miss: storage. A slow data path doesn't raise an error. It shows up as a GPU that looks underused.

**tl;dr**

- Storage is one of the first places to look when training is slow and the GPUs are underused.
- Keep durable data in Blob or Data Lake, but cache the active working set on local NVMe.
- Check GPU, disk, and network metrics together before blaming the model or the GPUs.

## The midnight call

You did everything right. The ML team asked for a GPU cluster and you delivered: eight NVIDIA A100s across two nodes, high-bandwidth networking, CUDA drivers up to date. Clean deployment. The team kicked off their first training job Friday at 6 PM and you went home feeling good.

Your phone rings at midnight. The data science lead is frustrated: *"The GPUs aren't working. The training that was supposed to take four hours hasn't even finished the first epoch."*

You remote in and pull the metrics:

- **GPU utilization**: 12%
- **GPU memory**: one-third of total
- **Read throughput from the share**: stuck at 60 MB/s

The team stored 2 TB of training images on an Azure Files Standard HDD share, mounted over SMB. Your storage design is **starving** the most expensive hardware in the rack.

The number is not random. On HDD file shares, a single file tops out at [60 MiB/s and 1,000 IOPS](https://learn.microsoft.com/azure/storage/files/storage-files-scale-targets), so a dataset packed into a few large archives read one at a time hits that ceiling no matter how big the share is. At 60 MB/s, one pass over 2 TB takes more than nine hours. The four-hour estimate was never possible.

Teams spend serious money on GPUs and then discover that the data pipeline, the part **we** in infra own, is the real bottleneck.

## Why everything starts with data

Every AI system, from a simple classifier to a trillion-parameter LLM, depends on a formula:

**Data + Model + Compute = AI**

Remove any of the three and you have nothing. But the insight most of us miss early on is this: of the three components, **data is the one that touches infrastructure at every stage**. The model is code. Compute is provisioned and sits there running. Data has to be ingested, stored, prepared, served for training, and delivered at inference, and **each of those stages is an infrastructure problem**.

| Infra Concept | AI Equivalent | Why it matters |
|---------------|---------------|----------------|
| Storage account / volume | Dataset repository | Where raw data lives before the model sees it |
| Read throughput (MB/s) | Data loader speed | Determines how fast GPUs receive training batches |
| IOPS | Samples per second | Small-file workloads (images) need high IOPS |
| Storage tiers (Hot/Cool/Archive) | Lifecycle stages | Hot for active training, Cool for completed datasets, Archive for compliance |
| NFS/SMB mount | POSIX access for frameworks | PyTorch and TensorFlow expect filesystem semantics |
| Encryption at rest | Data protection compliance | Mandatory for PII, medical data, and financial records |

If you already manage storage, networking, and access control, you already understand **most of the AI data stack**. What changes is the *intensity*: AI workloads push read throughput, IOPS, and sequential I/O harder than almost anything you've provisioned before.

## Data starvation: the invisible bottleneck

When the data loader can't feed batches to the GPU fast enough, the GPU sits idle waiting for data. This is called *data starvation*, and it turns an expensive GPU cluster into an expensive space heater.

### How to diagnose

If a data scientist reports suspiciously low GPU utilization, **check the data path early**. It is quick to rule out, and these are the usual suspects:

1. Training data on **Standard HDD**
2. Remote mount **without caching**
3. BlobFuse2 cache pointing at the **OS disk** instead of local NVMe

Classic data starvation signals:

```bash
# GPU utilization: repeated drops to near zero between batches suggest the GPU is waiting
nvidia-smi dmon -s u -d 5

# Local disks and the NVMe cache (iostat does not see SMB, NFS, or BlobFuse2 mounts)
iostat -x 1 5

# Remote dataset: throughput arriving over the network
sar -n DEV 1 5

# Per-mount detail for NFS and SMB
nfsiostat 1 5
cat /proc/fs/cifs/Stats
```

The remote mount is where people get fooled. An SMB share, an NFS share, and a BlobFuse2 mount are not block devices, so `iostat` can show an idle disk while the job waits on the network. Look at `sar` and at the mount statistics before you clear storage.

The diagnostic pattern is simple:

| GPU Util | CPU Util | Disk I/O | Diagnosis |
|----------|----------|----------|-----------|
| Low | Low, with high `iowait` | High | **Data starvation** on a local disk: often the cache sitting on the OS disk |
| Low | Low | Low, with network flat at a ceiling | **Data starvation** on a remote mount: the share, the account, or the VM's network limit |
| Low | High | Low | CPU preprocessing is the bottleneck (heavy data augmentation) |
| High | High | High | Everything working well, balanced system |
| Low | Low | Low, with little network traffic | Problem in model code, synchronization between GPUs, or batch size |

To confirm it, run the same training step with synthetic data generated in memory. If GPU utilization goes up and step time drops, the problem is in the data path. If nothing changes, stop tuning storage and look at the model code and GPU-to-GPU communication.

## Choosing the right storage: the decision matrix

This is the highest-impact decision you'll make for AI workload performance. Here's the map:

| Storage | Best for | Throughput | Latency | Cost | Don't use when |
|---------|----------|------------|---------|------|----------------|
| **Blob Storage** | Datasets, artifacts, checkpoints | No fixed account cap on standard accounts; limits apply per blob and per prefix | Moderate (ms) | Low (~$0.018/GB/month, Hot LRS in East US 2, December 2026) | You need native POSIX without a mount |
| **Data Lake Gen2** | Analytical pipelines, versioned datasets | Same platform as Blob | Moderate (ms) | Low | Simple workload that doesn't need granular ACLs |
| **Local NVMe** | Training scratch, data loader cache | GB/s per disk, varies by VM size | Ultra-low (μs) | Included with the VM | You need persistence (data is lost on deallocation) |
| **Azure Files (NFS)** | Shared datasets across nodes | Up to ~10 GiB/s per SSD share, depending on provisioning; ~2 GiB/s per file | Low-moderate | Moderate | Single-node workload where local NVMe is enough |
| **Azure Files (SMB)** | Legacy compatibility, Windows | Up to ~10 GiB/s per SSD share, depending on provisioning; ~3 GiB/s per file | Moderate | Moderate | High-performance Linux training |
| **Cosmos DB** | Feature stores, real-time inference | N/A (request-based) | Single-digit ms | Higher | Storing raw training datasets |

Older material quotes a fixed cap of 60 Gbps per storage account. For standard accounts, Blob now [scales with the data footprint](https://learn.microsoft.com/azure/storage/common/scalability-targets-standard-account) and the limits that hurt are smaller in scope: about 5,500 read requests per second on one blob and 3,500 write requests per second on one partitioned prefix. Past that you get `503` responses. Millions of small images under a single hot prefix run into this well before bandwidth does. Packing samples into larger shards (WebDataset, TFRecord, Parquet), spreading prefixes, and retrying with exponential backoff all help.

A common production pattern is a **two-tier approach**: store raw datasets in Blob Storage or Data Lake Gen2 for durability and cost, then stage the active working set to local NVMe for performance.

**Blob is your warehouse. NVMe is your workbench.**

The pattern breaks down when many nodes need the same large dataset at once, or when the working set doesn't fit on the local disk. Every node then downloads its own copy, and the job waits for it. In that case, look at [Azure Managed Lustre](https://learn.microsoft.com/azure/azure-managed-lustre/), a shared parallel file system that can import from and export to Blob. You pay for provisioned capacity even when no job is running, so it makes sense when the GPUs it keeps busy cost more than the file system.

> ⚠️ **Never use Standard HDD for training.** The per-file limits and latency are a poor fit for data loaders that read thousands of samples per second. How much you need depends on the model: multiply samples per second by the average sample size, then by the number of GPUs.

## The recommended pattern: Blob + NVMe + BlobFuse2

Most ML frameworks (PyTorch, TensorFlow) expect training data accessible through a filesystem path. **BlobFuse2** is the virtual filesystem driver that mounts Azure Blob Storage containers as a local directory on Linux.

BlobFuse2 has two caching modes, and choosing the right one matters:

- **File cache**: Downloads entire files to a local cache before serving reads. **Use for training** when the dataset is read repeatedly across epochs and fits on the local disk. The first `open()` of each file waits for the whole download, so the first epoch is slow unless you preload.
- **Block cache (streaming)**: Streams in chunks without downloading the complete file. Use for preprocessing or inference on large media files.

### Prepare the local NVMe

Don't assume `/mnt/resource` is NVMe. On many sizes it is the regular temp disk, and the NVMe disks show up separately, raw and unformatted. [NC A100 v4](https://learn.microsoft.com/azure/virtual-machines/sizes/gpu-accelerated/nca100v4-series), for example, has a small temp disk plus one to four 960 GiB NVMe disks.

```bash
# Local NVMe disks show the model "Microsoft NVMe Direct Disk"
lsblk -d -o NAME,SIZE,MODEL,MOUNTPOINT

# Example with two local disks in RAID 0. Check the names above first:
# mkfs erases whatever is on the device.
sudo mdadm --create /dev/md0 --level=0 --raid-devices=2 /dev/nvme0n1 /dev/nvme1n1
sudo mkfs.xfs /dev/md0
sudo mkdir -p /mnt/nvme
sudo mount /dev/md0 /mnt/nvme
```

With a single disk, skip `mdadm` and format the device directly. RAID 0 has no redundancy, which is fine for a cache. The disks come back [raw after a stop/deallocate](https://learn.microsoft.com/azure/virtual-machines/enable-nvme-temp-faqs), so put these steps in the VM's startup script. If you leave it to memory, `/mnt/nvme` becomes an ordinary folder on the OS disk and the cache fills it up.

### Mount with file cache for training

This is a minimal `config.yaml` with managed identity:

```yaml
components:
  - libfuse
  - file_cache
  - attr_cache
  - azstorage

file_cache:
  path: /mnt/nvme/blobfuse2cache
  timeout-sec: 86400      # keep files between epochs
  max-size-mb: 800000     # leave headroom on the disk

azstorage:
  type: adls              # use "block" if the account has no hierarchical namespace
  account-name: <storage-account>
  container: training-data
  mode: msi
  # appid: <client-id>    # needed with a user-assigned identity
```

`timeout-sec` matters more than it looks. The default is two minutes, so files from the first epoch can be evicted before the second one and downloaded again.

```bash
# Create the cache directory on the local NVMe
sudo mkdir -p /mnt/nvme/blobfuse2cache

# Create mount point
sudo mkdir -p /mnt/training-data

# Mount with file cache. --allow-other lets the training user read a mount made with sudo
sudo blobfuse2 mount /mnt/training-data \
  --config-file=./config.yaml \
  --tmp-path=/mnt/nvme/blobfuse2cache \
  --allow-other
```

### Preload: data ready before training starts

```bash
# Mount with preload: downloads data to cache at mount time
sudo blobfuse2 mount /mnt/training-data \
  --config-file=./config.yaml \
  --tmp-path=/mnt/nvme/blobfuse2cache \
  --allow-other \
  --preload
```

> ⚠️ `--preload` makes the mount [read-only and turns off eviction](https://learn.microsoft.com/azure/storage/blobs/blobfuse2-configure-caching). The whole container has to fit on the cache disk. If it doesn't, the load stops partway and files that weren't cached can't be opened until you free space by hand. The 2 TB dataset from the story doesn't fit on a single 960 GiB NVMe disk. Write checkpoints through a separate mount.

> 💡 **Always** point `--tmp-path` to the VM's local NVMe disk, not the OS disk. Confirm with `df -h /mnt/nvme/blobfuse2cache` before you start the job.

### AzCopy for bulk data ingestion

When you need to move large datasets into Azure (or between storage accounts), AzCopy is the fastest option. It supports parallel transfers, automatic retries, and resumable uploads.

```bash
# Login with Microsoft Entra ID
azcopy login

# Copy the contents of the directory to v1/ (without the *, AzCopy creates v1/local-dataset/)
azcopy copy './local-dataset/*' \
  "https://${STORAGE_ACCOUNT}.blob.core.windows.net/training-data/v1/" \
  --recursive

# Copy between storage accounts (server-side, no local download)
azcopy copy \
  "https://<source-account>.blob.core.windows.net/<container>" \
  "https://<dest-account>.blob.core.windows.net/<container>" \
  --recursive
```

> 💡 Use `--cap-mbps` to limit throughput during business hours and unleash full speed at night.

## Security: built in, not bolted on

AI workloads handle some of the most sensitive data in the organization: customer records, medical images, financial transactions, proprietary text corpora.

Three non-negotiable rules:

**1. Managed identities + RBAC, always.**

Forget storage account keys. They're static, shareable, and hard to rotate. Managed identities are bound to specific resources, automatically rotated, and auditable.

```bash
# Assign Storage Blob Data Reader to a VM's managed identity
az role assignment create \
  --role "Storage Blob Data Reader" \
  --assignee-object-id <managed-identity-principal-id> \
  --assignee-principal-type ServicePrincipal \
  --scope "/subscriptions/<sub-id>/resourceGroups/<rg>/providers/Microsoft.Storage/storageAccounts/<account>"
```

**2. Classify before ingesting.**

Before any data enters a training pipeline: is it public, internal, confidential, or restricted? Your storage architecture needs to enforce these classifications with network isolation, encryption, and access controls.

**3. Combat shadow data sprawl.**

Data scientists frequently copy data to local machines, shared drives, or unmanaged storage accounts for "quick experiments." Use Azure Policy to restrict storage account creation and Microsoft Purview to scan for copies outside approved locations.

## Hands-on: end-to-end optimized storage for AI

Here is a complete flow: provision, transfer, mount, and validate. The storage account is created with shared keys turned off, so data access goes through Microsoft Entra ID: your user for the upload, the VM's managed identity for the mount.

### 1. Create the storage account with Data Lake Gen2

```bash
RESOURCE_GROUP="rg-ai-training"
LOCATION="eastus2"
STORAGE_ACCOUNT="staitraining$(openssl rand -hex 4)"

az group create \
  --name $RESOURCE_GROUP \
  --location $LOCATION

az storage account create \
  --name $STORAGE_ACCOUNT \
  --resource-group $RESOURCE_GROUP \
  --location $LOCATION \
  --sku Standard_LRS \
  --kind StorageV2 \
  --enable-hierarchical-namespace true \
  --min-tls-version TLS1_2 \
  --allow-blob-public-access false \
  --allow-shared-key-access false
```

### 2. Configure RBAC (no keys!)

```bash
USER_OBJECT_ID=$(az ad signed-in-user show --query id -o tsv)
SUBSCRIPTION_ID=$(az account show --query id -o tsv)

az role assignment create \
  --role "Storage Blob Data Contributor" \
  --assignee-object-id $USER_OBJECT_ID \
  --assignee-principal-type User \
  --scope "/subscriptions/$SUBSCRIPTION_ID/resourceGroups/$RESOURCE_GROUP/providers/Microsoft.Storage/storageAccounts/$STORAGE_ACCOUNT"

# The VM that mounts the data needs its own role
VM_NAME="<gpu-vm-name>"
VM_PRINCIPAL_ID=$(az vm identity assign \
  --name $VM_NAME \
  --resource-group $RESOURCE_GROUP \
  --query systemAssignedIdentity -o tsv)

az role assignment create \
  --role "Storage Blob Data Reader" \
  --assignee-object-id $VM_PRINCIPAL_ID \
  --assignee-principal-type ServicePrincipal \
  --scope "/subscriptions/$SUBSCRIPTION_ID/resourceGroups/$RESOURCE_GROUP/providers/Microsoft.Storage/storageAccounts/$STORAGE_ACCOUNT"
```

> Role assignments can take [up to 10 minutes](https://learn.microsoft.com/azure/storage/blobs/assign-azure-role-data-access) to propagate. A `403` right after this step usually means you need to wait, not that the role is wrong. The VM that writes checkpoints needs `Storage Blob Data Contributor` on the checkpoint container.

### 3. Create container and transfer data

```bash
az storage container create \
  --account-name $STORAGE_ACCOUNT \
  --name training-data \
  --auth-mode login

# For large datasets, use AzCopy
azcopy login
azcopy copy './local-dataset/*' \
  "https://${STORAGE_ACCOUNT}.blob.core.windows.net/training-data/v1/" \
  --recursive
```

### 4. Mount with BlobFuse2 and NVMe cache

On the GPU VM, with the NVMe already mounted at `/mnt/nvme` and `config.yaml` filled in as shown earlier:

```bash
sudo mkdir -p /mnt/nvme/blobfuse2cache
sudo mkdir -p /mnt/training-data

sudo blobfuse2 mount /mnt/training-data \
  --config-file=./config.yaml \
  --tmp-path=/mnt/nvme/blobfuse2cache \
  --allow-other \
  --preload
```

### 5. Validate the pipeline is feeding the GPUs

```bash
# Verify data is accessible
ls /mnt/training-data/v1/ | head -20

# During training, monitor GPU vs I/O
nvidia-smi dmon -s u -d 5 &
iostat -x 1 5
```

If GPU utilization stays steady and step time matches the run with synthetic data, the data pipeline is keeping up. Don't read too much into `%util` in `iostat`: NVMe serves many requests in parallel, so 100% there means the disk was busy the whole time, which is different from being at its limit. Compare throughput and `r_await`.

## Exit checklist

Before handing off storage for an AI workload:

- [ ] Active training data is staged on **SSD or local storage** (SSD file shares or local NVMe), never Standard HDD
- [ ] BlobFuse2 cache points to **local NVMe** (checked with `lsblk` and `df`), not the OS disk
- [ ] Access via **managed identity + RBAC**, no storage keys
- [ ] Data classified **before** entering the pipeline
- [ ] Storage sized for **dataset growth** (versions, augmented copies, and checkpoints), with the working set still fitting on the NVMe
- [ ] **Throughput and IOPS** alerts configured
- [ ] Checkpoints writing back to **Blob Storage** through a writable path, separate from the preloaded mount

## Closing the loop

That midnight ticket was not a GPU failure. It was a storage design failure. GPU utilization, throughput on the mount, and cache placement, read side by side, point to the cause.

## Further reading

- [Scalability targets for standard storage accounts](https://learn.microsoft.com/azure/storage/common/scalability-targets-standard-account)
- [What is BlobFuse?](https://learn.microsoft.com/en-us/azure/storage/blobs/blobfuse2-what-is)
- [Copy or move data to Azure Storage by using AzCopy v10](https://learn.microsoft.com/en-us/azure/storage/common/storage-use-azcopy-v10)
- [NFS file shares in Azure Files](https://learn.microsoft.com/en-us/azure/storage/files/files-nfs-protocol)

## Next up

Now that you understand how data flows through AI systems and why your storage decisions determine training performance, it's time to look at the compute that consumes all that data. I'll talk about **GPUs, VM families, and cluster architecture**, and why a well-tuned storage layer is only half the equation.

The full book is available for free at [ai4infra.com](https://ai4infra.com).