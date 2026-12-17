# 编码规范

> 工具基线：`pyproject.toml` 的 Ruff 配置（`E4, E7, E9, F, I`，行宽 100，目标 Python 3.11）。提交前必须运行 `uv run ruff check .`。

## 1. Python 基础

- Python 3.11，文件顶部 `from __future__ import annotations`（迁入的旧模块已统一）。
- 4 空格缩进；导入分组：标准库 / 第三方 / 本项目（由 Ruff 排序）；禁止相对导入跨包。
- 命名：模块 `snake_case`，函数/变量 `snake_case`，类 `PascalCase`，常量 `UPPER_SNAKE_CASE`。
- 关键函数写类型注解；公开函数写简短中文 docstring，说明职责、约束与失败条件。
- 注释解释“为什么”，不复述代码；不要保留调试输出与注释掉的死代码。

## 2. 包结构与导入方向

- 代码放 `src/se_agent/`，测试放 `tests/`；不要在根目录堆脚本（辅助脚本放 `scripts/`）。
- 依赖方向：`requirements → core`、`orchestration → core`；`core` 禁止导入 `requirements`/`orchestration`；`requirements` 与 `orchestration` 互不直接 import（通过 `DesignSpecification`/契约 JSON 交接）；`orchestration` 内部单向见 `docs/03-architecture.md`。
- 新增公共对象放 `core/schemas.py` / `core/planning.py`；改变它们要按 `docs/04-contracts.md` §6 走评审。
- 新目录需在 `docs/03-architecture.md` 登记，不留空壳目录。当前已有 `core/`、`requirements/`、`orchestration/`；`delivery/`、`ui/` 为后续规划。
- 编排层内部约定：`plan.py`/`engine.py`/`contracts.py`/`handoff.py` 为确定性规则，不得导入模型调用；模型调用只出现在 `agent.py`（以及未来统一的 `ModelRunner` 适配处）。

## 3. 数据模型与校验

- 所有模型/黑板对象使用 Pydantic `BaseModel`（继承 `Record`，`extra="forbid"`）；模型输出、外部输入一律先校验再使用。
- 模型调用统一 `ModelRunner.run(task, role, payload, schema, validate)`；**不允许**在业务模块里直接 `openai` 调用。**迁移期唯一例外**：`orchestration/agent.py`（源自 assignment-2，已有离线单测）直接使用 OpenAI SDK；禁止新增同类直接调用，后续统一到 `ModelRunner`（见 ADR-0003、风险 R14）。
- `validate` 回调只做校验并抛 `ValueError`，不得偷偷修正模型输出；需要的“接地”转换放在校验前并保持可解释。
- 禁止用 `assert` 做运行时输入校验（测试除外）；错误信息写清对象编号、允许范围与修复建议。

## 4. 副作用、存储与网络

- 纯规则函数不读环境、不写文件、不发请求，方便单测。
- 文件与 SQLite 写入只出现在 `core/storage.py`、脚本或交付层；测试用 `tmp_path`。
- 运行数据写 `data/` 或调用方指定目录，禁止硬编码绝对路径；Windows 路径用 `pathlib.Path`。
- 网络请求只经 `ModelRunner`；超时、重试与预算由统一的模型层处理，业务层只处理结果或错误。
- 模型密钥只从环境变量读取；日志与异常信息不得包含密钥、完整请求头或用户隐私。

## 5. 状态与失败处理

- 严格区分 `passed / failed / skipped / not_run / unverified`；跳过或未运行不得计为通过。
- 不静默吞异常：捕获后要么记录活动并返回显式失败状态，要么重新抛出；`except Exception: pass` 一律禁止。
- 校验失败优先失败关闭（fail-closed）；允许降级的地方必须写理由并留下记录。
- 重试要幂等或有明确的上限；涉及写文件/发请求的操作先完成校验再提交。

## 6. 规模与可读性

- 新函数建议 ≤ 50 行；新模块建议 ≤ 400 行，超过应拆分（迁入的旧模块暂不强制，但修改时应顺手拆）。
- 一个函数只做一件事；深层嵌套用早返回；公共逻辑抽成函数并加测试。
- 配置与常量命名化，不写魔法数字；阈值从 `RunConfig` 或常量读取。

## 7. 测试编写

- 测试相互独立，按“准备—调用—断言”组织；夹具共享放 `tests/requirement_helpers.py`。
- 用 mock 模型和临时目录；不访问真实 API、不依赖执行顺序。
- 修 bug 先写能复现的失败测试，再修到通过；不得修改断言来迁就实现（除非需求明确变化并在 PR 说明）。
- 关键分支同时覆盖正例与反例（应该被拒绝的输入也要测）。

## 8. 依赖与配置

- 新增依赖先在 Issue 说明用途与替代方案，经组长同意后更新 `pyproject.toml`；不要引入与现有能力重叠的框架。
- 不擅自升级主版本；不提交 `.env`、`data/`、`output/`、缓存与构建产物。
- 修改命令、环境变量或目录结构时同步更新 README 与相关文档。

## 9. 提交前自检

```bash
uv run ruff check .
uv run pytest -q
git status --short   # 确认没有临时文件、密钥、个人日志
```
