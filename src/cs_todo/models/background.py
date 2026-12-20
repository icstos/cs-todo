"""后台任务模型：调度规则、持久化表结构、运行时状态与事件载荷。

这一层只描述"后台任务长什么样"：三种任务（通知提醒 / 定时脚本 / 周期刷新）、
三种调度方式（间隔 / 每天 / 单次）、运行记录与进度快照。真正的调度与执行在
``service`` 与 ``infra``；视图只消费这里导出的冻结数据类。

几个刻意的约定：

* **周期配置按"数值 + 单位"存** —— 用户设的是"每 5 分钟"，不是 300 秒；
  界面回显时不用反推单位，也不会把"每小时"显示成"每 60 分钟"。
* **单次任务的触发时刻按本地墙钟存（naive datetime）** —— 与任务的截止时刻
  同一口径：用户在本地选的时间就是本地读数，不做时区换算。
* **运行记录单独一张表** —— 每次执行的成功 / 失败与输出摘要都留痕，任务行本身
  只保存"最近一次"的结果，界面不用为了显示状态去查全量历史。
"""
from __future__ import annotations

import os
import shlex
import shutil
import sys
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from enum import StrEnum
from pathlib import Path
from typing import Optional, TypedDict

from sqlmodel import DateTime, Field, SQLModel

from cs_todo.models.enums import (
    IntervalUnit,
    JobKind,
    RunStatus,
    ScheduleKind,
    ToastTone,
)

__all__ = [
    "BackgroundAlert",
    "BackgroundEvent",
    "BackgroundEventKind",
    "BackgroundJob",
    "BackgroundJobChanges",
    "BackgroundJobDraft",
    "BackgroundJobView",
    "BackgroundRun",
    "BackgroundView",
    "JobRuntime",
    "MISFIRE_GRACE_SECONDS",
    "ScheduleSpec",
    "build_script_command",
    "default_run_at",
    "next_occurrence",
    "schedule_spec",
    "split_script_args",
]

#: 错过触发的最大补跑宽限（秒）；调度器与恢复逻辑共用这一个值。
MISFIRE_GRACE_SECONDS: int = 30

_UNIT_SECONDS: dict[IntervalUnit, int] = {
    IntervalUnit.SECONDS: 1,
    IntervalUnit.MINUTES: 60,
    IntervalUnit.HOURS: 3600,
}


class BackgroundEventKind(StrEnum):
    """服务层推给视图模型的执行事件种类。"""

    CHANGED = "changed"
    """任务列表 / 持久化状态发生变化（新增、暂停、恢复、删除、运行结束）。"""

    STARTED = "started"
    PROGRESS = "progress"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


def _utc_now() -> datetime:
    """带 UTC 时区的当前时间（SQLAlchemy 2 的 datetime 列要求 aware 值）。"""
    return datetime.now(timezone.utc)


class BackgroundJob(SQLModel, table=True):
    """一条自定义后台任务（含调度规则与最近一次执行结果）。"""

    __tablename__ = "background_jobs"

    id: Optional[int] = Field(default=None, primary_key=True)
    name: str = Field(index=True, max_length=100)
    kind: str = Field(default=JobKind.NOTIFY.value, index=True)
    schedule_kind: str = Field(default=ScheduleKind.INTERVAL.value)

    #: 间隔调度：数值 + 单位（秒 / 分钟 / 小时）。
    interval_value: int = Field(default=10)
    interval_unit: str = Field(default=IntervalUnit.MINUTES.value)
    #: 每日调度：本地墙钟时刻。
    daily_time: Optional[time] = Field(default=None)
    #: 单次调度：本地墙钟时刻（naive datetime，显式按无时区列存储）。
    run_at: Optional[datetime] = Field(
        default=None, sa_type=DateTime(timezone=False)
    )

    #: 通知内容（``notify``）。
    message: str = Field(default="", max_length=2000)
    #: 脚本路径与参数（``script``）。
    script_path: str = Field(default="", max_length=500)
    script_args: str = Field(default="", max_length=1000)

    #: 用户暂停（暂停期间不触发，重启后保持暂停）。
    paused: bool = Field(default=False)
    #: 单次任务是否已经跑完（成功或失败都算，重启后不再重新排期）。
    finished: bool = Field(default=False)

    last_run_at: Optional[datetime] = Field(default=None)
    last_status: str = Field(default="")
    last_message: str = Field(default="", max_length=1000)

    created_at: datetime = Field(default_factory=_utc_now, index=True)
    updated_at: datetime = Field(default_factory=_utc_now)


class BackgroundRun(SQLModel, table=True):
    """一次后台任务执行的历史记录。"""

    __tablename__ = "background_runs"

    id: Optional[int] = Field(default=None, primary_key=True)
    job_id: int = Field(index=True)
    job_name: str = Field(default="", max_length=100)
    status: str = Field(default=RunStatus.SUCCESS.value)
    message: str = Field(default="", max_length=500)
    output: str = Field(default="", max_length=2000)
    started_at: datetime = Field(default_factory=_utc_now)
    finished_at: datetime = Field(default_factory=_utc_now)


@dataclass(frozen=True, slots=True)
class ScheduleSpec:
    """与存储解耦的调度规则；供 APScheduler 适配器与纯函数计算共享。"""

    kind: ScheduleKind = ScheduleKind.INTERVAL
    interval_value: int = 10
    interval_unit: IntervalUnit = IntervalUnit.MINUTES
    daily_time: time | None = None
    run_at: datetime | None = None

    @property
    def interval_seconds(self) -> int:
        """间隔调度的总秒数（至少 1 秒）。"""
        return max(1, int(self.interval_value)) * _UNIT_SECONDS[self.interval_unit]

    @property
    def interval_delta(self) -> timedelta:
        """间隔调度的时间差。"""
        return timedelta(seconds=self.interval_seconds)


def schedule_spec(job: BackgroundJob) -> ScheduleSpec:
    """从持久化任务取出调度规则；脏数据回退到默认值而不抛异常。"""
    try:
        kind = ScheduleKind(job.schedule_kind)
    except ValueError:
        kind = ScheduleKind.INTERVAL
    try:
        unit = IntervalUnit(job.interval_unit)
    except ValueError:
        unit = IntervalUnit.MINUTES
    return ScheduleSpec(
        kind=kind,
        interval_value=max(1, int(job.interval_value or 1)),
        interval_unit=unit,
        daily_time=job.daily_time,
        run_at=job.run_at,
    )


def next_occurrence(spec: ScheduleSpec, now: datetime) -> datetime:
    """下一次触发时刻的纯函数计算（用于展示兜底与单测复算）。

    Args:
        spec: 调度规则。
        now: 当前本地 naive 时间（与单次任务的 ``run_at`` 同轴）。

    Returns:
        下一次触发时刻（本地 naive）：间隔 = 现在 + 间隔；每天 = 今天或明天
        的设定时刻；单次 = 设定的触发时刻。
    """
    if spec.kind is ScheduleKind.INTERVAL:
        return now + spec.interval_delta
    if spec.kind is ScheduleKind.DAILY:
        moment = spec.daily_time or time(9, 0)
        candidate = datetime.combine(now.date(), moment)
        if candidate <= now:
            candidate += timedelta(days=1)
        return candidate
    return spec.run_at if spec.run_at is not None else now


def default_run_at(now: datetime | None = None) -> datetime:
    """单次提醒的默认时刻：当前时间 + 5 分钟，秒与微秒清零。"""
    moment = now if now is not None else datetime.now()
    return (moment + timedelta(minutes=5)).replace(second=0, microsecond=0)


def split_script_args(text: str) -> list[str]:
    """把一行参数文本拆成参数列表；支持引号包裹含空格的参数。

    Windows 下 ``shlex`` 的 posix 模式会把反斜杠当转义符（路径会被吃掉），
    因此按平台选模式；非 posix 模式保留引号，这里再剥掉最外层成对引号。
    """
    cleaned = text.strip()
    if not cleaned:
        return []
    if os.name == "nt":
        tokens = shlex.split(cleaned, posix=False)
        return [
            token[1:-1]
            if len(token) >= 2 and token[0] == token[-1] and token[0] in "\"'"
            else token
            for token in tokens
        ]
    return shlex.split(cleaned)


def build_script_command(script_path: str, script_args: str) -> list[str]:
    """把脚本路径 + 参数组成可交给 ``asyncio.create_subprocess_exec`` 的命令。

    * ``.py`` / ``.pyw``：用当前解释器执行，避免依赖文件关联；
    * ``.bat`` / ``.cmd``：走 ``cmd /c``；
    * ``.sh``：有 ``bash`` 时显式解释，否则直接尝试执行；
    * ``.ps1``：``powershell -File``；
    * 其余按可执行文件直接启动。

    Args:
        script_path: 脚本路径（可以是相对路径；调用方负责按工作目录解析）。
        script_args: 一行参数文本。

    Returns:
        命令参数列表（第一个元素是可执行文件）。
    """
    suffix = Path(script_path).suffix.lower()
    args = split_script_args(script_args)
    if suffix in {".py", ".pyw"}:
        return [sys.executable, script_path, *args]
    if suffix in {".bat", ".cmd"}:
        return [os.environ.get("COMSPEC", "cmd.exe"), "/c", script_path, *args]
    if suffix == ".sh":
        if os.name == "nt":
            bash = shutil.which("bash")
            return [bash, script_path, *args] if bash else [script_path, *args]
        return [script_path, *args]
    if suffix == ".ps1":
        powershell = shutil.which("powershell") or shutil.which("pwsh")
        if powershell:
            return [powershell, "-NoProfile", "-File", script_path, *args]
        return [script_path, *args]
    return [script_path, *args]


@dataclass(frozen=True, slots=True)
class BackgroundJobDraft:
    """新建后台任务时从表单提交上来的字段集合。"""

    name: str
    kind: str = JobKind.NOTIFY.value
    schedule_kind: str = ScheduleKind.INTERVAL.value
    interval_value: int = 10
    interval_unit: str = IntervalUnit.MINUTES.value
    daily_time: time | None = None
    run_at: datetime | None = None
    message: str = ""
    script_path: str = ""
    script_args: str = ""


class BackgroundJobChanges(TypedDict, total=False):
    """局部更新后台任务时允许出现的字段（与仓储层契约一致）。"""

    name: str
    kind: str
    schedule_kind: str
    interval_value: int
    interval_unit: str
    daily_time: time | None
    run_at: datetime | None
    message: str
    script_path: str
    script_args: str
    paused: bool
    finished: bool
    last_run_at: datetime | None
    last_status: str
    last_message: str


@dataclass(frozen=True, slots=True)
class JobRuntime:
    """运行中任务的瞬时进度（不落库；每次变化整体替换）。"""

    job_id: int
    running: bool = False
    progress: float | None = None
    message: str = ""

    @property
    def percent(self) -> int | None:
        """进度百分比；不确定进度返回 ``None``。"""
        if self.progress is None:
            return None
        return max(0, min(100, round(self.progress * 100)))


@dataclass(frozen=True, slots=True)
class BackgroundJobView:
    """一条后台任务的只读展示投影：任务 + 运行时 + 下次触发时刻。"""

    job: BackgroundJob
    runtime: JobRuntime
    next_run_at: datetime | None = None

    @property
    def running(self) -> bool:
        """当前是否正在执行。"""
        return self.runtime.running


@dataclass(frozen=True, slots=True)
class BackgroundView:
    """后台任务分区的整份只读投影。"""

    jobs: tuple[BackgroundJobView, ...] = ()
    filter: str = "all"
    total: int = 0
    running: int = 0
    paused: int = 0
    scheduler_ready: bool = False
    form_open: bool = False
    delete_id: int | None = None
    delete_target: BackgroundJob | None = None
    history_target: BackgroundJob | None = None
    history_runs: tuple[BackgroundRun, ...] = ()


@dataclass(frozen=True, slots=True)
class BackgroundEvent:
    """服务层发给视图模型的一次执行事件（纯数据，可在单测里直接构造）。"""

    kind: BackgroundEventKind
    job_id: int | None = None
    progress: float | None = None
    message: str = ""


@dataclass(frozen=True, slots=True)
class BackgroundAlert:
    """需要用户看见的后台提醒：前台走 cs-ui Notification，后台走系统通知。"""

    seq: int
    title: str
    body: str
    tone: ToastTone = ToastTone.INFO
    job_id: int | None = None