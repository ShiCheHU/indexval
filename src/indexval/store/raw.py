"""原始数据快照归档。

功能：
    把每次抓取的原始响应写入本地，按“来源/日期/时间”分层，供口径核对、
    断点补抓与时点复现使用。原始文件不覆盖、不修改。

约定：
    - JSON 响应压缩为 .json.gz；Excel/二进制文件保留原扩展名。
    - 文件名中的时间戳精确到秒，避免同一天多次抓取互相覆盖。
    - 写入采用临时文件 + 原子替换，避免中断产生半截文件。

用法：
    from indexval.store.raw import archive_json, archive_bytes
    archive_json(Path("data"), "csindex", "perf_000300", payload)
    archive_bytes(Path("data"), "csindex", "indicator_000300", content, ".xls")
"""

from __future__ import annotations

import gzip
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

_SAFE_PATTERN = re.compile(r"[^0-9A-Za-z_.-]+")


def safe_name(name: str) -> str:
    """把名称转换为适合文件名的字符串。

    Args:
        name: 原始名称。

    Returns:
        仅保留字母、数字、下划线、点与连字符的名称。
    """
    cleaned = _SAFE_PATTERN.sub("_", str(name)).strip("._")
    return cleaned or "data"


def _timestamp(fetched_at: datetime | None) -> tuple[datetime, str]:
    """生成抓取时间与文件时间戳。

    Args:
        fetched_at: 指定时间；None 使用当前时间。

    Returns:
        (datetime, HHMMSS 字符串)。
    """
    moment = fetched_at or datetime.now()
    return moment, moment.strftime("%H%M%S")


def _atomic_write(path: Path, data: bytes) -> Path:
    """原子写入字节。

    Args:
        path: 目标路径。
        data: 内容。

    Returns:
        目标路径。
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = path.with_name(path.name + ".tmp")
    temp_path.write_bytes(data)
    temp_path.replace(path)
    return path


def archive_json(
    root: Path,
    source: str,
    name: str,
    payload: Any,
    fetched_at: datetime | None = None,
) -> Path:
    """归档 JSON 响应（gzip 压缩）。

    Args:
        root: 数据根目录（通常是 settings.project.data_dir）。
        source: 数据源名称，如 csindex、eastmoney。
        name: 数据名称，如 perf_000300。
        payload: 可 JSON 序列化的对象。
        fetched_at: 抓取时间；默认当前时间。

    Returns:
        归档文件路径。
    """
    moment, clock = _timestamp(fetched_at)
    day = moment.strftime("%Y-%m-%d")
    path = root / "raw" / safe_name(source) / day / f"{safe_name(name)}_{clock}.json.gz"
    data = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return _atomic_write(path, gzip.compress(data))


def archive_bytes(
    root: Path,
    source: str,
    name: str,
    content: bytes,
    suffix: str = ".bin",
    fetched_at: datetime | None = None,
) -> Path:
    """归档二进制响应（如 Excel）。

    Args:
        root: 数据根目录。
        source: 数据源名称。
        name: 数据名称。
        content: 字节内容。
        suffix: 文件扩展名（含点），默认 .bin。
        fetched_at: 抓取时间；默认当前时间。

    Returns:
        归档文件路径。
    """
    moment, clock = _timestamp(fetched_at)
    day = moment.strftime("%Y-%m-%d")
    extension = suffix if suffix.startswith(".") else f".{suffix}"
    path = root / "files" / safe_name(source) / day / f"{safe_name(name)}_{clock}{extension}"
    return _atomic_write(path, content)
