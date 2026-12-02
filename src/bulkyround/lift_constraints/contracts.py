from dataclasses import dataclass, field
from typing import Mapping

from ..primitives import Problem, integer, real, text, words


@dataclass(frozen=True)
class Decision:
    hit: object
    eligible: bool
    reason: str
    value: float = 0.0
    details: Mapping = field(default_factory=dict)

    def alternatives(self):
        return self.hit.row['key'], self.reason


def allow(hit, reason, value, **evidence):
    return Decision(hit, True, reason, value, evidence)


def refuse(hit, reason, **evidence):
    return Decision(hit, False, reason, 0.0, evidence)


@dataclass(frozen=True)
class StairRequest:
    floor: int
    has_lift: bool
    weight_kg: float
    volume_l: int
    distance_km: float
    kerb_ok: bool

    @classmethod
    def read(cls, values):
        supported = {'distance_km', 'floor', 'has_lift', 'kerb_ok', 'locale', 'volume_l', 'weight_kg'}
        unknown = sorted(values.keys() - supported)
        if unknown:
            raise Problem('UNKNOWN_QUERY_FACT', unknown[0])
        has_lift = values.get('has_lift')
        if type(has_lift) is not bool:
            raise Problem('QUERY_BOOLEAN_REQUIRED', 'has_lift')
        kerb_ok = values.get('kerb_ok')
        if type(kerb_ok) is not bool:
            raise Problem('QUERY_BOOLEAN_REQUIRED', 'kerb_ok')
        parsed = cls(
            floor=integer(values.get('floor'), 'floor', 0, 120),
            has_lift=has_lift,
            weight_kg=real(values.get('weight_kg'), 'weight_kg', 1, 1000),
            volume_l=integer(values.get('volume_l'), 'volume_l', 1, 20000),
            distance_km=real(values.get('distance_km'), 'distance_km', 0.1, 100),
            kerb_ok=kerb_ok,
        )
        return parsed
