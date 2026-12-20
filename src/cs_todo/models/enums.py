"""领域枚举：任务属性、筛选档位、视图模式与反馈语气。

统一用 :class:`enum.StrEnum`（Python 3.11+）：既是强类型常量，又保持字符串语义，
写库、做字典键、拼文案时不需要 ``.value`` 来回转换。字符串取值与迁移前逐字一致，
旧库里的 ``"pending"`` 无需翻译。

轻重判断不在本模块 —— 重要度 / 紧急度与四象限见 :mod:`cs_todo.models.quadrant`。
"""
from __future__ import annotations

from enum import StrEnum

__all__ = [
    "CalendarMode",
    "Category",
    "FilterStatus",
    "IntervalUnit",
    "JobKind",
    "RunStatus",
    "ScheduleKind",
    "Section",
    "TaskStatus",
    "ToastTone",
    "ViewMode",
]


class Section(StrEnum):
    """左侧子菜单：任务管理的三个分区。

    顺序即界面顺序：清单 → 日历 → 后台任务。``CALENDAR`` 夹在两者之间，因为
    "今天要做什么"（清单）与"哪天要做什么"（日历）是同一件事的两种问法；
    ``BACKGROUND`` 是定时提醒、脚本与周期刷新的调度中心。
    """

    TODAY = "today"
    CALENDAR = "calendar"
    BACKGROUND = "background"


class ViewMode(StrEnum):
    """今日任务的两种呈现方式：一条列表，或一张四象限看板。"""

    LIST = "list"
    QUADRANT = "quadrant"


class CalendarMode(StrEnum):
    """日历的三种粒度：一个月、一周、一年。

    三者共用同一个锚点日：翻页只挪锚点，切换粒度不丢上下文 —— 正在看 12 月就切到
    "12 月的那一周"，而不是回到今天。
    """

    MONTH = "month"
    WEEK = "week"
    YEAR = "year"


class Category(StrEnum):
    """任务分类。"""

    WORK = "work"
    STUDY = "study"
    LIFE = "life"


class TaskStatus(StrEnum):
    """任务完成态。"""

    PENDING = "pending"
    COMPLETED = "completed"


class FilterStatus(StrEnum):
    """状态筛选档位；``ALL`` 表示不筛选。"""

    ALL = "all"
    PENDING = TaskStatus.PENDING.value
    COMPLETED = TaskStatus.COMPLETED.value


class ToastTone(StrEnum):
    """一次性提示的语气。视图负责把它投影成 ``ui.StyleType``。"""

    SUCCESS = "success"
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"


class JobKind(StrEnum):
    """后台任务的三种形态：通知提醒、定时脚本、周期数据刷新。"""

    NOTIFY = "notify"
    SCRIPT = "script"
    REFRESH = "refresh"


class ScheduleKind(StrEnum):
    """后台任务的三种调度方式：间隔循环、每天定时、单次触发。"""

    INTERVAL = "interval"
    DAILY = "daily"
    ONCE = "once"


class IntervalUnit(StrEnum):
    """间隔时长单位。"""

    SECONDS = "seconds"
    MINUTES = "minutes"
    HOURS = "hours"


class RunStatus(StrEnum):
    """一次后台任务执行的结果。"""

    SUCCESS = "success"
    FAILED = "failed"