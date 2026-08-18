---
name: aps-cli
description: >-
  Use the aps Python CLI for APS APIs: regions, processes, cells, products/BOM,
  changeover, cycle time, orders, kanban, and full schedule (plan-record, strategy,
  input, watch, utilization, etc.). Apply when the user mentions APS, aps CLI,
  产线, 工艺, 设备, BOM, 换型, 节拍, 订单, 排产, or wants HTTP instead of curl.
---

# APS CLI Skill

在 DiAgent 容器里用 `shell` 执行 `aps`，不要用 curl/httpx 直打接口，不要编造 APS 数据。

登录配置在 `APS_CONFIG`（默认 `/root/.aps/config.json`），与网页设置页共用。不要把账号密码写进命令。

```bash
aps auth whoami
aps products list --model-code J2Y0508HH02902203901A
aps orders list --region-id 41
aps schedule current --region-id 41
```

**必须带子命令。** 不要执行 `aps schedule`、`aps orders`、`aps regions` 这类分组名本身。

不要反复 `aps --help`，不要反复读本文件。查产品用 `--model-code`；用户已经要求新增订单和排程时，视为已确认。

推荐少步路径：

```bash
aps auth whoami
aps products list --model-code <编码>
aps orders create --order-id <单号> --model-code <编码> --model-id <id> --quantity <n> --end-time <ms> --customer-account <客户>
aps schedule start -n <计划名> --region-id 41 --days 28
aps schedule watch --timeout 180 --until-done
aps schedule utilization <planId>
aps schedule statistics <planId>
```

然后立刻用中文出报告，停止调用工具。

## Safe defaults

1. 先读后写。查询用 list/whoami/current。
2. 创建、删除、开始排产等写操作先征得用户确认。
3. 把 CLI 的 JSON 原样作为依据，用中文总结给用户。
4. 若 auth 失败，执行一次 `aps auth login`（无参数，读配置文件）再重试。

## Schedule start (critical)

```bash
aps schedule start -n my-plan --region-id 41 --days 28
aps schedule watch --timeout 300
aps schedule utilization <planId>
aps schedule statistics <planId>
aps schedule produce-cycle <planId>
```

缺 **`schedule input`**（或 `schedule start`）不会跑算法。

## Orders

```bash
aps orders list --region-id 41
aps orders create --order-id X --model-code CODE --model-id 812 --quantity 10 --end-time <ms>
```

## Full mapping

See [reference.md](reference.md)。
