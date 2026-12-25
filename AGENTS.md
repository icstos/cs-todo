# AGENTS.md — cs-todo 项目导航

面向开发者与 AI Agent 的项目索引：先看这里，能少翻一半代码。改任何东西前先确认
下面的「红线」；改完按「标准验证」逐条跑过，结论以脚本输出为准，不靠推断。

## 1. 项目定位

- **是什么**：本地桌面待办应用。三个分区：今日任务（列表 ⇄ 四象限）、日历（月 / 周 / 年，
  含农历）、后台任务（间隔通知 / 单次提醒 / 定时脚本 / 周期刷新）。
- **技术栈**：Python ≥ 3.12；**cs-ui 1.2.0**（`import ui`，自带 flet 1.2.x）；SQLModel + SQLite；
  APScheduler `AsyncIOScheduler`；`flet-notifications`。
- **架构**：五层 MVVM，只允许单向依赖：

  ```
  view ──▶ viewmodel ──▶ service ──▶ infra
     ╲          │            │          │
      ╲         ▼            ▼          ▼
       ╲────────────── models ─────────┘
  ```

  高层只认识下一层的端口（`infra.ports` / `service.ports` / `viewmodel.ports`）；
  组合根只有 `src/cs_todo/bootstrap.py`。视图只读 `vm.view`，不保存第二份真相。

## 2. 红线（不可回退）

- **分层**：`models / infra / service / viewmodel` 不得出现任何 UI 依赖；`view` 只
  `import ui`，不直接 `import flet`；禁止动态 import；所有函数（含嵌套）带完整类型注解。
  由 `scripts/check_architecture.py` 守卫。
- **数据模型**：不存一维优先级，只存 `importance` / `urgency`，象限是派生值；
  `due_date` 是本地纯日期，`due_time` 是本地墙钟时刻（分钟精度，`NULL` = 全天）；
  `completed_at` 只在真正完成那一刻写一次；子任务只有一层（`parent_id`，删父级同事务
  级联删子任务，勾父级级联完成未完成子任务，父级换象限子任务跟随）。
- **文案唯一出口**：界面与搜索共用 `models/constants.py`；日期 / 时刻展示规则在
  `view/formatting.py`；截止规则在 `models/due.py`；日历落位在 `models/agenda.py`；
  农历在 `models/lunar.py`。视图只负责画，不在组件里重算规则。
- **样式唯一出口**：颜色 / 图标 / 窗口尺寸在 `view/design.py`（唯一裸色值是品牌色
  `BRAND_PRIMARY`），间距 / 圆角 / 字号直接读 `ui.SPACE` / `ui.RADIUS` / `ui.FONT_SIZE`；
  字体只由 cs-ui 主题下发，不在项目里注册字体或写裸字体名。
- **表单排版**：新建 / 编辑对话框每行一律 `ui.FormRow`（`view/task_form.py::_row`，
  标签列 `FORM_LABEL_WIDTH=96`、表单宽 `FORM_WIDTH=460`）；不混用「标签在上」。
- **最小窗口 820×560**：对话框带 `scrollable=True`；日历格子行数、年视图格子高度
  来自 `on_size_change` 实测，不按窗口尺寸估算。
- **拖放**：只有任务行左侧竖带是拖拽源（`view/dragdrop.py::DragRow`），整行只做落点；
  落点上沿 = 排序、行身 = 收为子任务、空白 = 独立落到该区/格末尾。

## 3. cs-ui 1.2.0 / flet 1.2.0 适配口径

由 `scripts/test_ui_contract.py` 守住（版本、公共 API 存在性、弃用写法、新语义）：

- `SegmentedButton.selected` 是 `set[str]`；项目统一走 `view/segments.py::SegmentedChoice`，
  回调读 `event.data`（列表），拿不到再读选中集合。
- 悬停载荷（`on_hover` 的 `e.data`）可能是 `bool` 或 `"true"` 字符串，统一用
  `ui.core.events.truthy(...)`，不要各处手写 `str(...).lower() == "true"`。
- 键盘事件 `event.key` 是 `ft.KeyboardKey` 枚举，经 `view/hooks.py::shortcut_of` 转成
  `str` 后再交给视图模型（`Shortcut.key` 的契约始终是字符串）。
- 输入框描边只写 `border={...OutlineInputBorder...}` 状态字典；**不得**再用
  `TextField` 的 `border_radius` / `border_color` / `border_width` / `focused_border_*`
  或 `ui.InputBorder.OUTLINE`（flet 1.2 已弃用、1.3 删除）。
- 不使用 `dropdownm2` / `DropdownM2` / `DataTable2` 等旧入口。
- `ui.SelectBox` 在 1.2 由原生 `Dropdown` 自己画展开箭头：两位数下拉宽度不得小于 80
  （现 `view/due_picker.py::TIME_BOX_WIDTH = 84`），否则「12」会被裁成一个「1」。
- 日期选择器对话框宽度 `view/task_form.py::CALENDAR_WIDTH = 420`：月历与时刻条同列，
  要放得下「图标 + 时间 + 两个时刻下拉 + 定时/全天分段」，后台任务的时间选择器复用同值。
- 用 `ui.use_dialog` 按状态挂载对话框；不要命令式 `page.add()` 拼结构；状态绑定的控件
  改状态触发重渲染，不直接调控件方法。

## 4. 场景 → 文件地图

| 要改什么 | 先看哪里 |
|---|---|
| 入口 / 窗口 / 主题 | `main.py`、`bootstrap.py`、`view/design.py` |
| 数据模型与迁移 | `models/task.py`、`infra/sqlite.py`（老库补列、priority 换算）、`service/task_service.py` |
| 任务表单 / 截止时间 | `view/task_form.py`、`view/due_picker.py`、`models/due.py`、`view/formatting.py` |
| 列表 / 四象限 | `view/app.py`、`view/task_item.py`、`view/quadrants.py`、`view/filter_bar.py` |
| 拖放 / 子任务 | `view/dragdrop.py`、`viewmodel/todo_vm.py::place_task`、`models/hierarchy.py` |
| 日历 / 农历 | `view/calendar.py`、`models/agenda.py`、`models/lunar.py` |
| 后台任务 | `view/background.py`、`view/background_form.py`、`service/background_service.py`、`infra/scheduler_gateway.py` |
| 通知 / 快捷键 / 窗口 | `view/hooks.py`、`view/feedback.py`、`view/desktop_notify.py` |
| 文档 | `README.md`（英）、`README_CN.md`（中）成对维护；改动功能 / 字段 / 迁移时同步更新 |

## 5. 标准验证（工作目录 = 项目根，用 `py -3.12`）

```bash
py -3.12 scripts/check_architecture.py   # 分层 / 端口 / 无动态导入 / 全量注解
py -3.12 scripts/test_ui_contract.py     # cs-ui 1.2 契约（版本 / API / 弃用写法 / 新语义）
py -3.12 scripts/test_due_time.py        # 截止时间规则、迁移与存储往返（53 断言）
py -3.12 scripts/test_background.py      # 后台任务调度、持久化与恢复（76 断言）
py -3.12 -m compileall -q src
```

以上全部退出码 0 才算通过；不碰真实 `cs_todo.db`（测试用临时库）。

**界面改动必须看真机**（不靠推断）：

```bash
py -3.12 ../cs-ui/scripts/_probe_demo.py --app <探针> --title <ASCII 标题> --out <png>
```

- 窗口标题必须是 ASCII 才能被探针定位；探针临时脚本放 `.probe/`，验证完即删。
- 本机屏幕缩放 175%：点击坐标是**逻辑坐标**（`窗口内像素 / DPI 换算`），不要套旧坐标；
  或先用 PIL 从截图里定位边框 / 按钮像素再换算。
- 验证交互是否落库用临时库，或事后把真实 `cs_todo.db` 恢复原状。
- 轻量截图只做排雷：看有没有灰屏、裁切、重叠、溢出；改完最多复验一次，不逐像素打磨。