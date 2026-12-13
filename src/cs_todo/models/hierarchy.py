"""任务层级：父 / 子关系的全部判定与排列，只有这一份。

**只有一层**：一条任务可以挂在另一条**顶级**任务下面，子任务下面不能再挂。再深的
树在这种"今日待办"的界面里既看不出层次，也没有对应的操作收益 —— 一格四象限、
一行一条任务，两层已经够用。

这里的函数全是纯函数、只吃 :class:`~cs_todo.models.task.Task` 列表：视图模型用它算
展示顺序，服务层用它做校验。于是"什么算合法、谁排在谁后面"只写一次，界面和数据库
不会各说各话。
"""
from __future__ import annotations

from collections.abc import Sequence

from cs_todo.models.quadrant import Quadrant
from cs_todo.models.task import Task

__all__ = [
    "arrange",
    "children_index",
    "include_children",
    "nest_refusal",
    "parent_refusal",
    "placement_index",
]


def children_index(tasks: Sequence[Task]) -> dict[int, list[Task]]:
    """父任务 id → 它的子任务（已按 ``sort_order`` 升序）。"""
    index: dict[int, list[Task]] = {}
    for task in sorted(tasks, key=lambda item: item.sort_order):
        if task.parent_id is not None:
            index.setdefault(task.parent_id, []).append(task)
    return index


def arrange(tasks: Sequence[Task]) -> tuple[Task, ...]:
    """展示顺序：每条顶级任务后面紧跟它的子任务。

    父任务不在这一批里（比如被搜索或筛选挡掉了）时，它的子任务按原位出场 ——
    不会因为父任务没被搜到就一起消失。
    """
    ordered = sorted(tasks, key=lambda item: item.sort_order)
    present = {task.id for task in ordered}
    kids = children_index(ordered)
    rows: list[Task] = []
    for task in ordered:
        if task.parent_id is not None and task.parent_id in present:
            continue  # 有父任务在场：跟着父任务出场
        rows.append(task)
        rows.extend(kids.get(task.id, ()))
    return tuple(rows)


def include_children(
    visible: Sequence[Task],
    all_tasks: Sequence[Task],
) -> tuple[Task, ...]:
    """把"在场的父任务"的子任务一并带上。

    父任务被搜到、子任务没命中时，光看一条父任务读不出它还欠着几件事；
    反过来也一样 —— 子任务在场、父任务被筛掉时，子任务自己按顶级出场
    （见 :func:`arrange`）。层级不该被筛选切断。
    """
    present = {task.id for task in visible}
    extra = [
        task
        for task in all_tasks
        if task.parent_id in present and task.id not in present
    ]
    return (*visible, *extra)


def parent_refusal(tasks: Sequence[Task], parent_id: int | None) -> str | None:
    """能不能把某条任务挂到 ``parent_id`` 下面：能返回 ``None``，否则给一句原因。

    新建子任务时用这个（那时子任务还没有 id）。
    """
    if parent_id is None:
        return None
    parent = next((task for task in tasks if task.id == parent_id), None)
    if parent is None:
        return "目标任务不存在"
    if parent.parent_id is not None:
        return "子任务下面不能再挂子任务"
    return None


def nest_refusal(tasks: Sequence[Task], child_id: int, parent_id: int | None) -> str | None:
    """把一条**已有**任务收成子任务前先问一句"行不行"。

    拒绝的理由都写成给用户看的一句话 —— 视图模型直接把它当提示弹出来，
    不必再翻译一次。
    """
    if parent_id is None:
        return None
    if child_id == parent_id:
        return "不能把任务挂到它自己身上"
    reason = parent_refusal(tasks, parent_id)
    if reason is not None:
        return reason
    child = next((task for task in tasks if task.id == child_id), None)
    if child is None:
        return "任务不存在"
    if child.parent_id == parent_id:
        return None  # 已经是它的子任务
    if any(task.parent_id == child_id for task in tasks):
        return "它下面还有子任务，不能再变成子任务"
    return None


def placement_index(
    tasks: Sequence[Task],
    *,
    quadrant: Quadrant,
    parent_id: int | None,
    before_id: int | None,
) -> int:
    """算出被移动任务在新顺序里的落点下标。

    ``tasks`` 里**不含**被移动的那一条。优先级依次是：

    1. 锚点 —— 落到某条的上沿，就插到它前面（同级；它的父任务就是落点的父任务）；
    2. 目标父任务的末尾 —— 落到某条身上，就排在它最后一个子任务之后；
    3. 该象限顶级任务的末尾 —— 落到空白处，排在那一格最后；
    4. 都没有 —— 放到最前。
    """
    if before_id is not None:
        for index, task in enumerate(tasks):
            if task.id == before_id:
                return index
    if parent_id is not None:
        siblings = [
            index for index, task in enumerate(tasks) if task.parent_id == parent_id
        ]
        if siblings:
            return siblings[-1] + 1
        for index, task in enumerate(tasks):
            if task.id == parent_id:
                return index + 1
        return 0
    members = [
        index
        for index, task in enumerate(tasks)
        if task.parent_id is None and task.quadrant is quadrant
    ]
    return members[-1] + 1 if members else 0