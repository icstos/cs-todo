"""应用外壳：把展示状态翻译成布局，把事件分发给视图模型。

本模块不保存业务状态、不做业务判断：``state = vm.view`` 是唯一输入，所有点击 /
输入 / 快捷键都只调用视图模型的方法。对话框用 ``use_dialog`` 按状态挂载；空态区分
"被筛掉"与"真的没有"，只有后者给新建入口。

今日任务有两种呈现方式，共用同一份筛选结果：**列表**（可拖拽排序）与**四象限看板**
（按重要 × 紧急分格）。切换只动 ``state.view_mode``，两种视图都在同一次渲染里由
状态决定，不做命令式的显隐切换。

三个分区各有一页：今日任务（清单）、日历（按天）、后台任务（定时调度中心）。
日历页与后台任务页各自带对话框，外壳只负责把状态与回调递过去。
"""
from __future__ import annotations

from collections.abc import Callable

import ui

from cs_todo.models.enums import Category, Section, ViewMode
from cs_todo.models.quadrant import Level, Quadrant
from cs_todo.models.state import TaskDraft, ViewState
from cs_todo.view.design import (
    QUADRANT_COLOR,
    TEXT_MUTED,
    TEXT_PRIMARY,
    TEXT_SECONDARY,
)
from cs_todo.view.calendar import CalendarActions, CalendarPage
from cs_todo.view.filter_bar import FilterBar
from cs_todo.view.formatting import format_today
from cs_todo.view.background import BackgroundActions, BackgroundPage
from cs_todo.view.hooks import (
    use_background_alerts,
    use_notices,
    use_shortcuts,
    use_vm,
    use_window_lifecycle,
)
from cs_todo.view.progress import CompletionRing
from cs_todo.view.dragdrop import DRAG_GROUP, DropIntent, dragged_task_id
from cs_todo.view.quadrants import QuadrantBoard
from cs_todo.view.search_bar import SearchBar
from cs_todo.view.segments import SegmentedChoice
from cs_todo.view.sidebar import Sidebar
from cs_todo.view.task_form import DueBuffer, FormRegistry, TaskForm
from cs_todo.view.task_item import TaskRowItem
from cs_todo.viewmodel.ports import TodoViewModel

__all__ = ["App", "view_switch"]

#: 视图切换的两个选项：顺序即"默认在前"的直觉顺序（列表 → 四象限）。
_VIEW_MODES: tuple[tuple[str, str, ui.IconData], ...] = (
    (ViewMode.LIST.value, "列表", ui.Icons.VIEW_LIST),
    (ViewMode.QUADRANT.value, "四象限", ui.Icons.GRID_3X3),
)


def view_switch(mode: ViewMode, on_change: Callable[[ViewMode], None]) -> ui.Control:
    """列表 / 四象限的分段切换：两个图标 + 短文案，放在搜索框右侧。"""
    return SegmentedChoice(
        _VIEW_MODES,
        selected=mode.value,
        on_change=lambda value: on_change(ViewMode(value)),
    )


def _empty_state(state: ViewState, on_add: Callable[[], None]) -> ui.Control:
    """空态：区分"被筛掉"与"真的没有"，只有后者给新建入口。"""
    query = state.search_query.strip()
    if query:
        text = "未找到匹配任务"
        hint = f"没有包含「{query}」的任务，试试其他关键词"
        icon = ui.Icons.SEARCH_OFF
        icon_color = None
        action = None
    elif state.focus_mode:
        text = "暂无重要且紧急的任务"
        hint = "保持专注，继续推进！"
        icon = ui.Icons.CENTER_FOCUS_STRONG
        icon_color = QUADRANT_COLOR[Quadrant.DO_NOW.value]
        action = None
    else:
        text = "暂无任务"
        hint = "新建第一条任务，或按 Ctrl+N 快速记录"
        icon = ui.Icons.INBOX_OUTLINED
        icon_color = None
        action = ui.Button(
            "新建任务",
            icon=ui.Icons.ADD,
            style_type=ui.StyleType.PRIMARY,
            on_click=lambda _: on_add(),
        )

    return ui.Container(
        expand=True,
        alignment=ui.Alignment.CENTER,
        content=ui.empty_block(
            text,
            hint=hint,
            icon=icon,
            icon_color=icon_color,
            action=action,
            height=None,
        ),
    )


@ui.component
def App(*, vm: TodoViewModel) -> ui.Control:
    """根组件：``UI = f(vm.view)``。"""
    page = ui.context.page
    _revision, set_revision = ui.use_state(vm.revision)
    use_vm(vm, set_revision)
    use_notices(page, vm)
    use_shortcuts(page, vm)
    focus = use_window_lifecycle(page, vm)
    use_background_alerts(page, vm, focus)

    state = vm.view
    form_registry: FormRegistry = ui.use_ref(dict).current

    def save_from_form() -> None:
        """保存按钮在对话框操作区，值从表单登记的数据对象读取。"""
        def read_text(key: str) -> str:
            field = form_registry.get(key)
            return str(getattr(field, "value", "") or "").strip()

        def read_due(key: str) -> DueBuffer:
            """截止时间：日期 + 可选时刻（``None`` = 全天）。没选或点清除后两项都是 ``None``。"""
            buffer = form_registry.get(key)
            return buffer if isinstance(buffer, DueBuffer) else DueBuffer()

        due = read_due("due")
        vm.save_form(
            TaskDraft(
                title=read_text("title"),
                importance=str(form_registry.get("importance", Level.HIGH.value)),
                urgency=str(form_registry.get("urgency", Level.LOW.value)),
                category=str(form_registry.get("category", Category.WORK.value)),
                note=read_text("note"),
                labels=read_text("labels"),
                due_date=due.value,
                due_time=due.time,
            )
        )

    def add_child(task_id: int) -> None:
        """在某条任务下面新建子任务：表单会带出父任务与它的象限。"""
        vm.open_add(parent_id=task_id)

    def handle_drop(task_id: int, intent: DropIntent, target_id: int) -> None:
        """列表里落在一行上：上沿是排序，其余是收成子任务。"""
        target = next(
            (row.task for row in state.rows if row.task.id == target_id), None
        )
        if target is None:
            return
        if intent is DropIntent.NEST:
            vm.place_task(task_id, parent_id=target_id)
        else:
            vm.place_task(task_id, parent_id=target.parent_id, before_id=target_id)

    def handle_drop_at_end(event: ui.DragTargetEvent) -> None:
        """落在列表下方空白处：放下它 —— 独立任务，排到最后。"""
        task_id = dragged_task_id(event)
        if task_id is not None:
            vm.place_task(task_id)

    # ---------------------------------------------------------------- 对话框
    # use_dialog 必须在每次渲染都调用；用 None 表达"当前不展示"。
    ui.use_dialog(
        ui.AlertDialog(
            modal=True,
            # 矮窗口（最小 560 高）里表单比可视区高：让内容自己滚，标题与操作区留在原位。
            scrollable=True,
            title=(
                (
                    "新建子任务"
                    if state.form_parent is not None
                    else "新建任务"
                )
                if state.editing_id is None
                else "编辑子任务"
                if state.form_parent is not None
                else "编辑任务"
            ),
            content=TaskForm(
                task=state.editing_task,
                form=form_registry,
                seed=state.form_seed.quadrant,
                parent=state.form_parent,
                key=f"task-form-{state.editing_id or 'new'}",
            ),
            actions=[
                ui.Button("取消", on_click=lambda _: vm.close_form()),
                ui.Button(
                    "保存",
                    icon=ui.Icons.CHECK,
                    style_type=ui.StyleType.PRIMARY,
                    on_click=lambda _: save_from_form(),
                ),
            ],
        )
        if state.form_open
        else None
    )

    ui.use_dialog(
        ui.AlertDialog(
            modal=True,
            title="删除任务",
            msg=(
                f"确定删除「{state.delete_target.title}」"
                + (
                    f"及其 {state.delete_subtasks} 条子任务吗？子任务会一起删除，"
                    "且不可撤销。"
                    if state.delete_subtasks
                    else "吗？此操作不可撤销。"
                )
                if state.delete_target
                else "确定删除此任务吗？"
            ),
            style_type=ui.StyleType.ERROR,
            actions=[
                ui.Button("取消", on_click=lambda _: vm.cancel_delete()),
                ui.Button(
                    "删除",
                    icon=ui.Icons.DELETE_OUTLINE,
                    style_type=ui.StyleType.ERROR,
                    on_click=lambda _: vm.confirm_delete(),
                ),
            ],
        )
        if state.delete_id is not None
        else None
    )

    # ---------------------------------------------------------------- 列表 / 看板
    def task_list() -> ui.Control:
        return ui.Container(
            expand=True,
            content=ui.DragTarget(
                # 行之外的空白：拖到那里就是"放下它，成为独立任务并排到最后"
                group=DRAG_GROUP,
                on_accept=handle_drop_at_end,
                content=ui.ListView(
                    controls=[
                        TaskRowItem(
                            row=row,
                            on_toggle=vm.toggle_task,
                            on_edit=vm.open_edit,
                            on_delete=vm.request_delete,
                            on_add_child=add_child,
                            on_promote=lambda task_id: vm.place_task(task_id),
                            on_drop=handle_drop,
                        )
                        for row in state.rows
                    ],
                    expand=True,
                    spacing=ui.SPACE["1"] + 2,
                    padding=ui.Padding.symmetric(
                        horizontal=ui.SPACE["6"], vertical=ui.SPACE["2"]
                    ),
                ),
            ),
        )

    def quadrant_board() -> ui.Control:
        return ui.Container(
            content=QuadrantBoard(
                state.quadrants,
                on_toggle=vm.toggle_task,
                on_edit=vm.open_edit,
                on_add=vm.open_add,
                on_add_child=add_child,
                on_place=vm.place_task,
            ),
            expand=True,
            padding=ui.Padding.symmetric(
                horizontal=ui.SPACE["6"], vertical=ui.SPACE["3"]
            ),
        )

    if not state.visible_tasks:
        # 一条都没有时，看板四格全空只是噪声 —— 统一回到一句说明。
        detail = _empty_state(state, vm.open_add)
    elif state.view_mode is ViewMode.QUADRANT:
        detail = quadrant_board()
    else:
        detail = task_list()

    meta: list[ui.Control] = [
        ui.Text(format_today(), size=ui.FONT_SIZE["small"], color=TEXT_SECONDARY),
        ui.Text("·", size=ui.FONT_SIZE["small"], color=ui.Colors.OUTLINE_VARIANT),
        ui.Text(
            f"{state.completed}/{state.total} 已完成",
            size=ui.FONT_SIZE["small"],
            color=TEXT_SECONDARY,
        ),
        ui.Text("·", size=ui.FONT_SIZE["small"], color=ui.Colors.OUTLINE_VARIANT),
        ui.Text(
            "专注模式" if state.focus_mode else "全部任务",
            size=ui.FONT_SIZE["small"],
            color=QUADRANT_COLOR[Quadrant.DO_NOW.value]
            if state.focus_mode
            else TEXT_SECONDARY,
            weight=ui.FontWeight.W_600 if state.focus_mode else ui.FontWeight.W_400,
        ),
    ]
    meta.extend(
        [
            ui.Text("·", size=ui.FONT_SIZE["small"], color=ui.Colors.OUTLINE_VARIANT),
            ui.Text(
                "拖动任务：上沿排序，身上收为子任务",
                size=ui.FONT_SIZE["small"],
                color=TEXT_SECONDARY,
            ),
        ]
    )
    if state.search_query.strip():
        meta.extend(
            [
                ui.Text("·", size=ui.FONT_SIZE["small"], color=ui.Colors.OUTLINE_VARIANT),
                ui.Text(
                    f"搜索 {len(state.visible_tasks)} 条",
                    size=ui.FONT_SIZE["small"],
                    color=ui.Colors.PRIMARY,
                    weight=ui.FontWeight.W_500,
                ),
            ]
        )

    # ---------------------------------------------------------------- 页面
    today_page: ui.Control = ui.Container(
        content=ui.Column(
            controls=[
                ui.Container(
                    content=ui.Row(
                        controls=[
                            ui.Column(
                                controls=[
                                    ui.Text(
                                        "今日任务",
                                        size=ui.FONT_SIZE["headline"],
                                        weight=ui.FontWeight.W_700,
                                        color=TEXT_PRIMARY,
                                    ),
                                    ui.Row(controls=meta, spacing=ui.SPACE["2"], tight=True),
                                ],
                                spacing=ui.SPACE["1"],
                                alignment=ui.MainAxisAlignment.CENTER,
                            ),
                            ui.Container(expand=True),
                            CompletionRing(
                                state.completed,
                                total=state.total,
                                tooltip=f"已完成 {state.completed} / {state.total} 项",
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
                            # 搜索框吃掉剩余宽度：窗口变窄时先挤搜索框，切换器不被压。
                            ui.Container(
                                content=SearchBar(
                                    value=state.search_query,
                                    on_change=vm.set_search_query,
                                    focus_key=state.search_focus_key,
                                ),
                                expand=True,
                            ),
                            view_switch(state.view_mode, vm.set_view_mode),
                            ui.Button(
                                "新建任务",
                                icon=ui.Icons.ADD,
                                tooltip="Ctrl+N",
                                style_type=ui.StyleType.PRIMARY,
                                on_click=lambda _: vm.open_add(),
                            ),
                        ],
                        spacing=ui.SPACE["3"],
                        vertical_alignment=ui.CrossAxisAlignment.CENTER,
                    ),
                    padding=ui.Padding.symmetric(
                        horizontal=ui.SPACE["6"], vertical=ui.SPACE["2"] + 2
                    ),
                ),
                ui.Container(
                    content=FilterBar(
                        category=state.category,
                        status=state.status,
                        focus_mode=state.focus_mode,
                        on_category=vm.set_category,
                        on_status=vm.set_status,
                        on_focus=vm.toggle_focus,
                    ),
                    padding=ui.Padding.symmetric(
                        horizontal=ui.SPACE["6"], vertical=ui.SPACE["2"]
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

    if state.section is Section.TODAY:
        content: ui.Control = today_page
    elif state.section is Section.CALENDAR:
        content = CalendarPage(
            calendar=state.calendar,
            detail=state.detail,
            actions=CalendarActions(
                shift=vm.shift_period,
                set_mode=vm.set_calendar_mode,
                go_today=vm.go_today,
                open_day=vm.open_day,
                close_day=vm.close_day,
                focus_month=vm.focus_month,
                open_task=vm.open_detail,
                close_detail=vm.close_detail,
                edit=vm.open_edit,
                toggle=vm.toggle_task,
            ),
        )
    else:
        content = BackgroundPage(
            background=state.background,
            actions=BackgroundActions(
                set_filter=vm.set_background_filter,
                open_form=vm.open_background_form,
                close_form=vm.close_background_form,
                create=vm.create_background_task,
                toggle_pause=vm.toggle_background_pause,
                run_now=vm.run_background_now,
                request_delete=vm.request_background_delete,
                cancel_delete=vm.cancel_background_delete,
                confirm_delete=vm.confirm_background_delete,
                open_history=vm.open_background_history,
                close_history=vm.close_background_history,
            ),
        )
    return ui.Row(
        expand=True,
        spacing=0,
        # 拉伸到全高，侧栏内的 Container(expand=True) 才能顶住底部留白。
        vertical_alignment=ui.CrossAxisAlignment.STRETCH,
        controls=[
            Sidebar(section=state.section, on_select=vm.select_section),
            ui.Container(content=content, expand=True),
        ],
    )