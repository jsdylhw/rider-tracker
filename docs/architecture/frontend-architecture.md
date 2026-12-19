# Rider 前端视图边界

本文重点说明 View、renderer 和页面 DOM 的边界。`src/domain`、`src/app`、`src/adapters`
与 `src/ui` 的整体依赖方向和代码归属规则见 [`source-architecture.md`](source-architecture.md)。

## 目标

前端继续使用原生 ES Modules，不引入新框架。页面结构按业务能力拆分，同时保留 `createLiveView()` 作为 `main-view` 的稳定门面，避免一次重构同时改动所有 renderer。

## 骑行页面视图

`src/ui/views/live-view.js` 只负责组合以下视图，不再直接维护整页 DOM：

- `RouteWorkspaceView`：一级路线来源、AI 候选、地图选点和独立的当前路线预览。“我的路线”内部再区分本地路线库、Strava 路线和 GPX 文件导入；切换来源栏目不会替换当前路线。
- `PreRideSetupView`：功率来源、debug 模拟输入、控制模式和 ERG 课程设置。
- `DeviceSetupView`：心率带、功率计、骑行台的连接入口和设备状态。
- `RideReadinessView`：进入骑行界面入口、阻塞原因和当前路线/控制状态。
- `LiveRideDashboard`：骑行开始/停止、实时指标、地图、街景、海拔和 PiP 控件。

各视图拥有自己的 DOM 查询和直接交互事件。现有 renderer 暂时继续消费扁平的 `elements` 对象；后续可以逐个 renderer 改成只接收对应 View，不需要再次改页面 DOM。

路线工具栏的“导出 GPX”针对当前工作区路线，而不是只针对数据库中的 SavedRoute。AI 已选候选、地图
选点、GPX 导入及从路线库加载的路线，只要已有完整坐标且不在计算中即可直接导出；导出是浏览器本地
纯格式转换，不隐式保存路线，也不改变 AI 草稿或骑行状态。`gpx-exporter.js` 负责领域序列化，下载 Blob
由 adapter 负责；缺少可靠海拔时必须省略 `<ele>`，不能把占位零值伪装成真实海拔。

## Dashboard renderer

`dashboard-renderer.js` 保留实时状态投影和沉浸街景状态机，以下职责已下沉：

- `dashboard/dashboard-metric-customizer.js`：实时指标的添加、移除和选择状态。
- `dashboard/dashboard-route-presentation.js`：当前位置、探索转向控件、地图显隐和海拔标题。
- `dashboard/ride-alert-presenter.js`：半程及终点提醒的 DOM 生命周期。

地图按路线对象复用几何数据，已骑轨迹每 256 点分段，常规更新只重绘尾段。
街景在当前里程附近投影定位，以减少折返时匹配到另一程的情况。移动模式串行查询 GPS，等待原生链接期间仍可按距离纠偏。
稳定模式根据实际加载时间调整预读距离，候选全景加载完成后再判断是否落后。

地图/街景同步、训练目标图和指标渲染已经分别由既有 controller/renderer 承担。下一步若继续拆分，应优先提取沉浸街景状态机，不要把实时 store 订阅重新塞回 DOM View。

路线文字讲解也是独立子系统：`route-narration-service.js` 管理用户确认、路线身份、异步准备和本次骑行内存缓存，
`narration-timeline.js` 进行本地里程匹配，`route-narration-renderer.js` 只维护街景 HUD 右侧卡片。

Google Maps 配置只有一个权威来源：根目录 `config.yaml` 的 `google.api_key`。启动器将它注入 Python Web，
Rider 通过同源 `/api/runtime-config/maps` 只读取浏览器需要的 Maps 配置；运动员档案不再保存 Google
Key。街景和参考海拔首次使用时才真正加载 Google Maps JavaScript，并以实际加载结果判断是否可用。
配置存在且加载成功时直接进入；未配置时对应入口保持禁用，加载失败时提示检查根配置和 API 状态，
不再打开浏览器本地备用 Key 输入框。调试模式同样不会绕过统一配置来源。
它只在用户点击“加载讲解”后请求独立 RouteNarrationAgent，并复用实时骑行的 `distanceKm`；它不写入 `street-view-controller.js`，也不进入 FTMS 控制循环。
详细契约与后续地点检索/TTS 边界见 [`route-narration.md`](route-narration.md)。

## 首页 Agent

首页右下角 Agent 浮窗是活动分析与训练建议的通用入口，只在首页显示。它通过
`personal-fit-agent-client.js` 请求 Python Web，由 Web 转发到私有 Agent 进程；
不在浏览器中复制活动查询或分析逻辑。

- 首页对话使用独立的本地 session key，避免与“AI 路线”页面互相污染上下文。
- “清除上下文”会同时轮换 session ID，并清空当前回答和结构化结果。
- 回答正文显示在对话区；`metric_cards`、`table`、`line_chart` 和 `markdown`
  presentation 显示在浮窗工作区。
- Agent 回答与 Markdown presentation 共用 `safe-markdown-renderer.js`。它只用 DOM 节点和
  `textContent` 渲染标题、段落、列表、表格、粗体及代码，不接受模型输出中的原始 HTML、图片或链接。
- 训练历史 presentation 按“确定性总结、趋势对比表、周期曲线”展示；总结直接来自
  `training_history_analysis.v1` 的结论、警告和下一步检查，不由前端重新解释指标。
- 路线请求仍引导到“实时骑行设置 → AI 路线”，候选选择、地图预览和最终确认不塞进首页小浮窗。
- Agent 请求期间禁止重复发送；晚到的旧请求结果不会覆盖清除上下文后的新会话。
- 报告重建沿用现有工作区卡片：`report_job` presentation 只携带任务 ID，浏览器通过独立任务服务读取
  实际进度，每 2 秒查询，连接失败后每 5 秒重连，终态停止轮询。无状态变化时不重绘，更新时保留
  失败详情的展开状态与操作按钮焦点。
- 任务卡片支持取消、失败子集重试和移除已结束卡片。重试请求 ID 在操作前保存，网络响应丢失或刷新
  页面后重复操作仍复用同一次提交。浏览器只保存任务标识及重试所需标识，不保存报告或进度副本。
- 收到报告任务时自动展开工作区；刷新后重新查询已跟踪任务。后续提问、清除对话上下文不移除任务卡片，
  也不取消后台执行。窄屏有报告任务时使用上下排列的对话区和结果区；取消不依赖模型可用性。

## DOM 与 CSS 约束

- 设备设置 DOM 直接位于骑行前页面，禁止启动后使用 `append()` 把 Dashboard 子树搬到其他区域。
- 不保留不可见的旧数据节点或旧 radio 作为兼容接口；renderer 只写入实际展示的 DOM。
- 首页使用 `.home-content-grid`，骑行设置使用 `.live-setup-grid`，不再使用全局 `.layout-grid`。
- 骑行前布局和设备状态样式位于 `pre-ride-setup.css`；Dashboard 样式继续位于 `ride-dashboard.css` 和 `immersive-street-view.css`。
- 新 CSS 应以功能域类名为入口，避免依赖页面中偶然的父子位置。

## 尚未完成

- `index.html` 仍包含完整静态标记。当前没有把 HTML 改成字符串模板，是为了保持首屏结构、可访问性和现有测试稳定；后续可按页面拆成构建期 partial，而不是在运行时拼接大段 HTML。
- `main-view.js` 仍集中订阅 store。应在路线、骑行和活动边界稳定后，逐步下沉到 page controller。
- `forms-actions.css` 仍较大，需要按路线表单、训练设置和通用控件继续拆分。
- 浏览器手工验收仍需覆盖路线生成/切换、debug 模拟功率、设备按钮、Dashboard 开始/停止和沉浸街景。
