# 顶层整合界面 Crucible（三主线一条龙）

产品名 **Crucible（熔炉）**，把想法熔炼成可信交付的软件。
把需求生成、任务编排、交付验收三条主线串成**一条线性流程**，每完成一条线就
停下等人工检查，检查通过（或编辑后通过）才继续下一条线。

## 流程

```text
想法 idea
   │
   ▼
需求论证 requirements ──► 产物：DesignSpecification（契约 JSON）
   │  ┌─────────────────────────────────────────────┐
   ▼  │ 人工检查：批准 / 编辑产物后重跑 / 驳回重跑    │
任务编排 orchestration ──► 产物：task plan（校验通过）
   │  ┌─────────────────────────────────────────────┐
   ▼  │ 人工检查                                      │
交付验收 delivery ──► 产物：测试矩阵 + 冻结包 + RTM
   │  ┌─────────────────────────────────────────────┐
   ▼  │ 人工检查                                      │
完成 done
```

## 架构

```text
src/se_agent/flow/
├── flow_store.py    SQLite 持久化：流程 / 阶段状态 / 产物 / 检查记录
├── flow_engine.py   线性状态机：推进、批准、编辑、驳回
├── stages.py        三线桥接：每条线的执行与产物契约
├── server.py        FastAPI 端点 + 前端托管
├── static/index.html 单页前端（原生 HTML/JS，无构建）
└── __main__.py      python -m se_agent.flow
```

## 运行

```bash
# 后端（默认调用真实模型 DeepSeek）
uv run se-agent-flow            # 等价 python -m se_agent.flow
# 浏览器打开 http://127.0.0.1:8511 ，Swagger 文档在 /docs
```

默认调用真实模型：项目根复制 `.env.example` 为 `.env` 填密钥即可（任务编排将由 LLM 分解）。
离线演示可设 `SE_AGENT_MODE=mock`，无需密钥（任务编排给示例计划骨架、交付缺目录时如实标注未验收）。

## 阶段状态机

每个阶段（requirements / orchestration / delivery）的状态：

| 状态 | 含义 |
|---|---|
| `pending` | 未开始 |
| `running` | 执行中 |
| `awaiting_review` | 已产出，等待人工检查 |
| `approved` | 人工已批准，进入下一阶段 |
| `failed` | 执行失败（可重跑） |

人工检查三种动作：

- **approve**：批准产物 → 进入下一阶段（或整体完成）。
- **edit**：用检查人提交的新产物覆盖 → 重新校验 → 通过则等同批准进入下一阶段。
- **reject**：记录理由 → 本阶段回到可重跑（产物保留供参考）。

所有动作都写入检查记录（reviews），不丢历史。

## HTTP API

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/api/flows` | 创建流程（`{idea, name, target_dir?}`） |
| GET | `/api/flows` | 列出所有流程 |
| GET | `/api/flows/{id}` | 流程完整状态 |
| POST | `/api/flows/{id}/advance` | 执行当前阶段 |
| POST | `/api/flows/{id}/approve` | 批准当前产物 |
| POST | `/api/flows/{id}/edit` | 编辑产物后批准（`{artifact}`） |
| POST | `/api/flows/{id}/reject` | 驳回当前产物 |
| POST | `/api/flows/{id}/target` | 设置/清空交付目录（`{target_dir}`） |

## 交付目录（target_dir）

交付验收（delivery）阶段需要一个「交付目录」才能真正跑独立验收——它是编码线
（C 线）的产物，须含 `manifest.json`：

- 创建流程时可带 `target_dir`，也可在流程创建后 `POST /api/flows/{id}/target` 再指定；
  空字符串表示清空（回到「诚实未验收」）。
- 推进 delivery 阶段时前置校验：目录存在 → 是目录 → 含 `manifest.json`，
  不满足则阶段落 `failed` 并给出中文原因，可修正后重跑。
- 未设置 `target_dir` 时维持现状：`acceptance=null`、`summary.acceptance="skipped"`，
  不伪造通过。

## 并发与崩溃恢复

- 阶段迁移用 SQLite `BEGIN IMMEDIATE` 事务 + 状态 CAS，同一阶段并发 `advance` /
  并发 `approve` 时只有一个成功，其余返回 422。
- 服务启动时调用 `recover_running()`：上次崩溃遗留在 `running` 的阶段自动置为
  `failed`（error 提示「上次执行被中断，请重跑」），不会永久卡死。

## 诚实边界

- 需求论证不收敛时如实停在 `failed`/`partial`，不伪造「已收敛」。
- 任务编排离线时给的是**示例计划骨架**（仍须通过 `validate_plan`），不是伪装的 LLM 结果。
- 交付验收无交付目录时不伪造验收通过：`acceptance` 为 `null`，RTM `complete=false`。
- 编辑产物会重新校验，非法产物（契约/计划校验不过）直接拒绝，返回 422。
