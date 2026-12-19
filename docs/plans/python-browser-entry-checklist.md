# Python 浏览器入口清单

日常运行 `npm start` 或 `python scripts/start-rider.py`，默认访问 `http://127.0.0.1:8787/`。
Web 直接接收浏览器请求，调用同步服务、私有 Agent 或持久化任务。启动与发布见[运行说明](../architecture/python-release-runbook.md)。

## Browser API 对照

契约来自 [HTTP 基线](../../tests/contracts/rider-browser-http-api.v1.json)。参数名在 Python 测试中归一化。
`tests/test_browser_contracts.py` 检查路径覆盖，`npm run test:integration` 检查关键响应、上传、错误与流式结束行为。
`npm run test:degraded` 验证私有 Agent 退出和恢复期间 Web 的基本能力。

| 方法 | 浏览器路径 |
| --- | --- |
| POST | `/api/jobs` |
| GET | `/api/jobs/capabilities` |
| GET | `/api/jobs/{jobId}` |
| POST | `/api/jobs/{jobId}/cancel` |
| GET | `/api/jobs/{jobId}/report-rebuild` |
| GET | `/` |
| GET | `/healthz` |
| GET | `/api/runtime-config/maps` |
| GET | `/strava/login` |
| GET | `/api/user-profile` |
| PUT | `/api/user-profile` |
| GET | `/api/activities` |
| POST | `/api/activities/rider-session` |
| POST | `/api/activities/fit-import` |
| POST | `/api/activities/fit-beacon` |
| GET | `/api/activities/{activityId}` |
| PATCH | `/api/activities/{activityId}` |
| DELETE | `/api/activities/{activityId}` |
| POST | `/api/activities/{activityId}/fit` |
| GET | `/api/routes` |
| POST | `/api/routes` |
| GET | `/api/routes/{routeId}` |
| PATCH | `/api/routes/{routeId}` |
| DELETE | `/api/routes/{routeId}` |
| PUT | `/api/routes/{routeId}/progress` |
| DELETE | `/api/routes/{routeId}/progress` |
| GET | `/api/agent/health` |
| POST | `/api/agent/chat` |
| GET | `/api/agent/sessions` |
| POST | `/api/agent/sessions` |
| GET | `/api/agent/sessions/{id}` |
| DELETE | `/api/agent/sessions/{id}` |
| POST | `/api/agent/route-plans/select` |
| POST | `/api/agent/route-plans/command` |
| POST | `/api/route-narrations/prepare` |
| POST | `/api/route-narrations/ride-hint` |
| GET | `/api/route-narrations/jobs/{jobId}` |
| GET | `/api/route-narrations/photo` |
| GET | `/api/strava/config` |
| POST | `/api/strava/config` |
| GET | `/api/strava/auth/start` |
| GET | `/api/strava/auth/callback` |
| GET | `/api/strava/connection` |
| GET | `/api/strava/routes` |
| POST | `/api/strava/routes/refresh` |
| GET | `/api/strava/routes/{routeId}/gpx` |
| POST | `/api/strava/upload-fit` |
| POST | `/api/strava/upload-activity-fit` |
| GET | `/api/strava/upload-status/{uploadId}` |

## 静态入口的边界与操作

- 仅 `/` 返回项目同一份 `index.html`，不维护第二套页面。不启用任意路径的 SPA fallback；未知 API/资源和旧 `/static/app.js` 返回 404。
- `/src` 仅开放浏览器目录及 `style.css`；`src/server`、隐藏文件、Python、配置、数据和任意目录不公开。拒绝路径穿越、反斜杠和符号链接。
- `/vendor/@garmin/fitsdk` 只提供前端所需 JS 文件，不开放整个 node_modules。
- 资源固定 MIME，并设置 nosniff；未带内容哈希的资源使用 `Cache-Control: no-cache`，通过 ETag/Last-Modified 重新验证，支持 HEAD/304。
- 源码资源根目录由入口文件位置确定，与可变数据根目录分离；测试不会读取用户配置、凭据或数据来构造静态目录。
- 复用 Python 现有 API 中间件和异常处理。API 的 Host/Origin/token 策略不因静态入口新增而放宽。

## 上传与授权

FIT 导入、补传和 beacon 均由 Python 处理。文件上限 32 MiB，表单还受请求体上限约束。
普通导入按内容去重，实时骑行按会话标识归档。上传失败应保留原活动和文件。
本机浏览器会话与私有 Agent 凭据隔离。Strava OAuth 在 Web 处理，真实账号验收见[后端融合规划](backend-unification-goal.md)。
