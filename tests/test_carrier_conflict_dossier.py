import pytest

from coldroute.carrier_dossier.engine import (
    audit_conflict,
    compile_conflict_dossier,
)
from coldroute.carrier_dossier.contracts import EvidenceFlag
from coldroute.handoff_scans.engine import collect, timestamp
from coldroute.logger_gaps.engine import assemble
from coldroute.thermal_exposure.contracts import TemperatureContract

NOW = timestamp("2026-11-05T20:00:00Z")
REVISION = "2026-11/custody-8C"


def conflicting_shipment(carriers=("乙", "丙")):
    rows = [
        {
            "waybill": "X",
            "leg": "1",
            "loaded": "2026-11-05T00:00:00Z",
            "unloaded": "2026-11-05T03:00:00Z",
            "recorded": "2026-11-05T03:00:00Z",
            "carrier": "甲",
            "revision": "1",
        }
    ]
    for carrier in carriers:
        rows.append(
            {
                "waybill": "X",
                "leg": "2",
                "loaded": "2026-11-05T03:00:00Z",
                "unloaded": "2026-11-05T06:00:00Z",
                "recorded": "2026-11-05T06:00:00Z",
                "carrier": carrier,
                "revision": "1",
            }
        )
    return collect(rows, NOW).items[0]


def hot_tape():
    return assemble(
        [
            {
                "at": f"2026-11-05T{hour:02d}:00:00Z",
                "logger": "R1",
                "temperature": value,
                "scale": "C",
            }
            for hour, value in enumerate([7, 10, 12, 11, 13, 10, 9])
        ]
    )


class StubModel:
    pass


def _predict_stub(model, vector, disputed=False, distance_limit=3.2):
    from coldroute.liability_model.contracts import Prediction

    return Prediction(0.9, 0.9, 0.4, "可供复核")


def test_each_solution_dose_is_reconciled_leg_by_leg(monkeypatch):
    import coldroute.conflict_review.engine as review_engine

    monkeypatch.setattr(review_engine, "predict", _predict_stub)
    shipment = conflicting_shipment()
    review = review_engine.evaluate_shipment(
        shipment, hot_tape(), StubModel(), TemperatureContract()
    )
    line = audit_conflict(
        shipment, review, hot_tape(), TemperatureContract(), REVISION
    )
    assert line.flag == EvidenceFlag.CONFLICT
    assert len(line.reconciliations) == 2
    for reconciliation in line.reconciliations:
        # 逐笔（逐承运段）剂量合计守恒
        assert reconciliation.balanced
        assert sum(item[2] for item in reconciliation.leg_doses) == pytest.approx(
            reconciliation.degrees
        )
        assert len(reconciliation.leg_doses) == 2
        assert reconciliation.trace_id


def test_attribution_is_blank_when_carriers_disagree(monkeypatch):
    import coldroute.conflict_review.engine as review_engine

    monkeypatch.setattr(review_engine, "predict", _predict_stub)
    shipment = conflicting_shipment()
    review = review_engine.evaluate_shipment(
        shipment, hot_tape(), StubModel(), TemperatureContract()
    )
    line = audit_conflict(
        shipment, review, hot_tape(), TemperatureContract(), REVISION
    )
    assert line.attribution_blank and line.carrier is None


def test_compile_conflict_dossier_is_order_independent(monkeypatch):
    import coldroute.conflict_review.engine as review_engine

    monkeypatch.setattr(review_engine, "predict", _predict_stub)
    shipment = conflicting_shipment()
    reviews = [
        review_engine.evaluate_shipment(
            shipment, hot_tape(), StubModel(), TemperatureContract()
        )
    ]
    first = compile_conflict_dossier(
        [shipment], reviews, {"X": hot_tape()}, TemperatureContract(), "组", "R1"
    )
    second = compile_conflict_dossier(
        [shipment], reviews, {"X": hot_tape()}, TemperatureContract(), "组", "R1"
    )
    assert first == second
