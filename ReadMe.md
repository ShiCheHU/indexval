# indexval · 指数估值观察

一个个人研究工具：基于公开/免费数据，计算指数的估值、风险、市场温度/恐慌度与“值得投资”指标，并生成可排序、可缩放的静态 HTML 报告。

当前覆盖 **12 个指数**：A 股 9 个（沪深300、中证A50、中证500、科创50、创业板指、沪深300红利低波、中证红利低波、中证800、中金优选300），美股 2 个（标普500、纳斯达克100），港股 1 个（恒生科技）。

> 本工具只做数据整理与指标计算，不构成投资建议。

---

## 1. 快速开始

```bash
cd Money

# 依赖已装入 conda base；如需重装：
python -m pip install -r requirements.txt
python -m pip install -e .          # 可选：安装命令行入口 indexval

# 抓取全部启用指数 + 中美国债收益率
python -m indexval.cli fetch

# 计算并生成报告（默认结论方法为格雷厄姆）
python -m indexval.cli report

# 打开报告
open reports/index.html
```

一步完成抓取 + 报告：

```bash
python -m indexval.cli update
```

### 常用参数

```bash
# 只处理指定指数
python -m indexval.cli fetch --indices csi300,csi500
python -m indexval.cli report --indices csi300,star50,hstech

# 切换结论方法：graham | pe_percentile | erp | composite
python -m indexval.cli report --method composite

# 报告输出到其他目录
python -m indexval.cli report --output-dir reports/composite --method composite

# 不抓取当前成分权重（加快速度）
python -m indexval.cli fetch --no-weights

# 查看配置与本地数据状态
python -m indexval.cli info
```

---

## 2. 指数清单与数据源

| id | 名称 | 指数代码 | 估值源 | 价格源 | 说明 |
|---|---|---|---|---|---|
| `csi300` | 沪深300 | 000300 | 中证 + 蛋卷 PB/ROE | 中证 | 官方 PE 自 2011-06；PB/ROE 由蛋卷补充 |
| `csi_a50` | 中证A50 | 930050 | 中证 | 中证 | 官方 PE 自 2023-12，历史短；蛋卷无此指数，PB/ROE 暂缺 |
| `csi500` | 中证500 | 000905 | 中证 + 蛋卷 PB/ROE | 中证 | 官方 PE 自 2011-06 |
| `star50` | 科创50 | 000688 | 中证 + 蛋卷 PB/ROE | 中证 | 官方 PE 自 2019-12 |
| `chinext` | 创业板指 | 399006 | 蛋卷 | 国证 CNI | 蛋卷周频 PE/PB/ROE；399606 为创业板R，用于推导股息率 |
| `csi300_dlv` | 沪深300红利低波 | 930740 | 中证 + 蛋卷 PB/ROE | 中证 | 官方 PE 自 2018-08 |
| `csi_dlv` | 中证红利低波 | H30269 | 中证 + 蛋卷 PB/ROE | 中证 | 官方 PE 自 2013-12 |
| `csi800` | 中证800 | 000906 | 中证 | 中证 | 中证没有“中证A800”；此处按中证800 配置 |
| `cicc300` | 中金优选300 | 931069 | 中证 | 中证 | 官方名称“中证中金优选300指数”；PB/ROE 暂缺 |
| `sp500` | 标普500 | SP500 | 蛋卷 | Nasdaq SPY | 价格用 SPY ETF 代理；股息率仅当前值 |
| `ndx100` | 纳斯达克100 | NDX | 蛋卷 | Nasdaq NDX | 蛋卷周频估值 + Nasdaq 官方日线 |
| `hstech` | 恒生科技 | HSTECH | 蛋卷 | HSI | HSI 历史点位约 5 年；12083.00 为全收益，用于推导股息率 |
| `csi_all` | 中证全指 | 000985 | 中证 | 中证 | 全市场约 5000 只；蛋卷无此指数，PB/ROE 暂缺 |
| `csi_liquor` | 中证白酒 | 399997 | 中证 + 蛋卷 PB/ROE | 中证 | 无全收益代码，历史股息率不可用 |
| `csi_medical` | 中证医疗 | 399989 | 中证 + 蛋卷 PB/ROE | 中证 | 无全收益代码，历史股息率不可用 |
| `csi_cons_dlv` | 中证消费红利 | H30094 | 中证 + 蛋卷 PB/ROE | 中证 | 全称“中证主要消费红利指数”；无跟踪基金 |
| `spx_cn_div` | 标普红利机会 | CSPSADRP | 蛋卷 | 东财 501029 LOF | 标普中国A股红利机会指数（非中证指数）；价格用 501029 代理 |
| `cgb_7_10y` | 国债及政金债7-10年 | 931310 | 无 PE（收益率分位） | 中证 | 债券指数：估值用 10Y 国债收益率历史分位 |
| `spyd` | SPYD 标普500高息 | SPYD | 发行商快照（SSGA） | Nasdaq ETF | 美股红利 ETF；无历史 PE，仅当前快照 |
| `sdy` | SDY 高股息贵族 | SDY | 发行商快照（SSGA） | Nasdaq ETF | 美股红利 ETF；无历史 PE，仅当前快照 |
| `nobl` | NOBL 标普500贵族 | NOBL | 发行商快照（Robinhood，无 PB） | Nasdaq ETF | 美股红利 ETF；ProShares 官网被拦截，用 Robinhood 的 PE/股息率 |
| `schd` | SCHD 红利质量 | SCHD | 发行商快照（Schwab） | Nasdaq ETF | 美股红利 ETF；无历史 PE，仅当前快照 |
| `dvy` | DVY 精选红利 | DVY | 发行商快照（iShares） | Nasdaq ETF | 美股红利 ETF；无历史 PE，仅当前快照 |

> 关于“中证A800”：截至 2026-12，中证指数公司没有发布名为“中证A800”的指数。公开资料中出现的“中证A800”多为“中证800”的笔误。本项目按 **中证800（000906）** 配置；如果你实际想要的是 **中证A500（000510）**，把 `config/indices.yaml` 中 `csi800` 的 `index_code`/`total_return_code` 改成 `000510`/对应全收益代码即可。

---

## 3. 项目文件结构

```text
Money/
├── ReadMe.md                  # 本文档
├── Plan.md                    # 原始需求
├── Plan-v2.md                 # 讨论后的设计方案与路线图
├── 估值.jpg                    # 汇总表参考样式
├── pyproject.toml             # 包定义与依赖
├── requirements.txt           # 快速安装依赖
├── upload_to_github.sh        # 一键上传代码到 GitHub（GitHub CLI）
├── publish_reports_pages.sh   # 把 reports/ 发布到 GitHub Pages
├── .github/workflows/
│   └── daily-update.yml       # GitHub Actions 每日自动更新（fetch + report + 发布 Pages）
├── android/                   # 安卓 App（原生 WebView 壳，无 Gradle 构建）
│   ├── AndroidManifest.xml    # 清单（仅 INTERNET 权限）
│   ├── src/com/indexval/app/MainActivity.java
│   ├── res/                   # 布局、主题、图标
│   ├── build_apk.sh           # aapt2/d8/apksigner 构建脚本
│   └── indexval.apk           # 已编译的 APK（供 Pages 下载）
├── seed/
│   ├── valtool.duckdb.gz      # Actions 首次运行用的数据库种子（约 2MB）
│   └── README.md
├── config/
│   ├── settings.yaml          # 全局参数（方法、格雷厄姆参数、分位窗口、评分权重、报告阈值）
│   └── indices.yaml           # 指数注册表（代码、数据源、基金代码、启用状态）
├── docs/
│   └── data_availability.md   # 数据源探测结论与 PE 口径差异
├── data/                      # 运行后生成
│   ├── raw/                   # 原始快照（JSON 压缩，按来源/日期归档）
│   ├── files/                 # 官方 Excel 原件（按来源/日期归档）
│   ├── processed/             # 计算后的历史序列（parquet）与最新指标（json）
│   └── valtool.duckdb         # 清洗后的行情、PE/PB/ROE、成交量/成交额、利率、权重
├── reports/                   # 运行后生成
│   ├── index.html             # 汇总表（点击表头排序，点击行进入详情）
│   └── detail_<id>.html       # 单指数详情（Plotly 交互图）
├── src/indexval/
│   ├── config.py              # YAML 加载、校验与 dataclass
│   ├── cli.py                 # 命令行：fetch / report / update / info
│   ├── adapters/
│   │   ├── base.py            # HTTP 客户端（重试、限速、错误）
│   │   ├── csindex.py         # 中证行情/PE、全收益、最新估值、成分权重
│   │   ├── danjuan.py         # 蛋卷 PE/PB/ROE 历史与当前估值
│   │   ├── cni.py             # 国证行情与成分权重（创业板）
│   │   ├── nasdaq.py          # Nasdaq 指数/ETF 日频行情（NDX、SPY）
│   │   ├── hsi.py             # 恒生指数点位 + factsheet 成分权重
│   │   ├── eastmoney.py       # 东方财富 K 线（成交量代理）
│   │   ├── ssga.py            # SPY 持仓 Excel（标普500）
│   │   ├── rates.py           # 中美国债收益率（东方财富）
│   │   └── qqq.py             # Invesco QQQ 持仓（纳指100）
│   ├── compute/
│   │   ├── valuation.py       # PE/PB/股息率/ROE/ERP 聚合
│   │   ├── percentile.py      # 历史分位、滚动分位带、z-score
│   │   ├── growth.py          # 盈利 CAGR（g）
│   │   ├── graham.py          # 格雷厄姆公式、安全边际、格雷厄姆数字
│   │   ├── industry.py        # 三种行业修正
│   │   ├── risk.py            # 波动、回撤、夏普、索提诺、卡玛
│   │   ├── sentiment.py       # 市场温度（成交活跃度）与恐慌度（卖出占比）
│   │   ├── score.py           # 综合估值温度与分档
│   │   └── pipeline.py        # 单指数分析流水线
│   ├── store/
│   │   ├── db.py              # DuckDB 表结构与读写
│   │   └── raw.py             # 原始快照归档
│   ├── viz/
│   │   └── report.py          # 静态 HTML 报告（Plotly）
│   └── scheduler/
│       └── update.py          # 定时更新入口（cron/launchd）
└── test/                      # 测试目录（用户指定的 ./Money/test）
    ├── conftest.py
    ├── test_valuation.py
    ├── test_graham.py
    ├── test_percentile.py
    ├── test_growth.py
    ├── test_industry.py
    ├── test_risk.py
    ├── test_sentiment.py
    ├── test_score.py
    ├── test_config.py
    ├── test_adapters.py
    ├── test_pipeline.py
    ├── test_report.py
    ├── test_store.py
    └── probe_data_sources.py  # 数据源可用性探测（需要联网）
```

---

## 4. 配置说明

### 4.1 `config/settings.yaml`

所有参数都在 YAML 中，改完重新运行 `report` 即可生效，不需要改代码。

| 配置 | 默认值 | 说明 |
|---|---|---|
| `valuation.method` | `graham` | 报告“结论”列默认方法；可用 `--method` 覆盖 |
| `graham.base_pe` | `8.5` | 格雷厄姆公式基础 PE |
| `graham.growth_multiplier` | `2.0` | g 的乘数 |
| `graham.bond_adjustment` | `4.4` | 利率调整常数 |
| `graham.bond_yield_field` | `cn_10y` | Y 使用的无风险利率；指数可用 `benchmark_rate` 覆盖 |
| `graham.growth_window_years` | `5.0` | g 的回看年数 |
| `graham.growth_min_years` | `2.0` | 历史不足 5 年时的最短可用回看 |
| `graham.growth_min_pct` / `growth_max_pct` | `0` / `15` | g 的截断区间（%） |
| `graham.min_bond_yield_pct` | `3.0` | Y 下限（%）：防止零利率附近合理 PE 爆炸（2020 年美国 10Y 曾到 0.5%） |
| `graham.max_fair_pe` | `60` | 合理 PE 上限：防止公式输出离谱数值（此前标普500 历史合理 PE 曾达 248） |
| `graham.growth_overrides` | `{}` | 按指数人工覆盖 g，如 `{csi_a50: 8.0}` |
| `graham.conclusion_mode` | `absolute` | `absolute`=按安全边际绝对值分档；`percentile`=按安全边际历史分位分档 |
| `valuation.percentile_windows_years` | `[5, 10, null]` | 分位窗口；`null` 表示全历史 |
| `valuation.erp.mode` | `difference` | ERP = 盈利收益率 − 10Y 或 / 10Y |
| `valuation.dividend_yield.lookback_days` | `252` | 用全收益/价格指数的 12 个月收益差推导股息率 |
| `valuation.dividend_yield.anchor_to_official` | `true` | 用最新官方/蛋卷股息率对自算序列做比例校准（不改变分位） |
| `score.weights` | 各 1.0 | 综合温度的分项权重；缺失分项自动剔除并归一化 |
| `risk.window_years` | `1` | 风险指标窗口：1 或 3 年（影响回撤图、修复、波动率、夏普/索提诺） |
| `sentiment.window_days` | `30` | 市场温度/恐慌度的近期窗口（交易日） |
| `sentiment.baseline_years` | `3` | 市场温度分位的历史回看年数 |
| `sentiment.min_observations` | `120` | 成交额/成交量不足该天数时显示“—” |
| `industry.damodaran.default_universe` | `emerging` | 行业合理 PE 的 Damodaran 口径；美国指数用 `us` |
| `industry.damodaran.min_spread_pct` | `2.5` | Gordon 模型最低 r−g 差（百分点），防止合理 PE 爆炸 |
| `industry.damodaran.growth_min_pct` / `growth_max_pct` | `0` / `5` | 行业增速截断区间（%，永续模型）；负增速按 0、超过 5% 按 5% 计 |
| `industry.damodaran.fallback_to_index_growth` | `true` | 行业增速缺失时回退到指数级 g |
| `industry.damodaran.emerging_uses_index_growth` | `true` | 新兴市场统一用指数级 g（Damodaran 无新兴行业增速） |
| `industry.damodaran.index_growth_window_years` | `10` | 指数级 g 的回看年数（永续模型用长窗口，避免周期低谷失真） |
| `industry.damodaran.growth_index_map` | 见文件 | Damodaran 行业 → 中证一级行业指数代码（新兴市场行业增速来源） |
| `industry.damodaran.use_for_conclusion` | `true` | 行业覆盖率达标时用等效合理 PE 出“结论”（否则用原格雷厄姆公式） |
| `industry.label_map` | 见文件 | 本项目行业标签 → Damodaran 行业名（HSI/国证/Nasdaq ICB/东方财富） |
| `report.conclusion_bands` | 见文件 | 格雷厄姆边际/分位的结论阈值 |
| `schedule` | 20:30 | 供 cron/launchd 参考，不影响计算 |

### 4.2 `config/indices.yaml`

每个指数的注册信息：

- `id`：内部标识（如 `csi300`）
- `index_code`：指数代码（中证代码或蛋卷/行情代码）
- `provider`：估值主数据源，当前支持 `csindex`、`danjuan`
- `category`：指数类型（`大盘` / `红利` / `科技`），决定汇总表排序
- `sort_order`：同类型内的显示顺序，数字越小越靠前
- `price_provider` / `price_code`：没有中证行情时的价格源（`cni` / `nasdaq` / `hsi`）
- `price_asset_class`：Nasdaq 的 `index` 或 `etf`（标普500 用 SPY ETF）
- `volume_provider` / `volume_code`：没有指数成交量时的代理（纳指用 QQQ，恒生科技用 513180）
- `volume_asset_class`：Nasdaq 成交量代理的 `index` 或 `etf`
- `danjuan_code`：蛋卷代码；给中证指数补充 PB/ROE，或作为美股/港股/创业板的主估值源
- `total_return_code`：全收益指数代码，用于推导历史股息率
- `benchmark_rate`：ERP/格雷厄姆使用的利率字段（`cn_10y` / `us_10y`）
- `start_date`：抓取起点
- `enabled`：是否参与抓取与报告
- `funds.etf` / `funds.otf`：场内/场外基金代码（部分来自 `估值.jpg`，标注“待验证”的请自行确认）
- `notes`：口径/历史提示

修改指数或新增指数后，直接运行 `fetch`/`report`。中证指数需要 `provider=csindex` 且代码正确；蛋卷指数需要 `provider=danjuan`、`danjuan_code` 和 `price_provider`。

---

## 5. 指标计算规则

这一节说明报告里每个数字是怎么来的。所有计算都在 `src/indexval/compute/` 下，数据抓取在 `adapters/`，两者分离。

### 5.1 价格与估值序列

| 指数类型 | 收盘价 | PE/PB/ROE | 股息率 |
|---|---|---|---|
| 中证 A 股（8 个） | 中证 `index-perf` 日频收盘 | PE 用中证官方滚动 PE；PB/ROE 用蛋卷周频 | 中证最新估值文件 + 全收益指数推导历史 |
| 创业板指 | 国证 CNI 日频收盘 | 蛋卷周频 PE/PB/ROE | 蛋卷当前值 + 创业板R 推导历史 |
| 标普500 | Nasdaq SPY ETF 日频收盘（代理） | 蛋卷 SP500 周频 | 蛋卷当前值（无历史分位） |
| 纳斯达克100 | Nasdaq NDX 官方日频收盘 | 蛋卷 NDX 周频 | 蛋卷当前值（无历史分位） |
| 恒生科技 | HSI `valueHistoryPub` 日频收盘 | 蛋卷 HKHSTECH 周频 | 蛋卷当前值 + HSI 全收益（12083.00）推导历史 |

要点：

- 周频估值合并到日频时使用 `merge_asof(direction="backward")`，即每个交易日只使用该日或之前最近一条周频数据，**不会使用未来数据**。
- 中证官方日频 PE 优先保留；只有缺失时才用蛋卷 PE 填充。PB/ROE 没有官方日频来源，全部来自蛋卷周频。
- 标普500 的 SPX 不在 Nasdaq 免费历史接口中，因此价格用 **SPY ETF** 代理。PE/ERP/格雷厄姆仍使用标普500 指数估值；SPY 价格只影响风险指标和“点位”展示，且会注明。
- 恒生科技 HSI 历史点位约 5 年（2021-12 起），蛋卷 PE 可回溯到 2020-07；报告会按实际可用历史标注。

### 5.2 PE-TTM

- **中证指数**：`index-perf` 返回的 `peg` 字段，是官方滚动市盈率（TTM）。例如沪深300 2026-12-02 为 **13.29**。
- **蛋卷指数**：蛋卷的 `pe` / `pe_history`，也是滚动市盈率；周频。
- **隐含盈利**：`implied_earnings = close / PE_TTM`。格雷厄姆公式里的 g 就是从这条隐含盈利序列推算的，而不是直接用指数点位。
- **PE1 / PE2**：中证 `indicator.xls` 里的静态 PE，仅用于核对，不参与计算：
  - PE1 = 总股本口径；
  - PE2 = 计算用股本（自由流通调整）口径；
  - 它们是静态口径（基于最近年报），与滚动 PE-TTM 不同。
  - 美股/港股/创业板没有中证 PE1/PE2，详情页显示蛋卷当前 PE 作为参考。
- PE ≤ 0 视为缺失；负利润处理依赖数据源口径，报告不额外调整。

### 5.3 PB 与 ROE

- 来源：蛋卷周频 `pb_history` / `roe_history`；中证官网不提供 PB。
- PB 只保留正值；ROE 由小数转换为百分数（0.0993 → 9.93%）。
- **PB 进入综合温度**：PB 分位越高越贵，分项 = `100 − PB分位`。
- **ROE 只展示，不进入综合温度**：ROE 是质量指标，不是估值指标；当前 `score.weights` 没有 `roe_percentile`，避免把“好公司”直接当成“便宜”。
- 美股/港股的 ROE 来自蛋卷的 PB/PE 推导（`ROE = PB / PE`），不是官方指数口径；例如纳指100 的蛋卷 ROE 约 31%，而 Nasdaq 官方 2026 年二季度口径约 24%，差异来自盈利/净资产口径。详情页会标注“口径可能与官方不同”，该值不参与温度计算。
- 中证A50、中证800、中金优选300 在蛋卷没有对应代码，PB/ROE 显示“—”，综合温度覆盖率相应降低。

### 5.4 股息率

**A 股与创业板（有全收益指数）**

中证/国证官方只提供最近约 20 个交易日的股息率，历史序列用“全收益指数 / 价格指数”的 252 个交易日收益差推导：

```text
DY_t = (TR_t / TR_{t−252}) / (P_t / P_{t−252}) − 1
```

- 全收益指数包含分红再投资，因此两者收益差可近似为过去 12 个月的股息回报。
- 再用最新官方股息率（中证 `dy1`）或蛋卷当前股息率（创业板）做比例校准：
  `DY_display = DY_raw × (最新官方值 / 最新自算值)`。
- 12 个月窗口会在分红季集中滚入/滚出，原始推导会出现台阶式跳变；因此图表和分位使用 **20 日指数平滑（半衰期 20 个交易日）**后的序列。
- **比例校准不改变历史分位**；分位在平滑后的推导序列上计算。
- 这是近似值，与官方静态股息率可能有 0.5–0.8 个百分点差异，详情页同时展示官方值和自算值。
- 官方只提供最近约 20 个交易日的股息率，**没有每日分红数据**；所以这是“过去 12 个月分红回报”的近似，不是逐日股息变化。

**美股 / 港股**

- 标普500、纳斯达克100 没有免费的全收益/价格配对，只使用蛋卷当前股息率（`yeild`），历史分位不可用，综合温度不包含股息率分项。
- 恒生科技有 HSI 全收益指数（12083.00）与价格指数（02083.00），因此和 A 股一样用 252 日收益差推导历史股息率，并用蛋卷当前值校准。
- 因此标普500/纳指100 的温度覆盖率低于 A 股与恒生科技，这是数据限制，不是计算错误。

### 5.5 盈利收益率与 ERP

```text
盈利收益率 E/P = 100 / PE_TTM          （单位：%）
ERP（difference）= E/P − 10Y国债收益率   （单位：百分点 pp）
ERP（ratio）     = (E/P) / 10Y国债收益率
```

- A 股/创业板使用中国 10Y 国债收益率（`cn_10y`）；美股/港股使用美国 10Y（`us_10y`）。
- 利率来自东方财富数据中心，日频；合并时按日期向后取值（`merge_asof(direction="backward")`），**每个历史日期使用当时最近一个有效 10Y，而不是用最新利率回填历史**。若某天利率缺失，使用之前最近一个有效值（不会把缺失当 0）。
- ERP 越高，股票相对债券越便宜。因此 ERP 分位在温度中要反向：`100 − ERP分位`。

### 5.6 历史分位与 20/50/80 分位带

**当前分位（表格里的 `PE分位(10Y)` 等）**

```text
分位 = 窗口内样本中 ≤ 当前值的比例 × 100
```

- 默认窗口 10 年（`365.25 × 10` 天）；同时计算 5 年、10 年、全历史。
- 表格优先显示 10 年；10 年样本不足时退回全历史，再退回 5 年。
- PE、PB 分位越高越贵；ERP、股息率、格雷厄姆安全边际分位越高越便宜（温度中会反向）。

**图表里的 20/50/80 分位带**

- 不是固定水平线，而是**每个日期取该日期往前 10 年窗口内样本的 20%、50%、80% 分位数**，形成随时间滚动的带。
- 至少 252 个样本才计算；因此早期历史会出现空白。
- 当前分位是“当前值在窗口中的位置”，分位带是“历史上各个时点的分位水平”，两者相关但不是同一条线。

### 5.7 格雷厄姆估值

```text
合理 PE = (8.5 + 2g) × 4.4 / Y
安全边际 = 合理 PE / 当前 PE − 1
```

- `g`：隐含盈利的滚动 5 年 CAGR，按 `growth_min_pct`–`growth_max_pct` 截断（默认 0–15%）。
- 历史不足 5 年时，使用最早可用值到当前的实际年数计算，但至少 2 年；不足 2 年则为空。
- `Y`：10Y 国债收益率（%）。原公式用 AAA 企业债，本项目改用 10Y 国债，属于有意偏离。
- 公式出处：`8.5` 与 `2g` 来自格雷厄姆《Security Analysis》的原始公式；`4.4/Y` 的“修订版”被广泛引用为 1974 年版本，但 GrahamValue 考证称它来自 1974 年一次研讨会/访谈记录，并非格雷厄姆正式出版的书内公式。使用时应把它当作一种公开的估值启发式，而不是官方标准。
- 安全边际 > 30% 为“显著低估”，>10% 为“低估”，−10%~10% 为“合理”，<−10% 为“偏高/高估”；阈值可在 `report.conclusion_bands` 修改。
- `graham.conclusion_mode: absolute` 直接用安全边际绝对值；`percentile` 用安全边际历史分位，能缓解低利率环境下“普遍显著低估”的问题。
- **低利率下的典型现象**：沪深300 在 2013-06 至 2026-12 的 3271 个有效交易日里，合理 PE 高于当前 PE 的比例约 **99.8%**；只有 2018-01-29 至 2018-02-06 的 6 个交易日例外。原因是当前 Y 约 1.54%、g 被截断到 0，合理 PE 约 24.3，而当前 PE 约 13.1。这不是“指数一定涨 86%”，而是公式对低利率高度敏感；所以主结论仍应按 `valuation.method` 选择，或参考 PE/PB 分位。
- **高增长指数的敏感性**：纳斯达克100 的 5 年隐含盈利 CAGR 约 16.5%，被 `growth_max_pct` 截到 15%，合理 PE 约 33.8，当前 PE 约 25.0 → Graham 显示“显著低估”；标普500 的 g 约 11.7%，合理 PE 约 28.1，当前 PE 约 22.4 → “低估”。如果改用综合温度，两者分别约 46/47 → “合理”。这不是算错，而是 Graham 对高增长假设和 `2g` 乘数非常敏感；不认同高增长可以支撑高 PE 时，应看综合温度或 PE/PB 分位。

### 5.7.1 行业等效合理 PE（Damodaran）

格雷厄姆公式的 `8.5` 和 `2g` 是全市场口径；不同行业的无增长基准 PE 和增速都不同。本项目用 **Damodaran（NYU Stern）公开发布的行业数据**合成“等效合理 PE”：

```text
行业合理 PE = (1 + g) / (r − g)          （Gordon 模型）
指数等效合理 PE = Σ 行业合理 PE × 行业权重   （按成分股权重近似）
```

- `r`：Damodaran 行业股权成本（每年 1 月更新）。美国指数用 `us` 口径，中国/香港用 `emerging` 口径（含国家风险溢价）。
- `g`：美国口径用 Damodaran 行业基本面增速（ROE × 留存率）；新兴市场口径用**中证全指一级行业指数**（能源/材料/工业/可选/消费/医药/金融/信息/电信/公用，代码 000986–000995）的历史隐含盈利增速——每个 Damodaran 行业经 `growth_index_map` 归到对应中证一级行业，行业数据未抓取/缺失时回退到指数级 g（Damodaran 不发布新兴行业增速，用美国行业增速套中国/香港会失真）。指数级 g 默认取 **10 年**隐含盈利 CAGR（`index_growth_window_years`，历史不足时自动用可用长度）——永续模型适合长窗口，5 年窗口会把盈利周期低谷当成零增长。增速截断到 `growth_min_pct`–`growth_max_pct`（默认 0–5%），负增速按 0 计。
- **保护参数**：`g` 被限制在 `r − min_spread_pct`（默认 2.5pp）以下，防止 r≈g 时合理 PE 爆炸；结果同时受 `graham.max_fair_pe`（默认 60）上限约束。
- **覆盖率门槛**：有行业标签且可映射的权重占总权重 ≥ `industry.min_sector_coverage`（默认 80%）才输出；不足时回退到原格雷厄姆公式并在数据提示中说明。
- **口径说明**：行业标签来自各数据源（HSI 行业、国证行业、Nasdaq ICB、东方财富行业），映射到最接近的 Damodaran 行业是近似值（`industry.label_map` 可调）；权重用市值权重近似（精确口径需要行业盈利）。创业板因只有前十大权重（覆盖约 48%）暂不输出。
- 当 `industry.damodaran.use_for_conclusion: true` 且覆盖率达标时，“结论”列基于等效合理 PE 的安全边际（`等效合理PE / PE − 1`）分档，分档阈值与格雷厄姆一致；详情页“参数与口径”会注明结论依据。
- **示例（2026-12）**：沪深300 等效合理 PE ≈ 11.7（当前 13.1 → 偏高）；标普500 ≈ 26.1（当前 22.3 → 低估）；纳斯达克100 ≈ 23.1（当前 24.9 → 合理）；恒生科技 ≈ 15.3（当前 17.1 → 偏高）。注意 Damodaran 新兴市场口径的股权成本（8–17%）高于 A 股市场隐含的回报要求，A 股结论系统性偏保守，属方法口径而非错误。

### 5.7.2 债券指数估值（收益率分位）

债券指数（国债及政金债7-10年）没有 PE/PB/盈利，改用**收益率历史分位**作为估值：

- “收益率”用 10Y 国债收益率作为 7-10 年国债的收益率代理（中债收益率曲线不免费，10Y 国债收益率是公开可得的最接近代理）；
- 分位窗口与股票一致（5/10 年/全历史）；**收益率分位越高 = 当前收益率相对历史越高 = 债券越便宜**；
- 结论阈值与股票 cheap_percentile 一致：≤20 高估、20–40 偏高、40–60 合理、60–80 偏低、>80 低估；
- 风险指标（波动/回撤）用指数点位计算，与股票口径相同；近 1 年收益为价格指数收益（不含票息再投资，实际持有收益高于该值）。

### 5.7.3 美股红利 ETF 估值（发行商快照 + 自算股息率历史）

SPYD、SDY、NOBL、SCHD、DVY 是美股红利 ETF。发行商页面只公布**当前**的 PE/PB/股息率快照，没有历史 PE/PB 序列；但可以拿到**分红历史**，因此：

- PE、PB、股息率、30日 SEC 收益率、EPS 增速预期、ROE、费用率：展示发行商当前快照，并标注快照日期与来源；
- **股息率历史（自算）**：`近 365 天拆分调整后分红 ÷ 收盘价`（分红来自 Wisesheets，拆分已调整；至少需要 12 个月的分红历史才开始输出），并计算 5 年 / 10 年 / 全历史分位；
- **结论**按股息率历史分位分档（分位越高 = 股息率越高 = 越便宜；阈值与股票分位口径一致），详情页注明“股息率分位口径”；
- **不计算** PE/PB 历史分位、格雷厄姆合理 PE 与综合温度；汇总表 PE/收益率分位与 PB分位列显示当前 PE/PB 数值（不是分位）；
- 行情（close/volume）来自 Nasdaq 日线（curl_cffi 通道），因此价格走势、业绩走势、股息率与分位带图、回撤、年化波动率、回撤修复、市场温度与恐慌度均按统一口径计算。

发行商口径：PE 为加权调和平均（通常 trailing）、PB 为加权调和平均、股息率优先采用 TTM/分布收益率（SPYD/SDY 用 Fund Distribution Yield，SCHD 用 Distribution Yield TTM，DVY 用 12m Trailing Yield，NOBL 用 Robinhood 的股息率）。自算 TTM 股息率与发行商快照可能有出入（分红口径、时间点不同），两者都展示在详情页的“估值快照”表中。

### 5.8 综合估值温度（composite）

> 注意：这里的“估值温度”是估值维度，只在详情页显示。汇总表的“市场温度”是成交活跃度，定义见 5.11，两者不要混淆。

估值温度范围 0–100，**越高越贵**。由以下分项按 `score.weights` 加权平均：

| 分项 | 方向 | 数据来源 | 是否当前可用 |
|---|---|---|---|
| PE 分位 | 原始分位，越高越贵 | 中证/蛋卷 | 是 |
| PB 分位 | `100 − PB分位` | 蛋卷 | 有蛋卷代码的指数 |
| ERP 分位 | `100 − ERP分位` | 计算 | 是 |
| 格雷厄姆安全边际分位 | `100 − 分位` | 计算 | 是 |
| 股息率分位 | `100 − 分位` | 全收益/价格推导 | A 股/创业板/恒生科技 |
| 盈利收益率分位 | `100 − 分位` | 计算 | 暂未单独接入（与 PE 分位高度共线） |
| 行业中性分位 | `100 − 分位` | 行业数据 | 暂未接入 |

- 缺失分项自动剔除，权重重新归一化；`temperature_coverage` = 实际使用权重 / 配置权重。
- 当前覆盖率：有 PB 且有股息率历史的指数约 **71%**（5/7）；缺 PB 或缺股息率历史的指数约 **57%**（4/7）。
- 温度分档：≤20 低估、≤40 偏低、≤60 合理、≤80 偏高、>80 高估。

### 5.9 风险指标

| 指标 | 算法 |
|---|---|
| 近 N 年年化波动 | 近 N 年日收益率标准差 × √252；N 由 `risk.window_years` 设定（1 或 3）；只做风险参考，不进入估值/温度 |
| 近 N 年最大回撤 | 近 N 年窗口内 `close / 窗口内最高点 − 1` 的最小值 |
| 另一窗口最大回撤 | 1Y/3Y 中另一个窗口的最大回撤，用于对照 |
| 回撤修复 | 近 N 年最大回撤的低点是否收复：已修复/修复中，以及低点至今的交易日数 |
| 当前回撤 | 最新收盘相对近 N 年滚动最高点的回撤 |
| 夏普 | `(年化收益 − 10Y国债) / 年化波动`，近 N 年 |
| 索提诺 | `(年化收益 − 10Y国债) / 下行波动`，近 N 年 |
| 卡玛 | 全历史年化收益 / 最大回撤绝对值 |
| 滚动波动 | 近 N 年滚动年化波动率 |

美股用 SPY/NDX 价格，港股用 HSI 点位；标普500 的 SPY 是 ETF 代理，含少量费用与分红差异，风险指标仍具参考性。

- **风险窗口**：`risk.window_years` 可设为 `1` 或 `3`；回撤图、回撤修复、年化波动率、夏普/索提诺都使用这个窗口。
- **年化波动率**只是风险参考，不参与估值、ERP、格雷厄姆或温度计算；夏普/索提诺用日收益序列计算，不是直接拿这个年化波动率做分子分母。
- **回撤** = 当前点位 / 近 N 年滚动最高点 − 1，永远 ≤ 0；0 表示处于近 N 年新高，−20% 表示比近 N 年最高点低 20%。回撤图看起来“一直在水下”是正常的，它衡量的是离窗口高点的距离，不是“一直在下跌”。
- **最大回撤**：近 N 年窗口内的最大峰谷跌幅；同时展示另一个窗口（1Y/3Y）作对照，不再使用全历史高点。
- **回撤修复**：近 N 年最大回撤的低点是否重新回到起点高点；“已修复”给出低点到修复的交易日数，“修复中”给出低点至今的交易日数。

### 5.10 结论口径

- **结论**：按 `valuation.method` 计算，默认 `graham`。可用 `--method pe_percentile|erp|composite` 切换。
- **综合结论**：始终按 `composite` 温度分档。
- 汇总表只显示“结论”一列，避免首屏过宽；详情页同时显示“结论”和“综合结论”。
- 两者分歧本身是信息：低利率会让格雷厄姆绝对口径普遍偏乐观，而综合温度会纳入 PB、股息率、ERP 等分项。

### 5.11 市场温度与恐慌度（成交量口径）

这两个指标看的是“市场情绪/活跃度”，**不是估值**。窗口 `sentiment.window_days` 默认 30 个交易日，可在 `settings.yaml` 修改。

**市场温度（1–100，越高越活跃）**

- 取近 N 日平均成交额（没有成交额时用成交量）；
- 计算这个“N 日均值”在过去 `sentiment.baseline_years` 年（默认 3 年）自身历史中的分位；
- 映射到 1–100：`1 + 0.99 × 分位`。
- 成交额大 → 市场热；成交额小 → 市场冷/无人问津。

**恐慌度（1–100，越高越恐慌）**

用“下跌日成交额 / 总成交额”近似卖出压力：

```text
近 N 日：
  上涨日成交额 = sum(成交额 where 日收益 > 0)
  下跌日成交额 = sum(成交额 where 日收益 < 0)
  恐慌度 = 100 × 下跌日成交额 / (上涨日成交额 + 下跌日成交额)
```

- 50 表示上涨日和下跌日成交额相当；
- >50 表示下跌日成交更占优，卖压更强；
- <50 表示上涨日成交更占优；
- 这是“以成交方向近似买卖资金”的代理指标，不是逐笔买卖盘数据。

**数据来源**

- A 股/中证：中证 `index-perf` 的 `tradingVol` / `tradingValue`；
- 创业板：国证 CNI 的 `volume` / `amount`；
- 标普500：SPY ETF 成交量；
- 纳斯达克100：NDX 无成交量，用 QQQ ETF 成交量代理；
- 恒生科技：HSI 无成交量，用华夏恒生科技 ETF 513180 成交量代理。

历史不足 `sentiment.min_observations`（默认 120 个交易日）时显示“—”。

市场温度/恐慌度与估值温度可以组合解读：

| 估值温度 | 市场温度 | 恐慌度 | 含义 |
|---|---|---|---|
| 低 | 低 | 低 | 便宜但无人问津 |
| 低 | 高 | 高 | 便宜且放量下跌，可能是机会也可能是基本面恶化 |
| 高 | 高 | 高 | 贵且放量下跌，风险较高 |
| 高 | 低 | 低 | 贵但市场平静，需警惕 complacency |

---

## 6. 报告说明

### 汇总页 `reports/index.html`

列：名称、结论、股息/收益率、PE/收益率分位、PB分位、市场温度、恐慌度（债券指数行：收益率列显示 10Y 国债收益率、分位列显示收益率分位、PB/温度/恐慌度显示“—”）。

- 按类型排序：**大盘 → 红利 → 科技**；同类型内按配置的 `sort_order`。
- **名称列固定在左侧**：表格横向滚动时名称始终可见；点击表头排序、点击行进入详情页。
- 颜色按“结论”分档（绿=低估，红=高估）。
- “结论”下方的小字是 **PE 分位口径**的结论；只有与主结论不同时才显示，用于提示两套口径的分歧（例如恒生科技 Graham 偏高、PE 分位低估）。
- 其他指标（盈利收益率、股息率分位、ROE、ERP、格雷厄姆边际、估值温度、1Y/3Y 最大回撤、回撤修复、基金代码）都在详情页。
- PB 没有蛋卷代码的指数显示“—”；市场温度/恐慌度历史不足时显示“—”。
- **ETF 行**（SPYD/SDY/NOBL/SCHD/DVY）：股息/收益率列显示当前股息率，PE/收益率分位与 PB分位列显示发行商当前 PE/PB 快照（无历史分位），**结论基于自算 TTM 股息率的历史分位**（分位越高越便宜）；详情页的估值快照表列出完整字段与快照日期，并有股息率历史与分位带图。

### 详情页 `reports/detail_<id>.html`

- **业绩走势**：以当前时间范围起点为 0% 的累计收益率；切换时间范围（快捷按钮/日期输入/拖动缩放）时起点自动重算，图表标题显示起点日期与最新收益率；y 轴随可见区间自动缩放
- PE-TTM、指数点位（右轴）与 20/50/80 历史分位带
- ERP 与分位带
- 股息率与分位带（有历史时）
- 格雷厄姆合理 PE、当前 PE 与安全边际
- 回撤与滚动波动率
- 估值温度（composite）
- 市场温度及其分项（近 N 日均值、历史分位）
- 恐慌度及上涨/下跌日成交额
- 结论与综合结论
- 参数口径、温度分项、数据提示

图表由 Plotly 生成，支持缩放、平移、悬停、区间选择与画线。默认把 `plotly.js` 内联到每个详情页（约 7–10 MB/页，离线可打开）；可在 `settings.yaml` 中设 `report.include_plotly_inline: false` 改用 CDN。

**时间范围**：详情页图表上方新增日期输入框和“应用/重置”按钮，以及 1年/3年/5年/10年/全部 快捷按钮；输入后所有图同步到该日期范围。

**联动缩放**：详情页“联动缩放/平移（X 轴）”开关，开启后拖动任意一张图的 X 轴或区间滑块，其余图同步到相同时间范围；Y 轴因单位不同（PE、百分点、%、回撤）不联动。默认关闭。

**持仓权重**：详情页新增持仓表，列出代码、名称、权重和合计；A 股为中证当前权重，创业板为国证前十大权重，标普500 为 SPY 持仓，纳指100 为 QQQ 持仓，恒生科技为 HSI factsheet 成份股权重。

**行业占比**：详情页新增行业占比表，按成分股权重聚合；A 股用东方财富行业分类，创业板用国证行业，恒生科技用 HSI 行业分类，美股用 Nasdaq ICB 行业。A 股行业分类依赖东方财富接口，被限流时会暂时缺失，下次抓取自动补齐。行业合理 PE 可用时，表格增加“合理PE/股权成本r/增速g”三列（口径见 5.7.1），未映射或缺数据的行业单独标注。

**外部参考（标普500）**：详情页新增 FactSet Earnings Insight 周报对照块——标普500 forward/trailing 12 个月 P/E 及其 5 年/10 年均值、分析师日历年度盈利/营收增速预期、下一日历年自下而上 EPS 预期，与本项目 PE-TTM、Graham g 并列对照。报告每周五更新，抓取最近一期，取不到时该块不显示。

---

## 7. 数据更新方式：追加还是替换？

这是使用中最容易混淆的一点，分三层说明：

### 7.1 数据库：按键增量写入（upsert），不是整表替换

- 行情表 `index_daily` 的主键是 `(index_id, date)`；
- 估值历史表 `index_fundamentals` 的主键是 `(index_id, date)`；
- 利率表 `rates_daily` 的主键是 `date`；
- 写入使用 DuckDB 的 `INSERT OR REPLACE`。

因此每次 `fetch` 的效果是：

```text
同一天的数据：用本次抓到的值覆盖旧值（源站修订时会更新）
新出现的数据：追加
本次没抓到的旧日期：保留，不删除
```

也就是说：**逻辑上是“按键增量 + 同日覆盖”，不是“先清空再全量替换”**。例如今天抓取失败或只抓了部分指数，之前的历史不会丢。

### 7.2 抓取方式：每次仍拉全量历史

目前为了简单和可复现，`fetch` 每次都会从中证/蛋卷/国证/Nasdaq/HSI 重新拉取配置的起始日至今的完整历史，然后在本地 upsert。它不是“只请求昨天到今天的新增数据”。

- 优点：源站修订历史数据时能自动修正；实现简单；不会因为某天没运行而漏数据。
- 缺点：请求量比增量抓取大；未来数据量很大时可以改成“只拉最近 N 天 + 首次全量”。

### 7.3 原始快照：按抓取时间追加归档

- `data/raw/<source>/<name>_<timestamp>.json.gz`：每次抓取的原始 JSON 都保留一份；
- `data/files/<source>/<name>_<timestamp>.xls`：官方 Excel 原件保留；
- 这些文件不会覆盖旧快照，便于事后核对“当时源站给的是什么值”。

### 7.4 派生文件：每次 report 覆盖

`data/processed/*_history.parquet` 和 `*_latest.json` 是计算产物，每次 `report` 会覆盖为最新结果；它们不是历史存档。需要历史时，从 DuckDB 或 `data/raw/` 重建。

---

## 8. 数据源与当前状态

| 数据 | 来源 | 状态 |
|---|---|---|
| 中证指数历史行情 + 滚动 PE-TTM | 中证指数官网 `index-perf` | 已接入 |
| 中证全收益指数（推导股息率） | 中证官网 `index-perf` | 已接入 |
| 中证最新 PE/股息率（约 20 个交易日） | 中证官网 `indicator.xls` | 已接入 |
| 中证当前成分权重 | 中证官网 `closeweight.xls` | 已接入（历史时点待重建） |
| 蛋卷 PE/PB/ROE 周频历史 + 当前股息率 | 蛋卷基金 `djapi/index_eva` | 已接入 |
| 创业板/创业板R 日频行情 | 国证指数 `hq.cnindex.com.cn` | 已接入 |
| 纳斯达克100 日频行情 | Nasdaq 官网 `api.nasdaq.com` | 已接入 |
| 标普500 代理价格（SPY） | Nasdaq 官网 ETF 历史 | 已接入 |
| 恒生科技历史点位/全收益 | 恒生指数公司 `valueHistoryPub`（02083.00 / 12083.00） | 已接入 |
| 中/美 10Y 国债收益率 | 东方财富数据中心 | 已接入 |
| Invesco QQQ 持仓 | Invesco dng-api（curl_cffi） | 已接入，用于纳指100 持仓表 |
| 标普500 持仓 | SPDR SPY 官网 Excel | 已接入 |
| 创业板持仓 | 国证 sample-detail | 已接入（仅前十大权重） |
| 恒生科技持仓 | HSI factsheet PDF | 已接入（30 只成份股权重） |
| Damodaran 行业股权成本/增速 | NYU Stern `wacc.xls` / `waccemerg.xls` / `fundgr.xls` | 已接入（行业等效合理 PE，每年 1 月更新） |
| 美股个股行业（ICB） | Nasdaq 个股 summary（Sector/Industry 字段，本地缓存） | 已接入（SPY/QQQ 持仓行业占比与等效合理 PE） |
| FactSet Earnings Insight 周报 | advantage.factset.com 免费 PDF（每周五） | 已接入（标普500 forward/trailing P/E、盈利预期对照） |
| 美股 ETF 发行商估值快照 | SSGA / Schwab / iShares 基金页；NOBL 用 Robinhood | 已接入（仅当前快照，PE/PB/股息率/费用率等） |
| 美股 ETF 分红历史（拆分调整后） | Wisesheets `wisesheets.io/{ticker}/dividend-history` | 已接入（自算 TTM 股息率历史与分位） |
| 申万行业分类/行业估值 | 申万/巨潮 | 待接入 |

免费接口可能变更；抓取失败会记日志并继续其他指数。建议定期运行：

```bash
python test/probe_data_sources.py
```

---

## 9. 测试

### 单元测试（不联网）

```bash
cd Money
pytest -q
```

当前 **138 个测试**，覆盖：估值聚合、格雷厄姆、分位、增速、行业修正（含等效合理 PE）、风险、市场温度/恐慌度、评分、配置、适配器解析（中证/蛋卷/国证/Nasdaq/HSI/东方财富/Damodaran/FactSet）、流水线、HTML 生成、DuckDB 读写与周频估值合并。

### 数据源可用性探测（联网）

```bash
cd Money
python test/probe_data_sources.py
```

检查中证历史 PE、最新估值、权重、东方财富利率、蛋卷、国证、Nasdaq、HSI、Invesco QQQ 等。探测结论见 `docs/data_availability.md`。

---

## 10. 脚本与函数规范

- 每个脚本/模块开头都有模块级 docstring，说明功能、数据源与用法示例。
- 公共函数均提供 docstring，写清 Args / Returns / Raises。
- 计算层（`compute/`）不访问网络、不读写数据库；抓取（`adapters/`）只下载解析；存储（`store/`）只读写本地；报告（`viz/`）只消费分析结果。
- 所有参数集中在 `config/*.yaml`，避免散落在代码里。

---

## 11. 已知限制与路线图

### 当前限制

1. **PB/ROE 是蛋卷指数级数据，不是自算成分股数据**：优点是覆盖快、有历史；缺点是口径由数据商决定，不能完全复现“按当时成分股权重加权”的计算。Phase 1 后续会用成分股财务自算并与蛋卷对账。
2. **中证A50/中证800/中金优选300 缺 PB/ROE**：蛋卷没有对应代码，综合温度覆盖率约 57%。
3. **标普500/纳指100 缺历史股息率**：没有免费的全收益/价格配对，只有当前股息率，因此股息率分位为空、温度覆盖率约 57%。恒生科技已用 HSI 全收益指数补齐历史股息率。
4. **标普500 价格用 SPY 代理**：SPX 不在 Nasdaq 免费历史接口；PE/ERP/格雷厄姆仍用指数估值。SPY 含少量费用与分红差异，风险指标参考使用。
5. **恒生科技价格历史约 5 年**：HSI `valueHistoryPub` 只返回约 5 年；PE 历史可到 2020-07。指数 2026-12-07 成分由 30 扩至 50，历史可比性需注意。
6. **历史成分/权重尚未重建**：当前抓取的是中证“当前”权重文件；真正的时点成分股估值仍是后续工作。
7. **行业修正部分接入**：行业等效合理 PE（Damodaran Gordon 合成）已上线；行业中性分位、构成不变历史分位仍需申万/行业历史估值数据（待接入）。行业标签→Damodaran 行业的映射是近似值，权重用市值权重近似。
8. **蛋卷是非官方源**：免费、无需 key，但可能有延迟或口径变化；关键结论建议与中证/官方数据交叉核对。
9. **格雷厄姆的低利率敏感性**：Y 越低，合理 PE 越高；当前 A 股 10Y 约 1.55%，会让格雷厄姆绝对安全边际普遍偏乐观。可把 `graham.conclusion_mode` 改为 `percentile`，或改用 `--method composite`。
10. **“中证A800”不是官方指数**：本项目按中证800 配置；若你指的是中证A500，请改配置代码。
11. **中证官网可能限流**：短时间大量请求 `index-perf` 可能返回 403（WAF 拦截页）。抓取失败不会删除本地旧数据，`report` 仍可用上次数据生成；建议降低抓取频率，等待解封后再重试。
12. **美股/港股 ROE 是蛋卷口径**：来自 `PB/PE` 推导，可能与官方指数口径差异较大（例如纳指100 蛋卷约 31%，Nasdaq 官方 2026Q2 约 24%）。它只展示、不进入温度；需要官方口径时后续接 Nasdaq/S&P 官方 fundamentals。
13. **市场温度/恐慌度是成交量代理**：用成交额/成交量近似活跃度和买卖压力，不是逐笔资金流；恒生科技用 513180 ETF、纳指用 QQQ ETF 成交量代理。窗口默认 30 日，可在 `sentiment` 配置。
14. **结论口径可能分歧**：汇总表“结论”按 `valuation.method`（默认 Graham 绝对口径）；下方小字是 PE 分位口径。恒生科技 Graham 偏高、PE 分位低估，这是两套方法的分歧，不是数据错误。
15. **行业等效合理 PE 的覆盖限制**：A 股行业标签依赖东方财富接口，限流较凶；结果按股票缓存（`stock_industry`），每次抓取逐批补齐、中断不丢进度；创业板仅前十大权重（覆盖约 48%，低于 80% 门槛不输出）；美股个股行业用 Nasdaq 全市场筛选器批量接口 + 本地缓存。
16. **FactSet 周报只解析指数级指标**：行业级 forward P/E 在周报中只出现在文字叙述（不全），暂不解析；行业对照请用本项目的行业合理 PE。
17. **债券指数的收益率是代理值**：7-10 年国债指数的准确收益率来自中债估值曲线（不免费），本项目用 10Y 国债收益率近似；两者久期接近但口径不同。债券指数无成交量，市场温度/恐慌度不可用。
18. **美股红利 ETF 缺历史 PE/PB**：发行商页面不提供历史 PE/PB 序列，只展示当前快照；PE/PB 分位、格雷厄姆合理 PE 与综合温度无法计算。可自算 TTM 股息率历史（Wisesheets 拆分调整后分红 ÷ 收盘价）并用股息率分位出结论。NOBL 的 ProShares 官网被 Cloudflare 拦截，PE/股息率取自 Robinhood 基金页（无 PB）。
19. **安卓 App 是 WebView 壳**：抓取、计算与发布仍在 GitHub Actions（或本机）完成，App 不本地抓取；手机“立即更新”依赖 GitHub API 可访问且需自备 PAT（明文存于 App 私有 SharedPreferences）。APK 未上架应用商店，需手动允许安装未知来源应用。
20. **Actions 在海外网络**：国内数据源从 GitHub 服务器访问可能失败或受限流；失败时保留旧数据继续出报告，数据新鲜度请以页面“数据日期”和 Actions 日志为准。

### 路线图

- **Phase 1（进行中）**：中证历史成分/权重重建、成分股财务（TTM 净利润/净资产/分红）、自算 PB/ROE、用成分股分红自算股息率替代推导值、自算 PE 与官方对账。
- **Phase 2**：申万行业分类与行业估值、三种行业修正接入温度、头部成分股明细。
- **Phase 3**：标普500 用 Shiller 长历史 + FRED；纳指100 用 QQQ 持仓 + 成分股财务；恒生科技用 HSI 官方历史 PE/股息率文件。
- **Phase 4**：综合评分历史回测与权重验证。

---

## 12. 定时更新与安卓 App

### 12.1 云端每日自动更新（GitHub Actions）

`.github/workflows/daily-update.yml` 每天北京时间约 **06:30**（22:30 UTC，美股收盘后）与 **18:30**（10:30 UTC，A 股收盘后）各自动运行一次，不需要自己的电脑开机：

1. 从 Actions 缓存恢复 `data/valtool.duckdb`（首次运行解压仓库里的 `seed/valtool.duckdb.gz`）；
2. `python -m indexval.cli fetch` 抓取最新数据（单个数据源失败只警告，保留旧数据继续）；
3. `python -m indexval.cli report` 生成报告；
4. `./publish_reports_pages.sh` 推送到 `gh-pages` 分支（GitHub Pages）；
5. 把更新后的数据库存回 Actions 缓存，供下次增量更新。

手动触发：GitHub 仓库 → Actions → **Daily valuation update** → **Run workflow**；或在安卓 App 里点“立即更新”。

说明：
- GitHub 的定时任务可能有几分钟到几十分钟延迟；公开仓库 Actions 免费且不限分钟数。
- `seed/valtool.duckdb.gz` 只是首次引导用的数据库种子（由本地 `data/valtool.duckdb` 压缩）；之后的增量数据保存在 Actions 缓存里。缓存丢失时会重新从种子开始。
- Actions 运行在海外服务器，中证/东方财富/蛋卷/国证等国内数据源可能限流或访问失败；失败时该指数保留旧值，报告照常生成并发布。可在 Actions 日志中查看每次抓取结果与告警。
- **中证官网 WAF 按 IP 有每日请求配额**（实测一次运行约能成功 4–20 个 `index-perf` 请求，取决于 runner IP 是否已被用过）：一旦返回 403，本轮立即跳过其余 `csindex` 指数（熔断），不空耗时间；抓取顺序按“没有数据优先、数据最旧优先”，下一次运行（新的 runner IP）会继续补齐剩余指数。所以偶尔某个 A 股指数当天没更新是正常现象，下一轮会自动补上。
- Nasdaq 接口在 Actions 上用普通 `requests` 容易读超时，已统一优先走 `curl_cffi`（Chrome TLS 指纹），失败再退回 `requests`；东方财富个股行业标签有缓存，常规运行 2–4 分钟完成。
- Wisesheets（美股 ETF 分红历史）偶尔会返回不含数据的页面，此时保留上次的分红缓存，不影响其他指数。

### 12.2 本机定时更新（可选）

macOS 仍可用 launchd 或 cron 调用：

```bash
# 每天 20:30 更新（示例）
30 20 * * 1-5 cd "/path/to/Money" && /opt/anaconda3/bin/python -m indexval.scheduler.update >> logs/update.log 2>&1
```

注意：交易日与节假日由数据源决定；非交易日抓取不会报错，只是没有新数据。若机器休眠错过时间，下次运行会自动补齐（DuckDB 幂等写入）。

### 12.3 安卓 App

- **下载安装**：手机浏览器打开 <https://shichehu.github.io/indexval/indexval.apk>（汇总页页脚也有“安卓 App 下载”），允许安装未知来源应用即可；USB 调试连接时也可以 `adb install -r dist/indexval.apk`。
- **功能**：
  - WebView 展示 GitHub Pages 报告；站内链接（详情页/返回）在 App 内打开，站外链接交给系统浏览器。
  - 顶部按钮：**刷新**（清缓存重新加载最新页面）、**立即更新**（调用 GitHub Actions `workflow_dispatch`，轮询状态，完成后自动刷新）、**设置**（填写/清除 GitHub Token）。
  - 每日 06:30 自动更新在云端完成，App 只展示最新结果，**不填 Token 也能每天看到新数据**；点“立即更新”才需要 Token。
- **GitHub Token（可选）**：GitHub → Settings → Developer settings → Personal access tokens → **Fine-grained tokens** → Generate new token；Repository access 只选 `ShiCheHU/indexval`；Permissions：**Actions → Read and write**、**Contents → Read**。Token 只保存在手机 App 私有存储（SharedPreferences），不会上传到其他地方。
- **自行编译**（不依赖 Gradle / Android Studio，只需 JDK 17 + Android SDK Build-Tools 34）：

  ```bash
  ./android/build_apk.sh      # 产物：dist/indexval.apk 与 android/indexval.apk
  ```

  首次运行会自动在 `~/.android-keys/` 生成签名密钥与随机密码（不进入仓库，请勿删除，否则覆盖安装会因签名不同失败）。源码在 `android/src/com/indexval/app/MainActivity.java`，最低支持 Android 8.0（API 26），仅申请网络权限，APK 约 30KB。

---

## 13. 免责声明

本项目为个人研究工具，数据来自第三方公开接口，可能存在延迟、缺失或口径差异；所有指标与结论不构成任何投资建议。使用前请自行核对数据，并注意免费接口的使用条款与频率限制。

---

## 附：外部估值参考（公开来源）

除了自算指标，以下是公开、持续更新的估值参考，可用于交叉验证：

| 来源 | 覆盖 | 内容 | 获取方式 |
|---|---|---|---|
| J.P. Morgan Guide to the Markets | 美股/全球 | 标普500 forward P/E（2026Q4 约 19.0x）、CAPE、利润率、行业估值 | 官网免费 PDF，季度更新 |
| FactSet Earnings Insight | 美股 | 标普500 forward P/E、trailing P/E、盈利预期 | advantage.factset.com 免费周报 PDF；**已接入**（标普500 详情页对照） |
| Yardeni Research | 美股/全球 | Forward P/E、Fed 模型（盈利收益率 vs 国债）、ERP | yardeni.com 部分免费图表/archive PDF |
| Damodaran (NYU) | 全球分行业 | 行业股权成本、WACC、ROE、隐含 ERP（2026-01 已更新） | stern.nyu.edu 免费 Excel；**已接入**（行业等效合理 PE，见 5.7.1） |
| Shiller CAPE | 美股 | 标普500 CAPE 长期序列 | econ.yale.edu/~shiller/data/ie_data.xls |
| 韭圈儿（funddb.cn） | A 股/港股/全球 | 指数 PE/PB/股息率及分位 | 网页免费 |
| 且慢估值（qieman.com/idx-eval） | A 股 | 每日指数温度 | 网页免费 |
| 有知有行温度计 | A 股/债市 | 全市场温度、各指数温度 | youzhiyouxing.cn/thermometer |
| 理杏仁（lixinger） | A 股/港股 | PE/PB/股息率多窗口分位 | 部分付费 |
| 集思录 | A 股 | 全市场估值中位 PE/PB 温度 | jisilu.cn/data/indicator |
| 蛋卷估值 | A 股/美股/港股 | PE/PB/股息率及 10 年分位 | danjuanfunds.com（本项目数据源之一） |

口径差异：各家 PE 口径（TTM/静态/forward）、分位窗口（5/10 年/全历史）、低估阈值（蛋卷 30%、理杏仁 20%）都不同，同一指数可能一个平台“低估”、另一个“适中”；建议选 2–3 个交叉验证。

## 附：上传到 GitHub（可选）

```bash
brew install gh          # 首次使用 GitHub CLI
gh auth login            # 浏览器授权

cd "/path/to/Money"
./upload_to_github.sh                 # 默认仓库名 indexval，私有
./upload_to_github.sh my-repo         # 指定仓库名
./upload_to_github.sh my-repo --public
```

脚本会初始化 git、创建首次提交、创建 GitHub 仓库并 push；以后再次运行会提交当前改动并 push。`data/`、`reports/` 由 `.gitignore` 排除，不会上传。

### 发布报告到 GitHub Pages

```bash
./publish_reports_pages.sh
```

脚本会把仓库设为 public，将 `reports/` 推到 `gh-pages` 分支，并启用 GitHub Pages。发布后的页面：

```text
https://shichehu.github.io/indexval/
```

更新报告后重新运行 `python -m indexval.cli report`，再运行 `./publish_reports_pages.sh` 即可。`gh-pages` 分支每次都是新的单提交并 force push，避免历史无限膨胀。
