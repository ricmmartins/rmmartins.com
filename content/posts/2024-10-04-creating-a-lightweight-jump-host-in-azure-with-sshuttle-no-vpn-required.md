---
slug: "creating-a-lightweight-jump-host-in-azure-with-sshuttle-no-vpn-required"
title: "Azure jump host with sshuttle: reach a VNet without a VPN"
description: "Create a small Azure jump host, lock SSH to your IP, and use sshuttle to reach private VNet resources, with DNS, costs, and the errors you are likely to hit."
date: 2024-10-04T10:00:00-04:00
lastmod: 2026-12-29T15:45:00-05:00
categories:
  - Azure
tags:
  - Azure
  - Networking
  - SSH
  - sshuttle
  - Jump Host
aliases:
  - "/2024/10/04/creating-a-lightweight-jump-host-in-azure-with-sshuttle-no-vpn-required/"
---

If you need to reach private resources in an Azure VNet from your laptop for development or troubleshooting, a small Linux VM and [sshuttle](https://github.com/sshuttle/sshuttle) will do it. You create one jump host that accepts SSH, run one command on your machine, and TCP connections to the private subnets go through it. There is no gateway to deploy and no client certificate to distribute.

I revised this post in December 2026 against sshuttle 2.1.0. If you followed the original version, read [what changed](#what-changed-from-the-original-post) first, because the old steps can fail with current releases.

```
 your laptop                    Azure VNet 10.0.0.0/16
+-------------+   SSH (22)    +-----------------------------+
|  sshuttle   | ------------> |  jumphost      10.0.0.4     |
|             |               |     |                       |
|  curl, ssh, |               |     +--> VM    10.0.1.4     |
|  kubectl... |               |     +--> private endpoints  |
+-------------+               +-----------------------------+
```

## When this is the right tool

I would use it for a lab, a proof of concept, or a private cluster that a few engineers need to reach for a while. Compare it with the managed options before you commit. These are East US list prices, checked on December 29, 2026, assuming 730 hours a month:

| Option | Approximate monthly cost | What you get |
| --- | --- | --- |
| Jump host (B2ats_v2) | $7 for compute, plus disk and public IP | TCP to any private IP in the VNet, and DNS |
| Azure Bastion Developer | Free | One VM at a time, from the portal, in supported regions |
| Azure Bastion Standard | $212, plus data transfer | Managed RDP and SSH, native client, no public IP on the VMs |
| VPN Gateway (VpnGw1AZ) | $153, plus connections | A real network connection for users or sites |

If all you need is a shell on one VM, start with [Bastion Developer](https://learn.microsoft.com/azure/bastion/bastion-sku-comparison) and skip the rest of this post. If a whole team depends on the access, or you have to audit who connected to what, pay for Bastion or a VPN. With a jump host, patching, keys, and logs are your problem.

## Create the jump host

Set a few variables. The last one finds your public IP, which we need for the firewall rule:

```bash
RG=rg-jumphost
LOCATION=eastus
VNET=vnet-lab
MY_IP=$(curl -s https://api.ipify.org)
```

If you don't have a VNet yet, create one with a subnet for the jump host and another for the workloads:

```bash
az group create --name $RG --location $LOCATION

az network vnet create \
  --resource-group $RG \
  --name $VNET \
  --address-prefixes 10.0.0.0/16 \
  --subnet-name snet-jump \
  --subnet-prefixes 10.0.0.0/24

az network vnet subnet create \
  --resource-group $RG \
  --vnet-name $VNET \
  --name snet-workload \
  --address-prefixes 10.0.1.0/24
```

Create the network security group before the VM. If you let `az vm create` handle it, the SSH rule it adds accepts connections from any address, and a public IP with port 22 open starts getting login attempts very quickly:

```bash
az network nsg create --resource-group $RG --name nsg-jumphost

az network nsg rule create \
  --resource-group $RG \
  --nsg-name nsg-jumphost \
  --name AllowSshFromMe \
  --priority 100 \
  --direction Inbound \
  --access Allow \
  --protocol Tcp \
  --source-address-prefixes $MY_IP/32 \
  --destination-port-ranges 22
```

Now the VM:

```bash
az vm create \
  --resource-group $RG \
  --name jumphost \
  --image Ubuntu2404 \
  --size Standard_B2ats_v2 \
  --admin-username azureuser \
  --generate-ssh-keys \
  --vnet-name $VNET \
  --subnet snet-jump \
  --nsg nsg-jumphost \
  --public-ip-address pip-jumphost \
  --public-ip-sku Standard
```

`--generate-ssh-keys` creates a key pair in `~/.ssh` if you don't have one, and uses the existing pair if you do. To use another key, replace it with `--ssh-key-values ~/.ssh/my_key.pub`.

Get the address and confirm that plain SSH works before adding anything on top of it:

```bash
JUMP_IP=$(az vm show -d -g $RG -n jumphost --query publicIps -o tsv)
ssh azureuser@$JUMP_IP 'python3 --version'
```

That second command also checks the one thing sshuttle needs on the server, which is Python 3.10 or newer. You don't install sshuttle there. It copies its own code over SSH when it connects, and it doesn't need root on the jump host.

## Install sshuttle on your machine

```bash
# macOS
brew install sshuttle

# Ubuntu and Debian
sudo apt-get update && sudo apt-get install sshuttle

# Fedora
sudo dnf install sshuttle
```

If your distribution doesn't package it, use `pip install sshuttle` in a virtual environment. Your machine also needs Python 3.10 or newer, and you need `sudo`, because sshuttle changes local firewall rules to capture the traffic.

[Windows support](https://sshuttle.readthedocs.io/en/stable/windows.html) is experimental and limited to IPv4 TCP, without DNS. On Windows I would run this from a Linux VM instead.

## Connect to the VNet

```bash
sshuttle --dns -r azureuser@$JUMP_IP 10.0.0.0/16
```

`-r` is the SSH server, in the same format you would use with `ssh`, including aliases from `~/.ssh/config`. After it come the subnets to send through the tunnel. Everything else keeps using your normal connection.

It asks for your local `sudo` password, prints that it is connected, and stays in the foreground. Leave it running and open another terminal. Ctrl+C closes the tunnel and removes the firewall rules.

Some variations I find useful:

```bash
# more than one VNet, for example with peering
sshuttle --dns -r azureuser@$JUMP_IP 10.0.0.0/16 10.1.0.0/16

# leave one range out
sshuttle --dns -r azureuser@$JUMP_IP 10.0.0.0/8 -x 10.50.0.0/16

# a specific SSH key
sshuttle --dns -e 'ssh -i ~/.ssh/my_key' -r azureuser@$JUMP_IP 10.0.0.0/16

# in the background, with a pid file so you can stop it
sshuttle --dns -D --pidfile=/tmp/sshuttle.pid -r azureuser@$JUMP_IP 10.0.0.0/16
kill $(cat /tmp/sshuttle.pid)
```

Use `-D` for the background and not `&`. With `&`, the `sudo` prompt loses the terminal and the command hangs or fails.

You will also see examples with `-N` and `-H`. `-N` asks the server which subnets it can route to, and `-H` collects hostnames from it and adds them to your `/etc/hosts`. I prefer to write the subnets explicitly, so I know what is going through the tunnel.

## Test it, but not with ping

`ping` won't work, even when the tunnel is fine. sshuttle forwards TCP sessions, plus DNS if you ask for it. It doesn't carry ICMP, and it only carries UDP with the `tproxy` method on Linux.

A port check with `nc -zv` can mislead you in the other direction. sshuttle accepts the connection on your side and then opens a new one from the jump host, so the check may report success for a port nobody is listening on. Use something that needs an answer from the other end:

```bash
ssh azureuser@10.0.1.4
curl -v http://10.0.1.4:8080
```

## Resolve private DNS names

This is the part that makes sshuttle worth it for private endpoints. With `--dns`, your DNS queries go to the resolver the jump host uses. If the VNet has the default Azure DNS and the private DNS zone is linked to it, a storage account with a private endpoint resolves to its private IP on your laptop too:

```bash
nslookup mystorageaccount.blob.core.windows.net
```

If you get a public IP, check the same name from the jump host. When it is wrong there as well, the problem is in Azure, and the usual cause is a [private DNS zone that isn't linked to the VNet](https://learn.microsoft.com/troubleshoot/azure/private-link/troubleshoot-private-endpoint-dns-resolution). When it is right there, look at your machine: browsers with DNS over HTTPS bypass the system resolver, and local caches keep old answers.

Remember that private endpoints have to be inside the ranges you passed to sshuttle. Resolving the name to 10.2.0.5 doesn't help if you only forwarded 10.0.0.0/16.

## Common errors

### The server side fails right after connecting

Check `python3 --version` on the jump host. Current sshuttle releases need 3.10 or newer, and RHEL 9 and its derivatives still ship 3.9 as the default. Use a newer image, or install a newer Python there and point to it with `--python`:

```bash
sshuttle --dns --python python3.12 -r azureuser@$JUMP_IP 10.0.0.0/16
```

### SSH times out

Your public IP probably changed. Home connections and hotel Wi-Fi do that. Update the rule:

```bash
az network nsg rule update \
  --resource-group $RG \
  --nsg-name nsg-jumphost \
  --name AllowSshFromMe \
  --source-address-prefixes $(curl -s https://api.ipify.org)/32
```

If the subnet has its own network security group, both have to allow the traffic.

### The tunnel is up but one host doesn't answer

Connections reach the target from the jump host's private IP, not from yours. Any network security group or host firewall in front of the target has to allow that address. SSH to the jump host and try the same connection from there, which tells you in a few seconds which side to look at.

### Your home network uses the same range

If your router hands out 10.0.0.x addresses and the VNet uses them as well, the two overlap. Forward only the smaller subnets you need, such as 10.0.1.0/24, or exclude your own with `-x`.

## Keep it small and temporary

A jump host is a door into your network, so treat it like one. Keep the SSH rule tied to known addresses, use keys and not passwords, give each person their own account, and patch the VM. When you are not using it, stop paying for compute:

```bash
az vm deallocate --resource-group $RG --name jumphost
```

The disk and the public IP are still billed while the VM is deallocated. If the lab is over, and only if this resource group has nothing else in it, delete everything:

```bash
az group delete --name $RG
```

## What changed from the original post

- The first version used a RHEL 9.1 image. Its default Python is too old for current sshuttle releases.
- It suggested testing with `ping`, which doesn't go through sshuttle.
- It didn't restrict who could reach port 22. If you created a VM from it, check your network security group now.

I use the same approach to reach private OpenShift clusters. The full setup is in [private ARO cluster with access via jump host](/private-aro-cluster-with-access-via-jumphost/). If you need something permanent for more people, I also wrote about [connecting to an ARO cluster with OpenVPN](/setup-a-vpn-connection-into-an-aro-cluster-with-openvpn/).
