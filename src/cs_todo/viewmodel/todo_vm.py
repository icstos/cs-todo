"""待办视图模型：持有 UI 状态，编排服务调用，产出只读展示状态。

这里是"界面为什么会变成这样"的唯一答案：筛选结果、统计、对话框目标、空态判定、
提示文案全部由状态派生。视图不保存第二份真相，也不判断业务规则。

乐观更新与迁移前一致：勾选 / 删除 / 拖拽先改本地快照让界面立即响应，失败时再整表
重载并给出提示。用户可见文案逐字保留。
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone

from cs_todo.models.agenda import (
    day_view,
    month_days,
    month_of_week,
    shift_month,
    unscheduled_count,
    week_days,
    week_index,
    week_start,
    year_months,
)
from cs_todo.models.background import (
    BackgroundAlert,
    BackgroundEvent,
    BackgroundEventKind,
    BackgroundJob,
    BackgroundJobDraft,
    BackgroundJobView,
    BackgroundRun,
    BackgroundView,
    JobRuntime,
)
from cs_todo.models.enums import (
    JobKind,
    CalendarMode,
    Section,
    TaskStatus,
    ToastTone,
    ViewMode,
)
from cs_todo.models.errors import InvalidScheduleError, InvalidTaskError
from cs_todo.models.events import Shortcut
from cs_todo.models.hierarchy import (
    arrange,
    children_index,
    include_children,
    nest_refusal,
    placement_index,
)
from cs_todo.models.quadrant import QUADRANT_ORDER, Quadrant, levels_of
from cs_todo.models.state import (
    AppState,
    CalendarView,
    FormSeed,
    QuadrantGroup,
    TaskChanges,
    TaskDraft,
    TaskDetail,
    TaskRow,
    ViewState,
)
from cs_todo.models.task import Task
from cs_todo.service.ports import BackgroundService, TaskService
from cs_todo.viewmodel.base import ViewModel

__all__ = ["TodoViewModelImpl", "build_rows", "group_quadrants"]


def _days_in_month(year: int, month: int) -> int:
    """某年某月有几天：只给"换年时别落到 2 月 30"这一件事用。"""
    if month == 12:
        return 31
    return (date(year, month + 1, 1) - date(year, month, 1)).days


def build_rows(
    visible: Sequence[Task],
    all_tasks: Sequence[Task],
) -> tuple[TaskRow, ...]:
    """把筛选后的任务排成展示行：父任务后面紧跟子任务。

    子任务进度按**全部**任务算（不是滤镜后的那批）：父任务上写的"1/3"要是随筛选
    忽多忽少，用户就不知道该信哪一个。纯函数，脱离会话即可断言。
    """
    present = {task.id for task in visible}
    kids = children_index(all_tasks)
    rows: list[TaskRow] = []
    for task in arrange(visible):
        children = kids.get(task.id, ())
        rows.append(
            TaskRow(
                task=task,
                # 父任务被筛掉时按顶级处理：不缩进、也不假装它还有父级
                depth=1 if task.parent_id in present else 0,
                children=len(children),
                done_children=sum(
                    1
                    for child in children
                    if child.status == TaskStatus.COMPLETED.value
                ),
            )
        )
    return tuple(rows)


def group_quadrants(rows: Sequence[TaskRow]) -> tuple[QuadrantGroup, ...]:
    """把展示行分进四个象限。

    子任务跟着父任务走（同一个象限、紧挨着），所以"这一格有几条"数的就是行数；
    已完成的沉到格底，但**整块搬**：父任务与它的子任务一起，不会把树拆散。
    """
    quadrant_of: dict[int, Quadrant] = {}
    for row in rows:
        parent = quadrant_of.get(row.task.parent_id) if row.task.parent_id else None
        quadrant_of[row.task.id] = parent or row.task.quadrant

    grouped: dict[Quadrant, list[TaskRow]] = {}
    for quadrant in QUADRANT_ORDER:
        blocks: list[list[TaskRow]] = []
        for row in rows:
            if quadrant_of[row.task.id] is not quadrant:
                continue
            if row.depth == 0:
                blocks.append([row])
            elif blocks:
                blocks[-1].append(row)
            else:
                blocks.append([row])
        # 完成的任务沉底；list.sort 稳定，其余顺序原样保留
        blocks.sort(key=lambda block: block[0].task.status == TaskStatus.COMPLETED.value)
        grouped[quadrant] = [row for block in blocks for row in block]

    return tuple(
        QuadrantGroup(quadrant, tuple(grouped[quadrant]))
        for quadrant in QUADRANT_ORDER
    )


class TodoViewModelImpl(ViewModel[AppState]):
    """具体视图模型。只依赖服务端口，不依赖任何 UI 类型。"""

    def __init__(
        self,
        service: TaskService,
        background: BackgroundService | None = None,
    ) -> None:
        super().__init__(AppState())
        self._service = service
        self._background = background
        self._view_cache: ViewState | None = None
        self._alerts: list[BackgroundAlert] = []
        self._alert_seq = 0
        if background is not None:
            background.bind_listener(self._on_background_event)
            background.set_refresh_action(self._refresh_data)

    # ------------------------------------------------------------------ 后台提醒队列
    @property
    def alert_seq(self) -> int:
        """最近一条后台提醒的序号（视图用它作为播报副作用的依赖）。"""
        return self._alert_seq

    def claim_alerts(self) -> tuple[BackgroundAlert, ...]:
        """取走尚未播报的后台提醒；重复调用不会重放。"""
        claimed = tuple(self._alerts)
        self._alerts.clear()
        return claimed

    def _enqueue_alert(
        self,
        title: str,
        body: str,
        tone: ToastTone = ToastTone.INFO,
        job_id: int | None = None,
    ) -> None:
        """挂一条需要视图分渠道播报的后台提醒。"""
        self._alert_seq += 1
        self._alerts.append(
            BackgroundAlert(
                seq=self._alert_seq,
                title=title,
                body=body,
                tone=tone,
                job_id=job_id,
            )
        )

    # ------------------------------------------------------------------ 派生状态
    @property
    def view(self) -> ViewState:
        """当前展示状态；只在状态变化后重算并缓存。"""
        if self._view_cache is None:
            state = self._state
            all_tasks = list(state.tasks)
            visible = include_children(
                tuple(
                    self._service.filter_tasks(
                        all_tasks,
                        category=state.category,
                        status=state.status,
                        focus_mode=state.focus_mode,
                        search_query=state.search_query,
                    )
                ),
                all_tasks,
            )
            completed, total = self._service.task_stats(all_tasks)
            rows = build_rows(visible, all_tasks)
            editing = (
                self._find(state.editing_id) if state.editing_id is not None else None
            )
            deleting = self._find(state.delete_id) if state.delete_id is not None else None
            seed = state.form_seed
            seed_parent = self._find(seed.parent_id) if seed.parent_id else None

            # 详情对话框的目标与它的子任务进度：和编辑表单一样，从内存快照现算，
            # 渲染期不再打数据库。
            detail = self._find(state.detail_id) if state.detail_id is not None else None
            detail_parent = (
                self._find(detail.parent_id)
                if detail is not None and detail.parent_id is not None
                else None
            )
            detail_kids = (
                children_index(all_tasks).get(detail.id, ())
                if detail is not None
                else ()
            )
            if editing is not None and editing.parent_id is not None:
                seed_parent = self._find(editing.parent_id)
            anchor = state.calendar_anchor
            mode = state.calendar_mode
            month_first = anchor.replace(day=1)
            monday = week_start(anchor)
            self._view_cache = ViewState(
                calendar=CalendarView(
                    mode=mode,
                    month=month_of_week(monday) if mode is CalendarMode.WEEK else month_first,
                    week_start=monday,
                    week_index=week_index(monday),
                    year=anchor.year,
                    # 只算当前粒度要用的那一份：翻月不必算年视图的 504 个格子
                    days=month_days(all_tasks, month_first)
                    if mode is CalendarMode.MONTH
                    else (),
                    week_days=week_days(all_tasks, monday)
                    if mode is CalendarMode.WEEK
                    else (),
                    months=year_months(all_tasks, anchor.year)
                    if mode is CalendarMode.YEAR
                    else (),
                    day_open=state.calendar_open,
                    day_agenda=(
                        day_view(all_tasks, state.calendar_open)
                        if state.calendar_open is not None
                        else None
                    ),
                    unscheduled=unscheduled_count(all_tasks),
                ),
                all_tasks=state.tasks,
                visible_tasks=visible,
                rows=rows,
                quadrants=group_quadrants(rows),
                section=state.section,
                view_mode=state.view_mode,
                completed=completed,
                total=total,
                category=state.category,
                status=state.status,
                focus_mode=state.focus_mode,
                search_query=state.search_query,
                search_focus_key=state.search_focus_key,
                form_open=state.form_open,
                editing_id=state.editing_id,
                editing_task=editing,
                form_seed=seed,
                form_parent=seed_parent,
                delete_id=state.delete_id,
                delete_target=deleting,
                delete_subtasks=(
                    len(children_index(all_tasks).get(state.delete_id, ()))
                    if state.delete_id is not None
                    else 0
                ),
                detail=(
                    TaskDetail(
                        task=detail,
                        parent=detail_parent,
                        children=len(detail_kids),
                        done_children=sum(
                            1
                            for child in detail_kids
                            if child.status == TaskStatus.COMPLETED.value
                        ),
                    )
                    if detail is not None
                    else None
                ),
                background=self._background_projection(),
            )
        return self._view_cache

    def _find(self, task_id: int) -> Task | None:
        """从内存快照找任务，避免渲染期再打一次数据库。"""
        return next((task for task in self._state.tasks if task.id == task_id), None)

    def _find_background(self, job_id: int | None) -> BackgroundJob | None:
        """从内存快照找后台任务。"""
        if job_id is None:
            return None
        return next(
            (job for job in self._state.background_jobs if job.id == job_id), None
        )

    def _next_run_for(self, job: BackgroundJob) -> datetime | None:
        """向调度器查询某任务的下次触发时刻；暂停 / 已完成 / 无服务时返回 ``None``。"""
        if (
            job.id is None
            or job.finished
            or job.paused
            or self._background is None
        ):
            return None
        try:
            return self._background.next_run(job.id)
        except Exception:  # noqa: BLE001 - 查询失败只影响展示，不能让界面崩
            return None

    def _background_projection(self) -> BackgroundView:
        """把后台任务原始状态 + 运行时 + 下次触发时刻合成只读投影。"""
        state = self._state
        runtimes = {runtime.job_id: runtime for runtime in state.background_runtime}
        all_views = tuple(
            BackgroundJobView(
                job=job,
                runtime=runtimes.get(job.id, JobRuntime(job_id=job.id)),
                next_run_at=self._next_run_for(job),
            )
            for job in state.background_jobs
            if job.id is not None
        )
        shown = (
            all_views
            if state.background_filter == "all"
            else tuple(
                view
                for view in all_views
                if view.job.kind == state.background_filter
            )
        )
        return BackgroundView(
            jobs=shown,
            filter=state.background_filter,
            total=len(all_views),
            running=sum(1 for view in all_views if view.runtime.running),
            paused=sum(
                1
                for view in all_views
                if view.job.paused and not view.job.finished and not view.runtime.running
            ),
            scheduler_ready=bool(
                self._background is not None and self._background.ready
            ),
            form_open=state.background_form_open,
            delete_id=state.background_delete_id,
            delete_target=self._find_background(state.background_delete_id),
            history_target=self._find_background(state.background_history_id),
            history_runs=(
                state.background_runs
                if state.background_history_id is not None
                else ()
            ),
        )

    def _flush(self) -> None:
        """状态变更后作废派生缓存并通知视图。"""
        self._view_cache = None
        super()._flush()

    def _reload_tasks(self) -> None:
        """从服务重新读取任务（失败回滚路径）。"""
        self._state = replace(self._state, tasks=tuple(self._service.list_tasks()))

    # ------------------------------------------------------------------ 后台任务
    def _reload_background_jobs(self) -> None:
        """从服务重新读取后台任务，并清掉已不存在任务的运行时进度。"""
        if self._background is None:
            self._set(background_jobs=(), background_runtime=())
            return
        try:
            jobs = tuple(self._background.list_jobs())
        except Exception:  # noqa: BLE001 - 读取失败保留旧快照
            jobs = self._state.background_jobs
        alive = {job.id for job in jobs}
        runtime = tuple(
            item for item in self._state.background_runtime if item.job_id in alive
        )
        self._set(background_jobs=jobs, background_runtime=runtime)

    def _refresh_data(self) -> str:
        """周期数据刷新：重新载入任务与后台任务快照并返回完成摘要。"""
        self._reload_tasks()
        self._reload_background_jobs()
        self._flush()
        return f"已刷新 {len(self._state.tasks)} 条任务"

    def _set_runtime(self, runtime: JobRuntime) -> None:
        """替换某个任务的运行时进度快照。"""
        others = tuple(
            item
            for item in self._state.background_runtime
            if item.job_id != runtime.job_id
        )
        self._set(background_runtime=others + (runtime,))

    def _reload_background_runs(self, job_id: int) -> None:
        """刷新历史对话框里的运行记录。"""
        if self._background is None:
            return
        try:
            runs = tuple(self._background.list_runs(job_id, 20))
        except Exception:  # noqa: BLE001
            runs = ()
        self._set(background_runs=runs)

    def _on_background_event(self, event: BackgroundEvent) -> None:
        """接收服务事件：更新运行时进度、刷新列表并产生提醒。"""
        if event.kind is BackgroundEventKind.STARTED:
            if event.job_id is not None:
                self._set_runtime(
                    JobRuntime(
                        job_id=event.job_id,
                        running=True,
                        progress=0.0,
                        message=event.message or "开始执行",
                    )
                )
                self._flush()
            return
        if event.kind is BackgroundEventKind.PROGRESS:
            if event.job_id is not None:
                self._set_runtime(
                    JobRuntime(
                        job_id=event.job_id,
                        running=True,
                        progress=event.progress,
                        message=event.message,
                    )
                )
                self._flush()
            return
        if event.kind in (BackgroundEventKind.SUCCEEDED, BackgroundEventKind.FAILED):
            job_id = event.job_id
            if job_id is not None:
                self._set(
                    background_runtime=tuple(
                        item
                        for item in self._state.background_runtime
                        if item.job_id != job_id
                    )
                )
            self._reload_background_jobs()
            job = self._find_background(job_id)
            if event.kind is BackgroundEventKind.SUCCEEDED:
                if job is not None and job.kind == JobKind.NOTIFY.value:
                    self._enqueue_alert(
                        job.name,
                        job.message.strip() or "时间到啦",
                        ToastTone.INFO,
                        job.id,
                    )
                elif job is not None and job.kind == JobKind.SCRIPT.value:
                    summary = (
                        event.message.strip()
                        or job.last_message.strip()
                        or "执行完成"
                    )
                    self._enqueue_alert(
                        "脚本执行成功",
                        f"{job.name} · {summary}",
                        ToastTone.SUCCESS,
                        job.id,
                    )
                # 周期刷新成功只更新状态文本，不反复弹提醒
            else:
                name = job.name if job is not None else "后台任务"
                detail = event.message.strip() or (
                    job.last_message.strip() if job is not None else ""
                )
                self._enqueue_alert(
                    "后台任务执行失败",
                    f"{name}：{detail or '未知错误'}",
                    ToastTone.ERROR,
                    job.id if job is not None else job_id,
                )
            if job_id is not None and self._state.background_history_id == job_id:
                self._reload_background_runs(job_id)
            self._flush()
            return
        # CHANGED：任务列表 / 暂停状态发生变化
        self._reload_background_jobs()
        self._flush()

    def set_background_filter(self, value: str) -> None:
        """切换后台任务类型筛选。"""
        if value not in {
            "all",
            JobKind.NOTIFY.value,
            JobKind.SCRIPT.value,
            JobKind.REFRESH.value,
        }:
            value = "all"
        if value != self._state.background_filter:
            self._set(background_filter=value)
            self._flush()

    def open_background_form(self) -> None:
        """打开新建后台任务对话框。"""
        if self._background is None:
            self._notify("后台任务服务未就绪", ToastTone.ERROR)
            self._flush()
            return
        self._set(
            background_form_open=True,
            background_delete_id=None,
            background_history_id=None,
        )
        self._flush()

    def close_background_form(self) -> None:
        """关闭新建后台任务对话框。"""
        if not self._state.background_form_open:
            return
        self._set(background_form_open=False)
        self._flush()

    def create_background_task(self, draft: BackgroundJobDraft) -> None:
        """提交新建后台任务；校验失败留在对话框里提示。"""
        if self._background is None:
            self._notify("后台任务服务未就绪", ToastTone.ERROR)
            self._flush()
            return
        try:
            job = self._background.add_job(draft)
        except InvalidScheduleError as error:
            self._notify(str(error) or "请检查任务配置", ToastTone.INFO)
            self._flush()
            return
        except Exception:  # noqa: BLE001
            self._notify("创建失败，请重试", ToastTone.ERROR)
            self._flush()
            return
        self._reload_background_jobs()
        self._set(background_form_open=False)
        self._notify(f"后台任务「{job.name}」已创建", ToastTone.SUCCESS)
        self._flush()

    def request_background_delete(self, job_id: int) -> None:
        """请求删除后台任务（只打开确认框）。"""
        if self._find_background(job_id) is None:
            return
        self._set(
            background_delete_id=job_id,
            background_form_open=False,
            background_history_id=None,
        )
        self._flush()

    def cancel_background_delete(self) -> None:
        """取消删除后台任务。"""
        if self._state.background_delete_id is None:
            return
        self._set(background_delete_id=None)
        self._flush()

    def confirm_background_delete(self) -> None:
        """确认删除后台任务。"""
        job_id = self._state.background_delete_id
        if job_id is None:
            return
        target = self._find_background(job_id)
        if self._background is None:
            self._set(background_delete_id=None)
            self._flush()
            return
        try:
            deleted = self._background.delete_job(job_id)
        except Exception:  # noqa: BLE001
            self._set(background_delete_id=None)
            self._notify("删除失败，请重试", ToastTone.ERROR)
            self._flush()
            return
        self._set(background_delete_id=None)
        if not deleted:
            self._reload_background_jobs()
            self._notify("删除失败，请重试", ToastTone.ERROR)
            self._flush()
            return
        self._reload_background_jobs()
        self._notify(
            f"已删除「{target.name if target is not None else '后台任务'}」",
            ToastTone.SUCCESS,
        )
        self._flush()

    def toggle_background_pause(self, job_id: int) -> None:
        """暂停 / 恢复后台任务。"""
        job = self._find_background(job_id)
        if job is None or job.finished or self._background is None:
            return
        try:
            if job.paused:
                self._background.resume_job(job_id)
                message = f"已恢复「{job.name}」"
            else:
                self._background.pause_job(job_id)
                message = f"已暂停「{job.name}」"
        except InvalidScheduleError as error:
            self._notify(str(error), ToastTone.INFO)
            self._flush()
            return
        except Exception:  # noqa: BLE001
            self._notify("操作失败，请重试", ToastTone.ERROR)
            self._flush()
            return
        self._reload_background_jobs()
        self._notify(message, ToastTone.SUCCESS)
        self._flush()

    def run_background_now(self, job_id: int) -> None:
        """立刻手动运行一次后台任务。"""
        job = self._find_background(job_id)
        if job is None or self._background is None:
            return
        try:
            started = self._background.run_now(job_id)
        except InvalidScheduleError as error:
            self._notify(str(error), ToastTone.INFO)
            self._flush()
            return
        except Exception:  # noqa: BLE001
            self._notify("启动失败，请重试", ToastTone.ERROR)
            self._flush()
            return
        self._notify(
            f"已开始运行「{job.name}」" if started else "任务正在运行中",
            ToastTone.INFO,
        )
        self._flush()

    def open_background_history(self, job_id: int) -> None:
        """打开某条后台任务的运行记录对话框。"""
        if self._find_background(job_id) is None:
            return
        self._reload_background_runs(job_id)
        self._set(
            background_history_id=job_id,
            background_form_open=False,
            background_delete_id=None,
        )
        self._flush()

    def close_background_history(self) -> None:
        """关闭运行记录对话框。"""
        if self._state.background_history_id is None:
            return
        self._set(background_history_id=None, background_runs=())
        self._flush()

    def shutdown_background(self) -> None:
        """窗口关闭时停止后台调度与服务（幂等，出错也不阻塞关闭）。"""
        if self._background is None:
            return
        try:
            self._background.shutdown()
        except Exception:  # noqa: BLE001 - 关闭路径不能因为清理失败卡住
            pass

    # ------------------------------------------------------------------ 生命周期
    def bootstrap(self) -> None:
        """首次装载任务与后台任务；在视图挂载前调用，首帧即为最终数据。"""
        self._set(tasks=tuple(self._service.list_tasks()))
        if self._background is not None:
            self._reload_background_jobs()
        self._flush()

    # ------------------------------------------------------------------ 子菜单
    def select_section(self, section: Section) -> None:
        """切换左侧子菜单分区；切回时保持原有筛选与任务快照不变。

        进入日历分区时把"看哪天"复位到今天：隔天再打开，日历该停在今天，
        而不是上次随手点过的某一天。
        """
        if section == self._state.section:
            return
        if section is Section.CALENDAR:
            # 隔天再打开，日历该停在今天，而不是上次随手翻到的那一页
            self._set(
                section=section,
                calendar_anchor=date.today(),
                calendar_open=None,
            )
        elif section is Section.BACKGROUND:
            self._reload_background_jobs()
            self._set(section=section, detail_id=None, calendar_open=None)
        else:
            self._set(section=section, detail_id=None, calendar_open=None)
        self._flush()

    def set_view_mode(self, mode: ViewMode) -> None:
        """切换今日任务的呈现方式（列表 / 四象限）。"""
        if mode is not self._state.view_mode:
            self._set(view_mode=mode)
            self._flush()

    # ------------------------------------------------------------------ 日历
    def shift_period(self, delta: int) -> None:
        """翻页：按月 / 按周 / 按年，跟着当前粒度走。

        翻页只挪锚点，别的什么都不动 —— 于是三种粒度共用一个"我正在看哪一段"，
        切来切去不会迷路。
        """
        anchor = self._state.calendar_anchor
        mode = self._state.calendar_mode
        if mode is CalendarMode.WEEK:
            moved = anchor + timedelta(days=7 * delta)
        elif mode is CalendarMode.YEAR:
            # 2 月 29 日只在闰年存在：换年时退到 2 月 28
            year = anchor.year + delta
            moved = anchor.replace(
                year=year, day=min(anchor.day, _days_in_month(year, anchor.month))
            )
        else:
            moved = shift_month(anchor.replace(day=1), delta)
        if moved == anchor:
            return
        self._set(calendar_anchor=moved, calendar_open=None, detail_id=None)
        self._flush()

    def set_calendar_mode(self, mode: CalendarMode) -> None:
        """切换粒度（月 / 周 / 年）：锚点不动。"""
        if mode is self._state.calendar_mode:
            return
        self._set(calendar_mode=mode, calendar_open=None, detail_id=None)
        self._flush()

    def focus_month(self, first: date) -> None:
        """跳到某个月（年视图里点月份标题）：锚点落到那月 1 号，粒度切回月。"""
        self._set(
            calendar_anchor=first.replace(day=1),
            calendar_mode=CalendarMode.MONTH,
            calendar_open=None,
            detail_id=None,
        )
        self._flush()

    def go_today(self) -> None:
        """回到今天所在的月 / 周 / 年。"""
        today = date.today()
        if today == self._state.calendar_anchor:
            return
        self._set(calendar_anchor=today, calendar_open=None, detail_id=None)
        self._flush()

    def open_day(self, day: date) -> None:
        """打开某一天的完整日程（格子只放得下几行，剩下在这里看）。"""
        if day == self._state.calendar_open:
            return
        self._set(calendar_open=day, detail_id=None)
        self._flush()

    def close_day(self) -> None:
        """关闭当天日程。"""
        if self._state.calendar_open is None:
            return
        self._set(calendar_open=None)
        self._flush()

    def open_detail(self, task_id: int) -> None:
        """打开任务详情；已在看同一条时不重绘。

        从"某一天"的对话框里点进来时，把那层对话框收掉 —— 两个弹窗叠在一起，
        用户既看不清也不敢点。
        """
        if self._find(task_id) is None or task_id == self._state.detail_id:
            return
        self._set(detail_id=task_id, calendar_open=None)
        self._flush()

    def close_detail(self) -> None:
        """关闭任务详情。"""
        if self._state.detail_id is None:
            return
        self._set(detail_id=None)
        self._flush()

    # ------------------------------------------------------------------ 筛选条件
    def set_category(self, value: str) -> None:
        """切换分类筛选。"""
        if value != self._state.category:
            self._set(category=value)
            self._flush()

    def set_status(self, value: str) -> None:
        """切换状态筛选。"""
        if value != self._state.status:
            self._set(status=value)
            self._flush()

    def set_search_query(self, value: str) -> None:
        """更新搜索关键词。"""
        if value != self._state.search_query:
            self._set(search_query=value)
            self._flush()

    def focus_search(self) -> None:
        """请求搜索框获得焦点（Ctrl+F），用序号驱动视图重建输入框。"""
        self._set(search_focus_key=self._state.search_focus_key + 1)
        self._flush()

    def toggle_focus(self) -> None:
        """开关专注模式。"""
        self._set(focus_mode=not self._state.focus_mode)
        self._flush()

    # ------------------------------------------------------------------ 表单
    def open_add(
        self,
        quadrant: Quadrant | None = None,
        parent_id: int | None = None,
    ) -> None:
        """打开新建表单。

        Args:
            quadrant: 从四象限卡片「+」进来时带上那一格的维度当初值。
            parent_id: 从某条的「＋」进来时，新任务直接成为它的子任务。
        """
        self._set(
            form_open=True,
            editing_id=None,
            form_seed=FormSeed(quadrant=quadrant, parent_id=parent_id),
        )
        self._flush()

    def open_edit(self, task_id: int) -> None:
        """打开编辑表单。"""
        if self._find(task_id) is None:
            return
        # 从详情里点「编辑」：详情让位给表单，不要两个对话框叠在一起
        self._set(form_open=True, editing_id=task_id, form_seed=FormSeed(), detail_id=None)
        self._flush()

    def close_form(self) -> None:
        """关闭表单并清除编辑目标。"""
        if not self._state.form_open and self._state.editing_id is None:
            return
        self._set(form_open=False, editing_id=None, form_seed=FormSeed())
        self._flush()

    def save_form(self, draft: TaskDraft) -> None:
        """提交表单：校验 → 写入 → 成功提示 → 关闭并刷新。"""
        editing_id = self._state.editing_id
        try:
            if editing_id is not None:
                changes: TaskChanges = {
                    "title": draft.title,
                    "importance": draft.importance,
                    "urgency": draft.urgency,
                    "category": draft.category,
                    "note": draft.note,
                    "labels": draft.labels,
                    # 传 None 是合法值（= 清空截止日 / 回到全天），仓储层对此单独放行
                    "due_date": draft.due_date,
                    "due_time": draft.due_time,
                }
                self._service.update_task(editing_id, changes)
                message = "任务已更新"
            else:
                self._service.create_task(
                    replace(draft, parent_id=self._state.form_seed.parent_id)
                )
                message = "子任务已创建" if self._state.form_seed.parent_id else "任务已创建"
        except InvalidTaskError as error:
            # 领域错误自带一句人话（空标题 / 子任务层级），直接播出去
            self._notify(str(error) or "请填写任务标题", ToastTone.INFO)
            self._flush()
            return
        except Exception:
            self._notify("保存失败，请重试", ToastTone.ERROR)
            self._flush()
            return

        self._notify(message, ToastTone.SUCCESS)
        self._state = replace(
            self._state, form_open=False, editing_id=None, form_seed=FormSeed()
        )
        self._reload_tasks()
        self._flush()

    # ------------------------------------------------------------------ 删除
    def request_delete(self, task_id: int) -> None:
        """请求删除：只打开确认框，不写库。"""
        if self._find(task_id) is None:
            return
        self._set(delete_id=task_id)
        self._flush()

    def confirm_delete(self) -> None:
        """确认删除：先乐观移除，失败时回滚并提示。"""
        task_id = self._state.delete_id
        if task_id is None:
            return
        removed = self._find(task_id)
        doomed = {task_id} | {
            task.id for task in self._state.tasks if task.parent_id == task_id
        }
        self._state = replace(
            self._state,
            tasks=tuple(task for task in self._state.tasks if task.id not in doomed),
            delete_id=None,
        )
        try:
            if not self._service.delete_task(task_id):
                self._reload_tasks()
                self._notify("删除失败，请重试", ToastTone.ERROR)
                self._flush()
                return
        except Exception:
            self._reload_tasks()
            self._notify("删除失败，请重试", ToastTone.ERROR)
            self._flush()
            return
        title = removed.title if removed else "任务"
        self._notify(f"已删除「{title}」", ToastTone.SUCCESS)
        self._flush()

    def cancel_delete(self) -> None:
        """取消删除。"""
        if self._state.delete_id is None:
            return
        self._set(delete_id=None)
        self._flush()

    # ------------------------------------------------------------------ 列表操作
    def toggle_task(self, task_id: int) -> None:
        """翻转完成态：乐观更新，失败回滚。

        勾上一条父任务时，它下面还没做完的子任务一并勾上 —— 父任务写着"完成了"、
        子任务还亮着待办，是自相矛盾的状态。反过来取消勾选只影响它自己：
        "重开一件已归档的事"是更小的动作，不该顺带把子任务全部翻回来。
        """
        target = self._find(task_id)
        if target is None:
            return
        next_status = (
            TaskStatus.COMPLETED.value
            if target.status == TaskStatus.PENDING.value
            else TaskStatus.PENDING.value
        )
        completing = next_status == TaskStatus.COMPLETED.value
        followers = (
            [
                child
                for child in children_index(self._state.tasks).get(task_id, [])
                if completing and child.status != next_status
            ]
            if target.parent_id is None and completing
            else []
        )
        touched = {task_id, *(child.id for child in followers)}
        # 乐观更新连完成时刻一起改：日历上"哪天做完的"立刻跟着动，不必等写库回来
        stamp = datetime.now(timezone.utc) if completing else None
        self._set(
            tasks=tuple(
                task.model_copy(update={"status": next_status, "completed_at": stamp})
                if task.id in touched
                else task
                for task in self._state.tasks
            )
        )
        try:
            self._service.set_status(task_id, next_status)
            for child in followers:
                self._service.set_status(child.id, next_status)
        except Exception:
            self._reload_tasks()
            self._notify("更新失败，请重试", ToastTone.ERROR)
        self._flush()

    def place_task(
        self,
        task_id: int,
        *,
        quadrant: Quadrant | None = None,
        parent_id: int | None = None,
        before_id: int | None = None,
    ) -> None:
        """拖放落位：改父任务、改象限、改顺序，一次写完。

        三个参数正好对应三种手势，视图不必自己算任何东西：

        * ``parent_id`` —— 落到某一条身上：成为它的子任务（``None`` = 独立任务）；
        * ``before_id`` —— 落到某一条的上沿：插到它前面，和它同级；
        * ``quadrant`` —— 落到某一格的空白处：换到这一格（``None`` = 保持现在这一格）。

        只有被拖的那一条（以及它跟随移动的子任务）会变，其余任务相对次序原样不动，
        所以列表视图和四象限里"同一批任务的先后"始终对得上。
        """
        task = self._find(task_id)
        if task is None:
            return
        refusal = nest_refusal(self._state.tasks, task_id, parent_id)
        if refusal is not None:
            self._notify(refusal, ToastTone.INFO)
            self._flush()
            return

        parent = self._find(parent_id) if parent_id is not None else None
        target_quadrant = quadrant or (parent.quadrant if parent else task.quadrant)
        importance, urgency = levels_of(target_quadrant)

        ordered = sorted(self._state.tasks, key=lambda item: item.sort_order)
        rest = [item for item in ordered if item.id != task_id]
        index = placement_index(
            rest,
            quadrant=target_quadrant,
            parent_id=parent_id,
            before_id=before_id,
        )
        moved = task.model_copy(
            update={
                "parent_id": parent_id,
                "importance": importance.value,
                "urgency": urgency.value,
            }
        )
        merged = [*rest[:index], moved, *rest[index:]]

        # 父任务换格时，挂在它下面的子任务一起换 —— 否则库里的维度和界面上的位置
        # 会渐渐对不上，等哪天把它提升成独立任务就"跳"到别的格去了。
        followers = (
            children_index(self._state.tasks).get(task_id, [])
            if parent_id is None
            else []
        )
        follower_ids = {child.id for child in followers}

        def updated(item: Task) -> Task:
            if item.id == task_id:
                return moved
            if item.id in follower_ids:
                return item.model_copy(
                    update={
                        "importance": importance.value,
                        "urgency": urgency.value,
                    }
                )
            return item

        new_tasks = tuple(
            updated(item).model_copy(update={"sort_order": position})
            for position, item in enumerate(merged)
        )
        if new_tasks == self._state.tasks:
            return  # 原地落回、什么都没变：不写库

        self._set(tasks=new_tasks)
        try:
            self._service.update_task(
                task_id,
                TaskChanges(
                    parent_id=parent_id,
                    importance=importance.value,
                    urgency=urgency.value,
                ),
            )
            for child in followers:
                self._service.update_task(
                    child.id,
                    TaskChanges(
                        importance=importance.value,
                        urgency=urgency.value,
                    ),
                )
            self._service.reorder_tasks([item.id for item in merged])
        except InvalidTaskError as error:
            self._reload_tasks()
            self._notify(str(error) or "移动失败", ToastTone.INFO)
        except Exception:
            self._reload_tasks()
            self._notify("移动失败，请重试", ToastTone.ERROR)
        self._flush()

    # ------------------------------------------------------------------ 快捷键
    def handle_escape(self) -> None:
        """Esc 逐层退出：表单 → 确认框 → 清空搜索。"""
        state = self._state
        if state.background_form_open:
            self.close_background_form()
        elif state.background_delete_id is not None:
            self.cancel_background_delete()
        elif state.background_history_id is not None:
            self.close_background_history()
        elif state.form_open:
            self.close_form()
        elif state.delete_id is not None:
            self.cancel_delete()
        elif state.detail_id is not None:
            self.close_detail()
        elif state.calendar_open is not None:
            self.close_day()
        elif state.search_query.strip():
            self.set_search_query("")

    def on_shortcut(self, shortcut: Shortcut) -> None:
        """处理视图翻译好的键盘手势。"""
        if shortcut.ctrl and shortcut.key == "N":
            self.open_add()
        elif shortcut.ctrl and shortcut.key == "F":
            self.focus_search()
        elif shortcut.key == "Escape":
            self.handle_escape()
