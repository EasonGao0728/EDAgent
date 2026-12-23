# EDA-PD-08：中期成果总包（知识库资产、可复现工作台演示、实验总报告与专利交底书初稿）

> 负责人：汤彬武（4. 物理设计与知识库） ｜ 计划截止：`2027-03-15` ｜ 状态：**100% 完成**（`2026-12-23` 真机收官：上游 7 模块 **`135` 份文件**零篡改校验通过，现役已核验知识库达 **`122 / 120` 条**）

## 目录结构
- `schemas/midterm_asset_manifest_v1.schema.json`：中期资产总包 Draft 2020-12 Schema
- `data/kb_expansion_m4_static_v1.json` & `data/kb_expansion_m4_source_registry.json`：M4 独立静态知识库扩展批次（**`+36` 条**实证条目，26 处本地文件 LF-SHA-256 校验通过，不改动冻结的 `EDA-PD-03` 48 条基线）
- `data/kb_assets_consolidated_v1.json`：只读汇总现役 **`122 / 120` 条**已核验活跃知识条目（`48` 条 PD-03 静态 + `36` 条 M4 静扩 + `2` 条 PD-06 Demo + **`36` 条 PD-06 真机扫描沉淀**；0 重复、0 留出集泄漏、`remaining_gap=0`）
- `data/midterm_asset_manifest_v1.json`：上游 7 模块 **`135` 份文件**实时 SHA-256 审计结果与全链路核心指标汇总
- `src/{kb_m4_expansion,asset_packager,workbench_demo,showcase_renderer,export_office_docs}.py`：M4 扩展校验回归器、资产打包器、四幕演示引擎、离线 HTML 渲染器与动态 `.docx`/`.pptx` 导出器
- `docs/EDA-PD-08_专利交底书初稿_证据门控双层Reflexion版图规划系统.{md,docx}`：CNIPA 规范国家发明专利技术交底书初稿（v1.2，Markdown + Word 正式排版版，含 3 幅 Mermaid 图与 10 项权利要求构想）
- `docs/EDA-PD-08_中期答辩PPT大纲与演示台词.md` & `docs/EDA-PD-08_中期答辩演示文稿_物理设计与知识库.pptx`：12 页 16:9 正式答辩演示文稿（含演讲者备注）、2.5 分钟演练台词与 8 题评委 Q&A 防御库
- `reports/kb_m4_regression_eval_v1.json`、`reports/workbench_demo_transcript.json`、`reports/midterm_workbench_showcase.html`、`reports/EDA-PD-08_中期实验总报告_物理设计与知识库.md`、`reports/EDA-PD-08_验收记录.md`、`reports/SHA256SUMS.txt`
- `tests/test_pd08_midterm_bundle.py` & `scripts/run_all.py`：全链路自动化单测（7/7）与一键复现入口

## 一键复现与演示打开方式
```powershell
cd D:\YT\SRTP-EDA\EDA-PD-08
py -3 -B .\scripts\run_all.py
```
运行后可直接用浏览器离线打开 `D:\YT\SRTP-EDA\EDA-PD-08\reports\midterm_workbench_showcase.html` 进行中期答辩工作台现场演示。
