# 第三方与许可证说明

## 产品许可

LifeLens 保留 CareerLens 的 MIT 许可证，见仓库根目录 `LICENSE`。继承来源提交和独立应用边界见[继承决策](../adr/0034-lifelens-foundation.md)。本页不改写上游许可证条款。

## 依赖清单的真实来源

- Python 依赖及版本锁定在 `backend/uv.lock`；开发依赖通过 `uv sync --locked --extra dev` 安装。
- 前端依赖及版本锁定在 `frontend/pnpm-lock.yaml`；通过 `pnpm install --frozen-lockfile` 安装。
- 桌面运行时依赖以 `desktop` 目录中的构建脚本和锁定文件为准。

仓库内没有生成 SBOM 或第三方许可证汇总机器清单。本候选不声称完成供应链审计，也不把锁文件等同于许可证合规性证明。

## 构建来源与校验

发布资产必须与具体源码 SHA、构建环境、锁文件摘要和 SHA256 校验值一起记录。当前候选没有已验证的 Windows 安装包资产；S1 的安装包和校验值属于旧快照，不能作为本候选的构建来源证据。没有签名或 attestation 时，不声称可以密码学验证发布者身份；哈希只用于核对同一发布清单中的资产。
