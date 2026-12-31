# Agent、检索与模型路线

LifeLens 用 LangGraph 做**有限条件路由**，并让范围守卫、授权选材与生成解耦：越界问题直接结束，不外发；需要外部模型时先确认选材与用途；本地确定性路径始终可用。

## 个人助手的条件路由

```mermaid
flowchart LR
    Q[用户问题 + 会话 ID] --> I[understand_intent]
    I -->|越界问题| U[unrelated_guidance · scope_guard]
    I -->|画像更新意图| H[memory_guidance]
    I -->|指代不明| CL[clarify]
    I -->|业务问题| R[retrieve_evidence]
    R -->|缺口问题且有岗位分析| G[compose_gap_answer]
    R -->|其他业务问题| A[compose_answer]
    A --> O[回答 + 诊断]
    G --> O
    H --> O
    U --> O
    CL --> O
```

| 节点 | 当前实现 | 不是 |
| --- | --- | --- |
| `understand_intent` | 规则优先识别越界、修正、证据解释、技能缺口、方向、画像问题；按指代改写检索词；模型可用时走只读结构化分类，失败回退规则 | 通用任务规划器 |
| `unrelated_guidance` | 返回 `scope_guard`，说明服务范围并直接结束图，不检索、不调用模型 | 通用聊天或百科问答 |
| `memory_guidance` | 提醒通过现有「草案 → 确认」接口更新长期画像 | 在聊天中静默写入长期记忆 |
| `clarify` | 指代不明时请用户补充名称 | 猜测式补全 |
| `retrieve_evidence` | 限定当前用户，检索最多 5 条相关 Evidence | 跨用户全局知识搜索 |
| `compose_answer` | 先准备确定性答案；启用模型时把本次问题、意图、画像、检索证据与最近 12 条历史消息一并装配为模型输入，要求结构化 `answer` 与 `cited_evidence_ids`，过滤未检索到的 ID | 对自然语言每个断言的形式化证明 |
| `compose_gap_answer` | 从指定或最近一次同用户的岗位分析回答缺口与下一步实践 | 模型自主生成的新岗位结论 |

图在 [`graph/career.py`](../backend/app/graph/career.py)；[`api/routes/chat.py`](../backend/app/api/routes/chat.py) 管理会话归属，并在每次请求前加载该线程的 `ConversationMessage` 历史，把 `{role, content}` 列表作为 `history` 传入图，使追问能解析指代并保留先前约束。回答生成后，本轮 user 与 assistant 消息在同一事务内持久化，响应中的 `messages` 返回该线程的完整历史供前端渲染。

范围守卫同时覆盖规则与结构化分类两条路径：规则层用越界词表保护无关问题，但「我的证据」「我的项目」等个人语境词会优先保留业务意图；Demo 模式下无档案语境的越界问法也会归入 `unrelated`。`AI_FAILURE_POLICY` 决定模型调用失败时返回错误还是降级结果。

## 本地选材与外发授权

在个人工作台，[`services/intelligence/context.py`](../backend/app/services/intelligence/context.py) 的 `balanced_context` 从已确认陈述构造去重的支持/反例平衡视图，按 `self` / `planning` / `export` 用途经统一 Gate 校验；[`services/personal_evidence_policy.py`](../backend/app/services/personal_evidence_policy.py) 按来源的隐私范围与允许用途逐条裁决是否可以进入外发正文。

需要生成或合成时，[`services/intelligence/synthesis.py`](../backend/app/services/intelligence/synthesis.py) 先生成冻结的输入清单与授权预览，再以 `request_key` 和 `fingerprint` 创建受预算约束的 `IntelligenceJob`；模型输出经 `validate_model_output` 校验引用后落成可编辑草稿。选中方案要进入周计划时，计划服务仍会重读最新本周可用时间、目标与陈述版本，显式激活后才占用本周可用时间。

## Evidence 混合检索

[`retrieval/qdrant_store.py`](../backend/app/retrieval/qdrant_store.py) 将每条 Evidence 建成 Dense 与 Sparse 两个表示：

1. Dense：默认是确定性 Hash Embedding（384 维），也可配置 Qwen3 Embedding。Hash 方案便于无模型启动，不应称为真实语义 Embedding。
2. Sparse：项目构建哈希 token 频次稀疏向量，并使用 Qdrant 的 IDF modifier。它**不是完整的 BM25 实现**。
3. Qdrant 对两路候选执行 RRF 融合，同时过滤 `user_id`，防止返回其他用户的证据。
4. 查询先取得候选 ID，由 SQL 按租户查回当前原文，再交给重排器。响应包含实际后端、融合方法、候选数量、有效数量和重排降级阶段。

本地路径在有界 SQL 语料上用词频余弦、稀有词权重和完整短语三份榜单做 RRF。响应中 `partial_coverage=true` 表示达到扫描预算。Qdrant 路径的集合记录模型及向量配置指纹，切换模型时需先重建和对账。 [索引换代操作](api-and-configuration.md#检索模式)

`RETRIEVAL_BACKEND=auto` 优先走 Qdrant；异常或已有记录但 Qdrant 为空时，转到基于数据库记录的本地混合检索。强制 `qdrant` 模式会将故障暴露出来。**降级检索与 Qdrant RRF 的打分机制不同**，不能把本地回退结果写成相同的线上检索效果。索引缺失应调用 `POST /api/v1/evidence/reindex/{user_id}` 修复，而非长期依赖 fallback。

默认配置是 `auto + hash`：Dense 为确定性 Hash Embedding，二阶段重排默认是词法相似度；Qwen Embedding / CrossEncoder 都要显式配置，不是默认路径。每次响应的 `retrieval` 诊断会给出本次实际 backend、fusion、reranker 与 fallback 状态，排障时以它为准。

## 与其他 AI/规则链路的区别

- **个人档案**：从已确认记录与导入条目提取 `PersonalClaim` 与 `PersonalFinding`。本人、他人、AI 建议与系统指令分别标记，模型不能生成「已完成」或自动确认事实；人工修正另走「草案 → 确认」流程。
- **可用时间与实际投入**：本周可用时间与计划来自本人设置和已采纳行动，实际分钟只来自本人记录或明确导入的真实事件；采纳与导出时会重读依赖版本。详见[产品能力与数据格式](product-capabilities.md)。
- **继承的职业工作区**：画像抽取、JD 评分、学习路线与报告沿用确定性规则为主的路径，模型可在允许的证据边界内补充长尾内容，详见[评分与学习路线](job-matching-and-planning.md)。

## 生成模型的两条部署路线

| 路线 | 配置思路 | 适用方式 |
| --- | --- | --- |
| 无密钥 Demo | `AI_PROVIDER=demo` | 本地与默认 Compose 开箱可用；文本为确定性演示结果 |
| 托管 API | `AI_PROVIDER=deepseek` 或 `openai_compatible`，配置 Base URL、Key、Model | OpenAI-compatible `/chat/completions` 调用代码已实现；按次预览选材与预算后外发 |
| 本地模型 | `AI_PROVIDER=local`，接到 vLLM/Ollama 等兼容接口；可选 Qwen Embedding/Reranker | 模型与权重留在目标设备，接口与 Compose overlay 可按环境接入 |

生成与检索分别由 `AI_*` 和 `RETRIEVAL_*` 配置，互不强制绑定；“本地 Qwen”可以只用于生成，也可以同时用于 Embedding/Reranker。具体启动命令见[项目首页](../README.md)。
