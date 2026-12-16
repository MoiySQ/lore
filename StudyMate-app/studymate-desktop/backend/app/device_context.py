"""Minimal, read-only device context for teaching setup instructions."""
from __future__ import annotations

import json
import platform
from typing import Literal

from pydantic import BaseModel


class DeviceInfo(BaseModel):
    system: Literal["Windows", "macOS", "Linux", "Unknown"]
    architecture: Literal["x64", "arm64", "x86", "Unknown"]


def system_information() -> DeviceInfo:
    systems = {"Windows": "Windows", "Darwin": "macOS", "Linux": "Linux"}
    architectures = {"amd64": "x64", "x86_64": "x64", "arm64": "arm64", "aarch64": "arm64",
                     "x86": "x86", "i386": "x86", "i686": "x86"}
    return DeviceInfo(system=systems.get(platform.system(), "Unknown"),
                      architecture=architectures.get(platform.machine().lower(), "Unknown"))


def teaching_context(device: DeviceInfo | None = None) -> str:
    device = device or system_information()
    return (
        "【设备环境】" + json.dumps(device.model_dump(), ensure_ascii=False)
        + "。这是运行 StudyMate 的设备信息。课程需安装软件、配置环境或执行终端命令时，"
        "以此平台为默认示例，架构已知时选择匹配的下载项。学员指定的平台、WSL、容器或远程环境优先。"
        "系统未知时说明假设。工具是否已装好须由学员验证，不可从设备信息推断。"
    )
