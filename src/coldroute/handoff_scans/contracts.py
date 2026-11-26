from dataclasses import dataclass, field, replace
from datetime import datetime


@dataclass(frozen=True, order=True)
class Scan:
    truck_leg: int
    loaded_at: datetime
    unloaded_at: datetime
    recorded_at: datetime
    carrier: str
    revision: int

    def __post_init__(self):
        timestamps = (self.loaded_at, self.unloaded_at, self.recorded_at)
        if any(t.tzinfo is None for t in timestamps):
            raise ValueError("交接扫描须附时区")
        if (
            self.unloaded_at <= self.loaded_at
            or not self.carrier
            or min(self.revision, self.truck_leg) < 1
        ):
            raise ValueError("交接扫描缺字段或时窗无效")
        if self.recorded_at < self.loaded_at:
            raise ValueError("扫描入库时间早于装载")


# 交接时窗重叠或断档只作解释，不参与成立判定与评分
WINDOW_NOTICES = frozenset(("承运时窗重叠", "接驳时间缺档"))


def window_notices_for(scans):
    """按完整承运链计算时窗重叠/断档解释（不参与成立与评分）。"""
    notices = []
    for first, second in zip(scans, scans[1:]):
        if first.unloaded_at > second.loaded_at:
            notices.append("承运时窗重叠")
        elif first.unloaded_at < second.loaded_at:
            notices.append("接驳时间缺档")
    return tuple(notices)


@dataclass(frozen=True)
class Shipment:
    waybill: str
    scans: tuple[Scan, ...]
    notices: tuple[str, ...]
    # 同版冲突的每个运段保留的候选扫描（不参与默认排序的歧义原始证据）
    conflict_alternatives: tuple[tuple[Scan, ...], ...] = field(default_factory=tuple)

    @property
    def valid(self):
        structural = tuple(notice for notice in self.notices if notice not in WINDOW_NOTICES)
        return bool(self.scans) and not structural

    @property
    def has_conflict(self):
        return bool(self.conflict_alternatives)

    @property
    def duration_hours(self):
        return sum(
            (s.unloaded_at - s.loaded_at).total_seconds() / 3600 for s in self.scans
        )

    def window_notices(self):
        return tuple(notice for notice in self.notices if notice in WINDOW_NOTICES)

    def conflict_legs(self):
        return tuple(
            sorted({candidate.truck_leg for candidate in group})
            for group in self.conflict_alternatives
        )

    def solutions(self):
        """枚举同版冲突的全部成立方案；无冲突时仅返回当前交接本身。"""
        if not self.conflict_alternatives:
            return (self,)
        chosen = {scan.truck_leg: scan for scan in self.scans}
        assembled = []

        def expand(index):
            if index == len(self.conflict_alternatives):
                scans = tuple(chosen[leg] for leg in sorted(chosen))
                assembled.append(
                    replace(
                        self,
                        scans=scans,
                        notices=window_notices_for(scans),
                        conflict_alternatives=(),
                    )
                )
                return
            for candidate in sorted(self.conflict_alternatives[index]):
                chosen[candidate.truck_leg] = candidate
                expand(index + 1)

        expand(0)
        return tuple(assembled)


@dataclass(frozen=True)
class Manifest:
    items: tuple[Shipment, ...]
    rejected_rows: int
    after_cutoff: int

    @property
    def invalid_shipments(self):
        return sum(not item.valid for item in self.items)
