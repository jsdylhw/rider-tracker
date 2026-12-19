# Rider 后端融合交付目标

JavaScript 负责浏览器前端，Python 是唯一服务端。按用户决定删除旧 Node 服务、兼容入口和仅供旧服务使用的依赖。
`npm start` 包装 Python 启动器，也可直接执行 `python scripts/start-rider.py`。两者都使用公共端口 8787。
启动和管理命令共用 Python 的配置及路径映射。

## 剩余验收

真实 Strava 账号授权与路线导入、蓝牙设备骑行和日常兼容观察仍需补证。
删除旧入口是用户对交付范围的明确调整，原先的外部验收门槛未全部满足。详见 [ADR 0001](../changelog/adr/0001-python-backend-consolidation.md)。

## 冻结架构第 14 节核对

| 门槛 | 当前证据与结论 |
| --- | --- |
| 1. Node 不再拥有 SQLite/后台业务 | 现有 Python repository/Worker owner，旧 Node 服务已删除 |
| 2. Browser API surface | 基线 49 组方法和路径已覆盖；HTTP 集成校验主要成功/失败和流式行为 |
| 3. 安全、OAuth、文件路径 | Host/Origin、双层令牌、Cookie、state、上传/静态路径隔离测试通过；真实 OAuth 待用户登录授权 |
| 4. Web 与 Agent/Worker 隔离 | 独立启动器三进程；Agent 崩溃后基础 API 仍可用，原执行别名关闭 |
| 5. Worker 不可用时基础 Rider 存活 | 子进程故障注入和降级 HTTP 验证通过 |
| 6. 各业务端到端回归 | 生成 FIT 的 HTTP 集成、Agent/讲解等隔离回归通过；真实账号流程仍待验收 |
| 7. 路线幂等、revision、fail-closed | 现有测试与完整 Python 回归通过；未改路线算法/恢复 |
| 8. 数据升级/备份 | 复用既有 schema owner 和预检/备份工具；本轮未变更数据库 schema |
| 9. 静态资产不依赖 Node 运行 | 独立发布目录、真实浏览器及 Windows SDK 请求通过，无 node_modules |
| 10. Windows/统一启动无需 Node | Windows 原生 Python 实测通过；另已通过独立 venv 安装、pip check 和基础启动；尚非完整业务验收 |
| 11. 兼容观察周期 | 尚未完成日常使用观察；不能用一次自动回归替代 |
| 12. 回退演练 | 旧版本双入口回退演练仅作历史记录。当前使用兼容的 Python 发布版本回退 |
