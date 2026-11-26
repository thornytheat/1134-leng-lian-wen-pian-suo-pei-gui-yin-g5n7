from datetime import date, datetime, timezone
from pathlib import Path
from .handoff_scans import service as custody
from .logger_gaps import service as logs
from .thermal_exposure import service as exposure
from .thermal_exposure.contracts import TemperatureContract
from .liability_model import service as liability
from .claim_triage import service as claims
from .carrier_dossier import service as dossier
from .carrier_dossier.review_cost import as_records, project_desk
from .conflict_review import service as conflict_service

DATA = Path(__file__).resolve().parents[2] / "sample_data"
CUTOFF = datetime(2026, 11, 6, 8, tzinfo=timezone.utc)
FOLD = date(2026, 10, 1)


def run(capacity=None):
    allowed = 14 if capacity is None else capacity
    thermal_contract = TemperatureContract()
    scans = custody.read(DATA / "handoff_export.csv", CUTOFF)
    tapes = logs.from_file(DATA / "transport_logger_readings.csv")
    # 常规运单仍按唯一交接重算；同版冲突运单在常规剂量表中不选边
    trips = exposure.evaluate(scans, tapes, thermal_contract)
    training = liability.read(DATA / "settled_claim_vectors.csv")
    fit = liability.fit(training, FOLD, CUTOFF.date())
    assessments = liability.score(fit, trips)

    # 同版冲突：枚举各成立方案，逐方案重算温偏剂量并用原责任模型预测
    conflict_reviews = conflict_service.review(
        scans, tapes, fit, thermal_contract
    )

    filing = claims.read(DATA / "claim_desk_register.csv")
    board = claims.fill_slots(
        filing, assessments, trips, allowed, conflict_reviews
    )

    conflict_shipments = tuple(
        item for item in scans.items if item.has_conflict
    )
    conflict_lines = dossier.build_conflict_lines(
        conflict_shipments,
        tuple(conflict_reviews.values()),
        tapes,
        thermal_contract,
    )
    packages = dossier.compile_dossier(
        trips,
        "中转理赔组",
        "2026-11/custody-8C",
        conflicts=conflict_lines,
    )
    joined = {line.waybill: line for line in packages.lines}
    conflict_joined = {line.waybill: line for line in packages.conflict_lines}
    records = []
    for item in board.orders:
        waybill = item.item.waybill
        if waybill in conflict_joined:
            review = conflict_reviews[waybill]
            records.append(
                {
                    "waybill": waybill,
                    "carrier": review.attributed_carrier,
                    "dose": round(review.conservative_degrees, 3),
                    "prob": (
                        None
                        if review.conservative_probability is None
                        else round(review.conservative_probability, 4)
                    ),
                    "status": item.status,
                    "reason": item.reason,
                    "seat": item.position,
                    "amount": item.item.cost_cents / 100,
                    "conflict_solutions": len(review.solutions),
                }
            )
            continue
        evidence = joined[waybill]
        records.append(
            {
                "waybill": waybill,
                "carrier": evidence.carrier,
                "dose": round(evidence.degrees, 3),
                "prob": None if item.score is None else round(item.score, 4),
                "status": item.status,
                "reason": item.reason,
                "seat": item.position,
                "amount": item.item.cost_cents / 100,
            }
        )
    return {
        "metrics": {
            "在途卷宗": len(packages.lines) + len(packages.conflict_lines),
            "待核证据": len(packages.lines)
            - packages.usable_trips
            + sum(1 for review in conflict_reviews.values() if review.needs_supplement),
            "同版冲突运单": len(packages.conflict_lines),
            "已用复核时段": board.used_slots,
            "累计度时": round(packages.total_degree_hours, 2),
        },
        "columns": {
            "waybill": "运单",
            "carrier": "主暴露段承运方",
            "dose": "剂量（度时）",
            "prob": "支持复核概率",
            "status": "处置状态",
            "reason": "复核依据",
            "seat": "排位",
            "amount": "申报（元）",
        },
        "rows": records,
        "series": [
            {"label": part.waybill, "value": round(part.degrees, 4)} for part in trips
        ],
        "stages": [
            custody.evidence(scans),
            logs.evidence(tapes),
            exposure.evidence(trips),
            liability.evidence(fit, assessments, training, FOLD, CUTOFF.date()),
            claims.evidence(board),
            {
                **dossier.evidence(packages, trips),
                "复核额度回放": as_records(
                    project_desk(
                        filing,
                        assessments,
                        trips,
                        [1, allowed, 100],
                        conflict_reviews,
                    )
                ),
            },
        ],
        "conflicts": conflict_service.evidence(conflict_reviews),
    }
