"""可拖放的任务行：列表与四象限共用同一套手势与反馈。

一条任务行是**两条投放带**的宿主（一条盖上沿、一条盖行身），而拖拽源只有行首那块
**左侧区域** —— 手柄图标只是它的招牌，真正能抓的是从行的左边缘起、一起算上行首
留白的一整条竖带（含图标后的一点余量）。整行可拖会抢走行内图标的点击（实测：点
删除按钮变成了"开始拖拽"），只认图标那 20×20 的小块又太难点：手指常常落在留白上，
拖不起来。

=============  ==================================  ==========================
落在哪条带      行上看到的提示                      松手后
=============  ==================================  ==========================
上沿那条带      顶部一条 2px 的插入线                排到这一条前面（同级）
行身那条带      整行换上"收进来"的底色                成为它的子任务
=============  ==================================  ==========================

**为什么用两条带而不是按指针坐标算**：Flet 的拖放事件里 ``local_position`` 给的
坐标并不是相对落点控件的（实测落在一行中间也可能读到个位数），拿它分带会让
"看到什么"和"落下什么"对不上。改成让每个区域自己当落点，命中哪条就是哪条 ——
判断只剩"谁接住了"，没有算术。

只有**顶级**任务能接子任务（``can_host``）：子任务行与小腹行上的行身带都退化成
"排到它前面"，界面不承诺做不到的事。至于"它自己下面还有子任务，不能再被别人
收进去"这类跨行判断，交给视图模型（:mod:`cs_todo.models.hierarchy` 只有一份规则）。

两处刻意的做法：

* **插入线常占位、悬停才上色** —— 上色不改尺寸，悬停时行不会抖一下；
* **状态挂在最小的组件上** —— 划过一行只重绘这一行，整个列表不重建；
* **被拖走时留一个等高空位** —— 列表不塌，落点也不会因为"行没了"整体上移。

抓手只是"入口"，不是按钮：空点一下那块（没有拖动）不再冒泡成"点这一行"，
否则看板里想抓行首，手一抖就成了打开编辑框。
"""
from __future__ import annotations

from collections.abc import Callable
from enum import StrEnum
from typing import Any, Protocol

import ui

from cs_todo.models.quadrant import Quadrant
from cs_todo.models.task import Task
from cs_todo.view.design import TEXT_PRIMARY, quadrant_tint

__all__ = [
    "DRAG_GROUP",
    "DRAG_ZONE_WIDTH",
    "HANDLE_BOX",
    "DropIntent",
    "DragRow",
    "PlaceHandler",
    "dragged_task_id",
    "task_ghost",
]

#: 拖放分组名：所有任务行共用它，彼此才认得（不同组的拖放互不接受）。
DRAG_GROUP = "cs-todo-tasks"

#: 插入线的厚度：始终占位，只在悬停时上色。
LINE = 2

#: 行上沿这么高的一条带算"排到它前面"；它只占行的上边缘，不额外撑高一行。
INSERT_BAND = 12

#: 手柄图标的占位方块：行内留给它的位置，与原来的 20×20 触控框同宽。
HANDLE_BOX = 20

#: 拖拽区宽度（列表行）：行首留白 + 手柄 + 半格余量，正好在"完成圆点"的触控区
#: 之前收住 —— 拖拽区再往右伸就会把勾选的点击一起吃掉。子任务按缩进再加宽。
DRAG_ZONE_WIDTH = ui.SPACE["3"] + HANDLE_BOX + ui.SPACE["2"] + 2

#: 拖拽时跟着指针走的标题条宽度。
GHOST_WIDTH = 250


type DropHandler = Callable[[int, "DropIntent", int], None]


class PlaceHandler(Protocol):
    """落位回调：与 :meth:`cs_todo.viewmodel.ports.TodoViewModel.place_task` 同签名。

    视图只负责把"拖到了哪"翻译成这三个参数，怎么落、能不能落由视图模型说了算。
    """

    def __call__(
        self,
        task_id: int,
        *,
        quadrant: Quadrant | None = None,
        parent_id: int | None = None,
        before_id: int | None = None,
    ) -> None: ...


class DropIntent(StrEnum):
    """落点意图：排在它前面，或者收成它的子任务。"""

    INSERT = "insert"
    NEST = "nest"


def dragged_task_id(event: Any) -> int | None:
    """从拖放事件里取出被拖任务的 id；取不到返回 ``None``（当作没拖）。"""
    raw = getattr(getattr(event, "src", None), "data", None)
    try:
        return int(str(raw))
    except (TypeError, ValueError):
        return None


@ui.component
def DragRow(
    *,
    task_id: int,
    color: str,
    ghost: ui.Control,
    handle: str,
    handle_size: int,
    zone_width: int,
    render: Callable[[ui.Control, bool], ui.Control],
    can_host: bool,
    on_drop: DropHandler,
    on_tap: Callable[[], None] | None = None,
) -> ui.Control:
    """把一行做成"可拖、可接、会说话"的落点。

    Args:
        task_id: 这一行是谁 —— 拖出去时作为载荷，落进来时作为目标。
        color: 插入带与高亮用的颜色（列表取主色，看板取象限色）。
        ghost: 跟着指针走的标题条。
        handle: 手柄的图标 —— 它是拖拽区的招牌，真正能抓的是整条左侧竖带。
        handle_size: 手柄图标的字号。
        zone_width: 拖拽区宽度，从行的左边缘量起（子任务把缩进算进去）。
        render: 行内容；参数是 (手柄占位, 是否"收进来"状态)，行自己决定手柄摆哪、怎么高亮。
        can_host: 这一行能不能接子任务（只要不是子任务就行）。
        on_drop: 松手时回调 ``(被拖 id, 意图, 目标 id)``。
        on_tap: 点在上沿那条带上时也当作点这一行（交给调用方，通常是打开编辑）。
    """
    insert_over, set_insert_over = ui.use_state(False)
    nest_over, set_nest_over = ui.use_state(False)

    def drop(dragged: int | None, intent: DropIntent) -> None:
        set_insert_over(False)
        set_nest_over(False)
        if dragged is not None and dragged != task_id:
            on_drop(dragged, intent, task_id)

    def strip_accept(event: ui.DragTargetEvent) -> None:
        drop(dragged_task_id(event), DropIntent.INSERT)

    def body_accept(event: ui.DragTargetEvent) -> None:
        drop(
            dragged_task_id(event),
            DropIntent.NEST if can_host else DropIntent.INSERT,
        )

    def strip_enter(event: ui.DragWillAcceptEvent) -> bool:
        set_insert_over(True)
        return True

    def body_enter(event: ui.DragWillAcceptEvent) -> bool:
        set_nest_over(True)
        return True

    # 插入带既可能由上沿那条带点亮，也可能由"不能收子任务的行身"点亮 —— 两种都是
    # "排到它前面"，所以线只有一处。
    line_on = insert_over or (nest_over and not can_host)

    # 行内只放一枚看得见的手柄图标，它自己不接手势 —— 拖拽区是盖在左侧整条上的
    # 那层透明区域（见下面的 zone）。原来用 IconButton 时命中区只有 20×20，
    # 手指落在它旁边的行首留白上就拖不动。
    mark = ui.Container(
        width=HANDLE_BOX,
        height=HANDLE_BOX,
        alignment=ui.Alignment.CENTER,
        content=ui.Icon(
            handle, size=handle_size, color=ui.Colors.ON_SURFACE_VARIANT
        ),
    )

    # 拖拽区：一块透明但**可命中**的左侧竖带，从行的左边缘铺到 zone_width，上下一路
    # 撑满整行。外面再套一层 DragTarget，是因为这层盖住了行身那条投放带 —— 落在这块
    # 上仍按"行身"算，不会变成死区。
    zone = ui.DragTarget(
        group=DRAG_GROUP,
        data=str(task_id),
        on_will_accept=body_enter,
        on_leave=lambda event: set_nest_over(False),
        on_accept=body_accept,
        content=ui.Draggable(
            group=DRAG_GROUP,
            data=str(task_id),
            # 拖走时这一条透明区域留在原地（本来就看不见），行不会因此而变样
            content_when_dragging=ui.Container(
                width=zone_width, bgcolor=ui.Colors.TRANSPARENT
            ),
            content_feedback=ghost,
            # 光秃秃的 Container 不接指针（也拖不动）；带着鼠标指针的 GestureDetector
            # 会给这块区域挂一层实心的 MouseRegion，透明也照样能命中 —— 整条左侧竖带
            # 因此都能抓，不再只有图标那 20×20。
            content=ui.GestureDetector(
                mouse_cursor=ui.MouseCursor.CLICK,
                # 空点一下这块（没拖动）不该被当成"点这一行"：抓手不是按钮，
                # 列表双击、看板单击都该落在行身上，而不是行首。
                on_tap=lambda _: None,
                content=ui.Container(
                    width=zone_width,
                    tooltip="拖我：排顺序、收成子任务、拖到空白处变独立任务",
                ),
            ),
        ),
    )

    strip = ui.Container(
        top=0,
        left=0,
        right=0,
        height=INSERT_BAND,
        on_click=(lambda _: on_tap()) if on_tap is not None else None,
        content=ui.DragTarget(
            group=DRAG_GROUP,
            data=f"before:{task_id}",
            on_will_accept=strip_enter,
            on_leave=lambda event: set_insert_over(False),
            on_accept=strip_accept,
            content=ui.Container(
                # 淡色带说明"插在这里"，贴着行的上边缘那条实线才是落点
                alignment=ui.Alignment.BOTTOM_CENTER,
                bgcolor=(
                    ui.Colors.with_opacity(0.12, color) if line_on else None
                ),
                content=ui.Container(
                    height=LINE,
                    border_radius=ui.RADIUS["full"],
                    bgcolor=color if line_on else None,
                ),
            ),
        ),
    )

    return ui.Stack(
        controls=[
            ui.DragTarget(
                group=DRAG_GROUP,
                data=str(task_id),
                on_will_accept=body_enter,
                on_leave=lambda event: set_nest_over(False),
                on_accept=body_accept,
                content=render(mark, nest_over and can_host),
            ),
            strip,
            # 拖拽区放最上层：它盖到哪，悬停就显示哪一层的意思（不会出现
            # "看到输入线、却收成子任务"这种错位）。top+bottom 同时给，
            # 高度就跟着行自己长 —— 行带备注变高时，拖拽区也不会只剩一条。
            ui.Container(left=0, top=0, bottom=0, width=zone_width, content=zone),
        ],
        # 上沿那条带只盖住行的上边缘，不改变行的高度
        fit=ui.StackFit.LOOSE,
    )


def task_ghost(task: Task, color: str) -> ui.Control:
    """拖拽时跟着指针的标题条：一眼认出拖的是哪一条、从哪一格来。"""
    return ui.Container(
        width=GHOST_WIDTH,
        padding=ui.Padding.symmetric(horizontal=10, vertical=8),
        bgcolor=ui.Colors.SURFACE_CONTAINER_HIGH,
        border=ui.Border.all(1, quadrant_tint(task.quadrant.value, 0.45)),
        border_radius=ui.RADIUS["md"],
        shadow=ui.elevation(2),
        content=ui.Row(
            controls=[
                ui.Container(
                    width=3,
                    height=16,
                    border_radius=ui.RADIUS["full"],
                    bgcolor=color,
                ),
                ui.Container(
                    expand=True,
                    content=ui.Text(
                        task.title,
                        size=ui.FONT_SIZE["body"],
                        color=TEXT_PRIMARY,
                        max_lines=1,
                        overflow=ui.TextOverflow.ELLIPSIS,
                    ),
                ),
            ],
            spacing=ui.SPACE["2"],
            vertical_alignment=ui.CrossAxisAlignment.CENTER,
        ),
    )