"""B0 环境自检：不连服务、不写状态，只确认贯穿练习的运行条件。

用法：python3 examples/tutorials/course/smoke.py
退出码 0 表示可以继续第 01 课；非 0 时按输出提示修复。
"""
from __future__ import annotations

import sys
from pathlib import Path

# 让脚本既能从仓库根跑，也能从本目录跑
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import course.state as state  # noqa: E402


def main() -> None:
    print("my-careerlens 环境自检")
    print("-" * 40)
    ok = True

    # 1. Python 版本（贯穿练习用标准库，3.10+ 的 typing 语法）
    v = sys.version_info
    py_ok = v.major >= 3 and v.minor >= 10
    print(f"Python {v.major}.{v.minor}.{v.micro}: {'OK' if py_ok else '需要 3.10+'}")
    ok &= py_ok

    # 2. state 目录可写
    try:
        probe = state.write("_smoke", {"probe": True})
        state.read("_smoke")
        probe.unlink()
        print(f"状态目录可读写: OK ({state.STATE_DIR.name}/)")
    except Exception as exc:  # noqa: BLE001
        print(f"状态目录不可写: {exc}")
        ok = False

    # 3. 服务可达（可选，仅提示不阻断——01/02 是概念课不需要服务）
    from urllib.error import URLError
    from urllib.request import urlopen

    try:
        with urlopen("http://localhost:8000/health/ready", timeout=2) as resp:
            print(f"本机 Demo 服务: OK (HTTP {resp.status})")
    except (URLError, OSError):
        print("本机 Demo 服务: 未启动（01/02 不需要，从 04 起再按第 09 课启动）")

    print("-" * 40)
    if ok:
        print("OK：环境就绪，可以开始第 01 课。")
    else:
        print("FAIL：先修复上面标红项，再继续。")
        raise SystemExit(1)


if __name__ == "__main__":
    main()
