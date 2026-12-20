"""工作区发现：唯一入口，规则在 Lore Python runtime 内部实现。

优先级为显式 `LORE_WORKSPACE`，其次是 `LORE_CONFIG` 或
`$LORE_HOME/lore-config.yaml` 的 workspace 字段，最后使用 Lore 默认工作区
`~/Lore`。配置读取与路径优先级由同一份 Python 实现维护。
"""
from __future__ import annotations

import os
import re
from pathlib import Path

from .scope import account_workspace
import yaml

_LORE_WORKSPACE = Path.home() / "Lore"
DEFAULT_WORKSPACE = _LORE_WORKSPACE
_source: str | None = None
_fallback: Path | None = None


def config_file_path() -> Path:
    override = os.getenv("LORE_CONFIG")
    if override:
        return Path(override).expanduser()
    return Path(os.getenv("LORE_HOME") or Path.home() / ".lore").expanduser() / "lore-config.yaml"



def _discover_from_config() -> tuple[Path, str] | None:
    path = config_file_path()
    if not path.is_file():
        return None
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, yaml.YAMLError):
        return None
    value = data.get("workspace") if isinstance(data, dict) else None
    if not isinstance(value, str) or not value.strip():
        return None
    return Path(value).expanduser(), f"Lore 配置（{path}）"


def discover() -> tuple[Path, str]:
    """返回 (工作区路径, 来源说明)。env 覆盖每次动态读取，其余结果进程内缓存。"""
    global _source, _fallback
    if (root := account_workspace()) is not None:
        return root, "账号学习空间"
    override = os.getenv("LORE_WORKSPACE")
    if override:
        return Path(override).expanduser(), "环境变量 LORE_WORKSPACE"
    if _fallback is None:
        outcome = _discover_from_config()
        if outcome is not None:
            _fallback, _source = outcome
        else:
            _fallback, _source = DEFAULT_WORKSPACE, f"默认（~/{DEFAULT_WORKSPACE.name}，未配置）"
    return _fallback, _source or ""


def reset_discovery() -> None:
    global _fallback
    _fallback = None


def candidates() -> list[str]:
    """可切换的工作区候选（当前生效路径、插件默认、env 覆盖值；去重保序）。"""
    if (root := account_workspace()) is not None:
        return [str(root)]
    out: list[str] = []
    raw = [str(discover()[0]), str(DEFAULT_WORKSPACE), os.getenv("LORE_WORKSPACE") or ""]
    for item in raw:
        value = str(Path(item).expanduser()) if item.strip() else ""
        if value and value not in out:
            out.append(value)
    return out


def _yaml_scalar(value: str) -> str:
    """YAML 标量安全输出：只有含 YAML 敏感字符时才加引号（普通路径保持无引号原样）。"""
    needs_quote = (
        value != value.strip()
        or any(ch in value for ch in "#\"'")
        or ": " in value
    )
    return "'" + value.replace("'", "''") + "'" if needs_quote else value


def set_configured_workspace(raw: str) -> Path:
    """把 workspace 写进 lore-config.yaml（行级替换，保留注释与顺序）。"""
    cleaned = (raw or "").strip()
    if not cleaned:
        raise ValueError("工作区路径不能为空")
    if any(ch in cleaned for ch in "\r\n"):
        raise ValueError("工作区路径不能包含换行")
    target = str(Path(cleaned).expanduser().resolve())
    scalar = _yaml_scalar(target)
    cfg_path = config_file_path()
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    lines = cfg_path.read_text(encoding="utf-8").splitlines(keepends=True) if cfg_path.exists() else []
    replaced = False
    out: list[str] = []
    for line in lines:
        if re.match(r"^workspace\s*:", line):
            out.append(f"workspace: {scalar}\n")
            replaced = True
        else:
            out.append(line)
    if not replaced:
        if out and not out[-1].endswith("\n"):
            out[-1] += "\n"
        out.append(f"workspace: {scalar}\n")
    cfg_path.write_text("".join(out), encoding="utf-8")
    reset_discovery()
    return cfg_path
