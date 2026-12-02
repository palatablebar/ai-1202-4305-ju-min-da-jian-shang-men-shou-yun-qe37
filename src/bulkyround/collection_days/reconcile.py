from collections import defaultdict
from ..primitives import Problem


def apply_changes(previous, incoming):
    latest_rows = dict(previous.rows)
    removed = previous.tombstones.copy()
    audiences = previous.scoped.copy()
    compatibility = {identifier:max(row['revision'],removed.get(identifier,0)) for identifier,row in latest_rows.items()}
    compatibility.update({identifier:version for identifier,version in removed.items() if identifier not in compatibility})
    accepted, skipped = set(), set()
    for addition in incoming:
        ident = addition['key']
        old = compatibility.get(ident,0)
        rev = addition['revision']
        if rev == old:
            if not (latest_rows.get(ident) == addition or (addition['withdraw'] and removed.get(ident) == rev)):
                raise Problem('EDITION_RECORD_CONFLICT',ident,409)
            skipped.add(ident)
            continue
        if rev < old:
            raise Problem('STALE_SOURCE_REVISION',ident,409)
        accepted.add(ident)
        if addition['withdraw']:
            removed[ident] = rev
            latest_rows.pop(ident,None)
            audiences.pop(ident,None)
        else:
            latest_rows[ident] = addition
            audiences[ident] = list(addition['audience'])
    return latest_rows,removed,audiences,sorted(accepted),sorted(skipped)


def recover_rows(active, archive):
    precedence = sorted(archive.rows.values(),key=lambda entry:(entry['revision'],entry['key']))
    view = {}
    for entry in precedence:
        ref = entry['key']
        if entry['revision'] <= active.tombstones.get(ref,0):
            continue
        values = entry['audience']
        latest = active.scoped.get(ref,values)
        intersection = set(values).intersection(latest)
        if 'all' in values:
            intersection.update(latest)
        if 'all' in latest:
            intersection.update(values)
        view[ref] = dict(entry,audience=sorted(intersection))
    return view,active.tombstones.copy(),active.scoped.copy()


def route_capacity(row):
    vehicle = row['fields']
    elapsed = (row['closes'] - row['opens']) // 60
    handover = 2 * vehicle['travel_min']
    return {'crew': vehicle['crew'], 'working_minutes': max(0, elapsed-handover),
            'route_km': vehicle['radius_km'], 'remaining_weight_kg': vehicle['remaining_kg'],
            'remaining_space_l': vehicle['remaining_l'], 'has_lift_platform': vehicle['platform'],
            'carry_floors': vehicle['stairs']}


def summarize_change(before, after):
    coverage = defaultdict(list)
    losses, idle = {}, []
    for route_id, pickup in sorted(after.items()):
        limits = route_capacity(pickup)
        if not limits['working_minutes'] or not limits['remaining_weight_kg'] or not limits['remaining_space_l']:
            idle.append(route_id)
        else:
            coverage[pickup['fields']['truck']].append(dict(limits, route=route_id, departure=pickup['opens']))
        if route_id not in before:
            continue
        previous = route_capacity(before[route_id])
        shrunk = {capacity: previous[capacity]-limits[capacity]
                  for capacity in ('route_km', 'remaining_weight_kg', 'remaining_space_l', 'carry_floors', 'working_minutes')
                  if previous[capacity] > limits[capacity]}
        if previous['has_lift_platform'] and not limits['has_lift_platform']:
            shrunk['lift_platform_removed'] = True
        if shrunk:
            losses[route_id] = shrunk
    return {'dispatch_capacity': dict(coverage), 'route_capacity_loss': losses,
            'routes_without_capacity': idle, 'withdrawn_routes': sorted(before.keys()-after.keys())}
