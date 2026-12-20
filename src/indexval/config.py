"""配置加载与校验。

功能：
    读取 config/settings.yaml 与 config/indices.yaml，转换为带类型的 dataclass，
    并在加载时完成必要校验，避免错误配置进入计算流程。

用法：
    from indexval.config import load_settings, load_indices
    settings = load_settings()                  # 默认项目根目录下的 config/settings.yaml
    indices = load_indices()                    # 默认 config/indices.yaml
    settings, indices = load_settings(path), load_indices()

所有路径字段（data_dir/reports_dir/db_path）均相对项目根目录解析；若配置为绝对
路径则原样使用。项目根目录默认由本文件位置推导，即 Money/。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Iterable, Mapping

import yaml

ALLOWED_METHODS = {"graham", "pe_percentile", "erp", "composite"}
ALLOWED_PROVIDERS = {"csindex", "danjuan", "shiller", "qqq", "hsi", "cni", "nasdaq", "etf"}
ALLOWED_PRICE_PROVIDERS = {"cni", "nasdaq", "hsi", "eastmoney"}
ALLOWED_FREQUENCIES = {"monthly", "weekly"}
ALLOWED_ERP_MODES = {"difference", "ratio"}


class ConfigError(ValueError):
    """配置内容不合法时抛出。"""


def default_project_root() -> Path:
    """返回项目根目录（Money/）。

    Returns:
        Path: src/indexval/config.py 的上两级目录。
    """
    return Path(__file__).resolve().parents[2]


def _load_yaml(path: Path) -> dict[str, Any]:
    """读取 YAML 文件并确认顶层是映射。

    Args:
        path: YAML 文件路径。

    Returns:
        解析后的字典。

    Raises:
        ConfigError: 文件不存在、YAML 解析失败或顶层不是映射。
    """
    if not path.exists():
        raise ConfigError(f"配置文件不存在: {path}")
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:  # pragma: no cover - 由 PyYAML 决定异常类型
        raise ConfigError(f"YAML 解析失败: {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ConfigError(f"配置文件顶层必须是映射: {path}")
    return data


def _section(data: Mapping[str, Any], key: str) -> Mapping[str, Any]:
    """取出配置中的一节，不存在时返回空映射。

    Args:
        data: 顶层配置。
        key: 节名。

    Returns:
        该节的映射。
    """
    value = data.get(key, {})
    if value is None:
        return {}
    if not isinstance(value, Mapping):
        raise ConfigError(f"配置节 {key!r} 必须是映射")
    return value


def _resolve(root: Path, value: str | Path) -> Path:
    """把配置中的相对路径解析为绝对路径。

    Args:
        root: 项目根目录。
        value: 配置中的路径。

    Returns:
        绝对路径；若 value 已是绝对路径则原样返回。
    """
    path = Path(value).expanduser()
    return path if path.is_absolute() else (root / path).resolve()


def _parse_bands(raw: Any, name: str) -> tuple[tuple[float, str], ...]:
    """解析阈值分档配置。

    Args:
        raw: YAML 中的列表，元素形如 {"upper": 20, "label": "低估"}。
        name: 用于报错的配置名。

    Returns:
        按 upper 升序排列的 (上限, 标签) 元组。

    Raises:
        ConfigError: 结构错误或未按上限升序排列。
    """
    if not isinstance(raw, list) or not raw:
        raise ConfigError(f"{name} 必须是非空列表")
    bands: list[tuple[float, str]] = []
    for item in raw:
        if not isinstance(item, Mapping) or "upper" not in item or "label" not in item:
            raise ConfigError(f"{name} 的每一项必须包含 upper 和 label: {item!r}")
        bands.append((float(item["upper"]), str(item["label"])))
    uppers = [b[0] for b in bands]
    if uppers != sorted(uppers):
        raise ConfigError(f"{name} 必须按 upper 升序排列")
    return tuple(bands)


@dataclass(frozen=True)
class ProjectSettings:
    """项目路径与基础设置。"""

    root: Path
    timezone: str
    data_dir: Path
    reports_dir: Path
    db_path: Path


@dataclass(frozen=True)
class FetchSettings:
    """HTTP 抓取设置。"""

    timeout_seconds: float = 30.0
    retries: int = 3
    user_agent: str = "indexval/0.1"
    rate_limit_seconds: float = 0.5


@dataclass(frozen=True)
class ValuationSettings:
    """估值计算口径。"""

    method: str = "graham"
    pe_type: str = "ttm"
    history_frequency: str = "monthly"
    recent_daily_days: int = 365
    percentile_windows_years: tuple[int | None, ...] = (5, 10, None)
    erp_mode: str = "difference"
    negative_earnings_primary: str = "include"
    show_excluding: bool = True
    dividend_yield_lookback_days: int = 252
    dividend_yield_anchor_to_official: bool = True


@dataclass(frozen=True)
class GrahamSettings:
    """格雷厄姆公式参数（可在 YAML 中修改）。"""

    base_pe: float = 8.5
    growth_multiplier: float = 2.0
    bond_adjustment: float = 4.4
    bond_yield_field: str = "cn_10y"
    growth_window_years: float = 5.0
    growth_min_years: float = 2.0
    growth_min_pct: float = 0.0
    growth_max_pct: float = 15.0
    min_bond_yield_pct: float = 0.0
    max_fair_pe: float | None = None
    graham_number_multiplier: float = 22.5
    apply_industry_growth: bool = True
    growth_overrides: Mapping[str, float] = field(default_factory=dict)
    conclusion_mode: str = "absolute"  # absolute | percentile


@dataclass(frozen=True)
class IndustrySettings:
    """行业修正设置。"""

    classification: str = "sw_l1"
    methods: tuple[str, ...] = (
        "sector_relative_percentile",
        "composition_adjusted_history",
        "graham_sector_growth",
    )
    min_sector_coverage: float = 0.8
    # Damodaran 行业合理 PE（等效合理 PE）
    damodaran_default_universe: str = "emerging"  # 非美市场默认
    damodaran_us_markets: tuple[str, ...] = ("US",)  # 这些市场用 us 口径
    damodaran_min_spread_pct: float = 2.5  # Gordon 模型最低 r-g 差（百分点）
    damodaran_growth_min_pct: float = 0.0  # 行业增速下限（%）
    damodaran_growth_max_pct: float = 5.0  # 行业增速上限（%，永续模型）
    damodaran_fallback_to_index_growth: bool = True  # 行业增速缺失时用指数级 g
    damodaran_emerging_uses_index_growth: bool = True  # 新兴市场统一用指数级 g
    damodaran_index_growth_window_years: float = 10.0  # 指数级 g 的回看年数（永续模型用更长窗口）
    damodaran_use_for_conclusion: bool = True  # 覆盖率达标时优先用于结论
    label_map: Mapping[str, str | list[str]] = field(default_factory=dict)
    growth_index_map: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class ScoreSettings:
    """综合估值温度设置。"""

    weights: Mapping[str, float] = field(default_factory=dict)
    bands: tuple[tuple[float, str], ...] = (
        (20, "低估"),
        (40, "偏低"),
        (60, "合理"),
        (80, "偏高"),
        (100, "高估"),
    )


@dataclass(frozen=True)
class RiskSettings:
    """风险指标窗口设置。"""

    window_years: int = 1


@dataclass(frozen=True)
class SentimentSettings:
    """市场温度/恐慌度设置。"""

    window_days: int = 30
    baseline_years: float = 3.0
    min_observations: int = 120


@dataclass(frozen=True)
class ReportSettings:
    """HTML 报告设置。"""

    title: str = "指数估值观察"
    default_window_years: float = 10.0
    include_plotly_inline: bool = True
    min_history_years_warning: float = 5.0
    graham_conclusion_bands: tuple[tuple[float, str], ...] = ()
    cheap_percentile_conclusion_bands: tuple[tuple[float, str], ...] = ()


@dataclass(frozen=True)
class Settings:
    """全部配置的聚合对象。"""

    project: ProjectSettings
    fetch: FetchSettings
    valuation: ValuationSettings
    graham: GrahamSettings
    industry: IndustrySettings
    score: ScoreSettings
    risk: RiskSettings
    sentiment: SentimentSettings
    report: ReportSettings
    schedule: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class FundCodes:
    """指数对应的场内/场外基金代码。"""

    etf: str | None = None
    otf: str | None = None


@dataclass(frozen=True)
class IndexConfig:
    """单个指数的注册信息。"""

    id: str
    name: str
    index_code: str
    market: str
    currency: str
    provider: str
    benchmark_rate: str
    start_date: date
    enabled: bool
    color: str
    funds: FundCodes
    notes: str = ""
    badge_label: str | None = None
    total_return_code: str | None = None
    danjuan_code: str | None = None
    price_provider: str | None = None
    price_code: str | None = None
    price_asset_class: str = "index"
    volume_provider: str | None = None
    volume_code: str | None = None
    volume_asset_class: str = "index"
    category: str = "其他"
    sort_order: int = 1000
    asset_class: str = "equity"  # equity | bond（债券指数无 PE/PB，用收益率分位估值）

    @property
    def badge(self) -> str:
        """返回用于汇总表图标的短标签。

        Returns:
            str: 配置的 badge；未配置时使用指数名称前 4 个字符。
        """
        return self.badge_label or self.name[:4]


def _parse_date(value: Any, name: str) -> date:
    """把 YYYY-MM-DD 字符串解析为 date。

    Args:
        value: 配置值。
        name: 字段名，用于报错。

    Returns:
        datetime.date。

    Raises:
        ConfigError: 格式错误。
    """
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value))
    except ValueError as exc:
        raise ConfigError(f"{name} 日期格式必须为 YYYY-MM-DD: {value!r}") from exc


def load_settings(path: str | Path | None = None, project_root: str | Path | None = None) -> Settings:
    """加载并校验全局设置。

    Args:
        path: settings.yaml 路径；默认 <project_root>/config/settings.yaml。
        project_root: 项目根目录；默认由包位置推导。

    Returns:
        Settings: 带类型的配置对象。

    Raises:
        ConfigError: 配置缺失或取值非法。
    """
    root = Path(project_root).resolve() if project_root else default_project_root()
    settings_path = Path(path).expanduser() if path else root / "config" / "settings.yaml"
    if not settings_path.is_absolute():
        settings_path = (root / settings_path).resolve()
    data = _load_yaml(settings_path)

    project_raw = _section(data, "project")
    data_dir = _resolve(root, project_raw.get("data_dir", "data"))
    reports_dir = _resolve(root, project_raw.get("reports_dir", "reports"))
    db_path = _resolve(root, project_raw.get("db_path", data_dir / "valtool.duckdb"))
    project = ProjectSettings(
        root=root,
        timezone=str(project_raw.get("timezone", "Asia/Shanghai")),
        data_dir=data_dir,
        reports_dir=reports_dir,
        db_path=db_path,
    )

    fetch_raw = _section(data, "fetch")
    fetch = FetchSettings(
        timeout_seconds=float(fetch_raw.get("timeout_seconds", 30)),
        retries=int(fetch_raw.get("retries", 3)),
        user_agent=str(fetch_raw.get("user_agent", "indexval/0.1")),
        rate_limit_seconds=float(fetch_raw.get("rate_limit_seconds", 0.5)),
    )

    val_raw = _section(data, "valuation")
    method = str(val_raw.get("method", "graham"))
    if method not in ALLOWED_METHODS:
        raise ConfigError(f"valuation.method 必须是 {sorted(ALLOWED_METHODS)} 之一，得到 {method!r}")
    frequency = str(val_raw.get("history_frequency", "monthly"))
    if frequency not in ALLOWED_FREQUENCIES:
        raise ConfigError(f"valuation.history_frequency 必须是 {sorted(ALLOWED_FREQUENCIES)} 之一")
    erp_raw = _section(val_raw, "erp")
    erp_mode = str(erp_raw.get("mode", "difference"))
    if erp_mode not in ALLOWED_ERP_MODES:
        raise ConfigError(f"valuation.erp.mode 必须是 {sorted(ALLOWED_ERP_MODES)} 之一")
    negative_raw = _section(val_raw, "negative_earnings")
    negative_primary = str(negative_raw.get("primary", "include"))
    if negative_primary not in {"include", "exclude"}:
        raise ConfigError("valuation.negative_earnings.primary 必须是 include 或 exclude")
    windows_raw = val_raw.get("percentile_windows_years", [5, 10, None])
    if not isinstance(windows_raw, list) or not windows_raw:
        raise ConfigError("valuation.percentile_windows_years 必须是非空列表")
    windows = tuple(None if w is None else float(w) for w in windows_raw)
    dividend_raw = _section(val_raw, "dividend_yield")
    lookback_days = int(dividend_raw.get("lookback_days", 252))
    if lookback_days < 1:
        raise ConfigError("valuation.dividend_yield.lookback_days 必须 >= 1")
    valuation = ValuationSettings(
        method=method,
        pe_type=str(val_raw.get("pe_type", "ttm")),
        history_frequency=frequency,
        recent_daily_days=int(val_raw.get("recent_daily_days", 365)),
        percentile_windows_years=windows,
        erp_mode=erp_mode,
        negative_earnings_primary=negative_primary,
        show_excluding=bool(negative_raw.get("show_excluding", True)),
        dividend_yield_lookback_days=lookback_days,
        dividend_yield_anchor_to_official=bool(
            dividend_raw.get("anchor_to_official", True)
        ),
    )

    graham_raw = _section(data, "graham")
    overrides_raw = graham_raw.get("growth_overrides", {}) or {}
    if not isinstance(overrides_raw, Mapping):
        raise ConfigError("graham.growth_overrides 必须是映射")
    conclusion_mode = str(graham_raw.get("conclusion_mode", "absolute"))
    if conclusion_mode not in {"absolute", "percentile"}:
        raise ConfigError("graham.conclusion_mode 必须是 absolute 或 percentile")
    graham = GrahamSettings(
        base_pe=float(graham_raw.get("base_pe", 8.5)),
        growth_multiplier=float(graham_raw.get("growth_multiplier", 2.0)),
        bond_adjustment=float(graham_raw.get("bond_adjustment", 4.4)),
        bond_yield_field=str(graham_raw.get("bond_yield_field", "cn_10y")),
        growth_window_years=float(graham_raw.get("growth_window_years", 5.0)),
        growth_min_years=float(graham_raw.get("growth_min_years", 2.0)),
        growth_min_pct=float(graham_raw.get("growth_min_pct", 0.0)),
        growth_max_pct=float(graham_raw.get("growth_max_pct", 15.0)),
        min_bond_yield_pct=float(graham_raw.get("min_bond_yield_pct", 0.0)),
        max_fair_pe=(
            float(graham_raw["max_fair_pe"])
            if graham_raw.get("max_fair_pe") is not None
            else None
        ),
        graham_number_multiplier=float(graham_raw.get("graham_number_multiplier", 22.5)),
        apply_industry_growth=bool(graham_raw.get("apply_industry_growth", True)),
        growth_overrides={str(k): float(v) for k, v in overrides_raw.items()},
        conclusion_mode=conclusion_mode,
    )
    if graham.growth_min_pct >= graham.growth_max_pct:
        raise ConfigError("graham.growth_min_pct 必须小于 growth_max_pct")

    industry_raw = _section(data, "industry")
    methods = industry_raw.get(
        "methods",
        ["sector_relative_percentile", "composition_adjusted_history", "graham_sector_growth"],
    )
    if not isinstance(methods, list) or not methods:
        raise ConfigError("industry.methods 必须是非空列表")
    damodaran_raw = industry_raw.get("damodaran", {}) or {}
    label_map_raw = industry_raw.get("label_map", {}) or {}
    if not isinstance(label_map_raw, Mapping):
        raise ConfigError("industry.label_map 必须是映射")
    label_map: dict[str, str | list[str]] = {}
    for key, value in label_map_raw.items():
        if isinstance(value, list):
            label_map[str(key)] = [str(v) for v in value]
        else:
            label_map[str(key)] = str(value)
    industry = IndustrySettings(
        classification=str(industry_raw.get("classification", "sw_l1")),
        methods=tuple(str(m) for m in methods),
        min_sector_coverage=float(industry_raw.get("min_sector_coverage", 0.8)),
        damodaran_default_universe=str(
            damodaran_raw.get("default_universe", "emerging")
        ),
        damodaran_us_markets=tuple(
            str(m) for m in damodaran_raw.get("us_markets", ["US"])
        ),
        damodaran_min_spread_pct=float(damodaran_raw.get("min_spread_pct", 2.5)),
        damodaran_growth_min_pct=float(damodaran_raw.get("growth_min_pct", 0.0)),
        damodaran_growth_max_pct=float(damodaran_raw.get("growth_max_pct", 5.0)),
        damodaran_fallback_to_index_growth=bool(
            damodaran_raw.get("fallback_to_index_growth", True)
        ),
        damodaran_emerging_uses_index_growth=bool(
            damodaran_raw.get("emerging_uses_index_growth", True)
        ),
        damodaran_index_growth_window_years=float(
            damodaran_raw.get("index_growth_window_years", 10.0)
        ),
        damodaran_use_for_conclusion=bool(
            damodaran_raw.get("use_for_conclusion", True)
        ),
        label_map=label_map,
        growth_index_map={
            str(k): str(v)
            for k, v in (industry_raw.get("damodaran", {}) or {}).get(
                "growth_index_map", {}
            ).items()
        },
    )
    if not 0 < industry.min_sector_coverage <= 1:
        raise ConfigError("industry.min_sector_coverage 必须在 (0, 1] 内")
    if industry.damodaran_min_spread_pct <= 0:
        raise ConfigError("industry.damodaran.min_spread_pct 必须为正数")
    if industry.damodaran_default_universe not in {"us", "emerging"}:
        raise ConfigError("industry.damodaran.default_universe 只能是 us 或 emerging")

    score_raw = _section(data, "score")
    weights_raw = score_raw.get("weights", {}) or {}
    if not isinstance(weights_raw, Mapping):
        raise ConfigError("score.weights 必须是映射")
    weights = {str(k): float(v) for k, v in weights_raw.items()}
    if any(v < 0 for v in weights.values()):
        raise ConfigError("score.weights 不能为负数")
    if weights and sum(weights.values()) <= 0:
        raise ConfigError("score.weights 至少有一个正权重")
    score = ScoreSettings(
        weights=weights,
        bands=_parse_bands(score_raw.get("bands", [
            {"upper": 20, "label": "低估"},
            {"upper": 40, "label": "偏低"},
            {"upper": 60, "label": "合理"},
            {"upper": 80, "label": "偏高"},
            {"upper": 100, "label": "高估"},
        ]), "score.bands"),
    )

    risk_raw = _section(data, "risk")
    risk_window_years = int(risk_raw.get("window_years", 1))
    if risk_window_years not in {1, 3}:
        raise ConfigError("risk.window_years 只能是 1 或 3")
    risk = RiskSettings(window_years=risk_window_years)

    sentiment_raw = _section(data, "sentiment")
    window_days = int(sentiment_raw.get("window_days", 30))
    baseline_years = float(sentiment_raw.get("baseline_years", 3.0))
    min_observations = int(sentiment_raw.get("min_observations", 120))
    if window_days < 2:
        raise ConfigError("sentiment.window_days 必须 >= 2")
    if baseline_years <= 0:
        raise ConfigError("sentiment.baseline_years 必须 > 0")
    if min_observations < window_days:
        raise ConfigError("sentiment.min_observations 必须 >= window_days")
    sentiment = SentimentSettings(
        window_days=window_days,
        baseline_years=baseline_years,
        min_observations=min_observations,
    )

    report_raw = _section(data, "report")
    conclusion_raw = _section(report_raw, "conclusion_bands")
    graham_bands = _parse_bands(
        conclusion_raw.get("graham_margin_pct", [
            {"upper": -30, "label": "高估"},
            {"upper": -10, "label": "偏高"},
            {"upper": 10, "label": "合理"},
            {"upper": 30, "label": "低估"},
            {"upper": 100000, "label": "显著低估"},
        ]),
        "report.conclusion_bands.graham_margin_pct",
    )
    cheap_bands = _parse_bands(
        conclusion_raw.get("cheap_percentile", [
            {"upper": 20, "label": "高估"},
            {"upper": 40, "label": "偏高"},
            {"upper": 60, "label": "合理"},
            {"upper": 80, "label": "偏低"},
            {"upper": 100, "label": "低估"},
        ]),
        "report.conclusion_bands.cheap_percentile",
    )
    report = ReportSettings(
        title=str(report_raw.get("title", "指数估值观察")),
        default_window_years=float(report_raw.get("default_window_years", 10.0)),
        include_plotly_inline=bool(report_raw.get("include_plotly_inline", True)),
        min_history_years_warning=float(report_raw.get("min_history_years_warning", 5.0)),
        graham_conclusion_bands=graham_bands,
        cheap_percentile_conclusion_bands=cheap_bands,
    )

    schedule = dict(_section(data, "schedule"))
    return Settings(
        project=project,
        fetch=fetch,
        valuation=valuation,
        graham=graham,
        industry=industry,
        score=score,
        risk=risk,
        sentiment=sentiment,
        report=report,
        schedule=schedule,
    )


def load_indices(path: str | Path | None = None, project_root: str | Path | None = None) -> list[IndexConfig]:
    """加载并校验指数注册表。

    Args:
        path: indices.yaml 路径；默认 <project_root>/config/indices.yaml。
        project_root: 项目根目录；默认由包位置推导。

    Returns:
        list[IndexConfig]: 指数配置列表（含 enabled=false 的条目）。

    Raises:
        ConfigError: 字段缺失、重复 id/code、provider 非法等。
    """
    root = Path(project_root).resolve() if project_root else default_project_root()
    indices_path = Path(path).expanduser() if path else root / "config" / "indices.yaml"
    if not indices_path.is_absolute():
        indices_path = (root / indices_path).resolve()
    data = _load_yaml(indices_path)
    raw_indices = data.get("indices")
    if not isinstance(raw_indices, list) or not raw_indices:
        raise ConfigError("indices.yaml 必须包含非空 indices 列表")

    result: list[IndexConfig] = []
    seen_ids: set[str] = set()
    seen_codes: set[str] = set()
    for item in raw_indices:
        if not isinstance(item, Mapping):
            raise ConfigError(f"指数配置必须是映射: {item!r}")
        required = ["id", "name", "index_code", "market", "provider", "start_date"]
        missing = [key for key in required if key not in item]
        if missing:
            raise ConfigError(f"指数配置缺少字段 {missing}: {item!r}")
        idx_id = str(item["id"])
        code = str(item["index_code"])
        if idx_id in seen_ids:
            raise ConfigError(f"指数 id 重复: {idx_id}")
        if code in seen_codes:
            raise ConfigError(f"指数代码重复: {code}")
        seen_ids.add(idx_id)
        seen_codes.add(code)
        provider = str(item["provider"])
        if provider not in ALLOWED_PROVIDERS:
            raise ConfigError(f"不支持的 provider {provider!r}（{idx_id}）")
        price_provider = str(item["price_provider"]) if item.get("price_provider") else None
        if price_provider is not None and price_provider not in ALLOWED_PRICE_PROVIDERS:
            raise ConfigError(f"不支持的 price_provider {price_provider!r}（{idx_id}）")
        if provider == "danjuan" and not (item.get("danjuan_code") or item.get("index_code")):
            raise ConfigError(f"provider=danjuan 时必须提供 danjuan_code 或 index_code（{idx_id}）")
        if provider == "danjuan" and price_provider is None:
            raise ConfigError(f"provider=danjuan 时必须提供 price_provider（{idx_id}）")
        volume_provider = str(item["volume_provider"]) if item.get("volume_provider") else None
        if volume_provider is not None and volume_provider not in ALLOWED_PRICE_PROVIDERS:
            raise ConfigError(f"不支持的 volume_provider {volume_provider!r}（{idx_id}）")
        funds_raw = item.get("funds") or {}
        if not isinstance(funds_raw, Mapping):
            raise ConfigError(f"funds 必须是映射（{idx_id}）")
        funds = FundCodes(
            etf=str(funds_raw["etf"]) if funds_raw.get("etf") else None,
            otf=str(funds_raw["otf"]) if funds_raw.get("otf") else None,
        )
        asset_class = str(item.get("asset_class", "equity"))
        if asset_class not in {"equity", "bond", "etf"}:
            raise ConfigError(
                f"asset_class 只能是 equity/bond/etf（{idx_id}）: {asset_class!r}"
            )
        result.append(
            IndexConfig(
                id=idx_id,
                name=str(item["name"]),
                index_code=code,
                market=str(item["market"]),
                currency=str(item.get("currency", "CNY")),
                provider=provider,
                benchmark_rate=str(item.get("benchmark_rate", "cn_10y")),
                start_date=_parse_date(item["start_date"], f"{idx_id}.start_date"),
                enabled=bool(item.get("enabled", True)),
                color=str(item.get("color", "#607D8B")),
                funds=funds,
                notes=str(item.get("notes", "")),
                badge_label=str(item["badge"]) if item.get("badge") else None,
                total_return_code=(
                    str(item["total_return_code"]) if item.get("total_return_code") else None
                ),
                danjuan_code=(
                    str(item["danjuan_code"]) if item.get("danjuan_code") else None
                ),
                price_provider=price_provider,
                price_code=(
                    str(item["price_code"]) if item.get("price_code") else None
                ),
                price_asset_class=str(item.get("price_asset_class", "index")),
                volume_provider=volume_provider,
                volume_code=(
                    str(item["volume_code"]) if item.get("volume_code") else None
                ),
                volume_asset_class=str(item.get("volume_asset_class", "index")),
                category=str(item.get("category", "其他")),
                sort_order=int(item.get("sort_order", 1000)),
                asset_class=asset_class,
            )
        )
    return result


def select_indices(
    indices: Iterable[IndexConfig],
    ids: Iterable[str] | None = None,
    include_disabled: bool = False,
) -> list[IndexConfig]:
    """按 id 过滤指数列表。

    Args:
        indices: 全部指数配置。
        ids: 需要保留的指数 id；None 表示不过滤。
        include_disabled: 是否保留 enabled=false 的指数。

    Returns:
        list[IndexConfig]: 过滤后的列表。

    Raises:
        ConfigError: ids 中包含未知 id。
    """
    all_items = list(indices)
    known = {item.id for item in all_items}
    if ids is not None:
        requested = list(ids)
        unknown = sorted(set(requested) - known)
        if unknown:
            raise ConfigError(f"未知指数 id: {unknown}")
        wanted = set(requested)
        all_items = [item for item in all_items if item.id in wanted]
    if not include_disabled:
        all_items = [item for item in all_items if item.enabled]
    return all_items
