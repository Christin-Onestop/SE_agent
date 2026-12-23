# C → D 交接说明：交付层地基与独立验收接口

> 交接方向：C（三·项目实现-编码）→ D（三·项目实现-验收）
> 日期：2026-12-23
> 状态：C 线可独立完成的部分已收尾，交付层 `delivery/` 三个模块为 D 的验收工作铺好地基。

## 1. 一句话结论

C 线已经把"**交付物如何固化、如何复验、如何防篡改**"的地基做好并离线测通。D 接下来的独立验收（T2.4）、RTM（T2.5）、测试冻结（T2.6）、干净目录复验（T3.2）、篡改拦截（T3.3），**直接复用 `delivery/` 的三个模块即可，不需要重新实现清单与哈希逻辑**。

## 2. C 线已交付、D 可直接复用的模块

全部在 `src/se_agent/delivery/`，纯标准库，离线可测，路径安全 fail-closed：

| 模块 | 公开接口 | 用途（D 的哪个任务） |
|---|---|---|
| `manifest.py` | `build_manifest(root)` / `verify_manifest(root)` / `compute_files` / `root_hash` / `ManifestError` | 交付物清单（T2.3 已完成），是复验与篡改拦截的比对基准 |
| `package.py` | `package_directory(src, out)` / `package_zip(src, out_zip)` / `extract_and_verify(zip, out)` / `PackageError` | 导出包与干净目录复验骨架（T3.1，C 已铺），D 的 T3.2 直接接 |
| `coder.py` | `tool_loop(...)` / `apply_patch` / `run_test` / `CoderError` | 工具循环编码（T5.1），供 T4.2 端到端参考 |

依赖方向：`delivery → core` 或纯标准库，**不依赖 `orchestration`**；与编排层 `handoff.py` 的交接包（过程交接，目标 homework3）是互补关系，不重复。

## 3. D 各任务怎么接（直接可用的代码）

### 3.1 T3.2 干净目录复验 + T3.3 篡改拦截

C 线的 `package.extract_and_verify` 已经串好"解压 → 复验清单"的骨架，D 只需包一层 CLI 或命令：

```python
from se_agent.delivery.package import extract_and_verify
from se_agent.delivery.manifest import ManifestError, verify_manifest

# 复验一个 ZIP 导出包到干净目录（篡改/增删/改清单都会抛 ManifestError）
manifest = extract_and_verify("deliver.zip", "clean_dir")

# 或直接复验一个已解压的交付目录
verify_manifest("some_delivery_dir")
```

**篡改拦截的关键约定**：`verify_manifest` 会重算逐文件 SHA-256 与根哈希，任何"改一文件 / 增删文件 / 改清单"都会抛 `ManifestError`。D 的 T3.3 反例测试就是构造这几种篡改，断言它必失败、还原后必通过。

### 3.2 T2.4 独立验收（按规格验收条件生成/执行用例）

D 的独立验收用例应**对照 `examples/specs/campus-study-design.json` 的 6 条验收条件**出题，且**不与 C 同源**。可参考现成的 `tests/test_campus_study_reference.py`（6 例离线用例：数据假设 / 只读浅拷贝 / 接口 200 / 首页 / 路径穿越 404）——注意它是 C 线参考实现的测试，D 应写**自己独立的**验收用例，只把规格当唯一输入。

### 3.3 T2.5 RTM + T2.6 测试冻结

RTM（需求→任务→测试→证据矩阵）与 `test.md` 冻结的**数据模型**尚未实现，是 D 的自研部分。建议落点 `delivery/rtm.py` 与 `delivery/` 测试产物模型，输入用 `parse_design_spec`（`orchestration.contracts`）得到的契约 0.1，把 `requirements[].id` → `tasks[].id` → 测试 → 证据 串成矩阵，并校验覆盖（每条 Must 需求都有对应任务/测试/证据）。

## 4. D 接手前需要知道的关键约定与坑

1. **哈希前缀**：全项目统一 `sha256:<hex>`（带前缀）。注意 `orchestration/handoff.py` 里产物哈希是**裸 hex**（不带前缀），两者别混用；`delivery/` 内一律带前缀。
2. **路径安全**：`delivery/` 各模块都拒绝绝对路径、`..`、反斜杠、盘符；ZIP 解压前会逐条校验成员路径防越界。
3. **manifest 自身被排除**：`compute_files` 生成清单时排除 `manifest.json` 自身，保证确定性；空目录会报错（防止"空交付"伪装"已交付"）。
4. **package.json 顺序坑**（已解决）：`package.py` 会先写 `package.json`（元信息，不含 root_hash）再 `build_manifest`，让清单涵盖它；`root_hash` 以 `manifest.json` 为准。
5. **独立交付脚本导入坑**：`server.py` 用 `from data import ...`，测试用 `importlib` 加载时需把脚本目录加进 `sys.path`（配 `# noqa: E402`）。D 写验收用例加载 C 生成的代码时同理。

## 5. 交接物清单（C 线已完成，供 D 验收靶子）

| 交付物 | 路径 | 说明 |
|---|---|---|
| 交付物清单模块 | `src/se_agent/delivery/manifest.py` | 逐文件 SHA-256 + 根哈希 + 篡改校验 |
| 导出包模块 | `src/se_agent/delivery/package.py` | 目录/ZIP 打包 + 解压复验 |
| 工具循环编码 | `src/se_agent/delivery/coder.py` | 读→改→跑测试（T4.2 参考） |
| 样例参考实现 | `examples/deliverables/campus-study/` | 对照基准规格的 3 模块/2 接口，含 manifest.json |
| 基准样例规格 | `examples/specs/campus-study-design.json` | 6 需求 / 3 模块 / 2 接口（D 出题唯一输入） |
| 端到端预演脚本 | `examples/e2e_dry_run.py` | 离线跑通"规格→代码→清单→复验"全链路 |

## 6. D 接手后的建议顺序

1. 先跑 `uv run pytest tests/test_delivery_manifest.py tests/test_delivery_package.py -q` 熟悉 C 线的地基与测试写法；
2. 做 T3.2：基于 `extract_and_verify` 写 `delivery/verify.py` + CLI（`verify` 子命令），先命令行跑通；
3. 做 T3.3：构造篡改反例（改一文件/改测试/改期望），断言必失败、还原必通过；
4. 再做 T2.4 独立验收（对照 6 条验收条件，不与 C 同源）、T2.5 RTM、T2.6 测试冻结。

> 提醒：按协作规范，C 的 PR 由 D 审、D 的 PR 由 A 审；`delivery/` 是 C、D 共享目录，改共享文件前先在 Issue/PR 留言对齐，避免冲突。
