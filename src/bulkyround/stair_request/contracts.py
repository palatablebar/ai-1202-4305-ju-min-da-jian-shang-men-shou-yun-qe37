from dataclasses import dataclass
import unicodedata


@dataclass(frozen=True)
class Span:
    start: int
    stop: int
    surface: str
    replacement: str
    priority: int


@dataclass(frozen=True)
class SearchTerms:
    edition: int
    stamp: str
    original: str
    changed: str
    positive: tuple[str, ...]
    excluded: tuple[str, ...]
    rewrites: tuple[Span, ...]
    carried: bool
    facts: dict


from itertools import chain


def compatible_windows(source):
    offset = 0
    final = len(source)
    while offset < final:
        boundary = offset+1
        while boundary < final and unicodedata.category(source[boundary]).startswith('M'):
            boundary += 1
        normalized_cluster = unicodedata.normalize('NFKC',source[offset:boundary]).casefold()
        yield normalized_cluster, (offset,boundary)
        offset = boundary


def normalize_with_offsets(raw):
    values = tuple(compatible_windows(raw))
    compact = ''.join(piece for piece,_ in values)
    raw_spans = chain.from_iterable((location,)*len(piece) for piece,location in values)
    return compact,tuple(raw_spans)


def normalized(raw):
    return normalize_with_offsets(raw)[0]
