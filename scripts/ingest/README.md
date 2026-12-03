# 自动摄取（ktx ingest 的最小对应物）

三步管线，把数据库表结构编译成可审阅的 cube yml 骨架。

```bash
cd scripts/ingest

# 1. 扫表结构 → _schema/<target>.json
python scan_schema.py --target mom      # 245 张业务表
python scan_schema.py --target wms      # 420 张（dwh_ods）

# 2. 关系推断 + 真库验证 → _schema/<target>.joins.json
python infer_joins.py --target mom --sample 1000
#   MOM: 217 个候选 → 133 对可用（many_to_one / one_to_many）
#   WMS: 0 对（ODS 表扁平，没有维度表可 join）

# 3. 生成 cube yml 骨架 → _generated/<target>_autogen.yml
python gen_cube_yml.py --target mom
#   200 个 cube / 2841 个 dimension / 40 个带 join
```

## 与 ktx 的对应

| ktx | 本项目 | 说明 |
|---|---|---|
| `_schema/*.yaml` | `_schema/*.json` | 表/列/类型/注释，自动生成 |
| `relationship-*.ts` | `infer_joins.py` | 命名约定找候选 + 真库验证基数 |
| `semantic-layer/<源>.yaml` | `_generated/<target>_autogen.yml` | 只有 dimension + join |
| `measures` | **不生成** | 聚合口径（sum/count/distinct）必须人写 |

## 关键设计

**1. measure 不自动生成**

`sum(quantity)` 和 `count(distinct order_id)` 都是"一个数"，但业务含义完全不同。
自动猜聚合口径必然出错——ktx 也是这个立场（"不自动发明业务指标"）。

**2. join 必须真库验证**

命名约定（`xxx_code` → `xxx` 表）只是**候选**，最终以真库验证为准：

- `match_rate < 50%` → 拒绝（不是同一个东西）
- `target_unique >= 98%` → `many_to_one`（目标端唯一，可安全 join）
- `target_unique <= 50%` → `one_to_many`（目标端大量重复，join 会放大行数）
- 中间地带 → `many_to_many`（慎用）

判定依据是「目标端在 join 列上是否唯一」，不是 join 后的行数比——目标端重复会让
join 笛卡尔放大，这种 join 挂到 cube 上会把指标算大。

**3. 产物隔离**

生成到 `cubes/_generated/`，与手写的 `mom.yml` / `wms.yml` 隔离。
审阅后手工合并，**不要直接让 Cube 加载 `_generated/`**（它没有 measures，且
SQL 是 `SELECT *`，性能不受控）。

## 已知限制

- **WMS 无 join 可推断**：`dwh_ods` 是扁平 ODS 层，表之间靠 `_30mi`/`_rt` 后缀区分
  同步频率，没有 `base_*` 这类维度表。WMS 的 join 需求（库存↔物料）在 cube 层
  已经手写，不需要自动推断。
- **不解析 ETL/视图**：只看 `BASE TABLE`，视图和物化视图跳过。
- **不做 LLM 打标**：列注释直接取数据库 `COLUMN_COMMENT`。要 LLM 补描述可以后续加
  （ktx 用 `generateObject` 单次调用，不是 agent 循环）。
