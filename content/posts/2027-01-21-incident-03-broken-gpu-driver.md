---
slug: "incident-03-broken-gpu-driver"
translationKey: "incidente-03-driver-gpu-quebrado"
title: "Lab: nvidia-smi stopped working and nobody deployed anything"
description: "Free AI infrastructure lab: repair a node with the Driver/library version mismatch error on a simulated server. All you need is Python."
date: 2027-01-21T08:00:00-05:00
categories:
  - AI
tags:
  - ai
  - infrastructure
  - gpu
  - nvidia
  - linux
  - lab
  - troubleshooting
---

This is incident 3 of a series of five. You get a broken server, investigate it, and fix it. A checker verifies the result.

The server is simulated. You can't break a real driver without a GPU, so a Python program answers commands the way the node would. The error messages follow the ones from the NVIDIA driver, DKMS, and Ubuntu. No command runs on your computer, not even `reboot`.

**Time:** 20 to 30 minutes. **Level:** you already manage Linux from a terminal.

## The ticket

> **From:** ML team
> **Priority:** high
>
> No new job has started on gpu-01 since early this morning. nvidia-smi fails. Nobody deployed anything. We have a training running there since yesterday and it looks fine. Please don't lose that training.

## Set up the environment

All you need is Python 3.

```bash
mkdir incident-03 && cd incident-03
curl -fsSLO https://rmmartins.com/labs/incident-03/node.py
python3 node.py
```

You get a `gpu-01$` prompt. Type `help` to see the commands the node understands. To start over, type `exit` and open it again.

## Your mission

Get the node working, with three conditions:

- the training stops without losing work;
- the GPU still works after the next reboot;
- the driver doesn't change by itself again.

Start here:

```bash
nvidia-smi
```

When you think it's fixed, type `check`.

## Hints

Try first. They go from the lightest to the most direct.

<details><summary>Hint 1: the error mentions two versions</summary>

The driver has one part in the kernel and another in libraries. Compare the version in memory with the one on disk: `cat /proc/driver/nvidia/version` and `modinfo nvidia`.

</details>

<details><summary>Hint 2: before you reboot</summary>

See who is using the GPU with `fuser -v /dev/nvidia0`. Then read what the owner of the process left in `/srv/training`.

</details>

<details><summary>Hint 3: what else changed overnight</summary>

`/var/log/apt/history.log` shows another package installed along with the driver. Compare `uname -r` with `ls /lib/modules` and with `dkms status`.

</details>

## Solution

<details><summary>Open the full solution</summary>

**1. Compare the versions**

```bash
cat /proc/driver/nvidia/version
modinfo nvidia
```

Memory has module 535.183.01. Disk has 535.216.01. `unattended-upgrades` replaced the driver overnight while the old module was still loaded. The training is still alive because it already had the old library open.

**2. See what happens on the next boot**

```bash
uname -r
ls /lib/modules
dkms status
```

The node runs kernel 6.8.0-45, and 6.8.0-52 is already installed. DKMS only built the module for 45. Rebooting now would trade one error for another.

**3. Prepare the new kernel**

```bash
sudo apt install linux-headers-generic
```

The headers for kernel 52 were missing. Installing this package makes DKMS build the missing module. `linux-headers-generic` also brings the headers for future kernels. `linux-headers-$(uname -r)` doesn't help here, because it points to the kernel running right now.

**4. Stop the training the right way**

```bash
cat /srv/training/README
kill -TERM 4242
```

The process saves a checkpoint before it exits. With `kill -9` or a straight reboot, that's 5 hours lost.

**5. Reboot and check**

```bash
sudo reboot
nvidia-smi
```

**6. Pin the driver version**

```bash
sudo apt-mark hold nvidia-driver-535
check
```

**And without a reboot?** That works too. After you stop the training, stop `nvidia-persistenced`, unload the modules, and load them again:

```bash
sudo systemctl stop nvidia-persistenced
sudo rmmod nvidia_uvm nvidia_drm nvidia_modeset nvidia
sudo modprobe nvidia_uvm
```

You still need step 3. Without it, the node breaks on the next reboot.

</details>

## What to take to work

**This error is usually a half-finished upgrade.** `Driver/library version mismatch` means the library on disk and the module in memory are different versions. A reboot fixes it, as long as there is a module built for the kernel that will boot.

**Check the next boot before you reboot.** Compare the installed kernels with the output of `dkms status`. It takes two commands.

**Treat the driver as a planned change.** With `hold`, the package stops getting automatic updates, including security ones. Someone has to own that update.

**Monitor the GPU as well as the machine.** The node answered everything normally. Only people who tried to use the GPU noticed.

Package names and driver installation methods vary. This node uses Ubuntu with DKMS. On AKS or with the Azure driver extension, another tool handles this.

A similar case, where the new kernel already booted without a driver, is in the [troubleshooting playbook](/troubleshooting-playbook-incidents-that-will-wake-you-at-2am/). The previous lab is the [Azure OpenAI 429](/incident-02-azure-openai-429/).

*The scenario is fictional, but the type of problem is real.*
