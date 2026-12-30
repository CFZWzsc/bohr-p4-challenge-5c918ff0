# 作品提交说明：LitMesh PRISMA 2020 跨库系统检索与归并引擎

## 好任务

在循证综述与前沿技术追踪实践中，研究者必须同时检索 PubMed、Embase、Scopus、Web of Science、Cochrane/CENTRAL、arXiv、Crossref 及 EuropePMC 等多套学术平台。这些平台不仅在检索语法上差异悬殊（如受控主题词标签、邻近算子与时间窗过滤互不兼容），而且元数据字段粒度、文献唯一标识、预印本与正式期刊版本关系以及摘要完备度均存在系统性鸿沟。传统手工拼表或直接将同一检索串复制到各库运行，极易诱发三类隐蔽失真：其一，语法失配或括号失衡造成隐性漏检；其二，重复文献漏并或不同体系论文被误并，导致 PRISMA 筛选计数无法闭环；其三，出版年冲突、文献撤稿及某库限流未导出被悄然掩盖，使下游结论失去可复核性。本课题聚焦本地多库导出快照条件下的查询方言转译、确定性去重归并、PRISMA 2020 流程核算与异常透明披露，切中科研信息整合的真实工程瓶颈。

## 好作品

本作品以纯 Python 标准库（兼容 3.10+）全新构建了模块化离线检索审计引擎 **`LitMesh PRISMA Federator (v3.0)`**，目录清晰划分为 `scripts/run_skill.py` 与 `scripts/litmesh/` 五个职责解耦模块（`models.py`、`dialects.py`、`harvester.py`、`reconciler.py`、`deliverables.py`），并配套声明式配置资产 `assets/dialect_registry.json` 与 `assets/contract_routing.json`。核心设计亮点包括：

1. **四轮收敛架构与首轮完整交付 (`run` -> `brief.md` -> 可选 `agent_overlay.json` -> `finalize --autofix`)**：
   - 首轮运行单条 `run` 命令即可跨四种输入目录拓扑（`/input/case.json`、`/input/input.json`、嵌套 `environment/cases/*/input.json` 以及显式 `--case` 参数）完成全量解析与核算，一次性输出已压缩（严格不超过 `18.5 KB`）、状态完备、动态对齐 `output_contract` 全部根键且携带零省略号原文短引的 `result.json`，同时落盘全部伴生交付物与精炼简报 `/app/work/brief.md`（不超过 `4.5 KB`）。
   - 第四轮 `finalize --autofix` 采用非破坏式融合策略：当 `/app/work/agent_overlay.json` 缺失、为空或 JSON 损坏时，完整保留首轮 `result.json` 与全部伴生文件；当叠加文件合法时，逐条核验引文原文归属、阻断字符串覆写结构化字典/列表契约槽、保留既有不确定性条目并自动重算 PRISMA 流程闭环，同时将任何宿主机路径净化为容器规范路径。
2. **布尔语法抽象语法树与八库方言转译 (`dialects.py`)**：
   - 按 `NOT > PROX > AND > OR` 优先级递归解析检索表达式，核验括号配平与双引号转义，自动识别跨库非原生算子泄漏及原样复制行为，并为 PubMed、Embase、Scopus、Web of Science、Cochrane/CENTRAL、arXiv、Crossref 与 EuropePMC 生成括号配平的规范译式。
3. **并查集确定性去重、冲突留痕与 PRISMA 2020 流程台账 (`reconciler.py`)**：
   - 基于确定性并查集实现三层去重（强标识符精确归并、预印本至期刊版本关联、规范化标题/首作者/年份模糊匹配），内置标题一致性下限、双正式 DOI 非传递隔离与化学/实验对立词屏障（如 `lead/tin`、`anode/cathode`、`acidic/alkaline`、`in vitro/in vivo`），边界样本统一转入 `manual_arbitration_queue`。
   - 严格区分 `reported`、`not_reported`、`unknown` 与 `source_conflict` 四态语义，保留跨库年份与期刊冲突双值；以结构化排除代码（`E_DUP`/`E_RET`/`E_META`/`E_POP` 等）输出算术严格闭合的 PRISMA 2020 台账，并将限流或未导出库移出两两 Jaccard/Szymkiewicz-Simpson 分母。
4. **全套可复核伴生交付物**：
   - 同步产出 `result.json`、`search-strategy-report.md`、`federated-search-report.md`、`federated-queries.json`、`dedup-overlap-matrix.csv`、`merged-candidates.csv`、`prisma-flow-ledger.json`、`run-review.md`、`anomaly-report.json` 及契约动态声明的路径文件，所有数据严格限于 `/input` 本地快照，绝不宣称远程实时查询或虚构外部文献。

## 好效果

我们在离线环境对本作品执行了系统化静态审计、多拓扑功能回归与三态健壮性测试（所有正式多案例对照测评均由赛事平台统一执行，本说明不含任何推测分数）：

- **内建自检全项通过**：`run_skill.py --selftest` 覆盖四种输入拓扑、八库语法转译与括号配平、并查集跨库去重及对立词防误并、撤稿文献 `E_RET` 筛选隔离、PRISMA 2020 算术闭环、`finalize --autofix` 在缺失/损坏/合法/尝试类型覆写叠加文件下的无损表现，以及缺输入与空契约优雅降级，全部检查项一次通过。
- **静态规范与多态冒烟验证**：通过单包静态校验（零字节码残留、零未受保护可选依赖导入、零宿主机路径泄漏、零语法或未定义标识符告警）与正常/缺失/空输入三态冒烟测试，首轮输出恒定控制在 `18.5 KB` 紧凑上限内并完整覆盖动态契约根键。
- **可复用科研工程沉淀**：项目内置独立的钙钛矿-硅叠层太阳电池封装合成演示数据集（`examples/demo-case/`）、八库语法注册表及契约语义路由配置，便于研究者直接复用并扩展至其他学科的系统综述与跨库查新场景。
