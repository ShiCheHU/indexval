"""HTTP 客户端与数据源异常。

功能：
    统一处理超时、重试、退避、限速与 User-Agent，供各数据源适配器复用。

用法：
    from indexval.adapters.base import HttpClient
    client = HttpClient(timeout_seconds=30, retries=3, user_agent="indexval/0.1")
    payload = client.get_json("https://example.com/api", params={"a": 1})
"""

from __future__ import annotations

import logging
import time
from typing import Any, Mapping

import requests

LOGGER = logging.getLogger(__name__)


class DataSourceError(RuntimeError):
    """数据源请求或解析失败。"""


class HttpClient:
    """带重试与限速的 HTTP 客户端。

    Attributes:
        timeout_seconds: 单次请求超时（秒）。
        retries: 失败重试次数（不含首次）。
        user_agent: 请求头 User-Agent。
        rate_limit_seconds: 两次请求之间的最小间隔。
    """

    def __init__(
        self,
        timeout_seconds: float = 30.0,
        retries: int = 3,
        user_agent: str = "indexval/0.1",
        rate_limit_seconds: float = 0.5,
    ) -> None:
        self.timeout_seconds = float(timeout_seconds)
        self.retries = max(0, int(retries))
        self.rate_limit_seconds = max(0.0, float(rate_limit_seconds))
        self.session = requests.Session()
        self.session.headers.update(
            {
                "User-Agent": user_agent,
                "Accept": "*/*",
                "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            }
        )
        self._last_request_at = 0.0

    def _sleep_for_rate_limit(self) -> None:
        """确保两次请求之间满足最小间隔。

        Returns:
            None
        """
        elapsed = time.monotonic() - self._last_request_at
        remaining = self.rate_limit_seconds - elapsed
        if remaining > 0:
            time.sleep(remaining)

    def _request(self, method: str, url: str, **kwargs: Any) -> requests.Response:
        """执行一次带重试的请求。

        Args:
            method: HTTP 方法。
            url: 请求地址。
            **kwargs: 传给 requests 的参数（params/json/headers 等）。

        Returns:
            requests.Response: 状态码为 2xx 的响应。

        Raises:
            DataSourceError: 重试耗尽或收到非 2xx 响应。
        """
        last_error: Exception | None = None
        for attempt in range(self.retries + 1):
            self._sleep_for_rate_limit()
            try:
                response = self.session.request(
                    method,
                    url,
                    timeout=self.timeout_seconds,
                    **kwargs,
                )
                self._last_request_at = time.monotonic()
                if response.status_code >= 500 or response.status_code == 429:
                    raise DataSourceError(
                        f"HTTP {response.status_code} from {url}"
                    )
                if response.status_code >= 400:
                    raise DataSourceError(
                        f"HTTP {response.status_code} from {url}: {response.text[:200]}"
                    )
                return response
            except (requests.RequestException, DataSourceError) as exc:
                last_error = exc
                if attempt >= self.retries:
                    break
                wait = min(2 ** attempt, 8)
                LOGGER.warning(
                    "请求失败（第 %s/%s 次），%s 秒后重试: %s",
                    attempt + 1,
                    self.retries + 1,
                    wait,
                    exc,
                )
                time.sleep(wait)
        raise DataSourceError(f"请求失败: {url}: {last_error}")

    def get_json(
        self,
        url: str,
        params: Mapping[str, Any] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> Any:
        """GET 并解析 JSON。

        Args:
            url: 请求地址。
            params: 查询参数。
            headers: 本次请求附加的请求头（如 Referer）。

        Returns:
            解析后的 JSON 对象。

        Raises:
            DataSourceError: 请求失败或响应不是合法 JSON。
        """
        response = self._request(
            "GET", url, params=dict(params or {}), headers=dict(headers or {})
        )
        try:
            return response.json()
        except ValueError as exc:
            raise DataSourceError(f"响应不是合法 JSON: {url}") from exc

    def get_bytes(
        self,
        url: str,
        params: Mapping[str, Any] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> bytes:
        """GET 并返回原始字节（用于 Excel 文件）。

        Args:
            url: 请求地址。
            params: 查询参数。
            headers: 本次请求附加的请求头（如 Referer）。

        Returns:
            响应内容字节。

        Raises:
            DataSourceError: 请求失败。
        """
        response = self._request(
            "GET", url, params=dict(params or {}), headers=dict(headers or {})
        )
        return response.content

    def get_text(
        self,
        url: str,
        params: Mapping[str, Any] | None = None,
        headers: Mapping[str, str] | None = None,
        encoding: str = "utf-8",
    ) -> str:
        """GET 并返回文本内容（用于非 JSON 行情接口）。

        Args:
            url: 请求地址。
            params: 查询参数。
            headers: 本次请求附加的请求头（如 Referer）。
            encoding: 响应解码编码。

        Returns:
            响应文本。

        Raises:
            DataSourceError: 请求失败。
        """
        response = self._request(
            "GET", url, params=dict(params or {}), headers=dict(headers or {})
        )
        response.encoding = encoding
        return response.text

    def post_json(
        self,
        url: str,
        payload: Mapping[str, Any],
        params: Mapping[str, Any] | None = None,
    ) -> Any:
        """POST JSON 并解析 JSON。

        Args:
            url: 请求地址。
            payload: 请求体。
            params: 查询参数。

        Returns:
            解析后的 JSON 对象。

        Raises:
            DataSourceError: 请求失败或响应不是合法 JSON。
        """
        response = self._request("POST", url, params=dict(params or {}), json=dict(payload))
        try:
            return response.json()
        except ValueError as exc:
            raise DataSourceError(f"响应不是合法 JSON: {url}") from exc
