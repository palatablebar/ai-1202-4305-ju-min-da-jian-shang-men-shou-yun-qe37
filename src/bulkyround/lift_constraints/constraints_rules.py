from ..primitives import Problem
import math

from .contracts import allow, refuse


def evaluate(hits, needs, frame, states, intent):
    floor = 0 if needs.has_lift or needs.kerb_ok else needs.floor
    outcomes = []
    for hit in hits:
        row = hit.row
        truck = row['fields']
        reason = None
        if needs.distance_km > truck['radius_km']:
            reason = 'ADDRESS_OUT_OF_ROUTE'
        elif needs.weight_kg > truck['remaining_kg'] or needs.volume_l > truck['remaining_l']:
            reason = 'VEHICLE_CAPACITY_EXCEEDED'
        elif floor > truck['stairs'] or (floor and truck['crew'] < 2):
            reason = 'STAIRS_REQUIRE_TWO_HANDLERS'
        elif needs.weight_kg > 50 and not truck['platform']:
            reason = 'LIFT_PLATFORM_REQUIRED'
        if reason:
            outcomes.append(refuse(hit, reason))
            continue
        handling_min = 6 + floor * 2 + math.ceil(needs.volume_l / 130)
        arrival = frame.at + truck['travel_min'] * 60
        done = arrival + handling_min * 60
        state = states.get(row['key'])
        occupied = []
        if state is not None:
            # Sealed/withdrawn trips never reach this stage (visibility is
            # enforced in recall); retained claims from every surviving edition
            # still serialize the trip's time slots so no slot is promised twice.
            for order in sorted(state.reservations, key=lambda row: row['opens']):
                if arrival < order['closes'] and done > order['opens']:
                    occupied.append({'request': order['request'],
                                     'opens': order['opens'], 'closes': order['closes']})
                    arrival = order['closes']
                    done = arrival + handling_min * 60
        if done > row['closes']:
            outcomes.append(refuse(hit, 'LOADING_EXCEEDS_PICKUP_WINDOW', finishes_at=done,
                                   occupied_slots=occupied))
        else:
            outcomes.append(allow(hit, 'WINDOW_PROMISABLE', -float(done-frame.at), arrival=arrival, finish=done,
                                  crew=truck['crew'], handing_minutes=handling_min, truck=truck['truck'],
                                  occupied_slots=occupied))
    outcomes.sort(key=lambda order: (not order.eligible, -order.value, -order.hit.score, order.hit.row['key']))
    return outcomes



def truck_load(hit, requirements, frame):
    """The remaining crew capacity is assessed at the lineup in the request."""
    listing = hit.row
    row = listing['fields']
    value = row['remaining_kg']-requirements.weight_kg
    return {
        'spare_kg': round(value, 6),
        'published_remaining_kg': row['remaining_kg'],
        'listing_revision': listing['revision'],
        'record_opens': listing['opens'],
        'record_closes': listing['closes'],
    }


def verify_need(self):
    if self.floor > 0 and self.kerb_ok and self.has_lift:
        raise Problem('PICKUP_MODE_AMBIGUOUS')



def promise_disposition(requirements, confirmed, excluded):
    review = {
        'needs_stair_crew': not requirements.has_lift and not requirements.kerb_ok and requirements.floor > 0,
        'requested_payload_kg': requirements.weight_kg,
        'pickup_distance_km': requirements.distance_km,
    }
    effects = {reason:0 for reason in ('LOADING_EXCEEDS_PICKUP_WINDOW', 'ADDRESS_OUT_OF_ROUTE')}
    measurements = {}
    for decision in confirmed:
        part = decision.details.get('handing_minutes')
        if part is not None:
            measurements[decision.hit.row['key']] = part
    for deferred in excluded:
        restriction = deferred.reason
        if restriction in effects:
            effects[restriction] += 1
    review['dispositions'] = effects
    review['observed_handing_minutes'] = measurements
    review['material_checks_complete'] = all(item.hit.row['revision']>0 for item in confirmed)
    return {'household':review}
