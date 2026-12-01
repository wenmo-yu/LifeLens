# 12 · 混合检索：Dense、Sparse 与 RRF 到底怎么拼起来

第 10 课你手算了 RRF，第 11 课建了索引。这一课把两件事接起来，看真实的混合检索怎么跑：Dense 一条榜、Sparse 一条榜，RRF 融合，然后你用 `--k` 和 `--drop-b` 两个实验亲眼看到排序怎么变。这一课还要纠正一个流传很广的错误说法——"RRF 的 k 是 60"。

阅读约 20 分钟，动手约 25 分钟。学完你能分清 Qdrant 服务端 RRF 与本地回退两条路径，解释版本差异，并亲手验证"一个命中变化就能改变排名"。 [上一课：11 把证据索引进 Qdrant](11-把证据索引进Qdrant.md) · 下一课：13 本地回退与三种模式

**对应版本**：按 Qdrant 1.15.4 与 `backend/app/retrieval/` 当前源码核对。
**对应源码**：`backend/app/retrieval/qdrant_store.py::rank_with_trace`、`hybrid.py::hybrid_search`、`examples/tutorials/lesson-05-rrf/main.py`。
**前置**：第 11 课的 `state/index_report.json`。
**本篇产出**：`state/hybrid_results.json`——默认、`--k 10`、`--drop-b` 三种跑法的排名对照。

---

## 先把上一课的产出接上

```bash
python3 -c "
import sys; sys.path.insert(0, 'examples/tutorials')
from course.state import read
i = read('index_report')
print('接上第 11 课：真相源 =', i['truth_source'])
"
```

## 第 1 块：两条榜是怎么来的

混合检索的直觉是：单一检索方式有盲点，两路一起上更稳。

- **Dense（稠密）**：把查询和文档都变成向量，算相似度。擅长语义相近但用词不同的情况（"简历" vs "履历"）。本项目默认用 Hash Embedding（`providers.py`），是为可复现，不是训练出来的语义模型。
- **Sparse（稀疏）**：用词频哈希 + IDF 风格的加权打分。擅长精确词项匹配（"Kubernetes" 这个词出现了）。**不是 BM25**——网上很多教程会写错这一点。

`hybrid.py::hybrid_search` 的本地实现能看到这两路打分：

```python
# backend/app/retrieval/hybrid.py（节选）
dense_score = _cosine(query_tokens, document_tokens)
sparse_score = sum(...) / max(sum(query_tokens.values()), 1)
exact = ...  # 精确匹配加分
```

**注意**：这是本地回退路径的实现。真正的 Qdrant 路径在这两条榜之上还做了 RRF 融合，下面讲。

## 第 2 块：RRF 在哪里做——纠正 k=60

这是本课最重要的技术事实，按源码和 Qdrant 版本逐条核对：

1. **RRF 由 Qdrant 服务端完成**。项目 `retrieval/service.py::search_evidence` 调 `store.rank_with_trace(...)`，这个方法内部把候选交给 Qdrant 做融合。项目源码里**没有**自己写 RRF 公式。
2. **项目没有指定 k=60**。Qdrant 1.15.4 的 RRF 实现（`reciprocal_rank_fusion.rs`）用零起始位置、默认 k=2。项目没有传自定义 k。
3. **本地回退不走 RRF**。当 `retrieval_backend=local` 或 Qdrant 不可用时（`allow_fallback`），走 `hybrid.py` 自己的打分融合，和 RRF 是两套东西。

<details>
<summary>为什么要较真这个常数</summary>

RRF 公式是 `score(d) = Σ 1/(k + rank(d))`。k 是平滑常数，来自原始论文，**常见的默认值是 60**，但不是唯一正确值。Qdrant 用 2，是因为它用零起始的名次，量纲不同。

如果教程写死"k=60"，读者跑本项目代码会发现数字完全对不上，进而怀疑整个教程。所以教程的做法是：标注"教学用 k=2 手算"，正文讲清"真实系统里 RRF 在 Qdrant 做、项目未指定 k"，不背一个与实现不符的常数。

</details>

**先预测，再核对**：

| 说法 | 对不对 | 依据 |
| --- | --- | --- |
| "项目自己实现了 RRF" | 错 | Qdrant 服务端完成 |
| "RRF 的 k 固定是 60" | 错 | 项目未指定，Qdrant 1.15.4 默认 2 |
| "本地回退也走 RRF" | 错 | `hybrid.py` 另一套打分 |
| "稀疏检索是 BM25" | 错 | 词频哈希 + IDF 风格加权 |

## 第 3 块：跑实验——改一个变量看排名变

用仓库自带的教学脚本，它用标准库手算 RRF，不依赖服务、不依赖 Qdrant：

```bash
python3 examples/tutorials/lesson-05-rrf/main.py
python3 examples/tutorials/lesson-05-rrf/main.py --k 10
python3 examples/tutorials/lesson-05-rrf/main.py --drop-b
```

三个实验的意义：

| 跑法 | 改了什么 | 看什么 |
| --- | --- | --- |
| 默认 | 教学 k=2 | 基准排名（B 两榜命中排第一） |
| `--k 10` | 只改平滑常数 | k 越大，名次差异被压得越平 |
| `--drop-b` | 从榜 A 移除 B | B 掉到只命中一榜，排名下降 |

自定义榜单：

```bash
python3 examples/tutorials/lesson-05-rrf/main.py --rankings "A,X,Y,B" "C,U,V,B"
```

**预期观察**：`--drop-b` 后 B 从第一掉下来，A 和 C（各命中一榜且位置靠前）升上去。这印证第 10 课的判断——排序对输入变化敏感，不能当事实结论。

## 第 4 块：两条路径怎么选

`search_evidence` 根据 `settings.retrieval_backend` 决定走哪条路：

| 配置 | 路径 | 特点 |
| --- | --- | --- |
| `qdrant` | Qdrant 服务端 RRF | 真实稠密向量 + 服务端融合 |
| 非 qdrant / fallback | `hybrid.py` 本地 | 词频余弦 + 加权稀疏，可离线演示 |

`allow_fallback=settings.retrieval_backend != "qdrant"` 这行说明：非严格 qdrant 模式允许降级。这是"诚实标注基线"的体现——默认环境用可复现的本地方案，不假装每一步都连着真实向量引擎。

## 第 5 块：常见坑，提前绕开

| 现象 | 原因 | 怎么判断 |
| --- | --- | --- |
| 手算数字和代码对不上 | 位置起点不同（0 vs 1）、k 不同 | 先看脚本用的约定 |
| 以为改了 k 会提升准确率 | k 只是平滑常数，不学任何东西 | 跑 `--k 10` 看只是顺序变化 |
| 把本地得分当 RRF 分 | 两套公式 | 看走的是哪条路径 |
| 把高排名当"支持结论" | 回到第 10 课三件事 | 排序 != 语义支持 |

## 能证明什么 / 不能证明什么

| 档位 | 本课能给出的东西 | 依据 |
| --- | --- | --- |
| 本机验证 | 三个实验的排名变化、`--k`/`--drop-b` 生效 | `lesson-05-rrf/main.py` |
| 源码事实 | RRF 在 Qdrant、源码未指定 k、本地另算、稀疏非 BM25 | `retrieval/` 源码 |
| 未验证 | 真实 Qdrant RRF 数值、真实语义模型的检索质量 | 教学手算 + 本地路径，**未验证** |

## 本篇产物 → 被谁用

写入三种跑法的对照：

```bash
python3 -c "
import sys; sys.path.insert(0, 'examples/tutorials')
from course.state import write
write('hybrid_results', {
  'default_top': 'B',
  'drop_b_top': 'A_or_C',
  'k_effect': 'flattens rank differences',
  'rrf_owner': 'Qdrant server',
  'project_k': None,
  'local_path': 'hybrid.py (not RRF)'
})
print('已写入 state/hybrid_results.json')
"
```

下一课 [13 本地回退与三种模式](13-本地回退与三种模式.md) 会在真实 API 上比较三种检索模式，核对"实际命中"和"原始证据"——把今天手算的东西搬到系统里看。

## 下一步

第 13 课用 `lesson-03-chat-modes` 比较三种检索模式。你会看到一个关键区分：哪次走 Qdrant RRF、哪次走本地 weighted_score、Wiki/RAG 命中和 Dense+Sparse 融合怎么交错在一起。
