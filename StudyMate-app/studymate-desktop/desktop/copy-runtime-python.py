"""Copy only installed Windows runtime distributions declared in the production lock."""
from __future__ import annotations

import base64
import hashlib
import shutil
import sys
import sysconfig
from importlib.metadata import distribution
from pathlib import Path

from pip._vendor.packaging.requirements import Requirement


def copy_locked(lock: Path, destination: Path) -> None:
    site = Path(sysconfig.get_path("purelib")).resolve()
    for line in lock.read_text(encoding="utf-8").splitlines():
        if not line or line[0].isspace() or line.startswith("#"):
            continue
        requirement = Requirement(line.removesuffix("\\").strip())
        if requirement.marker is not None and not requirement.marker.evaluate():
            continue
        installed = distribution(requirement.name)
        if not requirement.specifier.contains(installed.version):
            raise RuntimeError(f"{requirement.name}: installed {installed.version}, locked {requirement.specifier}")
        if installed.files is None:
            raise RuntimeError(f"{requirement.name} is missing wheel file metadata")
        for file in installed.files:
            source = file.locate().resolve()
            if not source.is_relative_to(site) or source.suffix in {".pyc", ".pyo"}:
                continue
            relative = source.relative_to(site)
            if file.hash:
                with source.open("rb") as handle:
                    digest = hashlib.file_digest(handle, file.hash.mode).digest()
                encoded = base64.urlsafe_b64encode(digest).decode().rstrip("=")
                if encoded != file.hash.value:
                    raise RuntimeError(f"Installed runtime file does not match RECORD: {relative}")
            target = destination / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)


if __name__ == "__main__":
    copy_locked(Path(sys.argv[1]), Path(sys.argv[2]))
