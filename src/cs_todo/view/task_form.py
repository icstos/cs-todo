"""任务表单：新建 / 编辑对话框的内容区。

排版一律交给 cs-ui 的 :class:`~ui.layout.form_row.FormRow`：左边一列标签、右边控件，
标签右对齐并自动补冒号，控件吃掉剩余宽度 —— 五行字段的左边缘、右边缘各成一条线，
标签与控件纵向居中。字段自己不再带 ``label``，避免同一张表单里出现"标签在上"和
"标签在左"两种气质。

文本框用 cs-ui 的 ``TextField(dense=True)`` 而不是 ``Input``：后者的描边会贴着内容
收成一条细框，夹在分段控件中间时高矮对不上（一行 31、一行 32，肉眼就是一条台阶）；
``dense`` 的默认内边距正好和 ``SegmentedButton`` 同高。

表单值不放在 ``use_state`` 里逐字回写（那会让每次敲键都重渲染整棵控件树）：
三个文本框各自写进一份 :class:`TextBuffer`，选择项用两个 ``use_state`` 持有，渲染时
把这些数据对象登记到外层 ``form`` 字典。保存按钮在对话框操作区，点击时读 ``form``
拿到最新值 —— 唯一来源是数据对象，不是某个控件属性。

"编辑缓冲区"是视图的临时状态：只有提交时才整体交给视图模型，避免逐字触发业务层。
它不含判断规则，因此不违反"视图无业务逻辑"。
"""
from __future__ import annotations

from dataclasses import dataclass

import ui

from cs_todo.models.constants import CATEGORY_LABEL, PRIORITY_LABEL
from cs_todo.models.enums import Category, Priority
from cs_todo.models.task import Task
from cs_todo.view.design import CATEGORY_ICON
from cs_todo.view.segments import SegmentedChoice

__all__ = ["FORM_LABEL_WIDTH", "FORM_WIDTH", "FormRegistry", "TaskForm", "TextBuffer"]

#: 标签列宽：与 cs-ui ``FormRow`` 的默认值同值，五行叠起来左边缘才齐。
FORM_LABEL_WIDTH: int = 96

#: 表单宽度。控件一律铺满标签右侧，对话框宽度因此由这里定一次，
#: 不会随某个字段的文案长短忽胖忽瘦。
FORM_WIDTH: int = 460

#: 单行输入框的描边：与 cs-ui 输入类控件同一套（常规描边 / 聚焦主色）。
_FIELD_BORDER = ui.outline_input(
    ui.RADIUS["lg"],
    ui.Colors.OUTLINE_VARIANT,
    ui.Colors.PRIMARY,
)


@dataclass(slots=True)
class TextBuffer:
    """文本框的临时缓冲：每次按键写这里，保存时读一次 ``value``。

    刻意不走 ``use_state``（逐字回写会重渲染整棵控件树），也不依赖控件自身的
    ``value``（渲染期重建时容易把光标顶回行首）。
    """

    value: str = ""


type FormRegistry = dict[str, object]


def _text_field(buffer: TextBuffer, hint: str, *, multiline: bool = False) -> ui.TextField:
    """一列文本输入：标签交给外层 FormRow，控件本身不带 label、也不锁宽度。"""
    return ui.TextField(
        value=buffer.value,
        hint_text=hint,
        multiline=multiline,
        min_lines=3 if multiline else None,
        dense=True,
        filled=False,
        text_size=ui.FONT_SIZE["body"],
        border=_FIELD_BORDER,
        hover_color=ui.state_layer("hover", role=ui.Colors.PRIMARY),
        cursor_color=ui.Colors.PRIMARY,
        selection_color=ui.Colors.with_opacity(0.24, ui.Colors.PRIMARY),
        on_change=lambda event: setattr(buffer, "value", event.data or ""),
    )


def _row(label: str, control: ui.Control, *, required: bool = False) -> ui.Control:
    """一行字段：左标签、右控件，纵向居中。写法只有这一处，五行共用。"""
    return ui.FormRow(
        label=label,
        label_width=FORM_LABEL_WIDTH,
        required=required,
        control=control,
        label_align=ui.CrossAxisAlignment.CENTER,
    )


@ui.component
def TaskForm(task: Task | None, form: FormRegistry) -> ui.Control:
    """任务表单。调用方用 ``key`` 区分新建 / 编辑，从而重置内部输入状态。"""
    title = ui.use_ref(lambda: TextBuffer(task.title if task else "")).current
    labels = ui.use_ref(lambda: TextBuffer(task.labels if task else "")).current
    note = ui.use_ref(lambda: TextBuffer(task.note if task else "")).current

    priority, set_priority = ui.use_state(
        task.priority if task else Priority.MEDIUM.value
    )
    category, set_category = ui.use_state(
        task.category if task else Category.WORK.value
    )

    # 每次渲染同步一次引用；事件回调里读 form 拿到的就是最新的数据对象。
    form.update(
        title=title,
        labels=labels,
        note=note,
        priority=priority,
        category=category,
    )

    return ui.Column(
        width=FORM_WIDTH,
        spacing=ui.SPACE["3"],
        tight=True,
        controls=[
            _row(
                "任务标题",
                _text_field(title, "例如：完成季度汇报草稿"),
                required=True,
            ),
            _row(
                "优先级",
                SegmentedChoice(
                    tuple(
                        (value, PRIORITY_LABEL[value], None)
                        for value in (
                            Priority.HIGH.value,
                            Priority.MEDIUM.value,
                            Priority.LOW.value,
                        )
                    ),
                    selected=priority,
                    on_change=set_priority,
                ),
            ),
            _row(
                "分类",
                SegmentedChoice(
                    tuple(
                        (value, CATEGORY_LABEL[value], CATEGORY_ICON[value])
                        for value in (
                            Category.WORK.value,
                            Category.STUDY.value,
                            Category.LIFE.value,
                        )
                    ),
                    selected=category,
                    on_change=set_category,
                ),
            ),
            _row("标签", _text_field(labels, "可选，用逗号分隔，例如：紧急, 客户, 本周")),
            _row(
                "备注",
                _text_field(
                    note, "可选，补充上下文、链接或验收标准…", multiline=True
                ),
            ),
        ],
    )