"""Preview upgrades. Pass --apply to back up and upgrade each course."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from app.course_upgrade import convert, migrate_subject, discover  # noqa: E402,F401


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("roots", nargs="*", type=Path, help="课程目录、subjects 目录或工作区目录")
    parser.add_argument("--apply", action="store_true", help="备份并升级课程")
    args = parser.parse_args()
    roots = args.roots or [BACKEND / "seed"]
    failures = 0
    for subject_dir in discover(roots):
        result = migrate_subject(subject_dir, apply=args.apply)
        print(f"{subject_dir}: {result}")
        failures += int(result.startswith("FAILED"))
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
