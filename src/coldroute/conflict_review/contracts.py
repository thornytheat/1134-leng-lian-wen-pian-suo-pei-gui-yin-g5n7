from dataclasses import dataclass


# 高温偏档界值：剂量与责任模型概率两项均须在所有成立方案里达线
DOSE_THRESHOLD = 1.5
PROBABILITY_THRESHOLD = 0.65


@dataclass(frozen=True)
class SolutionVerdict:
    """单个同版冲突成立方案的重算结果。"""

    index: int
    carrier_choice: tuple[tuple[int, str], ...]
    degrees: float
    observed: float
    disputed: bool
    probability: float | None
    distance: float
    model_status: str
    dose_pass: bool
    probability_pass: bool

    @property
    def established(self):
        # 覆盖率不足等导致温偏证据不成立的方案不参与达线判断
        return not self.disputed

    @property
    def fully_passes(self):
        return (
            self.established
            and self.probability is not None
            and self.dose_pass
            and self.probability_pass
        )


@dataclass(frozen=True)
class ConflictReview:
    """一票同版冲突运单的全部成立方案汇总裁决。"""

    waybill: str
    conflict_legs: tuple[int, ...]
    solutions: tuple[SolutionVerdict, ...]
    window_notices: tuple[str, ...]
    carriers: tuple[str | None, ...]

    @property
    def established_solutions(self):
        return tuple(option for option in self.solutions if option.established)

    @property
    def has_established_solution(self):
        return bool(self.established_solutions)

    @property
    def any_probability_missing(self):
        return any(
            option.established and option.probability is None
            for option in self.solutions
        )

    @property
    def all_solutions_pass(self):
        if not self.established_solutions:
            return False
        return all(option.fully_passes for option in self.established_solutions)

    @property
    def needs_supplement(self):
        # 无成立方案、部分达线、或有方案给不出概率，一律转待补证
        return (
            not self.has_established_solution
            or self.any_probability_missing
            or not self.all_solutions_pass
        )

    @property
    def carrier_disagrees(self):
        named = {carrier for carrier in self.carriers if carrier}
        return len(named) > 1

    @property
    def attributed_carrier(self):
        # 对主暴露承运方有分歧时送审归因留空
        if not self.carriers or self.carrier_disagrees:
            return None
        named = {carrier for carrier in self.carriers if carrier}
        return next(iter(named)) if named else None

    @property
    def conservative_degrees(self):
        # 队列展示取最保守（最小）剂量，避免挑最有利扫描高估赔付把握
        if not self.established_solutions:
            return 0.0
        return min(option.degrees for option in self.established_solutions)

    @property
    def conservative_probability(self):
        available = [
            option.probability
            for option in self.established_solutions
            if option.probability is not None
        ]
        return min(available) if available else None
