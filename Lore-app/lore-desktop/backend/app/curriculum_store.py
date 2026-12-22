"""课程仓储层：<workspace>/.learning/subjects/<slug>/{subject,course-facts,progress}。

工作区与 Lore `.learning` 布局同构，发现规则见 app/workspace.py。
"""
from __future__ import annotations

import contextlib
import copy
import logging
import os
import re
import shutil
import threading
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import yaml

from . import course_facts, course_research, workspace_ctx
from .config import load_settings
from .yaml_out import dump_yaml

logger = logging.getLogger(__name__)

# 三档词表（目标态规格 §5.2；建课快照与运行期共用同一词表）。
NODE_STATUSES = [
    "未开始",
    "学习中",
    "已学完",
]
KINDS = ["概念", "实操", "实验"]
SUBJECT_STATUSES = ["进行中", "暂停", "已完成"]
IMPORTANCES = ["low", "medium", "high"]
LAB_STATUSES = ["待生成", "待提交", "待评估", "已通过"]
VERDICTS = ["通过", "部分通过", "不通过"]
NODE_ID_RE = re.compile(r"^[a-z0-9]+([.-][a-z0-9]+)*$")
SLUG_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")

TRANSITIONS: dict[str, list[str]] = {
    "未开始": ["学习中"],
    "学习中": ["已学完"],
    # 要求复习回退：状态是事实，不是奖杯（上游 rules.ts advance「要求复习」同口径）
    "已学完": ["学习中"],
}
DONE_STATUSES = {"已学完"}


def normalize_status(raw: Any) -> str:
    """任意读到的状态值 → 三档。不认识的词一律退回「未开始」：猜错的代价是
    「没学过」被显示成「学完了」，那比显示成没开始坏得多（上游 toTier 同口径）。"""
    if isinstance(raw, str) and raw in NODE_STATUSES:
        return raw
    return "未开始"

# 课程 YAML 是"整文件读改写"：并发读者撞上非原子写会解析到半个文件，并发写者会
# 各读一份旧内容、后写覆盖先写（丢更新）。所有文件 IO 走这把可重入锁；写侧再配
# 临时文件 + os.replace 原子替换，保证读者看到的永远是完整快照（与 storage._WRITE_LOCK 同口径）。
_data_lock = threading.RLock()

def workspace_dir() -> Path:
    # 会话级上下文收口点：bundle 了 ContextVar 绑定就用它，否则回到全局发现
    return workspace_ctx.resolve()


def subjects_dir() -> Path:
    return workspace_dir() / ".learning" / "subjects"


def subject_dir(slug: str) -> Path:
    return subjects_dir() / slug


def _yaml_path(slug: str, name: str) -> Path:
    return subject_dir(slug) / name


def _read_yaml(path: Path) -> dict[str, Any] | None:
    with _data_lock:
        if not path.exists():
            return None
        try:
            with path.open("r", encoding="utf-8") as fh:
                data = yaml.safe_load(fh)
        except (OSError, UnicodeError, yaml.YAMLError) as exc:
            # 单个文件坏掉（历史遗留 / 外部改动 / 写入中途崩溃）不该让整门科目乃至
            # 科目列表 500；跳过并留痕，与 storage.list_sessions 跳过坏会话同口径。
            logger.warning("读取 YAML 失败，按缺失处理：%s（%s: %s）", path, type(exc).__name__, exc)
            return None
        return data if isinstance(data, dict) else None


def _write_yaml(path: Path, data: dict[str, Any]) -> None:
    """原子落盘：先写同目录临时文件、再 os.replace（读侧永远看不到半个文件）。"""
    payload = dump_yaml(data)
    with _data_lock:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.{uuid.uuid4().hex[:8]}.tmp")
        try:
            tmp.write_text(payload, encoding="utf-8")
            for attempt in range(6):
                try:
                    os.replace(tmp, path)
                    break
                except PermissionError:
                    # Windows：目标正被读侧打开（或被杀软/索引器扫描）时会短暂拒绝替换，
                    # 退避重试；重试耗尽再抛，别把它吞掉。
                    if attempt == 5:
                        raise
                    time.sleep(0.02 * (attempt + 1))
        finally:
            if tmp.exists():
                with contextlib.suppress(OSError):
                    tmp.unlink()


@contextmanager
def progress_transaction(slug: str) -> Iterator[dict[str, Any]]:
    """进度文件的读-改-写事务：整段持锁，块内对 data 的改动在正常退出时一次写回。

    块内抛异常则不写盘（校验失败不回退出半个状态）。并发调用按到达顺序串行，
    不会互相覆盖（否则两个并发请求各读一份旧内容，后写覆盖先写）。
    """
    with _data_lock:
        data = get_progress(slug)
        before = copy.deepcopy(data)
        yield data
        if data != before:
            save_progress(slug, data)


def ensure_workspace() -> None:
    # 只建目录，不种入示例：默认工作区与插件共用，不往插件在用的目录塞示例数据
    subjects_dir().mkdir(parents=True, exist_ok=True)


def is_valid_slug(slug: str) -> bool:
    return bool(SLUG_RE.match(slug))


def generate_slug(name: str) -> str:
    return _generate_slug(name)


def _generate_slug(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return slug or f"subject-{uuid.uuid4().hex[:6]}"


def effective_node(
    curriculum_node: dict[str, Any],
    progress_entry: dict[str, Any] | None,
    index: int,
    transitions: dict[str, list[str]],
) -> dict[str, Any]:
    from .learning_contract import checkpoint_for

    entry = progress_entry or {}
    checkpoint = checkpoint_for(curriculum_node)
    status = normalize_status(entry.get("status") or curriculum_node.get("status") or "未开始")
    notes = entry.get("notes")
    if notes is None:
        notes = curriculum_node.get("notes", "")
    return {
        "id": curriculum_node.get("id", ""),
        "title": curriculum_node.get("title", ""),
        "kind": curriculum_node.get("kind", ""),
        "objective": curriculum_node.get("objective", ""),
        "problem": curriculum_node.get("problem", ""),
        "prerequisites": list(curriculum_node.get("prerequisites") or []),
        "concepts": list(curriculum_node.get("concepts") or []),
        "resources": list(curriculum_node.get("resources") or []),
        "practice": curriculum_node.get("practice", ""),
        "checkpoint_required": checkpoint is not None,
        "checkpoint": checkpoint,
        "teaches": curriculum_node.get("teaches", []),
        "requires": curriculum_node.get("requires", []),
        "pitfalls": list(curriculum_node.get("pitfalls") or []),
        "realworld": curriculum_node.get("realworld", ""),
        "status": status,
        "notes": notes or "",
        "lab_status": entry.get("lab_status"),
        "index": index,
        "next_statuses": list(transitions.get(status, [])),
    }


def get_subject(slug: str) -> dict[str, Any] | None:
    data = _read_yaml(_yaml_path(slug, "subject.yaml"))
    if data is None:
        return None
    data.setdefault("slug", slug)
    return data


def save_subject(slug: str, data: dict[str, Any]) -> None:
    _write_yaml(_yaml_path(slug, "subject.yaml"), data)


def get_curriculum(slug: str) -> dict[str, Any] | None:
    if facts := course_facts.load(subject_dir(slug)):
        return facts.curriculum(enriched=True)
    # 兼容课程反推引擎接入前已存在的课程。旧课程以 curriculum.yaml
    # 作为唯一大纲来源，验收前不能因为新 facts 文件缺失而显示成空课程。
    legacy = _read_yaml(_yaml_path(slug, "curriculum.yaml"))
    if legacy is None:
        return None
    problems = validate_curriculum(legacy)
    if problems:
        logger.warning("读取旧课程大纲存在结构问题，仍按可读快照返回：%s (%s)", slug, "；".join(problems))
    return legacy


def get_progress(slug: str) -> dict[str, Any]:
    data = _read_yaml(_yaml_path(slug, "progress.yaml"))
    if data is None:
        return {"updated_at": "", "nodes": {}, "misconceptions": [], "project": {"current": ""}}
    data.setdefault("updated_at", "")
    data.setdefault("nodes", {})
    data.setdefault("misconceptions", [])
    data.setdefault("project", {"current": ""})
    return data


def save_progress(slug: str, data: dict[str, Any]) -> None:
    """写回即收敛到新词表（规格 §5.2「写回时才用新词表」）：旧六档状态在落盘前统一映射。

    updated_at 用带时区的 RFC 3339（包内 progress 校验器按 date-time 格式卡，纯日期阻断）。
    `misconceptions` 双落点维持现状（§5.4 单一落点是提案、未拍板；包内校验器对该键只给
    非阻断提示）；`mastery` 键同样读侧容忍、原样保留。
    """
    _write_yaml(_yaml_path(slug, "progress.yaml"), _progress_payload(data))


def _progress_payload(data: dict[str, Any]) -> dict[str, Any]:
    payload = dict(data)
    payload["updated_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
    nodes = payload.get("nodes")
    if isinstance(nodes, dict):
        payload["nodes"] = {
            node_id: (
                {**entry, "status": normalize_status(entry.get("status"))}
                if isinstance(entry, dict)
                else entry
            )
            for node_id, entry in nodes.items()
        }
    return payload


def validate_curriculum(data: dict[str, Any]) -> list[str]:
    problems: list[str] = []
    nodes = data.get("nodes")
    if not isinstance(nodes, list):
        return ["nodes 必须是数组"]

    ids: set[str] = set()
    for i, node in enumerate(nodes):
        if not isinstance(node, dict):
            problems.append(f"第 {i + 1} 个节点不是对象")
            continue
        node_id = node.get("id")
        if not isinstance(node_id, str) or not NODE_ID_RE.match(node_id):
            problems.append(f"第 {i + 1} 个节点 id 非法：{node_id!r}")
            continue
        if node_id in ids:
            problems.append(f"节点 id 重复：{node_id}")
        ids.add(node_id)
        title = node.get("title")
        if not isinstance(title, str) or not title.strip():
            problems.append(f"节点 {node_id} 缺少 title")
        kind = node.get("kind")
        if kind is not None and kind not in KINDS:
            problems.append(f"节点 {node_id} 的 kind 非法：{kind!r}")
        # status / mastery 的合法性由 Lore 课程事实校验统一处理。

    for i, node in enumerate(nodes):
        if not isinstance(node, dict):
            continue
        node_id = node.get("id")
        prerequisites = node.get("prerequisites") or []
        if not isinstance(prerequisites, list):
            problems.append(f"节点 {node_id} 的 prerequisites 必须是数组")
            continue
        for prerequisite in prerequisites:
            if prerequisite not in ids:
                problems.append(f"节点 {node_id} 的前置节点不存在：{prerequisite!r}")

    edges = data.get("edges")
    if not isinstance(edges, list):
        problems.append("edges 必须是数组")
        return problems
    for i, edge in enumerate(edges):
        if not isinstance(edge, dict):
            problems.append(f"第 {i + 1} 条边不是对象")
            continue
        for key in ("from", "to"):
            value = edge.get(key)
            if value not in ids:
                problems.append(f"第 {i + 1} 条边的 {key} 引用了不存在的节点：{value!r}")
    return problems


def subject_summary(
    slug: str, snapshots: dict[str, tuple[dict, dict]] | None = None,
) -> dict[str, Any] | None:
    subject = get_subject(slug)
    if subject is None:
        return None
    curriculum = get_curriculum(slug) or {}
    entries = get_progress(slug).get("nodes") or {}
    if snapshots is not None:
        snapshots[slug] = (curriculum, entries)
    nodes = curriculum.get("nodes") or []
    views = [
        effective_node(node, entries.get(node.get("id")), i + 1, TRANSITIONS)
        for i, node in enumerate(nodes)
        if isinstance(node, dict)
    ]
    total = len(views)
    done = sum(1 for view in views if view["status"] in DONE_STATUSES)
    # avg_mastery 不再产出：掌握度字段已取消（目标态规格 §5.2），进度口径只剩三档计数
    return {
        "slug": subject.get("slug") or slug,
        "name": subject.get("name", ""),
        "goal": subject.get("goal", ""),
        "status": subject.get("status", ""),
        "created_at": subject.get("created_at", ""),
        "node_total": total,
        "node_done": done,
    }


def list_subjects(snapshots: dict[str, tuple[dict, dict]] | None = None) -> list[dict[str, Any]]:
    subjects = subjects_dir()
    if not subjects.exists():
        return []
    summaries: list[dict[str, Any]] = []
    for child in sorted(subjects.iterdir()):
        if not child.is_dir():
            continue
        summary = subject_summary(child.name, snapshots)
        if summary is not None:
            summaries.append(summary)
    return summaries


def create_subject(
    name: str,
    slug: str | None = None,
    goal: str = "",
    *,
    research: course_research.CourseResearch | None = None,
    facts: course_facts.CourseFacts,
) -> dict[str, Any] | None:
    resolved = slug or _generate_slug(name)
    target = subject_dir(resolved)
    with _data_lock:
        if target.exists():
            return None
        target.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(prefix=".course-", dir=target.parent.parent) as stage:
            pending = Path(stage) / resolved
            _write_yaml(pending / "subject.yaml", {
                "name": name,
                "slug": resolved,
                "goal": goal,
                "created_at": date.today().isoformat(),
                "status": "进行中",
            })
            (pending / course_facts.FILE).write_bytes(course_facts.canonical(facts).encode())
            if research is not None:
                (pending / course_research.CONTEXT_FILE).write_text(research.model_dump_json(), encoding="utf-8")
            from . import glossary
            (pending / "GLOSSARY.md").write_text(
                glossary.render_from_facts(facts), encoding="utf-8"
            )
            _write_yaml(pending / "progress.yaml", _progress_payload({
                "nodes": {}, "misconceptions": [], "project": {"current": ""},
            }))
            from . import environment_runtime

            for spec in facts.plan.project.environments:
                environment_runtime.provision(pending, resolved, spec)
            features = load_settings().get("features") or {}
            if features.get("lce_shadow_mode", False):
                from .lce_adapter import shadow_design_for_facts
                (pending / "lce-shadow.json").write_text(
                    json.dumps(shadow_design_for_facts(facts), ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8",
                )
            pending.rename(target)
        return subject_summary(resolved)


def update_subject(
    slug: str,
    name: str | None = None,
    goal: str | None = None,
    status: str | None = None,
) -> dict[str, Any] | None:
    subject = get_subject(slug)
    if subject is None:
        return None
    if name is not None:
        subject["name"] = name
    if goal is not None:
        subject["goal"] = goal
    if status is not None:
        subject["status"] = status
    save_subject(slug, subject)
    return subject_summary(slug)


def delete_subject(slug: str) -> bool:
    directory = subject_dir(slug)
    if not directory.exists():
        return False
    from . import environment_runtime

    facts = course_facts.load(directory)
    if facts:
        for spec in facts.plan.project.environments:
            environment_runtime.stop(directory, slug, spec)
    shutil.rmtree(directory)
    return True
