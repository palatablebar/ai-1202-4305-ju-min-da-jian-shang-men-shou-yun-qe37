# 居民大件上门收运接口与数据说明

街区收运调度员查询居民旧物上门收运单时，使用 `POST /api/find-pickup`。可以在调用之前查看 `GET /healthz` 和 `GET /routes`。

## 查询契约

```json
{
  "at": 1796176800,
  "request": "replay-normal",
  "query": "约 拉旧家具",
  "facts": {
    "floor": 3,
    "has_lift": false,
    "weight_kg": 75.0,
    "volume_l": 360,
    "distance_km": 3.5,
    "kerb_ok": false
  },
  "limit": 6
}
```

`request` 是同一身份下的幂等键。`at` 使用 UTC Unix 秒，省略时取当前时间。`limit` 范围为 1 至 20。已验证身份可通过 `follows` 指向自己的上一条请求，查询词「还有呢」会沿用原问题，并读取当前词典、目录与授权。相同请求键不能用于不同的输入。批量查询发送到 `POST /api/find-pickup/batch`，请求体为 `{"queries":[...]}`，最多 24 条，整批使用同一个发布版号。

| 请求字段 | JSON 类型 | 示例 |
|---|---|---|
| `floor` | 整数 | `3` |
| `has_lift` | 布尔 | `false` |
| `weight_kg` | 数值 | `75.0` |
| `volume_l` | 整数 | `360` |
| `distance_km` | 数值 | `3.5` |
| `kerb_ok` | 布尔 | `false` |

查询也接受 ` 楼层=值`，可直接提供 `floor`。同一字段在两处给值时必须一致。

## 写入和发布

| 路由 | 关键字段 | 处理 |
|---|---|---|
| `POST /api/import` | `batch`, `rows` | 暂存待发布记录，返回通过数与隔离行。 |
| `POST /api/publish` | `expected`, `batch` 或 `aliases` | 对发布头做版本比较，生成新快照。 |
| `POST /api/rollback` | `expected`, `target` | 保留持续撤回标记与缩小后的授权范围；回滚生成新的版号，旧版班次的 `opens/closes` 重新成为承诺边界。 |
| `POST /api/signals` | `event`, `target`, `kind`, `revision`, `at`, `data` | 按目标修订号写入实时事件，重试使用原事件键。 |
| `GET /api/state` | 操作员身份 | 查看版本历史和近期响应汇总。 |

发布响应的 `impact` 下用 `dispatch_capacity` 展示本版业务目录，`route_capacity_loss` 标出回退后收缩的班次能力（例如旧班次提前收车导致的工作分钟损失）。运行状态的 `traffic.en_route_trucks` 汇总近期查询中实际出具的结果和拒绝原因。

来源行具有 `key`、`revision`、`label`、`body`、`market`、`group`、`opens`、`closes`、`audience`、`tags` 和领域专用的 `fields`。词典条目包括 `term`、`target`、`locale`、`from`、`until` 与 `priority`。增量撤单只提交 `key`、`revision` 和 `withdraw: true`。时间窗口采用左闭右开。

### 班表回滚后的时窗承诺

回滚把活动版切回旧快照（版号仍递增，`serving_editions.source` 为 `restore:<target>`），查询入口不变，调度员用**新的 `request` 键**查询回滚后可承诺的上门时窗。裁决按旧版班次的 `closes` 收口：

- 错版期间已写入的 `reservation` 事件绑定的是新版对象修订号；回滚后折叠视图仍按稳定来源键 `key` 把这些在途预约挂到同一车次班次上，占用其时段。新承诺的作业区间与预约区间相交时，开工时刻顺延到该预约的闭区间之后；若顺延导致完工越过旧版 `closes`，该班次以 `LOADING_EXCEEDS_PICKUP_WINDOW` 排除，行内 `details.occupied_slots` 给出占用证据。
- 已 `block`（封车）的班次在可见性阶段即移出稀疏召回集合；已 `withdraw`（撤回）的班次由跨回滚保留的墓碑保证不复活。二者都不会进入多路召回或时窗排序。
- 回滚后用**原 `request` 键与原输入**重试时，服务返回 `409 EDITION_ADVANCED`，响应 `details` 含 `reason=SCHEDULE_VERSION_CHANGED`、`receipt_edition`、当前 `edition`、`rollback_from` 与 `restored_from`；`served_requests` 中已签发的回执保持原版号与原文，不被覆盖。输入指纹不同仍按 `REQUEST_ID_CONFLICT` 处理。

## 检索与响应

本服务使用 `稀疏 TF-IDF 余弦` 文本检索和 `anchor` 辅助路径。每路先确定名次，再加总 `1 / (28 + rank)`。无权限和已停用记录不进入倒排集合。授权变动以当前时间和请求时间中较晚的时间核验，特征观测仍读取请求时点。每个返回结果附业务判定理由、来源和对象修订号。`metrics.considered` 等于 `eligible + withheld`，`rendered` 受结果数量上限约束。

`status=insufficient_evidence` 表示没有可返回的业务结果。常见请求错误包括 `OBJECT_REQUIRED`、`REQUEST_ID_CONFLICT`、`EDITION_ADVANCED`。写请求和读取发布状态要求配置的操作员令牌，匿名查询只能使用读者权限，不能承接其他查询的会话上下文。
