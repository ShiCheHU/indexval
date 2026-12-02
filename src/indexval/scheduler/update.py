"""定时更新入口（供 cron/launchd 调用）。

功能：
    等价于 `python -m indexval.cli update`，抓取最新数据并重建报告。
    可通过环境变量或参数指定配置路径。

用法：
    python -m indexval.scheduler.update
    python -m indexval.scheduler.update --settings /path/to/settings.yaml

macOS launchd 示例（每天 20:30 运行，注意替换路径）：
    <key>ProgramArguments</key>
    <array>
      <string>/opt/anaconda3/bin/python</string>
      <string>-m</string>
      <string>indexval.scheduler.update</string>
    </array>
    <key>WorkingDirectory</key>
    <string>/path/to/Money</string>
    <key>StartCalendarInterval</key>
    <dict><key>Hour</key><integer>20</integer><key>Minute</key><integer>30</integer></dict>
"""

from __future__ import annotations

import sys
from typing import Sequence

from indexval.cli import main


def run(argv: Sequence[str] | None = None) -> int:
    """执行一次更新。

    Args:
        argv: 追加给 CLI 的参数；None 时使用 sys.argv[1:]。

    Returns:
        进程退出码。
    """
    args = list(argv if argv is not None else sys.argv[1:])
    return main(["update", *args])


if __name__ == "__main__":
    raise SystemExit(run())
