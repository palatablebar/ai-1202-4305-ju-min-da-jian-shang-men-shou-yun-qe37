from dataclasses import dataclass, field

from ..primitives import Problem, integer, key, record, words


@dataclass(frozen=True)
class LiveEvent:
    event: str
    target: str
    revision: int
    kind: str
    at: int
    values: dict

    @classmethod
    def parse(cls, report):
        kind = key(report.get('kind'), 'kind')
        if kind not in {'block', 'resume', 'access', 'reading', 'exposure', 'outcome', 'reservation'}:
            raise Problem('UNRECOGNIZED_EVENT', 'kind')
        values = record(report.get('data', {}), 'data')
        if kind == 'access':
            values = {'roles': list(words(values.get('roles'), 'roles', 4))}
            if set(values['roles']) - {'reader', 'reviewer', 'operator', 'all'}:
                raise Problem('UNKNOWN_AUDIENCE', 'roles')
        if kind in {'block', 'resume'} and values:
            raise Problem('UNEXPECTED_EVENT_DATA', 'data')
        if len(values) > 15:
            raise Problem('TOO_MANY_EVENT_FIELDS', 'data')
        return cls(key(report.get('event'), 'event'), key(report.get('target'), 'target'),
                   integer(report.get('revision'), 'revision', 1), kind,
                   integer(report.get('at'), 'at'), values)


@dataclass
class Signal:
    blocked: bool = False
    audience: tuple[str, ...] | None = None
    reading: dict = field(default_factory=dict)
    exposure: list = field(default_factory=list)
    outcome: list = field(default_factory=list)
    reservations: list = field(default_factory=list)


@dataclass(frozen=True)
class LiveView:
    edition: int
    sequence: int
    states: dict[str, Signal]
