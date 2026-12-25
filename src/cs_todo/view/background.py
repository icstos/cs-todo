"""后台任务分区：任务列表、新建 / 删除 / 运行记录对话框与行内操作。

版式与"今日任务 / 日历"同一套语言：页头标题 + 统计元信息 + 右侧主按钮，
下方一条筛选栏，内容区用列表卡片承载每条任务。每一行都把"它什么时候跑、
上次结果如何、现在是否在跑"一次说清：

* 左侧形态图标与主题色对应（通知=主色、脚本=第三色、刷新=成功绿）；
* 标题旁给出"任务类型 + 当前状态"两枚角标；
* 第二行是调度规则与下次触发时刻，第三行是最近一次运行结果；
* 运行中的任务额外显示实时进度条与进度文字（由视图模型的事件驱动重绘）；
* 行末四枚图标按钮覆盖立即运行 / 运行记录 / 暂停恢复 / 删除。
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import ui
from ui.core.events import truthy

from cs_todo.models.background import (
    BackgroundJob,
    BackgroundJobDraft,
    BackgroundJobView,
    BackgroundRun,
    BackgroundView,
)
from cs_todo.models.constants import JOB_KIND_LABEL, RUN_STATUS_LABEL
from cs_todo.models.enums import JobKind, RunStatus
from cs_todo.view.background_form import BackgroundTaskForm, build_background_draft
from cs_todo.view.badges import badge
from cs_todo.view.design import (
    JOB_KIND_COLOR,
    JOB_KIND_ICON,
    SUCCESS_TEXT,
    TEXT_MUTED,
    TEXT_PRIMARY,
    TEXT_SECONDARY,
)
from cs_todo.view.formatting import (
    format_duration,
    format_last_run,
    format_next_run,
    format_schedule,
    format_timestamp,
    format_today,
)
from cs_todo.view.segments import SegmentedChoice
from cs_todo.view.task_form import FormRegistry

__all__ = ["BackgroundActions", "BackgroundPage", "BackgroundJobRow", "HistoryDialog"]

type JobHandler = Callable[[int], None]

_FILTER_ITEMS: tuple[tuple[str, str, ui.IconData | None], ...] = tuple(
    (value, label, None)
    for value, label in (
        ("all", "全部"),
        (JobKind.NOTIFY.value, JOB_KIND_LABEL[JobKind.NOTIFY.value]),
        (JobKind.SCRIPT.value, JOB_KIND_LABEL[JobKind.SCRIPT.value]),
        (JobKind.REFRESH.value, JOB_KIND_LABEL[JobKind.REFRESH.value]),
    )
)


@dataclass(frozen=True, slots=True)
class BackgroundActions:
    """后台任务页的全部回调：打包传递，页面与对话框的签名不会越堆越长。"""

    set_filter: Callable[[str], None]
    open_form: Callable[[], None]
    close_form: Callable[[], None]
    create: Callable[[BackgroundJobDraft], None]
    toggle_pause: JobHandler
    run_now: JobHandler
    request_delete: JobHandler
    cancel_delete: Callable[[], None]
    confirm_delete: Callable[[], None]
    open_history: JobHandler
    close_history: Callable[[], None]


def _dot() -> ui.Control:
    """元信息之间的分隔点。"""
    return ui.Text(
        "·", size=ui.FONT_SIZE["small"], color=ui.Colors.OUTLINE_VARIANT
    )


def _scheduler_badge(*, ready: bool) -> ui.Control:
    """调度器状态：一句明确的话，而不是只给一枚颜色点。"""
    if ready:
        return badge("调度器运行中", SUCCESS_TEXT, icon=ui.Icons.CHECK_CIRCLE)
    return badge("调度器未启动", ui.semantic_text("warning"), icon=ui.Icons.WARNING_AMBER)


def _status_badge(view: BackgroundJobView) -> ui.Control:
    """当前状态角标：运行中 / 等待中 / 已暂停 / 已完成 / 失败。"""
    job = view.job
    runtime = view.runtime
    if runtime.running:
        percent = runtime.percent
        text = f"运行中 {percent}%" if percent is not None else "运行中"
        return badge(text, ui.Colors.PRIMARY, icon=ui.Icons.TIMELAPSE)
    if job.finished:
        if job.last_status == RunStatus.FAILED.value:
            return badge(
                "失败", ui.semantic_text("danger"), icon=ui.Icons.ERROR_OUTLINE
            )
        return badge("已完成", SUCCESS_TEXT, icon=ui.Icons.CHECK_CIRCLE)
    if job.paused:
        return badge(
            "已暂停", ui.semantic_text("warning"), icon=ui.Icons.PAUSE
        )
    return badge("等待中", TEXT_SECONDARY, icon=ui.Icons.SCHEDULE)


def _last_result_line(job: BackgroundJob) -> ui.Control | None:
    """最近一次运行结果：时间 + 成败 + 摘要，一行说完。"""
    if job.last_run_at is None and not job.last_message.strip():
        return None
    parts: list[str] = []
    failed = job.last_status == RunStatus.FAILED.value
    if job.last_run_at is not None:
        parts.append(f"上次{format_last_run(job.last_run_at)}")
    if job.last_status:
        parts.append(RUN_STATUS_LABEL.get(job.last_status, job.last_status))
    if job.last_message.strip():
        parts.append(job.last_message.strip())
    text = " · ".join(parts)
    color = ui.semantic_text("danger") if failed else TEXT_MUTED
    return ui.Text(
        text,
        size=ui.FONT_SIZE["caption"],
        color=color,
        max_lines=2,
        overflow=ui.TextOverflow.ELLIPSIS,
        tooltip=text,
    )


def _action(icon: str, tooltip: str, on_click: Callable[[object], None]) -> ui.Control:
    """行末图标按钮：与任务行的操作按钮同一尺寸与留白。"""
    return ui.IconButton(
        icon=icon,
        icon_color=TEXT_SECONDARY,
        icon_size=ui.ICON_SIZE["md"],
        tooltip=tooltip,
        on_click=on_click,
        style=ui.ButtonStyle(padding=ui.Padding.all(6)),
    )


@ui.component
def BackgroundJobRow(view: BackgroundJobView, *, actions: BackgroundActions) -> ui.Control:
    """一条后台任务卡片。"""
    hovered, set_hovered = ui.use_state(False)
    job = view.job
    job_id = job.id or 0
    accent = JOB_KIND_COLOR.get(job.kind, ui.Colors.PRIMARY)
    icon = JOB_KIND_ICON.get(job.kind, ui.Icons.SCHEDULE)

    def handle_hover(event: ui.HoverEvent) -> None:
        value = truthy(event.data)
        if value != hovered:
            set_hovered(value)

    schedule_line = format_schedule(job)
    next_text = format_next_run(view.next_run_at)
    if next_text:
        schedule_line = f"{schedule_line} · 下次 {next_text}"

    progress_blocks: list[ui.Control] = []
    if view.runtime.running:
        percent = view.runtime.percent
        percent_text = f"{percent}%" if percent is not None else "执行中"
        progress_blocks = [
            ui.Container(height=2),
            ui.Row(
                spacing=ui.SPACE["2"],
                vertical_alignment=ui.CrossAxisAlignment.CENTER,
                controls=[
                    ui.Container(
                        expand=True,
                        content=ui.ProgressBar(
                            progress=view.runtime.progress,
                            color=accent,
                            bar_height=6,
                        ),
                    ),
                    ui.Text(
                        percent_text,
                        size=ui.FONT_SIZE["caption"],
                        weight=ui.FontWeight.W_600,
                        color=accent,
                    ),
                ],
            ),
            *(
                [
                    ui.Text(
                        view.runtime.message or "正在执行…",
                        size=ui.FONT_SIZE["caption"],
                        color=TEXT_SECONDARY,
                        max_lines=1,
                        overflow=ui.TextOverflow.ELLIPSIS,
                    )
                ]
                if view.runtime.message
                else []
            ),
        ]

    actions_row: list[ui.Control] = []
    if not job.finished:
        actions_row.append(
            _action(
                ui.Icons.PLAY_CIRCLE_OUTLINE,
                "立即运行",
                lambda _: actions.run_now(job_id),
            )
        )
        actions_row.append(
            _action(
                ui.Icons.PAUSE if not job.paused else ui.Icons.PLAY_ARROW,
                "恢复任务" if job.paused else "暂停任务",
                lambda _: actions.toggle_pause(job_id),
            )
        )
    actions_row.append(
        _action(ui.Icons.HISTORY, "运行记录", lambda _: actions.open_history(job_id))
    )
    actions_row.append(
        _action(ui.Icons.DELETE_OUTLINE, "删除", lambda _: actions.request_delete(job_id))
    )

    last_result = _last_result_line(job)

    return ui.Container(
        content=ui.Row(
            controls=[
                ui.Container(
                    width=36,
                    height=36,
                    alignment=ui.Alignment.CENTER,
                    bgcolor=ui.Colors.with_opacity(0.10, accent),
                    border_radius=ui.RADIUS["md"],
                    content=ui.Icon(icon, size=ui.ICON_SIZE["md"], color=accent),
                ),
                ui.Column(
                    controls=[
                        ui.Row(
                            controls=[
                                ui.Text(
                                    job.name,
                                    size=ui.FONT_SIZE["body"],
                                    weight=ui.FontWeight.W_600,
                                    color=TEXT_PRIMARY,
                                    max_lines=1,
                                    overflow=ui.TextOverflow.ELLIPSIS,
                                    expand=True,
                                ),
                                badge(
                                    JOB_KIND_LABEL.get(job.kind, job.kind),
                                    accent,
                                ),
                                _status_badge(view),
                            ],
                            spacing=ui.SPACE["2"],
                            vertical_alignment=ui.CrossAxisAlignment.CENTER,
                        ),
                        ui.Text(
                            schedule_line,
                            size=ui.FONT_SIZE["small"],
                            color=TEXT_SECONDARY,
                            max_lines=1,
                            overflow=ui.TextOverflow.ELLIPSIS,
                        ),
                        *([last_result] if last_result is not None else []),
                        *progress_blocks,
                    ],
                    spacing=2,
                    alignment=ui.MainAxisAlignment.CENTER,
                    expand=True,
                ),
                ui.Row(
                    controls=actions_row,
                    spacing=0,
                ),
            ],
            alignment=ui.MainAxisAlignment.START,
            vertical_alignment=ui.CrossAxisAlignment.CENTER,
            spacing=ui.SPACE["3"],
        ),
        padding=ui.Padding.symmetric(
            horizontal=ui.SPACE["3"],
            vertical=ui.SPACE["2"] + 2,
        ),
        border_radius=ui.RADIUS["lg"],
        bgcolor=ui.overlay(0.04) if hovered else ui.Colors.SURFACE,
        border=ui.Border.all(1, ui.Colors.OUTLINE_VARIANT),
        animate=ui.Animation(ui.DURATION["fast"], ui.AnimationCurve.EASE_OUT),
        on_hover=handle_hover,
    )


def _run_card(run: BackgroundRun) -> ui.Control:
    """运行记录对话框里的一条记录。"""
    success = run.status == RunStatus.SUCCESS.value
    tone = SUCCESS_TEXT if success else ui.semantic_text("danger")
    blocks: list[ui.Control] = [
        ui.Row(
            spacing=ui.SPACE["2"],
            vertical_alignment=ui.CrossAxisAlignment.CENTER,
            controls=[
                badge(
                    RUN_STATUS_LABEL.get(run.status, run.status),
                    tone,
                    icon=(
                        ui.Icons.CHECK_CIRCLE
                        if success
                        else ui.Icons.ERROR_OUTLINE
                    ),
                ),
                ui.Text(
                    format_timestamp(run.started_at),
                    size=ui.FONT_SIZE["caption"],
                    color=TEXT_MUTED,
                ),
                _dot(),
                ui.Text(
                    format_duration(run.started_at, run.finished_at),
                    size=ui.FONT_SIZE["caption"],
                    color=TEXT_MUTED,
                ),
                ui.Container(expand=True),
            ],
        )
    ]
    if run.message.strip():
        blocks.append(
            ui.Text(
                run.message.strip(),
                size=ui.FONT_SIZE["small"],
                color=TEXT_PRIMARY,
                max_lines=3,
                overflow=ui.TextOverflow.ELLIPSIS,
            )
        )
    if run.output.strip():
        blocks.append(
            ui.Container(
                bgcolor=ui.Colors.SURFACE_CONTAINER_LOW,
                border_radius=ui.RADIUS["sm"],
                padding=ui.Padding.all(ui.SPACE["2"]),
                content=ui.Text(
                    run.output.strip(),
                    size=ui.FONT_SIZE["caption"],
                    color=TEXT_SECONDARY,
                    max_lines=6,
                    overflow=ui.TextOverflow.ELLIPSIS,
                ),
            )
        )
    return ui.Container(
        bgcolor=ui.Colors.SURFACE_CONTAINER_LOW,
        border_radius=ui.RADIUS["md"],
        padding=ui.Padding.all(ui.SPACE["3"]),
        content=ui.Column(spacing=ui.SPACE["2"], tight=True, controls=blocks),
    )


def HistoryDialog(
    target: BackgroundJob,
    runs: tuple[BackgroundRun, ...],
    *,
    on_close: Callable[[], None],
) -> ui.AlertDialog:
    """某条后台任务的运行记录：最近 20 次的成功 / 失败、耗时与输出摘要。"""
    accent = JOB_KIND_COLOR.get(target.kind, ui.Colors.PRIMARY)
    icon = JOB_KIND_ICON.get(target.kind, ui.Icons.SCHEDULE)
    body: ui.Control = (
        ui.Container(
            height=360,
            content=ui.Column(
                spacing=ui.SPACE["2"],
                scroll=ui.ScrollMode.AUTO,
                controls=[_run_card(run) for run in runs],
            ),
        )
        if runs
        else ui.Container(
            height=220,
            alignment=ui.Alignment.CENTER,
            content=ui.empty_block(
                "暂无运行记录",
                hint="任务执行后会在这里留下成功 / 失败与输出摘要",
                icon=ui.Icons.HISTORY,
            ),
        )
    )
    return ui.AlertDialog(
        modal=True,
        title="运行记录",
        content=ui.Container(
            width=460,
            content=ui.Column(
                spacing=ui.SPACE["3"],
                tight=True,
                controls=[
                    ui.Row(
                        spacing=ui.SPACE["2"],
                        vertical_alignment=ui.CrossAxisAlignment.CENTER,
                        controls=[
                            ui.Container(
                                width=30,
                                height=30,
                                alignment=ui.Alignment.CENTER,
                                bgcolor=ui.Colors.with_opacity(0.10, accent),
                                border_radius=ui.RADIUS["sm"],
                                content=ui.Icon(
                                    icon, size=ui.ICON_SIZE["sm"], color=accent
                                ),
                            ),
                            ui.Column(
                                spacing=1,
                                controls=[
                                    ui.Text(
                                        target.name,
                                        size=ui.FONT_SIZE["body"],
                                        weight=ui.FontWeight.W_600,
                                        color=TEXT_PRIMARY,
                                        max_lines=1,
                                        overflow=ui.TextOverflow.ELLIPSIS,
                                    ),
                                    ui.Text(
                                        format_schedule(target),
                                        size=ui.FONT_SIZE["caption"],
                                        color=TEXT_SECONDARY,
                                    ),
                                ],
                                expand=True,
                            ),
                        ],
                    ),
                    ui.Container(height=1, bgcolor=ui.Colors.OUTLINE_VARIANT),
                    body,
                ],
            ),
        ),
        actions=[ui.Button("关闭", on_click=lambda _: on_close())],
    )


def _empty_state(background: BackgroundView, actions: BackgroundActions) -> ui.Control:
    """空态：真没有任务给新建入口；只是被筛掉则提示切换筛选。"""
    if background.total == 0:
        action: ui.Control | None = ui.Button(
            "新建任务",
            icon=ui.Icons.ADD,
            style_type=ui.StyleType.PRIMARY,
            on_click=lambda _: actions.open_form(),
        )
        return ui.Container(
            expand=True,
            alignment=ui.Alignment.CENTER,
            content=ui.empty_block(
                "暂无后台任务",
                hint="设置间隔提醒、定时脚本或周期刷新，让应用替你值守",
                icon=ui.Icons.CLOUD_QUEUE,
                action=action,
                height=None,
            ),
        )
    return ui.Container(
        expand=True,
        alignment=ui.Alignment.CENTER,
        content=ui.empty_block(
            "该类型下暂无任务",
            hint="切换上方筛选查看其它类型的后台任务",
            icon=ui.Icons.FILTER_ALT_OFF_OUTLINED,
            height=None,
        ),
    )


@ui.component
def BackgroundPage(
    *,
    background: BackgroundView,
    actions: BackgroundActions,
) -> ui.Control:
    """后台任务分区：页头 + 筛选 + 任务列表 + 三个对话框。"""
    form_registry: FormRegistry = ui.use_ref(dict).current

    # ---------------------------------------------------------------- 对话框
    def submit_form() -> None:
        actions.create(build_background_draft(form_registry))

    ui.use_dialog(
        ui.AlertDialog(
            modal=True,
            scrollable=True,
            title="新建后台任务",
            content=BackgroundTaskForm(
                form=form_registry,
                key="background-form-new",
            ),
            actions=[
                ui.Button("取消", on_click=lambda _: actions.close_form()),
                ui.Button(
                    "创建",
                    icon=ui.Icons.CHECK,
                    style_type=ui.StyleType.PRIMARY,
                    on_click=lambda _: submit_form(),
                ),
            ],
        )
        if background.form_open
        else None
    )

    ui.use_dialog(
        ui.AlertDialog(
            modal=True,
            title="删除后台任务",
            msg=(
                f"确定删除「{background.delete_target.name}」吗？"
                "调度会立即停止，运行记录一并删除，且不可撤销。"
                if background.delete_target is not None
                else "确定删除此后台任务吗？"
            ),
            style_type=ui.StyleType.ERROR,
            actions=[
                ui.Button("取消", on_click=lambda _: actions.cancel_delete()),
                ui.Button(
                    "删除",
                    icon=ui.Icons.DELETE_OUTLINE,
                    style_type=ui.StyleType.ERROR,
                    on_click=lambda _: actions.confirm_delete(),
                ),
            ],
        )
        if background.delete_id is not None
        else None
    )

    ui.use_dialog(
        HistoryDialog(
            background.history_target,
            background.history_runs,
            on_close=actions.close_history,
        )
        if background.history_target is not None
        else None
    )

    # ---------------------------------------------------------------- 页头
    meta: list[ui.Control] = [
        ui.Text(
            format_today(),
            size=ui.FONT_SIZE["small"],
            color=TEXT_SECONDARY,
        ),
        _dot(),
        ui.Text(
            f"共 {background.total} 项",
            size=ui.FONT_SIZE["small"],
            color=TEXT_SECONDARY,
        ),
        _dot(),
        ui.Text(
            f"运行中 {background.running}",
            size=ui.FONT_SIZE["small"],
            color=ui.Colors.PRIMARY if background.running else TEXT_SECONDARY,
            weight=ui.FontWeight.W_600 if background.running else ui.FontWeight.W_400,
        ),
        _dot(),
        ui.Text(
            f"已暂停 {background.paused}",
            size=ui.FONT_SIZE["small"],
            color=(
                ui.semantic_text("warning")
                if background.paused
                else TEXT_SECONDARY
            ),
            weight=ui.FontWeight.W_600 if background.paused else ui.FontWeight.W_400,
        ),
    ]

    if background.total == 0:
        detail = _empty_state(background, actions)
    elif not background.jobs:
        detail = _empty_state(background, actions)
    else:
        detail = ui.ListView(
            controls=[
                BackgroundJobRow(
                    view,
                    key=f"background-{view.job.id or 0}",
                    actions=actions,
                )
                for view in background.jobs
            ],
            expand=True,
            spacing=ui.SPACE["1"] + 2,
            padding=ui.Padding.symmetric(
                horizontal=ui.SPACE["6"], vertical=ui.SPACE["2"]
            ),
        )

    return ui.Container(
        content=ui.Column(
            controls=[
                ui.Container(
                    content=ui.Row(
                        controls=[
                            ui.Column(
                                controls=[
                                    ui.Text(
                                        "后台任务",
                                        size=ui.FONT_SIZE["headline"],
                                        weight=ui.FontWeight.W_700,
                                        color=TEXT_PRIMARY,
                                    ),
                                    ui.Row(
                                        controls=meta,
                                        spacing=ui.SPACE["2"],
                                        tight=True,
                                    ),
                                ],
                                spacing=ui.SPACE["1"],
                                alignment=ui.MainAxisAlignment.CENTER,
                            ),
                            ui.Container(expand=True),
                            ui.Button(
                                "新建任务",
                                icon=ui.Icons.ADD,
                                style_type=ui.StyleType.PRIMARY,
                                on_click=lambda _: actions.open_form(),
                            ),
                        ],
                        vertical_alignment=ui.CrossAxisAlignment.CENTER,
                        spacing=ui.SPACE["3"],
                    ),
                    padding=ui.Padding.symmetric(
                        horizontal=ui.SPACE["6"], vertical=ui.SPACE["5"] - 2
                    ),
                ),
                ui.Container(height=1, bgcolor=ui.Colors.OUTLINE_VARIANT),
                ui.Container(
                    content=ui.Row(
                        controls=[
                            SegmentedChoice(
                                _FILTER_ITEMS,
                                selected=background.filter,
                                on_change=actions.set_filter,
                            ),
                            ui.Container(expand=True),
                            _scheduler_badge(ready=background.scheduler_ready),
                        ],
                        spacing=ui.SPACE["3"],
                        vertical_alignment=ui.CrossAxisAlignment.CENTER,
                    ),
                    padding=ui.Padding.symmetric(
                        horizontal=ui.SPACE["6"], vertical=ui.SPACE["2"] + 2
                    ),
                ),
                ui.Container(height=1, bgcolor=ui.Colors.OUTLINE_VARIANT),
                detail,
            ],
            spacing=0,
            expand=True,
        ),
        bgcolor=ui.Colors.SURFACE,
        expand=True,
        padding=ui.Padding.only(top=ui.SPACE["2"]),
    )