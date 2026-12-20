"""基础设施层对外暴露的抽象接口。

服务层只依赖这里的 ``Protocol``，不认识 SQLite、会话工厂或迁移细节。组合根注入
具体实现，因此换数据库只需替换实现，业务代码一行不动。

接口只描述"能做什么"；返回的一律是 models 层的 :class:`~models.task.Task`。
"""
from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Protocol, runtime_checkable

from cs_todo.models.background import (
    BackgroundJob,
    BackgroundJobChanges,
    BackgroundJobDraft,
    BackgroundRun,
    ScheduleSpec,
)
from cs_todo.models.state import TaskChanges, TaskDraft
from cs_todo.models.task import Task

__all__ = ["BackgroundRepository", "SchedulerGateway", "TaskRepository"]


@runtime_checkable
class TaskRepository(Protocol):
    """任务持久化端口：实现内部自行管理事务与连接。"""

    def initialize(self) -> None:
        """建表并补齐历史库缺失的列（幂等）。"""

    def list(self) -> list[Task]:
        """按 ``sort_order`` 升序返回全部任务。"""

    def get(self, task_id: int) -> Task | None:
        """按 id 取任务；不存在返回 ``None``。"""

    def create(self, draft: TaskDraft) -> Task:
        """新建任务并置于列表最前。"""

    def update(self, task_id: int, changes: TaskChanges) -> Task | None:
        """局部更新；任务不存在返回 ``None``。"""

    def set_status(self, task_id: int, status: str) -> Task | None:
        """写入完成态，并同步维护完成时刻（单次数据库往返）。"""

    def delete(self, task_id: int) -> bool:
        """删除任务；任务不存在返回 ``False``。"""

    def reorder(self, ordered_ids: list[int]) -> None:
        """按 id 顺序持久化排序。"""


@runtime_checkable
class BackgroundRepository(Protocol):
    """后台任务与运行记录的持久化端口。"""

    def initialize(self) -> None:
        """建表（幂等）。"""

    def list_jobs(self) -> list[BackgroundJob]:
        """返回全部后台任务（最近创建在前）。"""

    def get_job(self, job_id: int) -> BackgroundJob | None:
        """按 id 取后台任务。"""

    def create_job(self, draft: BackgroundJobDraft) -> BackgroundJob:
        """新建后台任务。"""

    def update_job(
        self, job_id: int, changes: BackgroundJobChanges
    ) -> BackgroundJob | None:
        """局部更新后台任务并刷新 ``updated_at``。"""

    def delete_job(self, job_id: int) -> bool:
        """删除后台任务及其运行记录；不存在返回 ``False``。"""

    def create_run(self, run: BackgroundRun) -> BackgroundRun:
        """追加一条运行记录。"""

    def list_runs(self, job_id: int | None = None, limit: int = 20) -> list[BackgroundRun]:
        """按时间倒序返回运行记录；``job_id`` 为空时返回全局最近记录。"""

    def dispose(self) -> None:
        """释放数据库连接池（关闭流程调用，可再次连接）。"""


@runtime_checkable
class SchedulerGateway(Protocol):
    """异步调度器端口：由 APScheduler 适配器实现，业务层不认识具体调度库。"""

    @property
    def running(self) -> bool:
        """调度器是否已启动。"""

    def start(self, loop: asyncio.AbstractEventLoop) -> None:
        """绑定事件循环并启动调度器（幂等）。"""

    def add_job(
        self,
        job_id: int,
        spec: ScheduleSpec,
        callback: Callable[[], Awaitable[None]],
    ) -> None:
        """按规则注册一个异步回调任务；同 id 会覆盖旧规则。"""

    def remove_job(self, job_id: int) -> None:
        """移除任务（不存在时静默忽略）。"""

    def pause_job(self, job_id: int) -> None:
        """暂停任务（不存在时静默忽略）。"""

    def resume_job(self, job_id: int) -> None:
        """恢复任务（不存在时静默忽略）。"""

    def next_run_time(self, job_id: int) -> datetime | None:
        """下一次触发时刻（本地 naive）；暂停 / 已移除返回 ``None``。"""

    def shutdown(self) -> None:
        """停止调度器并释放定时器（幂等）。"""
