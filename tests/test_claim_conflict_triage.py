from types import SimpleNamespace as Obj

from coldroute.claim_triage.contracts import Petition, Status
from coldroute.claim_triage.engine import fill_slots
from coldroute.conflict_review.contracts import ConflictReview, SolutionVerdict
from coldroute.conflict_review.contracts import (
    DOSE_THRESHOLD,
    PROBABILITY_THRESHOLD,
)


def verdict(passes, probability=0.9, established=True, index=1, carrier="乙"):
    return SolutionVerdict(
        index=index,
        carrier_choice=((2, carrier),),
        degrees=DOSE_THRESHOLD + 1,
        observed=1.0,
        disputed=not established,
        probability=None if probability is None else probability,
        distance=0.4,
        model_status="可供复核" if probability is not None else "历史分布外",
        dose_pass=passes,
        probability_pass=(
            probability is not None and probability >= PROBABILITY_THRESHOLD
        ),
    )


def conflict(waybill, verdicts, carriers):
    return ConflictReview(
        waybill=waybill,
        conflict_legs=(2,),
        solutions=tuple(verdicts),
        window_notices=(),
        carriers=tuple(carriers),
    )


def base_predictions(petitions):
    return {
        item.waybill: Obj(probability=0.9) for item in petitions
    }


def base_trips(petitions, degrees=2.0):
    return [
        Obj(waybill=item.waybill, disputed=False, degrees=degrees)
        for item in petitions
    ]


def test_conflict_needs_supplement_routes_to_manual_evidence_tier():
    petitions = [Petition("A", 10000, 15, 9)]
    review = conflict(
        "A",
        [verdict(True, 0.9), verdict(True, 0.5, index=2, carrier="丙")],
        ["乙", "丙"],
    )
    board = fill_slots(
        petitions,
        base_predictions(petitions),
        base_trips(petitions),
        5,
        {"A": review},
    )
    order = board.orders[0]
    assert order.reason == "同版冲突待补证" and order.priority == 3
    assert order.status == Status.ASSIGNED and order.position == 1


def test_conflict_all_pass_enters_high_tier_without_supplement():
    petitions = [Petition("A", 10000, 15, 9)]
    review = conflict(
        "A",
        [verdict(True, 0.9), verdict(True, 0.8, index=2, carrier="丙")],
        ["乙", "丙"],
    )
    board = fill_slots(
        petitions,
        base_predictions(petitions),
        base_trips(petitions),
        5,
        {"A": review},
    )
    order = board.orders[0]
    assert order.priority == 2 and order.reason == "同版冲突各方案均达高温偏线"


def test_abstaining_solution_forces_supplement_even_if_other_passes():
    petitions = [Petition("A", 10000, 15, 9)]
    review = conflict(
        "A",
        [verdict(True, 0.9), verdict(True, None, index=2, carrier="丙")],
        ["乙", "丙"],
    )
    board = fill_slots(
        petitions,
        base_predictions(petitions),
        base_trips(petitions),
        5,
        {"A": review},
    )
    assert board.orders[0].reason == "同版冲突待补证"


def test_expiring_conflict_keeps_deadline_precedence_over_other_conflicts():
    # 临期顺位照旧：expiration 更短的冲突运单先派位，与冲突档位无关
    urgent = Petition("U", 10000, 15, 1)
    later = Petition("L", 9000, 15, 8)
    petitions = [later, urgent]
    reviews = {
        "U": conflict("U", [verdict(True, 0.9)], ["乙"]),
        "L": conflict("L", [verdict(True, 0.9)], ["乙"]),
    }
    board = fill_slots(
        petitions,
        base_predictions(petitions),
        base_trips(petitions),
        2,
        reviews,
    )
    assert [order.item.waybill for order in board.orders if order.position] == [
        "U",
        "L",
    ]
    assert board.orders[0].reason == "申诉即将失效"
