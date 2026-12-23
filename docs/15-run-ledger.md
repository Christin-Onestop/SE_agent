# B 线 · 统一运行台账与编排入口

对应 T1.2、T1.3、T2.2、T3.4、T1.5。决策见 [ADR 0005](adr/0005-run-ledger.md)。

## 操作路径

1. 规格页预览计划。首次运行默认以 spec_id 为运行编号。不同项目应使用不同编号，同一项目改版应保持编号不变。审批人与决定理由进入本地台账。
2. 下载批准版 JSON。新版额外包含 ledger_receipt。看板和审批页使用同一 SE_AGENT_DATA_DIR，默认当前工作目录下的 data。不要把台账数据库提交到仓库。
3. 每版计划使用独立任务库。启动看板时会核对当前代次、审批摘要、规格全文和计划内容。读取任务或提交状态时也会重新核对。过期看板返回 HTTP 409。
4. 正常重启沿用原任务库。确认无其他执行进程后才使用 recover=True。试跑产物仍按清单和文件哈希复验。历史审批库不自动升格为新版凭据。

## A、C、D 接口

以下变量 plan 是待批准的任务计划，decision 由人工审批界面提供。调用者读取版本后应保存该值直到提交，避免覆盖其他人的修改。

```python
from se_agent.orchestration.workflow import Workflow

flow = Workflow(run_id)
head = flow.store.flow_head(run_id) or {}
version = head.get("generation", 0)
receipt = flow.decide(plan, decision, expected_generation=version)
if decision["decision"] == "approved":
    approved = {**plan, "confirmed_by": decision["reviewer"], "ledger_receipt": receipt}
    engine = flow.open(approved, db_path)
```

decision 至少包含 reviewer 和 decision（approved 或 returned）。页面还记录理由和时间。不同机器若只收到 JSON，无法离线证明它仍有效，应在持有同一台账的环境执行。审批哈希用于一致性检查，不能证明人员身份。

下游执行真实检查后登记结果。同一代次相同节点、结果、清单摘要和证据引用重复提交会去重。调用方负责实际验证文件并提供真实摘要。

```python
flow.record_check(receipt, "acceptance.http", passed=passed,
                  manifest_hash=manifest_hash, evidence=report_path)
current = flow.store.node_events(run_id, current_only=True)
history = flow.store.node_events(run_id)
```

上游开始返工时调用 flow.invalidate(expected_generation=version)，传当前有效代次。新批准或退回会自动使同一运行编号下的旧审批、任务和已登记检查失效。保留原始文件和历史记录。内容改回旧版也需重新批准。当前采取整版失效，不做节点级跨版复用。

## 数据及限制

- Store 新增 flow_heads、flow_decisions、node_events。任务库仍独立，SQLite ATTACH 把状态变更和台账事件纳入同一事务。跨库 WAL 不保证断电时的跨文件原子性。
- task.* 与 trial.* 区分正式和试跑。模型返回的 total_tokens 只在结果提交事件计入一次。缺失值保持 NULL。未覆盖失败请求的完整计费，不能据此结算。
- 旧的无凭据计划沿用兼容入口，不享受版本保护。严格接入请使用 Workflow.open。草案预览和隔离试跑不改变正式基线。外部编辑文件不会触发监听，其他模块必须显式通知返工或提交新决定。
- 当前只接入 B 线规格审批与执行，需求生成和下游独立验收仍需分别接入。运行 pytest tests/test_workflow_ledger.py 检查版本、并发旧写、失效、证据去重、恢复和用量。
