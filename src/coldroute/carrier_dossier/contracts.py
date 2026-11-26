from dataclasses import dataclass, field
from enum import StrEnum


class EvidenceFlag(StrEnum):
    SHARE = "单段占主导"
    MIXED = "多段暴露"
    BLIND = "覆盖不足"
    CLEAN = "无可确认剂量"
    CONFLICT = "同版冲突逐笔对账"


@dataclass(frozen=True)
class AuditLine:
    waybill: str
    carrier: str | None
    flag: EvidenceFlag
    degrees: float
    coverage: float
    trace_id: str


@dataclass(frozen=True)
class SolutionReconciliation:
    """同一同版冲突运单单个成立方案的逐笔剂量对账。"""

    solution_index: int
    carrier_choice: tuple[tuple[int, str], ...]
    leg_doses: tuple[tuple[int, str, float, float], ...]
    degrees: float
    observed: float
    carrier: str | None
    balanced: bool
    trace_id: str


@dataclass(frozen=True)
class ConflictAuditLine:
    waybill: str
    carrier: str | None
    flag: EvidenceFlag
    degrees: float
    coverage: float
    trace_id: str
    reconciliations: tuple[SolutionReconciliation, ...] = field(default_factory=tuple)
    attribution_blank: bool = False


@dataclass(frozen=True)
class Dossier:
    lines: tuple[AuditLine, ...]
    operator: str
    total_degree_hours: float
    usable_trips: int
    conflict_lines: tuple[ConflictAuditLine, ...] = field(default_factory=tuple)

    def __post_init__(self):
        if (
            not self.operator
            or self.total_degree_hours < 0
            or not 0 <= self.usable_trips <= len(self.lines)
        ):
            raise ValueError("复核证据有空值或错账")
