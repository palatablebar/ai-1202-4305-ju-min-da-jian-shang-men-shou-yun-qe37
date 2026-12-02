from dataclasses import asdict, dataclass
from typing import Any

from ..primitives import Problem, integer, key, record, text, vector, words


@dataclass(frozen=True)
class Listing:
    key: str
    revision: int
    label: str
    body: str
    market: str
    group: str
    opens: int
    closes: int
    audience: tuple[str, ...]
    tags: tuple[str, ...]
    fields: dict[str, Any]
    withdraw: bool = False

    def envelope(self):
        row = asdict(self)
        row['audience'] = list(self.audience)
        row['tags'] = list(self.tags)
        return row

    @classmethod
    def read(cls, raw, market):
        payload = record(raw, 'row')
        row_key = key(payload.get('key'), 'key')
        revision = integer(payload.get('revision'), 'revision', 1)
        if payload.get('withdraw') is True:
            if set(payload) - {'key', 'revision', 'withdraw'}:
                raise Problem('WITHDRAW_MUST_BE_BARE')
            return cls(row_key, revision, '', '', market, '', 0, 0, (), (), {}, True)
        if type(payload.get('withdraw', False)) is not bool:
            raise Problem('BOOLEAN_REQUIRED', 'withdraw')
        start = integer(payload.get('opens'), 'opens')
        end = integer(payload.get('closes'), 'closes', 1)
        if start >= end:
            raise Problem('EMPTY_INTERVAL', 'closes')
        area = key(payload.get('market'), 'market')
        if area != market:
            raise Problem('FOREIGN_MARKET', 'market')
        audience = words(payload.get('audience', ['reader', 'reviewer']), 'audience', 4)
        if not audience or set(audience) - {'reader', 'reviewer', 'operator', 'all'}:
            raise Problem('UNKNOWN_AUDIENCE', 'audience')
        attributes = record(payload.get('fields'), 'fields')
        if len(attributes) > 30:
            raise Problem('TOO_MANY_FIELDS', 'fields')
        return cls(row_key, revision, text(payload.get('label'), 'label', 100),
                   text(payload.get('body'), 'body', 1600), area,
                   key(payload.get('group'), 'group'), start, end, audience,
                   words(payload.get('tags', []), 'tags', 18), attributes)


@dataclass(frozen=True)
class ImportRequest:
    batch: str
    rows: tuple

    @classmethod
    def read(cls, raw):
        return cls(key(raw.get('batch'), 'batch'), tuple(vector(raw.get('rows'), 'rows', 400)))
