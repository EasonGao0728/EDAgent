"""Reproducible builder for EDA-PD-03 Expert Knowledge Base v1 (48 verified entries)
and Source Provenance Registry.

Reads live file SHA-256 hashes (LF-normalized for cross-OS git/Linux parity) from:
  - C:/Users/YT/Desktop/SRTP/EDA/EDAgent/
  - C:/Users/YT/Desktop/SRTP/EDA/宏单元布局Agent项目设计方案_V4.md
  - D:/YT/SRTP-EDA/EDA-PD-01/
  - D:/YT/SRTP-EDA/EDA-PD-02/
and validates every entry against EDA-PD-02's strict pd02-knowledge-entry-v1 contract.
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from typing import Any

ROOT_PD03 = Path(__file__).resolve().parents[1]
ROOT_SRTP = ROOT_PD03.parent
ROOT_PD01 = ROOT_SRTP / "EDA-PD-01"
ROOT_PD02 = ROOT_SRTP / "EDA-PD-02"
ROOT_REF = Path(r"C:\Users\YT\Desktop\SRTP\EDA")
ROOT_EDAGENT = ROOT_REF / "EDAgent"

sys.path.insert(0, str(ROOT_PD02 / "src"))
from pd02_contracts import validate_knowledge_entry  # noqa: E402

REVIEW_DATE = "2026-12-13"
REVIEWER = "汤彬武"

# ---- Canonical backend_version groups synchronized with EDAgent repo ----
BV_GCD_STAGE1 = [
    "ieda-manifest-stages-v3-server-d9ae2896",
    "ieda-manifest-stages-v3-server-d9ae2896-ssh-bwrap-v1",
    "ieda-manifest-stages-v3-server-d9ae2896-ssh-bwrap-quality-v2",
]
BV_SRAM_PAIR = [
    "ieda-manifest-stages-v3-server-d9ae2896-sram-v1",
    "ieda-manifest-stages-v3-server-d9ae2896-sram-v1-ssh-bwrap-v1",
    "ieda-manifest-stages-v3-server-d9ae2896-sram-v1-ssh-bwrap-quality-v2",
]
BV_GCD_FULL = [
    "ieda-manifest-stages-v3-server-d9ae2896-full-v1",
    "ieda-manifest-stages-v3-server-d9ae2896-full-v1-ssh-bwrap-v1",
    "ieda-manifest-stages-v3-server-d9ae2896-full-v1-ssh-bwrap-quality-v2",
]
BV_GCD_ROUTED = [
    "ieda-manifest-stages-v3-server-d9ae2896-routed-v3-pdn",
    "ieda-manifest-stages-v3-server-d9ae2896-routed-v3-pdn-ssh-bwrap-v1",
    "ieda-manifest-stages-v3-server-d9ae2896-routed-v3-pdn-ssh-bwrap-quality-v2",
]
BV_AES_V5 = [
    "aes-hd-native-full-v5-drc-artifact-budget",
    "aes-hd-native-full-v5-drc-artifact-budget-ssh-bwrap-v1",
    "aes-hd-native-full-v5-drc-artifact-budget-ssh-bwrap-quality-v2",
]
BV_CATALOG_NG45 = [
    "catalog-nangate-full-v1",
    "catalog-nangate-full-v1-ssh-bwrap-v1",
    "catalog-nangate-full-v1-ssh-bwrap-quality-v2",
]
BV_SWERV = [
    "swerv-nangate-native-v1",
    "swerv-nangate-native-v1-ssh-bwrap-quality-v2",
]
BV_OPENROAD_SMOKE = ["nangate-macro-smoke-v1"]
BV_TOY = ["toy-geometry-v1"]

BV_ALL_IEDA = (
    BV_GCD_STAGE1
    + BV_SRAM_PAIR
    + BV_GCD_FULL
    + BV_GCD_ROUTED
    + BV_AES_V5
    + BV_CATALOG_NG45
    + BV_SWERV
)
BV_ALL_VERIFIED_RUNTIME = BV_ALL_IEDA + BV_OPENROAD_SMOKE + BV_TOY


def lf_sha256(path: Path) -> str:
    raw = path.read_bytes().replace(b"\r\n", b"\n")
    return hashlib.sha256(raw).hexdigest()


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def make_entry(
    *,
    entry_id: str,
    title: str,
    source_type: str,
    polarity: str,
    source_ref: str,
    section_or_page: str,
    content_version: str,
    citation: str | None,
    pdks: list[str],
    stages: list[str],
    backend_versions: list[str],
    case_ids: list[str],
    min_macros: int,
    max_macros: int | None,
    evaluation_levels: list[str],
    preconditions: list[str],
    summary: str,
    recommendation: str,
    rationale: str,
    limitations: list[str],
    tags: list[str],
    aliases: list[str],
    parameter_hints: dict[str, Any] | None = None,
    related_rule_ids: list[str] | None = None,
    verification_status: str = "reviewed",
    host_verified: bool = False,
    state_id: str | None = None,
    evidence_refs: list[dict[str, str]] | None = None,
    metrics_snapshot: dict[str, Any] | None = None,
    reviewed_at: str = REVIEW_DATE,
) -> dict[str, Any]:
    content: dict[str, Any] = {
        "summary": summary,
        "recommendation": recommendation,
        "rationale": rationale,
        "limitations": limitations,
    }
    if parameter_hints is not None:
        content["parameter_hints"] = parameter_hints
    if related_rule_ids is not None:
        content["related_rule_ids"] = related_rule_ids

    return {
        "schema_version": "pd02-knowledge-entry-v1",
        "entry_id": entry_id,
        "title": title,
        "source_type": source_type,
        "polarity": polarity,
        "authority": "reference_data_only",
        "source": {
            "source_ref": source_ref,
            "section_or_page": section_or_page,
            "content_version": content_version,
            "citation": citation,
        },
        "applicability": {
            "pdks": pdks,
            "stages": stages,
            "backend_versions": backend_versions,
            "case_ids": case_ids,
            "macro_scale": {"min_macros": min_macros, "max_macros": max_macros},
            "evaluation_levels": evaluation_levels,
        },
        "preconditions": preconditions,
        "content": content,
        "verification": {
            "status": verification_status,
            "host_verified": host_verified,
            "state_id": state_id,
            "evidence_refs": evidence_refs or [],
            "metrics_snapshot": metrics_snapshot,
            "reviewed_at": reviewed_at,
            "reviewed_by": REVIEWER,
        },
        "tags": tags,
        "aliases": aliases,
    }


def build_entries() -> tuple[list[dict[str, Any]], dict[str, Any]]:
    # Live local file hashes for 100% machine-verified provenance
    h_ed = lambda rel: lf_sha256(ROOT_EDAGENT / rel)
    h_pd01 = lambda rel: lf_sha256(ROOT_PD01 / rel)
    h_pd02 = lambda rel: lf_sha256(ROOT_PD02 / rel)
    h_v4 = lf_sha256(ROOT_REF / "宏单元布局Agent项目设计方案_V4.md")

    # Verified server receipt hashes extracted from EDA-PD-01 artifacts
    sm = load_json(ROOT_PD01 / "data/matrix/stage_matrix.json")["matrix"]
    rt_bp = load_json(ROOT_PD01 / "data/roundtrip/bp_fe.roundtrip.json")
    rt_tr = load_json(ROOT_PD01 / "data/roundtrip/tinyram.roundtrip.json")
    rt_sp = load_json(ROOT_PD01 / "data/roundtrip/sky130_sram_pair.roundtrip.json")
    rt_sw = load_json(ROOT_PD01 / "data/roundtrip/swerv_nangate45.roundtrip.json")
    pilot_s35932 = load_json(ROOT_EDAGENT / "docs/pilot-s35932_nangate45_t.json")
    pilot_tinyram = load_json(ROOT_EDAGENT / "docs/pilot-tinyram.json")

    entries: list[dict[str, Any]] = []

    # =========================================================================
    # GROUP A: literature (8 entries) — backend-independent authoritative works
    # =========================================================================
    entries.append(make_entry(
        entry_id="KB-LIT-002",
        title="VLSI 版图规划经典原则：硬宏外置贴边以保障中央标准单元连续核区",
        source_type="literature",
        polarity="positive",
        source_ref="Kahng et al., VLSI Physical Design (Springer, 2nd Ed., 2022)",
        section_or_page="Ch. 3 Floorplanning & Ch. 4.1 Macro Placement",
        content_version="isbn-978-3-030-96415-3-ed2-2022",
        citation="A. B. Kahng, J. Lienig, I. L. Markov, J. Hu, VLSI Physical Design: From Graph Partitioning to Timing Closure, 2nd ed., Springer, 2022.",
        pdks=["pdk_agnostic"],
        stages=["floorplan", "placement"],
        backend_versions=["*"],
        case_ids=["*"],
        min_macros=1,
        max_macros=None,
        evaluation_levels=["L0_toy_geometry", "L1_real_macro_legal", "L2_std_placement_proxy", "L3_full_backend"],
        preconditions=["芯片核心内同时包含大尺寸硬宏与标准单元", "宏布局尚未最终冻结"],
        summary="经典版图规划主张将大尺寸硬宏优先布置于核区外围边界或成组贴边，为标准单元留出连续无割裂的中央矩形区域，防止核区碎片化诱发布线拥塞与绕线绕远。",
        recommendation="在无强中央互联证据前，优先将硬宏贴靠核区边界成组排布，避免零散硬宏悬浮在核中央将标准单元区切割成狭长孤岛。",
        rationale="硬宏通常阻断底层金属布线与标准单元行；分散置于中央会割裂标准单元聚簇并制造大量绕线障碍，显著抬升线长与局部溢出。",
        related_rule_ids=["MS-BOUNDARY_AFFINITY_RATIO", "MS-CORE_BOUNDARY", "MS-CHANNEL_WIDTH"],
        limitations=["不适用于与中央控制逻辑极高互联的小型寄存器堆宏；需结合网表连接度核实"],
        tags=["literature", "floorplan", "macro_placement", "boundary_affinity", "standard_cell_region"],
        aliases=["版图规划", "硬宏外置", "贴边", "中央核区", "核区碎片化", "VLSI教材"],
    ))

    entries.append(make_entry(
        entry_id="KB-LIT-003",
        title="基于图的宏布局强化学习与代理目标局限（Mirhoseini et al., Nature 2021）",
        source_type="literature",
        polarity="neutral_reference",
        source_ref="Mirhoseini et al., Nature 594 (2021), pp. 207-212",
        section_or_page="Main & Methods (Proxy Reward: Wirelength, Congestion, Density)",
        content_version="doi-10.1038-s41586-021-03544-w",
        citation="A. Mirhoseini et al., A graph placement methodology for fast chip design, Nature, vol. 594, pp. 207-212, 2021.",
        pdks=["pdk_agnostic"],
        stages=["placement", "evolution"],
        backend_versions=["*"],
        case_ids=["*"],
        min_macros=2,
        max_macros=None,
        evaluation_levels=["L0_toy_geometry", "L1_real_macro_legal", "L2_std_placement_proxy"],
        preconditions=["采用顺序决策或图神经网络评估宏布局候选方案"],
        summary="Nature 2021 图布局方法通过图编码网表连接关系并联合线长、拥塞与密度代理指标依次摆放硬宏，但代理奖励仅能加速早期筛选，不可替代真实物理后端验证。",
        recommendation="构建宏布局优化或算法发现策略时，可借鉴图连接特征排序宏摆放次序，但候选方案晋升必须经过真实布局合法性与后端独立复核。",
        rationale="代理拥塞与力导向标准单元近似虽比全流程快数个量级，但与真实详细布线 DRC、时序违例之间存在显著偏差。",
        related_rule_ids=["MS-NON_OVERLAP", "MS-CORE_BOUNDARY"],
        limitations=["商业工艺闭源评估环境不可直接复现，代理分数不能直接等价为签核 PPA 提升"],
        tags=["literature", "graph_placement", "macro_placement", "proxy_metric", "nature2021"],
        aliases=["图布局", "代理目标", "强化学习宏布局", "Circuit_Training"],
    ))

    entries.append(make_entry(
        entry_id="KB-LIT-004",
        title="RePlAce 静电解析布局的局部密度平滑与目标密度溢出演化（Cheng et al., TCAD 2019）",
        source_type="literature",
        polarity="positive",
        source_ref="Cheng et al., IEEE TCAD 38(5) (2019), pp. 834-847",
        section_or_page="Sec. III-IV (Electrostatic Density Penalty & Routability)",
        content_version="doi-10.1109-tcad.2018.2859220",
        citation="C.-K. Cheng, A. B. Kahng, I. Kang, L. Wang, RePlAce: Advancing Solution Quality and Routability Validation in Global Placement, IEEE TCAD, 2019.",
        pdks=["pdk_agnostic"],
        stages=["placement", "optimization"],
        backend_versions=["*"],
        case_ids=["*"],
        min_macros=0,
        max_macros=None,
        evaluation_levels=["L2_std_placement_proxy", "L3_full_backend"],
        preconditions=["在全局布局阶段调节目标密度或诊断标准单元堆积拥塞"],
        summary="RePlAce 将单元密度建模为静电场势能，通过调节目标密度与密度惩罚权重平衡半周线长与局部溢出；过高局部密度会导致合法化剧烈位移与后续详布短路。",
        recommendation="当布局后出现局部高密度热点或后续布线拥塞严重时，可在合规范围内尝试调低全局目标密度以留出绕线与缓冲器插入余量，并复核总 HPWL 代价。",
        rationale="适度降低局部单元填充密度能为绕线轨道和时钟/时序缓冲器保留空白站点，避免合法化阶段单元被迫大幅漂移。",
        related_rule_ids=["MS-CORE_UTILIZATION_RANGE"],
        limitations=["目标密度过低会拉长线长并浪费核面积；仅密度平滑本身不能保证零 DRC"],
        tags=["literature", "replace", "analytical_placement", "target_density", "overflow", "routability"],
        aliases=["静电布局", "解析布局", "目标密度", "密度平滑", "局部溢出"],
    ))

    entries.append(make_entry(
        entry_id="KB-LIT-005",
        title="DREAMPlace 解析布局中混合宏-标准单元梯度失衡与分阶段合法化机理（Lin et al., DAC 2019 / TCAD 2020）",
        source_type="literature",
        polarity="neutral_reference",
        source_ref="Lin et al., DAC 2019 / IEEE TCAD 40(4) (2021)",
        section_or_page="Sec. III (WA Wirelength & Mixed-Size Legalization)",
        content_version="doi-10.1109-tcad.2020.3003843",
        citation="Y. Lin et al., DREAMPlace: Deep Learning Toolkit-Enabled GPU Acceleration for Modern VLSI Placement, IEEE TCAD, 2021.",
        pdks=["pdk_agnostic"],
        stages=["placement", "evolution"],
        backend_versions=["*"],
        case_ids=["*"],
        min_macros=1,
        max_macros=None,
        evaluation_levels=["L1_real_macro_legal", "L2_std_placement_proxy"],
        preconditions=["设计同时包含大面积硬宏与大量小尺寸标准单元"],
        summary="连续解析布局中硬宏与标准单元面积悬殊数个量级，联合优化易导致宏严重重叠且合法化破坏原有线长；主流工程实践采用先定宏并固定、再放标准单元的分阶段解耦流程。",
        recommendation="在混合尺寸设计中，优先采用“硬宏独立合法摆放 -> 宿主检验并置 FIXED -> 标准单元布局”的两阶段契约，避免标准单元布局器移动已核验硬宏。",
        rationale="硬宏微小的合法化位移就会牵动数百根跨区总线并迫使周边大量标准单元重排，分阶段锁定可确保几何合法性与可复现性。",
        related_rule_ids=["MS-FIXED_MACROS", "MS-NON_OVERLAP"],
        limitations=["分阶段解耦牺牲了一部分宏-标准单元联合自由度，需靠迭代反馈补偿"],
        tags=["literature", "dreamplace", "mixed_size", "macro_freeze", "analytical_placement"],
        aliases=["混合尺寸布局", "梯度失衡", "分阶段布局", "先宏后单元"],
    ))

    entries.append(make_entry(
        entry_id="KB-LIT-006",
        title="RTL 层次与数据流驱动的自动宏布局 Hier-RTLMP（Kahng et al., ISPD 2022 / OpenROAD）",
        source_type="literature",
        polarity="positive",
        source_ref="Kahng et al., ISPD 2022 (RTL-MP / OpenROAD Hier-RTLMP)",
        section_or_page="Sec. 2-3 (Dataflow Clustering, Virtual Pins & Macro Channels)",
        content_version="doi-10.1145-3505170.3506725",
        citation="A. B. Kahng, R. Varadarajan, Z. Wang, RTL-MP: Toward Practical, Human-Quality Chip Planning and Macro Placement, ISPD, 2022.",
        pdks=["pdk_agnostic"],
        stages=["floorplan", "placement"],
        backend_versions=["*"],
        case_ids=["*"],
        min_macros=2,
        max_macros=None,
        evaluation_levels=["L1_real_macro_legal", "L2_std_placement_proxy", "L3_full_backend"],
        preconditions=["多宏 SoC 或处理器核存在明确的模块层次与数据流亲和关系"],
        summary="Hier-RTLMP 按逻辑层次与数据流强度将标准单元与硬宏聚类，依据虚拟 IO 锚点及宏通道约束进行成组规划，在多宏处理器设计上显著优于无层次随机散布。",
        recommendation="面对 ≥8 个 SRAM 宏的处理器核（如 bp_fe 家族）时，优先将同属一个缓存/队列模块的宏成组贴边并面向对应数据流标准单元聚簇，同时显式保留通道与 halo。",
        rationale="数据流对齐可同时缩短宏-标准单元总线长度并减少跨芯片交叉绕线，降低通道处局部拥塞。",
        related_rule_ids=["MS-CHANNEL_WIDTH", "MS-MACRO_HALO", "MS-BOUNDARY_AFFINITY_RATIO"],
        limitations=["扁平化后丢失层次命名的门级网表需借助图社区发现替代 RTL 层次"],
        tags=["literature", "hier_rtlmp", "dataflow", "macro_clustering", "openroad"],
        aliases=["层次宏布局", "数据流", "宏成组", "RTL_MP"],
    ))

    entries.append(make_entry(
        entry_id="KB-LIT-007",
        title="开源芯片物理设计基础设施 iEDA 统一数据库 iDB 与分层工具链路（OSCC / iEDA 2024）",
        source_type="literature",
        polarity="neutral_reference",
        source_ref="Li et al., iEDA: An Open-Source Infrastructure of EDA (OSCC / ASP-DAC 2024)",
        section_or_page="Sec. II-III (iDB Unified Data Model & Tool Flow)",
        content_version="ieda-oscc-aspdac-2024",
        citation="X. Li et al., iEDA: An Open-Source Infrastructure of EDA, OSCC / ASP-DAC, 2024.",
        pdks=["pdk_agnostic"],
        stages=["input", "floorplan", "placement", "clock", "routing", "verification"],
        backend_versions=["*"],
        case_ids=["*"],
        min_macros=0,
        max_macros=None,
        evaluation_levels=["L1_real_macro_legal", "L2_std_placement_proxy", "L3_full_backend"],
        preconditions=["使用 iEDA 工具套件（iFP/iMP/iPL/iCTS/iTO/iRT/iDRC）组织数字后端流程"],
        summary="iEDA 以统一内存数据库 iDB 衔接 iFP、iMP、iPL、iCTS、iTO、iRT 与 iDRC；跨阶段文件交接依赖 LEF/DEF 语义与整数 DBU 单位严格一致。",
        recommendation="在智能体调度 iEDA 各阶段时，保持各阶段共享冻结的 LEF/SDC/DBU 口径，并在关键交接点执行独立 DEF 解析与新鲜进程回读核验。",
        rationale="开源工具链在跨阶段导出/重读时易受语法方言或默认假设差异影响，统一数据口径与回读验证是复现性前提。",
        related_rule_ids=["MS-GRID", "MS-CORE_BOUNDARY"],
        limitations=["iEDA 不同源码提交版本行为与默认配置可能变化，生产调度必须绑定具体二进制哈希"],
        tags=["literature", "ieda", "idb", "lef_def", "physical_design_flow"],
        aliases=["开源EDA", "统一数据库", "iDB", "全流程架构"],
    ))

    entries.append(make_entry(
        entry_id="KB-LIT-008",
        title="Reflexion 语言反思机制在工程长期知识沉淀中的幻觉风险与证据门控（Shinn et al., NeurIPS 2023）",
        source_type="literature",
        polarity="negative",
        source_ref="Shinn et al., Reflexion: Language Agents with Verbal Reinforcement Learning (NeurIPS 2023)",
        section_or_page="Sec. 3-4 (Self-Reflection Memory & Evaluator Grounding)",
        content_version="arxiv-2303.11366-neurips-2023",
        citation="N. Shinn et al., Reflexion: Language Agents with Verbal Reinforcement Learning, NeurIPS, 2023.",
        pdks=["pdk_agnostic"],
        stages=["diagnosis", "evolution"],
        backend_versions=["*"],
        case_ids=["*"],
        min_macros=0,
        max_macros=None,
        evaluation_levels=["L0_toy_geometry", "L1_real_macro_legal", "L2_std_placement_proxy", "L3_full_backend"],
        preconditions=["智能体在任务内生成口头复盘并拟跨任务复用经验"],
        summary="Reflexion 通过环境反馈触发语言反思提升迭代表现，但反思文本本质仍是模型假设；若缺少确定性外部评价器与证据门控，错误归因写入长期记忆会导致跨任务幻觉扩散。",
        recommendation="实行双层 Reflexion 隔离：任务内短期反思仅作临时假设（validation=unverified）；仅当绑定真实 state_id 与宿主独立验证回执 SHA-256 后，方可准入长期知识库。",
        rationale="物理设计中局部相关性极易被大模型误归因为因果规律；证据门控与负样本保留可从机制上阻断幻觉污染。",
        limitations=["强门控会降低长期知识库自动增长速率，需要人工与宿主联合复核"],
        tags=["literature", "reflexion", "admission_gate", "hallucination_prevention", "long_term_kb"],
        aliases=["语言反思", "双层Reflexion", "幻觉防护", "长期记忆门禁", "证据门控"],
    ))

    entries.append(make_entry(
        entry_id="KB-LIT-009",
        title="LATM 工具制造与使用双角色分工的借鉴边界（Cai et al., ICLR 2024 & V4 §13）",
        source_type="literature",
        polarity="neutral_reference",
        source_ref="宏单元布局Agent项目设计方案_V4.md",
        section_or_page="Sec. 13 (lines 352-358; citing Cai et al. ICLR 2024 pp. 3-9)",
        content_version=h_v4,
        citation="T. Cai et al., Large Language Models as Tool Makers (LATM), ICLR 2024; 宏单元布局 Agent 项目设计方案 V4 §13.",
        pdks=["pdk_agnostic"],
        stages=["evolution", "diagnosis"],
        backend_versions=["*"],
        case_ids=["*"],
        min_macros=0,
        max_macros=None,
        evaluation_levels=["L0_toy_geometry", "L1_real_macro_legal", "L2_std_placement_proxy"],
        preconditions=["评估主布局 Agent（Tool User）与算法工具 Agent（Tool Maker）分工收益或复用工具"],
        summary="本项目借鉴 LATM 的制造/使用分工与缓存复用思路，但 LATM 推理基准结果不可作为宏布局效果证明；交付算法工具必须绑定适用范围、回归测试与版本兼容性核验。",
        recommendation="仅在明确识别现有工具能力缺口时才委托 Tool Maker 制造新算子，并在受控沙箱与独立评价器上核验复用价值与总成本（含制造、修复与失败开销）。",
        rationale="把“换用更强模型”与“上下文分工有效”混淆会破坏实验严谨性；未经回归验证的跨实例工具复用可能引发隐蔽退化。",
        limitations=["第一阶段生产流程中 Maker 处于关闭状态，仅作接口与能力缺口登记"],
        tags=["literature", "latm", "tool_maker", "tool_user", "evolution", "cost_accounting"],
        aliases=["工具制造", "双角色分工", "能力缺口", "工具复用", "创新边界"],
    ))

    # =========================================================================
    # GROUP B: expert_heuristic (8 entries) — formal modeling & physical rules
    # =========================================================================
    entries.append(make_entry(
        entry_id="KB-LIT-001",
        title="宏靠四周布局的双重数学定义与多目标不可混量纲原则",
        source_type="expert_heuristic",
        polarity="neutral_reference",
        source_ref="宏单元布局Agent项目设计方案_V4.md",
        section_or_page="Sec. 7 (lines 195-208)",
        content_version=h_v4,
        citation="宏单元布局 Agent 项目设计方案 V4 第 7 节（形式化建模）",
        pdks=["pdk_agnostic"],
        stages=["floorplan", "placement", "evolution"],
        backend_versions=["*"],
        case_ids=["*"],
        min_macros=1,
        max_macros=None,
        evaluation_levels=["L0_toy_geometry", "L1_real_macro_legal", "L2_std_placement_proxy"],
        preconditions=["任务需求包含“宏靠边/靠四周”等自然语言偏好，需转化为 Tool Maker 可计算的 ModelSpec"],
        summary="定义宏 i 到核心最近边界距离 d_i=min(x_i-x_0, y_i-y_0, x_0+W-x_i-w_i, y_0+H-y_i-h_i)；“靠边”须在最小化平均 d_i 或比例 p 满足 d_i<=delta 间显式二选一，禁止未归一化混量纲叠加 HPWL。",
        recommendation="构建 ModelSpec 时明确选择 mean_boundary_distance_um 或 boundary_coverage_ratio（给定 p、delta 与单位），并与 HPWL 采用词典序（lexicographic）、约束法（epsilon_constraint）或显式归一化加权组合。",
        rationale="若允许模型自由挑选有利定义或直接将不同量纲指标相加，会导致优化目标漂移且无法由宿主独立重算复核。",
        related_rule_ids=["MS-BOUNDARY_AFFINITY_RATIO", "MS-CORE_BOUNDARY"],
        limitations=["对于与标准单元高频率互联的寄存器型 memory，盲目靠边反而拉长线长，须先查连接度证据"],
        tags=["modeling", "ModelSpec", "boundary_affinity", "HPWL", "multi_objective", "mixed_unit"],
        aliases=["靠边", "宏靠四周", "边界距离", "形式化建模", "多目标", "混量纲"],
        evidence_refs=[{"path": "宏单元布局Agent项目设计方案_V4.md", "sha256": h_v4, "kind": "doc_snapshot"}],
    ))

    entries.append(make_entry(
        entry_id="KB-HEU-001",
        title="硬宏保护环（Macro Halo）与引脚访问退避区设置启发式",
        source_type="expert_heuristic",
        polarity="positive",
        source_ref="D:/YT/SRTP-EDA/EDA-PD-02/docs/EDA-PD-02_接口约定_v1.md",
        section_or_page="Sec. 5.2 (lines 74-77) & model_spec_examples.json L68,L74",
        content_version=h_pd02("docs/EDA-PD-02_接口约定_v1.md"),
        citation="EDA-PD-02 接口约定 v1 §5.2 硬约束扩展集合",
        pdks=["nangate45", "sky130", "asap7", "pdk_agnostic"],
        stages=["floorplan", "placement"],
        backend_versions=["*"],
        case_ids=["*"],
        min_macros=1,
        max_macros=None,
        evaluation_levels=["L1_real_macro_legal", "L2_std_placement_proxy", "L3_full_backend"],
        preconditions=["设计含至少 1 个带侧边引脚的 SRAM/硬宏，且后续需执行标准单元布局与详布"],
        summary="在硬宏边界外扩设置保护环 [x-hx, y-hy, x+w+hx, y+h+hy] 并在引脚出线侧保持退避区（优先引脚朝向核中心），可防止标准单元紧贴引脚造成 M1/M2 出线阻塞与金属短路。",
        recommendation="在 ModelSpec 中显式声明 MS-MACRO_HALO（如 Nangate45 研究 SRAM 起步 2–4 um，须按工艺轨道与核面积余量校准）与 MS-PIN_ACCESS_KEEPOUT，禁止标准单元侵入宏引脚出线走廊。",
        rationale="SRAM 宏引脚密集分布在边界侧，标准单元紧贴摆放会抢占底层轨道与过孔着陆点，是详布阶段 metal_short 与 pin-access 违例的主要来源之一。",
        parameter_hints={"typical_nangate45_halo_start_um": 4.0, "unit": "um"},
        related_rule_ids=["MS-MACRO_HALO", "MS-PIN_ACCESS_KEEPOUT", "MS-NON_OVERLAP"],
        limitations=["过大 halo 会压缩可用标准单元面积并推高有效利用率，高宏占比设计需与核面积协同权衡"],
        tags=["expert_heuristic", "macro_halo", "pin_access_keepout", "floorplan", "drc_prevention"],
        aliases=["保护环", "隔离环", "引脚访问", "引脚退避", "宏间距", "引脚朝向核中心"],
        evidence_refs=[{"path": "EDA-PD-02/docs/EDA-PD-02_接口约定_v1.md", "sha256": h_pd02("docs/EDA-PD-02_接口约定_v1.md"), "kind": "doc_snapshot"}],
    ))

    entries.append(make_entry(
        entry_id="KB-HEU-002",
        title="宏间布线通道宽度（Channel Width）与死区窄缝规避准则",
        source_type="expert_heuristic",
        polarity="positive",
        source_ref="D:/YT/SRTP-EDA/EDA-PD-02/docs/EDA-PD-02_接口约定_v1.md",
        section_or_page="Sec. 5.2 (line 76) & model_spec_examples.json L69",
        content_version=h_pd02("docs/EDA-PD-02_接口约定_v1.md"),
        citation="EDA-PD-02 接口约定 v1 §5.2 版图规划物理扩展约束",
        pdks=["nangate45", "sky130", "asap7", "pdk_agnostic"],
        stages=["floorplan", "placement", "routing"],
        backend_versions=["*"],
        case_ids=["*"],
        min_macros=2,
        max_macros=None,
        evaluation_levels=["L1_real_macro_legal", "L2_std_placement_proxy", "L3_full_backend"],
        preconditions=["存在 ≥2 个相邻摆放的硬宏且两者之间有绕线或标准单元通行需求"],
        summary="两相邻硬宏之间严禁留下“既放不下有效标准单元与电源条纹、又不足以容纳双侧引脚出线”的死区窄缝；当面对面引脚相邻时必须保障最小通道宽度 MS-CHANNEL_WIDTH。",
        recommendation="按相邻宏引脚数与绕线轨道密度估算最小通道宽度（通常 ≥ 2×halo 叠加绕线与缓冲器通道，例如 tinyram L1 模板取 8.0 um 起步）；无引脚背面相邻且工艺允许时可无缝紧贴以释放大块连续通道。",
        rationale="狭窄通道会被少量缓冲器与双侧 SRAM 引脚瞬间塞满，引发不可解的局部金属短路与拥塞溢出。",
        parameter_hints={"example_tinyram_min_channel_um": 8.0, "unit": "um"},
        related_rule_ids=["MS-CHANNEL_WIDTH", "MS-MIN_SPACING", "MS-MACRO_HALO"],
        limitations=["精确最小通道宽度依赖工艺绕线层数、引脚密度与电源网络步距，须经 EDA-PD-05 实测扫描标定"],
        tags=["expert_heuristic", "channel_width", "narrow_channel", "floorplan", "routing_congestion"],
        aliases=["通道宽度", "宏通道", "布线通道", "死区", "窄缝", "面对面引脚"],
        evidence_refs=[{"path": "EDA-PD-02/docs/EDA-PD-02_接口约定_v1.md", "sha256": h_pd02("docs/EDA-PD-02_接口约定_v1.md"), "kind": "doc_snapshot"}],
    ))

    entries.append(make_entry(
        entry_id="KB-HEU-003",
        title="高核内互联寄存器型宏的例外规则：不可盲目强制靠四周贴边",
        source_type="expert_heuristic",
        polarity="negative",
        source_ref="宏单元布局Agent项目设计方案_V4.md",
        section_or_page="Sec. 7 (line 197) & EDA-PD-02 KB-LIT-001 limitations",
        content_version=h_v4,
        citation="宏单元布局 Agent 项目设计方案 V4 §7 & SRTP 组会物理设计评审纪要",
        pdks=["pdk_agnostic"],
        stages=["floorplan", "placement", "diagnosis"],
        backend_versions=["*"],
        case_ids=["*"],
        min_macros=1,
        max_macros=None,
        evaluation_levels=["L0_toy_geometry", "L1_real_macro_legal", "L2_std_placement_proxy", "L3_full_backend"],
        preconditions=["存在面积较小、与中央逻辑/数据通路高频互联的寄存器堆或小型 memory 宏"],
        summary="“宏靠四周”并非所有任务的无条件默认规则；对于与核内标准单元高度互联且 IO 亲和度低的小型寄存器型宏，盲目强制靠边会大幅拉长关键数据线长，须先查网表连接度决定适用子集。",
        recommendation="在应用 MS-BOUNDARY_AFFINITY_RATIO 前，先通过输入感知统计每个宏的宏-标准单元线网数与端口亲和度，对高核内互联小宏在 MS-TARGET_SCOPE 中单独建模或采用较小靠边比例 p。",
        rationale="将中央数据通路强耦合的小宏推到远端芯片角会迫使数百条短线拉伸为跨芯片长总线，同时增加线长和拥塞。",
        related_rule_ids=["MS-BOUNDARY_AFFINITY_RATIO", "MS-TARGET_SCOPE"],
        limitations=["若不靠边放在核内，必须严格控制其阻塞与通道宽度以免割裂周边标准单元行"],
        tags=["expert_heuristic", "boundary_affinity", "counterexample", "register_file", "connectivity"],
        aliases=["靠边反例", "寄存器型宏", "高互联宏", "不可盲目靠边", "连接度证据"],
        evidence_refs=[{"path": "宏单元布局Agent项目设计方案_V4.md", "sha256": h_v4, "kind": "doc_snapshot"}],
    ))

    entries.append(make_entry(
        entry_id="KB-HEU-004",
        title="硬宏面积占比与总名义利用率解耦诊断规则（防 60% 利用率假象）",
        source_type="expert_heuristic",
        polarity="positive",
        source_ref="D:/YT/SRTP-EDA/EDA-PD-01/reports/physical_baseline_report.md",
        section_or_page="Sec. II (lines 20-34)",
        content_version=h_pd01("reports/physical_baseline_report.md"),
        citation="EDA-PD-01 物理基线总报告 §二（4 含宏案例静态画像实证发现）",
        pdks=["nangate45", "sky130", "asap7", "pdk_agnostic"],
        stages=["input", "floorplan", "diagnosis"],
        backend_versions=["*"],
        case_ids=["*"],
        min_macros=1,
        max_macros=None,
        evaluation_levels=["L1_real_macro_legal", "L2_std_placement_proxy", "L3_full_backend"],
        preconditions=["开展版图规划前评估核面积裕度与可布局/可布通风险"],
        summary="总名义利用率处于常规 60% 左右时仍可能隐藏严重拥塞危机：当硬宏面积占比 macro_area_ratio 超过 45%（如 swerv 47.42%、bp_fe 47.24%），刚性宏块会急剧压缩合法空隙并诱发 MP 失败或十万级 DRC。",
        recommendation="版图规划感知必须同时报告 nominal_utilization、macro_area_ratio 与 stdcell_util_excl_macro 三项指标，并对 macro_area_ratio 设立显式上限约束 MS-MACRO_AREA_RATIO_CAP（建议风险预警线 0.40–0.45）。",
        rationale="标准单元可细粒度填充零碎空间，而大尺寸硬宏是不可拆分刚体；宏占比逼近半核面积时几何打包自由度骤降。",
        parameter_hints={"empirical_high_risk_macro_area_ratio": 0.45, "recommended_warning_cap": 0.40},
        related_rule_ids=["MS-MACRO_AREA_RATIO_CAP", "MS-CORE_UTILIZATION_RANGE"],
        limitations=["该经验警戒区间基于 Nangate45 四个基准的静态与实测汇总，跨工艺精确阈值需进一步扫描标定"],
        tags=["expert_heuristic", "macro_area_ratio", "utilization", "floorplan_diagnosis", "packing_risk"],
        aliases=["宏占比", "名义利用率", "除宏后单元利用率", "利用率假象", "宏占比警戒线"],
        evidence_refs=[{"path": "EDA-PD-01/reports/physical_baseline_report.md", "sha256": h_pd01("reports/physical_baseline_report.md"), "kind": "doc_snapshot"}],
    ))

    entries.append(make_entry(
        entry_id="KB-HEU-005",
        title="受控扩核（Floorplan Adaptation）的站点网格对齐与长宽比约束规范",
        source_type="expert_heuristic",
        polarity="positive",
        source_ref="docs/QUALIFICATION.md",
        section_or_page="Workbench admission (line 43) & EDA-PD-02 Sec. 5.2",
        content_version=h_ed("docs/QUALIFICATION.md"),
        citation="EDAgent docs/QUALIFICATION.md L43 & EDA-PD-02 接口约定 v1 §5.2",
        pdks=["nangate45", "sky130", "asap7", "pdk_agnostic"],
        stages=["floorplan", "input"],
        backend_versions=["*"],
        case_ids=["*"],
        min_macros=1,
        max_macros=None,
        evaluation_levels=["L1_real_macro_legal", "L2_std_placement_proxy", "L3_full_backend"],
        preconditions=["原始核面积无法合法摆放硬宏，获准创建独立扩核分支"],
        summary="执行受控扩核调整核心区域时，核心宽、高必须严格对齐工艺 core_site 整数网格，保持合理长宽比（MS-ASPECT_RATIO_TARGET），且必须在冻结 manifest 中显式记录 floorplan_adaptation 系数与原核尺寸。",
        recommendation="禁止原地篡改基准核心尺寸；应派生独立扩核分支、按 core_site 步距取整核边界，并标注线性缩放比（如 1.6x 对应面积 2.56x）与理由，供下游重新资格化验证。",
        rationale="未对齐 site 网格会导致标准单元行初始化偏移或合法化错位；未在 manifest 登记的扩核会破坏跨算法公平对比。",
        related_rule_ids=["MS-ASPECT_RATIO_TARGET", "MS-GRID", "MS-CORE_BOUNDARY"],
        limitations=["扩核能缓解宏合法摆放空间不足，但可能加长全局总线长度并加重布线拓扑计算时长"],
        tags=["expert_heuristic", "floorplan_adaptation", "site_grid", "aspect_ratio", "core_resize"],
        aliases=["扩核", "站点网格", "长宽比", "核区放大", "核心对齐"],
        evidence_refs=[{"path": "docs/QUALIFICATION.md", "sha256": h_ed("docs/QUALIFICATION.md"), "kind": "doc_snapshot"}],
    ))

    entries.append(make_entry(
        entry_id="KB-HEU-006",
        title="硬约束冲突处理铁律：定位冲突规则并中止回退，严禁静默放松硬约束",
        source_type="expert_heuristic",
        polarity="negative",
        source_ref="宏单元布局Agent项目设计方案_V4.md",
        section_or_page="Sec. 7 (line 205) & EDA-PD-02 Sec. 5.3 (lines 79-81)",
        content_version=h_v4,
        citation="宏单元布局 Agent 项目设计方案 V4 §7 & EDA-PD-02 接口约定 v1 §5.3",
        pdks=["pdk_agnostic"],
        stages=["floorplan", "placement", "verification", "evolution"],
        backend_versions=["*"],
        case_ids=["*"],
        min_macros=0,
        max_macros=None,
        evaluation_levels=["L0_toy_geometry", "L1_real_macro_legal", "L2_std_placement_proxy", "L3_full_backend"],
        preconditions=["模型构造 ModelSpec 或布局算法求解过程中出现多条硬约束不可同时满足"],
        summary="硬约束冲突（如 movable/fixed 宏集合重叠、最小通道与核心边界互斥）必须严格遵循 conflict_policy=report_and_abort_never_relax_hard_constraints，精准报告冲突规则 ID 并保留历史最佳合法状态。",
        recommendation="遇到不可满足约束时立即终止该候选分支，输出具体违反的 MS-* 规则编号与数值缺口，由人工或宿主决定是否修订任务契约，绝不允许智能体私自放宽间距、忽略阻塞或裁剪固定宏。",
        rationale="静默放松硬约束会制造虚假“成功”解，导致后续物理后端直接崩溃或破坏用户冻结的设计意图。",
        related_rule_ids=["MS-FIXED_MACROS", "MS-CORE_BOUNDARY", "MS-NON_OVERLAP", "MS-MIN_SPACING"],
        limitations=["严格不放松可能导致高紧缩任务快速中止，需要配合清晰的冲突归因诊断信息"],
        tags=["expert_heuristic", "conflict_policy", "hard_constraints", "fail_closed", "ModelSpec"],
        aliases=["约束冲突", "静默放松", "放松约束", "硬约束铁律", "冲突定位"],
        evidence_refs=[{"path": "宏单元布局Agent项目设计方案_V4.md", "sha256": h_v4, "kind": "doc_snapshot"}],
    ))

    entries.append(make_entry(
        entry_id="KB-HEU-007",
        title="L0-L3 分层评价口径严格隔离：代理线长与单元密度不可替代布线拥塞和签核 PPA",
        source_type="expert_heuristic",
        polarity="negative",
        source_ref="dsh/knowledge/main-agent.md",
        section_or_page="lines 3-5 & dsh/tool-library.mjs lines 33, 37",
        content_version=h_ed("dsh/knowledge/main-agent.md"),
        citation="EDAgent dsh/knowledge/main-agent.md & dsh/tool-library.mjs",
        pdks=["pdk_agnostic"],
        stages=["diagnosis", "verification", "optimization"],
        backend_versions=["*"],
        case_ids=["*"],
        min_macros=0,
        max_macros=None,
        evaluation_levels=["L0_toy_geometry", "L1_real_macro_legal", "L2_std_placement_proxy", "L3_full_backend"],
        preconditions=["解读实验结果、对比不同算法或向用户汇报布局质量改进"],
        summary="L0 宏中心 HPWL（抽象单位）、L1/L2 引脚 HPWL（DBU/um）与单元密度均仅是早期几何代理，绝不可跨单位或跨层级直接对比，也不可将单元密度或 DRC 总数等同于实际布线拥塞网格或签核 PPA。",
        recommendation="汇报指标时强制附带 evaluation_stage、单位（grid_unit/DBU/um）及未测项 null 说明；未接入的实际拥塞网格（congestion-map）或签核时序须显式返回 unsupported_metric / null。",
        rationale="宏中心代理线长忽略引脚偏移与金属层资源，单元密度不等于各层绕线需求/容量溢出，混用口径会产生误导性结论。",
        related_rule_ids=["MS-CORE_UTILIZATION_RANGE"],
        limitations=["多层隔离增加了实验记录开销，但对答辩与算法消融对比的严谨性不可或缺"],
        tags=["expert_heuristic", "evaluation_levels", "hpwl", "congestion_map", "unsupported_metric", "signoff"],
        aliases=["分层评价", "代理指标", "拥塞网格", "不可外推", "单位隔离", "签核边界"],
        evidence_refs=[{"path": "dsh/knowledge/main-agent.md", "sha256": h_ed("dsh/knowledge/main-agent.md"), "kind": "doc_snapshot"}],
    ))

    # =========================================================================
    # GROUP C: backend_doc (8 entries) — explicit backend_versions, verified docs
    # =========================================================================
    entries.append(make_entry(
        entry_id="KB-DOC-001",
        title="Sky130 GCD 一阶段 iEDA 管线契约与不支持约束拦截说明",
        source_type="backend_doc",
        polarity="neutral_reference",
        source_ref="dsh/knowledge/real-ieda.md",
        section_or_page="lines 1-36 (Stage dependencies, validation & recovery)",
        content_version=h_ed("dsh/knowledge/real-ieda.md"),
        citation="EDAgent dsh/knowledge/real-ieda.md",
        pdks=["sky130"],
        stages=["input", "floorplan", "placement", "verification"],
        backend_versions=BV_GCD_STAGE1,
        case_ids=["sky130_gcd", "ibench_gcd_legacy"],
        min_macros=0,
        max_macros=0,
        evaluation_levels=["L2_std_placement_proxy"],
        preconditions=["在 Sky130 GCD（0 硬宏）案例上执行 goal=placement_def 流程"],
        summary="一阶段 Sky130 GCD 流程含 import_netlist/floorplan/placement/validate/export_def/finish；当前拒绝非空 blockages/regions/groups，仅验证标准单元布局链路，不可外推至硬宏布局验收。",
        recommendation="每次动作前先查 allowed_actions 并携带最新 state_id；中断后须先 recover 核实持久回执而非原地盲重跑，HPWL 仅在同 DBU 阶段配置下比较。",
        rationale="该配置（sky130_gcd HS / ibench_gcd_legacy HD 255 单元）无硬宏，专为验证网表导入、iPL 布局与新进程 DEF 回读一致性而冻结。",
        related_rule_ids=["MS-BLOCKAGES", "MS-CORE_BOUNDARY"],
        limitations=["不支持硬宏、布线、时序与非空 blockage/region/group 约束；外部 EDA 工具不准入"],
        tags=["backend_doc", "sky130", "gcd", "ieda", "placement_def", "blockages"],
        aliases=["一阶段契约", "无硬宏", "sky130_gcd", "ibench_gcd_legacy", "状态恢复"],
        evidence_refs=[{"path": "dsh/knowledge/real-ieda.md", "sha256": h_ed("dsh/knowledge/real-ieda.md"), "kind": "doc_snapshot"}],
    ))

    entries.append(make_entry(
        entry_id="KB-DOC-002",
        title="Sky130 双 SRAM 样例（sky130_sram_pair）6 阶段稀疏配置与能力边界",
        source_type="backend_doc",
        polarity="neutral_reference",
        source_ref="dsh/knowledge/sram-ieda.md",
        section_or_page="lines 1-16 (Registered two-SRAM placement profile)",
        content_version=h_ed("dsh/knowledge/sram-ieda.md"),
        citation="EDAgent dsh/knowledge/sram-ieda.md",
        pdks=["sky130"],
        stages=["floorplan", "placement", "verification"],
        backend_versions=BV_SRAM_PAIR,
        case_ids=["sky130_sram_pair"],
        min_macros=2,
        max_macros=2,
        evaluation_levels=["L1_real_macro_legal", "L2_std_placement_proxy"],
        preconditions=["在 sky130_sram_pair（top=gcd，64 HS 缓冲 + 2 SRAM 宏）上运行 placement_def"],
        summary="sky130_sram_pair 冻结稀疏配置（目标密度 0.12、64x64 网格、2 CPU / 4 GiB），执行 6 阶段布局与 DEF 回读；原生 placer_run_mp 计算宏坐标后宿主验证并置 FIXED，不覆盖布线/DRC/GDS。",
        recommendation="导入后调用 mp_task_discover 核实已认证的 iEDA iMP 与 iPL 工具卡；仅将其用于宏布局-固定-标准单元布局及回读链路调通，不用于时序/功耗/完整后端评测。",
        rationale="该案例是人工派生的最小双 SRAM 集成验证夹具（非功能处理器），确保原生工具计算全部坐标而宿主专注独立检验。",
        parameter_hints={"target_density": 0.12, "grid": "64x64", "cpu_quota": 2, "memory_gib": 4},
        related_rule_ids=["MS-FIXED_MACROS", "MS-CORE_BOUNDARY", "MS-NON_OVERLAP"],
        limitations=["不支持 CTS、布线、PDN 完整性、DRC、GDS 或真实处理器 PPA 基准"],
        tags=["backend_doc", "sky130_sram_pair", "sram", "macro_placement", "sparse_profile"],
        aliases=["双SRAM", "稀疏配置", "sky130_sram_pair", "集成夹具"],
        evidence_refs=[{"path": "dsh/knowledge/sram-ieda.md", "sha256": h_ed("dsh/knowledge/sram-ieda.md"), "kind": "doc_snapshot"}],
    ))

    entries.append(make_entry(
        entry_id="KB-DOC-003",
        title="iEDA 17 阶段完整后端流程与无 SPEF 诊断时序/抽象 GDS 边界",
        source_type="backend_doc",
        polarity="neutral_reference",
        source_ref="dsh/knowledge/full-ieda.md",
        section_or_page="lines 1-19 (Netlist inputs, validation, readback & scope)",
        content_version=h_ed("dsh/knowledge/full-ieda.md"),
        citation="EDAgent dsh/knowledge/full-ieda.md",
        pdks=["sky130", "nangate45"],
        stages=["clock", "routing", "verification", "diagnosis"],
        backend_versions=BV_GCD_FULL + BV_CATALOG_NG45 + BV_SWERV,
        case_ids=["*"],
        min_macros=0,
        max_macros=None,
        evaluation_levels=["L3_full_backend"],
        preconditions=["执行 goal=full_backend 17 阶段后端工作流并解读 timing/drc/gds 报告"],
        summary="完整后端包含从 import_netlist 到 routed_readback 的 17 阶段；iTO 初始化与 RC 更新寄生假设不同不可误判为增益，独立 timing 无 SPEF 仅作单元延迟诊断，原生 GDS 仅含 LEF 抽象与布线。",
        recommendation="对无 SPEF 寄生提取的流程必须保持签核时序、功耗与 IR 为 null 并写明缺失依赖；KLayout 仅用于独立读取校验抽象 GDS，绝不宣称制造级或时序签核通过。",
        rationale="混淆“工作流 17/17 完成（TARGET_MET）”与“晶圆厂签核清洁”会严重误导物理设计评估；no-op 阶段不得宣称优化收益。",
        limitations=["不具备晶圆厂 stream map、晶体管级 GDS 合并与签核级 RC 提取能力"],
        tags=["backend_doc", "full_backend", "timing", "spef", "abstract_gds", "signoff"],
        aliases=["17阶段", "无SPEF", "诊断时序", "抽象GDS", "制造签核", "KLayout"],
        evidence_refs=[{"path": "dsh/knowledge/full-ieda.md", "sha256": h_ed("dsh/knowledge/full-ieda.md"), "kind": "doc_snapshot"}],
    ))

    entries.append(make_entry(
        entry_id="KB-DOC-004",
        title="routed_def 冻结 IO 引脚层（met3/met4 800 DBU）与 PDN 条纹宽度防 PG DRC 规约",
        source_type="backend_doc",
        polarity="positive",
        source_ref="dsh/knowledge/routed-ieda.md",
        section_or_page="lines 8-15 (IO planning, PDN widths & routing acceptance)",
        content_version=h_ed("dsh/knowledge/routed-ieda.md"),
        citation="EDAgent dsh/knowledge/routed-ieda.md",
        pdks=["sky130"],
        stages=["floorplan", "routing", "verification"],
        backend_versions=BV_GCD_ROUTED,
        case_ids=["ibench_gcd_legacy"],
        min_macros=0,
        max_macros=0,
        evaluation_levels=["L3_full_backend"],
        preconditions=["在 Sky130 HD ibench_gcd_legacy 上执行 routed_def 配置的 IO 与 PDN 规划"],
        summary="routed_def 冻结 IO 自动摆引脚为 met3/met4 800x800 DBU（区别于仅布局配置的 met5/2000），并冻结 PDN 宽度 met1=460 DBU、met4/met5=3200 DBU 以消除早期 480/1600 引发的 PG DRC。",
        recommendation="保持新任务与冻结 IO/PDN 契约一致并在 floorplan 后独立核查宽度；布线验收须同时满足 route_complete=true 与总/已布线网数一致，不得仅凭 exit 0 放行。",
        rationale="早期 480/1600 DBU 电源宽度直接触发 PG DRC 违例；冻结层别与尺寸防止跨配置误标与隐蔽退化。",
        parameter_hints={"io_layers": "met3/met4", "io_pin_size_dbu": 800, "pdn_met1_width_dbu": 460, "pdn_met4_met5_width_dbu": 3200},
        limitations=["PDN 宽度核查不认证电气连通性、载流能力或 IR 压降；仅适用于 ibench_gcd_legacy"],
        tags=["backend_doc", "routed_def", "pdn", "io_pins", "pg_drc", "sky130"],
        aliases=["电源条纹", "电源宽度", "PG_DRC", "IO引脚层", "met3", "met4", "route_complete"],
        evidence_refs=[{"path": "dsh/knowledge/routed-ieda.md", "sha256": h_ed("dsh/knowledge/routed-ieda.md"), "kind": "doc_snapshot"}],
    ))

    entries.append(make_entry(
        entry_id="KB-DOC-005",
        title="中规模 AES V5 后端预算、1 GiB 单文件存储上限与未验证环境变量红线",
        source_type="backend_doc",
        polarity="negative",
        source_ref="dsh/knowledge/aes-ieda.md",
        section_or_page="lines 15-23 (Budgets, router pin, unverified env vars & V5 storage)",
        content_version=h_ed("dsh/knowledge/aes-ieda.md"),
        citation="EDAgent dsh/knowledge/aes-ieda.md",
        pdks=["sky130"],
        stages=["routing", "verification", "diagnosis"],
        backend_versions=BV_AES_V5,
        case_ids=["aes_sky130_t", "aes_legacy", "aes_core_sky130_t"],
        min_macros=0,
        max_macros=0,
        evaluation_levels=["L3_full_backend"],
        preconditions=["在 Sky130 中规模 AES（9k–20k 标准单元，0 宏）上执行 full_backend V5 配置"],
        summary="AES V5 锁定 4 线程/8 GiB、非布线 1800s、布线 21600s，并将单文件上限从 V4 触发超限的 256 MiB 升至 1 GiB（工作区 4 GiB）以保留全量 DRC 明细；禁止仅凭环境变量宣称控制布线迭代或内存上限。",
        recommendation="永远以原生日志解析出的 routing_capabilities.observed 与 quality_feedback 为准，拒绝截断 DRC 明细验收；不得将历史失败的 V3/V4 运行冒充合格基线。",
        rationale="V4 首次 AES DRC 报告超过 256 MiB 上限导致失败；环境变量（如 IEDA_RT_MAX_ITERATIONS）若未在原生日志证实生效即属 UNVERIFIED。",
        parameter_hints={"cpu_threads": 4, "memory_gib": 8, "routing_budget_s": 21600, "max_file_gib": 1, "max_workspace_gib": 4},
        limitations=["三套 AES 案例均为 0 硬宏设计，绝不可据此宣称硬宏流程通过"],
        tags=["backend_doc", "aes", "storage_limit", "env_var", "routing_budget", "drc"],
        aliases=["存储上限", "环境变量", "单文件上限", "V5配置", "AES基线", "截断验收"],
        evidence_refs=[{"path": "dsh/knowledge/aes-ieda.md", "sha256": h_ed("dsh/knowledge/aes-ieda.md"), "kind": "doc_snapshot"}],
    ))

    entries.append(make_entry(
        entry_id="KB-DOC-006",
        title="OpenROAD Hier-RTLMP 与 iEDA iPL 跨工具宏布局集成契约（nangate-macro-smoke-v1）",
        source_type="backend_doc",
        polarity="neutral_reference",
        source_ref="dsh/knowledge/real-openroad.md",
        section_or_page="lines 1-19 & macro_agent/openroad_stages.py lines 1-139",
        content_version=h_ed("dsh/knowledge/real-openroad.md"),
        citation="EDAgent dsh/knowledge/real-openroad.md & macro_agent/openroad_stages.py",
        pdks=["nangate45"],
        stages=["floorplan", "placement", "verification"],
        backend_versions=BV_OPENROAD_SMOKE,
        case_ids=["*"],
        min_macros=1,
        max_macros=20,
        evaluation_levels=["L1_real_macro_legal", "L2_std_placement_proxy"],
        preconditions=["在 nangate-macro-smoke-v1 配置下串联 OpenROAD Hier-RTLMP 宏布局与 iEDA iPL 标准单元布局"],
        summary="跨工具夹具由 OpenROAD Hier-RTLMP 摆放 10 个初始未放硬宏，宿主检验几何并锁定 FIXED 后交 iEDA iPL 放标准单元，再由新 OpenDB 进程回读校验；不支持的 halo/fence/blockage 必须报能力缺口而非静默丢弃。",
        recommendation="调用前核对工具卡与该适配器版本兼容；一旦用户需求包含该适配器未支持的 halo/fence/blockage，直接登记 capability_gap 并停止，不可悄悄忽略约束继续执行。",
        rationale="跨 EDA 工具交接最易因约束字段语义丢失导致静默违规；新鲜 OpenDB 回读与能力缺口阻断可守住数据边界。",
        related_rule_ids=["MS-FIXED_MACROS", "MS-MACRO_HALO", "MS-BLOCKAGES"],
        limitations=["该夹具仅含 10 宏与 8 个 BUF_X1，非工业基准，不提供时序、功耗或布线拥塞数据"],
        tags=["backend_doc", "openroad", "hier_rtlmp", "ieda", "cross_tool_handoff", "capability_gap"],
        aliases=["跨工具交接", "OpenROAD集成", "Hier_RTLMP", "能力缺口", "OpenDB回读"],
        evidence_refs=[
            {"path": "dsh/knowledge/real-openroad.md", "sha256": h_ed("dsh/knowledge/real-openroad.md"), "kind": "doc_snapshot"},
            {"path": "macro_agent/openroad_stages.py", "sha256": h_ed("macro_agent/openroad_stages.py"), "kind": "doc_snapshot"},
        ],
    ))

    entries.append(make_entry(
        entry_id="KB-DOC-007",
        title="证据驱动主智能体质量修复、单因素隔离实验与防减层误区准则",
        source_type="backend_doc",
        polarity="positive",
        source_ref="dsh/knowledge/main-decision.md",
        section_or_page="lines 1-11 (Evidence-driven main-agent decisions)",
        content_version=h_ed("dsh/knowledge/main-decision.md"),
        citation="EDAgent dsh/knowledge/main-decision.md",
        pdks=["nangate45", "sky130"],
        stages=["diagnosis", "optimization", "routing"],
        backend_versions=BV_ALL_IEDA,
        case_ids=["*"],
        min_macros=0,
        max_macros=None,
        evaluation_levels=["L2_std_placement_proxy", "L3_full_backend"],
        preconditions=["面对残留 DRC 热点并计划开展主智能体受控实验或局部修复"],
        summary="单一 DRC 总数不能定位根因，须先查询线网、引脚、轨道、障碍物与分支；实验在隔离目录复用哈希基线且每次只改单一声明因子，复用既有负样本不重踩坑，减少布线层不是可靠修复（可能加剧拥塞短路）。",
        recommendation="先采集局部几何与分规则 DRC 证据，设计单因素实验并用同版检查器对比分项与总数；若出现回退、缺连通证据、无改善或预算耗尽，立即停止并保留基线。",
        rationale="局部几何证据绑定父 DEF 哈希且不可外推至全芯片；减少金属层压缩绕线容量常导致短路不降反升。",
        limitations=["一阶段受控实验工具绝不覆写生产基线产物，也非通用全芯片自动重布线器"],
        tags=["backend_doc", "quality_repair", "single_factor", "metal_short", "layer_reduction_pitfall"],
        aliases=["单因素实验", "减少金属层", "质量修复", "热点诊断", "保留基线"],
        evidence_refs=[{"path": "dsh/knowledge/main-decision.md", "sha256": h_ed("dsh/knowledge/main-decision.md"), "kind": "doc_snapshot"}],
    ))

    entries.append(make_entry(
        entry_id="KB-DOC-008",
        title="iBench 50 案例工艺覆盖、四级资格化证据与 ICS55 缺库/8 GiB 内存上限说明",
        source_type="backend_doc",
        polarity="neutral_reference",
        source_ref="docs/QUALIFICATION.md",
        section_or_page="lines 19-48 & docs/CASE_MATRIX.md lines 1-56",
        content_version=h_ed("docs/QUALIFICATION.md"),
        citation="EDAgent docs/QUALIFICATION.md & docs/CASE_MATRIX.md",
        pdks=["nangate45", "sky130", "asap7", "ics55"],
        stages=["input", "verification", "diagnosis"],
        backend_versions=BV_CATALOG_NG45 + BV_SWERV + BV_GCD_FULL + BV_AES_V5,
        case_ids=["*"],
        min_macros=0,
        max_macros=220,
        evaluation_levels=["L1_real_macro_legal", "L3_full_backend"],
        preconditions=["评估 iBench 50 案例目录中某设计是否具备在线完整后端运行资格"],
        summary="资格化严格区分四级证据：Inputs located -> Imported DEF -> Endpoint match -> Full back end；目录元数据存在不等于可运行，7 个 ICS55 案例缺工艺 LEF/Liberty 暂未准入，Vortex/WUKONG 超 8 GiB 内存上限导入失败。",
        recommendation="向工作台或实验计划选取基准时，必须读取 worker 实时重算的可运行列表与完整证据等级；避免对缺少工艺库的 ICS55 或百万门级超内存网表发起完整后端任务。",
        rationale="在 36 个输入完整的扩展案例中，34 个通过端点核验（含 220 宏 BP Quad 三工艺），但在线完整后端资格需逐案复验全部 17 阶段回执。",
        parameter_hints={"worker_address_space_gib": 8, "ics55_pending_cases": 7, "endpoint_verified_additional_cases": 34},
        limitations=["21 个共享归档中的 2D 基线布线记录与原生 EDAgent 回执口径独立，不可混为一谈"],
        tags=["backend_doc", "qualification", "case_matrix", "ics55", "memory_limit", "ibench"],
        aliases=["资格化", "四级证据", "案例矩阵", "ICS55缺库", "内存上限", "工作台准入"],
        evidence_refs=[
            {"path": "docs/QUALIFICATION.md", "sha256": h_ed("docs/QUALIFICATION.md"), "kind": "doc_snapshot"},
            {"path": "docs/CASE_MATRIX.md", "sha256": h_ed("docs/CASE_MATRIX.md"), "kind": "doc_snapshot"},
        ],
    ))

    # =========================================================================
    # GROUP D: project_api (10 entries) — exact EDAgent source APIs & gates
    # =========================================================================
    entries.append(make_entry(
        entry_id="KB-IEDA-001",
        title="iEDA 宏布局冻结后标准单元 (-1,-1) 哨兵坐标恢复规范（macro_stages.accept_macro_candidate）",
        source_type="project_api",
        polarity="neutral_reference",
        source_ref="macro_agent/macro_stages.py",
        section_or_page="lines 20-40 & 108-119 (accept_macro_candidate)",
        content_version=h_ed("macro_agent/macro_stages.py"),
        citation="EDAgent macro_agent/macro_stages.py",
        pdks=["sky130", "nangate45"],
        stages=["placement", "verification"],
        backend_versions=BV_SRAM_PAIR + BV_CATALOG_NG45 + BV_SWERV,
        case_ids=["*"],
        min_macros=1,
        max_macros=None,
        evaluation_levels=["L1_real_macro_legal", "L2_std_placement_proxy", "L3_full_backend"],
        preconditions=["使用 iEDA placer_run_mp 生成 native_macros.def 并准备冻结硬宏进入 iPL 标准单元布局"],
        summary="placer_run_mp 导出 DEF 时会将原始 UNPLACED 标准单元写为 PLACED (-1,-1) N；冻结硬宏为 FIXED 时仅允许将原 UNPLACED 哨兵还原为 UNPLACED，并校验其余语义不变。",
        recommendation="执行宏位置冻结写回 macros_fixed.def 时，按 accept_macro_candidate 严格区分硬宏 FIXED 改写与 (-1,-1) 哨兵还原，禁止改动任何网表连接、端口或其他单元状态。",
        rationale="该等价变换源于 iEDA 内部坐标导出格式；显式登记为 EQUIVALENT_TRANSFORM 可避免 DEF 回读一致性校验误报，同时防止非法坐标泄漏入标准单元布局。",
        related_rule_ids=["MS-FIXED_MACROS"],
        limitations=["仅适用于输入 DEF 中原本为 UNPLACED 的标准单元；若已布局单元出现 (-1,-1) 仍属真实错误"],
        tags=["project_api", "iEDA", "DEF", "readback", "sentinel", "macro_freeze"],
        aliases=["回读", "哨兵坐标", "固定宏", "UNPLACED", "macros_fixed", "accept_macro_candidate"],
        evidence_refs=[{"path": "macro_agent/macro_stages.py", "sha256": h_ed("macro_agent/macro_stages.py"), "kind": "doc_snapshot"}],
    ))

    entries.append(make_entry(
        entry_id="KB-API-001",
        title="独立扁平布局 DEF 合法性 Fail-Closed 校验接口（def_validation.validate_placement）",
        source_type="project_api",
        polarity="positive",
        source_ref="macro_agent/def_validation.py",
        section_or_page="lines 18-161 (read_def, lef_cells & validate_placement)",
        content_version=h_ed("macro_agent/def_validation.py"),
        citation="EDAgent macro_agent/def_validation.py",
        pdks=["sky130", "nangate45"],
        stages=["placement", "verification"],
        backend_versions=BV_ALL_IEDA + BV_OPENROAD_SMOKE,
        case_ids=["*"],
        min_macros=0,
        max_macros=None,
        evaluation_levels=["L1_real_macro_legal", "L2_std_placement_proxy", "L3_full_backend"],
        preconditions=["需在原生工具自检之外对布局输出 DEF 执行宿主独立合法性验证"],
        summary="def_validation.validate_placement 独立于 iEDA 执行 Fail-Closed 校验：核查输入实例守恒、普通线网连通性、固定单元不动、Die/Core 边界、基于 LEF 尺寸的零重叠及行站点朝向，不支持字段直接报错。",
        recommendation="每次宏布局或标准单元布局产出候选 DEF 后，必须叠加调用 validate_placement 与原生 iPL 检查，绝不单凭工具退出码 0 接受布局结果。",
        rationale="独立解析器与原生工具共享零内存状态，可捕捉静默丢实例、固定宏漂移、越界与重叠等严重几何缺陷。",
        related_rule_ids=["MS-CORE_BOUNDARY", "MS-FIXED_MACROS", "MS-NON_OVERLAP", "MS-GRID"],
        limitations=["仅覆盖已支持的扁平布局 DEF 子集，不替代时序、引脚访问或制造 DRC 检查"],
        tags=["project_api", "def_validation", "legality", "fail_closed", "non_overlap"],
        aliases=["独立合法性校验", "布局检验", "DEF校验", "validate_placement", "零重叠检验"],
        evidence_refs=[{"path": "macro_agent/def_validation.py", "sha256": h_ed("macro_agent/def_validation.py"), "kind": "doc_snapshot"}],
    ))

    entries.append(make_entry(
        entry_id="KB-API-002",
        title="单端口 IO 语法等价适配规范（def_io_compat.convert）规避 iDB 陈旧均值缺陷",
        source_type="project_api",
        polarity="positive",
        source_ref="macro_agent/def_io_compat.py",
        section_or_page="lines 1-102 (convert, equivalent & write_equivalent)",
        content_version=h_ed("macro_agent/def_io_compat.py"),
        citation="EDAgent macro_agent/def_io_compat.py & docs/QUALIFICATION.md L45",
        pdks=["nangate45", "sky130"],
        stages=["input", "floorplan", "verification"],
        backend_versions=BV_CATALOG_NG45 + BV_SWERV + BV_GCD_FULL + BV_AES_V5,
        case_ids=["*"],
        min_macros=0,
        max_macros=None,
        evaluation_levels=["L1_real_macro_legal", "L2_std_placement_proxy", "L3_full_backend"],
        preconditions=["使用旧版 iDB 读取器加载含 IO 引脚坐标的 DEF 并需防止 IO 均值解析偏差"],
        summary="def_io_compat.convert 在单趟扫描中将 PINS 段重写为等价单 PORT 语法，并通过 equivalent() 核验名称、几何、连通、位置与朝向零变化；遇多端口或不支持 IO 声明直接 Fail-Closed 拒绝。",
        recommendation="跨阶段适配 DEF 给 iDB 读取时调用 write_equivalent 并保留等价检查回执；严禁把该输入语法适配器误称为 IO 布局器或修改原生二进制行为。",
        rationale="该等价转换解决了特定 iDB 读取器对 IO 引脚坐标的陈旧均值 bug，同时以单趟 O(N) 重写避免逐引脚扫描性能退化。",
        limitations=["仅支持单 PORT 引脚语法；多端口 IO 必须失败中止而非猜测降级"],
        tags=["project_api", "def_io_compat", "io_pins", "idb", "readback", "single_port"],
        aliases=["单端口适配", "IO语法兼容", "iDB均值缺陷", "def_io_compat", "PINS段"],
        evidence_refs=[{"path": "macro_agent/def_io_compat.py", "sha256": h_ed("macro_agent/def_io_compat.py"), "kind": "doc_snapshot"}],
    ))

    entries.append(make_entry(
        entry_id="KB-API-003",
        title="iDRC 最终 Marker 与过滤前集群候选计数对账规范（drc_counts.reconcile）",
        source_type="project_api",
        polarity="neutral_reference",
        source_ref="macro_agent/drc_counts.py",
        section_or_page="lines 1-187 (marker_stream, reconcile & runtime_identity)",
        content_version=h_ed("macro_agent/drc_counts.py"),
        citation="EDAgent macro_agent/drc_counts.py",
        pdks=["nangate45", "sky130"],
        stages=["verification", "diagnosis"],
        backend_versions=BV_ALL_IEDA,
        case_ids=["*"],
        min_macros=0,
        max_macros=None,
        evaluation_levels=["L3_full_backend"],
        preconditions=["核对 iDRC 运行日志总数与最终 drc.rpt 违例明细条数是否一致"],
        summary="drc_counts.reconcile 严格区分运行时过滤前每集群候选计数（pre_filter_per_cluster_candidates）与最终去重后的 drc.rpt marker 数，且生产者白名单锁定具体二进制 SHA-256 而非工具名。",
        recommendation="解析 iDRC 产物时务必调用 reconcile 同时输出规则分项统计与二进制身份；遇到未知哈希生产者须触发保守计数差异阻断（unverified_native_duplicate_removal）。",
        rationale="防止未知二进制版本静默丢弃真实 DRC 违例或将过滤前候选数误报为最终违例总数。",
        limitations=["计数对账通过仅确保统计口径一致，不代表规则覆盖完整或签核清洁"],
        tags=["project_api", "drc_counts", "reconcile", "pre_filter", "idrc", "verification"],
        aliases=["DRC对账", "过滤前候选", "最终marker", "违例计数", "drc_counts"],
        evidence_refs=[{"path": "macro_agent/drc_counts.py", "sha256": h_ed("macro_agent/drc_counts.py"), "kind": "doc_snapshot"}],
    ))

    entries.append(make_entry(
        entry_id="KB-API-004",
        title="布线质量审计与候选晋升 Fail-Closed 门禁（route_quality.compare_candidates）",
        source_type="project_api",
        polarity="positive",
        source_ref="macro_agent/route_quality.py",
        section_or_page="lines 19-125 (routing_capabilities, preservation, compare_candidates, audit_stage)",
        content_version=h_ed("macro_agent/route_quality.py"),
        citation="EDAgent macro_agent/route_quality.py",
        pdks=["nangate45", "sky130"],
        stages=["routing", "optimization", "verification"],
        backend_versions=BV_ALL_IEDA,
        case_ids=["*"],
        min_macros=0,
        max_macros=None,
        evaluation_levels=["L3_full_backend"],
        preconditions=["比较实验布线候选与生产基线并决定是否晋升"],
        summary="route_quality.compare_candidates 仅基于观测证据执行 Fail-Closed 候选对比：要求前后实例与连通性完全保留、分规则 DRC 与总数同步核查；任何回退或缺失连通证据一律拒绝晋升。",
        recommendation="在所有布线调参或局部修复实验结束时调用 audit_stage 与 compare_candidates，将“实验性改善”与“经验证的修复/签核”严格区分，绝不覆写生产基线。",
        rationale="只看总 DRC 下降可能掩盖关键短路项回退或悄悄丢失未布线网络，必须以全量保存与分项对比兜底。",
        limitations=["仅作只读证据审计，不执行任何原生布线重试或自动修复动作"],
        tags=["project_api", "route_quality", "candidate_admission", "drc", "preservation"],
        aliases=["布线质量审计", "候选对比", "连通性保留", "route_quality", "晋升门禁"],
        evidence_refs=[{"path": "macro_agent/route_quality.py", "sha256": h_ed("macro_agent/route_quality.py"), "kind": "doc_snapshot"}],
    ))

    entries.append(make_entry(
        entry_id="KB-API-005",
        title="Hold 时序修复成本-收益宿主审核门禁（hold_policy.review）",
        source_type="project_api",
        polarity="positive",
        source_ref="macro_agent/hold_policy.py",
        section_or_page="lines 1-49 (POLICY hold-cost-review-v1 & review)",
        content_version=h_ed("macro_agent/hold_policy.py"),
        citation="EDAgent macro_agent/hold_policy.py",
        pdks=["nangate45", "sky130"],
        stages=["clock", "optimization", "verification"],
        backend_versions=BV_ALL_IEDA,
        case_ids=["*"],
        min_macros=0,
        max_macros=None,
        evaluation_levels=["L3_full_backend"],
        preconditions=["在 to_hold 阶段评估插缓冲器修复 hold 违例的面积、线网与时序代价"],
        summary="宿主策略 hold-cost-review-v1 强制校验：连通性必须通过、面积增幅 <=20%、线网增幅 <=20%、setup/hold slack >=0.0 ns 且 setup TNS 零回退；模型自然语言理由不得绕过门禁。",
        recommendation="复用 DRV 检查点开展 hold 缓冲器成本筛选（默认预算 600s/单次、1800s/总轮次）；候选未通过 hold_policy.review 时自动拒绝并保留原检查点。",
        rationale="无节制插入 hold 缓冲器会急剧推高面积、线网拥塞并破坏 setup 时序，硬性宿主门槛可防止失控劣化。",
        parameter_hints={"max_area_growth": 0.20, "max_net_growth": 0.20, "setup_slack_floor_ns": 0.0, "hold_slack_floor_ns": 0.0, "max_native_seconds": 600},
        limitations=["属无 SPEF 诊断筛选工程策略，不代表签核最优解"],
        tags=["project_api", "hold_policy", "timing", "buffer_insertion", "area_budget"],
        aliases=["保持时间策略", "hold修复", "面积增幅上限", "缓冲器代价", "hold_policy"],
        evidence_refs=[{"path": "macro_agent/hold_policy.py", "sha256": h_ed("macro_agent/hold_policy.py"), "kind": "doc_snapshot"}],
    ))

    entries.append(make_entry(
        entry_id="KB-API-006",
        title="整数 DBU 引脚级 HPWL 独立重算接口（pin_metrics.measure / audit）",
        source_type="project_api",
        polarity="neutral_reference",
        source_ref="macro_agent/pin_metrics.py",
        section_or_page="lines 1-67 (library, transform, measure & audit)",
        content_version=h_ed("macro_agent/pin_metrics.py"),
        citation="EDAgent macro_agent/pin_metrics.py",
        pdks=["nangate45"],
        stages=["placement", "verification", "diagnosis"],
        backend_versions=BV_CATALOG_NG45 + BV_SWERV + BV_OPENROAD_SMOKE,
        case_ids=["*"],
        min_macros=0,
        max_macros=None,
        evaluation_levels=["L1_real_macro_legal", "L2_std_placement_proxy", "L3_full_backend"],
        preconditions=["在 Nangate45 矩形 IO 配置上独立核验原生工具汇报的布局期 HPWL"],
        summary="pin_metrics.measure 依据 LEF 引脚几何与单元朝向变换矩阵在整数 DBU 上独立计算全网引脚级 HPWL，并由 audit() 与原生摘要对账；不支持的非矩形几何直接 Fail-Closed 失败。",
        recommendation="在 L1–L3 评价层级采用 pin_metrics.measure 独立重算 pin_based_hpwl_um（须显式绑定 dbu_per_micron=2000），严禁轻信算法自报或跨单位直接比较。",
        rationale="整数 DBU 计算避免浮点舍入漂移，保证主机与服务器、跨运行间的绝对确定性复算。",
        parameter_hints={"nangate45_dbu_per_micron": 2000},
        limitations=["仅度量布局期半周线长，不是实际布线线长或拥塞度量"],
        tags=["project_api", "pin_metrics", "pin_based_hpwl", "dbu", "independent_evaluator"],
        aliases=["引脚级HPWL", "独立重算", "整数DBU", "pin_metrics", "线长对账"],
        evidence_refs=[{"path": "macro_agent/pin_metrics.py", "sha256": h_ed("macro_agent/pin_metrics.py"), "kind": "doc_snapshot"}],
    ))

    entries.append(make_entry(
        entry_id="KB-API-007",
        title="扁平映射 Verilog 导入与总线端点一致性校验（netlist_check.verify_import）",
        source_type="project_api",
        polarity="positive",
        source_ref="macro_agent/netlist_check.py",
        section_or_page="lines 1-111 (liberty_bus_ports, parse_flat & verify_import)",
        content_version=h_ed("macro_agent/netlist_check.py"),
        citation="EDAgent macro_agent/netlist_check.py",
        pdks=["nangate45", "sky130", "asap7"],
        stages=["input", "verification"],
        backend_versions=BV_ALL_IEDA + BV_OPENROAD_SMOKE,
        case_ids=["*"],
        min_macros=0,
        max_macros=None,
        evaluation_levels=["L1_real_macro_legal", "L2_std_placement_proxy", "L3_full_backend"],
        preconditions=["完成 import_netlist 生成初始 DEF 后，独立核查逻辑网表与物理 DEF 的电气等价性"],
        summary="netlist_check.verify_import 结合 Liberty 总线端口位宽独立解析扁平映射 Verilog，与导出 DEF 的线网电气端点划分逐位比对（支持双向端口与经核验的 tie-cell/缓冲器收缩）。",
        recommendation="在每个新案例导入后执行 verify_import，对归一化网表同时核查原始网表哈希、tie-cell 增量与端口总线范围，防止导入阶段悄悄断网或位宽错连。",
        rationale="多比特 SRAM 地址/数据总线在网表转 DEF 时极易因位序或别名字面差异出现悬空，独立端点等价类校验可彻底堵住该漏洞。",
        limitations=["仅支持已登记的扁平命名端口映射 Verilog 子集；层次化未展平网表需先做可溯源归一化"],
        tags=["project_api", "netlist_check", "verilog", "liberty_bus", "endpoint_match"],
        aliases=["网表校验", "总线位宽", "端点一致", "导入核验", "netlist_check"],
        evidence_refs=[{"path": "macro_agent/netlist_check.py", "sha256": h_ed("macro_agent/netlist_check.py"), "kind": "doc_snapshot"}],
    ))

    entries.append(make_entry(
        entry_id="KB-API-008",
        title="上下文压缩对检索结果字段的硬依赖与 240 字符无损摘要契约（dsh/context-manager.mjs）",
        source_type="project_api",
        polarity="neutral_reference",
        source_ref="dsh/context-manager.mjs",
        section_or_page="lines 74-90 (compactMessages retrieved_knowledge projection)",
        content_version=h_ed("dsh/context-manager.mjs"),
        citation="EDAgent dsh/context-manager.mjs & EDA-PD-02 接口约定 v1 §二",
        pdks=["pdk_agnostic"],
        stages=["diagnosis", "evolution"],
        backend_versions=BV_ALL_VERIFIED_RUNTIME,
        case_ids=["*"],
        min_macros=0,
        max_macros=None,
        evaluation_levels=["L0_toy_geometry", "L1_real_macro_legal", "L2_std_placement_proxy", "L3_full_backend"],
        preconditions=["检索系统向 DSH 智能体上下文管理器返回 retrieved_knowledge 供长会话压缩"],
        summary="dsh/context-manager.mjs 压缩历史检索记录时固定读取顶层 query/status/evidence_ref 及每条命中的 chunk_id/source_ref/section_or_page 与 text.slice(0,240)；条目 summary 严控 <=240 字符确保截断无损。",
        recommendation="所有检索响应必须 100% 保留上述字段名，并将核心结论前置写入 content.summary（<=240 字符），使上下文超预算裁剪后仍完整保留可追溯证据与决策要点。",
        rationale="若字段改名或核心结论写在 240 字符之后，长任务触发上下文压缩时将丢失出处或截断关键阈值。",
        parameter_hints={"max_summary_chars": 240},
        limitations=["压缩后完整推荐正文需通过 full_result_archive / evidence_ref 回读"],
        tags=["project_api", "context_manager", "context_compaction", "retrieval_api", "excerpt_240"],
        aliases=["上下文压缩", "240字符", "检索字段契约", "context_manager", "截断无损"],
        evidence_refs=[{"path": "dsh/context-manager.mjs", "sha256": h_ed("dsh/context-manager.mjs"), "kind": "doc_snapshot"}],
    ))

    entries.append(make_entry(
        entry_id="KB-API-009",
        title="工具库 9 阶段词表对齐与短期反思禁止直入长期库门禁（tool-library.mjs & decision-context.mjs）",
        source_type="project_api",
        polarity="positive",
        source_ref="dsh/tool-library.mjs",
        section_or_page="tool-library.mjs L12-44 & decision-context.mjs L50-70",
        content_version=h_ed("dsh/tool-library.mjs"),
        citation="EDAgent dsh/tool-library.mjs & dsh/decision-context.mjs",
        pdks=["pdk_agnostic"],
        stages=["input", "floorplan", "placement", "clock", "routing", "optimization", "verification", "diagnosis", "evolution"],
        backend_versions=BV_ALL_VERIFIED_RUNTIME,
        case_ids=["*"],
        min_macros=0,
        max_macros=None,
        evaluation_levels=["L0_toy_geometry", "L1_real_macro_legal", "L2_std_placement_proxy", "L3_full_backend"],
        preconditions=["Dispatcher 联合检索工具卡与专家知识，或智能体调用 mp_agent_reflect 记录任务内复盘"],
        summary="知识库阶段标签与 dsh/tool-library.mjs 9 阶段词表（input/floorplan/placement/clock/routing/optimization/verification/diagnosis/evolution）1:1 对齐；decision-context.reflect() 产出强制标注 validation=unverified、promotion=none，严禁直入长期库。",
        recommendation="Dispatcher 按统一 9 阶段枚举同步过滤工具卡与知识条目；短期反思仅服务当前会话调试，晋升长期知识库必须走宿主复核（host_verified=true + evidence_refs SHA-256）。",
        rationale="统一阶段词表消除智能体与知识库间的接口失配；强制隔离短期未验证假设防止单次偶然失败污染全局知识库。",
        limitations=["工具卡检索命中仅表示接口已登记，实际可执行性仍由当前任务状态与宿主门禁复核"],
        tags=["project_api", "tool_library", "decision_context", "stage_vocabulary", "admission_gate", "reflexion"],
        aliases=["9阶段词表", "工具卡", "短期复盘", "入库门禁", "Dispatcher", "reflect"],
        evidence_refs=[
            {"path": "dsh/tool-library.mjs", "sha256": h_ed("dsh/tool-library.mjs"), "kind": "doc_snapshot"},
            {"path": "dsh/decision-context.mjs", "sha256": h_ed("dsh/decision-context.mjs"), "kind": "doc_snapshot"},
        ],
    ))

    # =========================================================================
    # GROUP E: success_case (7 entries) — host_verified=True + real SHA-256s
    # =========================================================================
    entries.append(make_entry(
        entry_id="KB-DRC-001",
        title="tinyram 完整 17 阶段后端工作流认证与残留原生 DRC 1041 项质量基线",
        source_type="success_case",
        polarity="neutral_reference",
        source_ref="/home/lxq_intern/ibench-demo/main-agent-remote-v1/runs/remote-dd07d4706ec85d914e6a4d10/acceptance.json",
        section_or_page="acceptance.json & metrics.json (17/17 stages, 2026-11-27)",
        content_version=sm["tinyram"]["routing"]["evidence_sha256"],
        citation="EDAgent tinyram full_backend server run remote-dd07d4706ec85d914e6a4d10",
        pdks=["nangate45"],
        stages=["routing", "verification", "diagnosis", "optimization"],
        backend_versions=BV_CATALOG_NG45,
        case_ids=["tinyram"],
        min_macros=2,
        max_macros=2,
        evaluation_levels=["L3_full_backend"],
        preconditions=["在当前部署上运行 tinyram goal=full_backend 并评估 DRC 与布线质量基线"],
        summary="tinyram（2 个 fakeram45_32x32 宏，宏占比 17.75%，名义利用率 59.55%）可完整跑通 17/17 阶段，但基线残留 1041 项原生 DRC（metal_short 986），route_complete=false 且无 SPEF 签核时序。",
        recommendation="将 1041 项 DRC 与 28,199.83 um 布局期 pin-HPWL 作为 tinyram 不可变优化基线；开展 DRC 演化或宏通道调优时必须核对全部违例分项且禁止将工作流通过宣称为签核清洁。",
        rationale="goal_certified=true 仅认证 17 阶段端到端复现；16 项 foundry 规则未支持且无寄生提取，作为当前唯一在线含宏完整后端基线冻结。",
        parameter_hints={
            "baseline_drc_total": 1041,
            "baseline_metal_short": 986,
            "baseline_overlap": 192,
            "baseline_cut_short": 21,
            "baseline_placement_hpwl_um": 28199.8265,
        },
        related_rule_ids=["MS-CHANNEL_WIDTH", "MS-MACRO_HALO"],
        limitations=["仅代表 tinyram 在当前 iEDA 构建与默认配置下的基线，不适用于其他工艺或宏规模"],
        tags=["success_case", "tinyram", "DRC", "baseline", "metal_short", "signoff_boundary"],
        aliases=["DRC违例", "金属短路", "基线", "签核边界", "1041", "tinyram完整后端"],
        verification_status="verified_from_run",
        host_verified=True,
        state_id="3bef2b4c287e5596b148e4b2dedb0342d4d831ab148f36b7f5e458cdde2aa5f6",
        evidence_refs=[
            {
                "path": "/home/lxq_intern/ibench-demo/main-agent-remote-v1/runs/remote-dd07d4706ec85d914e6a4d10/acceptance.json",
                "sha256": sm["tinyram"]["routing"]["evidence_sha256"],
                "kind": "acceptance",
            },
            {
                "path": "/home/lxq_intern/ibench-demo/main-agent-remote-v1/cases/ibench/tinyram/qualification.json",
                "sha256": sm["tinyram"]["drc"]["evidence_sha256"],
                "kind": "stage_receipt",
            },
        ],
        metrics_snapshot={
            "instances": 3053,
            "hard_macros": 2,
            "macro_area_ratio": 0.177481,
            "hpwl_microns": 28199.8265,
            "drc_violations": 1041,
            "timing": None,
            "congestion": None,
            "power": None,
        },
        reviewed_at="2026-12-12",
    ))

    entries.append(make_entry(
        entry_id="KB-SUC-001",
        title="tinyram 静态物理画像（2×复算一致）与 L1/L3 双向 DEF 回读一致性基线",
        source_type="success_case",
        polarity="positive",
        source_ref="D:/YT/SRTP-EDA/EDA-PD-01/data/profile/tinyram.profile.json",
        section_or_page="E2 profile (2x sha 3a50028b4981) & E4 roundtrip L1/L3 PASS",
        content_version=h_pd01("data/profile/tinyram.profile.json"),
        citation="EDA-PD-01 E2 static profile & E4 DEF roundtrip verification (tinyram)",
        pdks=["nangate45"],
        stages=["input", "floorplan", "verification"],
        backend_versions=BV_CATALOG_NG45,
        case_ids=["tinyram"],
        min_macros=2,
        max_macros=2,
        evaluation_levels=["L1_real_macro_legal", "L3_full_backend"],
        preconditions=["查询 tinyram 静态物理特征、DBU 口径或确认 DEF 回读一致性基线"],
        summary="tinyram 含 3,053 实例（2,983 原单元+68 tie+2 宏）、3,207 线网、核面积 8,953.56 um²（2000 DBU/um），2× 独立复算 SHA 一致（3a50028b4981），L1 解析与 L3 布线后回读均 readback_equal=true。",
        recommendation="在 tinyram 上开展规则库与参数扫描时，以冻结的 core [2.09, 5.6, 96.14, 100.8] um、2000 DBU/um 与 24 条宏间共享线网为基准输入，每次写回 DEF 后复核相同回读门禁。",
        rationale="确定的静态特征与通过验证的 L1/L3 回读链路确保后续算法评测差异完全来自布局决策而非解析偏移。",
        parameter_hints={"core_area_um2": 8953.56, "macro_area_ratio": 0.1775, "dbu_per_micron": 2000, "macro_macro_shared_nets": 24},
        related_rule_ids=["MS-CORE_BOUNDARY", "MS-GRID"],
        limitations=["E4-L2 新鲜原生沙箱回读尚待服务器磁盘恢复 >=20 GB 后补跑闭环"],
        tags=["success_case", "tinyram", "profile", "def_roundtrip", "readback", "dbu"],
        aliases=["静态画像", "回读一致性", "tinyram画像", "DBU口径", "复算哈希"],
        verification_status="verified_from_run",
        host_verified=True,
        state_id="3a50028b4981d4788dd508260b8ada23fa56f20db4a42e52711d31ae7865f1cd",
        evidence_refs=[
            {
                "path": "D:/YT/SRTP-EDA/EDA-PD-01/data/profile/tinyram.profile.json",
                "sha256": h_pd01("data/profile/tinyram.profile.json"),
                "kind": "profile",
            },
            {
                "path": rt_tr["l3_existing_readback"]["evidence_path"],
                "sha256": rt_tr["l3_existing_readback"]["evidence_sha256"],
                "kind": "roundtrip",
            },
        ],
        metrics_snapshot={
            "instances": 3053,
            "nets": 3207,
            "hard_macros": 2,
            "macro_area_ratio": 0.177481,
            "readback_equal": True,
            "timing": None,
            "congestion": None,
            "power": None,
        },
    ))

    entries.append(make_entry(
        entry_id="KB-SUC-002",
        title="sky130_sram_pair 双 SRAM 6 阶段布局与 export_def 回读验证通过基线",
        source_type="success_case",
        polarity="positive",
        source_ref="/home/lxq_intern/ibench-demo/main-agent-remote-v1/qualification-evidence/tool-ieda_imp_sram_pair.json",
        section_or_page="tool-ieda_imp_sram_pair.json + E2 profile (5e2030ed7a3b)",
        content_version=rt_sp["l3_existing_readback"]["evidence_sha256"],
        citation="EDA-PD-01 E2/E3/E4 sky130_sram_pair placement_def verified receipt",
        pdks=["sky130"],
        stages=["floorplan", "placement", "verification"],
        backend_versions=BV_SRAM_PAIR,
        case_ids=["sky130_sram_pair"],
        min_macros=2,
        max_macros=2,
        evaluation_levels=["L1_real_macro_legal", "L2_std_placement_proxy"],
        preconditions=["验证 Sky130 工艺下最小双硬宏 iFP+iMP+iPL+validate+export_def 链路"],
        summary="sky130_sram_pair（2 个 sky130_sram_1rw1r_44x64_8 宏 + 64 缓冲，核 1480x1480 um，宏占比 9.65%）实测 iFP 1.31s、iMP 2.27s、iPL 13.88s，4 项布局检查 0 违规且 export_def readback_equal=true。",
        recommendation="在开发与冒烟测试 Sky130 宏布局脚本或 DEF 冻结写回逻辑时，优先选用该 20 秒内可闭环的轻量级基准，再推广到中等规模 Nangate45 设计。",
        rationale="超低利用率（9.67%）与 299 条线网使其具有极快的单轮反馈速度，适合验证协议正确性而非拥塞极限。",
        parameter_hints={"floorplan_s": 1.313, "macro_placement_s": 2.265, "std_placement_s": 13.875, "macro_area_ratio": 0.0965},
        related_rule_ids=["MS-CORE_BOUNDARY", "MS-NON_OVERLAP", "MS-FIXED_MACROS"],
        limitations=["不支持 CTS/布线/DRC/GDS，不能用于布通性或时序功耗评测"],
        tags=["success_case", "sky130_sram_pair", "macro_placement", "smoke_baseline", "readback"],
        aliases=["双SRAM基线", "冒烟基准", "sky130_sram_pair通过", "L1调通"],
        verification_status="verified_from_run",
        host_verified=True,
        state_id="5e2030ed7a3bea41de22b51a33f47ca2f1a0d723885618e973f989c563506300",
        evidence_refs=[
            {
                "path": rt_sp["l3_existing_readback"]["evidence_path"],
                "sha256": rt_sp["l3_existing_readback"]["evidence_sha256"],
                "kind": "stage_receipt",
            },
            {
                "path": "D:/YT/SRTP-EDA/EDA-PD-01/data/profile/sky130_sram_pair.profile.json",
                "sha256": h_pd01("data/profile/sky130_sram_pair.profile.json"),
                "kind": "profile",
            },
        ],
        metrics_snapshot={
            "instances": 66,
            "hard_macros": 2,
            "macro_area_ratio": 0.096518,
            "nominal_utilization": 0.096705,
            "readback_equal": True,
            "timing": None,
            "congestion": None,
            "power": None,
        },
    ))

    entries.append(make_entry(
        entry_id="KB-SUC-003",
        title="bp_fe 1.6x 站点对齐扩核成功打通 11 宏布局、标准单元布局与 IO 兼容回读",
        source_type="success_case",
        polarity="positive",
        source_ref="/home/lxq_intern/ibench-demo/main-agent-remote-v1/runs/bringup-bp_fe-area160/attempt-ks1vh8yz/export_def-io-compatibility.json",
        section_or_page="bringup-bp_fe-area160 attempt-ks1vh8yz (MP/iPL/CTS/IO-compat PASS)",
        content_version=rt_bp["l3_existing_readback"]["evidence_sha256"],
        citation="EDA-PD-01 E2/E3/E4 bp_fe 1.6x area adaptation verified stages",
        pdks=["nangate45"],
        stages=["floorplan", "placement", "clock", "verification"],
        backend_versions=BV_CATALOG_NG45,
        case_ids=["bp_fe"],
        min_macros=11,
        max_macros=11,
        evaluation_levels=["L1_real_macro_legal", "L2_std_placement_proxy"],
        preconditions=["bp_fe 原始核心宏布局失败后，评估 1.6x 站点对齐扩核分支在 L1/L2 的可达性"],
        summary="bp_fe 按站点网格线性扩核 1.6x（核 934.04x935.2 um，面积约 2.56x），将 11 宏占比从 47.24% 降至 18.43%，成功打通宏布局、52.14s 标准单元布局（0 违规）、3.01s CTS 及 IO 兼容回读。",
        recommendation="在 L1/L2 多宏规则检验与布局算法原型评估中，可基于该 1.6x 扩核分支开展宏摆放与布局对比，同时严控预算不轻易触发耗时的全芯片详布。",
        rationale="扩核释放了 11 个大型 SRAM（含 9 个 fakeram45_512x64）间的合法摆放与引脚出线空间，验证了宏占比降低对前端布局合法化的直接解除效应。",
        parameter_hints={
            "linear_scale_factor": 1.6,
            "adapted_core_area_um2": 873514.208,
            "adapted_macro_area_ratio": 0.1843,
            "std_placement_s": 52.135,
            "cts_s": 3.009,
        },
        related_rule_ids=["MS-MACRO_AREA_RATIO_CAP", "MS-CORE_BOUNDARY", "MS-GRID"],
        limitations=["该分支在布线阶段 5400.676s 超时，不具备完整后端资格，仅限 L1/L2 阶段使用"],
        tags=["success_case", "bp_fe", "floorplan_adaptation", "macro_placement", "std_placement", "io_compat"],
        aliases=["bp_fe扩核通过", "1.6倍扩核", "11宏布局成功", "IO兼容回读"],
        verification_status="verified_from_run",
        host_verified=True,
        state_id="d2bf961ca23503749e6c5ac8e3c1e47bc3878c25fb2309edde1a11b0449b488a",
        evidence_refs=[
            {
                "path": rt_bp["l3_existing_readback"]["evidence_path"],
                "sha256": rt_bp["l3_existing_readback"]["evidence_sha256"],
                "kind": "roundtrip",
            },
            {
                "path": "/home/lxq_intern/ibench-demo/main-agent-remote-v1/runs/bringup-bp_fe-area160/attempt-ks1vh8yz/std_placement-evidence.json",
                "sha256": sm["bp_fe"]["std_placement"]["evidence_sha256"],
                "kind": "stage_receipt",
            },
        ],
        metrics_snapshot={
            "instances": 25637,
            "hard_macros": 11,
            "adapted_macro_area_ratio": 0.1843,
            "std_placement_seconds": 52.135,
            "timing": None,
            "congestion": None,
            "power": None,
        },
    ))

    entries.append(make_entry(
        entry_id="KB-SUC-004",
        title="swerv_nangate45 快速 L1/L2 宏与标准单元布局扫描基线（总耗时 < 25 s）",
        source_type="success_case",
        polarity="positive",
        source_ref="/home/lxq_intern/ibench-demo/main-agent-remote-v1/runs/remote-ba81f7bdbfebcf944da30462/task.json",
        section_or_page="task.json stage timings (import/FP/MP/iPL/CTS) & E2 profile 1872c13e4c83",
        content_version=sm["swerv_nangate45"]["macro_placement"]["evidence_sha256"],
        citation="EDA-PD-01 E2/E3 swerv_nangate45 stage timings & L1/L2 baseline",
        pdks=["nangate45"],
        stages=["floorplan", "placement", "clock"],
        backend_versions=BV_SWERV,
        case_ids=["swerv_nangate45"],
        min_macros=3,
        max_macros=3,
        evaluation_levels=["L1_real_macro_legal", "L2_std_placement_proxy"],
        preconditions=["在 swerv_nangate45（3 个非对称 SRAM 宏，6,777 标准单元）上规划高频规则/参数扫描实验"],
        summary="swerv_nangate45 前五阶段实测仅需约 23 s（import 1.0s / FP 4.0s / MP 1.0s / iPL 14.0s / CTS 3.0s），L1 解析与历史 L3 回读均通过，非常适合前期在 L1/L2 快速筛选异构尺寸宏约束策略。",
        recommendation="在重跑完整后端资格化前，优先在 L1/L2（宏布局+标准单元布局代理）对 swerv_nangate45 开展 halo、通道与利用率扫描，避开 3.16 小时布线长尾。",
        rationale="该案例包含尺寸差异悬殊的 3 个真实 SRAM（2048x39 / 256x34 / 64x21）及 47.42% 高宏占比，是验证异构宏排版规则的高性价比中等规模样本。",
        parameter_hints={"import_s": 1.002, "floorplan_s": 4.008, "macro_placement_s": 1.003, "std_placement_s": 14.036, "cts_s": 3.009},
        related_rule_ids=["MS-MACRO_AREA_RATIO_CAP", "MS-MACRO_HALO", "MS-CHANNEL_WIDTH"],
        limitations=["当前因源码哈希变更与历史 6h 预算不在在线 runnable_cases 中，不适用于默认 90min 全流程"],
        tags=["success_case", "swerv_nangate45", "l1_l2_sweep", "asymmetric_macros", "fast_proxy"],
        aliases=["swerv快速扫描", "非对称宏", "异构SRAM", "L1_L2扫描基线"],
        verification_status="verified_from_run",
        host_verified=True,
        state_id="1872c13e4c83a1cb6ea50a42f827bf4958bc91779a39ecc87f72cf28338a03",
        evidence_refs=[
            {
                "path": rt_sw["l3_existing_readback"]["evidence_path"],
                "sha256": rt_sw["l3_existing_readback"]["evidence_sha256"],
                "kind": "stage_receipt",
            },
            {
                "path": "D:/YT/SRTP-EDA/EDA-PD-01/data/profile/swerv_nangate45.profile.json",
                "sha256": h_pd01("data/profile/swerv_nangate45.profile.json"),
                "kind": "profile",
            },
        ],
        metrics_snapshot={
            "instances": 6780,
            "hard_macros": 3,
            "macro_area_ratio": 0.474169,
            "pre_route_seconds": 23.058,
            "timing": None,
            "congestion": None,
            "power": None,
        },
    ))

    entries.append(make_entry(
        entry_id="KB-SUC-005",
        title="tinyram 启用哈希锁定 ieda-hold-guard-v1 兼容变体解决 to_hold SIGFPE 除零崩溃",
        source_type="success_case",
        polarity="positive",
        source_ref="docs/pilot-tinyram.json",
        section_or_page="docs/pilot-tinyram.json (hold_binary_sha256 & retained_failure) & QUALIFICATION.md L53",
        content_version=h_ed("docs/pilot-tinyram.json"),
        citation="EDAgent docs/pilot-tinyram.json & docs/QUALIFICATION.md L53",
        pdks=["nangate45"],
        stages=["clock", "optimization", "diagnosis"],
        backend_versions=BV_CATALOG_NG45,
        case_ids=["tinyram"],
        min_macros=2,
        max_macros=2,
        evaluation_levels=["L3_full_backend"],
        preconditions=["Nangate45 含宏设计在 to_hold 阶段遇到默认 iEDA 二进制返回码 136（SIGFPE 除零崩溃）"],
        summary="tinyram 默认 to_hold 可执行文件因进度汇报除零触发 SIGFPE（rc=136）；按 opt-in 方式切换至哈希锁定兼容变体 ieda-hold-guard-v1（仅限幅除数、不改优化器）后成功续接跑完 17 阶段。",
        recommendation="遇相同 SIGFPE（rc=136）故障时，保留原失败回执，仅对该案例显式启用哈希锁定变体 f881cd0b…df6abd 并将其哈希写入配置与输入摘要，不全局替换其他案例默认二进制。",
        rationale="保留原始失败记录并锁定兼容二进制哈希，既解除阻塞又确保工具身份完全可追溯与可复现。",
        parameter_hints={"failed_returncode": 136, "hold_guard_sha256": pilot_tinyram["hold_binary_sha256"]},
        limitations=["该变体仅为进度的除零保护补丁，并非上游完整重编译，也不解决布线 DRC"],
        tags=["success_case", "tinyram", "to_hold", "sigfpe", "hold_guard", "recovery"],
        aliases=["除零崩溃", "浮点异常", "SIGFPE", "rc136", "hold_guard", "兼容变体"],
        verification_status="verified_from_run",
        host_verified=True,
        state_id=pilot_tinyram["final_def_sha256"],
        evidence_refs=[
            {
                "path": "docs/pilot-tinyram.json",
                "sha256": h_ed("docs/pilot-tinyram.json"),
                "kind": "acceptance",
            },
            {
                "path": "/home/lxq_intern/ibench-demo/main-agent-remote-v1/cases/ibench/tinyram/qualification.json",
                "sha256": sm["tinyram"]["drc"]["evidence_sha256"],
                "kind": "stage_receipt",
            },
        ],
        metrics_snapshot={
            "hard_macros": 2,
            "native_routing_seconds": pilot_tinyram["native_routing_seconds"],
            "native_drc_count": pilot_tinyram["native_drc_count"],
            "timing": None,
            "congestion": None,
            "power": None,
        },
    ))

    entries.append(make_entry(
        entry_id="KB-SUC-006",
        title="Nangate45 无宏标准单元完整后端参照标杆（s35932_nangate45_t：48 DRC / 295.6s 布线）",
        source_type="success_case",
        polarity="neutral_reference",
        source_ref="docs/pilot-s35932_nangate45_t.json",
        section_or_page="docs/pilot-s35932_nangate45_t.json & docs/QUALIFICATION.md L31",
        content_version=h_ed("docs/pilot-s35932_nangate45_t.json"),
        citation="EDAgent docs/pilot-s35932_nangate45_t.json & docs/QUALIFICATION.md L31",
        pdks=["nangate45"],
        stages=["routing", "verification", "diagnosis"],
        backend_versions=BV_CATALOG_NG45,
        case_ids=["s35932_nangate45_t"],
        min_macros=0,
        max_macros=0,
        evaluation_levels=["L3_full_backend"],
        preconditions=["对比 Nangate45 同执行器下无宏设计与含宏设计的布线耗时与 DRC 量级"],
        summary="s35932_nangate45_t（5,247 标准单元、0 硬宏）在同套 Nangate45 执行器下 295.59s 完成详布、产出 22.7 MB 抽象 GDS 且仅 48 项 DRC，为量化含宏设计的拥塞/DRC 代价提供无宏参照标杆。",
        recommendation="评估 tinyram（2 宏 / 1,041 DRC）与 swerv（3 宏 / 149,846 DRC）的宏诱导拥塞效应时，可对照同工艺同执行器的 s35932（0 宏 / 48 DRC）分离标准单元基线与硬宏边界干扰。",
        rationale="三者共用同一 Nangate45 工艺库与锁定哈希布线器（9f6c91ac…），对比清晰凸显硬宏阻塞对详布 DRC 的剧烈放大效应。",
        parameter_hints={"stdcells": 5247, "routing_seconds": 295.587, "drc_violations": 48, "gds_bytes": 22714208},
        limitations=["0 硬宏设计且 48 DRC 仍未达到 quality_clean/signoff_clean，仅作无宏参照基线"],
        tags=["success_case", "s35932_nangate45_t", "nangate45", "drc_reference", "zero_macro_baseline"],
        aliases=["无宏标杆", "s35932", "48DRC", "宏拥塞对照"],
        verification_status="verified_from_run",
        host_verified=True,
        state_id=pilot_s35932["routing"]["artifact_sha256"],
        evidence_refs=[
            {
                "path": "docs/pilot-s35932_nangate45_t.json",
                "sha256": h_ed("docs/pilot-s35932_nangate45_t.json"),
                "kind": "acceptance",
            },
        ],
        metrics_snapshot={
            "stdcells": 5247,
            "hard_macros": 0,
            "routing_seconds": 295.587,
            "drc_violations": 48,
            "timing": None,
            "congestion": None,
            "power": None,
        },
    ))

    # =========================================================================
    # GROUP F: failure_postmortem (7 entries) — negative empirical guardrails
    # =========================================================================
    entries.append(make_entry(
        entry_id="KB-FP-001",
        title="Nangate45 多宏设计硬宏面积占比过高（47.24%）触发原生 iMP 合法摆放失败（bp_fe 原核负样本）",
        source_type="failure_postmortem",
        polarity="negative",
        source_ref="/home/lxq_intern/ibench-demo/main-agent-remote-v1/runs/bringup-bp_fe/attempt-n62jgv8t/macro_placement-evidence.json",
        section_or_page="macro_placement-evidence.json (BLK-07) + E2 profile bp_fe",
        content_version="d2bf961ca235",
        citation="EDA-PD-01 E2/E3 server empirical postmortem (BLK-07, 2026-12-12)",
        pdks=["nangate45"],
        stages=["floorplan", "placement", "diagnosis"],
        backend_versions=BV_CATALOG_NG45 + BV_SWERV,
        case_ids=["*"],
        min_macros=8,
        max_macros=None,
        evaluation_levels=["L1_real_macro_legal", "L2_std_placement_proxy"],
        preconditions=["设计含 >=8 个硬宏且初始核心面积下 macro_area / core_area > 0.45", "采用 iEDA 原生 placer_run_mp 执行宏布局"],
        summary="bp_fe（11 宏）在原始核心下宏面积占比达 47.24%（总名义利用率 60.33%），导致 placer_run_mp 约束冲突失败（rc=1，cost 6.03e9）；1.6x 线性扩核将宏占比降至 18.43% 后通过至合法化阶段。",
        recommendation="当多宏设计初始 macro_area_ratio > 0.45 且原生 iMP 报高约束代价失败时，优先评估按 site 网格对齐的受控扩核（须记录 floorplan_adaptation 并核查布线预算），而非盲目重跑同参数 iMP。",
        rationale="即使总名义利用率处于常规 60% 区间，11 个大尺寸 SRAM 宏刚性占据近半核心面积后，宏间合法空隙与引脚通道不足，导致宏布局器无法收敛至零重叠解。",
        parameter_hints={
            "observed_fail_macro_area_ratio": 0.4724,
            "observed_pass_macro_area_ratio": 0.1843,
            "observed_linear_scale_factor": 1.6,
            "observed_constraint_cost": 6.03288e9,
        },
        related_rule_ids=["MS-MACRO_AREA_RATIO_CAP", "MS-CORE_BOUNDARY", "MS-NON_OVERLAP"],
        limitations=["仅在 Nangate45 bp_fe 单家族实测，尚未校准通用精确阈值；1.6x 扩核变体后续布线仍在 5400s 超时"],
        tags=["failure_postmortem", "macro_placement", "macro_area_ratio", "floorplan_adaptation", "bp_fe", "packing_failure", "BLK-07"],
        aliases=["宏占比", "扩核", "宏布局失败", "合法摆放空间", "iMP失败", "bp_fe原核失败"],
        verification_status="verified_from_run",
        host_verified=True,
        state_id="2bf4a5c745110e8ee430320f5c3f815931f783228d25b8398add88e84d6c2596",
        evidence_refs=[
            {
                "path": "/home/lxq_intern/ibench-demo/main-agent-remote-v1/runs/bringup-bp_fe/attempt-n62jgv8t/macro_placement-evidence.json",
                "sha256": sm["bp_fe"]["macro_placement"]["evidence_sha256"],
                "kind": "stage_receipt",
            }
        ],
        metrics_snapshot={
            "hard_macros": 11,
            "original_macro_area_ratio": 0.4724,
            "adapted_macro_area_ratio": 0.1843,
            "timing": None,
            "congestion": None,
            "power": None,
        },
        reviewed_at="2026-12-12",
    ))

    entries.append(make_entry(
        entry_id="KB-FAIL-001",
        title="bp_fe 1.6x 扩核大网表在 5400s 默认布线预算内卡死于 TopologyGenerator 超时失败（BLK-08）",
        source_type="failure_postmortem",
        polarity="negative",
        source_ref="/home/lxq_intern/ibench-demo/main-agent-remote-v1/runs/bringup-bp_fe-area160/attempt-ks1vh8yz/routing-evidence.json",
        section_or_page="routing-evidence.json (BLK-08, rc=124 at 5400.676s)",
        content_version=sm["bp_fe"]["routing"]["evidence_sha256"],
        citation="EDA-PD-01 E3 blockers.md BLK-08 & QUALIFICATION.md L51",
        pdks=["nangate45"],
        stages=["routing", "diagnosis"],
        backend_versions=BV_CATALOG_NG45,
        case_ids=["bp_fe"],
        min_macros=11,
        max_macros=None,
        evaluation_levels=["L3_full_backend"],
        preconditions=["2.5 万实例 / 3.1 万线网以上多宏设计在默认 90 分钟（5400s）预算下启动全芯片布线"],
        summary="bp_fe 1.6x 扩核变体（25,637 实例 / 31,856 线网）虽通过宏布局与合法化，但在详布阶段 5,400.676s 触发 rc=124 超时，停滞在 TopologyGenerator 约 28,000/29,276 nets，下游 DRC/GDS 未执行。",
        recommendation="禁止将 bp_fe 列为在线完整后端可运行案例；在 EDA-PD-05 阶段早停与预算规划中，对 >=3 万线网扩核设计优先停留在 L1/L2 评估，或需独立申请长预算并在 tmux 错峰排队。",
        rationale="1.6x 扩核虽解决宏摆放冲突，但大核区与高扇出网络（max degree 4,327）显著增加布线拓扑生成计算量，突破默认 5400s 预算墙。",
        parameter_hints={"timeout_seconds": 5400.676, "returncode": 124, "nets_reached": 28000, "nets_total_rt": 29276},
        limitations=["仅代表 4 线程/8 GiB 与默认 5400s 预算下的实测边界，不排除更大预算或改进布局后跑通的可能"],
        tags=["failure_postmortem", "bp_fe", "routing", "timeout", "runtime_budget", "TopologyGenerator", "BLK-08"],
        aliases=["布线超时", "5400秒", "rc124", "TopologyGenerator", "早停判据", "bp_fe布线失败"],
        verification_status="verified_from_run",
        host_verified=True,
        state_id="f875b3ac1b16faf85f54975c89449d6e19eb591681e4bea32e3709eb86e10a8b",
        evidence_refs=[
            {
                "path": "/home/lxq_intern/ibench-demo/main-agent-remote-v1/runs/bringup-bp_fe-area160/attempt-ks1vh8yz/routing-evidence.json",
                "sha256": sm["bp_fe"]["routing"]["evidence_sha256"],
                "kind": "stage_receipt",
            }
        ],
        metrics_snapshot={
            "instances": 25637,
            "nets": 31856,
            "hard_macros": 11,
            "routing_seconds": 5400.676,
            "returncode": 124,
            "drc_violations": None,
            "timing": None,
            "power": None,
        },
    ))

    entries.append(make_entry(
        entry_id="KB-FAIL-002",
        title="swerv_nangate45 高宏占比（47.42%）引发 3.16h 布线长尾与 149,846 项原生 DRC 恶化（BLK-04/05）",
        source_type="failure_postmortem",
        polarity="negative",
        source_ref="/home/lxq_intern/ibench-demo/main-agent-remote-v1/runs/remote-ba81f7bdbfebcf944da30462/acceptance.json",
        section_or_page="acceptance.json & task.json (BLK-04 routing 11363.61s & BLK-05 DRC 149846)",
        content_version=sm["swerv_nangate45"]["drc"]["evidence_sha256"],
        citation="EDA-PD-01 E3 blockers.md BLK-04 & BLK-05",
        pdks=["nangate45"],
        stages=["floorplan", "routing", "verification", "diagnosis"],
        backend_versions=BV_SWERV,
        case_ids=["swerv_nangate45"],
        min_macros=3,
        max_macros=None,
        evaluation_levels=["L3_full_backend"],
        preconditions=["高宏占比（>45%）设计在通过宏布局后评估全芯片布线耗时与 DRC 恶化风险"],
        summary="swerv_nangate45（3 个大 SRAM 宏，宏占比 47.42%，名义利用率 60.14%）虽通过宏布局，但历史详布耗时达 11,363.61s（3.16h，超默认 5400s 两倍）且残留 149,846 项 DRC，physical_quality_passed=false。",
        recommendation="切勿将“宏布局通过”等同于“可低 DRC 布通”；当 macro_area_ratio > 0.45 时须提前规划宏 halo、布线通道与扩核方案，并在进入 L3 布线前核查长预算需求。",
        rationale="三大宏占据近半核心面积且高扇出线网（max degree 1,646）集中穿越狭小通道，导致详布器在海量局部短路中反复迭代耗时逾 3 小时。",
        parameter_hints={"macro_area_ratio": 0.4742, "routing_seconds": 11363.61, "drc_violations": 149846},
        related_rule_ids=["MS-MACRO_AREA_RATIO_CAP", "MS-CHANNEL_WIDTH", "MS-MACRO_HALO"],
        limitations=["该历史记录在旧版代码与 6h 例外预算下取得，不代表经宏通道/扩核优化后的下限"],
        tags=["failure_postmortem", "swerv_nangate45", "drc_explosion", "macro_area_ratio", "runtime_budget", "BLK-04", "BLK-05"],
        aliases=["149846DRC", "3小时布线", "高宏占比恶化", "swerv布线超预算", "布线长尾"],
        verification_status="verified_from_run",
        host_verified=True,
        state_id="c0642481adcfdc36426f161cff17c2b5e3c79f7c3287c6c5fc92db5499e39858",
        evidence_refs=[
            {
                "path": "/home/lxq_intern/ibench-demo/main-agent-remote-v1/runs/remote-ba81f7bdbfebcf944da30462/acceptance.json",
                "sha256": sm["swerv_nangate45"]["drc"]["evidence_sha256"],
                "kind": "acceptance",
            },
            {
                "path": "/home/lxq_intern/ibench-demo/main-agent-remote-v1/runs/remote-ba81f7bdbfebcf944da30462/task.json",
                "sha256": sm["swerv_nangate45"]["routing"]["evidence_sha256"],
                "kind": "stage_receipt",
            },
        ],
        metrics_snapshot={
            "instances": 6780,
            "hard_macros": 3,
            "macro_area_ratio": 0.474169,
            "routing_seconds": 11363.61,
            "drc_violations": 149846,
            "timing": None,
            "congestion": None,
            "power": None,
        },
    ))

    entries.append(make_entry(
        entry_id="KB-FAIL-003",
        title="swerv_nangate45 历史回执因源码哈希变更与超 90min 默认预算被资格化门禁拒绝（BLK-03）",
        source_type="failure_postmortem",
        polarity="negative",
        source_ref="/home/lxq_intern/ibench-demo/main-agent-remote-v1/macro_agent/case_readiness.py",
        section_or_page="case_readiness.py (ready & fits_budget, BLK-03) & QUALIFICATION.md L47",
        content_version=h_ed("macro_agent/case_readiness.py"),
        citation="EDA-PD-01 E3 blockers.md BLK-03 & EDAgent case_readiness.py",
        pdks=["nangate45"],
        stages=["input", "verification", "diagnosis"],
        backend_versions=BV_SWERV + BV_CATALOG_NG45,
        case_ids=["swerv_nangate45"],
        min_macros=3,
        max_macros=3,
        evaluation_levels=["L3_full_backend"],
        preconditions=["尝试在工作台或远程任务服务启动 swerv_nangate45 full_backend 任务"],
        summary="swerv_nangate45 历史任务因两项实现文件哈希变更（swerv_backend.py、aes_transforms.py）且历史 6h 例外预算不符当前 90min 默认配置，被 case_readiness.ready() Fail-Closed 拒绝准入。",
        recommendation="禁止绕过 case_readiness 强行复用过期历史回执；须待服务器磁盘恢复 >=20 GB 后，在当前代码版本与明确声明的预算配置下重新执行资格化。",
        rationale="历史例外预算（6h）下跑通的旧代码结果无法证明当前代码在默认 90 分钟预算内可稳定复现。",
        limitations=["该限制仅阻断在线 full_backend 准入，不影响只读查阅历史档案或在 L1/L2 开展本地静态分析"],
        tags=["failure_postmortem", "swerv_nangate45", "case_readiness", "qualification_rejected", "hash_mismatch", "BLK-03"],
        aliases=["资格化拒绝", "源码哈希变更", "case_readiness", "6小时例外预算", "不可运行案例"],
        verification_status="verified_from_run",
        host_verified=True,
        state_id="efaee77adbb9c5039550dd0c210ef46231d924b2fbcef9d337a69383cb76b27d",
        evidence_refs=[
            {
                "path": "/home/lxq_intern/ibench-demo/main-agent-remote-v1/macro_agent/case_readiness.py",
                "sha256": h_ed("macro_agent/case_readiness.py"),
                "kind": "stage_receipt",
            },
            {
                "path": "/home/lxq_intern/ibench-demo/main-agent-remote-v1/runs/remote-ba81f7bdbfebcf944da30462/task.json",
                "sha256": sm["swerv_nangate45"]["routing"]["evidence_sha256"],
                "kind": "stage_receipt",
            },
        ],
        metrics_snapshot={
            "changed_impl_files": 2,
            "historical_routing_seconds": 11363.61,
            "default_routing_budget_seconds": 5400,
            "timing": None,
            "congestion": None,
            "power": None,
        },
    ))

    entries.append(make_entry(
        entry_id="KB-FAIL-004",
        title="bp_fe 部署目录下 Verilog 网表缺失导致输入冻结失败与 import.def 降级口径（BLK-06）",
        source_type="failure_postmortem",
        polarity="negative",
        source_ref="/home/lxq_intern/ibench-demo/main-agent-remote-v1/runs/bringup-bp_fe-area160/attempt-ks1vh8yz/manifest.json",
        section_or_page="manifest.json (BLK-06) & bp_fe.inputs.json",
        content_version=sm["bp_fe"]["inputs_located"]["evidence_sha256"],
        citation="EDA-PD-01 E1/E3 blockers.md BLK-06 & bp_fe.inputs.json",
        pdks=["nangate45"],
        stages=["input", "diagnosis"],
        backend_versions=BV_CATALOG_NG45,
        case_ids=["bp_fe"],
        min_macros=11,
        max_macros=11,
        evaluation_levels=["L1_real_macro_legal"],
        preconditions=["在当前服务器账号下定位 bp_fe 原始物理输入包并尝试从头执行 import_netlist"],
        summary="bp_fe 未在 cases/ 注册且 bringup 目录 data/ 下 11 项声明文件未保留，原始与归一化 .v 网表均不在 /home/lxq_intern；仅 10 项 PDK/SDC 存在同哈希副本，静态画像须降级基于冻结 import.def 提取。",
        recommendation="补齐原始 benchmark 目录权限前，禁止对 bp_fe 发起从 Verilog 从头导入任务；静态特征与回读实验必须显式标注 source_mode=imported_def_fallback_verilog_missing 以保持口径透明。",
        rationale="掩盖缺失原始 .v 并将 import.def 混同于纯 Verilog 输入会破坏输入冻结与可复现性审计。",
        limitations=["同哈希 PDK/SDC 与经端点核验的 structural-bp_fe/import.def 足以支撑 E2 静态特征与 DEF 几何分析"],
        tags=["failure_postmortem", "bp_fe", "input_missing", "verilog_missing", "import_def_fallback", "BLK-06"],
        aliases=["网表缺失", "bp_fe缺网表", "输入冻结失败", "import_def降级", "文件缺失"],
        verification_status="verified_from_run",
        host_verified=True,
        state_id="73dab4f85bfec133b7d7634d0dac518b191311c6aa3b6a24b8a048292eb4f84a",
        evidence_refs=[
            {
                "path": "/home/lxq_intern/ibench-demo/main-agent-remote-v1/runs/bringup-bp_fe-area160/attempt-ks1vh8yz/manifest.json",
                "sha256": sm["bp_fe"]["inputs_located"]["evidence_sha256"],
                "kind": "stage_receipt",
            },
            {
                "path": "D:/YT/SRTP-EDA/EDA-PD-01/data/inputs/bp_fe.inputs.json",
                "sha256": h_pd01("data/inputs/bp_fe.inputs.json"),
                "kind": "profile",
            },
        ],
        metrics_snapshot={
            "declared_input_files": 11,
            "recovered_same_hash_pdk_sdc": 10,
            "missing_verilog_files": 1,
            "timing": None,
            "congestion": None,
            "power": None,
        },
    ))

    entries.append(make_entry(
        entry_id="KB-FAIL-005",
        title="sky130_sram_pair 越级请求 CTS/布线/DRC/GDS 被部署配置拒绝（BLK-01 边界复盘）",
        source_type="failure_postmortem",
        polarity="negative",
        source_ref="/home/lxq_intern/ibench-demo/main-agent-remote-v1/macro_agent/macro_stages.py",
        section_or_page="macro_stages.py (BLK-01 placement_def 6-stage boundary)",
        content_version=h_ed("macro_agent/macro_stages.py"),
        citation="EDA-PD-01 E3 blockers.md BLK-01",
        pdks=["sky130"],
        stages=["clock", "routing", "verification", "diagnosis"],
        backend_versions=BV_SRAM_PAIR,
        case_ids=["sky130_sram_pair"],
        min_macros=2,
        max_macros=2,
        evaluation_levels=["L3_full_backend"],
        preconditions=["尝试在 sky130_sram_pair 上请求 CTS、布线、DRC、GDS 或时序/功耗完整后端评测"],
        summary="sky130_sram_pair 仅登记为 6 阶段 placement_def 集成夹具（64 缓冲 + 2 SRAM，top=gcd），在部署中不支持 CTS、布线、DRC 与 GDS 导出（NOT_SUPPORTED），严禁纳入完整后端对比。",
        recommendation="智能体在规划完整后端或 DRC/时序优化实验时必须自动排除 sky130_sram_pair，改用已通过完整后端认证的 tinyram 作为在线含宏主力基线。",
        rationale="该样例缺少真实处理器逻辑、时钟综合与完整后端配方，强行请求下游阶段只会导致无效失败。",
        limitations=["仍可用于 L1 宏布局合法性检验与 DEF 冻结/回读冒烟验证"],
        tags=["failure_postmortem", "sky130_sram_pair", "not_supported", "placement_def_only", "BLK-01"],
        aliases=["不支持布线", "不支持CTS", "越级请求失败", "sky130_sram_pair边界"],
        verification_status="verified_from_run",
        host_verified=True,
        state_id="f3a7b19c28c105694798d12595cbff6ba304d7bcf0c99efe07810770d9eb808f",
        evidence_refs=[
            {
                "path": "/home/lxq_intern/ibench-demo/main-agent-remote-v1/macro_agent/macro_stages.py",
                "sha256": h_ed("macro_agent/macro_stages.py"),
                "kind": "stage_receipt",
            },
            {
                "path": rt_sp["l3_existing_readback"]["evidence_path"],
                "sha256": rt_sp["l3_existing_readback"]["evidence_sha256"],
                "kind": "stage_receipt",
            },
        ],
        metrics_snapshot={
            "supported_stages": 6,
            "unsupported_downstream_stages": 4,
            "timing": None,
            "congestion": None,
            "power": None,
        },
    ))

    entries.append(make_entry(
        entry_id="KB-FAIL-006",
        title="共享服务器根分区可用空间低于 20 GB（实测 13 GB）与并发原生作业阻塞 E4-L2 回读（BLK-09）",
        source_type="failure_postmortem",
        polarity="negative",
        source_ref="D:/YT/SRTP-EDA/EDA-PD-01/data/matrix/blockers.json",
        section_or_page="BLK-09 & def_roundtrip_report.md Sec. III (safety gate)",
        content_version=h_pd01("data/matrix/blockers.json"),
        citation="EDA-PD-01 E3/E4 server resource safety gate postmortem (BLK-09, 2026-12-12)",
        pdks=["nangate45", "sky130"],
        stages=["diagnosis", "verification"],
        backend_versions=BV_ALL_IEDA,
        case_ids=["*"],
        min_macros=0,
        max_macros=None,
        evaluation_levels=["L1_real_macro_legal", "L2_std_placement_proxy", "L3_full_backend"],
        preconditions=["准备在共享办公室服务器（office / lxq_intern）启动任何原生 iEDA 进程或 E4-L2 回读沙箱"],
        summary="2026-12-12 实测共享服务器根分区仅余 13 GB（<20 GB EDA 安全线）且同账号存在 16 个活跃 iEDA 进程行，双重门禁自动阻断 E4-L2 原生回读，防止磁盘打满破坏他人作业。",
        recommendation="启动任何服务器原生运行前必须先查 df 可用空间与活跃进程：avail <20 GB 严禁运行原生 EDA，<10 GB 停止一切写入；优先推进纯本地知识库/规则库任务，待磁盘清理后一键补跑 run_e4.py --run-l2。",
        rationale="多人共用同一账号与分区，原生布线/DRC 产物可达数百 MB 至数 GB，无门禁盲跑会导致分区 100% 写满并连带中断组员在途任务。",
        parameter_hints={"observed_avail_gb": 13, "eda_run_min_avail_gb": 20, "write_stop_min_avail_gb": 10, "personal_dir_cap_mb": 500},
        limitations=["属于共享基础设施运维红线，磁盘扩容或清理后门禁自动解除"],
        tags=["failure_postmortem", "disk_space", "resource_limit", "safety_gate", "e4_l2_blocked", "BLK-09"],
        aliases=["磁盘不足", "20GB红线", "服务器空间", "共享进程阻塞", "E4_L2门禁", "磁盘安全线"],
        verification_status="verified_from_run",
        host_verified=True,
        state_id=h_pd01("data/matrix/blockers.json"),
        evidence_refs=[
            {
                "path": "D:/YT/SRTP-EDA/EDA-PD-01/data/matrix/blockers.json",
                "sha256": h_pd01("data/matrix/blockers.json"),
                "kind": "log",
            },
            {
                "path": "D:/YT/SRTP-EDA/EDA-PD-01/reports/def_roundtrip_report.md",
                "sha256": h_pd01("reports/def_roundtrip_report.md"),
                "kind": "roundtrip",
            },
        ],
        metrics_snapshot={
            "server_disk_avail_gb": 13,
            "active_ieda_proc_lines": 16,
            "pd01_usage_kb": 24,
            "timing": None,
            "congestion": None,
            "power": None,
        },
    ))

    # =========================================================================
    # Build Source Provenance Registry for 100% Automated Traceability Audit
    # =========================================================================
    registry_entries: dict[str, dict[str, Any]] = {}
    for e in entries:
        sref = e["source"]["source_ref"]
        if sref in registry_entries:
            registry_entries[sref]["referenced_by"].append(e["entry_id"])
            continue

        # Classify & bind to verifiable local path or server/literature anchor
        if (ROOT_EDAGENT / sref).is_file():
            local_p = ROOT_EDAGENT / sref
            registry_entries[sref] = {
                "origin_kind": "edagent_repo_file",
                "local_path": str(local_p),
                "verified_lf_sha256": lf_sha256(local_p),
                "line_count": len(local_p.read_bytes().replace(b"\r\n", b"\n").splitlines()),
                "referenced_by": [e["entry_id"]],
            }
        elif sref == "宏单元布局Agent项目设计方案_V4.md":
            local_p = ROOT_REF / sref
            registry_entries[sref] = {
                "origin_kind": "project_design_doc",
                "local_path": str(local_p),
                "verified_lf_sha256": lf_sha256(local_p),
                "line_count": len(local_p.read_bytes().replace(b"\r\n", b"\n").splitlines()),
                "referenced_by": [e["entry_id"]],
            }
        elif Path(sref).is_file():
            local_p = Path(sref)
            registry_entries[sref] = {
                "origin_kind": "local_workspace_artifact",
                "local_path": str(local_p),
                "verified_lf_sha256": lf_sha256(local_p),
                "line_count": len(local_p.read_bytes().replace(b"\r\n", b"\n").splitlines()),
                "referenced_by": [e["entry_id"]],
            }
        elif sref.startswith("/home/lxq_intern/"):
            registry_entries[sref] = {
                "origin_kind": "server_verified_receipt_via_pd01",
                "server_path": sref,
                "pd01_audit_anchor": str(ROOT_PD01 / "data/matrix/stage_matrix.json"),
                "verified_evidence_sha256": e["verification"]["evidence_refs"][0]["sha256"],
                "referenced_by": [e["entry_id"]],
            }
        else:
            registry_entries[sref] = {
                "origin_kind": "academic_publication",
                "citation": e["source"]["citation"],
                "content_version": e["source"]["content_version"],
                "referenced_by": [e["entry_id"]],
            }

    registry = {
        "schema_version": "pd03-source-registry-v1",
        "generated_at": REVIEW_DATE,
        "total_entries": len(entries),
        "total_unique_sources": len(registry_entries),
        "sources": registry_entries,
    }
    return entries, registry


def main() -> None:
    entries, registry = build_entries()

    # Strict validation of all entries against EDA-PD-02 contract
    seen_ids: set[str] = set()
    for e in entries:
        eid = e["entry_id"]
        assert eid not in seen_ids, f"Duplicate entry_id: {eid}"
        seen_ids.add(eid)
        validate_knowledge_entry(e, require_active_admission=True)

    kb_path = ROOT_PD03 / "data/knowledge_base_v1.json"
    reg_path = ROOT_PD03 / "data/source_registry.json"
    kb_path.write_text(json.dumps(entries, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    reg_path.write_text(json.dumps(registry, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    from collections import Counter
    by_type = Counter(e["source_type"] for e in entries)
    by_stage = Counter(st for e in entries for st in e["applicability"]["stages"])
    print(f"OK: built {len(entries)} validated entries -> {kb_path}")
    print(f"    source_types ({len(by_type)}): {dict(by_type)}")
    print(f"    stages ({len(by_stage)}): {dict(by_stage)}")
    print(f"    unique sources registered: {registry['total_unique_sources']} -> {reg_path}")


if __name__ == "__main__":
    main()
