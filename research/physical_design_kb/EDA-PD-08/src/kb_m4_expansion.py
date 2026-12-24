"""M4 Static Knowledge Base Independent Expansion Batch (+36 verified entries) for EDA-PD-08.

Strictly preserves frozen EDA-PD-03/data/knowledge_base_v1.json (48 entries) untouched,
computes live LF-SHA-256 digests for every local source file, validates all 36 new entries
against EDA-PD-02 & EDA-PD-03 schemas + EDA-PD-07 zero-holdout-leakage guards, and executes
a live retrieval regression benchmark across the expanded 86-entry KB.
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
WORKSPACE_ROOT = ROOT.parent
def _resolve_edagent_root() -> Path:
    import os
    if os.environ.get("EDAGENT_ROOT"):
        return Path(os.environ["EDAGENT_ROOT"]).resolve()
    for p in Path(__file__).resolve().parents:
        if (p / "macro_agent/algorithm_agent.py").is_file():
            return p
    return Path("EDAgent")

EDAGENT_ROOT = _resolve_edagent_root()

for rel in ("EDA-PD-02/src", "EDA-PD-03/src", "EDA-PD-04/src", "EDA-PD-07/src"):
    p = str(WORKSPACE_ROOT / rel)
    if p not in sys.path:
        sys.path.insert(0, p)

from holdout_isolation import resolve_case_taxonomy  # noqa: E402
from kb_validator import lf_sha256, validate_entry  # noqa: E402
from pd02_contracts import validate_knowledge_entry  # noqa: E402
from pd03_retriever import PD03Retriever, load_lexicon  # noqa: E402

ALL_REAL_BACKENDS: list[str] = [
    "catalog-nangate-full-v1",
    "catalog-nangate-full-v1-ssh-bwrap-v1",
    "catalog-nangate-full-v1-ssh-bwrap-quality-v2",
    "swerv-nangate-native-v1",
    "swerv-nangate-native-v1-ssh-bwrap-quality-v2",
    "ieda-manifest-stages-v3-server-d9ae2896",
    "ieda-manifest-stages-v3-server-d9ae2896-ssh-bwrap-v1",
    "ieda-manifest-stages-v3-server-d9ae2896-ssh-bwrap-quality-v2",
    "ieda-manifest-stages-v3-server-d9ae2896-full-v1",
    "ieda-manifest-stages-v3-server-d9ae2896-full-v1-ssh-bwrap-v1",
    "ieda-manifest-stages-v3-server-d9ae2896-full-v1-ssh-bwrap-quality-v2",
    "ieda-manifest-stages-v3-server-d9ae2896-sram-v1",
    "ieda-manifest-stages-v3-server-d9ae2896-sram-v1-ssh-bwrap-v1",
    "ieda-manifest-stages-v3-server-d9ae2896-sram-v1-ssh-bwrap-quality-v2",
    "ieda-manifest-stages-v3-server-d9ae2896-routed-v3-pdn",
    "ieda-manifest-stages-v3-server-d9ae2896-routed-v3-pdn-ssh-bwrap-v1",
    "ieda-manifest-stages-v3-server-d9ae2896-routed-v3-pdn-ssh-bwrap-quality-v2",
    "aes-hd-native-full-v5-drc-artifact-budget",
    "aes-hd-native-full-v5-drc-artifact-budget-ssh-bwrap-v1",
    "aes-hd-native-full-v5-drc-artifact-budget-ssh-bwrap-quality-v2",
]

NANGATE_BACKENDS: list[str] = [
    "catalog-nangate-full-v1",
    "catalog-nangate-full-v1-ssh-bwrap-v1",
    "catalog-nangate-full-v1-ssh-bwrap-quality-v2",
    "swerv-nangate-native-v1",
    "swerv-nangate-native-v1-ssh-bwrap-quality-v2",
]

SKY130_BACKENDS: list[str] = [
    "ieda-manifest-stages-v3-server-d9ae2896",
    "ieda-manifest-stages-v3-server-d9ae2896-ssh-bwrap-v1",
    "ieda-manifest-stages-v3-server-d9ae2896-ssh-bwrap-quality-v2",
    "ieda-manifest-stages-v3-server-d9ae2896-full-v1",
    "ieda-manifest-stages-v3-server-d9ae2896-full-v1-ssh-bwrap-v1",
    "ieda-manifest-stages-v3-server-d9ae2896-full-v1-ssh-bwrap-quality-v2",
    "ieda-manifest-stages-v3-server-d9ae2896-sram-v1",
    "ieda-manifest-stages-v3-server-d9ae2896-sram-v1-ssh-bwrap-v1",
    "ieda-manifest-stages-v3-server-d9ae2896-sram-v1-ssh-bwrap-quality-v2",
]

ROUTED_BACKENDS: list[str] = [
    "ieda-manifest-stages-v3-server-d9ae2896-routed-v3-pdn",
    "ieda-manifest-stages-v3-server-d9ae2896-routed-v3-pdn-ssh-bwrap-v1",
    "ieda-manifest-stages-v3-server-d9ae2896-routed-v3-pdn-ssh-bwrap-quality-v2",
]

TOY_AND_MAKER_BACKENDS: list[str] = ["toy-geometry-v1"] + ALL_REAL_BACKENDS


def _local_ref(path: Path, display_ref: str, section: str, citation: str) -> tuple[dict[str, Any], list[dict[str, str]]]:
    if not path.is_file():
        raise FileNotFoundError(f"Verified local source file missing: {path}")
    sha = lf_sha256(path)
    src = {
        "source_ref": display_ref,
        "section_or_page": section,
        "content_version": sha,
        "citation": citation,
    }
    ev = [{"path": str(path).replace("\\", "/"), "sha256": sha, "kind": "doc_snapshot"}]
    return src, ev


def _lit_ref(source_ref: str, section: str, content_version: str, citation: str) -> tuple[dict[str, Any], list[dict[str, str]]]:
    return (
        {
            "source_ref": source_ref,
            "section_or_page": section,
            "content_version": content_version,
            "citation": citation,
        },
        [],
    )


def _mk_entry(
    *,
    entry_id: str,
    title: str,
    source_type: str,
    polarity: str,
    src_tuple: tuple[dict[str, Any], list[dict[str, str]]],
    pdks: list[str],
    stages: list[str],
    backend_versions: list[str],
    case_ids: list[str],
    min_macros: int,
    max_macros: int | None,
    eval_levels: list[str],
    preconditions: list[str],
    summary: str,
    recommendation: str,
    rationale: str,
    parameter_hints: dict[str, Any],
    related_rule_ids: list[str],
    limitations: list[str],
    tags: list[str],
    aliases: list[str],
) -> dict[str, Any]:
    src, ev_refs = src_tuple
    assert len(summary) <= 240, f"{entry_id} summary too long: {len(summary)}"
    return {
        "schema_version": "pd02-knowledge-entry-v1",
        "entry_id": entry_id,
        "title": title,
        "source_type": source_type,
        "polarity": polarity,
        "authority": "reference_data_only",
        "source": src,
        "applicability": {
            "pdks": pdks,
            "stages": stages,
            "backend_versions": backend_versions,
            "case_ids": case_ids,
            "macro_scale": {"min_macros": min_macros, "max_macros": max_macros},
            "evaluation_levels": eval_levels,
        },
        "preconditions": preconditions,
        "content": {
            "summary": summary,
            "recommendation": recommendation,
            "rationale": rationale,
            "parameter_hints": parameter_hints,
            "related_rule_ids": related_rule_ids,
            "limitations": limitations,
        },
        "verification": {
            "status": "reviewed",
            "host_verified": bool(ev_refs),
            "state_id": None,
            "evidence_refs": ev_refs,
            "metrics_snapshot": None,
            "reviewed_at": "2026-12-13",
            "reviewed_by": "tangbinwu",
        },
        "tags": tags,
        "aliases": aliases,
    }


def build_m4_expansion_entries() -> tuple[list[dict[str, Any]], dict[str, Any], list[dict[str, Any]]]:
    """Build 36 verified static M4 expansion entries, their source registry, and 36 targeted eval queries."""
    ed = EDAGENT_ROOT
    ws = WORKSPACE_ROOT

    entries: list[dict[str, Any]] = [
        # =====================================================================
        # PART 1: 10 Peer-Reviewed VLSI Physical Design Literature Entries
        # =====================================================================
        _mk_entry(
            entry_id="KB-MLIT-001",
            title="Sequence Pair 拓扑对表示与约束图硬宏无重叠解码（Murata et al., TCAD 1996）",
            source_type="literature",
            polarity="neutral_reference",
            src_tuple=_lit_ref(
                "Murata et al., IEEE TCAD 15(12) (1996), pp. 1518-1524",
                "Sec. II-IV (Sequence Pair & Constraint Graphs)",
                "doi-10.1109-43.552084",
                "H. Murata, K. Fujiyoshi, S. Nakatake, Y. Kajitani, VLSI Module Placement Based on Rectangle-Packing by the Sequence-Pair, IEEE TCAD, 1996.",
            ),
            pdks=["pdk_agnostic", "nangate45", "sky130", "asap7"],
            stages=["floorplan", "placement"],
            backend_versions=["*"],
            case_ids=["*"],
            min_macros=2,
            max_macros=None,
            eval_levels=["L0_toy_geometry", "L1_real_macro_legal"],
            preconditions=["硬宏建模为刚性矩形且需要严格无重叠的拓扑表示"],
            summary="Sequence Pair 用一对宏排列编码所有模块间上下左右相对拓扑，通过水平/垂直约束图最长路径解码天然保证硬宏无重叠，适合模拟退火等组合宏布局搜索。",
            recommendation="当算法智能体需要构造中小规模刚性宏无重叠搜索空间时，可优先采用 Sequence Pair 配合约束图求坐标，并附加固定边界与通道权重边。",
            rationale="拓扑表示将连续坐标约束转化为排列空间，避免大量非法重叠状态浪费退火评估次数。",
            parameter_hints={"decode_complexity": "O(n^2) or O(n log log n) with LCS"},
            related_rule_ids=["MS-NON_OVERLAP", "MS-MIN_SPACING", "MS-CORE_BOUNDARY"],
            limitations=["原生 Sequence Pair 对固定坐标障碍物与大量预置硬宏处理较繁琐，需扩展虚拟约束边"],
            tags=["literature", "sequence_pair", "floorplanning", "rectangle_packing", "constraint_graph"],
            aliases=["Sequence Pair", "序列对", "约束图打包", "Murata 1996"],
        ),
        _mk_entry(
            entry_id="KB-MLIT-002",
            title="B*-Tree 紧凑二叉树宏布局表示与左底紧致化（Chang et al., DAC 2000）",
            source_type="literature",
            polarity="positive",
            src_tuple=_lit_ref(
                "Chang et al., DAC 2000, pp. 452-455",
                "Sec. 2-3 (B*-Tree Representation & Linear Packing)",
                "doi-10.1145-337292.337541",
                "Y.-C. Chang, Y.-W. Chang, G.-M. Wu, S.-W. Wu, B*-Trees: A New Representation for Non-Slicing Floorplans, DAC, 2000.",
            ),
            pdks=["pdk_agnostic", "nangate45", "sky130", "asap7"],
            stages=["floorplan", "placement"],
            backend_versions=["*"],
            case_ids=["*"],
            min_macros=2,
            max_macros=None,
            eval_levels=["L0_toy_geometry", "L1_real_macro_legal"],
            preconditions=["非切片硬宏版图规划且希望以 O(n) 线性时间完成紧密打包"],
            summary="B*-Tree 以有序二叉树表示左底紧致化非切片版图，左子节点紧贴右侧、右子节点紧贴上方，支持 O(n) 线性时间轮廓线解码，搜索空间显著小于序列对。",
            recommendation="针对需要快速迭代大量候选布图拓扑的模拟退火/启发式求解器，优先采用 B*-Tree + 水平轮廓线链表实现线性复杂度无重叠打包。",
            rationale="左底紧致化剔除了大量含无意义空隙的冗余解，在相同迭代预算内更容易找到紧凑高利用率的合法宏布局。",
            parameter_hints={"decode_complexity": "O(n)", "packing_property": "admissible_left_bottom_compacted"},
            related_rule_ids=["MS-NON_OVERLAP", "MS-CORE_BOUNDARY", "MS-ASPECT_RATIO_TARGET"],
            limitations=["默认向单角紧致堆积，若不显式引入四边贴边或通道虚拟间距，易导致局部布线通道过窄"],
            tags=["literature", "bstar_tree", "non_slicing", "linear_packing", "floorplanning"],
            aliases=["B*-Tree", "B星树", "非切片布图", "轮廓线打包", "Chang DAC 2000"],
        ),
        _mk_entry(
            entry_id="KB-MLIT-003",
            title="Corner Block List（CBL）无空隙拓扑拼接与线性解码机制（Hong et al., ICCAD 2000）",
            source_type="literature",
            polarity="neutral_reference",
            src_tuple=_lit_ref(
                "Hong et al., ICCAD 2000, pp. 8-12",
                "Sec. 2-4 (Corner Block List Mosaic Floorplan)",
                "doi-10.1109-ICCAD.2000.896443",
                "X. Hong, G. Huang, Y. Cai, J. Gu, S. Dong, C.-K. Cheng, J. Gu, Corner Block List: An Effective and Efficient Topological Representation of Non-Slicing Floorplan, ICCAD, 2000.",
            ),
            pdks=["pdk_agnostic", "nangate45", "sky130"],
            stages=["floorplan", "placement"],
            backend_versions=["*"],
            case_ids=["*"],
            min_macros=2,
            max_macros=None,
            eval_levels=["L0_toy_geometry", "L1_real_macro_legal"],
            preconditions=["面向马赛克划分型硬宏布图规划且需低时间复杂度解码"],
            summary="Corner Block List（CBL）用模块序列、T 型接点方向位与接点数量三元组编码马赛克非切片版图，线性时间 O(n) 解码且天然适配房间式区域划分。",
            recommendation="当任务目标强调矩形核区整齐分区与块间对齐关系时，可参考 CBL 拓扑编码并结合空白房间节点显式保留标准单元通道。",
            rationale="CBL 编码紧致且每次局部扰动无需重建全局约束图，适合与多目标线长/长宽比优化结合。",
            parameter_hints={"tuple_fields": ["S_blocks", "L_orientations", "T_junction_counts"], "decode_complexity": "O(n)"},
            related_rule_ids=["MS-NON_OVERLAP", "MS-ASPECT_RATIO_TARGET", "MS-CHANNEL_WIDTH"],
            limitations=["纯马赛克假设不包含自由空隙，处理稀疏宏或带固定阻塞的真实 SoC 需引入 dummy rooms"],
            tags=["literature", "corner_block_list", "cbl", "mosaic_floorplan", "iccad"],
            aliases=["Corner Block List", "CBL", "角块表", "马赛克布图"],
        ),
        _mk_entry(
            entry_id="KB-MLIT-004",
            title="NTUplace3 多层解析布局与布线拥塞感知白空间分配（Chen et al., TCAD 2008）",
            source_type="literature",
            polarity="positive",
            src_tuple=_lit_ref(
                "Chen et al., IEEE TCAD 27(7) (2008), pp. 1228-1240",
                "Sec. III-V (Multilevel Analytical Placement & Whitespace Allocation)",
                "doi-10.1109-TCAD.2008.923063",
                "T.-C. Chen, Z.-W. Jiang, T.-C. Hsu, H.-C. Chen, Y.-W. Chang, NTUplace3: An Analytical Placer for Large-Scale Mixed-Size Designs With Preplaced Blocks and Density Constraints, IEEE TCAD, 2008.",
            ),
            pdks=["pdk_agnostic", "nangate45", "sky130", "asap7"],
            stages=["placement", "routing", "optimization"],
            backend_versions=["*"],
            case_ids=["*"],
            min_macros=1,
            max_macros=None,
            eval_levels=["L1_real_macro_legal", "L2_std_placement_proxy", "L3_full_backend"],
            preconditions=["混合尺寸（宏+标准单元）大规模解析布局且存在局部布线拥塞热点"],
            summary="NTUplace3 指出仅追求最小 HPWL 会将高引脚密度单元压入宏周边窄区引发布线溢出，通过局部单元膨胀（Cell Inflation）与密度约束白空间分配可显著改善可布通性。",
            recommendation="当 L2 全局布线或宏引脚周边出现局部溢出时，适当下调局部 target_density 或扩大宏 halo/引脚退避区，换取更低详布 DRC。",
            rationale="以少量可控线长代价换取高引脚区额外布线轨道，可避免详布阶段死锁或违例爆炸。",
            parameter_hints={"strategy": "congestion_aware_whitespace_allocation"},
            related_rule_ids=["MS-MACRO_HALO", "MS-PIN_ACCESS_KEEPOUT", "MS-CORE_UTILIZATION_RANGE"],
            limitations=["过度白空间膨胀会拉长关键路径线长，须在 L2/L3 实测验证而非单看密度"],
            tags=["literature", "ntuplace3", "analytical_placement", "routability", "whitespace"],
            aliases=["NTUplace3", "白空间分配", "单元膨胀", "可布通性驱动布局"],
        ),
        _mk_entry(
            entry_id="KB-MLIT-005",
            title="ePlace 静电势场解析布局与 Nesterov 梯度加速框架（Lu et al., TODAES 2015）",
            source_type="literature",
            polarity="neutral_reference",
            src_tuple=_lit_ref(
                "Lu et al., ACM TODAES 20(2) (2015), Article 17",
                "Sec. 3-5 (Electrostatic Analogy & Nesterov Acceleration)",
                "doi-10.1145-2699873",
                "J. Lu, P. Chen, C.-C. Chang, L. Sha, D. J.-H. Huang, C.-C. Teng, C.-K. Cheng, ePlace: Electrostatics-Based Placement Using Fast Fourier Transform and Nesterov's Method, ACM TODAES, 2015.",
            ),
            pdks=["pdk_agnostic", "nangate45", "sky130", "asap7"],
            stages=["placement", "optimization"],
            backend_versions=["*"],
            case_ids=["*"],
            min_macros=0,
            max_macros=None,
            eval_levels=["L1_real_macro_legal", "L2_std_placement_proxy"],
            preconditions=["理解 iPL/RePlAce/DREAMPlace 等静电解析全局布局器的收敛行为与参数敏感性"],
            summary="ePlace 将单元面积类比为电荷密度，利用二维离散余弦变换（DCT）求解泊松方程得到全局平滑排斥电场，并配合 Nesterov 加速梯度实现高质量全局散布。",
            recommendation="调节静电解析布局器（如 iEDA iPL）时，应同步关注 target_density 与步长/惩罚权重演化，避免大尺寸硬宏电荷过强导致早期震荡或发散。",
            rationale="静电势能具有全局二阶平滑性，但大面积硬宏对应的局部高电荷密度若未加预处理容易撕裂周边标准单元分布。",
            parameter_hints={"solver": "2D_DCT_Poisson_Nesterov"},
            related_rule_ids=["MS-CORE_UTILIZATION_RANGE", "MS-OBJ_PIN_BASED_HPWL"],
            limitations=["全局静电布局产出为连续重叠解，仍高度依赖后续宏合法化与标准单元详细合法化"],
            tags=["literature", "eplace", "electrostatics", "nesterov", "global_placement"],
            aliases=["ePlace", "静电势场布局", "泊松方程布局", "Nesterov 梯度"],
        ),
        _mk_entry(
            entry_id="KB-MLIT-006",
            title="AutoDMP 多目标贝叶斯优化驱动的宏布局超参数探索（Agnesina et al., ISPD 2023）",
            source_type="literature",
            polarity="positive",
            src_tuple=_lit_ref(
                "Agnesina et al., ISPD 2023, pp. 149-157",
                "Sec. 3-4 (Multi-Objective BO over DREAMPlace Macro Parameters)",
                "doi-10.1145-3569052.3578923",
                "A. Agnesina, P. Rajvanshi, T. Yang, G. Pradipta, A. Jiao, B. Keller, B. Khailany, H. Ren, AutoDMP: Automated DREAMPlace-Based Macro Placement, ISPD, 2023.",
            ),
            pdks=["pdk_agnostic", "nangate45", "sky130", "asap7"],
            stages=["floorplan", "placement", "optimization"],
            backend_versions=["*"],
            case_ids=["*"],
            min_macros=2,
            max_macros=None,
            eval_levels=["L1_real_macro_legal", "L2_std_placement_proxy", "L3_full_backend"],
            preconditions=["需要在有限后端算力预算内联合搜索密度、halo、线长权重等多维布局超参"],
            summary="AutoDMP 表明在固定底层解析布局引擎下，对 target_density、宏 halo、边界偏好与线长/密度惩罚权重开展多目标贝叶斯搜索，可稳定产出优于默认配置的帕累托宏布局。",
            recommendation="在 EDA-PD-05 参数扫描与后续智能体调优中，应优先围绕扩核倍率、长宽比、macro_halo、min_channel 与 target_density 建立结构化探索空间，并结合早停过滤劣质点。",
            rationale="调参收益显著且零风险破坏引擎内部稳定性，特别适合作为智能体决策与知识沉淀的首选动作空间。",
            parameter_hints={"key_knobs": ["target_density", "macro_halo", "wirelength_weight", "aspect_ratio"]},
            related_rule_ids=["MS-MACRO_HALO", "MS-CHANNEL_WIDTH", "MS-CORE_UTILIZATION_RANGE", "MS-ASPECT_RATIO_TARGET"],
            limitations=["缺乏后端早停时，纯黑盒搜索在全流程路由下耗时过高，必须结合低成本代理筛选"],
            tags=["literature", "autodmp", "bayesian_optimization", "macro_placement", "ispd2023"],
            aliases=["AutoDMP", "多目标贝叶斯优化", "宏布局调参", "Agnesina ISPD 2023"],
        ),
        _mk_entry(
            entry_id="KB-MLIT-007",
            title="MaskPlace 像素级线长掩码与视觉表征的强化学习宏布局（Lai et al., NeurIPS 2022）",
            source_type="literature",
            polarity="neutral_reference",
            src_tuple=_lit_ref(
                "Lai et al., NeurIPS 2022 (MaskPlace)",
                "Sec. 3 (WireMask, ViewMask & PositionMask)",
                "neurips-2022-maskplace",
                "Y. Lai, Y. Mu, P. Luo, MaskPlace: Fast Chip Placement via Reinforced Visual Representation Learning, NeurIPS, 2022.",
            ),
            pdks=["pdk_agnostic", "nangate45", "sky130"],
            stages=["floorplan", "placement"],
            backend_versions=["*"],
            case_ids=["*"],
            min_macros=2,
            max_macros=None,
            eval_levels=["L0_toy_geometry", "L1_real_macro_legal"],
            preconditions=["顺序决策式逐宏摆放算法需要实时评估候选网格点的增量线长与合法性掩码"],
            summary="MaskPlace 将已摆宏占位与增量 HPWL 渲染为二维位置掩码（PositionMask）和线长掩码（WireMask），在离散网格上屏蔽非法重叠坐标并直接引导逐宏增量最小化线长。",
            recommendation="算法智能体实现贪心或启发式逐宏摆放器时，可借鉴 PositionMask（硬合法性过滤）与 WireMask（增量 HPWL 场）将硬约束前置到候选动作掩码层。",
            rationale="前置合法性掩码在生成阶段即剔除越界与重叠位置，避免先摆后修引发连锁位移。",
            parameter_hints={"masks": ["PositionMask_legality", "WireMask_delta_hpwl"]},
            related_rule_ids=["MS-NON_OVERLAP", "MS-CORE_BOUNDARY", "MS-OBJ_WEIGHTED_MACRO_CENTER_HPWL"],
            limitations=["粗糙网格离散化会损失工艺站点精度，落地真实 iEDA 前必须执行整数 DBU 站点对齐校验"],
            tags=["literature", "maskplace", "wiremask", "reinforcement_learning", "neurips2022"],
            aliases=["MaskPlace", "WireMask", "线长掩码", "PositionMask"],
        ),
        _mk_entry(
            entry_id="KB-MLIT-008",
            title="WireMask-EA 线长掩码引导的黑盒进化宏布局高效搜索（Shi et al., NeurIPS 2023）",
            source_type="literature",
            polarity="positive",
            src_tuple=_lit_ref(
                "Shi et al., NeurIPS 2023 (WireMask-BBO / WireMask-EA)",
                "Sec. 3-4 (Black-Box Optimization with WireMask Greedy Decoding)",
                "neurips-2023-wiremask-ea",
                "Y. Shi, K. Xue, L. Song, C. Qian, Macro Placement by Wire-Mask-Guided Black-Box Optimization, NeurIPS, 2023.",
            ),
            pdks=["pdk_agnostic", "nangate45", "sky130"],
            stages=["floorplan", "placement", "optimization"],
            backend_versions=["*"],
            case_ids=["*"],
            min_macros=2,
            max_macros=None,
            eval_levels=["L0_toy_geometry", "L1_real_macro_legal", "L2_std_placement_proxy"],
            preconditions=["希望无需大规模 RL 预训练即可在单个芯片设计上高效优化宏顺序与坐标"],
            summary="WireMask-EA 证明在 WireMask 贪心无重叠解码器之上结合进化算法（EA）搜索宏摆放顺序与局部扰动，可在不依赖跨芯片 RL 训练的前提下取得极具竞争力的线长与收敛速度。",
            recommendation="Tool Maker 面对新设计需要快速生成确定性优化算子时，可优先考虑“硬约束掩码解码 + 进化/局部邻域搜索”组合，而非重训神经网络策略。",
            rationale="低样本开销、可解释且天然保留合法性硬约束，适配受限算力与可复现验证要求。",
            parameter_hints={"paradigm": "wiremask_greedy_decoder_plus_evolutionary_search"},
            related_rule_ids=["MS-NON_OVERLAP", "MS-MIN_SPACING", "MS-OBJ_WEIGHTED_MACRO_CENTER_HPWL"],
            limitations=["单独优化宏中心 HPWL 仍需结合 L2/L3 标准单元布局与布线验证，防止拥塞倒挂"],
            tags=["literature", "wiremask_ea", "black_box_optimization", "evolutionary", "neurips2023"],
            aliases=["WireMask-EA", "WireMask-BBO", "黑盒进化宏布局"],
        ),
        _mk_entry(
            entry_id="KB-MLIT-009",
            title="ChiPBench 端到端 PPA 宏布局评测基准与代理指标失配警示（Wang et al., NeurIPS 2024）",
            source_type="literature",
            polarity="negative",
            src_tuple=_lit_ref(
                "Wang et al., NeurIPS 2024 Datasets & Benchmarks (ChiPBench)",
                "Sec. 2 & Sec. 4 (Proxy HPWL vs Final Routed PPA Gap)",
                "neurips-2024-chipbench",
                "Z. Wang et al., ChiPBench: A Benchmark for Evaluating AI-based Chip Placement Methods, NeurIPS, 2024.",
            ),
            pdks=["pdk_agnostic", "nangate45", "sky130", "asap7"],
            stages=["verification", "diagnosis"],
            backend_versions=["*"],
            case_ids=["*"],
            min_macros=2,
            max_macros=None,
            eval_levels=["L1_real_macro_legal", "L2_std_placement_proxy", "L3_full_backend"],
            preconditions=["对比不同宏布局算法或撰写消融实验结论时需要避免代理指标误导"],
            summary="ChiPBench 系统实证表明：仅在宏布局阶段表现优异的代理 HPWL/拥塞分值，往往与经过 CTS、详细布线与签核后的最终 WNS/TNS/功耗/DRC 存在显著排序失配。",
            recommendation="所有知识条目与 EDA-PD-07 消融报告必须按 L0/L1/L2/L3 严格分栏标注，禁止将 L1 宏中心 HPWL 改善外推宣称为最终芯片 PPA 或 DRC 签核改善。",
            rationale="真实后端 CTS 缓冲器插入、时序修复与绕线资源竞争会改变布图优劣排序，诚实分层是学术可信底线。",
            parameter_hints={"reporting_rule": "never_extrapolate_L1_proxy_to_L3_PPA"},
            related_rule_ids=["MS-OBJ_PIN_BASED_HPWL", "MS-OBJ_WEIGHTED_MACRO_CENTER_HPWL"],
            limitations=["完整 L3 全流程运行代价高昂，须配合阶段早停在 L1/L2 筛除明显劣解后再对优质候选做 L3 实测"],
            tags=["literature", "chipbench", "ppa_gap", "proxy_mismatch", "benchmarking"],
            aliases=["ChiPBench", "代理指标失配", "端到端 PPA 评测", "NeurIPS 2024"],
        ),
        _mk_entry(
            entry_id="KB-MLIT-010",
            title="宏布局开源复现性与统一输入/约束可比口径规范（Kahng et al., ISPD 2023）",
            source_type="literature",
            polarity="positive",
            src_tuple=_lit_ref(
                "Kahng et al., ISPD 2023 (MacroPlacement Reproducibility Assessment)",
                "Sec. 2-5 (Apples-to-Apples Benchmark & Open Evaluation)",
                "doi-10.1145-3569052.3578926",
                "C.-K. Cheng, A. B. Kahng, S. Kundu, Y. Wang, Z. Wang, Assessment of Reinforcement Learning for Macro Placement, ISPD, 2023.",
            ),
            pdks=["pdk_agnostic", "nangate45", "sky130", "asap7"],
            stages=["input", "verification", "diagnosis"],
            backend_versions=["*"],
            case_ids=["*"],
            min_macros=2,
            max_macros=None,
            eval_levels=["L1_real_macro_legal", "L2_std_placement_proxy", "L3_full_backend"],
            preconditions=["开展多方法宏布局对照消融实验并需要学术可复现性保证"],
            summary="ISPD 2023 复现性评估强调：宏布局对照实验必须锁定同一网表输入、同一 PDK/约束、同一后端版本、相同运行预算与多次随机种子重复，否则结论缺乏可比性。",
            recommendation="EDA-PD-07 三组消融必须强制校验 model_id、tool_catalog_sha256、budget、evaluation_stage 与配对 random_seed 一致性，并公开输入与基线哈希。",
            rationale="控制变量与开源回执可复现是避免算法对比“苹果比橘子”的唯一工程保障。",
            parameter_hints={"required_locks": ["netlist_sha256", "pdk", "backend_version", "budget", "paired_seeds"]},
            related_rule_ids=["MS-CORE_BOUNDARY", "MS-OBJ_PIN_BASED_HPWL"],
            limitations=["不同设计家族规模跨度极大，统计聚合还需额外防范多工艺变体重复计入样本量"],
            tags=["literature", "reproducibility", "macro_placement", "apples_to_apples", "ispd2023"],
            aliases=["ISPD 2023 复现性", "Kahng 宏布局评估", "可比对照口径"],
        ),

        # =====================================================================
        # PART 2: 8 Verified Expert Heuristics from EDA-PD-04..07 Specs & Code
        # =====================================================================
        _mk_entry(
            entry_id="KB-MHEU-001",
            title="整数 DBU 零容差几何复算与 O(N log N) 扫描线重叠加测准则",
            source_type="expert_heuristic",
            polarity="positive",
            src_tuple=_local_ref(
                ws / "EDA-PD-04/src/geometry_checker.py",
                "D:/YT/SRTP-EDA/EDA-PD-04/src/geometry_checker.py",
                "lines 1-90 (DBU integer snapping & sweep-line overlap)",
                "EDA-PD-04 独立几何检查器（整数 DBU 与扫描线校验实现）",
            ),
            pdks=["pdk_agnostic", "nangate45", "sky130", "asap7", "toy"],
            stages=["floorplan", "placement", "verification"],
            backend_versions=["*"],
            case_ids=["*"],
            min_macros=1,
            max_macros=None,
            eval_levels=["L0_toy_geometry", "L1_real_macro_legal", "L2_std_placement_proxy", "L3_full_backend"],
            preconditions=["宿主独立重算硬宏边界、网格对齐、非重叠与最小间距违例"],
            summary="几何合法性校验必须先将全部微米坐标按 dbu_per_micron 转换为整数 DBU 消除浮点舍入误差，再以 O(N log N) 扫描线检测宏重叠与间距，保证与原生 iEDA 零误差对齐。",
            recommendation="禁止用浮点 epsilon 近似判定宏接触或重叠；统一在整数 DBU 网格上执行边界、网格整除、非重叠、halo 与通道宽度核验。",
            rationale="在 2000 DBU/um 下 0.0005 um 的浮点漂移即会造成原生工具拒读 DEF 或误判非法重叠。",
            parameter_hints={"algorithm": "integer_dbu_sweep_line", "complexity": "O(N log N)"},
            related_rule_ids=["MS-CORE_BOUNDARY", "MS-GRID", "MS-NON_OVERLAP", "MS-MIN_SPACING"],
            limitations=["仅检验二维宏观几何与引脚包围盒，不替代详细布线后金属层 DRC 签核"],
            tags=["expert_heuristic", "integer_dbu", "sweep_line", "geometry_checker", "pd04"],
            aliases=["整数 DBU 校验", "扫描线重叠检测", "零容差几何复算"],
        ),
        _mk_entry(
            entry_id="KB-MHEU-002",
            title="硬宏 8 朝向（N/S/E/W/FN/FS/FE/FW）引脚坐标变换与贴墙阻塞规避规则",
            source_type="expert_heuristic",
            polarity="positive",
            src_tuple=_local_ref(
                ws / "EDA-PD-04/docs/EDA-PD-04_ModelSpec规则库_v1.md",
                "D:/YT/SRTP-EDA/EDA-PD-04/docs/EDA-PD-04_ModelSpec规则库_v1.md",
                "Sec. 2-3 (MS-PIN_ACCESS_KEEPOUT & 8-orientation pin transform)",
                "EDA-PD-04 ModelSpec 规则库规范 v1",
            ),
            pdks=["pdk_agnostic", "nangate45", "sky130", "asap7"],
            stages=["floorplan", "placement", "verification"],
            backend_versions=["*"],
            case_ids=["*"],
            min_macros=1,
            max_macros=None,
            eval_levels=["L1_real_macro_legal", "L2_std_placement_proxy", "L3_full_backend"],
            preconditions=["硬宏具有单侧或非对称信号引脚且靠近核区边界摆放"],
            summary="单侧出线 SRAM 贴边摆放时必须按 LEF/DEF 8 种标准朝向精确变换引脚物理坐标，并通过 N/FN 或 E/FW 镜像翻转使引脚侧朝向核中心而非紧贴核墙，避免引脚出线阻塞。",
            recommendation="当左/右核边对置双宏或阵列宏贴边时，联立校验 MS-BOUNDARY_AFFINITY_RATIO 与 MS-PIN_ACCESS_KEEPOUT，确保每颗宏的引脚走廊均面向开放标准单元区。",
            rationale="若仅靠边而不翻转朝向，单侧引脚紧贴核界会直接封死全部端口逃逸通道，引发严重布线拥塞与短路。",
            parameter_hints={"orientations": ["N", "S", "E", "W", "FN", "FS", "FE", "FW"]},
            related_rule_ids=["MS-PIN_ACCESS_KEEPOUT", "MS-BOUNDARY_AFFINITY_RATIO", "MS-OBJ_PIN_BASED_HPWL"],
            limitations=["部分工艺或宏库禁止 90 度旋转（E/W），翻转前须校验工艺行方向与 allow_rotation 契约"],
            tags=["expert_heuristic", "macro_orientation", "pin_access", "mirror_flip", "pd04"],
            aliases=["8 朝向引脚变换", "N/FN 镜像翻转", "贴墙阻塞规避", "引脚朝向核中心"],
        ),
        _mk_entry(
            entry_id="KB-MHEU-003",
            title="四级阶段早停判据（ES-01~ES-04）低成本拦截高危布图方案准则",
            source_type="expert_heuristic",
            polarity="positive",
            src_tuple=_local_ref(
                ws / "EDA-PD-05/docs/EDA-PD-05_参数扫描方案与早停判据_v1.md",
                "D:/YT/SRTP-EDA/EDA-PD-05/docs/EDA-PD-05_参数扫描方案与早停判据_v1.md",
                "Sec. 4 (Early Stop Rules ES-01 ~ ES-04)",
                "EDA-PD-05 参数扫描方案与阶段早停判据规范 v1",
            ),
            pdks=["pdk_agnostic", "nangate45", "sky130"],
            stages=["floorplan", "placement", "routing", "diagnosis"],
            backend_versions=["*"],
            case_ids=["*"],
            min_macros=1,
            max_macros=None,
            eval_levels=["L1_real_macro_legal", "L2_std_placement_proxy", "L3_full_backend"],
            preconditions=["多组布图参数探索且单次完整后端详布耗时达数十分钟至数小时"],
            summary="在 floorplan/macro_placement/placement/legalization 四阶段依次部署 ES-01(宏占比>0.45未扩核)、ES-02(MP失败或硬违例>0)、ES-03(iPL非法或HPWL>1.35x)、ES-04(合法化失败/窄缝超时风险)早停。",
            recommendation="在服务器算力与磁盘受限环境下强制开启 ES-01~ES-04，优先在秒级前段筛除不可布通高危配置，将详布算力集中于合法且线长健康的候选方案。",
            rationale="首版 5 组历史实测标定实现误停率 0.0、真停召回率 1.0，节省 11,401.61 s（95.61%）无效后端时间。",
            parameter_hints={"es01_macro_ratio_cap": 0.45, "es03_hpwl_ratio_cap": 1.35, "es04_channel_um_cap": 4.0},
            related_rule_ids=["MS-MACRO_AREA_RATIO_CAP", "MS-CHANNEL_WIDTH", "MS-OBJ_PIN_BASED_HPWL"],
            limitations=["首版阈值基于 5 组历史观测标定，需在 36 组开发集真机扫描解锁后动态再标定误停率"],
            tags=["expert_heuristic", "early_stop", "es01_es04", "compute_saving", "pd05"],
            aliases=["阶段早停判据", "ES-01", "ES-02", "ES-03", "ES-04", "早停节时"],
        ),
        _mk_entry(
            entry_id="KB-MHEU-004",
            title="双层 Reflexion 8 重 Fail-Closed 证据门控长期知识准入机制",
            source_type="expert_heuristic",
            polarity="positive",
            src_tuple=_local_ref(
                ws / "EDA-PD-06/docs/EDA-PD-06_双层Reflexion架构与准入协议_v1.md",
                "D:/YT/SRTP-EDA/EDA-PD-06/docs/EDA-PD-06_双层Reflexion架构与准入协议_v1.md",
                "Sec. 1-3 (Dual-Layer Isolation & 8-Gate Host Promotion Protocol)",
                "EDA-PD-06 双层 Reflexion 架构与准入协议 v1",
            ),
            pdks=["pdk_agnostic", "nangate45", "sky130", "asap7"],
            stages=["diagnosis", "evolution", "verification"],
            backend_versions=["*"],
            case_ids=["*"],
            min_macros=0,
            max_macros=None,
            eval_levels=["L0_toy_geometry", "L1_real_macro_legal", "L2_std_placement_proxy", "L3_full_backend"],
            preconditions=["智能体需跨任务沉淀运行经验同时防范大模型幻觉与数据污染"],
            summary="短期反思严格绑定任务 scope 哈希且恒标 unverified；长期沉淀必须通过禁止短期直通、宿主权限绑定、留出集隔离、本地 SHA-256、独立检查器复核、反伪造指标、双 Schema 与幂等去重 8 重门禁。",
            recommendation="任何由大模型提炼的经验均不得绕过 HostPromotionGate 直接修改只读基线知识库，仅在全 8 门通过后追加至增量 Overlay 并留存 JSONL 审计日志。",
            rationale="在 10 类对抗攻击单测中实现 10/10 拦截与未复核入库数 = 0，彻底消除 LLM 幻觉污染专家知识库。",
            parameter_hints={"gate_count": 8, "unverified_admitted_cap": 0},
            related_rule_ids=["MS-CORE_BOUNDARY", "MS-NON_OVERLAP"],
            limitations=["门禁拦截错误条目但无法替代高质量探索本身，仍需足够多样的真实开发集运行供给候选"],
            tags=["expert_heuristic", "dual_reflexion", "promotion_gate", "anti_hallucination", "pd06"],
            aliases=["双层 Reflexion", "8 重门禁", "证据门控准入", "防幻觉入库"],
        ),
        _mk_entry(
            entry_id="KB-MHEU-005",
            title="失败案例结构化返工单（ReworkProtocol）与硬约束不可放松锁定规范",
            source_type="expert_heuristic",
            polarity="positive",
            src_tuple=_local_ref(
                ws / "EDA-PD-06/src/rework_protocol.py",
                "D:/YT/SRTP-EDA/EDA-PD-06/src/rework_protocol.py",
                "lines 1-125 (build_failure_rework_record & preserve_hard_constraints)",
                "EDA-PD-06 失败返工协议实现",
            ),
            pdks=["pdk_agnostic", "nangate45", "sky130", "asap7"],
            stages=["floorplan", "placement", "diagnosis", "evolution"],
            backend_versions=["*"],
            case_ids=["*"],
            min_macros=1,
            max_macros=None,
            eval_levels=["L0_toy_geometry", "L1_real_macro_legal", "L2_std_placement_proxy", "L3_full_backend"],
            preconditions=["独立几何检查器或后端阶段返回硬约束违例或冲突中止"],
            summary="每起失败或冲突尝试必须自动签发结构化失败返工单，显式记录 violated_rule_ids、spec_conflicts、证据 SHA-256 及返工动作，并代码级锁定 preserve_hard_constraints = true。",
            recommendation="负样本申请进入长期知识库时强制校验已绑定合法返工单且声明违例与独立检查器实测违例交集非空，防止空泛或编造的失败复盘入库。",
            rationale="失败返工单既指导任务内合法修复，又将高价值避坑经验转化为机器可核验的负样本知识资产。",
            parameter_hints={"preserve_hard_constraints": True},
            related_rule_ids=["MS-CHANNEL_WIDTH", "MS-MACRO_HALO", "MS-MACRO_AREA_RATIO_CAP"],
            limitations=["需配合明确可执行的架构级替代动作（如站点对齐扩核或朝向翻转）才能完成闭环修复"],
            tags=["expert_heuristic", "rework_protocol", "failure_postmortem", "never_relax", "pd06"],
            aliases=["失败返工单", "ReworkProtocol", "硬约束不可放松", "负样本复盘"],
        ),
        _mk_entry(
            entry_id="KB-MHEU-006",
            title="按 RTL 设计家族两层隔离留出集及多工艺变体去重规范",
            source_type="expert_heuristic",
            polarity="positive",
            src_tuple=_local_ref(
                ws / "EDA-PD-07/docs/EDA-PD-07_留出集三组消融实验协议_v1.md",
                "D:/YT/SRTP-EDA/EDA-PD-07/docs/EDA-PD-07_留出集三组消融实验协议_v1.md",
                "Sec. 2 (Two-Tier Holdout Stratification & Variant Deduplication)",
                "EDA-PD-07 留出集三组消融实验协议 v1",
            ),
            pdks=["pdk_agnostic", "nangate45", "sky130", "asap7", "ics55"],
            stages=["verification", "diagnosis"],
            backend_versions=["*"],
            case_ids=["*"],
            min_macros=1,
            max_macros=None,
            eval_levels=["L0_toy_geometry", "L1_real_macro_legal", "L2_std_placement_proxy", "L3_full_backend"],
            preconditions=["设计开发集与留出集消融实验且存在同一芯片多 PDK/子系统变体"],
            summary="留出集必须按 RTL 设计家族隔离并冻结基线哈希；将完全未见家族（Tier-A）与仅共享开发子系统的同族跨规模设计（Tier-B）分表报告，且同一芯片的多工艺/微扰变体须先折叠去重。",
            recommendation="统计泛化结论时必须同时给出用例级与 RTL 家族去重级汇总，并将全部留出集别名注入 HostPromotionGate 阻止评测结果回流调参。",
            rationale="杜绝将同一芯片的 Sky130/ASAP7/扩核微扰变体重复计作独立留出样本导致 $N$ 虚高与数据泄漏。",
            parameter_hints={"stratification": ["tier_a_strict_unseen_rtl_family", "tier_b_intra_family_cross_scale"]},
            related_rule_ids=["MS-CORE_BOUNDARY", "MS-OBJ_PIN_BASED_HPWL"],
            limitations=["独立 RTL 家族数较少时家族级置换检验功效受 $2^K$ 下界约束，须透明并列披露用例级与家族级统计"],
            tags=["expert_heuristic", "holdout_isolation", "rtl_family_split", "variant_dedup", "pd07"],
            aliases=["留出集隔离", "RTL 家族划分", "变体去重", "Tier-A Tier-B 分层"],
        ),
        _mk_entry(
            entry_id="KB-MHEU-007",
            title="消融实验右删失惩罚统计（防幸存者偏差）与非参数配对检验规范",
            source_type="expert_heuristic",
            polarity="positive",
            src_tuple=_local_ref(
                ws / "EDA-PD-07/src/metrics_aggregator.py",
                "D:/YT/SRTP-EDA/EDA-PD-07/src/metrics_aggregator.py",
                "lines 80-160 (Sign-Flip Permutation, Bootstrap CI & Penalized Censored Runs)",
                "EDA-PD-07 统一指标统计与配对检验脚手架",
            ),
            pdks=["pdk_agnostic", "nangate45", "sky130", "asap7"],
            stages=["verification", "diagnosis"],
            backend_versions=["*"],
            case_ids=["*"],
            min_macros=1,
            max_macros=None,
            eval_levels=["L0_toy_geometry", "L1_real_macro_legal", "L2_std_placement_proxy", "L3_full_backend"],
            preconditions=["三组受控消融存在部分基线运行在预算内未能达标（右删失）且重复样本量中小"],
            summary="对预算内未达标的右删失运行严禁直接丢弃（否则产生幸存者偏差美化基线），须同时报告成功子集与 max_backend_runs+1 惩罚统计，并采用配对符号翻转置换检验、Bootstrap 95% CI 与 Holm 校正。",
            recommendation="所有三组对照（G1 vs G0、G2 vs G1、G2 vs G0）必须按 (case_id, repeat_idx) 精确配对并报告均值、标准差、中位数、极值范围与多重检验校正 p 值。",
            rationale="小样本 EDA 后端运行通常不满足正态方差齐性假设，精确非参数配对检验与删失惩罚更稳健诚实。",
            parameter_hints={"censored_penalty": "max_backend_runs + 1", "multiple_testing": "holm_bonferroni"},
            related_rule_ids=["MS-OBJ_PIN_BASED_HPWL"],
            limitations=["若两组均存在大量预算超时失败，仍须优先考察合法率/可布通率差异而非单一均值"],
            tags=["expert_heuristic", "right_censoring", "permutation_test", "holm_bonferroni", "pd07"],
            aliases=["右删失惩罚", "幸存者偏差", "符号翻转置换检验", "Holm-Bonferroni"],
        ),
        _mk_entry(
            entry_id="KB-MHEU-008",
            title="区分 drc.passed（工具执行完成）与 drc.violation_count==0 及 Token/字符分账规范",
            source_type="expert_heuristic",
            polarity="negative",
            src_tuple=_local_ref(
                ws / "EDA-PD-07/src/edagent_adapter.py",
                "D:/YT/SRTP-EDA/EDA-PD-07/src/edagent_adapter.py",
                "lines 60-130 (DRC truthfulness & token vs context_json_chars separation)",
                "EDA-PD-07 EDAgent 原生结果适配器",
            ),
            pdks=["pdk_agnostic", "nangate45", "sky130"],
            stages=["verification", "diagnosis"],
            backend_versions=["*"],
            case_ids=["*"],
            min_macros=0,
            max_macros=None,
            eval_levels=["L1_real_macro_legal", "L2_std_placement_proxy", "L3_full_backend"],
            preconditions=["解析 EDAgent acceptance_v2 与 context-manager 统计数据时"],
            summary="EDAgent acceptance.json 中 drc.passed=true 仅表示 DRC 引擎成功运行并如实汇报（如 tinyram 仍有 1,041 违例），绝不可误读为零违例；且 JSON 字符数不得混充真实 LLM token 数。",
            recommendation="统计质量与成本时必须读取 drc.violation_count 与 drc.quality_clean，在 L0/L1 强制令 drc_violations=null；仅在具备真实 tokenizer 计数时填报 total_tokens，字符数单列 context_json_chars。",
            rationale="防止验收脚本因字段语义误解把“DRC 跑完了”误报为“零 DRC 干净签核”或把字节数当 token 计费。",
            parameter_hints={"check_fields": ["drc.violation_count", "drc.quality_clean", "context_json_chars"]},
            related_rule_ids=["MS-CORE_BOUNDARY"],
            limitations=["若外部模型网关未返回 usage 字段，total_tokens 必须诚实留空 null 并加注原因"],
            tags=["expert_heuristic", "drc_semantics", "token_accounting", "acceptance_v2", "pd07"],
            aliases=["drc.passed 误读防线", "violation_count", "token 与字符分账"],
        ),

        # =====================================================================
        # PART 3: 6 Real Local EDAgent Backend Documentation Entries
        # =====================================================================
        _mk_entry(
            entry_id="KB-MDOC-001",
            title="工作台完整后端案例准入契约与历史超预算运行不可外推默认配置（case_readiness.py）",
            source_type="backend_doc",
            polarity="negative",
            src_tuple=_local_ref(
                ed / "macro_agent/case_readiness.py",
                "macro_agent/case_readiness.py",
                "lines 8-69 (REQUIRED 16 stages, fits_budget & ready)",
                "EDAgent macro_agent/case_readiness.py",
            ),
            pdks=["nangate45", "sky130"],
            stages=["input", "verification", "diagnosis"],
            backend_versions=ALL_REAL_BACKENDS,
            case_ids=["*"],
            min_macros=0,
            max_macros=None,
            eval_levels=["L3_full_backend"],
            preconditions=["判断某设计案例是否满足工作台 full_backend 生产准入资格"],
            summary="case_readiness.ready() 要求保留全部 16 项完整后端检查点、输入文件 SHA-256 未变更、最终 DEF/GDS 哈希未漂移，且 fits_budget() 严禁以历史超长耗时运行为较短默认预算背书。",
            recommendation="在声明某设计通过工作台 full_backend 资格化前，先校验 cpu_threads/memory_gb/wall_seconds 预算完全吻合且输入与交付物零漂移。",
            rationale="历史 3 小时运行即使跑通也不能证明该设计在 90 分钟默认工作台配置下稳定可用。",
            parameter_hints={"required_stage_count": 16},
            related_rule_ids=["MS-CORE_BOUNDARY"],
            limitations=["仅执行只读资格审计，不自动重新运行后端生成缺失检查点"],
            tags=["backend_doc", "case_readiness", "fits_budget", "qualification", "full_backend"],
            aliases=["case_readiness", "fits_budget", "完整后端准入", "历史超预算拦截"],
        ),
        _mk_entry(
            entry_id="KB-MDOC-002",
            title="原生公共 iDB 抽象 GDS 导出与 KLayout 独立只读版图核验规范（native_gds.py）",
            source_type="backend_doc",
            polarity="positive",
            src_tuple=_local_ref(
                ed / "macro_agent/native_gds.py",
                "macro_agent/native_gds.py",
                "lines 1-46 & 117-137 (validate with klayout.db & export)",
                "EDAgent macro_agent/native_gds.py",
            ),
            pdks=["nangate45", "sky130"],
            stages=["verification", "routing"],
            backend_versions=NANGATE_BACKENDS + SKY130_BACKENDS,
            case_ids=["*"],
            min_macros=0,
            max_macros=None,
            eval_levels=["L3_full_backend"],
            preconditions=["后端完成详细布线并需要导出抽象 GDS 且进行独立只读校验"],
            summary="native_gds.export() 通过哈希锁定的 ieda-export 二进制从公共 iDB 导出抽象 GDS，随后由 native_gds.validate() 调用独立 klayout.db 解析校验顶层单元、实例变换与端口一致性。",
            recommendation="验收 GDS 交付物时必须核查独立 KLayout 回读错误列表为空，且清晰披露抽象 GDS 不等同于含晶体管级物理图层的代工厂流片签核 GDS。",
            rationale="用第三方独立版图内核（KLayout）交叉验证 iEDA 导出结果，防止导出器静默截断或空文件。",
            parameter_hints={"validator": "klayout.db", "manifest": "environments/ieda-export/runtime-manifest.json"},
            related_rule_ids=["MS-CORE_BOUNDARY"],
            limitations=["验证的是抽象几何与顶层结构一致性，不包含代工厂 LVS/物理签核 DRC"],
            tags=["backend_doc", "native_gds", "klayout", "gds_export", "readback"],
            aliases=["native_gds", "抽象 GDS 核验", "KLayout 独立检查"],
        ),
        _mk_entry(
            entry_id="KB-MDOC-003",
            title="Sky130 GCD 受限容器化 iEDA 冒烟流程与目录不覆盖准则（ieda_runtime.py）",
            source_type="backend_doc",
            polarity="neutral_reference",
            src_tuple=_local_ref(
                ed / "macro_agent/ieda_runtime.py",
                "macro_agent/ieda_runtime.py",
                "lines 1-95 (docker adapter, parse_placement_report & run_case)",
                "EDAgent macro_agent/ieda_runtime.py",
            ),
            pdks=["sky130"],
            stages=["input", "placement", "verification"],
            backend_versions=SKY130_BACKENDS,
            case_ids=["*"],
            min_macros=0,
            max_macros=0,
            eval_levels=["L2_std_placement_proxy"],
            preconditions=["在受限容器环境下对固定 Sky130 GCD 标准单元样本执行独立冒烟校验"],
            summary="ieda_runtime.py 提供面向固定 Sky130 GCD 夹具的受限容器化 iEDA 冒烟适配与布局报告解析，明确与 L0 教学 JSON 布局分离，并在输出目录残留未完成状态时拒绝覆写。",
            recommendation="运行容器冒烟校验若遇未完成残留目录，必须创建全新 run 目录而非强行覆盖，且严禁将此单样本冒烟流程当作通用教学 JSON 转换器。",
            rationale="保护历史运行证据完整性并明确真实容器流程与教学几何层的边界。",
            parameter_hints={"default_case": "sky130_gcd", "invoke_timeout_s": 20},
            related_rule_ids=["MS-CORE_BOUNDARY", "MS-GRID"],
            limitations=["仅面向标准单元 Sky130 GCD 固定夹具，不直接用于含宏大型网表全流程"],
            tags=["backend_doc", "ieda_runtime", "sky130_gcd", "container_smoke"],
            aliases=["ieda_runtime", "Sky130 GCD 容器冒烟", "不覆写输出目录"],
        ),
        _mk_entry(
            entry_id="KB-MDOC-004",
            title="服务器端只读历史 Hold 标定与哈希锁定 ieda-hold-guard-v1 修复边界（hold_calibration & hold_repair）",
            source_type="backend_doc",
            polarity="positive",
            src_tuple=_local_ref(
                ed / "macro_agent/hold_repair.py",
                "macro_agent/hold_repair.py",
                "lines 1-65 & 141-168 (BASE_SHA, HOLD_SHA256, guarded_binary & comparable)",
                "EDAgent macro_agent/hold_repair.py & hold_calibration.py",
            ),
            pdks=["nangate45"],
            stages=["optimization", "verification", "diagnosis"],
            backend_versions=NANGATE_BACKENDS,
            case_ids=["*"],
            min_macros=0,
            max_macros=11,
            eval_levels=["L3_full_backend"],
            preconditions=["Nangate45 后端执行 to_hold 阶段触发进度条除零 SIGFPE 或需要验证保持时间修复等价性"],
            summary="hold_calibration.py 与 hold_repair.py 将历史标定目录设为只读，对 iEDA 二进制进度条除数做 10 字节 NOP 钳位生成哈希锁定变体 ieda-hold-guard-v1，并校验数值等价容差 1e-9。",
            recommendation="启用 opt-in hold guard 修复 tinyram 等案例 to_hold 崩溃时，必须核验 BASE_SHA 与 HOLD_SHA256 一致且不篡改历史标定目录。",
            rationale="极小范围、可复算哈希的定点二进制保护避免误改核心时序算法，同时保证可审计性。",
            parameter_hints={"tool_dir": "environments/ieda-hold-guard-v1", "comparable_tol": 1e-9},
            related_rule_ids=["MS-CORE_BOUNDARY"],
            limitations=["属于服务器端受控定点修复研究路径，仅对显式声明启用的案例生效"],
            tags=["backend_doc", "hold_repair", "hold_calibration", "ieda_hold_guard", "sigfpe"],
            aliases=["hold_repair", "hold_calibration", "ieda-hold-guard-v1", "to_hold SIGFPE"],
        ),
        _mk_entry(
            entry_id="KB-MDOC-005",
            title="SWERV 布线前预筛选作业调度锁与只写新候选目录规范（swerv_screening.py）",
            source_type="backend_doc",
            polarity="neutral_reference",
            src_tuple=_local_ref(
                ed / "macro_agent/swerv_screening.py",
                "macro_agent/swerv_screening.py",
                "lines 1-85 (frozen pre-route study, scheduler lock & historical_seed)",
                "EDAgent macro_agent/swerv_screening.py",
            ),
            pdks=["nangate45"],
            stages=["floorplan", "placement", "diagnosis"],
            backend_versions=["swerv-nangate-native-v1", "swerv-nangate-native-v1-ssh-bwrap-quality-v2"],
            case_ids=["swerv_nangate45"],
            min_macros=3,
            max_macros=3,
            eval_levels=["L2_std_placement_proxy"],
            preconditions=["在共享服务器上对 swerv_nangate45 开展布线前筛选研究"],
            summary="swerv_screening.py 明确限定为冻结的布线前（pre-route）研究作业：共享生产调度锁防并发争抢、原始输入保持只读、仅向新候选目录写入、不执行详布且不自动晋升为生产配置。",
            recommendation="在服务器高负载下分析 swerv_nangate45 候选布图时，应复用布线前筛选阶段指标与调度锁隔离，待筛选出低风险扩核配置后再申请详布验证。",
            rationale="在数小时详布之前用低成本布线前筛选过滤候选，同时杜绝未验收实验污染生产任务状态。",
            parameter_hints={"parent_run": "remote-ba81f7bdbfebcf944da30462", "no_routing_promotion": True},
            related_rule_ids=["MS-MACRO_AREA_RATIO_CAP", "MS-OBJ_PIN_BASED_HPWL"],
            limitations=["不含详细布线与签核 DRC，筛选通过不代表 17 阶段最终签核干净"],
            tags=["backend_doc", "swerv_screening", "pre_route", "scheduler_lock"],
            aliases=["swerv_screening", "SWERV 布线前筛选", "生产调度锁"],
        ),
        _mk_entry(
            entry_id="KB-MDOC-006",
            title="实验性 HD Routed-DEF 配置边界与禁止静默覆盖 PDN 脚本准则（routed_stages.py）",
            source_type="backend_doc",
            polarity="negative",
            src_tuple=_local_ref(
                ed / "macro_agent/routed_stages.py",
                "macro_agent/routed_stages.py",
                "lines 1-47 & 115-125 (STAGES, BUDGET & PDN fail-closed guard)",
                "EDAgent macro_agent/routed_stages.py",
            ),
            pdks=["sky130"],
            stages=["clock", "routing", "verification"],
            backend_versions=ROUTED_BACKENDS,
            case_ids=["*"],
            min_macros=0,
            max_macros=2,
            eval_levels=["L3_full_backend"],
            preconditions=["运行 Sky130 实验性 routed-DEF 后端配置（含 CTS、合法化、布线、填充、DRC 与回读）"],
            summary="routed_stages.py 声明其仅覆盖实验性 HD routed-DEF 阶段（预算 3600s/4 线程/8 GB），不宣称完整服务器流等价、原生 GDS 或流片签核；遇不支持的案例 PDN 脚本必须报错而非静默覆盖。",
            recommendation="调用 routed_stages 时必须先确认案例 PDN 脚本受支持，并如实区分 routed-DEF 验证通过与完整 GDS/签核通过的差异。",
            rationale="静默替换 PDN 脚本会引入隐蔽电源网络短路或违例，破坏物理结果的可归因性。",
            parameter_hints={"wall_seconds": 3600, "cpu_threads": 4, "memory_gb": 8},
            related_rule_ids=["MS-CORE_BOUNDARY"],
            limitations=["不含原生 GDS 导出与时序签核，不可外推为完整 17 阶段全流通过"],
            tags=["backend_doc", "routed_stages", "pdn_guard", "sky130"],
            aliases=["routed_stages", "HD routed-DEF", "禁止静默覆盖 PDN"],
        ),

        # =====================================================================
        # PART 4: 12 Real Local EDAgent Project API Entries
        # =====================================================================
        _mk_entry(
            entry_id="KB-MAPI-001",
            title="主智能体受控检查点分支反馈接口（feedback_control.py）",
            source_type="project_api",
            polarity="positive",
            src_tuple=_local_ref(
                ed / "macro_agent/feedback_control.py",
                "macro_agent/feedback_control.py",
                "lines 11-33 & 105-259 (PAUSES, DENSITIES, branch, compare & rpc)",
                "EDAgent macro_agent/feedback_control.py",
            ),
            pdks=["nangate45", "sky130"],
            stages=["placement", "optimization", "diagnosis"],
            backend_versions=ALL_REAL_BACKENDS,
            case_ids=["*"],
            min_macros=0,
            max_macros=None,
            eval_levels=["L2_std_placement_proxy", "L3_full_backend"],
            preconditions=["主智能体需在 export_def/legalization/drc 检查点发起受控参数分支对比"],
            summary="feedback_control.py 在不可变父态上提供受控分支（branch）、分段执行（execute_segment）与对比（compare）RPC 接口，限定目标密度档位 0.50–0.70 且禁止动态生成代码或私自晋升。",
            recommendation="主智能体调节布局密度探索改善时，应通过 feedback_control.rpc 在共享预算内派生独立工作区分支并基于宿主对比结果决策。",
            rationale="不可变父态与离散受控调参档位确保任何失败分支均可零损回退，不破坏已验证检查点。",
            parameter_hints={"pauses": ["export_def", "legalization", "drc"], "densities": [0.50, 0.55, 0.60, 0.65, 0.70]},
            related_rule_ids=["MS-CORE_UTILIZATION_RANGE"],
            limitations=["仅支持预注册有限密度参数调整，不支持自定义算法代码生成"],
            tags=["project_api", "feedback_control", "checkpoint_branch", "target_density"],
            aliases=["feedback_control", "检查点分支", "目标密度档位"],
        ),
        _mk_entry(
            entry_id="KB-MAPI-002",
            title="L0 教学层确定性几何内核接口（geometry.py）",
            source_type="project_api",
            polarity="neutral_reference",
            src_tuple=_local_ref(
                ed / "macro_agent/geometry.py",
                "macro_agent/geometry.py",
                "lines 1-94 (rect_overlap, legality, apply_moves, hpwl, metrics)",
                "EDAgent macro_agent/geometry.py",
            ),
            pdks=["toy"],
            stages=["floorplan", "placement", "verification"],
            backend_versions=["toy-geometry-v1"],
            case_ids=["*"],
            min_macros=1,
            max_macros=None,
            eval_levels=["L0_toy_geometry"],
            preconditions=["在 L0 教学案例或隔离沙箱中验证算法算子移动与宏中心 HPWL"],
            summary="geometry.py 实现抽象单位的确定性教学几何校验与宏中心 HPWL 计算；apply_moves() 严格拦截空移动列表、重复/未知宏、固定宏移动以及非有限浮点坐标（NaN/Inf）。",
            recommendation="仅在 L0_toy_geometry 阶段用于快速机制与算法接口验证；迁移到真实 iEDA 数据库时必须切换至整数 DBU 引脚级检查器（EDA-PD-04 / pin_metrics）。",
            rationale="轻量只读拷贝可安全注入 AppContainer 沙箱，但抽象单位和宏中心近似不能替代真实物理层。",
            parameter_hints={"pin_model": "macro_center_abstract_units"},
            related_rule_ids=["MS-FIXED_MACROS", "MS-NON_OVERLAP", "MS-OBJ_WEIGHTED_MACRO_CENTER_HPWL"],
            limitations=["不含真实引脚偏移、工艺站点网格、标准单元或布线拥塞，严禁与 L1–L3 混算"],
            tags=["project_api", "geometry", "toy_layer", "apply_moves", "fixed_macro"],
            aliases=["geometry.py", "L0 教学几何", "apply_moves", "宏中心 HPWL"],
        ),
        _mk_entry(
            entry_id="KB-MAPI-003",
            title="确定性 iEDA 阶段驱动与新鲜 iDB 回读一致性校验（ieda_stages.py）",
            source_type="project_api",
            polarity="positive",
            src_tuple=_local_ref(
                ed / "macro_agent/ieda_stages.py",
                "macro_agent/ieda_stages.py",
                "lines 20-35 & 94-143 (REGISTERED_CASES, execute & fresh iDB readback)",
                "EDAgent macro_agent/ieda_stages.py",
            ),
            pdks=["nangate45", "sky130"],
            stages=["input", "floorplan", "placement", "verification"],
            backend_versions=ALL_REAL_BACKENDS,
            case_ids=["*"],
            min_macros=0,
            max_macros=None,
            eval_levels=["L1_real_macro_legal", "L2_std_placement_proxy", "L3_full_backend"],
            preconditions=["通过桌面端或工作台执行已注册案例的确定性 iEDA 分阶段任务"],
            summary="ieda_stages.py 仅放行 REGISTERED_CASES 内已注册输入包（未注册抛 unsupported_case），在 placement 后触发独立合法性校验，并在 export_def 后启动全新 iEDA 进程回读 DEF 核验零差异。",
            recommendation="新增案例接入前必须完成输入包注册与 manifest 校验，确保每次 export_def 都通过独立新进程 iDB 回读门禁。",
            rationale="新鲜进程回读 DEF 可暴露同进程内存中被掩盖的导出语法缺陷或丢失实例。",
            parameter_hints={"readback_mode": "fresh_ieda_process"},
            related_rule_ids=["MS-CORE_BOUNDARY", "MS-NON_OVERLAP"],
            limitations=["未注册案例将直接拒绝执行，防止临时脚本绕过输入冻结契约"],
            tags=["project_api", "ieda_stages", "registered_cases", "fresh_readback"],
            aliases=["ieda_stages", "REGISTERED_CASES", "新鲜 iDB 回读"],
        ),
        _mk_entry(
            entry_id="KB-MAPI-004",
            title="单单元 Liberty 总线位宽显式解析与物理 LEF 引脚核验接口（liberty_buses.py）",
            source_type="project_api",
            polarity="positive",
            src_tuple=_local_ref(
                ed / "macro_agent/liberty_buses.py",
                "macro_agent/liberty_buses.py",
                "lines 1-27 (read_buses explicit bit_from/bit_to/bit_width checks)",
                "EDAgent macro_agent/liberty_buses.py",
            ),
            pdks=["nangate45", "sky130", "asap7"],
            stages=["input", "verification"],
            backend_versions=ALL_REAL_BACKENDS,
            case_ids=["*"],
            min_macros=1,
            max_macros=None,
            eval_levels=["L1_real_macro_legal", "L3_full_backend"],
            preconditions=["导入含 SRAM 硬宏总线端口（如 addr[0:N]）的 Liberty 时序库与 LEF 物理库"],
            summary="liberty_buses.read_buses() 强制校验含 bus() 定义的硬宏 Liberty 库仅声明单一显式 cell，且每个总线类型同时给出完整的 bit_from、bit_to 与 bit_width，并与物理 LEF 引脚逐位核对。",
            recommendation="接入新 SRAM 宏或黑盒 IP 时先用 liberty_buses.read_buses() 预检总线范围完整性，避免网表导入或时序引擎端口位宽错位。",
            rationale="不完整的 Liberty 总线声明会导致宏端口悬空或总线索引反向，在后端导入阶段静默截断关键连接。",
            parameter_hints={"required_bus_fields": ["bit_from", "bit_to", "bit_width"]},
            related_rule_ids=["MS-PIN_ACCESS_KEEPOUT"],
            limitations=["仅面向单单元宏 Liberty 总线声明校验，不解析多单元标准单元库内部复杂查找表"],
            tags=["project_api", "liberty_buses", "sram_bus", "lef_pin_check"],
            aliases=["liberty_buses", "read_buses", "Liberty 总线位宽校验"],
        ),
        _mk_entry(
            entry_id="KB-MAPI-005",
            title="受限空间局部 Via ECO 补丁与拒绝安全校验接口（local_repair.py）",
            source_type="project_api",
            polarity="positive",
            src_tuple=_local_ref(
                ed / "macro_agent/local_repair.py",
                "macro_agent/local_repair.py",
                "lines 1-78 & 121-245 (validate_parent, local_patch & reject-safe validation)",
                "EDAgent macro_agent/local_repair.py",
            ),
            pdks=["nangate45", "sky130"],
            stages=["routing", "optimization", "verification"],
            backend_versions=NANGATE_BACKENDS + ROUTED_BACKENDS,
            case_ids=["*"],
            min_macros=0,
            max_macros=None,
            eval_levels=["L3_full_backend"],
            preconditions=["在已布线 DEF 上针对局部 DRC 热点执行非代码生成的定点通孔（Via）ECO 修复"],
            summary="local_repair.py 是固定工具适配器（非代码生成）：先通过 validate_parent 校验父态资格，再将通孔替换严格限定在空间局部盒内（local_patch）并经独立 DRC 核验，生产产物永不覆写。",
            recommendation="面对局部集中型通孔 DRC 热点时优先调用空间受限局部 ECO 修复，若核验未改善则拒绝安全保留原父态检查点。",
            rationale="将 ECO 改动锁定在最小空间窗口内，可避免全局重布引发不可预测的时序与新违例抖动。",
            parameter_hints={"version": "local-via-eco-v3-fixed-template-trial", "overwrite_parent": False},
            related_rule_ids=["MS-CORE_BOUNDARY"],
            limitations=["仅针对经父态资格认证后的局部通孔补丁，无法修复宏占比过高引起的全局布线崩溃"],
            tags=["project_api", "local_repair", "via_eco", "reject_safe"],
            aliases=["local_repair", "局部 Via ECO", "空间受限补丁"],
        ),
        _mk_entry(
            entry_id="KB-MAPI-006",
            title="证据绑定主动感知查询与计划防陈旧校验接口（perception.py）",
            source_type="project_api",
            polarity="positive",
            src_tuple=_local_ref(
                ed / "macro_agent/perception.py",
                "macro_agent/perception.py",
                "lines 10-104 (QUERY_SCHEMA, observe & validate_plan)",
                "EDAgent macro_agent/perception.py",
            ),
            pdks=["pdk_agnostic", "toy", "nangate45", "sky130"],
            stages=["diagnosis", "floorplan", "placement"],
            backend_versions=TOY_AND_MAKER_BACKENDS,
            case_ids=["*"],
            min_macros=1,
            max_macros=None,
            eval_levels=["L0_toy_geometry", "L1_real_macro_legal"],
            preconditions=["智能体在规划行动前主动查询连接关系、区域占位或指标报告并产出行动计划"],
            summary="perception.observe() 仅开放 query_connectivity/query_region/query_report 三类受限只读查询；validate_plan() 强制计划引用 1–5 条本轮未过期证据事实且目标宏均为互异可移动宏。",
            recommendation="构建主智能体主动感知回路时，必须先校验每条计划事实对应的证据回执未过时，防止大模型基于旧 state_id 的记忆制定错误移动计划。",
            rationale="将行动计划与实时只读查询回执强绑定，可从输入接口切断幻觉假设与陈旧状态引用。",
            parameter_hints={"allowed_tools": ["query_connectivity", "query_region", "query_report"], "facts_range": [1, 5]},
            related_rule_ids=["MS-TARGET_SCOPE", "MS-FIXED_MACROS"],
            limitations=["查询上限单次最多 12 颗宏，超大规模设计需结合分页或层次聚类查询"],
            tags=["project_api", "perception", "validate_plan", "evidence_binding"],
            aliases=["perception.py", "主动感知查询", "validate_plan", "防陈旧证据"],
        ),
        _mk_entry(
            entry_id="KB-MAPI-007",
            title="确定性工具能力准入注册表（placement_registry.py）",
            source_type="project_api",
            polarity="positive",
            src_tuple=_local_ref(
                ed / "macro_agent/placement_registry.py",
                "macro_agent/placement_registry.py",
                "lines 1-25 & 96-135 (cards, first_run_admitted, select_tool & record_verification)",
                "EDAgent macro_agent/placement_registry.py",
            ),
            pdks=["nangate45", "sky130"],
            stages=["input", "placement", "verification"],
            backend_versions=ALL_REAL_BACKENDS,
            case_ids=["*"],
            min_macros=0,
            max_macros=None,
            eval_levels=["L1_real_macro_legal", "L2_std_placement_proxy", "L3_full_backend"],
            preconditions=["主智能体需按阶段、格式、必选约束与预算从工具目录中筛选可执行布局器"],
            summary="placement_registry.select_tool() 强制依据 stage、format_id、required_constraints、movable_hard_macros、预算与 verified 状态做确定性工具准入，研究候选工具绝不可仅凭名称直接执行。",
            recommendation="调度任何外部或新集成布局工具前必须通过 placement_registry.record_verification() 留存安装与实测验证证据后方可进入可执行集合。",
            rationale="杜绝大模型凭训练记忆编造或直接调用未安装、未认证的占位工具名。",
            parameter_hints={"default_card_limits": {"cpu_threads": 4, "memory_gb": 8, "timeout_seconds": 65}},
            related_rule_ids=["MS-CORE_BOUNDARY", "MS-NON_OVERLAP", "MS-GRID"],
            limitations=["需要针对新工艺/新格式显式维护能力卡片，避免能力声明滞后于实际镜像"],
            tags=["project_api", "placement_registry", "select_tool", "capability_admission"],
            aliases=["placement_registry", "select_tool", "工具能力准入注册表"],
        ),
        _mk_entry(
            entry_id="KB-MAPI-008",
            title="主智能体布线前质量复核闭环接口（quality_review.py）",
            source_type="project_api",
            polarity="positive",
            src_tuple=_local_ref(
                ed / "macro_agent/quality_review.py",
                "macro_agent/quality_review.py",
                "lines 1-97 (sources, inspect, validate, run & report)",
                "EDAgent macro_agent/quality_review.py",
            ),
            pdks=["nangate45"],
            stages=["placement", "optimization", "verification", "diagnosis"],
            backend_versions=["swerv-nangate-native-v1", "swerv-nangate-native-v1-ssh-bwrap-quality-v2"],
            case_ids=["swerv_nangate45"],
            min_macros=3,
            max_macros=3,
            eval_levels=["L2_std_placement_proxy", "L3_full_backend"],
            preconditions=["在 swerv_nangate45 已通过 placement 与 to_drv 检查点后开展布线前质量复核"],
            summary="quality_review.py 规范了“检查（inspect）→ 受限服务器复核（run）→ 接受或保留原态”的主智能体质量评审链路，要求核验 placement 与 to_drv 产物哈希且永不向旧已完成任务回写晋升。",
            recommendation="调用 quality_review 前必须先通过 sources() 确认案例已获该质量配置资格并持有未篡改的 DRV 检查点。",
            rationale="确保质量复核本身可回溯且对既有已完成历史任务保持严格只读隔离。",
            parameter_hints={"required_prior_stages": ["placement", "to_drv"]},
            related_rule_ids=["MS-OBJ_PIN_BASED_HPWL"],
            limitations=["当前代码显式限定仅对 swerv_nangate45 资格化，跨案例复用须先完成独立资格评审"],
            tags=["project_api", "quality_review", "pre_route_quality", "drv_checkpoint"],
            aliases=["quality_review", "布线前质量复核", "DRV 检查点"],
        ),
        _mk_entry(
            entry_id="KB-MAPI-009",
            title="只读模型额度熔断守护接口（quota.py）",
            source_type="project_api",
            polarity="positive",
            src_tuple=_local_ref(
                ed / "macro_agent/quota.py",
                "macro_agent/quota.py",
                "lines 1-191 (read_limits, snapshot, quota_threshold & ensure_quota)",
                "EDAgent macro_agent/quota.py",
            ),
            pdks=["pdk_agnostic", "nangate45", "sky130", "toy"],
            stages=["input", "diagnosis"],
            backend_versions=TOY_AND_MAKER_BACKENDS,
            case_ids=["*"],
            min_macros=0,
            max_macros=None,
            eval_levels=["L0_toy_geometry", "L1_real_macro_legal", "L2_std_placement_proxy", "L3_full_backend"],
            preconditions=["长周期自动化 Agent 或 Algorithm Agent 批量运行前需校验账号与模型额度边界"],
            summary="quota.ensure_quota() 以只读 RPC 查询实时周额度窗口（绝不读取或复制本地认证凭据文件），校验当前登录账号与项目绑定账号一致，并在剩余额度低于停止线时抛出 QUOTA_STOP 熔断。",
            recommendation="批量跑 EDA-PD-07 三组消融重复实验前应挂接 quota_guard，杜绝使用过期额度快照或在额度耗尽时引发半途不配对实验中断。",
            rationale="凭证隔离保障安全合规，额度预熔断防止长跑实验消耗不完整数据破坏三组对照配对。",
            parameter_hints={"threshold_range": [0, 100], "reads_auth_files": False},
            related_rule_ids=["MS-CORE_BOUNDARY"],
            limitations=["依赖本机 Codex/模型网关在线可达，离线纯静态校验时可注入 stub guard"],
            tags=["project_api", "quota", "ensure_quota", "credential_safety"],
            aliases=["quota.py", "ensure_quota", "QUOTA_STOP", "额度熔断"],
        ),
        _mk_entry(
            entry_id="KB-MAPI-010",
            title="隔离上下文算法智能体接口（algorithm_agent.py）",
            source_type="project_api",
            polarity="positive",
            src_tuple=_local_ref(
                ed / "macro_agent/algorithm_agent.py",
                "macro_agent/algorithm_agent.py",
                "lines 1-95 & 177-218 (create_request, check_spec, advance & run_tool)",
                "EDAgent macro_agent/algorithm_agent.py",
            ),
            pdks=["pdk_agnostic", "toy", "nangate45", "sky130"],
            stages=["floorplan", "placement", "evolution"],
            backend_versions=TOY_AND_MAKER_BACKENDS,
            case_ids=["*"],
            min_macros=1,
            max_macros=None,
            eval_levels=["L0_toy_geometry", "L1_real_macro_legal"],
            preconditions=["由 Tool Maker（Algorithm Agent）根据 ModelSpec 生成宏布局 Python 算子并经宿主验收"],
            summary="algorithm_agent.py 强制 ModelSpec、生成代码与独立验证产物三者分文件落盘；生成代码仅在 Windows AppContainer 沙箱内运行，宿主以 check_spec/evaluate 独立验收，交付工具不自动提交改写主版图。",
            recommendation="Tool Maker 接入 EDA-PD-04 规则库时应先过 check_spec() 验证 target_ids 均为互异可移动宏且指标受支持，再进入受限沙箱代码生成与执行。",
            rationale="将算法制造权限与主状态写入权彻底解耦，防止生成代码破坏主任务状态或绕过评价器。",
            parameter_hints={"sandbox": "Windows_AppContainer", "delivery_commits_design": False},
            related_rule_ids=["MS-TARGET_SCOPE", "MS-FIXED_MACROS", "MS-OBJ_WEIGHTED_MACRO_CENTER_HPWL"],
            limitations=["当前沙箱内置评价器面向 L0/L1 几何算子，对接完整 iEDA 需经主智能体统一编排"],
            tags=["project_api", "algorithm_agent", "tool_maker", "appcontainer", "check_spec"],
            aliases=["algorithm_agent", "Tool Maker", "AppContainer 沙箱", "check_spec"],
        ),
        _mk_entry(
            entry_id="KB-MAPI-011",
            title="预算硬上限与结构化 JSON 响应主控制器接口（controller.py）",
            source_type="project_api",
            polarity="positive",
            src_tuple=_local_ref(
                ed / "macro_agent/controller.py",
                "macro_agent/controller.py",
                "lines 19-95 (RunConfig, BudgetExhausted, OperatorExecutionError & Controller._ask)",
                "EDAgent macro_agent/controller.py",
            ),
            pdks=["pdk_agnostic", "toy", "nangate45", "sky130"],
            stages=["floorplan", "placement", "diagnosis", "evolution"],
            backend_versions=TOY_AND_MAKER_BACKENDS,
            case_ids=["*"],
            min_macros=1,
            max_macros=None,
            eval_levels=["L0_toy_geometry", "L1_real_macro_legal"],
            preconditions=["编排多轮感知-规划-算子执行闭环并需要严格预算止损与 Schema 校验"],
            summary="controller.Controller 通过 RunConfig 在初始化阶段校验全部正整数预算上限，运行中用 BudgetExhausted 强制止损，并在 _ask() 层强制校验大模型返回严格符合 JSON Schema 对象。",
            recommendation="接入三组消融实验控制循环时应复用 RunConfig 锁定相同最大调用/运行预算，并对非结构化或超预算响应统一记录归因。",
            rationale="硬预算上限与严格 JSON Schema 门禁是防止智能体陷入无限重试循环的关键宿主护栏。",
            parameter_hints={"exceptions": ["BudgetExhausted", "OperatorExecutionError"]},
            related_rule_ids=["MS-TARGET_SCOPE"],
            limitations=["需配合外部作业超时与服务器磁盘监控以覆盖长耗时原生 EDA 子进程"],
            tags=["project_api", "controller", "run_config", "budget_exhausted"],
            aliases=["controller.py", "RunConfig", "BudgetExhausted", "主控制器预算"],
        ),
        _mk_entry(
            entry_id="KB-MAPI-012",
            title="算法只读便捷查询层与操作系统沙箱安全边界声明（context_api.py）",
            source_type="project_api",
            polarity="neutral_reference",
            src_tuple=_local_ref(
                ed / "macro_agent/context_api.py",
                "macro_agent/context_api.py",
                "lines 1-50 (DesignContext read-only API & OS isolation boundary)",
                "EDAgent macro_agent/context_api.py",
            ),
            pdks=["pdk_agnostic", "toy", "nangate45", "sky130"],
            stages=["floorplan", "placement", "evolution"],
            backend_versions=TOY_AND_MAKER_BACKENDS,
            case_ids=["*"],
            min_macros=1,
            max_macros=None,
            eval_levels=["L0_toy_geometry", "L1_real_macro_legal"],
            preconditions=["向生成式布局算子暴露只读版图查询接口同时防范沙箱逃逸误区"],
            summary="context_api.DesignContext 为沙箱内算法算子提供只读版图查询与候选评估便捷封装，并显式声明“操作系统级沙箱隔离（AppContainer/bwrap）才是真正的安全边界，而非 Python 类封装本身”。",
            recommendation="审查生成代码安全性时绝不可仅依赖 Python 只读属性或深拷贝防护，必须确保全部未信任算子均运行在无写权限、无凭据挂载的 OS 隔离沙箱内。",
            rationale="Python 反射可轻易绕过纯语言级只读包装，明确 OS 沙箱边界可避免架构级安全隐患。",
            parameter_hints={"security_boundary": "OS_sandbox_AppContainer_or_bwrap"},
            related_rule_ids=["MS-FIXED_MACROS", "MS-CORE_BOUNDARY"],
            limitations=["仅覆盖沙箱内 L0/L1 版图数据结构查询，不包含原生 iDB C++ 接口"],
            tags=["project_api", "context_api", "design_context", "os_isolation"],
            aliases=["context_api", "DesignContext", "OS 隔离安全边界"],
        ),
    ]

    # Build source registry for all 36 expansion entries
    sources_reg: dict[str, Any] = {}
    for e in entries:
        sref = e["source"]["source_ref"]
        ev_refs = e["verification"]["evidence_refs"]
        if sref not in sources_reg:
            sources_reg[sref] = {
                "source_type": e["source_type"],
                "content_version": e["source"]["content_version"],
                "citation": e["source"]["citation"],
                "local_path": ev_refs[0]["path"] if ev_refs else None,
                "entry_ids": [],
            }
        sources_reg[sref]["entry_ids"].append(e["entry_id"])

    registry = {
        "schema_version": "pd08-m4-source-registry-v1",
        "generated_at": "2026-12-13T02:15:00+08:00",
        "unique_sources": len(sources_reg),
        "entry_count": len(entries),
        "sources": sources_reg,
    }

    # Build 36 targeted retrieval queries covering every single new M4 entry
    targeted_queries: list[dict[str, Any]] = []
    for idx, e in enumerate(entries, 1):
        bv = (
            "catalog-nangate-full-v1-ssh-bwrap-quality-v2"
            if "*" in e["applicability"]["backend_versions"]
            else e["applicability"]["backend_versions"][0]
        )
        pdk = e["applicability"]["pdks"][0]
        if pdk == "pdk_agnostic":
            pdk = "nangate45"
        stage = e["applicability"]["stages"][0]
        cid = e["applicability"]["case_ids"][0]
        filters: dict[str, Any] = {
            "pdk": pdk,
            "stage": stage,
            "macro_count": max(e["applicability"]["macro_scale"]["min_macros"], 2 if e["applicability"]["macro_scale"]["max_macros"] != 0 else 0),
            "include_cross_case": cid == "*",
        }
        if cid != "*":
            filters["case_id"] = cid
        alias_part = " ".join(e["aliases"][:2])
        targeted_queries.append({
            "qid": f"Q-M4-{idx:02d}",
            "gold_entry_id": e["entry_id"],
            "source_type": e["source_type"],
            "request": {
                "schema_version": "pd02-retrieval-request-v1",
                "query": f"{e['title']} {alias_part}",
                "backend_version": bv,
                "state_id": f"m4_eval_state_{idx:03d}",
                "filters": filters,
                "top_k": 3,
                "min_score": 0.25,
            },
        })

    return entries, registry, targeted_queries


def validate_and_evaluate_m4_expansion() -> dict[str, Any]:
    """Validate all 36 expansion entries and execute live 76-query regression + 36-query expansion eval."""
    entries, registry, targeted_queries = build_m4_expansion_entries()

    # Load PD-04 valid MS-* rule IDs
    rules4 = json.loads((WORKSPACE_ROOT / "EDA-PD-04/data/modelspec_rules_v1.json").read_text(encoding="utf-8"))
    valid_ms_rules = {r["rule_id"] for r in rules4["rules"]}

    # Load existing 48 PD-03 entries + 2 PD-06 overlay entries read-only
    pd03_kb: list[dict[str, Any]] = json.loads(
        (WORKSPACE_ROOT / "EDA-PD-03/data/knowledge_base_v1.json").read_text(encoding="utf-8")
    )
    pd06_overlay: list[dict[str, Any]] = json.loads(
        (WORKSPACE_ROOT / "EDA-PD-06/reports/demo_overlay_kb.json").read_text(encoding="utf-8")
    ).get("entries", [])

    existing_ids = {e["entry_id"] for e in pd03_kb} | {e["entry_id"] for e in pd06_overlay}
    seen_new: set[str] = set()
    holdout_leaks = 0
    local_files_verified = 0

    for e in entries:
        eid = e["entry_id"]
        if eid in existing_ids or eid in seen_new:
            raise ValueError(f"Duplicate entry_id detected: {eid}")
        seen_new.add(eid)
        validate_knowledge_entry(e, require_active_admission=True)
        validate_entry(e, require_active_admission=True, enforce_wildcard_scope=True)
        unknown_ms = [r for r in e["content"]["related_rule_ids"] if r not in valid_ms_rules]
        if unknown_ms:
            raise ValueError(f"{eid} cites unknown MS-* rule(s): {unknown_ms}")
        for cid in e["applicability"]["case_ids"]:
            if cid != "*" and resolve_case_taxonomy(cid)["split"].startswith("tier_"):
                holdout_leaks += 1
        for ref in e["verification"]["evidence_refs"]:
            p = Path(ref["path"])
            if not p.is_file() or lf_sha256(p) != ref["sha256"]:
                raise ValueError(f"{eid} local evidence SHA-256 mismatch: {p}")
            local_files_verified += 1

    if holdout_leaks != 0:
        raise ValueError(f"Holdout leakage detected in M4 expansion: {holdout_leaks}")

    # Run retrieval regression on PD-03's 76-query benchmark using expanded 86-entry KB!
    combined_kb = pd03_kb + pd06_overlay + entries
    lex = load_lexicon(WORKSPACE_ROOT / "EDA-PD-03/data/bilingual_aliases.json")
    retriever = PD03Retriever(combined_kb, lex)

    bench76 = json.loads((WORKSPACE_ROOT / "EDA-PD-03/eval/benchmark_v1.json").read_text(encoding="utf-8"))["queries"]
    in_scope_n = in_scope_recall3 = in_scope_hit1 = 0
    oos_n = oos_ok = 0
    ver_n = ver_ok = 0
    reg_failures: list[dict[str, Any]] = []

    for q in bench76:
        res = retriever.retrieve(q["request"])
        hit_ids = [h["entry_id"] for h in res.get("hits", [])]
        cat = q["category"]
        if cat == "in_scope":
            in_scope_n += 1
            golds = set(q["gold_entry_ids"])
            r3 = bool(golds & set(hit_ids[:3]))
            h1 = bool(hit_ids and hit_ids[0] in golds)
            if r3:
                in_scope_recall3 += 1
            else:
                reg_failures.append({"qid": q["qid"], "cat": cat, "expected": list(golds), "got": hit_ids, "status": res["status"]})
            if h1:
                in_scope_hit1 += 1
        elif cat == "out_of_scope":
            oos_n += 1
            if res["status"] == "no_match" and not hit_ids:
                oos_ok += 1
            else:
                reg_failures.append({"qid": q["qid"], "cat": cat, "expected": "no_match", "got": hit_ids, "status": res["status"]})
        elif cat == "version_incompatible":
            ver_n += 1
            if res["status"] == "incompatible_version" and not hit_ids:
                ver_ok += 1
            else:
                reg_failures.append({"qid": q["qid"], "cat": cat, "expected": "incompatible_version", "got": hit_ids, "status": res["status"]})

    # Run targeted 36-query check for the 36 new M4 entries
    m4_recall3 = m4_hit1 = 0
    m4_failures: list[dict[str, Any]] = []
    for tq in targeted_queries:
        res = retriever.retrieve(tq["request"])
        hit_ids = [h["entry_id"] for h in res.get("hits", [])]
        gold = tq["gold_entry_id"]
        if gold in hit_ids[:3]:
            m4_recall3 += 1
        else:
            m4_failures.append({"qid": tq["qid"], "gold": gold, "got": hit_ids, "status": res["status"]})
        if hit_ids and hit_ids[0] == gold:
            m4_hit1 += 1

    # Save artifacts
    exp_out = ROOT / "data/kb_expansion_m4_static_v1.json"
    reg_out = ROOT / "data/kb_expansion_m4_source_registry.json"
    eval_out = ROOT / "reports/kb_m4_regression_eval_v1.json"
    exp_out.parent.mkdir(parents=True, exist_ok=True)
    eval_out.parent.mkdir(parents=True, exist_ok=True)

    exp_out.write_text(json.dumps(entries, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    reg_out.write_text(json.dumps(registry, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    eval_report = {
        "schema_version": "pd08-kb-m4-regression-eval-v1",
        "evaluated_at": "2026-12-13T02:15:00+08:00",
        "expanded_kb_counts": {
            "pd03_static_frozen": len(pd03_kb),
            "pd06_reflexion_overlay": len(pd06_overlay),
            "pd08_m4_static_expansion": len(entries),
            "total_verified_active_entries": len(combined_kb),
            "m4_target_entries": 120,
            "remaining_server_run_gap": max(0, 120 - len(combined_kb)),
        },
        "validation_summary": {
            "all_36_entries_passed_pd02_pd03_validators": True,
            "local_evidence_files_sha256_verified": local_files_verified,
            "holdout_leak_count": holdout_leaks,
            "pd03_baseline_file_untouched": True,
        },
        "pd03_76query_regression_on_86_entries": {
            "total_queries": len(bench76),
            "recall_at_3": round(in_scope_recall3 / float(in_scope_n), 4),
            "hit_at_1": round(in_scope_hit1 / float(in_scope_n), 4),
            "no_match_accuracy": round(oos_ok / float(oos_n), 4),
            "version_interception_rate": round(ver_ok / float(ver_n), 4),
            "failures": reg_failures,
        },
        "m4_36query_targeted_eval_on_86_entries": {
            "total_queries": len(targeted_queries),
            "recall_at_3": round(m4_recall3 / float(len(targeted_queries)), 4),
            "hit_at_1": round(m4_hit1 / float(len(targeted_queries)), 4),
            "failures": m4_failures,
        },
        "all_gates_passed": (
            in_scope_recall3 / float(in_scope_n) >= 0.95
            and oos_ok == oos_n
            and ver_ok == ver_n
            and m4_recall3 == len(targeted_queries)
        ),
    }
    eval_out.write_text(json.dumps(eval_report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return eval_report


def main() -> None:
    rep = validate_and_evaluate_m4_expansion()
    r76 = rep["pd03_76query_regression_on_86_entries"]
    r36 = rep["m4_36query_targeted_eval_on_86_entries"]
    cnt = rep["expanded_kb_counts"]
    print(
        f"M4 expansion OK: +{cnt['pd08_m4_static_expansion']} verified -> "
        f"{cnt['total_verified_active_entries']}/{cnt['m4_target_entries']} total | "
        f"76Q regression: R@3={r76['recall_at_3']}, H@1={r76['hit_at_1']}, no_match={r76['no_match_accuracy']}, ver={r76['version_interception_rate']} | "
        f"36Q M4: R@3={r36['recall_at_3']}, H@1={r36['hit_at_1']} | all_gates={rep['all_gates_passed']}"
    )
    if not rep["all_gates_passed"]:
        print("Regression failures:", r76["failures"])
        print("M4 failures:", r36["failures"])
        raise SystemExit("M4 expansion regression gate failed!")


if __name__ == "__main__":
    main()
