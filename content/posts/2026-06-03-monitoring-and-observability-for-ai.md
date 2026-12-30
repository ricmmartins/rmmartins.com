---
slug: "monitoring-and-observability-for-ai"
aliases:
  - "/2026/06/03/monitoring-and-observability-for-ai/"
translationKey: "monitoramento-e-observabilidade-para-ai"
title: "Monitoring and observability for AI: when the green dashboard lies"
description: "Healthy infra doesn't mean a working model. Model drift, GPU metrics, Azure OpenAI throttling, and the 6 dimensions of observability you need to cover."
date: 2026-06-03T10:00:00-04:00
lastmod: 2026-12-30T17:00:00-05:00
categories:
  - AI
  - Azure
tags:
  - ai
  - infrastructure
  - azure
  - monitoring
  - prometheus
  - grafana
  - opentelemetry
  - azure-openai
series:
  - "AI for Infrastructure Engineers"
---

Seventh post in the series. In the [previous one](/2026/05/30/mlops-model-lifecycle-for-infra-engineers/), we put models into production with CI/CD pipelines. Now: how do you know they're actually healthy?

**tl;dr**

- Infra health is not model health.
- Track GPU, token, application, and answer-quality signals together or you will miss regressions while every dashboard stays green.

## The silent failure

Your Azure OpenAI endpoint returns 200 OK on every request. Latency is normal, P95 under 800ms. CPU and memory within thresholds. Kubernetes shows healthy pods, no restarts. By every infra metric you trust, the system is perfect.

But the support tickets keep coming. Users report the chatbot "gives worse answers." Fluent but factually incorrect responses. Hallucinations are up, summarizations miss key points, code suggestions introduce subtle bugs.

You open the monitoring stack. Azure Monitor: green. Application Insights: green. Grafana: green. Every dashboard says "healthy" while the users are telling you the opposite.

The problem is a **quality regression**. A recently fine-tuned version answers worse than the one before it, and the complaints grew over two weeks as it took more of the traffic. No alert fired because you're monitoring **infrastructure** metrics, not **AI** metrics. Your observability stack was built for traditional workloads where "the server is up and responding" = "the system is working." In AI, a model can be running perfectly and still be **wrong**.

This often gets called *model drift*, but the distinction changes the fix. Drift is when the model stays the same and the world moves: new products, new vocabulary, different questions. Deployed weights don't get worse on their own. A regression comes from something you changed, such as the model version, the prompt, the retrieval index, or the content filter. You roll back a regression. For drift, you need new data, a refreshed index, or retraining.

## The 6 dimensions of AI observability

Traditional monitoring covers compute, network, and storage. Necessary but insufficient for AI.

| # | Dimension | What to monitor | Priority |
|---|-----------|----------------|----------|
| 1 | **Compute (GPU)** | Utilization, memory, temperature, ECC errors | P0 |
| 2 | **Cost** | GPU spend, tokens consumed, cost per inference | P0 |
| 3 | **Model** | Accuracy, drift, latency, error rates | P1 |
| 4 | **Security** | Prompt injection, data exfiltration, anomalous consumption | P1 |
| 5 | **Network** | InfiniBand health, cross-node latency, throughput | P2 |
| 6 | **Data** | Pipeline freshness, quality, ingestion failures | P2 |

**Infra ↔ AI translation:** Monitoring a web server means tracking CPU, memory, disk, and network. Monitoring an AI workload means doing that and watching output quality, spend, and abuse patterns at the same time. The model doesn't just consume resources. It can be wrong while every host metric looks fine.

Dimension 3 is the one that would have caught the story, and it needs its own pipeline. Keep a fixed set of questions with expected answers and run it on every change of model, prompt, or index, blocking the rollout if the score drops. In production, evaluate a small sample of real traffic and compare the score **by version**, because an overall average hides a bad canary while it has only 10% of the traffic. An automated evaluator (another model acting as judge) makes mistakes too, so check part of its scores against human review before you page anyone on it.

## GPU monitoring: the foundation

### DCGM Exporter on AKS

Check first whether the node pool already has an exporter. AKS [managed GPU node pools](https://learn.microsoft.com/azure/aks/aks-managed-gpu-nodes) come with DCGM Exporter, and a second one only adds load and duplicate series.

On the other node pools, NVIDIA DCGM Exporter runs as a DaemonSet (one pod per GPU node) and exposes metrics in Prometheus format:

```bash
# Add NVIDIA Helm repo
helm repo add nvidia https://nvidia.github.io/dcgm-exporter/helm-charts
helm repo update

# Install DCGM Exporter as DaemonSet on GPU nodes
helm install dcgm-exporter nvidia/dcgm-exporter \
  --namespace gpu-monitoring \
  --create-namespace \
  --set nodeSelector.agentpool=gpu \
  --set serviceMonitor.enabled=false \
  --set 'tolerations[0].key=sku' \
  --set 'tolerations[0].operator=Equal' \
  --set 'tolerations[0].value=gpu' \
  --set 'tolerations[0].effect=NoSchedule'
```

Two chart defaults get in the way here. The `ServiceMonitor` is on by default and uses the Prometheus Operator CRD, so the install fails on a cluster that doesn't have it. The default tolerations don't cover a GPU taint either: if your pool uses something like `sku=gpu:NoSchedule`, the DaemonSet installs without error and runs zero pods. Match the toleration to your own taint.

### Azure Managed Prometheus

This gives you the managed backend. It does not scrape every custom exporter you install.

```bash
# Enable Azure Monitor managed Prometheus
az aks update \
  --resource-group myResourceGroup \
  --name myAKSCluster \
  --enable-azure-monitor-metrics

# Verify it's enabled
az aks show \
  --resource-group myResourceGroup \
  --name myAKSCluster \
  --query "azureMonitorProfile.metrics.enabled"
```

For custom exporters such as DCGM, add a `PodMonitor` or `ServiceMonitor` so Azure Monitor knows what to scrape. The API group is Azure's own, [`azmonitoring.coreos.com/v1`](https://learn.microsoft.com/azure/azure-monitor/containers/prometheus-metrics-scrape-crd). The managed collector ignores objects created with the open-source `monitoring.coreos.com`:

```yaml
apiVersion: azmonitoring.coreos.com/v1
kind: PodMonitor
metadata:
  name: dcgm-exporter
  namespace: gpu-monitoring
spec:
  selector:
    matchLabels:
      app.kubernetes.io/name: dcgm-exporter
  podMetricsEndpoints:
    - port: metrics
      path: /metrics
      interval: 30s
```

Adjust the selector to match the labels your Helm release actually uses.

### GPU metrics and alert thresholds

These numbers are a starting point. Adjust them to your GPU model and workload.

| Metric | DCGM Name (4.9+) | Warning | Critical | Meaning |
|--------|-----------|---------|----------|---------|
| GPU Utilization | `DCGM_FI_DEV_GPU_UTIL_RATIO` | < 0.30 sustained | < 0.10 sustained | Possible wasted spend |
| GPU Memory Used | `DCGM_FI_DEV_FB_USED_BYTES` / (used + free) | > 85% | > 95% | OOM risk in training |
| GPU Temperature | `DCGM_FI_DEV_GPU_TEMP_CELSIUS` | > 78°C | > 83°C | Close to thermal throttling on many models |
| XID error | `DCGM_FI_DEV_XID_ERROR` | Any new code | 48, 79 | Uncorrectable memory error, GPU off the bus |
| Row remapping | `DCGM_FI_DEV_ROW_REMAP_FAILED` | | > 0 | Memory can no longer repair itself: drain and replace |

> **Check your version:** dcgm-exporter 4.9, released in November 2026, renamed the [default metrics](https://github.com/NVIDIA/dcgm-exporter/blob/main/etc/default-counters.csv). Up to 4.8 they are `DCGM_FI_DEV_GPU_UTIL` (0 to 100), `DCGM_FI_DEV_FB_USED` (in MiB), `DCGM_FI_DEV_GPU_TEMP`, and `DCGM_FI_DEV_XID_ERRORS`. Update both the name and the threshold in your alerts, because a metric that no longer exists raises no error. The same goes for `DCGM_FI_DEV_ECC_DBE_VOL_TOTAL`, common in ready-made alerts: it is commented out in the default list, so the alert never fires unless you enable it.

As Prometheus rules:

```yaml
groups:
  - name: gpu
    rules:
      # Skip servers that preallocate memory, such as vLLM
      - alert: GpuMemoryAlmostFull
        expr: |
          DCGM_FI_DEV_FB_USED_BYTES
            / (DCGM_FI_DEV_FB_USED_BYTES + DCGM_FI_DEV_FB_FREE_BYTES) > 0.95
        for: 10m
      # 48: uncorrectable ECC error; 79: GPU fell off the bus
      - alert: GpuFatalXid
        expr: DCGM_FI_DEV_XID_ERROR == 48 or DCGM_FI_DEV_XID_ERROR == 79
      # The GPU ran out of spare rows or failed to remap
      - alert: GpuRowRemapFailed
        expr: DCGM_FI_DEV_ROW_REMAP_FAILED > 0
      # Catches a renamed metric or a broken scrape
      - alert: GpuMetricsMissing
        expr: absent(DCGM_FI_DEV_GPU_UTIL_RATIO)
        for: 10m
```

Two of these mislead easily. An inference server such as vLLM reserves most of the GPU memory at startup, so usage above 90% is normal there; watch KV cache usage and the request queue instead. And the XID metric holds the **last** code seen, so it stays up after the problem is over. Codes such as 13 and 31 often come from the application, so don't replace hardware because of them alone.

> **Nuance:** GPU utilization measures the share of time with at least one kernel running, not how much of the chip was used. A small job can show 100%. And low utilization isn't always a problem. Latency-sensitive inference workloads intentionally keep utilization low to maintain fast responses. Check whether the workload optimizes for throughput (training: high utilization expected) or latency (inference: moderate is OK).

## Azure OpenAI monitoring

### Key metrics

| Metric | What it is | When to investigate |
|--------|-----------|---------------------|
| **TPM** (Tokens Per Minute) | Throughput against allocated capacity | > 80% sustained of limit |
| **RPM** (Requests Per Minute) | Individual calls regardless of tokens | Many small requests saturating before TPM |
| **TTFT** (Time to First Token) | Perceived latency for streaming | > 2 seconds (feels slow to the user) |
| **HTTP 429 Rate** | Throttling signal | > 1% sustained |

In Azure Monitor, these signals have [specific names](https://learn.microsoft.com/azure/foundry/openai/monitor-openai-reference): `ProcessedPromptTokens` and `GeneratedTokens` for tokens, `AzureOpenAIRequests` split by `StatusCode` for 429s, `AzureOpenAITimeToResponse` for time to first token when streaming, and `AzureOpenAIProvisionedManagedUtilizationV2` if you use provisioned throughput. The latency metrics may not show up for Standard deployments, so measure TTFT in the client too. That is also the only number that includes your own network and gateway.

```bash
az monitor metrics list \
  --resource "/subscriptions/<sub-id>/resourceGroups/myRG/providers/Microsoft.CognitiveServices/accounts/myAOAI" \
  --metrics AzureOpenAIRequests \
  --filter "StatusCode eq '429'" \
  --interval PT1M \
  --aggregation Total
```

Some 429s are expected when clients retry with backoff and respect `retry-after`. What matters is how many requests fail after the last retry.

**Infra ↔ AI translation:** TPM limits are like bandwidth throttling. RPM limits are like connection-rate limiting. Token budgets are the AI equivalent of data transfer quotas.

### Enable diagnostic logging

```bash
az monitor diagnostic-settings create \
  --resource "/subscriptions/<sub-id>/resourceGroups/myRG/providers/Microsoft.CognitiveServices/accounts/myAOAI" \
  --name "aoai-diagnostics" \
  --workspace "/subscriptions/<sub-id>/resourceGroups/myRG/providers/Microsoft.OperationalInsights/workspaces/myWorkspace" \
  --logs '[{"category":"RequestResponse","enabled":true},{"category":"AzureOpenAIRequestUsage","enabled":true},{"category":"Audit","enabled":true}]' \
  --metrics '[{"category":"AllMetrics","enabled":true}]'
```

> **Watch the volume:** High-request deployments can generate a lot of logs fast. Estimate volume from your own request rate, enabled diagnostic categories, and retention window before turning on RequestResponse logging broadly.

## Application-level observability

### OpenTelemetry for distributed tracing

`configure_azure_monitor()` reads the connection string from the `APPLICATIONINSIGHTS_CONNECTION_STRING` environment variable and fails without it. The token attributes follow the [OpenTelemetry conventions for generative AI](https://github.com/open-telemetry/semantic-conventions-genai), so tools that know them can read your traces.

Modern AI applications involve multiple services: API gateway, preprocessing, embedding, vector search, LLM inference, post-processing. OpenTelemetry follows a request through the entire pipeline:

```python
from azure.monitor.opentelemetry import configure_azure_monitor
from opentelemetry import trace

configure_azure_monitor()
tracer = trace.get_tracer("inference-pipeline")

def process_request(user_query):
    with tracer.start_as_current_span("inference-pipeline") as span:
        with tracer.start_as_current_span("generate-embedding"):
            embedding = embed(user_query)

        with tracer.start_as_current_span("vector-search"):
            context = search(embedding, top_k=5)

        with tracer.start_as_current_span("llm-inference") as llm_span:
            response = generate(user_query, context)
            llm_span.set_attribute("gen_ai.usage.input_tokens", response.usage.prompt_tokens)
            llm_span.set_attribute("gen_ai.usage.output_tokens", response.usage.completion_tokens)

        return response
```

### Custom metrics for AI

- **Inference latency percentiles** (P50, P95, P99): P50 = typical experience, P95/P99 = tail latency
- **Tokens per second**: LLM inference throughput. Dropping at the same load = longer prompts, memory pressure, or GPU throttling
- **Queue depth**: requests waiting for GPU. Growing with stable throughput = need to scale out
- **Cache hit rate**: for semantic caching. High hit rate = less latency and cost

### Structured logging (mandatory)

```python
import json
import logging
from datetime import datetime, timezone

class StructuredFormatter(logging.Formatter):
    def format(self, record):
        log_entry = {
            "timestamp": datetime.fromtimestamp(record.created, timezone.utc).isoformat(),
            "level": record.levelname,
            "message": record.getMessage(),
            "service": getattr(record, "service", "inference-api"),
            "model_version": getattr(record, "model_version", "unknown"),
            "request_id": getattr(record, "request_id", None),
            "tokens_used": getattr(record, "tokens_used", None),
            "latency_ms": getattr(record, "latency_ms", None),
        }
        if record.exc_info:
            log_entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(log_entry)
```

```python
handler = logging.StreamHandler()
handler.setFormatter(StructuredFormatter())
logger = logging.getLogger("inference")
logger.addHandler(handler)
logger.setLevel(logging.INFO)

logger.info("completion ok", extra={"model_version": "3", "request_id": "abc", "tokens_used": 812, "latency_ms": 640})
```

Leave prompts and answers out of this log by default. They can carry personal data, and logs usually have broader access and longer retention than the application's database.

Always log model version and deployment name with every trace and metric. When latency spikes 40% after a rollout, you need that correlation immediately.

## Further reading

- [Enable managed Prometheus and Container insights for AKS](https://learn.microsoft.com/azure/azure-monitor/containers/kubernetes-monitoring-enable?tabs=azure-cli)
- [Prometheus metrics in Azure Monitor](https://learn.microsoft.com/azure/azure-monitor/containers/container-insights-prometheus-integration)
- [Azure Monitor diagnostic settings](https://learn.microsoft.com/azure/azure-monitor/essentials/diagnostic-settings)
- [Enable Azure Monitor OpenTelemetry for Python](https://learn.microsoft.com/azure/azure-monitor/app/opentelemetry-enable?tabs=python)

## In the next post

With monitoring covering all 6 dimensions, we'll cover **security for AI**: prompt injection, data leakage, managed identities, private endpoints, and the threats your WAF won't catch.