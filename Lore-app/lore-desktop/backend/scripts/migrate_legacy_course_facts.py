r"""One-shot migration for pre-facts courses that only have curriculum.yaml.

Lore v3 treats ``course-facts.json`` as the only curriculum source of truth.
This script converts a legacy YAML course into a validated facts file, keeps a
backup next to the original, and never deletes lesson files or progress.
Run from ``backend``:

    python scripts/migrate_legacy_course_facts.py ..\seed ..\data\e2e-ws
    python scripts/migrate_legacy_course_facts.py --apply ..\data\local\workspace
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

import yaml

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from app import course_compiler, course_facts  # noqa: E402


def _text(value, fallback: str, limit: int = 900) -> str:
    text = str(value or "").strip()
    return (text or fallback)[:limit]


def convert(curriculum: dict, subject: dict, slug: str) -> course_facts.CourseFacts:
    nodes = [node for node in (curriculum.get("nodes") or []) if isinstance(node, dict)]
    if not nodes:
        raise ValueError("curriculum.yaml 没有可迁移的节点")
    name = _text(subject.get("name"), slug, 120)
    goal = _text(subject.get("goal"), f"完成《{name}》的学习目标")
    capabilities, milestones, titles = [], [], []
    for index, node in enumerate(nodes, 1):
        node_id = _text(node.get("id"), f"legacy.lesson.{index:03d}", 80)
        title = _text(node.get("title"), f"第 {index} 课", 200)
        if title in titles:
            title = f"{title}（第 {index} 课）"
        titles.append(title)
        objective = _text(node.get("objective"), f"完成《{title}》的学习目标", 600)
        practice = _text(node.get("practice"), f"完成《{title}》的实践任务并提交可复核的结果", 600)
        kind_label = str(node.get("kind") or "概念")
        kind = "concept" if kind_label == "概念" else ("construction" if kind_label == "实验" else "procedure")
        verification = "rubric" if kind == "concept" else "artifact_evidence"
        capabilities.append({
            "id": node_id, "name": title, "requires": [],
            "evidence": objective, "transfer": objective, "covers": [index],
            "kind": kind, "verification": verification,
        })
        deliverable = _text(practice, objective, 240)
        evidence = [objective, f"提交《{title}》的练习结果并说明依据"]
        milestones.append({
            "id": f"legacy.stage.{index:03d}",
            "deliverable": deliverable,
            "evidence": evidence if evidence[0] != evidence[1] else [deliverable, "说明完成过程与验证方法"],
            "variant": "更换材料或场景后独立完成同类任务",
            "lessons": [{"title": title, "teaches": [node_id], "goal": objective}],
        })
    contract = course_facts.LearningContract(
        subject=name, level="未标注（迁移课程）",
        environment=_text(curriculum.get("environment"), "本机学习环境（由旧课程迁移，具体工具以课程说明为准）"),
        deliverable=goal, must_have=titles,
        acceptance=["完成每节课的练习与阶段验收", "提交并说明最终学习成果"],
        lessons=len(nodes), minutes_per_lesson=40,
    )
    plan = course_facts.MilestonePlan(
        project={"files": [], "interfaces": [], "formats": [], "environments": [], "plugins": []},
        capabilities=capabilities, milestones=milestones, final_checks=list(range(1, len(nodes) + 1)),
    )
    return course_facts.CourseFacts(contract=contract, plan=plan)


def migrate_subject(subject_dir: Path, *, apply: bool) -> str:
    target = subject_dir / "course-facts.json"
    legacy = subject_dir / "curriculum.yaml"
    if target.exists():
        marker = subject_dir / course_compiler.legacy_manifest_path
        if marker.exists() or not legacy.exists():
            return "skip (course-facts.json exists)"
        try:
            facts = course_facts.CourseFacts.model_validate_json(target.read_bytes())
        except Exception as exc:
            return f"FAILED: {type(exc).__name__}: {exc}"
        if not apply:
            return "would attach legacy reading manifest"
        _write_legacy_manifest(subject_dir, facts)
        return "attached legacy reading manifest"
    if not legacy.exists():
        return "skip (no curriculum.yaml)"
    try:
        curriculum = yaml.safe_load(legacy.read_text(encoding="utf-8")) or {}
        subject_path = subject_dir / "subject.yaml"
        subject = yaml.safe_load(subject_path.read_text(encoding="utf-8")) or {} if subject_path.exists() else {}
        facts = convert(curriculum, subject, subject_dir.name)
    except Exception as exc:  # report per course, keep migrating others
        return f"FAILED: {type(exc).__name__}: {exc}"
    if not apply:
        return f"would migrate ({facts.contract.lessons} lessons)"
    backup = subject_dir / "curriculum.yaml.pre-facts.bak"
    if not backup.exists():
        shutil.copy2(legacy, backup)
    temp = target.with_suffix(".json.tmp")
    temp.write_text(json.dumps(facts.model_dump(mode="json"), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(target)
    _write_legacy_manifest(subject_dir, facts)
    return f"migrated ({facts.contract.lessons} lessons, backup={backup.name})"


def _write_legacy_manifest(subject_dir: Path, facts: course_facts.CourseFacts) -> None:
    """Record the hashes of hand-authored legacy lesson files kept read-only.

    Migrated YAML courses have markdown lessons but no compiler specs or
    per-lesson manifests. The legacy manifest lets ``course_compiler.verified``
    serve those files after integrity checks without pretending they were
    produced by the new compiler.
    """
    lessons = subject_dir / "lessons"
    artifacts = {}
    if lessons.is_dir():
        for path in sorted(lessons.glob("*")):
            if path.is_file() and path.suffix in {".md", ".json"}:
                artifacts[path.relative_to(subject_dir).as_posix()] = course_facts.digest(path.read_bytes())
    payload = {
        "version": 1,
        "source": "curriculum.yaml",
        "facts_hash": course_facts.digest(facts),
        "artifacts": artifacts,
    }
    marker = subject_dir / course_compiler.legacy_manifest_path
    marker.parent.mkdir(parents=True, exist_ok=True)
    temp = marker.with_suffix(".json.tmp")
    temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(marker)


def discover(roots: list[Path]) -> list[Path]:
    found: set[Path] = set()
    for root in roots:
        root = root.resolve()
        if (root / "curriculum.yaml").exists():
            found.add(root)
        if root.is_dir():
            for legacy in root.rglob("curriculum.yaml"):
                if legacy.parent.name != "node_modules":
                    found.add(legacy.parent)
    return sorted(found)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("roots", nargs="*", type=Path, help="课程目录、subjects 目录或工作区目录")
    parser.add_argument("--apply", action="store_true", help="实际写入 course-facts.json 与备份")
    args = parser.parse_args()
    roots = args.roots or [BACKEND / "seed", BACKEND.parent / "data"]
    failures = 0
    for subject_dir in discover(roots):
        result = migrate_subject(subject_dir, apply=args.apply)
        print(f"{subject_dir}: {result}")
        failures += int(result.startswith("FAILED"))
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
