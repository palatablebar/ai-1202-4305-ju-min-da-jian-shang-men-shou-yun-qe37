from collections import defaultdict

from .contracts import Listing
from ..primitives import Problem, fingerprint, integer, key, real, text, vector, words


from dataclasses import dataclass

@dataclass(frozen=True)
class TruckFeedAttributes:
    truck: str
    platform: bool
    remaining_kg: float
    remaining_l: int
    stairs: int
    radius_km: float
    crew: int
    travel_min: int

    @classmethod
    def read(cls, attributes):
        unknown = sorted(set(attributes) - {'truck', 'platform', 'remaining_kg', 'remaining_l', 'stairs', 'radius_km', 'crew', 'travel_min'})
        if unknown:
            raise Problem('UNRECOGNIZED_ATTRIBUTE', unknown[0])
        if 'truck' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'truck')
        truck = text(attributes['truck'], 'truck', 96)
        if 'platform' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'platform')
        if type(attributes['platform']) is not bool:
            raise Problem('BOOLEAN_REQUIRED', 'platform')
        platform = attributes['platform']
        if 'remaining_kg' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'remaining_kg')
        remaining_kg = real(attributes['remaining_kg'], 'remaining_kg', 0, 2000)
        if 'remaining_l' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'remaining_l')
        remaining_l = integer(attributes['remaining_l'], 'remaining_l', 0, 10000)
        if 'stairs' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'stairs')
        stairs = integer(attributes['stairs'], 'stairs', 0, 50)
        if 'radius_km' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'radius_km')
        radius_km = real(attributes['radius_km'], 'radius_km', 0, 120)
        if 'crew' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'crew')
        crew = integer(attributes['crew'], 'crew', 1, 30)
        if 'travel_min' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'travel_min')
        travel_min = integer(attributes['travel_min'], 'travel_min', 0, 240)
        return cls(
            truck=truck,
            platform=platform,
            remaining_kg=remaining_kg,
            remaining_l=remaining_l,
            stairs=stairs,
            radius_km=radius_km,
            crew=crew,
            travel_min=travel_min,
        )

    def export(self):
        return {
            'truck': self.truck,
            'platform': self.platform,
            'remaining_kg': self.remaining_kg,
            'remaining_l': self.remaining_l,
            'stairs': self.stairs,
            'radius_km': self.radius_km,
            'crew': self.crew,
            'travel_min': self.travel_min,
        }


def crew_seating(fields):
    if fields['crew'] < 2 and fields['stairs'] > 0:
        raise Problem('STAIR_CREW_TOO_SMALL')


def validate_fields(fields, schema):
    verified = TruckFeedAttributes.read(fields).export()
    crew_seating(verified)
    return verified


def review_rows(stream, policy, market):
    versions = defaultdict(list)
    rejected = []
    for line, raw in enumerate(stream, 1):
        try:
            listing = Listing.read(raw, market)
            row = listing.envelope()
            if not listing.withdraw:
                row['fields'] = validate_fields(listing.fields, policy)
        except Problem as error:
            rejected.append({'line': line, **error.response()})
            continue
        versions[listing.key].append((line, row))
    ordered = []
    for identity, candidate_rows in versions.items():
        winner_line, winner = max(candidate_rows, key=lambda pair: (pair[1]['revision'], -pair[0]))
        same = [(line, value) for line, value in candidate_rows if value['revision'] == winner['revision']]
        conflict = any(value != winner for _,value in same)
        if not conflict:
            ordered.append(winner)
        for row_number, contender in candidate_rows:
            if contender['revision'] < winner['revision']:
                cause = 'OUTDATED_SHIPMENT_RECORD'
            elif conflict:
                cause = 'TOP_REVISION_DISAGREEMENT'
            elif row_number == winner_line:
                continue
            else:
                cause = 'REPEATED_SHIPMENT_LINE'
            rejected.append({'line': row_number, 'error': cause, 'key': identity})
    ordered.sort(key=lambda row: (row['revision'], row['key']))
    return ordered, sorted(rejected, key=lambda issue: issue['line'])
