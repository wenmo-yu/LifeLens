"""贯穿练习的项目状态：每课的产出写到这里，下一课从这里读。

只用 Python 标准库。state/ 目录是学习者本地的工作数据，不进 git、不上传。
每个 key 是一个 JSON 文件；写的是"上一课的产出"，读的是"本课的输入"。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

STATE_DIR = Path(__file__).resolve().parent / "state"


def path(key: str) -> Path:
    """返回一个课产出的文件路径；key 形如 'evidence' 或 'profile'。"""
    if not key or "/" in key or "\\" in key or key.startswith("."):
        raise ValueError(f"无效的状态 key：{key!r}")
    return STATE_DIR / f"{key}.json"


def write(key: str, value: Any) -> Path:
    """写入一课的产出，返回文件路径。覆盖式写：重跑同一课结果是确定的。"""
    target = path(key)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return target


def read(key: str) -> Any:
    """读取上一课的产出；缺失时给出明确指引，而不是静默为空。"""
    target = path(key)
    if not target.exists():
        raise FileNotFoundError(
            f"缺少上一课的产出 {target.name}。请先跑产出它的那一课，"
            "或按该课正文的'输入'一节手动准备。"
        )
    return json.loads(target.read_text(encoding="utf-8"))


def exists(key: str) -> bool:
    return path(key).exists()


def clear() -> None:
    """清空所有状态，用于从零重跑全链。不删除目录本身。"""
    for item in STATE_DIR.glob("*.json"):
        item.unlink()
