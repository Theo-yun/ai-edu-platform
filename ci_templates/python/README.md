# Python 项目模板

从 Gitea 组织模板创建仓库后，按以下约定开发：

- 代码放在 `src/`，测试放在 `tests/`
- 首次克隆后执行 `pre-commit install` 安装提交钩子
- 提交邮箱必须与 Gitea 账号绑定的实名邮箱一致（`git config user.email`）
- 推送后 `.gitea/workflows/ci.yml` 自动执行：规范检查 → 单元测试与覆盖率 → 构建 wheel 并上传制品 → 测评预检
- 若通过反向代理访问 Gitea，须将 `/api/actions_pipeline/` 转发给 Gitea，并确保 Runner 作业容器能解析 `GITEA_ROOT_URL`

本地自检：`pip install pytest pytest-cov ruff build && pytest --cov=src && ruff check . && python -m build --wheel`
