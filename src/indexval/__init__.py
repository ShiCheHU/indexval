"""indexval —— 指数估值、风险与投资价值分析工具。

模块划分：
    adapters  数据抓取（中证指数、利率、美股/港股，按 Phase 逐步实现）
    compute   纯计算（估值、分位、增长、格雷厄姆、行业修正、风险、综合温度）
    store     本地存储（DuckDB + 原始快照）
    viz       静态 HTML 报告（Plotly，可缩放/平移）
    cli       命令行入口

用法示例：
    python -m indexval.cli fetch
    python -m indexval.cli report --method graham
    python -m indexval.cli update
"""

__version__ = "0.1.0"
