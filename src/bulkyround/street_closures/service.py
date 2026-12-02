from .contracts import LiveEvent
from .fold import fold
from ..primitives import Problem, decode, integer, key, moment, real, stable


def validate(event):
    data = event.values
    kind = event.kind
    if kind == 'exposure':
        key(data.get('receipt'), 'receipt')
        key(data.get('arm'), 'arm')
        real(data.get('propensity'), 'propensity', 0.01, 1)
    elif kind == 'outcome':
        key(data.get('receipt'), 'receipt')
        if type(data.get('success')) is not bool:
            raise Problem('BOOLEAN_REQUIRED', 'success')
    elif kind == 'reservation':
        left = integer(data.get('opens'), 'opens')
        right = integer(data.get('closes'), 'closes')
        if right <= left:
            raise Problem('EMPTY_RESERVATION')
        key(data.get('request'), 'request')
    elif kind == 'reading':
        key(data.get('schema'), 'schema')
    return event


class Reporter:
    def __init__(self, db, identity):
        self.db = db
        self.note = identity

    def existing(self):
        query = 'SELECT target,revision,event_type,observed_at,report,sequence FROM service_events WHERE event_id = ?'
        result = self.db.execute(query,(self.note.event,)).fetchone()
        if result:
            check = (*self.values()[1:5],stable(self.note.values))
            if tuple(result)[:-1] != check:
                raise Problem('EVENT_ID_CONFLICT','event',409)
        return None if result is None else result['sequence']

    def values(self):
        event = self.note
        return (event.event,event.target,event.revision,event.kind,event.at,stable(event.values))

    def accept(self, current):
        revision = current.get(self.note.target)
        if revision is None:
            raise Problem('EVENT_TARGET_MISSING','target',404)
        if self.note.revision != revision['revision']:
            raise Problem('STALE_EVENT_REVISION','revision',409)
        verify_transition(self.db,self.note,revision)
        command = 'INSERT INTO service_events(event_id,target,revision,event_type,observed_at,report) VALUES (?,?,?,?,?,?)'
        return self.db.execute(command,self.values()).lastrowid


def write(connection, document, edition):
    report = validate(LiveEvent.parse(document))
    timeline = Reporter(connection,report)
    prior = timeline.existing()
    created = prior is None
    sequence = timeline.accept(edition.rows) if created else prior
    return {'event':report.event,'sequence':sequence,'replayed':not created}


def snapshot(connection, edition, at):
    return fold(connection, edition, at, max(at,moment()))




def verify_transition(connection, event, listing):
    """Apply pickup window checks before appending an observation."""
    if event.kind == 'resume':
        cutoff = connection.execute("""SELECT MAX(observed_at) FROM service_events
            WHERE target=? AND event_type IN ('block','resume')""",(event.target,)).fetchone()[0]
        if cutoff is not None and event.at <= cutoff:
            raise Problem('STALE_RESUME','at',409)

    if event.kind == 'reservation':
        start, stop = event.values['opens'], event.values['closes']
        if start < listing['opens'] or stop > listing['closes']:
            raise Problem('RESERVATION_OUTSIDE_LISTING', 'closes',409)
        capacity = 1
        margin = 0
        units = integer(event.values.get('units',1),'units',1,100000)
        previous = connection.execute("""SELECT report FROM service_events
            WHERE target=? AND revision=? AND event_type='reservation' ORDER BY observed_at,sequence""",(event.target,event.revision))
        current = {}
        for planned in previous:
            cell = decode(planned['report'])
            current[cell['request']] = cell
        changes = [(start,units),(stop,-units)]
        for identifier, slot in current.items():
            if identifier == event.values['request']:
                continue
            left,right = max(start,slot['opens']-margin),min(stop,slot['closes']+margin)
            if left < right:
                booked = slot.get('units',1)
                changes.extend([(left,booked),(right,-booked)])
        concurrent = 0
        for _, adjustment in sorted(changes):
            concurrent += adjustment
            if concurrent > capacity:
                raise Problem('RESERVATION_CAPACITY_EXHAUSTED', 'target',409)
