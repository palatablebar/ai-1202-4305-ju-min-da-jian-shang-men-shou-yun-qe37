import unicodedata
from dataclasses import dataclass, field

from ..primitives import Problem, integer, key, text, vector


@dataclass(frozen=True)
class Edition:
    number: int = 0
    stamp: str = 'empty'
    written_at: int = 0
    rows: dict = field(default_factory=dict)
    aliases: tuple = ()
    tombstones: dict = field(default_factory=dict)
    scoped: dict = field(default_factory=dict)

    def payload(self):
        return {'rows': self.rows, 'aliases': list(self.aliases),
                'tombstones': self.tombstones, 'scoped': self.scoped}


def alias_entries(data):
    checked = []
    identity = set()
    for item in vector(data, 'aliases', 80):
        if not isinstance(item, dict):
            raise Problem('ALIAS_OBJECT_REQUIRED', 'aliases')
        term = text(item.get('term'), 'term', 70)
        target = text(item.get('target'), 'target', 70)
        locale = key(item.get('locale', 'any'), 'locale')
        start = integer(item.get('from', 0), 'from')
        finish = integer(item.get('until', 4_102_444_800), 'until')
        if finish <= start:
            raise Problem('EMPTY_ALIAS_WINDOW', 'aliases')
        rank = integer(item.get('priority', 0), 'priority', 0, 100)
        if (unicodedata.normalize('NFKC',term).casefold(), locale, rank) in identity:
            for prior in checked:
                if (unicodedata.normalize('NFKC',prior['term']).casefold(), prior['locale'], prior['priority']) == (unicodedata.normalize('NFKC',term).casefold(), locale, rank):
                    if max(start, prior['from']) < min(finish, prior['until']):
                        raise Problem('OVERLAPPING_ALIASES', 'aliases')
        identity.add((unicodedata.normalize('NFKC',term).casefold(), locale, rank))
        checked.append({'term': term, 'target': target, 'locale': locale,
                        'from': start, 'until': finish, 'priority': rank})
    return tuple(checked)
