---
slug: "deploying-an-application-on-openshift-local-a-beginners-guide"
title: "OpenShift Local: install it and deploy your first app"
description: "Run OpenShift on your laptop with OpenShift Local (CRC): requirements, installation, deploying an app from Git and from YAML, and fixes for common errors."
date: 2023-12-08T10:00:00-04:00
lastmod: 2026-12-29T15:00:00-05:00
categories:
  - OpenShift
tags:
  - OpenShift
  - Kubernetes
  - Containers
  - Red Hat
  - Local Development
aliases:
  - "/2023/12/08/deploying-an-application-on-openshift-local-a-beginners-guide/"
---

OpenShift Local runs a single-node OpenShift cluster in a VM on your own machine. You install one binary (`crc`), run `crc setup` and `crc start`, and you have a real API server, web console, internal registry, and routes to deploy against, with no cloud bill.

This guide covers the installation and two ways to deploy an application: straight from a Git repository, and with a YAML manifest you can keep in version control. I first wrote it in December 2023 for OpenShift 4.14 and revised it in December 2026 against the documentation for [CRC 2.66.0](https://github.com/crc-org/crc/releases/tag/v2.66.0), which ships OpenShift 5.0.3.

If you already have a cluster and only want the deployment part, skip to [deploying from Git](#deploy-an-application-from-git) or [deploying with YAML](#openshift-deployment-yaml-example).

## What you need to run OpenShift locally

The [CRC documentation](https://crc.dev/docs/installing/) lists these minimums for the OpenShift preset:

| Resource | Minimum |
| --- | --- |
| CPU | 4 physical cores |
| Free memory | 10.5 GB |
| Disk | 35 GB |
| Windows | Windows 11, fully updated, not Home edition |
| macOS | macOS 15 Sequoia or later |
| Linux | RHEL, CentOS, or a recent Fedora |

Look at the memory line again: that is free memory, before your browser and IDE take their share. On a 16 GB laptop the cluster will start, but there is little room left for your workloads. I would plan on 32 GB if you want to use it every day.

Two more limits to know before you download anything. Nested virtualization is not supported, so don't plan on running it inside another VM. Ubuntu and Debian are not officially supported either; people do run it there, but you may have to configure the host yourself.

You also need a free Red Hat account to get a pull secret, which the cluster uses to download its images.

If your machine can't handle this, the MicroShift preset asks for 2 cores and 4 GB of free memory. It has no web console, and this guide assumes the full OpenShift preset.

## Install OpenShift Local

Download the installer for your operating system and copy your pull secret from the [Red Hat console](https://console.redhat.com/openshift/create/local). On Windows and macOS, run the guided installer. On Linux, extract the archive and put the `crc` binary somewhere in your `PATH`:

```bash
sudo dnf install libvirt NetworkManager
tar xvf crc-linux-amd64.tar.xz
mkdir -p ~/bin
cp crc-linux-*-amd64/crc ~/bin/
export PATH=$PATH:$HOME/bin
```

Then prepare the host. Run this as your normal user, not as root or from an administrator shell. It asks for elevation when it needs it, and downloads a bundle of several gigabytes:

```bash
crc setup
```

If you have memory to spare, give the VM more than the default before the first start. The value is in MiB:

```bash
crc config set memory 16384
crc config set cpus 6
```

Start the cluster and paste the pull secret when it asks:

```bash
crc start
```

Disconnect from any VPN first. CRC sets up its own DNS entries for the cluster, and the documentation warns that a VPN can get in the way.

When it finishes, get the credentials and open the console:

```bash
crc console --credentials
crc console
```

![OpenShift web console running on OpenShift Local](/images/openshift-local/openshift-local-console.webp)

The screenshot is from OpenShift 4.14, so the console you see will look a little different.

## Log in with the oc CLI

You don't need to install `oc` separately. CRC keeps a copy that matches the cluster version, and this command prints what you need to run to add it to your `PATH`:

```bash
crc oc-env
```

On Linux and macOS you can do it in one step with `eval $(crc oc-env)`. In PowerShell, use `crc oc-env --shell powershell | Invoke-Expression`.

Log in as `developer`, using the password shown by `crc console --credentials`:

```bash
oc login -u developer https://api.crc.testing:6443
```

Keep `kubeadmin` for administrative tasks. Deploying as a regular user is closer to what you will have on a shared cluster, and it exposes permission problems early.

## Deploy an application from Git

Create a project, which is a Kubernetes namespace with some OpenShift additions around access and defaults:

```bash
oc new-project my-php-project
```

Now point `oc new-app` at a repository. I'm using a [small PHP application](https://github.com/ricmmartins/aro-demo-dryrun) I keep for demos:

```bash
oc new-app php~https://github.com/ricmmartins/aro-demo-dryrun.git
```

The `php~` prefix tells OpenShift which builder image to use. If you leave it out, `oc` tries to [detect the language](https://docs.redhat.com/en/documentation/openshift_container_platform/5.0/html/building_applications/creating-applications) from the files in the repository, and for PHP it looks for `index.php` or `composer.json`. I prefer to be explicit because the command keeps working if the repository layout changes.

There is no Dockerfile in that repository. OpenShift uses Source-to-Image (S2I): it takes the builder image, adds your code, pushes the result to the internal registry, and rolls it out. Follow the build:

```bash
oc logs -f buildconfig/aro-demo-dryrun
```

Then check that the rollout finished:

```bash
oc rollout status deployment/aro-demo-dryrun
oc get pods
```

At this point the application only answers inside the cluster. A route gives it a hostname you can open in a browser:

```bash
oc expose service/aro-demo-dryrun
oc get route aro-demo-dryrun
```

On OpenShift Local, routes follow the pattern `<name>-<project>.apps-crc.testing`, so this one is `http://aro-demo-dryrun-my-php-project.apps-crc.testing`.

![Sample PHP application running on OpenShift Local](/images/openshift-local/php-app-openshift-local.webp)

## OpenShift deployment YAML example

`oc new-app` is quick, but it leaves you with objects nobody reviewed. For anything you intend to keep, write the manifest. This one creates a page, a Deployment, a Service, and a Route with TLS:

```yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: hello-content
data:
  index.html: |
    <h1>Hello from OpenShift Local</h1>
---
apiVersion: apps/v1
kind: Deployment
metadata:
  name: hello
  labels:
    app: hello
spec:
  replicas: 1
  selector:
    matchLabels:
      app: hello
  template:
    metadata:
      labels:
        app: hello
    spec:
      securityContext:
        runAsNonRoot: true
        seccompProfile:
          type: RuntimeDefault
      containers:
        - name: httpd
          image: registry.access.redhat.com/ubi9/httpd-24:latest
          ports:
            - containerPort: 8080
          securityContext:
            allowPrivilegeEscalation: false
            capabilities:
              drop: ["ALL"]
          resources:
            requests:
              cpu: 50m
              memory: 64Mi
            limits:
              memory: 256Mi
          readinessProbe:
            httpGet:
              path: /
              port: 8080
          volumeMounts:
            - name: content
              mountPath: /var/www/html
      volumes:
        - name: content
          configMap:
            name: hello-content
---
apiVersion: v1
kind: Service
metadata:
  name: hello
spec:
  selector:
    app: hello
  ports:
    - port: 8080
      targetPort: 8080
---
apiVersion: route.openshift.io/v1
kind: Route
metadata:
  name: hello
spec:
  to:
    kind: Service
    name: hello
  port:
    targetPort: 8080
  tls:
    termination: edge
    insecureEdgeTerminationPolicy: Redirect
```

Save it as `hello.yaml` and apply it:

```bash
oc apply -f hello.yaml
oc rollout status deployment/hello
oc get route hello
```

The browser will complain about the certificate because the local cluster signs its own. That is expected here.

Two details in that file cause most of the "it works on Docker but not on OpenShift" reports. The container listens on 8080 because it can't bind to a port below 1024 without extra privileges. And there is no `runAsUser`, on purpose: OpenShift's default security policy assigns a random user ID from a range that belongs to the project, and a pod that asks for a specific ID outside that range is rejected.

Use a `Deployment`, too. Older tutorials use `DeploymentConfig`, an OpenShift-specific object that is deprecated.

## Common errors and how to fix them

### The build fails or stays pending

Read the events before anything else, since they usually name the cause:

```bash
oc get events --sort-by=.lastTimestamp
oc describe pod <pod-name>
```

`ImagePullBackOff` normally means the pull secret is missing or wrong, or the download timed out. `Insufficient memory` or `Insufficient cpu` means the VM is full. Stop the cluster, raise the limits, and start it again:

```bash
crc stop
crc config set memory 16384
crc start
```

### The pod crashes with "permission denied"

The image probably expects to run as root or as a fixed user. That happens with many public images, including the default `nginx`. Use one built for arbitrary user IDs, such as Red Hat's UBI images or `nginxinc/nginx-unprivileged`, or fix the file permissions in your own Dockerfile by giving group 0 write access to the directories the application uses.

### oc says "connection refused"

`oc` may be pointing at another cluster, which is common if you also use Docker Desktop or minikube. Check the current context and log in again:

```bash
oc config current-context
oc login -u developer https://api.crc.testing:6443
```

### crc start fails after an upgrade

An existing VM can't be upgraded to a newer OpenShift version. Save what you need, delete the instance, and create it again:

```bash
crc delete
crc setup
crc start
```

This is also why your manifests should live in Git and not only in the cluster.

### Metrics are missing from the console

Cluster monitoring is off by default to save memory. To turn it on, the documentation recommends at least 14 GiB for the VM:

```bash
crc config set memory 14336
crc config set enable-cluster-monitoring true
crc stop
crc start
```

You can't switch it off again without deleting the instance.

## Stop or remove the cluster

`crc stop` shuts down the VM and keeps your projects. `crc delete` removes everything, including your applications.

## OpenShift Local, MicroShift, or OKD?

OpenShift Local with the default preset is the closest you will get to a production cluster on a laptop, including the console and the security defaults, so start there. MicroShift is meant for small edge devices and makes sense if you only need to run workloads with less memory. OKD is the community distribution and doesn't need a Red Hat subscription; CRC has a preset for it as well. Minishift only covers OpenShift 3, so ignore any tutorial that starts with it.

None of them is meant for production. A single-node VM won't show you how your application behaves during a node drain or a zone failure, and it won't tell you much about performance.

## From your laptop to a real cluster

The manifest above works on a managed cluster with small changes: the route hostname, the certificate, resource requests based on real usage, and more than one replica. If your target is Azure Red Hat OpenShift, start with the [prerequisites checklist for an ARO cluster](/prerequisites-checklist-to-deploy-aro-cluster/). From there, I have written about [reaching a private cluster through a jump host](/private-aro-cluster-with-access-via-jumphost/) and [putting Azure Front Door in front of ARO](/azure-front-door-with-aro-azure-red-hat-openshift/).
