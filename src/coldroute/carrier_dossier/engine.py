from collections import defaultdict
from hashlib import sha256
from math import fsum, isclose
from .contracts import (
    AuditLine,
    ConflictAuditLine,
    Dossier,
    EvidenceFlag,
    SolutionReconciliation,
)
from ..thermal_exposure.service import probable_custody
from ..thermal_exposure.engine import temperature_dossier


def trace_dose(trip, revision):
    summary = (
        revision,
        trip.waybill,
        trip.disputed,
        trip.observed,
        trip.degrees,
        tuple(
            (row.carrier, row.leg, row.degree_hours, row.observed_hours)
            for row in trip.doses
        ),
    )
    return sha256(repr(summary).encode()).hexdigest()[:14]


def audit_one(trip, revision):
    sum_portions = fsum(row.degree_hours for row in trip.doses)
    if not isclose(trip.degrees, sum_portions, rel_tol=1e-10, abs_tol=1e-10):
        raise ValueError(f"运单 {trip.waybill} 温偏剂量不守恒")
    carrier = probable_custody(trip)
    if trip.disputed:
        flag = EvidenceFlag.BLIND
    elif carrier:
        flag = EvidenceFlag.SHARE
    elif trip.degrees:
        flag = EvidenceFlag.MIXED
    else:
        flag = EvidenceFlag.CLEAN
    return AuditLine(
        trip.waybill,
        carrier,
        flag,
        trip.degrees,
        trip.observed,
        trace_dose(trip, revision),
    )


def reconcile_solution(shipment, option, tape, contract, revision, index):
    """送审时对单个成立方案逐笔（逐承运段）对账剂量。"""
    trip = temperature_dossier(option, tape, contract)
    leg_doses = tuple(
        (part.leg, part.carrier, part.degree_hours, part.observed_hours)
        for part in trip.doses
    )
    balanced = isclose(
        trip.degrees,
        fsum(part.degree_hours for part in trip.doses),
        rel_tol=1e-10,
        abs_tol=1e-10,
    )
    if not balanced:
        raise ValueError(f"运单 {shipment.waybill} 方案剂量不守恒")
    return SolutionReconciliation(
        solution_index=index,
        carrier_choice=tuple(
            (scan.truck_leg, scan.carrier) for scan in option.scans
        ),
        leg_doses=leg_doses,
        degrees=trip.degrees,
        observed=trip.observed,
        carrier=None if trip.disputed else probable_custody(trip),
        balanced=balanced,
        trace_id=trace_dose(trip, revision),
    ), trip


def audit_conflict(shipment, review, tape, contract, revision):
    """同版冲突运单：各成立方案剂量逐笔对账，归因有分歧则留空。"""
    reconciliations = []
    trips = []
    for index, option in enumerate(shipment.solutions(), start=1):
        reconciliation, trip = reconcile_solution(
            shipment, option, tape, contract, f"{revision}#方案{index}", index
        )
        reconciliations.append(reconciliation)
        trips.append(trip)
    if not all(item.balanced for item in reconciliations):
        raise ValueError(f"运单 {shipment.waybill} 同版冲突方案对账未守恒")
    established = [
        item for item, trip in zip(reconciliations, trips, strict=True)
        if not trip.disputed
    ]
    degrees = min((item.degrees for item in established), default=0.0)
    coverage = min((item.observed for item in established), default=0.0)
    carrier = review.attributed_carrier
    line = ConflictAuditLine(
        shipment.waybill,
        carrier,
        EvidenceFlag.CONFLICT,
        degrees,
        coverage,
        sha256(
            repr(
                (
                    revision,
                    shipment.waybill,
                    tuple(item.trace_id for item in reconciliations),
                )
            ).encode()
        ).hexdigest()[:14],
        tuple(reconciliations),
        attribution_blank=review.carrier_disagrees or carrier is None,
    )
    return line


def compile_dossier(trips, operator, revision, conflicts=()):
    if not revision:
        raise ValueError("证据模板版本缺失")
    conflict_map = {item.waybill: item for item in conflicts}
    regular = [trip for trip in trips if trip.waybill not in conflict_map]
    if len({trip.waybill for trip in regular}) != len(regular):
        raise ValueError("不能对重复运单出具两份证据")
    lines = tuple(
        sorted(
            (audit_one(trip, revision) for trip in regular),
            key=lambda item: item.waybill,
        )
    )
    conflict_lines = tuple(
        sorted(conflict_map.values(), key=lambda item: item.waybill)
    )
    return Dossier(
        lines,
        operator,
        fsum(line.degrees for line in lines)
        + fsum(line.degrees for line in conflict_lines),
        sum(line.flag != EvidenceFlag.BLIND for line in lines),
        conflict_lines,
    )


def compile_conflict_dossier(shipments, reviews, tapes, contract, operator, revision):
    """基于交接原始运单与冲突裁决，生成同版冲突送审对账行。"""
    review_map = {item.waybill: item for item in reviews}
    lines = tuple(
        audit_conflict(
            shipment,
            review_map[shipment.waybill],
            tapes.get(shipment.waybill),
            contract,
            revision,
        )
        for shipment in shipments
        if shipment.has_conflict
    )
    return lines


def apportioned(trips):
    grouped = defaultdict(list)
    for trip in trips:
        if trip.disputed:
            grouped["覆盖不足"].append(trip.degrees)
            continue
        for row in trip.doses:
            grouped[row.carrier].append(row.degree_hours)
    return {
        carrier: round(fsum(degrees), 5) for carrier, degrees in sorted(grouped.items())
    }
