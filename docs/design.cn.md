# darwin-symbols — 设计说明

[English](design.md)

状态：设计已定型，尚未实现。Python >= 3.12。

---

## 1. 目标与边界

`darwin-symbols` 为下游 fetcher 的 `loop` 式迭代提供一张统一的扁平代码表，把"先抓一次代码表"简化为一次调用。本库只做三件事：

1. **统一 schema**：以 `type` 区分股票、ETF、指数、贵金属，覆盖沪深京、美股、港股。
2. **自管理本地缓存**：首次使用下载、过期刷新、跨进程加锁、失败降级。
3. **少量编译期常量**：项目自有的稳定参考代码，非第三方数据。

明确不在范围内：

- 行情/OHLCV 数据，历史价格存储。
- 任何打包的数据。wheel 与 sdist 只含代码与项目自有常量。
- v1 不含板块/行业/分类数据（延后到后续版本的独立 `classifications` 表；`stock_sw_level3` 明确排除）。
- 交易日历逻辑（归 `darwin-calendar`）。
- 写业务配置、抓取 HTML 页面。

### 设计驱动

| 驱动 | 结果 |
| --- | --- |
| loop 调用方要零前置步骤 | `get_symbols()` 内部实现缺失/过期即刷新 |
| 多个 fetcher 进程可能并发调用 | 跨进程文件锁 + 二次检查 |
| 数据权利归提供方 | 不打包数据；`source` 列保证可追溯 |
| 代码并非都可靠 | `list_date`/`delist_date` 只作参考，绝不自动过滤 |
| 少量稳定代码集是项目自有 | 编译为常量，不走缓存 |

---

## 2. 统一 schema

一张 `symbols` 表，一行一个标的。列定义：

| 列 | 类型 | 必填 | 含义 |
| --- | --- | --- | --- |
| `symbol` | str | 是 | 主键，源原生代码（`600000.SH`、`AAPL.US`、`100.DJIA`、`Au99.95`） |
| `region` | str | 是 | `cn` / `us` / `hk`；国际指数为源特定值 |
| `exchange` | str \| null | 否 | 交易所标签（`SSE`、`SZSE`、`BSE`、`NASDAQ`…），不适用时 null |
| `code` | str | 是 | 不含市场后缀的裸代码 |
| `type` | str | 是 | `stock` / `etf` / `index` / `commodity` |
| `name` | str | 否 | 显示名称，源语言 |
| `currency` | str \| null | 否 | `CNY` / `USD` / `HKD` |
| `list_date` | str \| null | 否 | 仅供参考，有值时为 `YYYYMMDD` |
| `delist_date` | str \| null | 否 | 仅供参考，有值时为 `YYYYMMDD` |
| `source` | str | 是 | `tickflow` / `nasdaq` / `static` |

schema 说明：

- `symbol` 刻意采用源原生代码。单一代码空间避免映射层；`code` 为需要裸代码的调用方保留。早期候选名 `canonical` 已弃用——只有一列代码时，"原始 vs 标准"的区分无从表达。
- `type` 是唯一判别字段。下游 loop 按 `type` 过滤，因此同形态的指数与股票代码（`000300.SH` vs `600000.SH`）可共存无冲突。
- `list_date` / `delist_date` 是尽力而为的参考值，**绝不隐式过滤**。做 point-in-time 的调用方须显式过滤，并接受已知的不完整性。
- `source` 是来源标记，不是质量等级。`static` 表示编译期常量；缓存行记录实际供数字段来自哪个源。

### 按类型的约定

| 类型 | symbol 格式 | region | exchange | 备注 |
| --- | --- | --- | --- | --- |
| `stock` | `600000.SH` / `AAPL.US` / `00700.HK` | cn/us/hk | 原生 | tickflow 完整提供 |
| `etf` | `510300.SH` | cn | 原生 | tickflow 完整提供 |
| `index`（国内） | `000300.SH` | cn | `SSE` / `SZSE` | 与股票同格式；旧配置的 `publisher` 映射到 `exchange` |
| `index`（国际） | `100.DJIA` | 源特定 | null | 保留 ftshare 伪代码，v1 不自建映射 |
| `commodity` | `Au99.95` | cn | `SGE` | 源中无市场后缀，原样解析 |

国内指数重复代码（`000300.SH` 与 `399300.SZ` 指同一指数）刻意保留，由 `exchange` 区分，不去重。

---

## 3. 编译期常量

这些是维护者自有的稳定配置值，来自 `darwin-fetch/scripts/conf`。它们**不是**第三方数据，不涉及数据许可问题。随库发布，无需网络。

| 旧文件 | 行数 | 是否纳入 | 映射 |
| --- | --- | --- | --- |
| `global_indexes.csv` | 16 | 是 | `type=index`，`symbol=alias`（`100.*`），`region` 按目标市场，`exchange=null`，`source=static` |
| `stock_index.csv` | 12 | 是 | `type=index`，`symbol=symbol`，`exchange=publisher`，`source=static` |
| `gold_code.csv` | 4 | 是 | `type=commodity`，`exchange=SGE`，`currency=CNY`，`source=static` |
| `stock_sw_level3.csv` | 347 | **否** | 按决策排除，板块数据延后 |
| `concept_boards.csv` | 478 | 否 | 动态数据，属未来 `classifications` 表 |
| `stock_calendar.csv` | 13162 | 否 | 归 `darwin-calendar` |
| `gold_code_old.csv` | 12 | 否 | 已被取代的旧文件 |

静态行无论缓存状态如何都并入查询结果，原样返回，刷新不会覆盖。

---

## 4. 缓存生命周期

### 4.1 位置与文件

```
<platformdirs.user_cache_dir("darwin-symbols")>/
    symbols.parquet        # 统一表，全部 type、全部 source
    manifest.json          # {version, as_of, sources, counts, schema_version}
    symbols.parquet.tmp    # 原子写入的临时文件
    .lock                  # 跨进程锁文件
```

不向已安装的包目录写入任何内容。缓存按用户隔离，在同一库版本的多个项目/venv 间共享。

### 4.2 触发

`get_symbols()` 每次调用都检查缓存：

- 不存在 → 刷新
- `as_of` 超过 `TTL_DAYS = 7` 天 → 刷新
- 否则 → 立即返回缓存 DataFrame，零网络

`update(force=True)` 绕过 TTL。`snapshot_info()` 只报告 `as_of`、来源、行数与缓存路径，不触发刷新。

### 4.3 刷新顺序

1. 获取跨进程锁（阻塞，带超时）。
2. 获取锁后**二次检查**缓存状态——等待期间可能有其他进程已完成刷新；若已新鲜则释放锁并返回。
3. 从 tickflow 下载基础行：
   - `universes.get("CN_Equity_A")`、`CN_ETF`、`HK_Equity`、`US_Equity`
   - `instruments.batch(...)` 补 `name`、`type`、`exchange`、`region`、`currency`，以及可用时的 `listing_date`（A 股 `ext`）
4. 从 Nasdaq Trader Symbol Directory 校正美股分类：
   - 下载 `nasdaqlisted.txt` 与 `otherlisted.txt`（管道分隔，跳过来尾 `File Creation Time` 行，剔除 `Test Issue=Y`）
   - `ETF=Y` → `etf`；`ETF=N` 且 `Security Name` 不含衍生品/优先股/存托凭证关键词 → `stock`；其余不纳入当前两类
   - 用 Nasdaq 分类结果整体替换 base 中的 `region=us` 行；`type`/`name`/`exchange` 以 Nasdaq 为准，仅沿用 tickflow 的 `list_date`，`source=nasdaq`
   - 目录缺失列或行数异常（<1000/文件）视为硬失败，**绝不回退到 tickflow 的错误美股分类**
5. 并入与缓存无关的静态常量（`source=static`）。
6. **写入前先校验**：核对列名/顺序/类型、type 枚举、`symbol` 唯一性。上游结构变化（列缺失、改名、类型改变）视为硬失败——绝不强行兼容或放行未知结构。
7. 仅当校验通过后：写 `symbols.parquet.tmp`，原子重命名为 `symbols.parquet`，最后写带新 `as_of` 的 `manifest.json`。**校验失败或拉取失败时不触碰任何文件**——尤其 manifest 的 `as_of` 不得在数据未写入时推进，否则缓存会"看起来新、实际旧"。
8. 释放锁，返回新表。

### 4.4 失败与降级

| 情形 | 行为 |
| --- | --- |
| 拉取失败（任意源报错、超时、响应格式异常） | 不写缓存；返回旧缓存并发出 `RuntimeWarning`，告警包含源错误信息 |
| **上游结构变化**（列缺失/改名/类型改变） | **不写缓存；`RuntimeWarning` 指明异常列；旧缓存原样返回** |
| 刷新失败且无缓存 | 抛出 `SymbolsCacheError`，携带原始异常 |
| 锁超时 | 抛出 `SymbolsLockError`，不返回半成品数据 |
| 单个源失败 | tickflow 或 Nasdaq 任一失败均不写缓存、返回旧缓存并告警（Nasdaq 失败不能降级为 tickflow 的错误美股分类） |

**原子性不变式：** 刷新要么同时替换 `symbols.parquet` 与 `manifest.json`，要么两者都不碰。失败绝不产生半成品或"看起来更新过"的缓存。部分刷新优于整体失败，但 manifest 必须如实记录贡献来源，便于调用方判断可用性。

### 4.5 TTL 依据

7 天在市场级代码变动频率（IPO、退市较稀少）与网络成本、提供方限流之间取得平衡。该值为模块级常量，通过 `update(force=True)` 覆盖，不引入环境变量，保持公开接口精简。

---

## 5. 数据源接入

### tickflow（基础）

- SDK `tickflow`，通过 `TickFlow.free()` 使用免费服务，无需 API key。
- 覆盖 SH/SZ/BJ/US/HK；原生 `symbol` 格式与本 schema 一致。
- 提供 `code`、`exchange`、`region`、`name`、`type`，以及 A 股 `ext.listing_date`。
- 限制：美股/港股 `ext` 无上市日期；所有源均无 `delist_date`。

### Nasdaq Trader Symbol Directory（美股分类权威）

- 两个管道分隔文件：`nasdaqlisted.txt`（`Symbol|Security Name|Market Category|Test Issue|...|ETF|NextShares`）与 `otherlisted.txt`（`ACT Symbol|Security Name|Exchange|...|ETF|...|Test Issue|NASDAQ Symbol`），末行 `File Creation Time: ...` 跳过。
- 免费、匿名、无需 key、每交易日更新；是 tickflow / ohlcvault / 东财美股代码的上游一手来源。
- `ETF=Y` → `etf`；`ETF=N` 且 `Security Name` 单词边界正则不命中 `warrant(s)/unit(s)/preferred/right(s)/depositary/note(s)/debenture(s)/when issued` → `stock`；`Test Issue=Y` 及衍生品排除在当前两类之外。
- 交易所映射：`nasdaqlisted` → `XNAS`；`otherlisted` 的 `N/P/A/Z` → `XNYS/ARCX/XASE/BATS`，未知码原样保留。
- 每个文件 <1000 行视为截断，抛 `SymbolsSourceError` 并保持旧缓存。

实测（2026-12-25）：美股 11,495 行（`stock` 5,610 / `etf` 5,885）；与 tickflow 基础行及 32 条静态常量合并后共 21,709 行（`stock` 14,055 / `etf` 7,622 / `index` 28 / `commodity` 4）。`SPY.US`/`QQQ.US`/`AAA.US` 均为 `etf`，`AAPL.US` 为 `stock`。

### 法律边界

tickflow 的 MIT 许可覆盖 SDK 代码，不覆盖其 API 返回的数据。本库是技术客户端：不打包、不转售、不再分发提供方数据。数据权利归提供方，使用者须遵守各自现行条款。README 顶部有醒目声明，并保留条款变更时同步更新文档的维护提示。

---

## 6. 公开 API 契约

| 函数 | 契约 |
| --- | --- |
| `get_symbols(region=None, exchange=None, type=None, symbol=None) -> DataFrame` | 过滤条件为「与」关系；缺失/过期则刷新；返回副本 |
| `lookup(raw, source=None) -> str \| None` | 将各源代码归一化为 `symbol`；使用缓存 |
| `snapshot_info() -> dict` | `{as_of, sources, counts, cache_path}`；绝不刷新 |
| `update(force=False) -> dict` | 加锁刷新，返回 manifest |
| `get_static_codes(type=None) -> DataFrame` | 仅返回编译期常量；零网络、零缓存 |

CLI：`darwin-symbols status`、`darwin-symbols update [--force]`。

异常：`SymbolsCacheError`、`SymbolsLockError`、`SymbolsSourceError`，均为 `DarwinSymbolsError` 子类，携带上下文（源、操作）。

---

## 7. 测试计划

快速、离线、独立的测试是必须的。

| 领域 | 测试内容 |
| --- | --- |
| schema | 列名/顺序/类型；`symbol` 唯一；type 枚举；静态行存在 |
| 过滤 | 各过滤条件及组合；空结果；副本语义（修改不影响缓存） |
| 缓存命中 | 新鲜时零网络；`as_of` 生效 |
| 缺失/过期 | 触发下载；Nasdaq 覆盖美股分类；刷新后静态行仍在 |
| 加锁 | 二次检查避免重复下载；锁超时抛错 |
| 降级 | 旧缓存回退并告警；无缓存抛错；单源失败记录部分来源 |
| 结构变化 | 上游列缺失/改名/类型改变 → `RuntimeWarning`，缓存文件与 `as_of` 均不变 |
| 原子性 | 写入中断时旧缓存完好；`as_of` 绝不在数据未写入时推进 |
| 静态代码 | 三个旧文件完整映射；无 `stock_sw_level3` 行 |
| CLI | `status`、`update`、`update --force` 的输出与退出码 |
| 契约 | UTF-8/LF；公开 API docstring；wheel 中无打包数据 |

真实源测试为可选，标记 `live`，默认不运行。

---

## 8. 后续工作（v1 不含）

- `classifications` 表：概念板块、行业分类，以 `symbol` 关联，含 `scheme`、`value` 列；一对多，不污染扁平 `symbols` 表。
- 若日后确需统一代码，可增加按源的别名（新增 `source_symbols` 列，不改 `symbol`）。
- 若历史 universe 查询被证明必要，再做按日期归档的快照；明确不在当前范围内。

---

## 9. 实施顺序

1. 确认 Nasdaq Symbol Directory 字段与交易所码（2026-12-25 完成）。
2. `pyproject.toml` + 包骨架（`uv_build`、src layout、`platformdirs`、`pandas`、`pyarrow`、`tickflow`）。
3. 静态常量模块 + 测试。
4. schema + 归一化/合并模块 + 测试。
5. 缓存模块（锁、TTL、原子写、降级）+ 测试。
6. 公开 API + CLI + 测试。
7. wheel/sdist 数据泄漏检查；README 与设计文档终稿。
