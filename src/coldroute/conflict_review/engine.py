from .contracts import (
    DOSE_THRESHOLD,
    PROBABILITY_THRESHOLD,
    ConflictReview,
    SolutionVerdict,
)
from ..thermal_exposure.engine import probable_custody, temperature_dossier
from ..liability_model.engine import predict


def evaluate_shipment(shipment, tape, model, contract):
    """对同版冲突运单的每个成立方案重算温偏剂量并用原责任模型预测。"""
    if not shipment.has_conflict:
        raise ValueError("仅对同版冲突运单进行方案枚举")
    verdicts = []
    carriers = []
    for index, option in enumerate(shipment.solutions(), start=1):
        trip = temperature_dossier(option, tape, contract)
        prediction = predict(model, trip.features, disputed=trip.disputed)
        carrier = None if trip.disputed else probable_custody(trip)
        carriers.append(carrier)
        verdicts.append(
            SolutionVerdict(
                index=index,
                carrier_choice=tuple(
                    (scan.truck_leg, scan.carrier) for scan in option.scans
                ),
                degrees=trip.degrees,
                observed=trip.observed,
                disputed=trip.disputed,
                probability=prediction.probability,
                distance=prediction.distance,
                model_status=prediction.status,
                dose_pass=trip.degrees > DOSE_THRESHOLD,
                probability_pass=(
                    prediction.probability is not None
                    and prediction.probability >= PROBABILITY_THRESHOLD
                ),
            )
        )
    return ConflictReview(
        waybill=shipment.waybill,
        conflict_legs=tuple(
            sorted({leg for group in shipment.conflict_legs() for leg in group})
        ),
        solutions=tuple(verdicts),
        window_notices=shipment.window_notices(),
        carriers=tuple(carriers),
    )


def evaluate_manifest(manifest, tapes, model, contract):
    return tuple(
        evaluate_shipment(item, tapes.get(item.waybill), model, contract)
        for item in manifest.items
        if item.has_conflict
    )
