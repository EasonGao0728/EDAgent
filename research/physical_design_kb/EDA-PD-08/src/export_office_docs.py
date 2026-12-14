"""Export formal 12-slide 16:9 midterm defense PowerPoint (.pptx) for EDA-PD-08 (stdlib only).

Note: Pre-filing patent technical disclosure export is intentionally omitted from the public repository
to preserve patent novelty prior to formal CNIPA filing.
"""
from __future__ import annotations

import json
import zipfile
from pathlib import Path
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
) -> str:
    bullet_paras = []
    for item in bullets:
        bullet_paras.append(
            f"""<a:p>
              <a:pPr lvl="0" marL="285750" indent="-285750" spcBef="10000" spcAft="6000">
                <a:buFont typeface="Arial"/>
                <a:buChar char="▪"/>
              </a:pPr>
              <a:r>
                <a:rPr lang="zh-CN" sz="1650" dirty="0">
                  <a:solidFill><a:srgbClr val="1E293B"/></a:solidFill>
                  <a:latin typeface="Microsoft YaHei"/>
                  <a:ea typeface="Microsoft YaHei"/>
                </a:rPr>
                <a:t>{_x(item)}</a:t>
              </a:r>
            </a:p>"""
        )
    bullets_block = "\n".join(bullet_paras)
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
          <a:xfrm><a:off x="450000" y="1480000"/><a:ext cx="11292000" cy="4720000"/></a:xfrm>
          <a:prstGeom prst="roundRect"><a:avLst/></a:prstGeom>
          <a:solidFill><a:srgbClr val="FFFFFF"/></a:solidFill>
          <a:ln w="12700"><a:solidFill><a:srgbClr val="CBD5E1"/></a:solidFill></a:ln>
        </p:spPr>
        <p:txBody>
          <a:bodyPr lIns="260000" tIns="220000" rIns="260000" bIns="180000" wrap="square"/>
          <a:lstStyle/>
          {bullets_block}
        </p:txBody>
      </p:sp>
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


def build_midterm_pptx(out_path: Path, kb_total: int = 86) -> Path:
    """Build valid 12-slide 16:9 OOXML .pptx with embedded speaker notes."""
    slides_spec: list[dict[str, Any]] = [
        {
            "title": "数字芯片版图规划智能体 · 物理设计与知识库",
            "subtitle": "东南大学国家级 SRTP 中期答辩 ｜ 汇报人：汤彬武（4. 物理设计与知识库板块）",
            "badge": "中期成果总包",
            "bullets": [
                "板块核心定位：连接芯片后端物理专家经验与主布局 Agent / Tool Maker / 受控宿主的桥梁",
                "四大工程底线准则：01 可追溯、02 可拒答、03 不越界、04 可沉淀",
                "三大答辩核心创新：证据门控双层 Reflexion、ModelSpec 形式化规则库、实测驱动多阶段早停",
                f"当前本地工程交付：EDA-PD-01 ~ EDA-PD-08 全线落地，上游 119 份文件 SHA-256 100% 核验通过，现役实证知识库 {kb_total} 条",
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
            "bullets": [
                "输入与契约底座（PD-01 / PD-02）：4 含宏物理基线 2x 复算冻结 + 3 套 Draft 2020-12 契约 Schema（10/10 单测）",
                "检索与规则核心（PD-03 / PD-04）：双语版本门控检索 + 19 条带量纲 ModelSpec 规则与整数 DBU 独立检查器",
                "效率与演化闭环（PD-05 / PD-06）：36 组扫描矩阵与 4 级早停 + 8 重证据门控双层 Reflexion 沉淀引擎",
                "隔离评测与交付（PD-07 / PD-08）：按 RTL 家族两层冻结留出集、配对统计脚手架、四幕工作台演示与专利交底书",
            ],
            "notes": "强调大模型仅具候选提出权，所有几何验收与入库准入均由受控宿主裁决。",
        },
        {
            "title": "物理家底摸排（EDA-PD-01）：4 大含宏基准真实边界",
            "subtitle": "40/40 阶段矩阵（37 格绑服务器 SHA-256），9 项卡点全部定因（UNKNOWN=0）",
            "badge": "PD-01 实测",
            "bullets": [
                "tinyram（Nangate45, 2 宏, 宏占比 17.75%）：唯一在线贯通 17 阶段完整后端含宏基线，产出 routed DEF / GDS，原生 DRC 1,041",
                "sky130_sram_pair（Sky130, 2 宏）：稳定运行至 Placement DEF，越级请求后续阶段按部署边界明确阻断（BLK-01）",
                "swerv_nangate45（Nangate45, 3 宏, 宏占比 47.42%）：高宏占比诱发 11,363.61 s 详布长尾与 149,846 DRC 恶化（BLK-04/05）",
                "bp_fe（Nangate45, 11 宏）：原核 47.24% 致 iMP 失败；1.6x 扩核降至 18.43% 通过合法化，详布于 5,400 s 超时（BLK-08）",
            ],
            "notes": "诚实呈现 4 个基准的真实可运行边界，为后续早停与分层评价打基础。",
        },
        {
            "title": "创新点 1（前段）：可追溯、可拒答、版本门控知识库",
            "subtitle": "EDA-PD-03（48 条基线）+ EDA-PD-08 M4 独立静态扩展（+36 条）+ Reflexion（+2 条）",
            "badge": f"现役 {kb_total} 条",
            "bullets": [
                "7 维元数据过滤 + 双语术语归一化 BM25 + 影子相关度诊断 Fail-Closed 版本拦截 + IDF 覆盖率拒答门控",
                "76 题评测（vs PD-02 朴素基线）：Recall@3 1.0000（+7.84 pp）、Hit@1 1.0000、越界 no_match 1.0000（15/15）",
                "核心突破：不兼容后端版本拦截率由 10% 跃升至 100%（+90.0 pp），引用可回溯率 100%（84/84）",
                f"M4 静态扩展批次（+36 条经典顶会文献与 EDAgent 源码 API）在 {kb_total} 条全库上 76 题老集与 36 题新集均达 R@3=1.0 / H@1=1.0 零退化",
            ],
            "notes": "重点突出版本拦截 +90 pp 和 M4 扩充后 86 条零退化回归验证。",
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
            "title": "创新点 3：参数扫描矩阵与四级阶段早停判据",
            "subtitle": "EDA-PD-05 · 36 组开发集矩阵 + ES-01~ES-04 首版历史实测标定",
            "badge": "节时 95.61%",
            "bullets": [
                "36 组开发集矩阵（tinyram 16 / sky130_sram_pair 10 / swerv 10，隔离留出集），经 PD-04 静检精准捕获原核冲突（PASS=34/CONFLICT=2）",
                "四级早停：ES-01（floorplan 宏占比>0.45）、ES-02（MP 违例>0）、ES-03（iPL 非法或 HPWL>1.35x）、ES-04（窄缝/合法化失败）",
                "基于 PD-01 5 组历史实测标定：误停率 0.0、真停召回率 1.0，节省后端耗时 11,401.61 s / 11,925.72 s（95.61%）",
                "内建硬件护栏调度器（/home >= 20 GB、活跃 iEDA=0、~/pd01 <= 450 MB、即算即清大文件），待磁盘释放一键 --execute",
            ],
            "notes": "坦诚说明首版为 5 组历史观测标定，待 36 组真机运行解锁后刷新大样本标定。",
        },
        {
            "title": "创新点 1（闭环）：证据门控双层 Reflexion 系统",
            "subtitle": "EDA-PD-06 · 1:1 兼容 EDAgent decision-context.mjs + 8 重宿主准入门禁",
            "badge": "未复核入库 = 0",
            "bullets": [
                "短期反思层：按任务 scope 哈希严格隔离，恒标 unverified 与 model_hypothesis_not_instruction，跨任务可见数 = 0",
                "失败返工协议：自动签发结构化返工单并锁定 preserve_hard_constraints=true，驱动合法修复与负样本归档",
                "8 重 Fail-Closed 门禁：覆盖禁止短期直通、state_id 绑定、留出集防泄漏、实时 SHA-256、独立检查器一致性、反伪造指标、双 Schema、去重",
                "实测结果：10 类对抗攻击 10/10 拦截（未复核入库 = 0）；沉淀 KB-RFL-001/002 后全新任务检索均 Top-1 命中",
            ],
            "notes": "强调这是发明专利最核心的技术壁垒。",
        },
        {
            "title": "现场实演：答辩工作台四幕端到端可复现演示",
            "subtitle": "离线零外链 HTML 面板（midterm_workbench_showcase.html）+ 一键脚本实跑 4/4 PASS",
            "badge": "4/4 实时 PASS",
            "bullets": [
                "Scene-01（可追溯检索与双拒答）：KB-LIT-002 Top-1 命中 + legacy 版本 incompatible_version + 3D TSV 越界 no_match",
                "Scene-02（避开历史失败与早停）：swerv 召回 KB-FAIL-002 + ABORT_SPEC_CONFLICT 零放松 + ES-01 节时 11,363.61 s + 1.25x 扩核 PASS",
                "Scene-03（双层 Reflexion 闭环）：短期隔离 0 泄漏 + 未复核/ariane133_holdout 攻击拦截 + KB-RFL-002 沉淀后 Task C Top-1 命中",
                "Scene-04（留出集防泄漏锁校验）：9 份基线文件 SHA-256 零漂移（9a7534ae93cc），诚实区分冒烟验证与待跑真机实测",
            ],
            "notes": "此处切屏打开 midterm_workbench_showcase.html 或终端执行 run_all.py 进行 2.5 分钟现场演示。",
        },
        {
            "title": "学术严谨性：RTL 家族留出集隔离与三组消融架构",
            "subtitle": "EDA-PD-07 · 防止数据泄漏、变体膨胀与跨层级外推",
            "badge": "0 留出泄漏",
            "bullets": [
                "两层留出集透明披露：因 bp_fe 在开发期接触过，严格分离 Tier-A（ariane133/136 完全未见）与 Tier-B（bp_be/multi/bp/quad 同族跨规模）",
                "变体去重与反回流锁：多工艺/微扰变体自动折叠至 base_design_id 与 rtl_family；36 个留出别名 100% 被 PD-06 Gate 3 拦截",
                "三组锁定对照（G0 无库 / G1 静态库 / G2 静态库 + 双层 Reflexion）：同模型/同工具/同预算/同层级/配对种子/repeats>=3",
                "统计与适配完备：右删失惩罚防幸存者偏差、双侧精确符号翻转置换检验、Bootstrap 95% CI、Holm 校正与 EDAgent acceptance_v2 适配器（9/9 单测）",
            ],
            "notes": "回应评委最关心的泛化可信度、家族泄漏与小样本统计显著性问题。",
        },
        {
            "title": "诚实边界披露与服务器解锁后冲刺计划",
            "subtitle": "严格坚守不虚报、不外推、红线优先的科研规范",
            "badge": "透明路线图",
            "bullets": [
                "当前硬件客观阻塞：2026-12-13 实测共享服务器 /home 仅余 12 GB（100% 已用，低于 20 GB 红线），严格遵守 0 写入禁跑守则",
                "知识库规模缺口：现役实证已达 86 / 120 条（零凑数），仅余 34 条缺口将由解锁后的 PD-05 36 组开发集真机扫描直接补满（86+36=122）",
                "服务器磁盘恢复 >=20 GB 后四步解锁：PD-01 E4-L2 收官 -> PD-05 36 组真机扫描 -> PD-06 批量入库刷新冻结锁 -> PD-07 真实三组留出集实测",
                "诚实口径承诺：所有报告均严守 L0-L3 评价边界，PD-07 离线冒烟测试已显式标注 SIMULATED_DRY_RUN_SMOKE_ONLY",
            ],
            "notes": "主动坦诚待解锁项与明确可执行时间表，展示扎实的工程掌控力。",
        },
        {
            "title": "中期成果清单与知识产权布局",
            "subtitle": "工程可复现资产 + 国家发明专利交底书初稿 + 跨板块协作就绪",
            "badge": "欢迎各位评委指正",
            "bullets": [
                f"工程资产：EDA-PD-01 ~ EDA-PD-08 全线零第三方依赖、一键复现、SHA-256 哈希可追溯；现役实证知识库 {kb_total} 条、19 条 ModelSpec 规则",
                "专利布局：完成 CNIPA 规范国家发明专利技术交底书初稿（.md & .docx），凝练 3 幅架构/状态机图与 10 项核心权利要求",
                "跨板块赋能：已就绪对接智能体（高熙辰）上下文与工具检索接口、算法与测评（潘岩/万俊翔）统一 ModelSpec 与消融统计流水线",
                "谢谢各位评委老师聆听！欢迎就知识库溯源、留出集隔离、早停标定或专利方案提问指正",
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

        for idx, spec in enumerate(slides_spec, 1):
            zf.writestr(
                f"ppt/slides/slide{idx}.xml",
                _slide_xml(
                    spec["title"],
                    spec["subtitle"],
                    spec["bullets"],
                    idx,
                    n,
                    spec.get("badge", ""),
                ),
            )
            zf.writestr(
                f"ppt/slides/_rels/slide{idx}.xml.rels",
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout" Target="../slideLayouts/slideLayout1.xml"/>'
                f'<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/notesSlide" Target="../notesSlides/notesSlide{idx}.xml"/>'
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
    kb_total = 86
    if manifest_path.is_file():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        kb_total = int(manifest.get("kb_asset_summary", {}).get("total_verified_active_entries", 86))
    pptx_out = build_midterm_pptx(
        ROOT / "docs/EDA-PD-08_中期答辩演示文稿_物理设计与知识库.pptx",
        kb_total=kb_total,
    )
    print(f"Exported defense PPTX (public repo mode; patent draft excluded pre-filing) -> {pptx_out}")


if __name__ == "__main__":
    main()
