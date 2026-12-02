from collections import defaultdict

from .contracts import LiveView, Signal
from ..primitives import decode


def active_source(connection):
    """Source label of the active edition ('<batch>' or 'restore:<target>')."""
    row = connection.execute('''SELECT e.source AS source
        FROM serving_head h JOIN serving_editions e ON e.sequence = h.active
        WHERE h.singleton = 1''').fetchone()
    return row['source'] if row is not None else None


def retain(signal, kind, item, event_at, as_of):
    if kind == 'reservation':
        request = item['request']
        signal.reservations[:] = [claim for claim in signal.reservations if claim['request'] != request]
        if item['closes'] + 0 > as_of:
            signal.reservations.append(dict(item,at=event_at))
        return
    age = as_of-event_at
    saved = dict(item, at=event_at)
    if kind == 'exposure' and age < 30*86400:
        signal.exposure.append(saved)
    elif kind == 'outcome' and age < 30*86400:
        signal.outcome.append(saved)
    elif kind == 'reservation' and item['closes'] > as_of:
        same = next((i for i, slot in enumerate(signal.reservations) if slot['request']==item['request']),None)
        if same is None:
            signal.reservations.append(saved)
        else:
            signal.reservations[same] = saved


def fold(connection, catalog, at, enforce_at):
    by_target = {}
    head = 0
    found = connection.execute('''SELECT * FROM service_events WHERE
        CASE WHEN event_type IN ('block','resume','access') THEN observed_at <= ? ELSE observed_at <= ? END
        ORDER BY observed_at ASC,sequence ASC''',(enforce_at,at))
    # A rollback restores an older snapshot whose row revisions predate the
    # wrongly published edition. Appointments already issued under that new
    # edition are still in flight and keep occupying the same stable trip key,
    # so reservation claims survive the revision mismatch on a restore head.
    rolled_back = str(active_source(connection) or '').startswith('restore:')
    for operation in found:
        sequence = operation['sequence']
        head = max(head,sequence)
        identifier = operation['target']
        entity = catalog.rows.get(identifier)
        if entity is None:
            continue
        category = operation['event_type']
        permanent = category in ('block','resume','access')
        revision_bound = entity['revision'] == operation['revision']
        if not permanent and not revision_bound:
            if not (category == 'reservation' and rolled_back):
                continue
        if identifier not in by_target:
            by_target[identifier] = Signal()
        state = by_target[identifier]
        values = decode(operation['report'])
        if category == 'resume':
            state.blocked = False
        elif category == 'block':
            state.blocked = True
        elif category == 'access':
            state.audience = tuple(values['roles'])
        else:
            observed = operation['observed_at']
            if category == 'reading':
                state.reading = {'observed_at':observed,**{key:item for key,item in values.items() if key != 'observed_at'}}
            else:
                retain(state,category,values,observed,at)
    return LiveView(catalog.number,head,by_target)
