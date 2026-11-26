import pytest

from coldroute.conflict_review.contracts import (
    DOSE_THRESHOLD,
    PROBABILITY_THRESHOLD,
    ConflictReview,
    SolutionVerdict,
)
from coldroute.handoff_scans.engine import collect, timestamp
from coldroute.logger_gaps.engine import assemble
from coldroute.thermal_exposure.contracts import TemperatureContract

NOW = timestamp("2026-11-05T20:00:00Z")


def conflicting_rows(carriers=("乙", "丙")):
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
    return rows


def shipment(carriers=("乙", "丙")):
    return collect(conflicting_rows(carriers), NOW).items[0]


def tape(temperatures, gap=1.25):
    return assemble(
        [
            {
                "at": f"2026-11-05T{hour:02d}:00:00Z",
                "logger": "R1",
                "temperature": value,
                "scale": "C",
            }
            for hour, value in enumerate(temperatures)
        ],
        gap,
    )


class StubModel:
    """占位模型：概率由替换后的 predict 桩决定。"""


def build_verdict(
    established,
    dose_pass,
    probability,
    index=1,
    carrier="乙",
):
    return SolutionVerdict(
        index=index,
        carrier_choice=((2, carrier),),
        degrees=DOSE_THRESHOLD + 1 if dose_pass else 0.2,
        observed=1.0,
        disputed=not established,
        probability=probability,
        distance=0.5,
        model_status="可供复核" if probability is not None else "历史分布外",
        dose_pass=dose_pass,
        probability_pass=(
            probability is not None and probability >= PROBABILITY_THRESHOLD
        ),
    )


def review_with(verdicts, carriers=("乙", "丙")):
    return ConflictReview(
        waybill="X",
        conflict_legs=(2,),
        solutions=tuple(verdicts),
        window_notices=(),
        carriers=tuple(carriers[: len(verdicts)]),
    )


def test_each_equal_version_alternative_becomes_an_established_solution():
    item = shipment()
    assert item.has_conflict and "第 2 段同版冲突" in item.notices
    solutions = item.solutions()
    assert len(solutions) == 2
    assert {tuple(scan.carrier for scan in sol.scans) for sol in solutions} == {
        ("甲", "乙"),
        ("甲", "丙"),
    }
    assert all(sol.valid for sol in solutions)


def test_solution_order_is_independent_of_input_order():
    forward = shipment()
    reverse = collect(conflicting_rows()[::-1], NOW).items[0]
    key = lambda sol: tuple(scan.carrier for scan in sol.scans)
    assert [key(sol) for sol in forward.solutions()] == [
        key(sol) for sol in reverse.solutions()
    ]


def test_window_overlap_and_gap_are_explanations_not_scoring_inputs():
    rows = conflicting_rows()
    for row in rows[1:]:  # 同版冲突的两个第二段都改成与第一段重叠
        row["loaded"] = "2026-11-05T02:30:00Z"
    item = collect(rows, NOW).items[0]
    assert item.solutions()  # 仍可枚举成立方案
    for sol in item.solutions():
        assert "承运时窗重叠" in sol.notices
        assert sol.valid  # 重叠解释不否定方案成立


def test_high_tier_requires_both_thresholds_in_every_solution():
    strong = build_verdict(True, True, 0.9)
    weak_prob = build_verdict(True, True, 0.5, index=2)
    partial = review_with([strong, weak_prob])
    assert partial.all_solutions_pass is False
    assert partial.needs_supplement

    both_strong = review_with(
        [
            build_verdict(True, True, 0.9, index=1),
            build_verdict(True, True, 0.8, index=2, carrier="丙"),
        ]
    )
    assert both_strong.all_solutions_pass and not both_strong.needs_supplement


def test_no_established_solution_routes_to_supplement():
    blind = build_verdict(False, False, None)
    review = review_with([blind])
    assert not review.has_established_solution and review.needs_supplement


def test_any_solution_unable_to_give_probability_routes_to_supplement():
    ok = build_verdict(True, True, 0.9)
    abstain = build_verdict(True, True, None, index=2)
    review = review_with([ok, abstain])
    assert review.any_probability_missing and review.needs_supplement


def test_carrier_disagreement_blanks_attribution_but_keeps_high_tier():
    review = review_with(
        [
            build_verdict(True, True, 0.9, carrier="乙"),
            build_verdict(True, True, 0.8, index=2, carrier="丙"),
        ]
    )
    assert review.carrier_disagrees
    assert review.attributed_carrier is None
    assert review.all_solutions_pass


def test_conservative_aggregation_does_not_cherry_pick_best_scan():
    review = review_with(
        [
            build_verdict(True, True, 0.9, carrier="乙"),
            build_verdict(True, True, 0.66, index=2, carrier="丙"),
        ]
    )
    # 两个方案剂量相同（同窗口同磁带），保守概率取最小值
    assert review.conservative_probability == pytest.approx(0.66)


def test_engine_recalculates_dose_and_predicts_per_solution():
    from coldroute.conflict_review.engine import evaluate_shipment

    class StubPredict:
        def __call__(self, model, vector, disputed=False, distance_limit=3.2):
            from coldroute.liability_model.contracts import Prediction

            return Prediction(0.8, 0.8, 0.4, "可供复核")

    import coldroute.conflict_review.engine as engine

    original = engine.predict
    engine.predict = StubPredict()
    try:
        result = evaluate_shipment(
            shipment(),
            tape([7, 10, 12, 11, 13, 10, 9]),
            StubModel(),
            TemperatureContract(),
        )
    finally:
        engine.predict = original
    assert len(result.solutions) == 2
    assert all(option.established for option in result.solutions)
    assert all(option.degrees > DOSE_THRESHOLD for option in result.solutions)
    assert all(option.probability >= PROBABILITY_THRESHOLD for option in result.solutions)
    assert result.all_solutions_pass and not result.needs_supplement


def test_late_revision_does_not_change_cutoff_conflict_queue():
    rows = conflicting_rows()
    before = collect(rows, NOW)
    rows.append(
        {
            **rows[1],
            "carrier": "晚到定版",
            "revision": "2",
            "recorded": "2026-11-06T01:00:00Z",
        }
    )
    after = collect(rows, NOW)
    assert after.items == before.items
    assert after.after_cutoff == 1
    assert after.items[0].has_conflict
