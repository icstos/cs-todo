"""服务层对外暴露的抽象接口。

视图模型只依赖这里的 ``Protocol``，因此业务编排可以脱离 SQLite 与 UI 单独测试。
方法名保持与迁移前一致，调用点只需换一层注入。
"""
from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from datetime import datetime
from typing import Protocol, runtime_checkable

from cs_todo.models.background import (
    BackgroundEvent,
    BackgroundJob,
    BackgroundJobDraft,
    BackgroundRun,
)
from cs_todo.models.state import TaskChanges, TaskDraft
from cs_todo.models.task import Task

__all__ = ["BackgroundService", "RefreshAction", "TaskService"]

#: 周期数据刷新动作：返回一句完成摘要（也允许是异步实现）。
type RefreshAction = Callable[[], str | Awaitable[str]]


@runtime_checkable
class TaskService(Protocol):
    """任务业务服务：CRUD 编排 + 查询投影。"""

    def initialize(self) -> None:
        """初始化底层存储（幂等）。"""

    def list_tasks(self) -> list[Task]:
        """返回全部任务，顺序由仓储决定。"""

    def get_task(self, task_id: int) -> Task | None:
        """按 id 取任务。"""

    def create_task(self, draft: TaskDraft) -> Task:
        """校验并新建任务；标题为空抛 :class:`InvalidTaskError`。"""

    def update_task(self, task_id: int, changes: TaskChanges) -> Task | None:
        """校验并局部更新任务。"""

    def set_status(self, task_id: int, status: str) -> Task | None:
        """写入完成态（连带完成时刻）。"""

    def delete_task(self, task_id: int) -> bool:
        """删除任务。"""

    def reorder_tasks(self, ordered_ids: list[int]) -> None:
        """持久化任务顺序。"""

    def filter_tasks(
        self,
        tasks: Sequence[Task],
        *,
        category: str = "all",
        status: str = "all",
        focus_mode: bool = False,
        search_query: str = "",
    ) -> list[Task]:
        """按专注模式 / 分类 / 状态 / 关键词筛选，保留既有顺序。"""

    def task_stats(self, tasks: Sequence[Task]) -> tuple[int, int]:
        """返回 ``(已完成数, 总数)``。"""


@runtime_checkable
class BackgroundService(Protocol):
    """后台任务服务：持久化、调度、执行、通知与生命周期。"""

    @property
    def ready(self) -> bool:
        """调度器是否已启动并可以接收新任务。"""

    def initialize(self) -> None:
        """初始化持久化存储（幂等）。"""

    def bind_listener(self, listener: Callable[[BackgroundEvent], None] | None) -> None:
        """绑定唯一事件监听者；传 ``None`` 解绑。"""

    def set_refresh_action(self, action: RefreshAction | None) -> None:
        """注册周期刷新要调用的数据重载动作。"""

    def start(self, loop: asyncio.AbstractEventLoop) -> None:
        """绑定事件循环、启动调度器并恢复持久化任务。"""

    def shutdown(self) -> None:
        """停止调度器、取消运行中的任务并清理子进程（幂等）。"""

    def list_jobs(self) -> list[BackgroundJob]:
        """返回全部后台任务。"""

    def get_job(self, job_id: int) -> BackgroundJob | None:
        """按 id 取后台任务。"""

    def add_job(self, draft: BackgroundJobDraft) -> BackgroundJob:
        """校验并新建后台任务，随后按规则注册到调度器。"""

    def delete_job(self, job_id: int) -> bool:
        """删除任务、停止调度并清掉运行记录。"""

    def pause_job(self, job_id: int) -> BackgroundJob | None:
        """暂停任务（持久化暂停态）。"""

    def resume_job(self, job_id: int) -> BackgroundJob | None:
        """恢复任务（重新排期）。"""

    def run_now(self, job_id: int) -> bool:
        """立刻手动执行一次（不改变原有调度）；已在运行返回 ``False``。"""

    def list_runs(self, job_id: int | None = None, limit: int = 20) -> list[BackgroundRun]:
        """按时间倒序返回运行记录。"""

    def next_run(self, job_id: int) -> datetime | None:
        """下一次触发时刻（本地 naive）；未排期返回 ``None``。"""
