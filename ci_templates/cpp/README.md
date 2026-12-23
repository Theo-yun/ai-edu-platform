# C++ 项目模板

- 源码在 `src/`，测试在 `tests/`，`make test` 一条命令完成编译与测试
- 首次克隆后先安装 `clang-format`，再执行 `pre-commit install` 安装提交钩子（`.pre-commit-config.yaml` 会格式化改动文件并检查空白/大文件）
- 格式规范由 `.clang-format` 约束，CI 中用 `clang-format --dry-run --Werror` 检查
- 提交邮箱必须与实名邮箱一致；CI 模板同样包含提交邮箱一致性提示步骤
- 自动测评会在无网络、只读文件系统、256MB 内存限制的容器中重新执行 `make test`
- CI 会执行 `make coverage`（`gcovr` 行覆盖率门槛 70%），并把 `test_calculator` 与覆盖率报告上传为制品
- 若通过反向代理访问 Gitea，须将 `/api/actions_pipeline/` 转发给 Gitea，并确保 Runner 作业容器能解析 `GITEA_ROOT_URL`
