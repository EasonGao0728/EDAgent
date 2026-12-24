"""Export formal 12-slide 16:9 midterm defense PowerPoint (.pptx) for EDA-PD-08 (stdlib only).

Note: Pre-filing patent technical disclosure export is intentionally omitted from the public repository
to preserve patent novelty prior to formal CNIPA filing.
"""
from __future__ import annotations

import json
import zipfile
from pathlib import Path
from typing import Any
from xml.sax import saxutils

ROOT = Path(__file__).resolve().parents[1]

def _x(text: str) -> str:
    return saxutils.escape(text)


def _slide_xml(
    title: str,
    subtitle: str,
    bullets: list[str],
    page_num: int,
    total_pages: int,
    badge: str = "",
    has_image: bool = False,
) -> str:
    font_sz = "1320" if has_image else "1650"
    bullet_paras = []
    for item in bullets:
        bullet_paras.append(
            f"""<a:p>
              <a:pPr lvl="0" marL="240000" indent="-240000" spcBef="8000" spcAft="5000">
                <a:buFont typeface="Arial"/>
                <a:buChar char="▪"/>
              </a:pPr>
              <a:r>
                <a:rPr lang="zh-CN" sz="{font_sz}" dirty="0">
                  <a:solidFill><a:srgbClr val="1E293B"/></a:solidFill>
                  <a:latin typeface="Microsoft YaHei"/>
                  <a:ea typeface="Microsoft YaHei"/>
                </a:rPr>
                <a:t>{_x(item)}</a:t>
              </a:r>
            </a:p>"""
        )
    bullets_block = "\n".join(bullet_paras)
    body_cx = "5250000" if has_image else "11292000"
    body_x = "420000" if has_image else "450000"
    pic_xml = ""
    if has_image:
        pic_xml = """
      <p:pic>
        <p:nvPicPr>
          <p:cNvPr id="8" name="DefenseFigure"/>
          <p:cNvPicPr><a:picLocks noChangeAspect="1"/></p:cNvPicPr>
          <p:nvPr/>
        </p:nvPicPr>
        <p:blipFill>
          <a:blip r:embed="rId3"/>
          <a:stretch><a:fillRect/></a:stretch>
        </p:blipFill>
        <p:spPr>
          <a:xfrm><a:off x="5820000" y="2080000"/><a:ext cx="6050000" cy="3479000"/></a:xfrm>
          <a:prstGeom prst="rect"><a:avLst/></a:prstGeom>
          <a:ln w="9525"><a:solidFill><a:srgbClr val="CBD5E1"/></a:solidFill></a:ln>
        </p:spPr>
      </p:pic>"""
    badge_xml = ""
    if badge:
        badge_xml = f"""
        <p:sp>
          <p:nvSpPr><p:cNvPr id="6" name="Badge"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr>
          <p:spPr>
            <a:xfrm><a:off x="8950000" y="340000"/><a:ext cx="2820000" cy="460000"/></a:xfrm>
            <a:prstGeom prst="roundRect"><a:avLst/></a:prstGeom>
            <a:solidFill><a:srgbClr val="0284C7"/></a:solidFill>
          </p:spPr>
          <p:txBody>
            <a:bodyPr anchor="ctr"/>
            <a:lstStyle/>
            <a:p>
              <a:pPr algn="ctr"/>
              <a:r>
                <a:rPr lang="zh-CN" sz="1300" b="1" dirty="0">
                  <a:solidFill><a:srgbClr val="FFFFFF"/></a:solidFill>
                  <a:latin typeface="Microsoft YaHei"/><a:ea typeface="Microsoft YaHei"/>
                </a:rPr>
                <a:t>{_x(badge)}</a:t>
              </a:r>
            </a:p>
          </p:txBody>
        </p:sp>"""

    return f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<p:sld xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"
       xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"
       xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">
  <p:cSld>
    <p:bg><p:bgPr><a:solidFill><a:srgbClr val="F8FAFC"/></a:solidFill><a:effectLst/></p:bgPr></p:bg>
    <p:spTree>
      <p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>
      <p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>
      <p:sp>
        <p:nvSpPr><p:cNvPr id="2" name="HeaderBar"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr>
        <p:spPr>
          <a:xfrm><a:off x="0" y="0"/><a:ext cx="12192000" cy="1180000"/></a:xfrm>
          <a:prstGeom prst="rect"><a:avLst/></a:prstGeom>
          <a:solidFill><a:srgbClr val="0F172A"/></a:solidFill>
        </p:spPr>
        <p:txBody><a:bodyPr/><a:lstStyle/><a:p/></p:txBody>
      </p:sp>
      <p:sp>
        <p:nvSpPr><p:cNvPr id="3" name="AccentStripe"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr>
        <p:spPr>
          <a:xfrm><a:off x="0" y="1180000"/><a:ext cx="12192000" cy="55000"/></a:xfrm>
          <a:prstGeom prst="rect"><a:avLst/></a:prstGeom>
          <a:solidFill><a:srgbClr val="0284C7"/></a:solidFill>
        </p:spPr>
        <p:txBody><a:bodyPr/><a:lstStyle/><a:p/></p:txBody>
      </p:sp>
      <p:sp>
        <p:nvSpPr><p:cNvPr id="4" name="TitleText"/><p:cNvSpPr txBox="1"/><p:nvPr/></p:nvSpPr>
        <p:spPr><a:xfrm><a:off x="450000" y="180000"/><a:ext cx="8350000" cy="880000"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr>
        <p:txBody>
          <a:bodyPr/>
          <a:lstStyle/>
          <a:p>
            <a:r>
              <a:rPr lang="zh-CN" sz="2400" b="1" dirty="0">
                <a:solidFill><a:srgbClr val="FFFFFF"/></a:solidFill>
                <a:latin typeface="Microsoft YaHei"/><a:ea typeface="Microsoft YaHei"/>
              </a:rPr>
              <a:t>{_x(title)}</a:t>
            </a:r>
          </a:p>
          <a:p>
            <a:pPr spcBef="4000"/>
            <a:r>
              <a:rPr lang="zh-CN" sz="1300" dirty="0">
                <a:solidFill><a:srgbClr val="94A3B8"/></a:solidFill>
                <a:latin typeface="Microsoft YaHei"/><a:ea typeface="Microsoft YaHei"/>
              </a:rPr>
              <a:t>{_x(subtitle)}</a:t>
            </a:r>
          </a:p>
        </p:txBody>
      </p:sp>
      {badge_xml}
      <p:sp>
        <p:nvSpPr><p:cNvPr id="5" name="BodyCard"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr>
        <p:spPr>
          <a:xfrm><a:off x="{body_x}" y="1480000"/><a:ext cx="{body_cx}" cy="4720000"/></a:xfrm>
          <a:prstGeom prst="roundRect"><a:avLst/></a:prstGeom>
          <a:solidFill><a:srgbClr val="FFFFFF"/></a:solidFill>
          <a:ln w="12700"><a:solidFill><a:srgbClr val="CBD5E1"/></a:solidFill></a:ln>
        </p:spPr>
        <p:txBody>
          <a:bodyPr lIns="220000" tIns="200000" rIns="220000" bIns="180000" wrap="square"/>
          <a:lstStyle/>
          {bullets_block}
        </p:txBody>
      </p:sp>
      {pic_xml}
      <p:sp>
        <p:nvSpPr><p:cNvPr id="7" name="Footer"/><p:cNvSpPr txBox="1"/><p:nvPr/></p:nvSpPr>
        <p:spPr><a:xfrm><a:off x="450000" y="6360000"/><a:ext cx="11292000" cy="340000"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr>
        <p:txBody>
          <a:bodyPr/>
          <a:lstStyle/>
          <a:p>
            <a:r>
              <a:rPr lang="zh-CN" sz="1100" dirty="0">
                <a:solidFill><a:srgbClr val="64748B"/></a:solidFill>
                <a:latin typeface="Microsoft YaHei"/><a:ea typeface="Microsoft YaHei"/>
              </a:rPr>
              <a:t>{_x(f"东南大学国家级 SRTP · 4. 物理设计与知识库（汤彬武）  |  EDA-PD-01 ~ EDA-PD-08 中期答辩  |  第 {page_num} / {total_pages} 页")}</a:t>
            </a:r>
          </a:p>
        </p:txBody>
      </p:sp>
    </p:spTree>
  </p:cSld>
  <p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr>
</p:sld>"""


def _notes_xml(notes_text: str) -> str:
    return f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<p:notes xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"
         xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"
         xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">
  <p:cSld>
    <p:spTree>
      <p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>
      <p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>
      <p:sp>
        <p:nvSpPr><p:cNvPr id="2" name="NotesText"/><p:cNvSpPr txBox="1"/><p:nvPr/></p:nvSpPr>
        <p:spPr><a:xfrm><a:off x="685800" y="1371600"/><a:ext cx="5486400" cy="4572000"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr>
        <p:txBody>
          <a:bodyPr/>
          <a:lstStyle/>
          <a:p><a:r><a:rPr lang="zh-CN" sz="1200"/><a:t>{_x(notes_text)}</a:t></a:r></a:p>
        </p:txBody>
      </p:sp>
    </p:spTree>
  </p:cSld>
  <p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr>
</p:notes>"""


def build_midterm_pptx(
    out_path: Path,
    kb_total: int = 122,
    upstream_files: int = 140,
    freeze_short: str = "e1f939b9776a",
) -> Path:
    """Build valid 12-slide 16:9 OOXML .pptx with 6 embedded PNG figures and speaker notes (stdlib only)."""
    fig_dir = ROOT / "docs/figures"
    slides_spec: list[dict[str, Any]] = [
        {
            "title": "数字芯片版图规划智能体 · 物理设计与知识库",
            "subtitle": "东南大学国家级 SRTP 中期答辩 ｜ 汇报人：汤彬武（4. 物理设计与知识库板块）",
            "badge": "中期成果总包",
            "bullets": [
                "板块核心定位：连接芯片后端物理专家经验与主布局 Agent / Tool Maker / 受控宿主的桥梁",
                "四大工程底线准则：01 可追溯、02 可拒答、03 不越界、04 可沉淀",
                "三大答辩核心创新：证据门控双层 Reflexion、ModelSpec 形式化规则库、实测驱动多阶段早停",
                f"当前工程交付：EDA-PD-01 ~ EDA-PD-08 全线落地，上游 {upstream_files} 份文件 SHA-256 100% 核验通过，现役实证知识库 {kb_total} / 120 条",
            ],
            "notes": "开场 25 秒点明板块定位、四大工程准则与整体进展。",
        },
        {
            "title": "问题背景：LLM 智能体做芯片宏布局的四大工程卡点",
            "subtitle": "为什么不能直接套用通用 RAG 与普通 Reflexion？",
            "badge": "痛点剖析",
            "bullets": [
                "痛点 1 · 反思幻觉污染库：大模型直接总结写库缺少物理引擎复算，易将错误归因或 L1 推测当成 L3 事实沉淀",
                "痛点 2 · 经验非形式化与静默放松：口头约束缺少整数 DBU 量纲校验，多目标冲突时容易偷偷放宽硬约束谎报成功",
                "痛点 3 · 版本漂移与越界误召回：不同工艺（Nangate45/Sky130）与 iEDA 版本的旧规则被相似度误召回",
                "痛点 4 · 无效后端长跑与评测泄漏：高危原核盲跑数小时详布（3.16h / 149,846 DRC）；同一芯片变体易造成留出集泄漏",
            ],
            "notes": "用真实后端痛点引出受控宿主架构的必要性。",
        },
        {
            "title": "总体架构：推理侧与受控宿主验证侧权限分离",
            "subtitle": "EDA-PD-01 ~ EDA-PD-08 八模块端到端工程闭环",
            "badge": "系统架构",
            "figure": "fig1_architecture.png",
            "bullets": [
                "输入与契约底座（PD-01 / PD-02）：4 含宏基线 2x 复算与 E4 三层回读 + 3 套 Draft 2020-12 契约 Schema（10/10 单测）",
                "检索与规则核心（PD-03 / PD-04）：双语版本门控检索 + 19 条带量纲 ModelSpec 规则与整数 DBU 独立检查器",
                "效率与演化闭环（PD-05 / PD-06）：36/36 真机扫描与 ES-03b v2 早停 + 8 重证据门控双层 Reflexion",
                "隔离评测与交付（PD-07 / PD-08）：按 RTL 家族两层冻结留出集、配对统计脚手架与四幕离线工作台演示",
            ],
            "notes": "强调大模型仅具候选提出权，所有几何验收与入库准入均由受控宿主裁决。",
        },
        {
            "title": "物理家底摸排（EDA-PD-01）：4 大含宏基准真实边界",
            "subtitle": "40/40 阶段矩阵（37 格绑服务器 SHA-256），E4-L2 原生回读 3/3 PASS",
            "badge": "PD-01 实测",
            "figure": "fig2_macro_ratio_baselines.png",
            "bullets": [
                "tinyram（Nangate45, 2 宏, 17.75%）：唯一在线贯通 17 阶段含宏基线，原生 DRC 1,041",
                "sky130_sram_pair（Sky130, 2 宏）：稳定至 Placement DEF，越级请求明确阻断（BLK-01）",
                "swerv_nangate45（3 宏, 47.42%）：触发 11,363.61 s 详布长尾与 149,846 DRC（BLK-04/05）",
                "bp_fe（11 宏）：原核 47.24% 致 iMP 失败；1.6x 扩核降至 18.43% 过合法化，详布 5,400 s 超时",
            ],
            "notes": "诚实呈现 4 个基准的真实可运行边界及 E4-L2 3/3 PASS（real_diff=0, eq_xfm=0）。",
        },
        {
            "title": "创新点 1（前段）：可追溯、可拒答、版本门控知识库",
            "subtitle": "EDA-PD-03（48）+ M4 静扩（36）+ Reflexion（2 Demo + 36 真机）",
            "badge": f"现役 {kb_total} 条",
            "figure": "fig3_kb_retrieval_and_composition.png",
            "bullets": [
                "7 维元数据过滤 + 双语术语归一化 BM25 + Fail-Closed 版本拦截 + IDF 覆盖率拒答门控",
                "76 题评测（vs PD-02 朴素基线）：R@3=1.00（+7.84 pp）、H@1=1.00、no_match=1.00（15/15）",
                "核心突破：版本拦截率 10% → 100%（+90.0 pp），引用可回溯率 100%（84/84）",
                f"叠加后 {kb_total} 条全库在 76 题评测仍保持 R@3=1.00 / no_match=1.00 / 版本拦截=100% 零退化",
            ],
            "notes": "重点突出版本拦截 +90 pp 和 122/120 条零凑数、零退化。",
        },
        {
            "title": "创新点 2：ModelSpec 形式化规则库与零放松检查器",
            "subtitle": "EDA-PD-04 · 19 条带量纲规则（14 硬约束 + 1 软偏好 + 4 目标）",
            "badge": "11/11 零放松",
            "bullets": [
                "整数 DBU 零容差校验 + O(N log N) 扫描线重叠检测 + LEF/DEF 8 朝向（N/S/E/W/FN/FS/FE/FW）精确引脚坐标变换",
                "tinyram/final.def（6,004 实例）原生一致性 100%，并额外检出基线 3.9425 um 窄缝与 552 次 4.0 um halo 侵入",
                "11 类静态冲突对抗用例全部返回 ABORT_SPEC_CONFLICT、conflict_policy_enforced=true，彻底杜绝静默放松硬约束",
                "严格按 L0/L1/L2/L3 声明支持指标，低层级请求详布 DRC/时序强制拒答 unsupported_metric 并保持 null",
            ],
            "notes": "解释如何把工程师口头经验转化为 Tool Maker 可消费、宿主可重算的形式化契约。",
        },
        {
            "title": "创新点 3：36/36 真机扫描与 ES-03b (v2) 早停判据",
            "subtitle": "EDA-PD-05 · PASS=33 / ABORT=2 / FAIL=1（352.68 s，~/pd01=66 MB）",
            "badge": "召回 1.00 / FSR 0",
            "figure": "fig4_pd05_overflow_and_halo.png",
            "bullets": [
                "PD-01 N=5 历史全流程：v1/v2 均 FSR=0.0、召回 1.0、节时 11,401.61 s（95.61%）",
                "PD-05 N=36 真机扫描：SWP-031 在 iPL 第 380 轮发散（Overflow=0.12952 > 0.10）",
                "独立候选 ES-03b (v2)：召回 0.6667 → 1.0000，全部 33 组 PASS ≤ 0.0999433（FSR=0.0）",
                "实测揭示 31/32 组 halo>0 运行存在标准单元侵入（4–1,067 处），诚实记 placement 节时 0.0 s",
            ],
            "notes": "说明冻结 v1 不变，通过 34 份 run.log 实证敏感性并严格诚实标注 placement 阶段节时边界。",
        },
        {
            "title": "创新点 1（闭环）：证据门控双层 Reflexion 系统",
            "subtitle": "EDA-PD-06 · 1:1 兼容 decision-context.mjs + 8 重宿主准入门禁",
            "badge": "122/120 入库",
            "figure": "fig5_reflexion_8gates.png",
            "bullets": [
                "短期层按任务 scope 隔离，恒标 unverified，跨任务可见数 = 0",
                "10 类对抗攻击 10/10 拦截（未复核入库 = 0）；沉淀 KB-RFL-001/002 后新任务 Top-1 命中",
                "真机 36/36 批量准入（admitted=36, rejected=0, duplicates=0），达 122/120 条",
                "质量审计修复 KB-SWP-031 放置收敛误归因并补齐 31 条 halo 侵入提示",
            ],
            "notes": "强调这是发明专利最核心的技术壁垒：把 LLM 降权为受物理宿主校验的候选提出者。",
        },
        {
            "title": "现场实演：答辩工作台四幕端到端可复现演示",
            "subtitle": "离线零外链 HTML 面板（midterm_workbench_showcase.html）+ 一键脚本实跑 4/4 PASS",
            "badge": "4/4 实时 PASS",
            "bullets": [
                "Scene-01（可追溯检索与双拒答）：KB-LIT-002 Top-1 命中 + legacy 版本 incompatible_version + 3D TSV 越界 no_match",
                "Scene-02（避开历史失败与早停）：swerv 召回 KB-FAIL-002 + ABORT_SPEC_CONFLICT 零放松 + ES-01 节时 11,363.61 s + 1.25x 扩核 PASS",
                "Scene-03（双层 Reflexion 闭环）：短期隔离 0 泄漏 + 未复核/ariane133_holdout 攻击拦截 + KB-RFL-002 沉淀后 Task C Top-1 命中",
                f"Scene-04（留出集防泄漏锁校验）：9 份基线文件 SHA-256 零漂移（{freeze_short}），诚实区分冒烟验证与待跑 LLM 真机消融",
            ],
            "notes": "此处切屏打开 midterm_workbench_showcase.html 或终端执行 run_all.py 进行 2.5 分钟现场演示。",
        },
        {
            "title": "学术严谨性：RTL 家族留出集隔离与三组消融架构",
            "subtitle": f"EDA-PD-07 · 冻结锁 {freeze_short} 零漂移，扩展审计 0 泄漏",
            "badge": "0 留出泄漏",
            "figure": "fig6_holdout_and_arms.png",
            "bullets": [
                "两层隔离：Tier-A（ariane133/136 严格未见）与 Tier-B（bp_* 同族跨规模，因开发期触达 bp_fe）",
                "变体去重与反回流：36 个留出别名 100% 被 PD-06 Gate 3 拦截，真机扫描/Overlay 0 泄漏",
                "三组开关（G0/G1/G2）：同模型/工具/预算/层级/配对种子/repeats>=3，54 集执行计划就绪",
                "统计完备：右删失惩罚、精确符号翻转置换检验、Bootstrap 95% CI、Holm 校正（10/10 单测）",
            ],
            "notes": "回应评委最关心的泛化可信度、家族泄漏与小样本统计显著性问题。",
        },
        {
            "title": "诚实边界披露与仅余 2 项跨板块协同收尾",
            "subtitle": "2026-12-23 真机收官后现状（/home 206 GB，active iEDA=0）",
            "badge": "透明路线图",
            "bullets": [
                f"已达成里程碑：E4-L2 3/3 PASS、PD-05 36/36 + ES-03b v2、PD-06 122/120 条、PD-08 {upstream_files} 份上游校验全通",
                "PD-07 外部客观前提：office 服务端当前无 LLM API Key 环境变量；$SR/cases/ibench 尚无 ariane133/136 与 bp_* import.def",
                "仅余 2 项跨板块协同：① 高熙辰评审合入 PR #4 并签认 EDA-PD-02 5 项接口；② 联合配置 LLM 与留出集跑通三组消融",
                "诚实口径承诺：严守 L0-L3 边界，PD-07 离线冒烟数据显式标注 SIMULATED_DRY_RUN_SMOKE_ONLY",
            ],
            "notes": "主动坦诚剩余两项跨板块外部依赖，绝不虚报 LLM 消融结果。",
        },
        {
            "title": "中期成果清单与跨板块协作总结",
            "subtitle": "零第三方依赖可复现资产 + 6 图嵌装 12 页答辩 PPTX + EDA-PD-Bridge 双端联调",
            "badge": "欢迎各位评委指正",
            "bullets": [
                f"工程资产：EDA-PD-01 ~ EDA-PD-08 与 EDA-PD-Bridge 全线零第三方依赖、一键复现、{upstream_files} 份上游文件 SHA-256 可追溯",
                f"核心指标：现役实证知识库 {kb_total}/120 条、19 条 ModelSpec 规则、版本拦截 100%、10/10 对抗拦截、0 留出泄漏",
                "跨板块赋能：Python 7/7 + Node.js ESM 6/6 零侵入桥接，已接入 EDAgent macro_agent 与 dsh 核心模块（PR #4）",
                "谢谢各位评委老师聆听！欢迎就知识库溯源、留出集隔离、ES-03b 早停判据或双层 Reflexion 提问指正",
            ],
            "notes": "收束全文，进入评委 Q&A 环节（参考 8 题高频问答防御库）。",
        },
    ]

    n = len(slides_spec)
    content_types_overrides = [
        '<Override PartName="/ppt/presentation.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"/>',
        '<Override PartName="/ppt/slideMasters/slideMaster1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideMaster+xml"/>',
        '<Override PartName="/ppt/slideLayouts/slideLayout1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideLayout+xml"/>',
        '<Override PartName="/ppt/theme/theme1.xml" ContentType="application/vnd.openxmlformats-officedocument.theme+xml"/>',
    ]
    pres_rels = [
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster" Target="slideMasters/slideMaster1.xml"/>',
    ]
    sld_id_list = []

    for i in range(1, n + 1):
        content_types_overrides.append(
            f'<Override PartName="/ppt/slides/slide{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/>'
        )
        content_types_overrides.append(
            f'<Override PartName="/ppt/notesSlides/notesSlide{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.notesSlide+xml"/>'
        )
        rid = f"rId{i + 1}"
        pres_rels.append(
            f'<Relationship Id="{rid}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" Target="slides/slide{i}.xml"/>'
        )
        sld_id_list.append(f'<p:sldId id="{255 + i}" r:id="{rid}"/>')

    content_types_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Default Extension="png" ContentType="image/png"/>'
        + "".join(content_types_overrides)
        + "</Types>"
    )

    root_rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="ppt/presentation.xml"/>'
        "</Relationships>"
    )

    presentation_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<p:presentation xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
        'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">'
        '<p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rId1"/></p:sldMasterIdLst>'
        f'<p:sldIdLst>{"".join(sld_id_list)}</p:sldIdLst>'
        '<p:sldSz cx="12192000" cy="6858000"/>'
        '<p:notesSz cx="6858000" cy="9144000"/>'
        "</p:presentation>"
    )

    pres_rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        + "".join(pres_rels)
        + "</Relationships>"
    )

    slide_master_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<p:sldMaster xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
        'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">'
        '<p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
        '<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>'
        '</p:spTree></p:cSld>'
        '<p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" accent2="accent2" '
        'accent3="accent3" accent4="accent4" accent5="accent5" accent6="accent6" hlink="hlink" folHlink="folHlink"/>'
        '<p:sldLayoutIdLst><p:sldLayoutId id="2147483649" r:id="rId1"/></p:sldLayoutIdLst>'
        "</p:sldMaster>"
    )

    slide_master_rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout" Target="../slideLayouts/slideLayout1.xml"/>'
        '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/theme" Target="../theme/theme1.xml"/>'
        "</Relationships>"
    )

    slide_layout_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<p:sldLayout xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
        'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" type="blank" preserve="1">'
        '<p:cSld name="Blank"><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
        '<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>'
        '</p:spTree></p:cSld>'
        '<p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr>'
        "</p:sldLayout>"
    )

    slide_layout_rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster" Target="../slideMasters/slideMaster1.xml"/>'
        "</Relationships>"
    )

    theme_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<a:theme xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" name="SRTP-EDA">'
        '<a:themeElements>'
        '<a:clrScheme name="SRTP-EDA">'
        '<a:dk1><a:srgbClr val="0F172A"/></a:dk1><a:lt1><a:srgbClr val="FFFFFF"/></a:lt1>'
        '<a:dk2><a:srgbClr val="1E293B"/></a:dk2><a:lt2><a:srgbClr val="F8FAFC"/></a:lt2>'
        '<a:accent1><a:srgbClr val="0284C7"/></a:accent1><a:accent2><a:srgbClr val="22C55E"/></a:accent2>'
        '<a:accent3><a:srgbClr val="F59E0B"/></a:accent3><a:accent4><a:srgbClr val="6366F1"/></a:accent4>'
        '<a:accent5><a:srgbClr val="0EA5E9"/></a:accent5><a:accent6><a:srgbClr val="64748B"/></a:accent6>'
        '<a:hlink><a:srgbClr val="0284C7"/></a:hlink><a:folHlink><a:srgbClr val="0369A1"/></a:folHlink>'
        '</a:clrScheme>'
        '<a:fontScheme name="SRTP-EDA">'
        '<a:majorFont><a:latin typeface="Microsoft YaHei"/><a:ea typeface="Microsoft YaHei"/><a:cs typeface="Arial"/></a:majorFont>'
        '<a:minorFont><a:latin typeface="Microsoft YaHei"/><a:ea typeface="Microsoft YaHei"/><a:cs typeface="Arial"/></a:minorFont>'
        '</a:fontScheme>'
        '<a:fmtScheme name="SRTP-EDA">'
        '<a:fillStyleLst><a:solidFill><a:schemeClr val="phClr"/></a:solidFill><a:solidFill><a:schemeClr val="phClr"/></a:solidFill><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:fillStyleLst>'
        '<a:lnStyleLst><a:ln w="9525"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln><a:ln w="12700"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln><a:ln w="19050"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln></a:lnStyleLst>'
        '<a:effectStyleLst><a:effectStyle><a:effectLst/></a:effectStyle><a:effectStyle><a:effectLst/></a:effectStyle><a:effectStyle><a:effectLst/></a:effectStyle></a:effectStyleLst>'
        '<a:bgFillStyleLst><a:solidFill><a:schemeClr val="phClr"/></a:solidFill><a:solidFill><a:schemeClr val="phClr"/></a:solidFill><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:bgFillStyleLst>'
        '</a:fmtScheme>'
        '</a:themeElements>'
        '</a:theme>'
    )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types_xml)
        zf.writestr("_rels/.rels", root_rels_xml)
        zf.writestr("ppt/presentation.xml", presentation_xml)
        zf.writestr("ppt/_rels/presentation.xml.rels", pres_rels_xml)
        zf.writestr("ppt/slideMasters/slideMaster1.xml", slide_master_xml)
        zf.writestr("ppt/slideMasters/_rels/slideMaster1.xml.rels", slide_master_rels_xml)
        zf.writestr("ppt/slideLayouts/slideLayout1.xml", slide_layout_xml)
        zf.writestr("ppt/slideLayouts/_rels/slideLayout1.xml.rels", slide_layout_rels_xml)
        zf.writestr("ppt/theme/theme1.xml", theme_xml)

        img_idx = 0
        for idx, spec in enumerate(slides_spec, 1):
            fig_name = spec.get("figure")
            fig_path = (fig_dir / fig_name) if fig_name else None
            has_img = bool(fig_path and fig_path.is_file())
            rel_extra = ""
            if has_img and fig_path is not None:
                img_idx += 1
                media_name = f"image{img_idx}.png"
                zf.writestr(f"ppt/media/{media_name}", fig_path.read_bytes())
                rel_extra = (
                    f'<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="../media/{media_name}"/>'
                )
            zf.writestr(
                f"ppt/slides/slide{idx}.xml",
                _slide_xml(
                    spec["title"],
                    spec["subtitle"],
                    spec["bullets"],
                    idx,
                    n,
                    spec.get("badge", ""),
                    has_image=has_img,
                ),
            )
            zf.writestr(
                f"ppt/slides/_rels/slide{idx}.xml.rels",
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout" Target="../slideLayouts/slideLayout1.xml"/>'
                f'<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/notesSlide" Target="../notesSlides/notesSlide{idx}.xml"/>'
                f'{rel_extra}'
                "</Relationships>",
            )
            zf.writestr(f"ppt/notesSlides/notesSlide{idx}.xml", _notes_xml(spec["notes"]))
            zf.writestr(
                f"ppt/notesSlides/_rels/notesSlide{idx}.xml.rels",
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                f'<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" Target="../slides/slide{idx}.xml"/>'
                "</Relationships>",
            )
    return out_path


def main() -> None:
    manifest_path = ROOT / "data/midterm_asset_manifest_v1.json"
    kb_total = 122
    upstream_files = 140
    freeze_short = "e1f939b9776a"
    if manifest_path.is_file():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        kb_total = int(manifest.get("kb_asset_summary", {}).get("total_verified_active_entries", kb_total))
        upstream_files = int(manifest.get("upstream_integrity_audit", {}).get("total_verified_files", upstream_files))
        freeze_short = str(manifest.get("key_verified_metrics", {}).get("pd07_holdout_isolation", {}).get("freeze_bundle_sha256", freeze_short))[:12]
    pptx_out = build_midterm_pptx(
        ROOT / "docs/EDA-PD-08_中期答辩演示文稿_物理设计与知识库.pptx",
        kb_total=kb_total,
        upstream_files=upstream_files,
        freeze_short=freeze_short,
    )
    print(f"Exported defense PPTX (public repo mode; 6 figures; patent excluded) -> {pptx_out} ({pptx_out.stat().st_size} B)")


if __name__ == "__main__":
    main()
