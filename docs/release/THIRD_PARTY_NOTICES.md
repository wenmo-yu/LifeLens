# 第三方与许可证说明

## 产品许可

LifeLens 保留 CareerLens 的 MIT 许可证，见仓库根目录 `LICENSE`。本页不改写上游许可证条款。

## 依赖来源

- Python 依赖及版本锁定在 `backend/uv.lock`；开发依赖通过 `uv sync --locked --extra dev` 安装。
- 前端依赖及版本锁定在 `frontend/pnpm-lock.yaml`；通过 `pnpm install --frozen-lockfile` 安装。
- 桌面运行时依赖以 `desktop` 目录中的构建脚本和锁定文件为准。

## 构建来源与校验

发布资产与具体源码版本、构建环境、锁文件摘要和 SHA256 校验值一起记录。哈希用于核对同一发布清单中的资产；签名或 attestation 以实际发布资产为准。
