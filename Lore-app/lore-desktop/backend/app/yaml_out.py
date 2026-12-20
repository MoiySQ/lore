"""课程文件统一使用 dump_yaml 写出 YAML。

提高行宽防止长字符串被自动折行。对含换行的值使用双引号和转义符，
使课件导出时每个字符串标量都保持在同一物理行内。
"""
from __future__ import annotations

from typing import Any

import yaml


def _represent_str(dumper: yaml.SafeDumper, data: str) -> Any:
    style = '"' if "\n" in data else None
    return dumper.represent_scalar("tag:yaml.org,2002:str", data, style=style)


yaml.add_representer(str, _represent_str, Dumper=yaml.SafeDumper)


def dump_yaml(data: Any) -> str:
    """归一格式（单行标量、双引号转义换行、保序、Unicode 直出）的 YAML 文本。"""
    return yaml.safe_dump(data, allow_unicode=True, sort_keys=False, width=10**9)
