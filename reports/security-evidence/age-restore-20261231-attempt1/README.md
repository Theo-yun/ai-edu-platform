# 2026-12-31 恢复演练首次重跑记录

该目录保留了一次无效的基础设施执行尝试，不纳入恢复指标结论。

演练恢复和行数核对已经完成，但重放启动命令给普通 `docker exec` 传入了 Compose 专用的 `-T` 参数，Docker 返回 125。脚本已将其如实记录为 `replay_consistent="skipped"`、`replay_exit_code=125`，没有误写成派生不一致。修正参数后，最终有效记录见 `../age-restore-20261231/`。
