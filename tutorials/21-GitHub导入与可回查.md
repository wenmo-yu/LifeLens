# 21 · GitHub 导入与可回查：外部信息怎样进来又不越界

第 20 课的自陈是用户直接说的。还有一类输入是外部账号里的数据——GitHub 仓库、公开链接。这一课看系统怎样把它们变成可追溯的证据，同时守住两条边界：**用户粘贴的链接不会被服务器偷偷抓取**，**真实令牌的端到端验收老实标注未验证**。 [上一课：20 自陈测评与约束](20-自陈测评与约束.md) · 下一课：22 岗位要求抽取

**对应版本**：按当前 `backend/app/api/routes/connectors.py` 与 `services/connectors.py` 核对。
**对应源码**：`backend/app/api/routes/connectors.py`、`backend/app/services/connectors.py`、`backend/app/connectors/`。
**前置**：第 20 课的 `state/assessment.json`。
**本篇产出**：`state/import.json`——一次公开链接导入与回查。

---

## 先把上一课的产出接上

```bash
python3 -c "
import sys; sys.path.insert(0, 'examples/tutorials')
from course.state import read
a = read('assessment')
print('接上第 20 课：自陈不作能力证据 =', a['not_capability_evidence'])
"
```

## 第 1 块：两种导入，性质不同

`connectors.py` 提供两类导入端点：

| 端点 | 输入 | 服务器行为 |
| --- | --- | --- |
| `POST /connectors/public-link/import` | 用户**粘贴的链接卡片**（标题 + URL + 说明） | **只存卡片，不抓取 URL** |
| `POST /connectors/github/import` | GitHub token + 仓库列表 | 用 token 调 GitHub API 取数据 |

公开链接导入的路由注释写得很清楚：

```python
async def import_public_links(...):
    """Store user-pasted link cards. The URL is never fetched."""
```

这是重要的隐私与安全边界：服务器不会因为用户粘了个链接就自作主张去访问它。用户自己写进卡片的文字才是被导入的内容，链接只是记录。

**先预测，再核对**：

| 说法 | 对不对 | 依据 |
| --- | --- | --- |
| 粘贴链接后服务器会抓网页内容 | 错 | 注释明确 "URL is never fetched" |
| 公开链接卡片会变成证据 | 对，基于用户写的文字 | `build_public_link_items` |
| 导入需要写权限 | 对 | `authorize_user(required_scope="write")` |
| 重复导入会产生重复条目 | 错，`duplicate_count` 会统计 | `import_connector_items` 去重 |

## 第 2 块：导入怎样可回查

`services/connectors.py::import_connector_items` 把卡片转成 Evidence（走第 06/07 课那套去重逻辑），并记录来源类型为 `public_link` 或 `github`。

这意味着导入的内容：

- 有 evidence ID（可以像其他证据一样被引用）；
- 有 `source_type` 标记，知道它来自外部导入；
- 能追回导入时的文字与 URL 卡。

回查路径和第 05 课一样：`evidence ID → source_metadata.sources → 来源信息`。区别只是来源类型是 `public_link` 而不是 `self_statement`。

<details>
<summary>一张图（导入的证据化）</summary>

```mermaid
%%{init: {"theme":"base","themeVariables":{"fontFamily":"system-ui, sans-serif","fontSize":"14px","lineColor":"#55746c","edgeLabelBackground":"#f4f8f6"},"flowchart":{"nodeSpacing":20,"rankSpacing":26,"curve":"basis"}}}%%
flowchart TB
    accTitle: 外部导入如何证据化并可回查
    accDescr: 用户粘贴链接卡片或提供 GitHub token，系统只处理用户提供的文字或经授权的 API 数据，转成带来源类型的 Evidence，之后可按 evidence ID 追回导入来源。
    U["用户粘贴链接卡片"] --> C["build_public_link_items"]
    G["GitHub token + 仓库"] --> GH["GitHub API"]
    C --> E["Evidence<br/>source_type=public_link"]
    GH --> E2["Evidence<br/>source_type=github"]
    E --> R["按 evidence ID 回查"]
    E2 --> R
    U -. "URL 不被抓取" .-> X["只存用户写的文字"]
```

**文字版**：链接卡片只取用户写的文字（不抓取 URL），GitHub 导入走授权 API；两者都证据化成带来源类型的 Evidence，之后可回查。

</details>

## 第 3 块：跑一次公开链接导入

用合成卡片（不填真实 URL 也能演示）：

```bash
curl -X POST http://localhost:8000/api/v1/connectors/public-link/import \
  -H "Content-Type: application/json" \
  -d '{"user_id":"course-21","cards":[{"title":"我的部署笔记","url":"https://example.com/note","note":"记录了一次云上部署"}]}'
```

预期返回 `created_count`、`duplicate_count` 等统计。核对：

| 断言 | 为什么 |
| --- | --- |
| `created_count >= 1` | 卡片被导入 |
| 服务器没访问 example.com | 注释明确不抓取 |
| 再导一次 `duplicate_count` 增加 | 去重生效 |

## 第 4 块：诚实标注——真实令牌没验

`GitHubImportRequest` 要 `token: SecretStr` 和仓库列表，走真实 GitHub API。`docs/github-token-import.md` 和配置说明会讲怎么申请令牌。

**但教程必须明说**：本教程的导入实验**只用公开链接卡片**，没有用真实 GitHub token 做端到端验收。原因不是功能不存在，而是：

- 真实令牌涉及账号授权与隐私；
- 真实 API 的行为（限流、权限、仓库内容变化）不是本机合成数据能覆盖的；
- 把"代码里写了"说成"真实验收过"是不诚实的。

这和前面反复出现的原则一致：机器验证归机器验证，真人/真实账号验收要单独标注。

**只改一个变量**：把导入源从 `public_link` 换成 `github`（需要真实 token）。

| 变量 | 本课状态 |
| --- | --- |
| `public_link` | 本机验证通过 |
| `github` | **未验证**（需真实 token 与账号） |

## 第 5 块：常见坑

| 现象 | 原因 | 怎么判断 |
| --- | --- | --- |
| 以为服务器会抓链接内容 | 误解 public-link 导入 | 看路由注释 |
| 把 token 写进代码/日志 | 安全风险 | `SecretStr` 类型 + 不外泄 |
| 把导入当能力证明 | 混淆来源与能力 | 导入只是证据的一种来源 |
| 把"支持 GitHub 导入"说成"已验收" | 未验证项被当已做 | 老实标注 |

## 能证明什么 / 不能证明什么

| 档位 | 本课能给出的东西 | 依据 |
| --- | --- | --- |
| 本机验证 | 公开链接卡片可导入、去重生效、可回查 | 你跑的命令 |
| 源码事实 | URL 不抓取、token 用 SecretStr、来源类型 | `connectors.py` |
| 未验证 | 真实 GitHub 令牌端到端、真实 API 限流与权限 | **未验证**，需真实账号 |

## 本篇产物 → 被谁用

```bash
python3 -c "
import sys; sys.path.insert(0, 'examples/tutorials')
from course.state import write
write('import', {
  'public_link': 'verified locally (URL never fetched)',
  'github': 'supported in code, NOT end-to-end verified',
  'trace_path': 'import -> evidence -> source_metadata'
})
print('已写入 state/import.json')
"
```

下一课 [22 岗位要求抽取](22-岗位要求抽取.md) 会把一份 JD 变成结构化要求条目——技能名、优先级（必需/优先）、候选组。

## 下一步

第 22 课讲 `extract_requirements_with_fallback`：规则抽取 + 模型兜底，以及 `required`/`preferred` 和 `alternative_group` 怎样影响后面的匹配分。
