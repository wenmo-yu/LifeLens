# 15 · 编译第一张 Wiki 页：把多条证据合成可引用知识

检索帮你找到原文，引用校验保证 ID 合法，但如果每次追问都要从零检索一遍，效率和一致性都不好。Wiki 页是把多条证据**编译**成一页结构化知识的机制——像一份会标出处的读书笔记。这一课编译第一张 Wiki 页，看结论怎样绑定证据、短句柄怎样生成。

阅读约 16 分钟，动手约 18 分钟。学完你能说清 Wiki 页和 RAG 回答的区别，并验证"页里每条结论能追回证据"。 [上一课：14 引用校验](14-引用校验合法ID不等于语义支持.md) · 下一课：16 Wiki 版本与回滚

**对应版本**：按当前 `backend/app/api/routes/wiki.py` 与 `services/wiki_pages.py` 核对。
**对应源码**：`backend/app/api/routes/wiki.py::compile`、`backend/app/services/wiki_pages.py`、`backend/app/wiki/`。
**前置**：第 14 课的 `state/citation_check.json` + M1 证据库 + 本机服务。
**本篇产出**：`state/wiki.json`——你编译出的第一张 Wiki 页。

---

## 先把上一课的产出接上

```bash
python3 -c "
import sys; sys.path.insert(0, 'examples/tutorials')
from course.state import read
c = read('citation_check')
print('接上第 14 课：人工核对步骤 =', c['human_step'])
"
```

## 第 1 块：Wiki 页和 RAG 回答不是一回事

刚学完检索，容易把 Wiki 当成"另一种回答"。区别很重要：

| | RAG 回答 | Wiki 页 |
| --- | --- | --- |
| 什么时候生成 | 用户每次提问时 | 一次性编译，存下来 |
| 存在哪 | 不存（或只存会话消息） | `wiki_pages` 表，有版本 |
| 内容形态 | 针对一个问题的自然语言回答 | 一个主题的结构化知识页 |
| 引用 | 回答里inline ID | 页内条目绑定 evidence ID |
| 能编辑吗 | 不编辑，重新问 | 能改、能回滚、有版本 |

Wiki 是**沉淀**，RAG 是**即时问答**。第 13 课说的"Wiki 命中"和"证据命中"交错，就是指一次回答可以同时引用即时检索的证据和已沉淀的 Wiki 页。

## 第 2 块：编译端点怎么调

`wiki.py` 第 30 行的编译端点：

```
POST /api/v1/wiki/compile   → 201 Created
```

它接收主题、相关证据（或让系统检索），产出一张 `WikiPageRead`。源码入口在 `services/wiki_pages.py::create_compiled_page`。

编译的大致过程：

1. 收集主题相关的证据；
2. 组织成结构化的条目（标题、要点、证据 ID）；
3. 生成短句柄（slug），方便 URL 与引用；
4. 写入 `wiki_pages` 表，初始版本为 1；
5. 可能生成 `WikiRevision` 快照。

**先预测，再核对**：

| 要观察什么 | 预期 | 依据 |
| --- | --- | --- |
| 编译返回什么状态码 | 201 | 路由声明 |
| 页有版本吗 | 有，初始 1 | `wiki_pages.version` |
| 能按 slug 取回吗 | 能，`GET /wiki/{slug}` | 路由第 95 行 |
| 页里的结论能追回证据吗 | 能，条目带 evidence ID | 编译设计 |

## 第 3 块：跑一次编译

用你建的证据库编译一张"Python 项目经验"主题页。具体请求体以当前 API schema 为准（参考 `WikiCompile` schema）。用标准库或 Swagger UI 调 `POST /api/v1/wiki/compile`，然后：

```bash
curl http://localhost:8000/api/v1/wiki/
```

预期返回 Wiki 页列表，含你刚编译的主题。

<details>
<summary>一张图（编译与版本）</summary>

```mermaid
%%{init: {"theme":"base","themeVariables":{"fontFamily":"system-ui, sans-serif","fontSize":"14px","lineColor":"#55746c","edgeLabelBackground":"#f4f8f6"},"flowchart":{"nodeSpacing":20,"rankSpacing":26,"curve":"basis"}}}%%
flowchart TB
    accTitle: Wiki 页的编译与版本链
    accDescr: 多条证据经编译器生成 Wiki 页，页面绑定版本与 revision 快照；后续更新需带 base_version 防并发覆盖，回滚生成新版本。
    E["多条 Evidence"] --> C["compiler<br/>组织条目 + 短句柄"]
    C --> P["wiki_pages<br/>version=1"]
    P --> R["WikiRevision<br/>快照"]
    P --> U["update<br/>需 base_version"]
    U --> P2["version=2"]
    P2 --> RV["revert<br/>生成新版本"]
```

**文字版**：编译把多条证据组织成带短句柄的 Wiki 页，写入时带版本 1 和 revision 快照；后续更新必须带 `base_version` 防止旧编译覆盖新内容；回滚也生成新版本而不是抹掉历史。

</details>

## 第 4 块：短句柄（slug）为什么重要

Wiki 页用 slug 做 URL 和引用标识，比如 `python-project-experience`。短句柄的价值：

- **稳定**：URL 不随标题微调而变；
- **可读**：人一看就知道是什么主题；
- **可引用**：回答和页面都能指向同一个 slug。

编译时要避免 slug 冲突——同一用户同一主题重复编译，是创建新版本还是更新同一页？源码里有处理（看 `create_compiled_page` 与 `update_page` 的分工），写正文时按当前实现核对。

## 第 5 块：只改一个变量

**只改的变量**：编译同一主题两次。

| 情形 | 预期 | 依据 |
| --- | --- | --- |
| 第一次编译 | 创建页，version=1 | `create_compiled_page` |
| 内容不变再编译 | 可能复用/更新，看当前实现 | 幂等与版本逻辑 |
| 带过期 base_version 更新 | 409 冲突 | `StaleVersion` 防覆盖 |

## 能证明什么 / 不能证明什么

| 档位 | 本课能给出的东西 | 依据 |
| --- | --- | --- |
| 本机验证 | 编译成功、页可按 slug 取回、版本存在 | 你跑的命令 |
| 源码事实 | 编译流程、版本、base_version 防并发 | `wiki_pages.py` |
| 未验证 | 真实编译器生成内容的质量、真人是否看得懂 | 合成数据，**未验证** |

## 本篇产物 → 被谁用

写入 Wiki 页信息：

```bash
python3 -c "
import sys; sys.path.insert(0, 'examples/tutorials')
from course.state import write
write('wiki', {
  'slug': 'python-project-experience',
  'version': 1,
  'entries_bind_evidence': True,
  'compile_endpoint': '/api/v1/wiki/compile'
})
print('已写入 state/wiki.json')
"
```

下一课 [16 Wiki 版本与回滚](16-Wiki版本冲突与回滚.md) 会编译→改动→回滚，看三个版本怎么共存，以及 `base_version` 怎样防止旧编译覆盖新内容。

## 下一步

第 16 课讲版本控制。你会理解为什么 Wiki 页不"直接改掉"，而是每次变更都留版本、回滚也生成新版本——这对"可追溯"同样是必要条件。
