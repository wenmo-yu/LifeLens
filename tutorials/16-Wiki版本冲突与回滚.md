# 16 · Wiki 版本、冲突与回滚：为什么不直接改掉

第 15 课编译了第一张 Wiki 页。现在假设两个人同时在改这一页：一个人补了新证据，另一个人用的是旧版本。如果不加保护，后写的人会把先写的覆盖掉。这一课讲 `base_version` 怎样防住这种覆盖，以及回滚为什么是"生成一个新版本"而不是"把历史擦掉"。

阅读约 14 分钟，动手约 16 分钟。学完你能演示一次版本回溯，并解释乐观锁在这里为什么够用。 [上一课：15 编译第一张 Wiki 页](15-编译第一张Wiki页.md) · 下一课：17 里程碑 M2

**对应版本**：按当前 `backend/app/services/wiki_pages.py` 核对。
**对应源码**：`backend/app/services/wiki_pages.py::update_page::revert_page`、`backend/app/api/routes/wiki.py`。
**前置**：第 15 课的 `state/wiki.json` + 本机服务。
**本篇产出**：`state/wiki_versions.json`——版本变更与回滚的对照。

---

## 先把上一课的产出接上

```bash
python3 -c "
import sys; sys.path.insert(0, 'examples/tutorials')
from course.state import read
w = read('wiki')
print('接上第 15 课：slug =', w['slug'], 'version =', w['version'])
"
```

## 第 1 块：base_version 是乐观锁

`wiki_pages.py::update_page` 的签名里有 `base_version`：

```python
async def update_page(
    ..., base_version: int | None,
) -> WikiPage:
    if base_version is not None and page.version != base_version:
        raise StaleVersion(
            f"page version changed: expected {base_version}, found {page.version}"
        )
```

意思是：调用方更新时必须说"我是基于第 N 版改的"。如果服务端发现当前版本已经不是 N（别人先改了），就拒绝这次写入，返回冲突。

这就是**乐观锁**：不加独占锁，只在提交时检查版本。适合 Wiki 这种"冲突少见但代价高"的场景——大多数时候没人同时改，不加锁省开销；真冲突了就明确报错，让用户重新基于最新版改。

<details>
<summary>一张图（冲突检测）</summary>

```mermaid
%%{init: {"theme":"base","themeVariables":{"fontFamily":"system-ui, sans-serif","fontSize":"14px","lineColor":"#55746c","edgeLabelBackground":"#f4f8f6"},"flowchart":{"nodeSpacing":20,"rankSpacing":26,"curve":"basis"}}}%%
flowchart TB
    accTitle: base_version 防止旧写覆盖新写
    accDescr: 两个调用方都读到版本1，一方先提交更新到版本2，另一方带 base_version=1 提交时被检测出版本不符，返回冲突而不是覆盖。
    P["页面当前 version=1"] --> A["调用方甲读 v1"]
    P --> B["调用方乙读 v1"]
    A -->|"带 base_version=1 提交"| OK["成功 → version=2"]
    B -->|"带 base_version=1 提交"| CF{"当前版本还是 1？"}
    CF -->|否，已是 2| REJ["409 冲突：请基于 v2 重改"]
```

**文字版**：甲乙都读到 v1，甲先提交成功变 v2；乙再带 base_version=1 提交时，服务端发现当前是 v2，拒绝覆盖，让乙基于最新版重做。

</details>

## 第 2 块：源码注释里的重要取舍

`wiki_pages.py` 开头有一段注释，讲得很清楚：

> compiler, agent, human edits, rollback 四条路径都走同一套函数，保证不变量处处成立。

这意味着不管内容来自编译器、Agent、人工编辑还是回滚，版本检查都一视同仁。不会出现"编译器写的页没版本、人工改的页有版本"这种分裂。

`base_version=None` 表示跳过版本守卫（用于人工编辑）。源码注释说：`Pass base_version=None to skip the guard (human edits)`。这是一个有意的设计选择——人明确要直接改时可以不带版本检查，但编译器和 Agent 路径必须带。

## 第 3 块：回滚不是删除历史

`revert_page` 的实现有个反直觉的点：回滚**不把版本倒退**，而是用旧内容创建一个新版本。

假设：
- v1：原始内容
- v2：补了新证据
- 回滚到 v1

结果不是"版本变回 1"，而是"创建 v3，内容等于 v1"。看源码（第 190 行起）：

```python
async def revert_page(...):
    # 取目标 revision 的内容
    # 以 base_version=page.version 更新
    # 生成新版本 + 新 revision
```

**为什么这样设计**：历史不可抹。如果回滚把版本倒退到 1，那 v2 曾经存在过这件事就丢了，无法审计。生成 v3 保留完整链条：v1 → v2 → v3（内容=v1）。

**先预测，再核对**：

| 操作 | 你的预测 | 依据 |
| --- | --- | --- |
| 回滚到 v1 | 生成 v3，内容同 v1 | `revert_page` 生成新版本 |
| 回滚后能查 v2 吗 | 能，revisions 都在 | `GET /wiki/{slug}/revisions` |
| 带过期版本更新 | 409 | `StaleVersion` |

## 第 4 块：跑一次版本实验

用 Wiki 端点（以当前 API schema 为准）：

```bash
# 更新（带 base_version=1）
# PATCH 或 POST /api/v1/wiki/{slug}/... → version=2

# 用过期 base_version=1 再更新 → 409

# 回滚到 v1
curl -X POST http://localhost:8000/api/v1/wiki/python-project-experience/revert

# 看版本历史
curl http://localhost:8000/api/v1/wiki/python-project-experience/revisions
```

预期：版本历史里能看到 v1、v2、v3（回滚产生），每次都有 revision 快照。

**只改一个变量**：更新时把 `base_version` 从 1 改成当前最新版。

| base_version | 结果 |
| --- | --- |
| 1（过期） | 409 冲突 |
| 当前最新版 | 成功，生成新版本 |

## 第 5 块：revision 快照与裁剪

`wiki_pages.py::_prune_revisions` 说明系统不会无限保留 revision——超过一定数量会裁剪旧的。这是存储与可追溯之间的平衡：保留足够多的历史供回溯，但不让数据库无限膨胀。写正文时按当前实现的保留策略核对具体数字。

## 能证明什么 / 不能证明什么

| 档位 | 本课能给出的东西 | 依据 |
| --- | --- | --- |
| 本机验证 | 版本递增、过期版本被拒、回滚生成新版本 | 你跑的实验 |
| 源码事实 | 乐观锁、四条路径统一、回滚生成新版本 | `wiki_pages.py` |
| 未验证 | 真实并发多人编辑、revision 裁剪策略的长期表现 | 本机顺序实验，**未验证** |

## 本篇产物 → 被谁用

写入版本对照：

```bash
python3 -c "
import sys; sys.path.insert(0, 'examples/tutorials')
from course.state import write
write('wiki_versions', {
  'guard': 'base_version optimistic lock',
  'stale_write': 409,
  'revert_creates_new_version': True,
  'history_immutable': True,
  'paths_unified': ['compiler','agent','human','rollback']
})
print('已写入 state/wiki_versions.json')
"
```

下一课 [17 里程碑 M2](17-里程碑M2检索与知识.md) 会验收这一编：你能分清相似与支持、能编译 Wiki、能回溯版本。

## 下一步

第 17 课停下来做 M2 演示：追问一个问题，看系统给带引用的答复，并追回原文；展示 Wiki 页和版本历史。把 M2 检查卡勾上，进入第四编「画像与匹配」。
