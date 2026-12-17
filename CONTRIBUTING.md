# 贡献指南

完整协作规则见 [docs/05-collaboration.md](docs/05-collaboration.md)，编码规范见 [docs/08-coding-standards.md](docs/08-coding-standards.md)。

## 最短流程

1. 从最新 `main` 切分支：`feat/<模块>-<短名>`、`fix/<模块>-<短名>` 或 `docs/<短名>`。
2. 只改自己负责的范围；跨模块改动先沟通并在 PR 里说明。
3. 本地运行 `uv run ruff check .` 和 `uv run pytest -q`，必须通过。
4. 提 PR：按 `.github/PULL_REQUEST_TEMPLATE.md` 填写，附验收证据与 AI 使用声明。
5. 至少 1 名评审人 Approve 且 CI 通过后合并；**禁止合并自己的 PR**。

## 提交信息

`type(scope): 说明`，例如 `feat(requirements): 增加策略分配校验`、`docs(team): 补充周会纪要`。

## 三条底线

- 不提交密钥、`.env`、`data/` 与个人运行日志。
- 不用默认值或模型自评伪装“通过”。
- 改代码就同步改对应文档与测试。
