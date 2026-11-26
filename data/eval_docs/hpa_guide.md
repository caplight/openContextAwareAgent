# Kubernetes Horizontal Pod Autoscaler (HPA) 指南

## 概述

Horizontal Pod Autoscaler（HPA）根据观察到的 CPU 利用率、内存使用量或自定义指标，自动扩缩 Deployment、ReplicaSet 或 StatefulSet 中的 Pod 数量。

## 工作原理

HPA 的控制循环周期默认是 15 秒（由 kube-controller-manager 的 `--horizontal-pod-autoscaler-sync-period` 参数控制）。

在每个周期内，HPA 通过 Metrics Server 查询指标，计算目标副本数：

```
期望副本数 = ceil(当前副本数 × (当前指标值 / 目标指标值))
```

例如，如果当前副本数为 3，当前 CPU 利用率为 60%，目标 CPU 利用率为 50%，则期望副本数为 `ceil(3 × 60/50) = ceil(3.6) = 4`。

## 常见问题与排查

### 1. HPA 不扩缩

最常见的原因是 Metrics Server 未安装或未运行。检查命令：

```bash
kubectl get --raw /apis/metrics.k8s.io/v1beta1 | jq .
```

如果返回 404 或 connection refused，说明 Metrics Server 没有正确部署。

### 2. 冷却期（Cooldown）

HPA 有默认的扩缩容冷却期：
- 扩容冷却：默认 3 分钟（`--horizontal-pod-autoscaler-downscale-stabilization` 相关）
- 缩容冷却：默认 5 分钟

这意味着即使指标剧烈波动，Pod 数量也不会立即变化，避免抖动。

### 3. 自定义指标

对于 CPU/内存以外的指标（如 QPS、队列长度），需要部署 Prometheus Adapter 或自定义 Metrics Adapter，将 Prometheus 指标暴露给 HPA。

## 最佳实践

- 为所有关键工作负载配置 HPA，设置合理的资源 requests（HPA 基于 requests 计算利用率百分比）
- 避免在扩缩容冷却期内频繁修改 HPA 配置
- 使用 `kubectl describe hpa <name>` 查看 HPA 的实时状态和事件
