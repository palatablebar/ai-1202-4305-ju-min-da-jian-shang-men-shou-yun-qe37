import unicodedata
from ..primitives import integer, key, real
from string import ascii_lowercase, digits
import re

from .contracts import Span, normalize_with_offsets, normalized
from ..primitives import Problem


WORDS = re.compile(r'[\u3400-\u9fff]+|[a-z0-9]+(?:[.:-][a-z0-9]+)*|[^\W_\u3400-\u9fff]+', re.UNICODE)
FILLERS = frozenset({'找', '查', '问', '看', '借', '办', '调', '配', '约', '还有呢', '同前', '呢', 'where', 'please'})


def tokens(value):
    return tuple(dict.fromkeys(word.group(0) for word in WORDS.finditer(normalized(value))
                               if word.group(0) not in FILLERS))


class Dictionary:
    def __init__(self, rules, locale, at):
        self.branches = {}
        for rule in rules:
            term = normalized(rule['term'])
            supported = rule['locale'] in ('any',locale)
            if not term or not supported or not rule['from'] <= at < rule['until']:
                continue
            node = self.branches
            for char in term:
                node = node.setdefault(char,{})
            priority = rule['priority']*2+int(locale!='any' and rule['locale']==locale)
            node.setdefault(None,set()).add((normalized(rule['target']),priority))

    @staticmethod
    def word_char(char):
        return bool(char) and char.isascii() and char.isalnum()

    def matches(self, query, denied):
        size = len(query)
        for left in range(size):
            if left in denied:
                continue
            if left and self.word_char(query[left]) and self.word_char(query[left-1]):
                continue
            node = self.branches
            for pos in range(left,size):
                if pos in denied or query[pos] not in node:
                    break
                node = node[query[pos]]
                right = pos+1
                if right < size and self.word_char(query[pos]) and self.word_char(query[right]):
                    continue
                for replacement,preference in sorted(node.get(None,())):
                    yield left,right,replacement,preference


def select_matches(options):
    best_per_output = {}
    for window in options:
        left, end, target, rank = window
        group = (left,target)
        if group not in best_per_output or (rank,end) > (best_per_output[group][3],best_per_output[group][1]):
            best_per_output[group] = window
    ordered = sorted(best_per_output.values(),key=lambda match:(match[0],-match[3],-match[1],match[2]))
    selected, last = [], -1
    for phrase in ordered:
        if phrase[0] < last:
            continue
        selected.append(phrase)
        last = phrase[1]
    return selected


def expand(raw, aliases, locale, at):
    normalized_text, coordinates = normalize_with_offsets(raw)
    deny = set()
    for clause in re.finditer(r'(?<![^\s；;,，、])(?:[-!]|排除:)[^\s；;,，、]+',normalized_text):
        deny.update(range(clause.start(),clause.end()))
    lexicon = Dictionary(aliases,locale,at)
    edits = select_matches(tuple(lexicon.matches(normalized_text,deny)))
    cursor = 0
    seen, expanded = [], []
    for begin,end,value,weight in edits:
        start,finish = coordinates[begin][0],coordinates[end-1][1]
        if cursor > start:
            continue
        expanded.append(raw[cursor:start])
        expanded.append(' '+value+' ')
        seen.append(Span(start,finish,raw[start:finish],value,weight))
        cursor = finish
    expanded.append(raw[cursor:])
    report = ' '.join(''.join(expanded).split())
    if len(report)>640:
        raise Problem('QUERY_EXPANSION_TOO_LARGE')
    return report,tuple(seen)


def signed_terms(raw):
    paths = {True:[],False:[]}
    for split in re.split('[，；、,;\\s]+', raw):
        if split.startswith('排除:'):
            pieces, deny = split[3:],True
        else:
            pieces = split.lstrip('!-')
            deny = pieces != split
        paths[deny].extend(tokens(pieces))
    return tuple(dict.fromkeys(paths[False])),tuple(dict.fromkeys(paths[True]))

INLINE_FOCUS = re.compile(r'(?<!\S)楼层=([^，；、,;\s]+)')


def extract_focus(body, facts):
    qualifier = None
    filtered = dict(facts)
    for occurrence in INLINE_FOCUS.finditer(body):
        value = unicodedata.normalize('NFKC',occurrence[1])
        try:
            parsed = integer(int(value), 'floor')
        except (ValueError, OverflowError):
            raise Problem('INVALID_INLINE_FLOOR', 'floor') from None
        if qualifier is not None and qualifier != parsed:
            raise Problem('CONFLICTING_INLINE_FLOOR', 'floor')
        qualifier = parsed
    if qualifier is not None:
        if 'floor' in filtered and filtered['floor'] != qualifier:
            raise Problem('CONFLICTING_INLINE_FLOOR', 'floor')
        filtered['floor'] = qualifier
    masked = INLINE_FOCUS.sub(lambda match: ' '*len(match[0]),body)
    return masked, filtered
