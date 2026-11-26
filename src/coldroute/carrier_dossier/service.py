from .engine import apportioned, compile_dossier, compile_conflict_dossier
from ..thermal_exposure.contracts import TemperatureContract


def evidence(dossier, trips):
    records = [
        {
            "运单": line.waybill,
            "主要承运商": line.carrier,
            "归因状态": line.flag,
            "覆盖率": round(line.coverage, 4),
            "剂量": round(line.degrees, 4),
            "凭证指纹": line.trace_id,
        }
        for line in dossier.lines
    ]
    conflict_records = [
        {
            "运单": line.waybill,
            "主要承运商": line.carrier,
            "归因状态": line.flag,
            "归因留空": line.attribution_blank,
            "保守剂量": round(line.degrees, 4),
            "凭证指纹": line.trace_id,
            "方案对账": [
                {
                    "方案": item.solution_index,
                    "承运段选择": dict(item.carrier_choice),
                    "逐笔剂量": [
                        {
                            "承运段": leg,
                            "承运商": carrier,
                            "剂量": round(degrees, 4),
                            "可信小时": round(hours, 4),
                        }
                        for leg, carrier, degrees, hours in item.leg_doses
                    ],
                    "合计剂量": round(item.degrees, 4),
                    "覆盖率": round(item.observed, 4),
                    "主暴露承运方": item.carrier,
                    "守恒": item.balanced,
                    "指纹": item.trace_id,
                }
                for item in line.reconciliations
            ],
        }
        for line in dossier.conflict_lines
    ]
    return {
        "title": "证据送审",
        "summary": (
            f"可核查 {dossier.usable_trips} 票，同版冲突 {len(dossier.conflict_lines)} 票，"
            f"累计 {dossier.total_degree_hours:.3f} 度时"
        ),
        "records": records,
        "同版冲突对账": conflict_records,
        "承运商剂量": apportioned(trips),
        "整理方": dossier.operator,
    }


def build_conflict_lines(shipments, reviews, tapes, contract=TemperatureContract()):
    return compile_conflict_dossier(
        shipments,
        reviews,
        tapes,
        contract,
        "中转理赔组",
        "2026-11/custody-8C",
    )
