"""四象限：重要度 × 紧急度，是任务唯一的轻重判断。

艾森豪威尔矩阵把"要紧"拆成两个互相独立的问题 —— 重不重要（值不值得做）、
紧不紧急（要不要现在做）。两个维度交叉出四个象限，每个象限自带一种处理方式；
相比一维的"高 / 中 / 低"，它不只回答"先做哪个"，还解释了"为什么"。

存库只存两个维度（``importance`` / ``urgency``），象限是**派生值**：单一真相，
不会出现"象限写着紧急、字段却是不紧急"这种自相矛盾的数据。
"""
from __future__ import annotations

from enum import StrEnum

__all__ = ["Level", "QUADRANT_ORDER", "Quadrant", "levels_of", "quadrant_of"]


class Level(StrEnum):
    """单个维度的两档；重要度与紧急度共用这一套取值。"""

    HIGH = "high"
    LOW = "low"


class Quadrant(StrEnum):
    """艾森豪威尔四象限；取值本身就说清了"该怎么做"。"""

    DO_NOW = "do_now"  # 重要且紧急 —— 马上做
    SCHEDULE = "schedule"  # 重要不紧急 —— 安排时间做
    DELEGATE = "delegate"  # 紧急不重要 —— 交给别人做
    LATER = "later"  # 都不 —— 有空再说


#: 规范顺序：与矩阵图一致（先行「重要」，再行「不重要」；列内先「紧急」后「不紧急」）。
#: 分组、筛选项与任何需要"四个象限依次出场"的地方都用它，避免各处各排一套。
QUADRANT_ORDER: tuple[Quadrant, ...] = (
    Quadrant.DO_NOW,
    Quadrant.SCHEDULE,
    Quadrant.DELEGATE,
    Quadrant.LATER,
)

#: (重要度, 紧急度) → 象限。两个维度各只有两档，直接列全，比 if 链更容易核对。
_FLAGS: dict[tuple[str, str], Quadrant] = {
    (Level.HIGH.value, Level.HIGH.value): Quadrant.DO_NOW,
    (Level.HIGH.value, Level.LOW.value): Quadrant.SCHEDULE,
    (Level.LOW.value, Level.HIGH.value): Quadrant.DELEGATE,
    (Level.LOW.value, Level.LOW.value): Quadrant.LATER,
}

#: 象限 → 两个维度的取值；表单按象限新建任务时用。
_LEVELS: dict[Quadrant, tuple[Level, Level]] = {
    quadrant: (Level(importance), Level(urgency))
    for (importance, urgency), quadrant in _FLAGS.items()
}


def quadrant_of(importance: str, urgency: str) -> Quadrant:
    """由两个维度算出象限；遇到脏数据退回「稍后做」，不让界面崩。"""
    return _FLAGS.get((importance, urgency), Quadrant.LATER)


def levels_of(quadrant: Quadrant) -> tuple[Level, Level]:
    """由象限反推 ``(重要度, 紧急度)`` —— 用于"在这个象限里新建任务"。"""
    return _LEVELS[quadrant]