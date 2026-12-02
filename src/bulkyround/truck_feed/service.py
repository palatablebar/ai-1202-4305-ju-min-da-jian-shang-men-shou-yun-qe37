from .contracts import ImportRequest
from .manifest import review_rows
from ..primitives import Problem, decode, fingerprint, stable


def store_delivery(handle, delivery, signature, restrictions, area):
    entries, notices = review_rows(delivery.rows, restrictions, area)
    recorded = stable({'quarantine':notices,'rows':entries})
    sql = 'INSERT INTO freight_inbox(batch,stamp,envelope) VALUES (?,?,?)'
    handle.execute(sql,(delivery.batch,signature,recorded))
    return entries,notices


def register(connection, message, policy, market):
    document = ImportRequest.read(message)
    input_digest = fingerprint(document.rows)
    matches = connection.execute('SELECT stamp = ? AS identical, envelope FROM freight_inbox WHERE batch=?',
                                 (input_digest,document.batch)).fetchone()
    if matches is None:
        notes, warnings = store_delivery(connection,document,input_digest,policy,market)
    else:
        if not matches['identical']:
            raise Problem('IMPORT_ID_CONFLICT','batch',409)
        envelope=decode(matches['envelope'])
        notes,warnings = envelope['rows'],envelope['quarantine']
    return {'batch':document.batch,'replayed':matches is not None,'accepted':len(notes),'quarantine':warnings}


def get(connection, batch):
    chain = connection.execute('SELECT envelope FROM freight_inbox WHERE batch=:source',{'source':batch}).fetchone()
    if chain is None:
        raise Problem('IMPORT_MISSING','batch',404)
    return decode(chain['envelope'])
