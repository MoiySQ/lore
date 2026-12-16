"""Recommended actions from the course outline and learning progress."""
from __future__ import annotations

from . import curriculum_store as cs, produce
from .config import get_active_provider
from .llm import is_fixture_mode


def recommend(slug: str, current: str | None = None, *, snapshot: tuple[dict, dict] | None = None) -> dict:
    from .learning_activity import pending_practice, positions

    if snapshot is None:
        snapshot = cs.get_curriculum(slug) or {}, cs.get_progress(slug).get("nodes") or {}
    return _recommend(slug, current, pending_practice({slug}, outlines={slug: snapshot[0]}).get(slug) if current is None else None,
                      *snapshot, positions().get(slug, (None, 0))[0])


def _recommend(slug: str, current: str | None, practice: dict | None,
               outline: dict, entries: dict, recent_node: str | None) -> dict:
    from .course_jobs import unpublished_nodes

    pending = unpublished_nodes(slug)
    base = cs.subject_dir(slug)

    def availability_for(node: dict, index: int) -> dict:
        if node["id"] in pending:
            return {"state": "unprepared", "missing": []}
        page = produce.existing_lesson_page(base, index, node["id"])
        return produce.lesson_availability(base, int(page.name.partition("-")[0]), node["id"], node["kind"])

    nodes = [
        cs.effective_node(node, entries.get(node.get("id")), index, cs.TRANSITIONS)
        for index, node in enumerate(outline.get("nodes") or [], 1)
        if isinstance(node, dict) and node.get("id")
    ]
    done = {node["id"] for node in nodes if node["status"] in cs.DONE_STATUSES}
    unfinished = [node for node in nodes if node["id"] not in done and node["id"] != current]
    eligible = [node for node in unfinished if node["status"] == "学习中"
                or all(pre in done for pre in node["prerequisites"])]
    current_index = next((i for i, node in enumerate(nodes) if node["id"] == current), None)
    if current_index is None:
        if practice:
            for index, node in enumerate(nodes, 1):
                if node["id"] != practice["node"]:
                    continue
                availability = availability_for(node, index)
                if availability["state"] == "ready":
                    return {"action": "continue", "target": {key: node[key] for key in ("id", "title", "status")},
                            "availability": availability, "reason": "有未提交的作答草稿。",
                            "practice": {"question": practice["question"], "version": practice["version"]}}
                break
        target = next((node for node in eligible if node["id"] == recent_node), None)
        target = target or next((node for node in eligible if node["status"] == "学习中"), None)
        target = target or next(iter(eligible), None)
    else:
        after = {node["id"] for node in nodes[current_index + 1:]}
        target = next((node for node in eligible if node["id"] in after), None)
        target = target or next(iter(eligible), None)
    if not target:
        blocked = bool(unfinished)
        return {"action": "blocked" if blocked else "review", "target": None, "availability": None,
                "reason": "还有课时的前置要求未满足，请查看课程路线。" if blocked else ""}
    index = next(i for i, node in enumerate(nodes, 1) if node["id"] == target["id"])
    action = "continue" if target["status"] == "学习中" and not current else "next"
    if current_index is not None and index <= current_index + 1:
        action = "catch_up"
    return {"action": action, "target": {key: target[key] for key in ("id", "title", "status")},
            "availability": availability_for(target, index),
            "reason": f"补学第 {index} 课" if action == "catch_up" else ""}


def overview() -> dict:
    from .learning_activity import due_reviews, pending_practice, positions
    from .course_jobs import unpublished_slugs

    provider = get_active_provider() or {}
    model_ready = bool(provider.get("model") and (provider.get("api_key") or is_fixture_mode()))
    snapshots: dict[str, tuple[dict, dict]] = {}
    unpublished = unpublished_slugs()
    courses = [course for course in cs.list_subjects(snapshots)
               if course["node_total"] and course["status"] != "暂停" and course["slug"] not in unpublished]
    courses.sort(key=lambda course: (str(course["created_at"] or ""), course["slug"]), reverse=True)
    by_slug = {course["slug"]: course for course in courses}
    confirmed = positions()
    outlines = {slug: snapshots[slug][0] for slug in by_slug}
    banks = {}
    due = due_reviews(set(by_slug), banks=banks, outlines=outlines)
    overview_fields = {"model_ready": model_ready, "review_due": len(due),
                       "lessons_read": sum(course["node_done"] for course in courses)}
    overview_fields["courses"] = sorted(courses, key=lambda course: confirmed.get(course["slug"], (None, 0))[1],
                                        reverse=True)[:6]
    next_review = due[0] if due else None
    if next_review:
        overview_fields["next_review"] = {key: next_review[key] for key in ("slug", "node", "question", "content")}
    for slug, practice in pending_practice(set(by_slug), banks=banks, outlines=outlines).items():
        recommendation = _recommend(slug, None, practice, *snapshots[slug], confirmed.get(slug, (None, 0))[0])
        if "practice" in recommendation:
            return {**overview_fields, "course": by_slug[slug], "lesson": recommendation["target"],
                    "recommendation": recommendation}
    recent = []
    for course in courses:
        slug = course["slug"]
        _, entries = snapshots[slug]
        if not any(isinstance(entry, dict) and cs.normalize_status(entry.get("status")) != "未开始"
                   for entry in entries.values()):
            continue
        try:
            modified = (cs.subject_dir(slug) / "progress.yaml").stat().st_mtime_ns
        except FileNotFoundError:
            continue
        recent.append((modified, slug, course))
    progress_times = {slug: modified for modified, slug, _ in recent}
    courses.sort(key=lambda course: (confirmed.get(course["slug"], (None, 0))[1],
                                    progress_times.get(course["slug"], 0)), reverse=True)
    course = recommendation = None
    for candidate in courses:
        if candidate["status"] == "已完成":
            continue
        slug = candidate["slug"]
        action = _recommend(slug, None, None, *snapshots[slug], confirmed.get(slug, (None, 0))[0])
        if not action["target"]:
            continue
        if (action.get("availability") or {}).get("state") == "ready":
            course, recommendation = candidate, action
            break
        if course is None:
            course, recommendation = candidate, action
    return {**overview_fields, "course": course,
            "lesson": recommendation["target"] if recommendation else None, "recommendation": recommendation}
