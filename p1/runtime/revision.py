from __future__ import annotations

from collections import deque
from collections.abc import Mapping
from typing import Any


def affected(state: Mapping[str, Any], plan: Mapping[str, Any]) -> set[str]:
    """Return changed nodes and their downstream nodes for an in-flight revision."""
    try:
        if state["status"] not in {"running", "paused"}:
            raise ValueError("state must be running or paused")
        tasks = state["tasks"]
        old_tasks = {n["id"]: n for n in state["plan"]["nodes"]}
        new_tasks = {n["id"]: n for n in plan["nodes"]}
        old_change = state["plan"].get("change", "")
        new_change = plan["change"]
        manager = state["final"]
    except (KeyError, TypeError) as exc:
        raise ValueError("state and plan are missing required fields") from exc

    if not isinstance(old_tasks, Mapping) or not isinstance(new_tasks, Mapping):
        raise ValueError("tasks must be mappings")
    if not isinstance(old_change, str) or not isinstance(new_change, str):
        raise ValueError("change must be text")
    if (
        not new_change.strip()
        or new_change == old_change
        or not new_change.startswith(old_change)
    ):
        raise ValueError(
            "change must be nonempty, different, and retain its old prefix"
        )
    if manager not in old_tasks or manager not in new_tasks:
        raise ValueError("manager task must exist")
    if tasks[manager].get("status") != "running" or tasks[manager].get(
        "sealedForDelivery"
    ):
        raise ValueError("manager must be running and unsealed")

    changed = set(new_tasks) - set(old_tasks)
    for node, task in old_tasks.items():
        if node != manager and tasks[node].get("status") != "done":
            raise ValueError("已有分支尚未全部验收")
        if node not in new_tasks:
            raise ValueError("不能移除原节点")
        revised = new_tasks[node]
        if task.get("review") and not revised.get("review"):
            raise ValueError("不能取消人工验收")
        if task.get("mode") != revised.get("mode"):
            raise ValueError("不能变更原节点类型")
        old, new = dict(task), dict(revised)
        for field in ("files", "needs", "required", "staticIds"):
            old[field] = set(task.get(field, []))
            new[field] = set(revised.get(field, []))
            if not old[field] <= new[field]:
                raise ValueError(f"不能移除原节点的 {field}")
        if old != new:
            changed.add(node)

    if not changed:
        raise ValueError("change must alter a task definition")

    dependants: dict[str, set[str]] = {node: set() for node in new_tasks}
    for node, task in new_tasks.items():
        for dependency in task.get("needs", ()):
            if dependency in dependants:
                dependants[dependency].add(node)
    result = set(changed)
    queue = deque(changed)
    while queue:
        node = queue.popleft()
        for child in dependants.get(node, ()):
            if child not in result:
                result.add(child)
                queue.append(child)
    return result
