"""Course progress transitions shared by reading and independent assessment."""
from __future__ import annotations

from fastapi import HTTPException

from . import curriculum_store as cs, learning_activity, produce
from .learning_contract import checkpoint_for
from .models import UpdateProgressRequest
from .scope import account_id


def update_progress(slug: str, node_id: str, payload: UpdateProgressRequest) -> dict:
    curriculum = cs.get_curriculum(slug) or {}
    nodes = [node for node in (curriculum.get("nodes") or []) if isinstance(node, dict)]
    node = next((item for item in nodes if item.get("id") == node_id), None)
    if node is None:
        raise HTTPException(404, f"节点不存在：{node_id}")

    index = next(i for i, item in enumerate(nodes, 1) if item is node)
    # 读-改-写整段在 progress_transaction 的锁内完成：并发改同一科目的不同节点
    # 不再各读一份旧内容互相覆盖（校验失败在块内抛出，不落盘）。
    with cs.progress_transaction(slug) as progress:
        entries = progress.setdefault("nodes", {})
        entry = dict(entries.get(node_id) or {})
        # 读侧归一：旧六档值映射成三档再算流转（旧工作区写回时自然收敛到新词表）
        current_status = cs.normalize_status(
            entry.get("status") or node.get("status") or "未开始"
        )

        if payload.status is not None and payload.status != current_status:
            if payload.status not in cs.NODE_STATUSES:
                raise HTTPException(422, f"节点状态非法：{payload.status}")
            if payload.status not in cs.TRANSITIONS.get(current_status, []):
                raise HTTPException(409, f"不允许从 {current_status} 变更为 {payload.status}")
            if account_id.get() == "local" and payload.status == "已学完" and checkpoint_for(node):
                statuses = {item["id"]: cs.normalize_status((entries.get(item["id"]) or {}).get("status")
                                                            or item.get("status")) for item in nodes}
                if any(statuses.get(prerequisite) not in cs.DONE_STATUSES for prerequisite in node["prerequisites"]):
                    raise HTTPException(409, "请先完成这节课要求的前置课。")
                if produce.lesson_availability(cs.subject_dir(slug), index, node_id, node["kind"])["state"] != "ready":
                    raise HTTPException(409, "课件或独立验收材料尚不完整，补齐后才能完成课时。")
                learning_activity.require_checkpoint_submission(
                    slug, node_id, payload.checkpoint_operation, payload.checkpoint_criteria
                )
            entry["status"] = payload.status

        if payload.notes is not None:
            entry["notes"] = payload.notes
        if payload.lab_status is not None:
            if payload.lab_status not in cs.LAB_STATUSES:
                raise HTTPException(422, f"lab_status 非法，可选值：{'/'.join(cs.LAB_STATUSES)}")
            entry["lab_status"] = payload.lab_status

        if entry != (entries.get(node_id) or {}):
            entries[node_id] = entry

    return {"ok": True, "node": cs.effective_node(node, entry, index, cs.TRANSITIONS)}
