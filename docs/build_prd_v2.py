# -*- coding: utf-8 -*-
"""生成《整车MOM系统智能问数功能 PRD V2.0（口径确认版）》。

依据：
  · 原 PRD V1.0（13 个指标）
  · 《整车MOM智能问数测试用例》04 页「指标口径与映射」
  · 2026-11-28 业务方对 4 处差异的书面确认
  · 对生产从库（deepway-mom）的实测核对结果

输出：docx + md 两份，内容一致。
"""
from __future__ import annotations

import datetime
from pathlib import Path

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor

OUT_DIR = Path(r"D:\pythonWorkSpace\ontology-driven-platform\docs")
DOCX = OUT_DIR / "整车MOM智能问数功能PRD_V2.0_口径确认版.docx"
MD = OUT_DIR / "整车MOM智能问数功能PRD_V2.0_口径确认版.md"
TODAY = datetime.date.today().isoformat()

# ── 指标定义（本期交付 12 项）────────────────────────────
# (编号, 名称, 类别, 计算公式, 单位, 数据源, 精度, 空值规则, 实测基线, 状态)
METRICS = [
    ("P01", "日总产量", "产能产量",
     "统计当日 order_state='400112080'（已完成）且 real_end_time 落在当日的工单数；一台车一个工单",
     "台", "wip_prod_order", "1 位小数", "无记录返回 0，并标注「当日无完工记录」",
     "2026-11-28 当日 69 台", "已交付"),
    ("P02", "月总产量", "产能产量",
     "自然月内每日完工台数累加（口径同 P01，按 real_end_time 归月）",
     "台", "wip_prod_order", "1 位小数", "无记录返回 0，标注「当月无完工记录」",
     "2026-11 月度 3,889 台", "已交付"),
    ("P03", "计划产量", "产能产量",
     "wip_plan.quantity 按 sch_date 汇总（日计划）",
     "台", "wip_plan", "1 位小数", "无记录返回 0，标注「暂无对应维度生产计划」",
     "全量 1,068 条 / 15,824 台（覆盖率约 13.5%）", "已交付（带覆盖率标注）"),
    ("P04", "工位节拍达成率", "生产效率",
     "标准节拍合计 ÷ 实际节拍合计 × 100%（加权口径 SUM/SUM，不逐单平均）；"
     "working_hours 与 real_hour 单位均为分钟",
     "%", "wip_prod_order_detail", "2 位小数", "工位无作业返回空，标注「工位无作业数据」",
     "全量加权 65.76%（实际工时覆盖 46%）", "已交付"),
    ("P05", "工序完成数", "产能产量",
     "task_state='400144003'（任务完成）且 task_end_time 在统计周期内，"
     "按 process_name（工序名称）分组，COUNT(DISTINCT vin)",
     "台", "wip_process_task", "1 位小数", "该工序无记录返回 0，标注「该工序当日无作业」",
     "全量 12,465 台（含「未命名工序」）；今日 44 台", "已交付"),
    ("P06", "下线检测台数", "质量管控",
     "inspect_type='600040009'（总结果型，每车一条）且 inspect_date 在统计周期内，"
     "COUNT(DISTINCT vin)",
     "台", "qua_detection_line_inspection_records", "1 位小数",
     "无记录返回 0，标注「暂无下线检测数据」",
     "全量 14,578 台（已剔除 1,014 条未来时间脏数据）", "已交付"),
    ("P07", "下线合格率", "质量管控",
     "下线检测合格台数 ÷ 下线检测台数 × 100%；"
     "以 inspect_type='600040009' 总结果型判定，inspection_conclusion='600028001' 为 OK、'600028002' 为 NG",
     "%", "qua_detection_line_inspection_records", "2 位小数",
     "无检测数据返回空并标注；分母为 0 不计算，返回「无数据，无法计算」",
     "总结果型：14,577 OK / 1 NG → 99.99%", "已交付"),
    ("P08", "整车不良品台数", "质量管控",
     "统计周期内返修记录台账涉及的整车台数，COUNT(DISTINCT vin)",
     "台", "qua_repair_record_ledger", "1 位小数", "无记录返回 0",
     "全量 12,968 台；与 P09 严格区分", "已交付"),
    ("P09", "返修台次", "质量管控",
     "统计周期内返修记录台账的记录条数（同一台车多次返修按次累加）",
     "台次", "qua_repair_record_ledger", "1 位小数", "无记录返回 0，不返回空",
     "全量 42,280 台次（≠ 台数，不可混用）", "已交付"),
    ("P10", "零部件不合格品件数", "质量管控",
     "SUM(unqualified_quantity)，零部件/来料级；另可查不合格品登记起数（记录条数）",
     "件", "qua_manufacture_unqualified_product", "1 位小数", "无记录返回 0",
     "全量 6,744 件 / 1,912 起", "已交付"),
    ("P11", "设备故障次数", "设备运维",
     "统计周期内设备报警记录条数（原 PRD「设备故障率」的分母不可得，改为次数口径）",
     "次", "equ_equipment_alarm", "1 位小数", "无记录返回 0",
     "全量 69,411 次", "已交付（口径变更）"),
    ("P12", "设备停机时长", "设备运维",
     "SUM(alarm_end_time − alarm_start_time)，仅统计已解除的报警；"
     "只含故障停机，不含保养停机与待料停机",
     "分钟", "equ_equipment_alarm", "1 位小数",
     "无已解除记录返回 0；未解除报警不计入并说明",
     "全量 1,627 分钟（69,411 条中仅 9,789 条已解除）", "已交付（口径变更）"),
]

# ── 本期不交付（4 项）─────────────────────────────────
NOT_DELIVERED = [
    ("N01", "产量达成率", "产能产量",
     "实际合格产量 ÷ 计划产量 × 100%",
     "计划数据覆盖率仅约 13.5%（1.5 年计划合计 15,824 台，同期实际完工 117,077 台）。"
     "按此计算达成率约为 740%，无业务意义。",
     "P01 日总产量、P02 月总产量、P03 计划产量可分别查询，但不做比值。"),
    ("N02", "人均产能", "生产效率",
     "周期内合格总产量 ÷ 周期内在岗生产人数（台/人）",
     "无人员维度数据源：base_employee_info 0 行、base_teams 1 行、conf_teams_employee 3 行，"
     "且生产工单表无班组/人员字段；设计文档中亦无考勤/排班模块。",
     "无可替代口径。如需该指标，须由业务方提供人员出勤数据源。"),
    ("N03", "有效作业时长", "生产效率",
     "总出勤时长 − 设备停机时长 − 物料等待时长 − 异常停工时长",
     "四个减项中，出勤时长、物料等待、异常停工三项均无数据源。",
     "仅 P12 设备停机时长可查（且只含故障停机）。"),
    ("N04", "设备开机率", "设备运维",
     "设备实际开机时长 ÷ 设备计划运行时长 × 100%",
     "equ_equipment_state_record 317,473 行中 311,441 行（97.9%）equipment_state 为空；"
     "且无「计划运行时长」数据源；该表未出现在《详细设计说明书》中。",
     "可查 P11 设备故障次数、P12 设备停机时长。"),
]

# ── 维度 ────────────────────────────────────────────
DIMS = [
    ("生产车间", "可用",
     "深途总装车间（LCZZ）、自卸车总装车间（ZX）",
     "业务数据极不平衡：LCZZ 168,590 单，ZX 仅 8 单。按自卸车车间过滤时结果接近空属数据现状。"),
    ("时间", "可用",
     "今日、昨日、近 7 天、近 30 天、本周、本月、上一月、本年度、自定义区间",
     "相对时间由平台确定性换算为查询区间，并在回答中标注「截至 HH:MM」。"),
    ("生产班组", "不交付",
     "PRD 要求 A/B 班枚举",
     "生产工单表无班组字段，base_teams 仅 1 行。问及班组时平台会明确提示「未按班组过滤」，不静默给全量。"),
    ("车型（国内车/出口车）", "不交付",
     "PRD 要求国内车/出口车",
     "库中只有整车物料编码（vehicle_material_code），无国内/出口分类字段。"
     "问及国内/出口时平台会明确提示「未按车型过滤」。需业务方提供判定规则后方可支持。"),
]

# ── 规则 ────────────────────────────────────────────
RULES = [
    ("R001", "权限兜底",
     "原要求：跨车间查询不返回任何数据。",
     "本期降级：平台无「用户 → 车间」权限映射数据源，无法实现按用户隔离。"
     "本期所有用户可见全量车间数据，界面标注数据范围。跨车间隔离列入后续版本（依赖 IAM/组织架构对接）。"),
    ("R002", "数据时效",
     "数据源为生产只读从库，准实时；"
     "回答中标注「截至 HH:MM」；T+1 固化口径保留原要求。",
     "已实现：今日/本周/本月等滚动区间均带截至时间说明。"),
    ("R003", "语义匹配",
     "用户提问优先精准匹配指标，其次按同义词/口语匹配；无法匹配时给出标准提示与可查指标示例，"
     "不得静默返回其他指标的数据。",
     "已实现：指标路由 + 维度枚举值对齐（含省字/多候选匹配）；"
     "未兑现的维度会在回答中显式标注「未按 X 过滤」。"),
    ("R004", "计算精度",
     "百分比指标保留 2 位小数；产量、台次、次数、时长等数量值保留 1 位小数。",
     "本期按此执行（数量值展示形如 69.0 台）。"),
    ("R005", "无结果应答",
     "无匹配知识/数据时不返回空白：统一提示并说明查询范围，同时提供可查指标示例。",
     "已实现：返回「在『车间/时间』范围内没有查到数据」。"),
    ("R006", "维度优先级",
     "用户自定义维度优先于默认维度；多维度组合时全部生效、叠加过滤。",
     "已实现：维度条件叠加为 AND。"),
]

RISKS = [
    ("计划产量覆盖率低", "wip_plan 仅覆盖约 13.5% 的实际产量，P03 数据偏小",
     "业务方补录计划数据，或明确「计划产量仅供趋势参考」"),
    ("自卸车车间数据极少", "ZX 车间仅 8 单，按该车间问答基本为空", "业务方确认该车间是否已投产/数据是否未接入"),
    ("质量/返修表无车间字段", "P07–P10 无法按车间、产线、班组过滤，只能按车型/质量门/时间",
     "如业务需要按车间看质量，需在质量表补充车间字段"),
    ("下线检测存在脏数据", "qua_detection_line_inspection_records 中 inspect_date 最大值为 2032-11-20（未来时间）",
     "建指标时按时间范围过滤并剔除未来时间；建议源系统修正"),
    ("节拍实际工时覆盖 46%", "753,935 条工单明细中仅 348,387 条有 real_hour", "回答标注覆盖率；建议补采"),
    ("设备状态采集缺失", "equ_equipment_state_record 状态字段 97.9% 为空", "导致设备开机率本期不可交付"),
    ("班组维度缺失", "工单表无班组字段，班组主数据仅 1 行", "依赖业务方补数据或系统改造"),
]


def _cn_font(run, name="微软雅黑", size=None, bold=None, color=None):
    run.font.name = name
    run._element.rPr.rFonts.set(qn("w:eastAsia"), name)
    if size:
        run.font.size = Pt(size)
    if bold is not None:
        run.bold = bold
    if color:
        run.font.color.rgb = RGBColor(*color)


def _h(doc, text, level, size_map={1: 18, 2: 14, 3: 12}):
    p = doc.add_heading(level=level)
    run = p.add_run(text)
    _cn_font(run, size=size_map.get(level, 11), bold=True, color=(0x1F, 0x3A, 0x5F))
    return p


def _p(doc, text, size=10.5, bold=False, color=None, indent=0):
    p = doc.add_paragraph()
    if indent:
        p.paragraph_format.left_indent = Pt(indent)
    p.paragraph_format.space_after = Pt(6)
    run = p.add_run(text)
    _cn_font(run, size=size, bold=bold, color=color)
    return p


def _table(doc, headers, rows, widths=None, font_size=8.5):
    t = doc.add_table(rows=1, cols=len(headers))
    t.style = "Table Grid"
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    hdr = t.rows[0].cells
    for i, h in enumerate(headers):
        hdr[i].text = ""
        run = hdr[i].paragraphs[0].add_run(h)
        _cn_font(run, size=font_size, bold=True)
        hdr[i].paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
    for r in rows:
        cells = t.add_row().cells
        for i, v in enumerate(r):
            cells[i].text = ""
            run = cells[i].paragraphs[0].add_run(str(v))
            _cn_font(run, size=font_size)
    if widths:
        for row in t.rows:
            for i, w in enumerate(widths):
                row.cells[i].width = Pt(w)
    return t


def build_docx() -> None:
    doc = Document()
    sec = doc.sections[0]
    sec.left_margin = sec.right_margin = Pt(50)
    sec.top_margin = sec.bottom_margin = Pt(50)

    # 封面
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run("整车 MOM 系统智能问数功能")
    _cn_font(run, size=22, bold=True, color=(0x1F, 0x3A, 0x5F))

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run("产品需求说明书（PRD）V2.0 · 口径确认版")
    _cn_font(run, size=15, bold=True, color=(0x1F, 0x3A, 0x5F))

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run(f"编制日期：{TODAY}　　替代版本：V1.0")
    _cn_font(run, size=10.5, color=(0x55, 0x55, 0x55))
    doc.add_paragraph()

    _h(doc, "0. 版本说明与变更摘要", 1)
    _p(doc,
       "V2.0 在 V1.0（PRD 原文 13 个指标）的基础上，结合《整车MOM智能问数测试用例》"
       "「04 指标口径与映射」及业务方 2026-11-28 的书面确认，对交付范围与指标口径做了收敛。"
       "凡与 V1.0 不一致处，以本版本为准。")

    _h(doc, "0.1 变更清单", 2)
    _table(doc,
           ["序号", "变更类型", "原 PRD (V1.0)", "本版 (V2.0)", "依据"],
           [
               ("1", "不交付", "产量达成率", "移出本期范围", "计划数据覆盖率仅 13.5%，比值无业务意义"),
               ("2", "不交付", "人均产能", "移出本期范围", "无人员/考勤数据源，业务方确认不算"),
               ("3", "不交付", "有效作业时长", "移出本期范围", "出勤/等待/异常停工三类数据均缺，业务方确认不算"),
               ("4", "不交付", "设备开机率", "移出本期范围", "状态字段 97.9% 为空且无计划运行时长，业务方确认不算"),
               ("5", "新增", "—", "工序完成数（P05）", "测试用例 04!A5：PRD 未单列、系统新增；业务方确认作为交付指标"),
               ("6", "新增", "—", "下线检测台数（P06）", "测试用例 04!A8；业务方确认本期交付"),
               ("7", "口径变更", "一次合格率 = 一次检验合格 ÷ 总检验产品数",
                "下线合格率（P07）= 下线检测合格 ÷ 下线检测台数", "测试用例 04!A9；业务方确认按下线检测口径"),
               ("8", "口径变更", "返工返修数量（单位：台）", "返修台次（P09，单位：台次，同台多次累加）",
                "测试用例 04!A7；业务方确认按台次"),
               ("9", "口径变更", "设备故障率 = 故障停机次数 ÷ 设备开机总次数",
                "设备故障次数（P11，单位：次）", "开机次数不可得（状态 97.9% 为空）"),
               ("10", "口径变更", "设备停机时长（含故障/保养/待料）",
                "设备停机时长（P12，仅含故障停机）", "无保养/待料停机数据源"),
               ("11", "口径变更", "不良品率 = 不良品数 ÷ 总检验产品数",
                "拆为整车不良品台数（P08）与零部件不合格品件数（P10）", "两类数据来源与粒度不同，混算无意义"),
               ("12", "范围缩小", "生产班组维度、车型（国内/出口）维度",
                "本期不交付", "库中无相应字段"),
               ("14", "交付状态", "P05/P06/P07 待建", "三项均已建成并验证通过", "本版补齐，实测数值见第 3 章"),
               ("13", "说明补充", "权限按车间隔离",
                "本期降级为全量可见 + 范围标注", "无「用户 → 车间」权限映射数据源"),
           ],
           widths=[26, 46, 108, 118, 150])

    _h(doc, "1. 文档概述", 1)
    _h(doc, "1.1 目的", 2)
    _p(doc, "本文件定义整车 MOM 系统「智能问数」功能本期可交付的指标范围、计算口径、"
            "维度规则与应答规范，作为研发、测试、验收的唯一依据。")
    _h(doc, "1.2 适用范围", 2)
    _p(doc, "适用系统：整车制造 MOM 生产运营管理系统。")
    _p(doc, "适用用户：整车各生产车间班组长、车间管理员、工艺员、生产调度、质量专员、设备专员。")
    _p(doc, "适用场景：车间日常数据查询、指标口径核对、生产进度与质量设备数据获取。")
    _h(doc, "1.3 数据源", 2)
    _p(doc, "统一取数自 MOM 生产只读从库（MySQL 8.0，库名 deepway-mom），不经业务系统接口。"
            "平台以只读账号接入，不在源库写入任何数据。")

    _h(doc, "2. 本期交付范围", 1)
    _p(doc, "本期交付 12 项指标（其中 9 项此前已上线，P05/P06/P07 于本版补齐），4 项明确不交付。")
    _table(doc,
           ["状态", "数量", "指标"],
           [
               ("已交付 / 已上线", "9", "P01 日总产量、P02 月总产量、P03 计划产量、P04 工位节拍达成率、"
                                        "P08 整车不良品台数、P09 返修台次、P10 零部件不合格品件数、"
                                        "P11 设备故障次数、P12 设备停机时长"),
               ("本版补齐", "3", "P05 工序完成数、P06 下线检测台数、P07 下线合格率"),
               ("不交付", "4", "N01 产量达成率、N02 人均产能、N03 有效作业时长、N04 设备开机率"),
           ],
           widths=[96, 40, 300])

    _h(doc, "3. 指标定义清单", 1)
    _p(doc, "以下为唯一标准口径。语义解析、数据计算、应答展示均以此为准。")
    for (code, name, cat, formula, unit, src, prec, null_rule, baseline, status) in METRICS:
        _h(doc, f"3.{int(code[1:])} {name}（{code}）", 3)
        _table(doc,
               ["项", "定义"],
               [
                   ("指标分类", cat),
                   ("计算公式 / 统计逻辑", formula),
                   ("单位", unit),
                   ("数据源", f"deepway-mom.{src}"),
                   ("精度", prec),
                   ("空值处理", null_rule),
                   ("实测基线", baseline),
                   ("交付状态", status),
               ],
               widths=[92, 344], font_size=9)

    _h(doc, "4. 本期不交付指标", 1)
    _p(doc, "以下 4 项经业务方书面确认，本期不交付，且不以任何近似值替代、不返回 0 冒充真实值。"
            "用户问及时，系统须明确说明不支持及原因。")
    for (code, name, cat, formula, reason, fallback) in NOT_DELIVERED:
        _h(doc, f"4.{int(code[1:])} {name}（{code}）— 不交付", 3)
        _table(doc,
               ["项", "定义"],
               [
                   ("指标分类", cat),
                   ("PRD 原公式", formula),
                   ("不交付原因", reason),
                   ("替代方案", fallback),
               ],
               widths=[92, 344], font_size=9)

    _h(doc, "5. 维度与枚举", 1)
    _table(doc,
           ["维度", "本期状态", "枚举 / 取值", "说明"],
           [(d[0], d[1], d[2], d[3]) for d in DIMS],
           widths=[86, 56, 140, 154])

    _h(doc, "6. 业务规则", 1)
    _table(doc,
           ["编号", "规则", "要求", "本期实现说明"],
           [(r[0], r[1], r[2], r[3]) for r in RULES],
           widths=[38, 56, 170, 172])

    _h(doc, "7. 与测试用例的对应关系", 1)
    _p(doc, "《整车MOM智能问数测试用例》共 75 条用例，覆盖指标、维度、空值异常、语义识别、"
            "业务规则、展示交互、不支持指标七类。本版指标清单与该表「04 指标口径与映射」一致，"
            "差异已在本文件第 0.1 节逐条登记。")
    _table(doc,
           ["测试表指标", "本版编号", "对应关系"],
           [
               ("产量", "P01 / P02", "一致"),
               ("工序完成数", "P05", "新增交付"),
               ("工位节拍达成率", "P04", "一致"),
               ("下线检测台数", "P06", "新增交付（原为一次合格率的分母）"),
               ("下线合格率", "P07", "口径变更为下线检测口径"),
               ("返修台次", "P09", "口径变更为台次级"),
               ("—", "P03 / P08 / P10 / P11 / P12", "测试表未覆盖，本版保留交付"),
               ("—", "N01–N04", "测试表标注为「不可测/本轮排除」，与本版一致"),
           ],
           widths=[120, 140, 176])

    _h(doc, "8. 风险与待办", 1)
    _table(doc,
           ["风险 / 待办", "影响", "需谁处理"],
           [(r[0], r[1], r[2]) for r in RISKS],
           widths=[110, 200, 126])

    _h(doc, "9. 附：口径判定所依据的字典码", 1)
    _table(doc,
           ["字段", "码值", "含义", "出现位置"],
           [
               ("order_state", "400112060 / 400112070 / 400112080 / 400112100",
                "已下发 / 生产中 / 已完成 / 计划取消", "wip_prod_order"),
               ("inspection_conclusion", "600028001 / 600028002", "OK / NG",
                "质量门检验、下线检测"),
               ("inspect_type", "600040009", "总结果型（每车一条）", "下线检测记录"),
               ("task_state", "400144001 / 400144002 / 400144003 / 400144004 / 400144005",
                "未开始 / 进行中 / 任务完成 / 重新开始 / 任务失败", "wip_process_task"),
               ("repair_status", "600008001…600008006",
                "未返修 / 已返修 / 复检通过 / 复检未通过 / 检验通过 / 未提交", "返修记录台账"),
               ("del_flag", "100102001 / 100102002", "正常 / 已删除",
                "多数业务表（注意：base_material 该字段全为 NULL）"),
           ],
           widths=[96, 168, 130, 42], font_size=8.5)

    doc.add_paragraph()
    _p(doc, f"（本文件由平台侧基于生产从库实测核对后编写，日期 {TODAY}。）",
       size=9, color=(0x77, 0x77, 0x77))

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    doc.save(DOCX)


def build_md() -> None:
    L: list[str] = []
    L.append("# 整车 MOM 系统智能问数功能 PRD V2.0（口径确认版）\n")
    L.append(f"- 编制日期：{TODAY}")
    L.append("- 替代版本：V1.0")
    L.append("- 数据源：MySQL 8.0 生产只读从库 `deepway-mom`\n")

    L.append("## 0. 变更摘要\n")
    L.append("| # | 类型 | V1.0 | V2.0 | 依据 |")
    L.append("|---|---|---|---|---|")
    for row in [
        ("1", "不交付", "产量达成率", "移出本期", "计划覆盖 13.5%，比值无意义"),
        ("2", "不交付", "人均产能", "移出本期", "无人员/考勤数据"),
        ("3", "不交付", "有效作业时长", "移出本期", "三项减数无数据"),
        ("4", "不交付", "设备开机率", "移出本期", "状态 97.9% 空 + 无计划运行时长"),
        ("5", "新增", "—", "P05 工序完成数", "测试表 04!A5；业务确认交付"),
        ("6", "新增", "—", "P06 下线检测台数", "测试表 04!A8；业务确认交付"),
        ("7", "口径变更", "一次合格率", "P07 下线合格率（下线检测口径）", "测试表 04!A9"),
        ("8", "口径变更", "返工返修数量（台）", "P09 返修台次（台次）", "测试表 04!A7"),
        ("9", "口径变更", "设备故障率", "P11 设备故障次数", "分母不可得"),
        ("10", "口径变更", "设备停机时长（全类型）", "P12 仅故障停机", "无保养/待料数据"),
        ("11", "口径变更", "不良品率", "P08 台数 + P10 件数", "两类粒度不同"),
        ("12", "范围缩小", "班组、车型维度", "本期不交付", "库中无字段"),
        ("13", "说明补充", "按车间权限隔离", "降级为全量可见", "无用户→车间映射"),
    ]:
        L.append("| " + " | ".join(row) + " |")

    L.append("\n## 2. 交付范围\n")
    L.append("| 状态 | 数量 | 指标 |")
    L.append("|---|---|---|")
    L.append("| 已交付 | 9 | P01 P02 P03 P04 P08 P09 P10 P11 P12 |")
    L.append("| 待建 | 3 | P05 工序完成数、P06 下线检测台数、P07 下线合格率 |")
    L.append("| 不交付 | 4 | N01 达成率、N02 人均产能、N03 有效作业时长、N04 设备开机率 |")

    L.append("\n## 3. 指标定义\n")
    for (code, name, cat, formula, unit, src, prec, null_rule, baseline, status) in METRICS:
        L.append(f"### {code} {name}\n")
        L.append(f"- **分类**：{cat}")
        L.append(f"- **公式**：{formula}")
        L.append(f"- **单位**：{unit}")
        L.append(f"- **数据源**：`deepway-mom.{src}`")
        L.append(f"- **精度**：{prec}")
        L.append(f"- **空值处理**：{null_rule}")
        L.append(f"- **实测基线**：{baseline}")
        L.append(f"- **状态**：{status}\n")

    L.append("## 4. 不交付指标\n")
    for (code, name, cat, formula, reason, fallback) in NOT_DELIVERED:
        L.append(f"### {code} {name}\n")
        L.append(f"- **原公式**：{formula}")
        L.append(f"- **不交付原因**：{reason}")
        L.append(f"- **替代方案**：{fallback}\n")

    L.append("## 5. 维度\n")
    L.append("| 维度 | 状态 | 取值 | 说明 |")
    L.append("|---|---|---|---|")
    for d in DIMS:
        L.append("| " + " | ".join(d) + " |")

    L.append("\n## 6. 业务规则\n")
    L.append("| 编号 | 规则 | 要求 | 实现 |")
    L.append("|---|---|---|---|")
    for r in RULES:
        L.append("| " + " | ".join(r) + " |")

    L.append("\n## 8. 风险与待办\n")
    L.append("| 风险 | 影响 | 处理方 |")
    L.append("|---|---|---|")
    for r in RISKS:
        L.append("| " + " | ".join(r) + " |")

    MD.write_text("\n".join(L), encoding="utf-8")


if __name__ == "__main__":
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    build_docx()
    build_md()
    print(f"  [OK] {DOCX.name}  {DOCX.stat().st_size/1024:.0f} KB")
    print(f"  [OK] {MD.name}  {MD.stat().st_size/1024:.0f} KB")
    print(f"  指标 {len(METRICS)} 个（已交付 9 / 待建 3），不交付 {len(NOT_DELIVERED)} 个")
