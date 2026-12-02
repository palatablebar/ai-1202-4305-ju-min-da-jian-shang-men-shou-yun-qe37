from .contracts import SearchTerms
from .rewrite import expand, extract_focus, signed_terms
from ..primitives import Problem, key

FOLLOW_UP = {'','呢','那这个呢','还有呢','同前','同一项','what about it'}


def resolve(frame, active, earlier):
    query = frame.question
    if frame.follows is None:
        return query,False
    if frame.follows == frame.request:
        raise Problem('SELF_REFERENCE','follows',409)
    if earlier is None or 'question' not in earlier:
        raise Problem('UNKNOWN_PREVIOUS_REQUEST','follows',404)
    if earlier['edition']>active.number:
        raise Problem('FOLLOW_UP_EDITION_MISMATCH','follows',409)
    return (earlier['question'],True) if query.casefold() in FOLLOW_UP else (query,False)


def prepare(frame, edition, previous=None):
    query, carried = resolve(frame,edition,previous)
    if not query:
        raise Problem('EMPTY_SEARCH','query')
    masked, suggested = extract_focus(query,frame.facts)
    lang = key(suggested.get('locale','any'),'locale')
    rewritten, cost = expand(masked,edition.aliases,lang,frame.at)
    yes,no = signed_terms(rewritten)
    return SearchTerms(edition.number,edition.stamp,query,rewritten,yes,no,cost,carried,suggested)
