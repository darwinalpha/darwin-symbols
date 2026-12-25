# darwin-symbols

[English](https://github.com/darwinalpha/darwin-symbols/blob/main/README.md)

> **数据声明 — 使用前请阅读。** 本包**不包含任何行情数据**。首次使用时，它会从第三方数据源下载代码表并存入本地缓存，超过 7 天后自动刷新。本包不打包、不转售、不再分发任何数据提供方的数据。所有数据权利归各提供方所有，使用者须自行遵守其服务条款。详见[数据来源与法律声明](#5-数据来源与法律声明)。

Darwin 数据工具集的轻量缓存式代码表库。一张扁平表覆盖沪深京、美股、港股的股票、ETF、指数与贵金属，专为 `loop` 式迭代设计，调用前无需任何准备步骤。

- **统一结构，四类区分。** `type` 区分 `stock` / `etf` / `index` / `commodity`。`000300.SH`（指数）与 `600000.SH`（股票）共用同一代码格式、同一张表。
- **本地缓存，自动修复。** 缓存缺失或超过 7 天时，首次调用触发自动刷新，跨进程加锁；刷新失败降级使用旧缓存。默认数据源无需 API key。
- **内置少量静态常量。** 一组稳定参考代码（国内/国际指数、黄金现货）编译入库——这些是项目自有常量，不是第三方数据。
- **零前置步骤。** 不再需要"先抓一次代码表"，调用方直接进入 `get_symbols()`。

```bash
pip install darwin-symbols
```

Python >= 3.12。

---

## 1. 快速上手

```python
from darwin_symbols import get_symbols

# 首次调用：缺失/过期则下载并缓存；后续调用：命中缓存
df = get_symbols(region="cn", type="stock")
for symbol in df["symbol"]:
    ...  # 直接送入抓取 loop

indexes = get_symbols(type="index")          # 国内 + 国际指数
gold = get_symbols(type="commodity")         # Au99.95、Au99.99 等
```

```bash
darwin-symbols update          # 立即强制刷新
darwin-symbols status          # 查看 as_of、来源、行数
```

---

## 2. 数据结构

一张扁平 `symbols` 表，一行一个标的。

| 字段 | 含义 | 示例 |
| --- | --- | --- |
| `symbol` | 主键，源原生代码 | `600000.SH`、`AAPL.US`、`100.DJIA` |
| `region` | `cn` / `us` / `hk`（国际指数为源特定值） | `cn` |
| `exchange` | 交易所标签，不适用时为 null | `SSE` |
| `code` | 不含后缀的裸代码 | `600000` |
| `type` | `stock` / `etf` / `index` / `commodity` | `stock` |
| `name` | 显示名称 | `浦发银行` |
| `currency` | `CNY` / `USD` / `HKD` | `CNY` |
| `list_date` | 仅供参考，可空 | `19991110` |
| `delist_date` | 仅供参考，可空 | null |
| `source` | `tickflow` / `nasdaq` / `static` | `tickflow` |

**美股分类口径**：tickflow 把所有美股（含 ETF、warrant、unit、优先股）都标为 `stock`，因此美股 `type` 由 Nasdaq Trader Symbol Directory 的官方 `ETF` 列与 `Security Name` 校正：`ETF=Y` → `etf`，`ETF=N` 且非衍生品 → `stock`，其余（Test Issue、warrant/unit/preferred/right/depositary/notes/debenture）不纳入当前两类。美股行统一 `source=nasdaq`，`list_date` 若 tickflow 有值则沿用。

`list_date` 与 `delist_date` 是尽力而为的参考值。`get_symbols()` **默认不按它们过滤**——静默过滤会引入幸存者偏差，由调用方显式决定。

---

## 3. 公开 API

| 函数 | 返回 |
| --- | --- |
| `get_symbols(region=None, exchange=None, type=None, symbol=None)` | 缓存中的 `DataFrame`（缺失/过期则刷新） |
| `lookup(raw, source=None)` | `symbol` 或 `None`；归一化各源代码 |
| `snapshot_info()` | `{as_of, sources, counts, cache_path}` |
| `update(force=False)` | 刷新缓存；`force=True` 忽略 TTL |
| `get_static_codes(type=None)` | 仅返回内置常量，零网络 |

---

## 4. 缓存生命周期

1. `get_symbols()` 读取 `platformdirs.user_cache_dir("darwin-symbols")`。
2. 缓存缺失或 `as_of` 超过 7 天 → 获取跨进程文件锁 → 二次检查（避免重复下载）→ 下载 → 归一化 → 合并 → **校验 schema** → 原子写入（`parquet` + `manifest.json`）→ 释放锁。
3. 拉取失败或**上游结构变化** → **不写缓存**，返回旧数据并告警（无缓存则抛异常）。`as_of` 只在数据文件真正替换后才推进。
4. 每行的 `source` 字段使来源可追溯。

完整契约与测试计划见[设计文档](docs/design.cn.md)。

---

## 5. 数据来源与法律声明

| 来源 | 角色 | 许可 / 条款 |
| --- | --- | --- |
| [tickflow](https://github.com/tickflow-org/tickflow) | 基础行：CN/US/HK 代码与 `list_date`；US 的 `type` 不作为分类依据 | SDK 为 MIT，免费服务无需注册。**MIT 只覆盖 SDK 代码，不覆盖 API 返回的数据。** 数据权利归提供方所有。 |
| [Nasdaq Trader Symbol Directory](https://www.nasdaqtrader.com/trader.aspx?id=symboldirdefs) | 美股分类权威层：`nasdaqlisted.txt` + `otherlisted.txt`，按 `ETF` 与 `Security Name` 决定 `stock` / `etf` | 免费、匿名、每交易日更新，无 API key；站点声明偏个人/非商业用途，内部自用与本地缓存无问题，对外再分发需法务确认。 |
| 项目自有常量 | 国内/国际指数、黄金现货 | 来自维护者自有配置的静态代码，不涉及第三方数据。 |

本库是**技术客户端**，不是数据许可方。它不打包、不再分发提供方数据，也不对数据准确性、完整性或适用性作任何保证。使用者须自行审阅并遵守各提供方现行条款；条款可能变更，本文档将同步更新。若某提供方的条款禁止本文所述用法，请停止使用该来源。

---

## 6. 约定

- UTF-8 + LF；源文件由契约测试检查。
- 双语文档与 docstring；公开 API 均有文档。
- 快速离线单元测试使用 fake；真实源测试为可选并标记。
- 带上下文的类型化异常；密钥永不进入源码或文档。

---

## 7. 许可

MIT。参见 [LICENSE](LICENSE)。MIT 许可仅适用于本库代码，不授予任何第三方数据权利。
