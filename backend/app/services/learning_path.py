"""A bounded, explainable plan derived from actual JD gaps and profile levels."""

from math import ceil

PRACTICE_TASKS: dict[str, tuple[str, str]] = {
    "MCP": ("实现一个带权限校验的 MCP Tool", "工具调用记录与鉴权测试"),
    "Kubernetes": ("把现有服务部署到本地 Kubernetes 集群", "部署清单与健康检查截图"),
    "RAG": ("构建小型检索评测集并比较召回结果", "召回指标与错例复盘"),
    "LangGraph": ("实现包含条件分支的状态图", "流程图与分支测试"),
    "FastAPI": ("实现一个带鉴权和测试的异步接口", "接口测试与运行说明"),
    "Docker": ("把项目打包成可复现的容器服务", "Dockerfile 与启动记录"),
    "PostgreSQL": ("为项目设计表结构、迁移与查询", "迁移文件与查询计划"),
}
PREREQUISITES = {
    "FastAPI": ("Python",), "RAG": ("Python",), "LangGraph": ("Python",),
    "Kubernetes": ("Docker",),
}
SHARED_PROJECT = {"Python", "FastAPI", "RAG", "Docker", "PostgreSQL"}


def build_learning_path(matches: list[dict], *, title: str, weekly_hours: int) -> list[dict]:
    """Plan required skills before optional ones, prioritizing gaps within each group."""
    if not 1 <= weekly_hours <= 80:
        raise ValueError("weekly_hours must be between 1 and 80")
    candidates = [item for item in matches if item["status"] in {"gap", "partial"}]
    candidates.sort(
        key=lambda item: (
            item["priority"] != "required",
            item["status"] != "gap",
            item.get("level", 0),
            item["name"],
        )
    )
    by_name = {}
    for item in candidates:
        prev = by_name.get(item["name"])
        if prev is None:
            by_name[item["name"]] = item
        elif item.get("minimum_level", 3) > prev.get("minimum_level", 3):
            by_name[item["name"]] = {**prev, "minimum_level": item["minimum_level"]}
    ordered = {}

    def place(item: dict) -> None:
        name = item["name"]
        for prerequisite in PREREQUISITES.get(name, ()):
            prior = by_name.get(prerequisite)
            if prior and prior.get("level", 0) < 2:
                place(prior)
        ordered[name] = item

    for candidate in by_name.values():
        place(candidate)
    planned = list(ordered.values())[:4]
    use_shared_project = sum(item["name"] in SHARED_PROJECT for item in planned) >= 2
    path: list[dict] = []
    next_week = 1
    for index, item in enumerate(planned, start=1):
        level = item.get("level", 0)
        target_level = item.get("minimum_level", 3)
        hours = (
            (18 if item["priority"] == "required" else 10)
            if level == 0
            else (6 + max(0, target_level - level) * 3)
        )
        weeks = max(1, ceil(hours / weekly_hours))
        practice, artifact = PRACTICE_TASKS.get(
            item["name"],
            (f"围绕 {item['name']} 完成一个与目标岗位相关的最小实践", "项目说明与结果复盘"),
        )
        action = "从基础补齐" if level == 0 else f"从现有 Level {level} 继续加强"
        if use_shared_project and item["name"] in SHARED_PROJECT:
            practice = f"在同一个岗位练习项目中{practice}"
        path.append(
            {
                "stage": index,
                "skill": item["name"],
                "priority": item["priority"],
                "current_level": level,
                "target_level": target_level,
                "estimated_hours": hours,
                "start_week": next_week,
                "weeks": weeks,
                "goal": f"面向 {title}，{action} {item['name']}：{practice}，并形成可核验成果。",
                "deliverables": [artifact, "可引用的项目 Evidence"],
                "source_evidence_ids": item.get("evidence_ids", []),
            }
        )
        next_week += weeks
    return path
