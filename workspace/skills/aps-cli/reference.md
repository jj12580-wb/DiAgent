# APS CLI ↔ API Reference

Auth header (all except login): `Authorization: Bearer <access_token>`

网站根地址、账号、密码以 `~/.aps/config.json`（容器内 `/root/.aps/config.json`）为准。

## Auth

| CLI | Method | Path |
|---|---|---|
| `aps auth login`（无参数读配置） | POST | `/api/auth/oauth/token` |
| `aps auth refresh/whoami/logout/set-base-url/config` | local | `~/.aps/config.json` |

## Regions / Processes / Cells / Products / Changeover / CT

`aps regions list`、`aps processes list`、`aps cells list`、`aps products list` 等。

额外：`aps products details [--model-id]` → GET `/api/bomm/v1/model/model-details`

## Orders

| CLI | Method | Path |
|---|---|---|
| `aps orders list [--region-id] [--begin-time] [--end-time]` | POST | `/api/xmjl/erp/orders` |
| `aps orders create --order-id --model-code --model-id --quantity --end-time` | POST | `/api/xmjl/erp/app/order` |
| `aps orders update --json '...'` | PUT | `/api/xmjl/erp/order` |
| `aps orders delete <id>` | DELETE | `/api/xmjl/erp/order/{id}` |

## Kanban

| CLI | Method | Path |
|---|---|---|
| `aps kanban list [--page] [--size] [--keyword]` | POST | `/api/xmjl/precision/kanban/list` |

## Schedule

| CLI | Method/Proto | Path |
|---|---|---|
| `aps schedule current` | GET | `/api/v2/schedule` |
| `aps schedule create-plan -n ..` | POST | `/api/plan-manager/plan-record` |
| `aps schedule strategy` | GET | `/api/plan-manager/schedule-strategy` |
| `aps schedule set-strategy <planId> -n ..` | POST | `/api/plan-manager/schedule-instance` |
| `aps schedule input <planId>` | POST | `/api/plan-manager/schedule/input` |
| `aps schedule start -n ..` | 组合 | plan-record + instance + **input** |
| `aps schedule watch` | WSS | `/api/plan-manager/ws` |
| `aps schedule history` | GET | `/api/plan-manager/schedule-instance` |
| `aps schedule gantt/change-type/utilization/produce-cycle/material` | GET | 排产数据 |
| `aps schedule statistics/order-stats/shutdown-stats` | GET | 统计类 |
| `aps schedule save/publish` | POST | 保存/发布 |

**必须调用 `schedule/input`（或 `schedule start`）才会真正跑算法。**
