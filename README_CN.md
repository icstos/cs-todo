# cs-todo

[![Python](https://img.shields.io/badge/Python-3.12%2B-green)](https://python.org)
[![CS UI](https://img.shields.io/badge/UI-cs--ui-blue)](https://github.com/icstos/cs-ui)
[![SQLite](https://img.shields.io/badge/存储-SQLite-lightgrey)](https://sqlite.org)

一个安安静静的桌面待办清单：今天要做的事可以铺成一条列表、拖着排顺手，也可以摊成一张
四象限看板、先做要紧的；勾掉就完事，数据只躺在本地一个 SQLite 文件里。

用 Python 写在 [cs-ui](https://github.com/icstos/cs-ui) 之上，五层 MVVM：
界面不碰数据库，业务也不碰控件。

> English version: [README.md](README.md)

## 它能替你做什么

- **今日任务 + 一个占位页** — 左侧子菜单在「今日任务」和「后台任务」之间切换，
  后者目前是刻意留白的空页面。
- **重要度 × 紧急度，而不是一档优先级** — 两个维度各分两档（重要 / 一般、紧急 / 不急），
  交叉出四象限，名字就是下一步动作：**立即做**（重要且紧急）、**计划做**（重要不急）、
  **委托做**（急但不重要）、**稍后做**（都不）。象限由两个维度现算，不单独存，不会出现
  "写着紧急、字段却是不紧急"这种自相矛盾的数据。分类、标签、备注也都在这一行里。
- **列表 ⇄ 四象限，一键切换** — 搜索框右侧切换，两种视图共用同一份筛选结果：列表适合
  顺着排期往下做，四象限适合先看清"哪几件必须现在动"。四象限里每一格都带自己的「+」，
  点它就落在那格里新建。
- **对话框里新建和编辑** — 标题必填（空标题会被温柔拦下），重要度默认「重要」、
  紧急度默认「不急」（落在计划做这一格），分类默认「工作」。
- **截止时间，以及它是什么时候建的** — 对话框里的日历点一下就能挑截止日；列表行随后显示
  「逾期 2 天」/「今天截止」/「明天截止」或干脆一个日期，语气跟着紧迫程度走；已完成的任务
  不再喊逾期，只安静地报日期。创建时间在保存时自动写入，编辑任务时只读展示。
- **勾一下就完成** — 完成的条目变灰加删除线；右上角圆环同时给出百分比和 `已完成/总数`。
- **拖拽排序** — 你排成什么样，关掉再打开就是什么样。
- **搜索找得到你看见的词** — 标题、备注、标签，以及行上印着的分类名、重要度、紧急度与
  象限名都能搜到，不会出现"看得见却搜不到"。
- **筛选与专注模式** — 按分类、状态筛选；专注模式只留"重要且紧急 + 未完成"，同时锁住
  筛选控件，留下的正是第一象限。
- **三个快捷键** — `Ctrl+N` 新建、`Ctrl+F` 搜索、`Esc` 一层一层往回退。
- **乐观更新** — 勾选 / 删除 / 排序先改界面立即响应；万一写库失败，列表会从数据库重载，
  并用一条轻提示告诉你发生了什么。
- **一个品牌色，浅色主题** — `#2563EB` 是全项目唯一写在代码里的颜色，其余交给 cs-ui
  色板引擎展开成 Material 3 角色。窗口 1024×720 打开，最小 820×560。

## 环境要求

- Python ≥ 3.12
- 同一环境里能 `import ui` 的 **cs-ui** —— flet 与 flet-charts 由它带入，
  本项目不直接依赖 flet
- `sqlmodel`（已在 `pyproject.toml` 声明）

## 跑起来

```bash
# 1）先装 cs-ui —— 程序 import 的是 ui
pip install -e ../cs-ui        # 或发布后：uv pip install cs-ui

# 2）再装本项目
pip install -e .
python main.py                 # 或者用命令行入口：cs-todo
```

`main.py` 是一层很薄的入口：导入前先把 `src/` 放进 `sys.path`，所以不安装也能直接
`python main.py` 跑起来；打包后同样安全——那时包在 `<app>/src/` 下，运行时 `sys.path`
只有 `<app>/`，这段引导正是为它留的。

首次启动会在项目根目录生成 `cs_todo.db`（已被 git 忽略），任务列表从空的开始。
数据全部留在本机，不会外传。

## 快捷键

| 快捷键 | 作用 |
|---|---|
| `Ctrl+N` | 打开新建任务对话框 |
| `Ctrl+F` | 聚焦搜索框 |
| `Esc` | 逐层回退：关表单 → 关删除确认 → 清空搜索 |

带 `Shift` 的组合刻意不接管，这样嵌进宿主外壳时，不会和对方的全局搜索抢键盘。

## 数据存在哪

一张 `tasks` 表，由 SQLModel 映射：`id`、`title`、`importance`、`urgency`、`category`、
`status`、`labels`、`note`、`due_date`、`sort_order`、`created_at`、`updated_at`，
后两者是带时区的 UTC 时间。象限不占列：它由 `importance` × `urgency` 现算。

`due_date` 是纯日历日期，不是时间戳：「什么时候到期」按本地日历日算，存成时间点反而会在
跨时区时错开一天。`created_at` 由模型在首次保存时自动写入；编辑任务不会动它，只刷新
`updated_at`。

`initialize()` 可以反复调用：首次运行建表；打开老版本的库时会补上缺失的 `sort_order` /
`labels` / `due_date` / `importance` / `urgency` 列。补 `sort_order` 时才按创建时间回填顺序，
之后每次升级都原样保留你拖出来的排列。老库里的一维 `priority` 会在第一次升级时换算成两个
维度（高 → 重要且紧急、中 → 重要不紧急、低 → 都不），搬完就把这一列摘掉。新建的任务总是
排在最前面。

## 项目结构

```
cs-todo/
├── main.py                  # 薄入口：sys.path 引导 + run()
├── pyproject.toml           # src 布局，命令行入口 `cs-todo`
├── scripts/
│   └── check_architecture.py# 分层与注解的 AST 守卫
└── src/cs_todo/
    ├── bootstrap.py         # 组合根：唯一装配具体实现的地方
    ├── _paths.py            # 项目根 / 数据库 / 资源路径出口
    ├── models/              # Task、枚举、四象限、展示文案、冻结状态、领域错误
    ├── infra/               # TaskRepository 端口 + SQLite 实现
    ├── service/             # TaskService 端口 + 校验、筛选、统计
    ├── viewmodel/           # 纯 Python ViewModel + TodoViewModelImpl
    └── view/                # cs-ui 控件、设计令牌、钩子、日期格式化、四象限看板
```

依赖只会朝一个方向指：

```
view ──▶ viewmodel ──▶ service ──▶ infra
   ╲          │            │          │
    ╲         ▼            ▼          ▼
     ╲────────────── models ─────────┘
```

上层只认识下一层的**端口**（`infra.ports`、`service.ports`、`viewmodel.ports`），
所以想换数据库、换一套界面，只改 `bootstrap.py` 一处就够了。视图模型持有不可变状态、
只对外发一个回调；视图只读 `vm.view`，自己不留第二份真相。

## 自检

```bash
python scripts/check_architecture.py
```

这是纯静态 AST 检查，不用启动窗口：单向依赖、上层只依赖端口、无动态导入、
只有 `view/` 碰 `ui`、所有函数都有完整类型注解。当前结果：**5 层 / 37 个模块，全部通过。**

## 几个小约定

- 设计稿按浅色定义，所以主题就固定浅色——把一种感觉做完整，比做一半明暗切换更稳。
  品牌色和窗口尺寸集中在 `src/cs_todo/view/design.py`。
- 「后台任务」是刻意的占位页：只放一句说明，不给新建入口，空页面也不会显得像是坏了。
- 重要度 / 紧急度 / 四象限 / 分类 / 状态的展示文案在 `src/cs_todo/models/constants.py`，
  界面上的胶囊和搜索命中用的是同一份字典，改一处两边同步，不会各自漂走。
- 象限的颜色不是随手挑的：红（马上做）、蓝（要安排）、橙（可转交）、灰（不必挂心）。
  蓝色用主色而不是警告色，因为"重要不紧急"是长期价值所在。

