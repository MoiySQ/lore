"""One-time course conversion shared by the desktop and CLI."""
from __future__ import annotations

import filecmp
import json
import shutil
import tempfile
from pathlib import Path

import yaml

from . import course_compiler, course_facts, curriculum_store as cs
from .yaml_out import dump_yaml

MARKER = "manifests/legacy-course.json"
STATUS = {"能独立应用": "已学完", "初步理解": "学习中", "已掌握": "已学完", "待复习": "学习中"}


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
            "id": node_id, "name": title, "requires": node.get("prerequisites") or [],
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


def read_yaml(path: Path) -> dict:
    if not path.exists():
        return {}
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path.name} 格式损坏")
    return data


# Exact snapshots from the two bundled courses before dependency recovery.
BROKEN_SEEDS = {
    "e251ad59c4c21efbd35f4555678dc4d5f4827131f9c630b3c395edcf4f2edcf6": ((), (0,), (0, 1), (2,), (0, 1, 2, 3)),
    "25fa34ec4855016541af0395d7f35a2462dcbe89361b6bced03d137d665f75d7": ((), (0,), (0, 1), (1,), (0, 1, 2, 3)),
}


def restore_seed(base: Path, facts: course_facts.CourseFacts) -> None:
    rows = facts.outlines()
    for index, row in enumerate(rows, 1):
        key = row["id"]
        if (base / course_compiler.manifest_path(key)).exists() and not course_compiler.verified(base, index, key, facts):
            raise ValueError(f"旧课件清单校验失败: {key}")
    # Ordered prerequisites from each original YAML at 344e1a0.
    cards = facts.plan.capabilities
    for card, indices in zip(cards, BROKEN_SEEDS[course_facts.digest(facts)], strict=True):
        card.requires = [cards[i].id for i in indices]
    course_facts.save(base, facts)
    for index, row in enumerate(rows, 1):
        path = base / course_compiler.manifest_path(row["id"])
        if path.exists():
            manifest = course_compiler.ArtifactManifest.model_validate_json(path.read_bytes())
            manifest.source_hash = course_facts.digest(facts.scope(index))
            path.write_text(course_facts.canonical(manifest), encoding="utf-8")


def convert_files(base: Path) -> None:
    curriculum = read_yaml(base / "curriculum.yaml")
    facts = course_facts.load(base)
    if facts is None:
        facts = convert(curriculum, read_yaml(base / "subject.yaml"), base.name)
        course_facts.save(base, facts)
    elif course_facts.digest(facts) in BROKEN_SEEDS:
        facts = facts.model_copy(deep=True)
        restore_seed(base, facts)
    if curriculum:
        nodes = curriculum["nodes"]
        expected = {n["id"]: set(n.get("prerequisites") or []) for n in nodes}
        actual = {r["id"]: set(r["prerequisites"]) for r in facts.outlines()}
        if len(expected) != len(nodes) or expected != actual:
            raise ValueError("课程节点或先修依赖冲突，请核对原始大纲与课程事实")
    if course_facts.load(base) != facts:
        raise ValueError("课程数据无法读取")
    marker = base / MARKER
    if marker.exists():
        record = json.loads(marker.read_bytes())
        if record["version"] != 1 or record["facts_hash"] != course_facts.digest(facts):
            raise ValueError("课程清单与课程版本不一致")
        for rel, checksum in record["artifacts"].items():
            if Path(rel).parent != Path("lessons") or course_facts.digest((base / rel).read_bytes()) != checksum:
                raise ValueError(f"课件校验失败: {rel}")

    rows = facts.outlines()
    pages = {course_compiler.paths(i, row["id"])[0] for i, row in enumerate(rows, 1)}
    for page in (base / "lessons").glob("[0-9][0-9][0-9][0-9]-*.md"):
        if page.relative_to(base).as_posix() not in pages:
            raise ValueError(f"课件与大纲无法对应: {page.name}")
    for index, row in enumerate(rows, 1):
        key = row["id"]
        page, quiz = course_compiler.paths(index, key)[:2]
        target = base / course_compiler.manifest_path(key)
        if target.exists():
            if not course_compiler.verified(base, index, key, facts, outlines=rows):
                raise ValueError(f"课件清单校验失败: {key}")
            continue
        if not (base / page).exists():
            continue
        artifacts = {rel: course_facts.digest((base / rel).read_bytes())
                     for rel in (page, quiz) if (base / rel).is_file()}
        manifest = course_compiler.ArtifactManifest(
            source_kind="markdown", lesson_id=key, spec_hash=artifacts[page],
            source_hash=course_facts.digest(facts.scope(index, outlines=rows)), artifacts=artifacts,
        )
        target.parent.mkdir(exist_ok=True)
        target.write_text(course_facts.canonical(manifest), encoding="utf-8")
        if not course_compiler.verified(base, index, key, facts, outlines=rows):
            raise ValueError(f"课件无法读取: {key}")

    progress = base / "progress.yaml"
    data = read_yaml(progress)
    nodes = data.setdefault("nodes", {})
    for node in curriculum.get("nodes", []):
        if node.get("id") and node.get("status") and node["status"] != "未开始":
            entry = nodes.setdefault(node["id"], {})
            entry.setdefault("status", node["status"])
            if "mastery" in node:
                entry.setdefault("mastery", node["mastery"])
    for entry in nodes.values():
        if isinstance(entry, dict) and entry.get("status") in STATUS:
            entry["status"] = STATUS[entry["status"]]
    if nodes:
        progress.write_text(dump_yaml(data), encoding="utf-8")
        if read_yaml(progress) != data:
            raise ValueError("学习记录校验失败")
    for rel in (MARKER, "curriculum.yaml", "curriculum.yaml.pre-facts.bak"):
        (base / rel).unlink(missing_ok=True)


def needs_upgrade(base: Path) -> bool:
    if (base / MARKER).is_file() or (base / "curriculum.yaml").is_file():
        return True
    if (base / course_facts.FILE).is_file():
        facts = course_facts.load(base)
        if course_facts.digest(facts) in BROKEN_SEEDS:
            return True
        rows = facts.outlines()
        if len(rows) > 1 and all(row["milestone_id"].startswith("legacy.stage.") and
                                 not row["prerequisites"] for row in rows):
            raise ValueError("迁移课程无先修记录，请核对原始大纲或备份")
    progress = base / "progress.yaml"
    if (base / course_facts.FILE).is_file() and progress.is_file() and not progress.is_symlink():
        return any(isinstance(row, dict) and row.get("status") in STATUS
                   for row in read_yaml(progress).get("nodes", {}).values())
    return False


def migrate_subject(subject_dir: Path, *, apply: bool) -> str:
    try:
        if not needs_upgrade(subject_dir):
            return "skip"
        if not apply:
            return "would migrate"
        with cs._data_lock:
            backup = upgrade(subject_dir)
        return f"migrated (backup={backup})"
    except Exception as exc:
        return f"FAILED: {exc}"


def backup_dir(subjects: Path) -> Path:
    if subjects.is_symlink() or subjects.is_junction() or subjects.parent.is_symlink() or subjects.parent.is_junction():
        raise ValueError("课程路径不能是链接")
    backups = subjects.parent / ".course-backups"
    if backups.is_symlink() or backups.is_junction():
        raise ValueError("备份位置不能是链接")
    return backups


def upgrade(base: Path) -> Path:
    if base.is_symlink() or base.is_junction() or any(
        p.is_symlink() or p.is_junction() for p in base.rglob("*")
    ):
        raise ValueError("课程目录含链接，已跳过")
    backups = backup_dir(base.parent)
    backups.mkdir(exist_ok=True)
    original = backups / (base.name + ".pending")
    if original.exists():
        raise ValueError("发现未完成的升级，请检查备份目录")
    folder = Path(tempfile.mkdtemp(prefix=base.name + "-", dir=backups))
    backup = folder / base.name
    stage = folder / "staging" / base.name
    try:
        shutil.copytree(base, backup, symlinks=True)
        for path in base.rglob("*"):
            if path.is_file() and not filecmp.cmp(path, backup / path.relative_to(base), shallow=False):
                raise ValueError(f"备份校验失败: {path.name}")
        shutil.copytree(backup, stage)
        convert_files(stage)
        base.rename(original)
        try:
            stage.rename(base)
        except BaseException:
            original.rename(base)
            raise
    except Exception:
        # A failed course may be scanned again on every refresh.
        if base.exists() and not original.exists():
            shutil.rmtree(folder, ignore_errors=True)
        raise
    shutil.rmtree(original, ignore_errors=True)
    return backup


def discover(roots: list[Path]) -> list[Path]:
    found = set()
    for root in roots:
        root = root.resolve()
        if (root / course_facts.FILE).exists() or (root / "curriculum.yaml").exists():
            found.add(root)
        elif root.is_dir():
            subjects = root / ".learning" / "subjects"
            for child in (subjects if subjects.is_dir() else root).iterdir():
                if (child / course_facts.FILE).exists() or (child / "curriculum.yaml").exists():
                    found.add(child)
    return sorted(found)


def upgrade_workspace(subjects: Path) -> dict:
    results = []
    with cs._data_lock:
        backups = backup_dir(subjects)
        if backups.exists():
            for pending in backups.glob("*.pending"):
                target = subjects / pending.stem
                if (cs.is_valid_slug(pending.stem) and not target.exists()
                        and pending.is_dir() and not pending.is_symlink() and not pending.is_junction()):
                    pending.rename(target)
        if subjects.is_dir():
            for base in sorted(subjects.iterdir()):
                if not cs.is_valid_slug(base.name) or not base.is_dir():
                    continue
                try:
                    if base.is_symlink() or base.is_junction():
                        raise ValueError("课程目录含链接，已跳过")
                    if not needs_upgrade(base):
                        continue
                    backup = upgrade(base)
                    results.append({"course": base.name, "backup": str(backup)})
                except Exception as exc:
                    results.append({"course": base.name, "error": str(exc)})
    return {"results": results}
