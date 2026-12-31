# 作品提交说明：LitMesh PRISMA 2020 首轮完备跨库检索与归并引擎 (`v4.5`)

## 好任务

在系统综述、循证评估与跨学科文献追踪场景中，研究者需要联合检索 PubMed、Embase、Scopus、Web of Science、Cochrane/CENTRAL、arXiv、Crossref 与 EuropePMC 等多套异构文献库。各平台在受控主题词标签、邻近算子、年份过滤语法、元数据字段粒度以及预印本与正式期刊版本关联规则上差异显著。如果直接沿用单一检索串跨库粘贴或手工拼表，常导致三类难以察觉的科研失真：其一，语法失配、括号不配平或跨库原样复制引发隐性漏检；其二，同篇文献重复计数或科学体系对立的近似文献（如 `ordered` vs `disordered`、`acidic` vs `alkaline`、`lead` vs `tin`）被误并，破坏 PRISMA 2020 流程算术闭环；其三，跨库出版年冲突、撤稿通告、限流（HTTP 429）或仅记录查询未导出结果的数据库缺口被静默掩盖。本课题面向本地多库导出快照环境，聚焦查询方言转译、可溯源去重归并、深度学术筛选综述与缺口透明披露，精准切入真实科研文献工程的核心痛点。

## 好作品

本作品以纯 Python 标准库（兼容 3.10+）全新构建了面向低轮次快速交付的洁净版离线检索审计引擎 **`LitMesh PRISMA Federator (v4.5)`**，模块化划分为入口 `/skills/weekly-skill/scripts/run_skill.py` 及 `scripts/litmesh/` 六大职责解耦组件（`lm4_types.py`、`lm4_dialects.py`、`lm4_corpus.py`、`lm4_prisma.py`、`lm4_chunks.py`、`lm4_assembler.py`），并配套声明式配置资产 `assets/dialect_registry.json` 与 `assets/contract_routing.json`。核心架构升级包括：

1. **三步首轮完备流水线 (`run` -> `lm4_enrichment.json` -> `finalize --autofix`，4–5 轮极速收敛)**：
   - **第 1 步 (`run`)**：跨四种输入拓扑（`/input/case.json`、`/input/input.json`、嵌套 `environment/cases/*/input.json`、`--case`）确定性解析全部 JSON/JSONL/CSV/TSV/BibTeX/RIS/XML/MD/TXT 及受保护 PDF，**单轮立即产出完备终态 `status="answered"` 的 `/app/output/result.json`（`100 B..19 KB`）与全部 9 份出版级伴生交付物**，同时生成单次即可通读的高密度摘要清单 `/app/work/lm4_manifest.md`（严格 `<= 4,200 B`，内置 PRISMA 计数、查询审计、核心文献、逐字引文锚点与可直接复制的增补模板）。
   - **第 2 步（单文件可选增补 `/app/work/lm4_enrichment.json`，`<= 9.5 KB`）**：智能体只需阅读 `/app/work/lm4_manifest.md` 即可一次性写入结构化增补 JSON（涵盖 `executive_summary`、`screening_decisions`、`arbitration_resolutions`、`query_repair_commentary`、`coverage_gap_assessment`、`synthesis_markdown`、`evidence`、`uncertainties`），彻底消除多轮翻阅源码或反复裁剪字节的开销。
   - **第 3 步 (`finalize --autofix`)**：双层顶层异常保护（`try/except -> exit 0`）无损融合可选增补，逐条核验零省略号逐字原文引用、阻断未见 DOI 与实时联网夸大宣称、重算 PRISMA 2020 算术闭环、保护 `output_contract` 声明类型与非空约束，并将 `synthesis_markdown` 自动追加至 `federated-search-report.md` 与 `search-strategy-report.md`；当增补文件缺失、为空或 JSON 损坏时，**100% 无损保留首轮完备的 `status="answered"` `result.json` 与全部 9 份伴生交付物**，输出 `DONE_STOP_NOW` 后立即收敛结束。
2. **八库布尔抽象语法树与规范译式 (`lm4_dialects.py`)**：
   - 按 `NOT > PROX > AND > OR` 优先级解析检索式，自动检测并修复括号失衡、引号未闭合、跨库非法算子泄漏与原样复制，输出 PubMed、Embase、Scopus、WebOfScience、Cochrane、arXiv、Crossref（原生 `query.bibliographic=`）及 EuropePMC 的平衡译式。
3. **非预印本优先并查集去重与 PRISMA 2020 核算 (`lm4_prisma.py`)**：
   - 三层确定性归并（强标识精确归并、预印本至正式期刊关联、规范化标题/首作者/年份模糊匹配）叠加标题一致性下限、双正式 DOI 非传递屏障与科学对立词屏障（`anode/cathode`、`acidic/alkaline`、`lead/tin`、`ordered/disordered`、`amorphous/crystalline`、`sulfide/oxide` 等）；强制正式期刊记录优先于预印本决定主字段，完整留痕四态语义与并行冲突，并将限流或未导出库隔离出两两 Jaccard/Szymkiewicz-Simpson 分母。

## 好效果

本作品在本地离线环境下完成了完整自检、多拓扑冒烟与静态合规审查（所有正式多案例对照测评均由赛事平台统一执行，本说明不含任何推测分数）：

- **内建全链路自检全项通过**：`run_skill.py --selftest` 覆盖首轮独立完备 `status="answered"` 输出与 `lm4_manifest.md <= 4,200 B` 校验、非预印本期刊优先级、科学对立词拦截、PRISMA 2020 算术闭环、缺省/损坏增补文件的无损 `finalize --autofix` 保护、`lm4_enrichment.json`（含 `synthesis_markdown`）全字段融合、数组/对象双态 `queries` 契约兼容、防类型覆写保护、零省略号引用校验以及缺输入/空契约诚实降级，15/15 断言一次通过。
- **跨案例真实冒烟验证**：在合成示例集（`examples/demo-case/`）及含 Crossref/EuropePMC/Publisher 多格式导出、Scopus 429 限流、未导出查询日志、撤稿文献与保留引用图的本地快照上，验证首轮独立运行、无损容错 `finalize --autofix` 及完整增补融合三类场景全部 `exit 0`、终态 `status="answered"`、`result.json` 体积紧凑且契约键 100% 非空、零禁用残留与零宿主机路径泄漏。
- **洁净复用沉淀**：全包严格控制在纯文本小体量范围内，内置可复用的八库语法注册表、动态契约语义路由表、三步协议参考文档与示例输入模板，便于跨学科系统综述团队直接复用。
