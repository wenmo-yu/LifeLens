# 08 · 文档解析：DOCX 变成带位置的块

前两课写的是一段自述文本。真实的求职材料更多是 DOCX、PDF 这些文件。这一课上传一个合成 DOCX，看系统怎么把它切成多个证据块，每块带位置信息——这正是"追回原文"里"位置"的来源。

阅读约 10 分钟，动手约 15 分钟。学完你能说清文件导入的四步（上传→解析→切块→去重入 evidence），并从一个块追回它在原文里的顺序。 [上一课：07 去重与来源合并](07-去重与来源合并.md) · 下一课：09 里程碑 M1

**对应版本**：端点按当前 `backend/app/api/routes/evidence.py::ingest_file` 核对。
**对应源码**：`backend/app/api/routes/evidence.py`、`backend/app/ingestion/`、`examples/tutorials/fixtures/demo-a.docx`、`examples/tutorials/course/step08_blocks.py`。
**前置**：第 07 课的 `state/evidence_dedup.json` + 本机服务。
**本篇产出**：`state/blocks.json`。

---

## 先把上一课的产出接上

```bash
python3 -c "
import sys; sys.path.insert(0, 'examples/tutorials')
from course.state import read
d = read('evidence_dedup')
print('接上第 07 课：去重已验证 =', d['verified'])
"
```

## 第 1 块：文件导入走另一条路

文本用 `POST /evidence/text`，文件用 `POST /evidence/file`。后者是 multipart/form-data 上传，要带 `user_id`、`source_type` 和文件本身。看路由核心（`evidence.py` 第 128 行）：

```python
content = await upload.read(settings.upload_max_bytes + 1)
if len(content) > settings.upload_max_bytes:
    raise HTTPException(status_code=413, detail="File is too large")
if Path(filename).suffix.lower() in {".docx", ".xlsx", ".pdf", ".zip"}:
    parsed = await parse_in_process("file_import", filename, content)
records = await ingest_source_document(
    session, user_id=user_id, source_type=source_type,
    filename=filename, file_size=len(content), parsed=parsed, ...
)
```

四件事：

1. **限制大小**：多读一个字节来判断是否超限，超了返回 413。
2. **选解析器**：DOCX/XLSX/PDF/ZIP 走进程内解析（`parse_in_process`），其他走普通解析。
3. **建源文档记录**：`ingest_source_document` 写入 `source_documents` 和 `parsed_blocks`。
4. **去重入 evidence**：解析出的块经过第 07 课的 `resolve_evidence` 逻辑变成证据。

**注意**（诚实边界）：这里讲的解析用的是合成 DOCX；真实扫描 PDF 的 OCR 质量、XLSX 的复杂表格、音视频转写，本课都没验证，不能因为"跑通了"就说"支持得好"。

## 第 2 块：跑脚本，看块

用仓库自带的合成文件 `examples/tutorials/fixtures/demo-a.docx`：

```bash
python3 examples/tutorials/course/step08_blocks.py
```

预期输出类似：

```text
HTTP 201，解析出 N 个证据块
  块 0: ...
  块 1: ...
OK：写入 state/blocks.json。
```

脚本用标准库手工拼 multipart（不装 requests），并断言：

| 断言 | 为什么 |
| --- | --- |
| `status == 201` | 创建成功 |
| `items` 非空 | 文件里确实解析出了内容 |
| `chunk_index` 存在 | 每块有位置标识 |

**先预测，再核对**：

| 要观察什么 | 预期 | 依据 |
| --- | --- | --- |
| 一个 DOCX 出几条证据 | 通常多条（按块切） | 解析器按段落/块切分 |
| 同文件再传一次会怎样 | 证据 ID 复用 | 走同一套去重逻辑 |
| 换一个用户传同文件 | 各自独立证据 | 去重键含 user_id |

## 第 3 块：块位置为什么重要

第 05 课说"追回原文"要走到 `parsed_blocks` 的位置。现在你知道位置从哪来：解析器切块时给每块一个 `chunk_index`，可能还有更细的偏移信息。

这带来一个实际能力：当答复引用某条证据时，系统能告诉你"这段结论来自 demo-a.docx 的第 2 块"，用户能点开看上下文。这是"可核验"的具体形态——不是给一句"据分析"，而是能定位到原文段落。

## 第 4 块：只改一个变量

**只改的变量**：换夹具文件——把 `demo-a.docx` 换成 `demo-b.docx`。

两份文件是同一套合成材料的两个版本。换文件后：

| 观察 | 预期 |
| --- | --- |
| 块数 | 可能不同（内容不同） |
| 证据 ID | 内容相同的块会复用 ID，不同块新建 |
| 来源 | sources 里追加新文件名 |

这正是第 07 课"来源合并"在文件场景下的表现。

## 能证明什么 / 不能证明什么

| 档位 | 本课能给出的东西 | 依据 |
| --- | --- | --- |
| 本机验证 | DOCX 上传成功、解析出非空块、块带位置 | 你刚跑的命令 |
| 源码事实 | 上传四步、大小限制、解析器选择 | `evidence.py::ingest_file` |
| 未验证 | 真实扫描 PDF/OCR、复杂 XLSX、音视频转写质量 | 本课只用合成 DOCX，**未验证** |

## 本篇产物 → 被谁用

脚本已自动写入 `state/blocks.json`。下一课 [09 里程碑 M1](09-里程碑M1可追溯证据库.md) 会用 M1 检查卡验收这一编：证据库里现在既有文本证据，也有文件证据块，都能追回来源。

## 下一步

第 09 课停下来盘点：从三张卡片到证据库，你手上到底有什么？做一次"随机抽一条结论追回原文"的演示，把 M1 检查卡勾上。
