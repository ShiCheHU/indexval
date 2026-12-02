"""pytest 配置：把 src 加入 import 路径，便于未安装包时直接运行测试。

用法：
    cd Money
    pytest
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))
