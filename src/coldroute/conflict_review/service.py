from .contracts import DOSE_THRESHOLD, PROBABILITY_THRESHOLD
from .engine import evaluate_manifest


def review(manifest, tapes, model, contract):
    return {review.waybill: review for review in evaluate_manifest(
        manifest, tapes, model, contract
    )}


def evidence(reviews):
    records = []
    for item in reviews.values():
        for option in item.solutions:
            records.append(
                {
                    "运单": item.waybill,
                    "方案": option.index,
                    "冲突段选择": dict(option.carrier_choice),
                    "剂量（度时）": round(option.degrees, 4),
                    "覆盖率": round(option.observed, 4),
                    "证据成立": option.established,
                    "赔付概率": (
                        None if option.probability is None
                        else round(option.probability, 4)
                    ),
                    "模型状态": option.model_status,
                    "剂量达线": option.dose_pass,
                    "概率达线": option.probability_pass,
                    "送审承运方": item.attributed_carrier,
                }
            )
    return {
        "title": "同版冲突复核",
        "summary": (
            f"{len(reviews)} 票同版冲突，剂量线 {DOSE_THRESHOLD} 度时、"
            f"概率线 {PROBABILITY_THRESHOLD}"
        ),
        "records": records,
        "转待补证": sorted(item.waybill for item in reviews.values() if item.needs_supplement),
        "进高温偏档": sorted(
            item.waybill for item in reviews.values() if not item.needs_supplement
        ),
        "归因留空": sorted(
            item.waybill
            for item in reviews.values()
            if item.has_established_solution and item.attributed_carrier is None
        ),
    }
