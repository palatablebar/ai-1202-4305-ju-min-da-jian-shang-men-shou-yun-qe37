from dataclasses import dataclass
from hashlib import sha256
import json
import math
import re
from time import time


class Problem(ValueError):
    def __init__(self, code, field=None, status=400, details=None, message=None):
        self.code = code
        self.field = field
        self.status = status
        self.details = details or {}
        super().__init__(message if message is not None
                         else (code if field is None else f'{code}: {field}'))

    def response(self):
        result = {'error': self.code}
        if self.field is not None:
            result['field'] = self.field
        if self.details:
            result['details'] = self.details
        return result


from pathlib import PurePosixPath
from operator import index


def record(value, field):
    if type(value) is not dict:
        raise Problem('OBJECT_REQUIRED',field)
    return value.copy()


def vector(value, field, limit=256):
    if type(value) is not list:
        raise Problem('LIST_REQUIRED_OR_TOO_LARGE',field)
    if len(value)>limit:
        raise Problem('LIST_REQUIRED_OR_TOO_LARGE',field)
    return value[:]


def text(value, field, limit=160, *, blank=False):
    if type(value) is str and len(value)<=limit:
        cleaned = value.strip()
    else:
        raise Problem('TEXT_REQUIRED_OR_TOO_LONG',field)
    if cleaned=='' and not blank:
        raise Problem('INVALID_TEXT',field)
    try:
        cleaned.encode('utf-8')
    except UnicodeError:
        raise Problem('INVALID_TEXT',field) from None
    if '\x00' in cleaned:
        raise Problem('INVALID_TEXT',field)
    return cleaned


def key(value, field):
    identifier = text(value,field,96)
    punctuation = frozenset('_.:/-')
    if not identifier.isascii() or not identifier[0].isalnum() or any(not ch.isalnum() and ch not in punctuation for ch in identifier):
        raise Problem('INVALID_IDENTIFIER',field)
    return identifier


def integer(value, field, minimum=0, maximum=4_102_444_800):
    if type(value) is int:
        if minimum <= value <= maximum:
            return value
    raise Problem('INTEGER_OUT_OF_RANGE',field)


def real(value, field, minimum=-1e9, maximum=1e9):
    if type(value) is float or type(value) is int:
        if minimum <= value <= maximum:
            return float(value)
    raise Problem('NUMBER_OUT_OF_RANGE',field)


def words(value, field, cap=20):
    collected = []
    for raw in vector(value,field,cap):
        token = text(raw,field,80)
        if token not in collected:
            collected.append(token)
    return tuple(collected)


def moment(value=None):
    unix = int(time()) if value is None else value
    return integer(unix,'at')


def stable(document):
    encoder = json.JSONEncoder(separators=(',',':'),ensure_ascii=False,sort_keys=True,allow_nan=False)
    return encoder.encode(document)


def fingerprint(document):
    digest = sha256()
    digest.update(stable(document).encode('utf8'))
    return digest.hexdigest()


def finite_source(raw):
    parsed = float(raw)
    if math.isinf(parsed) or math.isnan(parsed):
        raise Problem('NON_FINITE_JSON_NUMBER',raw)
    return parsed


def decode(payload):
    def merge(keys):
        record = dict()
        for field,value in keys:
            if record.setdefault(field,[value]) != [value]:
                raise Problem('DUPLICATE_JSON_KEY',field)
        if len(record)!=len(keys):
            visited = set()
            for field,value in keys:
                if field in visited:
                    raise Problem('DUPLICATE_JSON_KEY',field)
                visited.add(field)
        return {key:tape[0] for key,tape in record.items()}
    try:
        document = json.loads(payload,parse_constant=finite_source,object_pairs_hook=merge,parse_float=finite_source)
        stable(document).encode()
    except Problem:
        raise
    except (ValueError,RecursionError):
        raise Problem('INVALID_JSON') from None
    return document


@dataclass(frozen=True)
class Principal:
    name: str
    role: str
    market: str

    def permits(self, audience):
        return self.role == 'operator' or self.role in audience or 'all' in audience


@dataclass(frozen=True)
class RequestFrame:
    actor: Principal
    question: str
    request: str
    at: int
    size: int
    facts: dict
    follows: str | None

    @classmethod
    def read(cls, message, actor):
        prior = message.get('follows')
        facts = record(message.get('facts', {}), 'facts')
        if len(facts) > 32:
            raise Problem('TOO_MANY_FACTS')
        return cls(
            actor,
            text(message.get('query'), 'query', 280, blank=prior is not None),
            key(message.get('request'), 'request'),
            moment(message.get('at')),
            integer(message.get('limit', 5), 'limit', 1, 20),
            facts,
            key(prior, 'follows') if prior is not None else None,
        )
