"""状态与展示模型：全部冻结数据类，任何变化都整体替换。

* :class:`AppState` —— 视图模型持有的唯一真相（原始任务 + 交互状态）。
* :class:`ViewState` —— 由服务查询能力派生出的只读投影，视图只认这一层。
* :class:`QuadrantGroup` —— 四象限看板的一格（象限 + 该格里的任务行）。
* :class:`TaskRow` —— 一条任务在树里的位置：层级、子任务数与完成数。
* :class:`FormSeed` —— 新建表单的初值：从哪一格、或哪条任务下面进来。
* :class:`TaskDraft` / :class:`TaskChanges` —— 跨越层边界的数据载荷，避免用
  ``**kwargs`` 传业务字段导致调用点与契约漂移。

这里只有"数据长什么样"，没有筛选、排序、校验等规则，也没有任何 UI 类型。
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import TypedDict

from cs_todo.models.enums import Category, Section, ViewMode
from cs_todo.models.quadrant import Level, Quadrant
from cs_todo.models.task import Task

__all__ = [
    "AppState",
    "FormSeed",
    "QuadrantGroup",
    "TaskChanges",
    "TaskDraft",
    "TaskRow",
    "ViewState",
]


@dataclass(frozen=True, slots=True)
class FormSeed:
    """新建表单的初值：从四象限某一格进来，或从某条任务下面进来。

    两个字段互不冲突：从卡片「+」进来带象限，从某行「＋」进来说父任务。
    """

    quadrant: Quadrant | None = None
    parent_id: int | None = None


@dataclass(frozen=True, slots=True)
class AppState:
    """视图模型的原始状态。"""

    tasks: tuple[Task, ...] = ()
    section: Section = Section.TODAY
    view_mode: ViewMode = ViewMode.LIST
    category: str = "all"
    status: str = "all"
    focus_mode: bool = False
    search_query: str = ""
    search_focus_key: int = 0
    form_open: bool = False
    editing_id: int | None = None
    form_seed: FormSeed = FormSeed()
    delete_id: int | None = None


@dataclass(frozen=True, slots=True)
class TaskRow:
    """一行展示数据：任务本身 + 它在树里的位置 + 子任务进度。

    ``depth`` 为 0 是顶级任务、1 是子任务；父任务被筛选挡掉时子任务按 0 处理，
    这样它不会孤零零地缩进半格。
    """

    task: Task
    depth: int = 0
    children: int = 0
    done_children: int = 0

    @property
    def is_subtask(self) -> bool:
        """是不是作为子任务展示。"""
        return self.depth > 0

    @property
    def has_children(self) -> bool:
        """有没有子任务（有就不许再被收进别人下面）。"""
        return self.children > 0


@dataclass(frozen=True, slots=True)
class QuadrantGroup:
    """四象限看板的一格：象限 + 落在这里的任务行（未完成在前，子任务跟着父任务）。"""

    quadrant: Quadrant
    rows: tuple[TaskRow, ...] = ()

    @property
    def count(self) -> int:
        """格子里有几条任务（含子任务）。"""
        return len(self.rows)


@dataclass(frozen=True, slots=True)
class ViewState:
    """视图可直接渲染的派生状态（由 ViewModel 计算并缓存）。"""

    all_tasks: tuple[Task, ...]
    visible_tasks: tuple[Task, ...]
    rows: tuple[TaskRow, ...]
    quadrants: tuple[QuadrantGroup, ...]
    section: Section
    view_mode: ViewMode
    completed: int
    total: int
    category: str
    status: str
    focus_mode: bool
    search_query: str
    search_focus_key: int
    form_open: bool
    editing_id: int | None
    editing_task: Task | None
    form_seed: FormSeed
    form_parent: Task | None
    delete_id: int | None
    delete_target: Task | None
    delete_subtasks: int


@dataclass(frozen=True, slots=True)
class TaskDraft:
    """新建 / 编辑表单提交上来的字段集合。"""

    title: str
    importance: str = Level.HIGH.value
    urgency: str = Level.LOW.value
    category: str = Category.WORK.value
    note: str = ""
    labels: str = ""
    due_date: date | None = None
    parent_id: int | None = None


class TaskChanges(TypedDict, total=False):
    """局部更新任务时允许出现的字段（编译期可检查）。"""

    title: str
    importance: str
    urgency: str
    category: str
    status: str
    labels: str
    note: str
    sort_order: int
    due_date: date | None
    parent_id: int | None