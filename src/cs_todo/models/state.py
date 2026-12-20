"""状态与展示模型：全部冻结数据类，任何变化都整体替换。

* :class:`AppState` —— 视图模型持有的唯一真相（原始任务 + 交互状态）。
* :class:`ViewState` —— 由服务查询能力派生出的只读投影，视图只认这一层。
* :class:`QuadrantGroup` —— 四象限看板的一格（象限 + 该格里的任务行）。
* :class:`TaskRow` —— 一条任务在树里的位置：层级、子任务数与完成数。
* :class:`CalendarView` —— 日历分区的整份投影：当月每一天的简易日程、未排期计数。
* :class:`TaskDetail` —— 详情对话框要展示的那一条（含父任务与子任务进度）。
* :class:`FormSeed` —— 新建表单的初值：从哪一格、或哪条任务下面进来。
* :class:`TaskDraft` / :class:`TaskChanges` —— 跨越层边界的数据载荷，避免用
  ``**kwargs`` 传业务字段导致调用点与契约漂移。

这里只有"数据长什么样"，没有筛选、排序、校验等规则，也没有任何 UI 类型。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, time
from typing import TypedDict

from cs_todo.models.agenda import CalendarDay, DayCell, YearMonth
from cs_todo.models.background import (
    BackgroundJob,
    BackgroundRun,
    BackgroundView,
    JobRuntime,
)
from cs_todo.models.enums import (
    CalendarMode,
    Category,
    Section,
    TaskStatus,
    ViewMode,
)
from cs_todo.models.quadrant import Level, Quadrant
from cs_todo.models.task import Task

__all__ = [
    "AppState",
    "CalendarView",
    "TaskDetail",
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
    #: 日历：正在看的月份（当月 1 号）与正在看的那一天。分开存是因为翻月不必选日，
    #: 翻过去只是"看看那个月有什么"，选日才换右侧的时间轴。
    #: 日历的锚点日：月视图看它所在的月、周视图看它所在的周、年视图看它所在的年。
    #: 三种粒度共用一个锚点，切换粒度时不会"跳回今天"。
    calendar_anchor: date = field(default_factory=date.today)
    calendar_mode: CalendarMode = CalendarMode.MONTH
    #: 正在看的那一天（点格子里的「+N 更多」或格子空白处打开）；``None`` = 没开
    calendar_open: date | None = None
    detail_id: int | None = None
    #: 后台任务：持久化任务列表、运行时进度、筛选与三个对话框的目标。
    background_jobs: tuple[BackgroundJob, ...] = ()
    background_runtime: tuple[JobRuntime, ...] = ()
    background_filter: str = "all"
    background_form_open: bool = False
    background_delete_id: int | None = None
    background_history_id: int | None = None
    background_runs: tuple[BackgroundRun, ...] = ()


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
class CalendarView:
    """日历分区要渲染的全部内容：一个月、每一格、一句提示。

    单独装成一份而不是往 :class:`ViewState` 里摊一堆字段：日历的变化（翻月、开某天）
    与清单的筛选毫不相干，分开之后刷新时也只重算这一小块。
    """

    mode: CalendarMode
    """当前粒度：月 / 周 / 年。"""

    month: date
    """月视图与周视图所属的月（1 号）；翻页的标题也用它。"""

    week_start: date
    """周视图的周一。"""

    week_index: int
    """周视图：这一周是所属月份的第几周（从 1 起）。"""

    year: int
    """年视图：看的年份。"""

    days: tuple[DayCell, ...]
    """月视图：当月有内容的每一天（空的日期格不占一份数据）。"""

    week_days: tuple[DayCell, ...]
    """周视图：周一到周日七格（没有内容的日子也在，保持七列对齐）。"""

    months: tuple[YearMonth, ...]
    """年视图：十二个月的任务密度。"""

    day_open: date | None
    """正在用对话框查看的那一天。"""

    day_agenda: CalendarDay | None
    """那一天按整点摊开的样子 —— 格子里只放得下几行，对话框里给全部。"""

    unscheduled: int
    """没截止日也没做完的任务数：不在日历上，页脚提示一句。"""

    def cell_of(self, day: date) -> DayCell | None:
        """某一天的内容；没有内容返回 ``None``。

        42 个格子的线性查找在这里是划算的：数据量小到不值得为它建字典。
        """
        return next((cell for cell in self.days if cell.day == day), None)


@dataclass(frozen=True, slots=True)
class TaskDetail:
    """详情对话框的一份快照：一条任务 + 它在树里的上下文。

    只读：对话框里的每个动作都交回视图模型（编辑 / 勾选 / 关闭），视图不据此改数据。
    """

    task: Task
    parent: Task | None = None
    children: int = 0
    done_children: int = 0

    @property
    def is_subtask(self) -> bool:
        """是不是挂在别的任务下面。"""
        return self.parent is not None

    @property
    def has_children(self) -> bool:
        """有没有子任务。"""
        return self.children > 0

    @property
    def is_done(self) -> bool:
        """是否已完成。"""
        return self.task.status == TaskStatus.COMPLETED.value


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
    calendar: CalendarView
    detail: TaskDetail | None
    background: BackgroundView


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
    #: 截止时刻（本地墙钟，分钟精度）；``None`` = 只到日期的全天截止。
    due_time: time | None = None
    parent_id: int | None = None


class TaskChanges(TypedDict, total=False):
    """局部更新任务时允许出现的字段（编译期可检查）。"""

    title: str
    importance: str
    urgency: str
    category: str
    labels: str
    note: str
    sort_order: int
    due_date: date | None
    due_time: time | None
    parent_id: int | None