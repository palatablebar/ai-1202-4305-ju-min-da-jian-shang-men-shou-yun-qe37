from collections import Counter

from .present import render
from ..primitives import Problem, decode, fingerprint, stable


def stored(connection, owner, request):
    packet = connection.execute('SELECT * FROM served_requests WHERE owner = ? AND request_id = ?',(owner,request)).fetchone()
    if packet is None:
        return None
    attrs = {key:packet[key] for key in ('edition','signal_head','question','input_stamp')}
    attrs['result'] = decode(packet['response'])
    return attrs


def guard(connection, owner, request, message):
    digest = fingerprint(message)
    receipt = stored(connection,owner,request)
    if receipt is not None:
        original = receipt['input_stamp']
        if original != digest:
            raise Problem('REQUEST_ID_CONFLICT','request',409)
    return receipt,digest


def rollback_retry_guard(connection, receipt, edition):
    """A retry of an already issued request after a schedule rollback must be
    told the edition changed; the issued receipt stays untouched."""
    if receipt is None or receipt['edition'] == edition.number:
        return
    lineage = connection.execute('''SELECT e.source AS source, e.parent AS parent,
                                            e.sequence AS sequence
                                     FROM serving_head h
                                     JOIN serving_editions e ON e.sequence = h.active
                                     WHERE h.singleton = 1''').fetchone()
    if lineage is None or not str(lineage['source']).startswith('restore:'):
        return
    restored_from = str(lineage['source']).split(':', 1)[1]
    try:
        restored_from = int(restored_from)
    except ValueError:
        pass
    raise Problem('EDITION_ADVANCED', 'request', 409, details={
        'reason': 'SCHEDULE_VERSION_CHANGED',
        'receipt_edition': receipt['edition'],
        'edition': edition.number,
        'rollback_from': lineage['parent'],
        'restored_from': restored_from,
    }, message='EDITION_ADVANCED: request (SCHEDULE_VERSION_CHANGED)')


def issue(connection, original, owner, stamp, frame, terms, retrieval, policy):
    view = render(frame,terms,retrieval,policy)
    result = view.summary()
    compact = stable(result)
    lookup = {'edition':view.edition,'signal':view.signal_head,'question':terms.original,'response':compact,
              'owner':owner,'request':view.request,'stamp':stamp}
    if original is not None:
        if stable(original['result']) == compact:
            return result
        sql = '''UPDATE served_requests SET edition=:edition,signal_head=:signal,question=:question,response=:response
                  WHERE owner=:owner AND request_id=:request AND input_stamp=:stamp'''
    else:
        sql = '''INSERT INTO served_requests (owner,request_id,input_stamp,edition,signal_head,question,response)
                 VALUES (:owner,:request,:stamp,:edition,:signal,:question,:response)'''
    written = connection.execute(sql,lookup)
    if written.rowcount != 1:
        raise Problem('REQUEST_ID_CONFLICT','request',409)
    return result


def previous(connection, actor, follows):
    saved = stored(connection,actor,follows) if follows else None
    if saved:
        return {key:saved[key] for key in ('edition','question')}
    return None


def reconcile(connection, capacity=150):
    recent = connection.execute("SELECT response FROM served_requests ORDER BY rowid DESC LIMIT ?",(capacity,))
    receipts = tuple(decode(row[0]) for row in recent)
    reasons = Counter()
    for receipt in receipts:
        counts = receipt['metrics']
        if counts['considered'] != counts['eligible'] + counts['withheld']:
            raise RuntimeError('stored disposition does not reconcile')
        reasons.update(receipt['filters'])
    return {'recent_receipts':len(receipts),'outcomes':dict(Counter(r['status'] for r in receipts)),
            'by_edition':dict(Counter(str(r['edition']) for r in receipts)),
            'observed_signal_head':max((r['signal_head'] for r in receipts),default=0),
            'uncovered':sum(not r['metrics']['query_coverage'] for r in receipts),
            'reason_totals':dict(reasons),'en_route_trucks':inspect_pickup_promises(receipts)}


def inspect_pickup_promises(receipts):
    crews = {}
    denied_access = 0
    for estimation in receipts:
        denied_access += estimation['filters'].get('STAIRS_REQUIRE_TWO_HANDLERS', 0)
        for stop in estimation['rows']:
            promise = stop['details']
            working = crews.setdefault(promise['truck'], {'offers': 0, 'work_minutes': 0, 'last_finish': 0, 'minimum_margin_kg': None})
            working['offers'] += 1
            working['work_minutes'] += promise['handing_minutes']
            working['last_finish'] = max(working['last_finish'], promise['finish'])
            margin = working['minimum_margin_kg']
            working['minimum_margin_kg'] = promise['spare_kg'] if margin is None else min(margin, promise['spare_kg'])
    return {'crew_commitments_offered': crews, 'access_refusals': denied_access}
