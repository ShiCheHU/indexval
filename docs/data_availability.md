# 数据源可用性（Phase 0 探测记录）

探测日期：2026-12-02
探测脚本：`python test/probe_data_sources.py`

## 结论摘要

| 数据源 | 状态 | 关键发现 |
|---|---|---|
| 中证 `index-perf`（历史行情 + 滚动 PE + 成交量/成交额） | PASS | 沪深300 2011-06-28 起共有 3683 个有 PE 的交易日；返回 `peg` 即滚动市盈率；`tradingVol`/`tradingValue` 可算市场温度/恐慌度 |
| 中证 `indicator.xls`（最新估值） | PASS | 只有最近约 20 个交易日；含 PE1/PE2（总股本/计算用股本）与股息率1/2；**不含 PB** |
| 中证 `closeweight.xls`（当前权重） | PASS | 沪深300 300 只成分，权重合计 99.99%；当前时点文件，历史时点需另行重建 |
| 中证 8 个目标指数 PE 覆盖 | PASS | 沪深300/中证500/中证800：2011-06-28；中证A50：2023-12-28；科创50：2020-07-06；沪深300红利低波：2018-08-08；中证红利低波：2013-12-05；中金优选300：2018-01-31 |
| 中证全收益指数（推导股息率） | PASS | H00300（沪深300）、H00905（中证500）、930050CNY010（中证A50）、H20740（300红利低波）、H20269（红利低波）；历史可回溯至 2015 或更早 |
| 东方财富中美国债收益率 | PASS | 2004-12-31 ~ 2026-12-02，5844 行；CN10Y 最新 1.5509%；US10Y 偶有缺失 |
| FRED DGS10 | WARN | 本机 read timeout；东方财富已提供 US10Y，暂不影响 |
| Shiller 月度数据 | PASS（连通性） | HTTP 200，Content-Length 1,628,672；完整下载/解析在 Phase 3 实现 |
| Invesco QQQ 持仓下载 | PASS | 普通 requests 返回 406；curl_cffi 模拟 Chrome TLS 后返回 200，104 只持仓（2026-12-01）；Chrome headless 也可作为回退 |
| Nasdaq 官方 NDX 权重导出 | PASS | 101 只成分，权重合计 100.00%；含收盘价、市值、自由流通因子、行业代码；可替代 QQQ 持仓作为权重来源 |
| 恒生指数公司页面 | PASS | 页面可访问；`valueHistoryPub` 可取得 HSTECH 价格（02083.00）与全收益（12083.00）约 5 年日频点位；不含成交量，成交量用 513180 代理 |
| 蛋卷指数估值 | PASS | 当前 PE/PB/ROE/股息率；PE/PB/ROE 周频历史多可回溯到 2016-12 |
| 国证指数（创业板） | PASS | 399006 日频行情、399606（创业板R 全收益）可用；含 volume/amount；sample-detail 可取得前十大权重 |
| Nasdaq 官方行情 | PASS | NDX 日频、SPY ETF 日频可用；SPX 指数不在该免费接口；NDX 指数本身无成交量，用 QQQ ETF 代理 |
| 东方财富 K 线（成交量代理） | PASS | 513180（华夏恒生科技ETF）日频 volume/amount 可用，作为 HSTECH 成交量代理 |
| SPY 持仓 Excel | PASS | SSGA 官网 holdings-daily-us-en-spy.xlsx，约 505 只、权重合计约 99.9% |
| HSI factsheet PDF | PASS | 恒生科技 factsheet 可解析 30 只成份股权重（合计 99.99%） |
| 中证 000688/000906/931069 | PASS | 科创50、中证800、中金优选300 的 index-perf 与 indicator 均可用 |
| Damodaran 行业数据（NYU Stern） | PASS | `wacc.xls`（美国）/`waccemerg.xls`（新兴市场）各 96 个行业、更新于 2026-01-05；`fundgr.xls` 提供行业基本面增速；用于行业等效合理 PE |
| FactSet Earnings Insight 周报 | PASS | advantage.factset.com 免费 PDF（文件名 `EarningsInsight_MMDDYY.pdf`，周五日期，感恩节周不发）；可解析 forward/trailing 12M P/E 及 5/10 年均值、CY 盈利/营收增速预期、bottom-up EPS |
| Nasdaq 个股 summary（行业） | PASS | `api.nasdaq.com/api/quote/{ticker}/summary` 返回 ICB 的 Sector/Industry（如 AAPL → Technology / Computer Manufacturing）；用于美股持仓行业占比，逐票请求 + 本地缓存 |
| 标普官方行业权重导出 | BLOCKED | spglobal.com `idsexport/file.xls` 返回 403（反爬）；SPY 持仓 Excel 的 Sector 列为空；故美股行业用 Nasdaq 个股 summary 聚合 |
| 东方财富 push2（个股行业/成交量） | WARN | 2026-12-10 仍对本机限流（RemoteDisconnected）；A 股行业分类暂时缺失，代码已就绪，解封后自动补齐 |

## ROE 口径差异（美股/港股）

蛋卷的 ROE 可由 `PB / PE` 反推，属于数据商指数口径，不一定是官方指数口径：

- 标普500：蛋卷约 22.6%，与 Goldman 2026 年引用的约 22% 接近；
- 纳斯达克100：蛋卷约 31%，Nasdaq 官方 2026Q2 Fundamentals 约 24.3%，差异较大，可能来自盈利/净资产口径或前瞻数据；
- 恒生科技：蛋卷约 11.6%，仅作参考。

因此 ROE 只展示、不进入综合温度；详情页会标注“口径可能与官方不同”。若要精确，需要接 Nasdaq/S&P 官方 fundamentals 或自算成分股 ROE。

## PE 口径差异（待进一步核对）

2026-12-02 沪深300：`index-perf` 的 `peg`（滚动 PE）= 13.29；`indicator.xls` 的 PE1（总股本）= 13.98、PE2（计算用股本）= 15.34。三者口径不同（滚动盈利 vs 总股本/计算用股本，且可能涉及负利润处理），自算 PE 时必须记录口径并与官方值对账，不能直接混用。

## 对实现的影响

1. **A 股 Phase 1 可以先跑通**：官方 PE-TTM 历史（2011 起）足以计算 PE 分位、ERP、格雷厄姆与风险指标；最新估值文件提供当前股息率。
2. **PB/ROE 暂时用蛋卷补充**：中证公开文件不含 PB；蛋卷提供指数级 PB/ROE 周频历史，已接入报告。真正的成分股自算仍是 Phase 1 后续工作，届时与蛋卷对账。
3. **历史股息率已解决**：用中证全收益指数与价格指数的 12 个月收益差推导；2026-12-02 沪深300 自算 2.39% vs 官方静态 2.96%，300红利低波 4.78% vs 官方 4.17%，差异来自口径/分红窗口；报告已按官方最新值比例校准，分位不受影响。
4. **历史成分/权重仍是最大不确定项**：官网静态文件是“当前”快照；需用指数调整公告 + ETF 半年报/年报全持仓 + 每月归档来重建。Phase 0 仅验证了当前文件可用。
5. **A50 历史太短**：PE 只有 2023-12 至今，分位不可信；报告已自动标注。
6. **纳指100 的 QQQ 路径已打通**：普通 requests 返回 406，但 `curl_cffi` 模拟 Chrome TLS 后可获取 QQQ 完整持仓（104 只）；Nasdaq 官方 NDX 权重导出可作交叉验证。Chrome headless 作为回退。当前估值先用蛋卷 NDX 周频数据，QQQ 持仓保留给后续成分股自算。
7. **恒生科技**：页面可访问；`valueHistoryPub` 可取约 5 年日频点位（02083.00 价格、12083.00 全收益），蛋卷 HKHSTECH 提供 2020-07 起的周频 PE/PB/ROE。历史股息率已用价格/全收益收益差推导。官方历史 PE/股息率 Excel 链接在页面上存在但直连返回 404，暂未接入。指数 2026-12-07 扩容至 50 只，历史可比性要标注。
8. **标普500**：SPX 不在 Nasdaq 免费历史接口；价格用 SPY ETF 代理，估值用蛋卷 SP500。若需要长历史，后续接 Shiller 月度数据。
9. **创业板**：国证 CNI 提供 399006/399606 日频行情；估值用蛋卷 SZ399006 周频 PE/PB/ROE。
10. **“中证A800”**：公开资料中没有该官方指数；本项目按中证800（000906）配置。若用户指中证A500，改配置代码即可。
11. **中证 WAF 限流**：短时间大量请求 `index-perf` 可能返回 403 拦截页；本地已抓数据不受影响，`report` 可继续用旧数据。建议降低频率，必要时等待一段时间再重试。

## 下一步（Phase 1）

- [ ] 验证中证指数调整公告的抓取方式与历史覆盖（半年度+临时调整）。
- [ ] 设计“当前快照 + 调整公告 + ETF 定期报告”的历史成分重建方案。
- [ ] 接入东财/巨潮财务数据（归母净利润 TTM、归母净资产、分红、公告日期）。
- [ ] 自算 PB/ROE/股息率并与蛋卷/官方 PE/股息率对账。
- [x] 把 `pb_percentile` 与 `dividend_yield_percentile` 接入温度与汇总表；ROE 先展示、不进温度。
- [ ] 标普500 接入 Shiller 长历史；恒生科技尝试 HSI 官方历史 PE/股息率文件。
