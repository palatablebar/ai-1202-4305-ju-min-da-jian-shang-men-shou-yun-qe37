from .contracts import Edition, alias_entries
from .reconcile import apply_changes, recover_rows, summarize_change
from ..primitives import Problem, decode, fingerprint, integer, stable


from dataclasses import replace


class Registry:
    def __init__(self, connection):
        self.database = connection

    def get(self, number=None):
        if number is None:
            number = self.database.execute('SELECT active FROM serving_head').fetchone()[0]
        if number == 0:
            return Edition()
        storage = self.database.execute('SELECT written_at,stamp,payload FROM serving_editions WHERE sequence=?',(number,))
        entry = storage.fetchone()
        if entry is None:
            raise Problem('NO_SUCH_EDITION','edition',404)
        ts,digest,values = entry
        return Edition(number=number,written_at=ts,stamp=digest,**decode(values))

    def transition(self, old, candidate, change, clock):
        fields = candidate.payload()
        stamp = fingerprint(fields)
        if stamp == old.stamp and not change.startswith('restore:'):
            raise Problem('EMPTY_EDITION',status=409)
        generation = old.number+1
        changed = self.database.execute('UPDATE serving_head SET active=? WHERE active=?',(generation,old.number))
        if not changed.rowcount:
            raise Problem('EDITION_ADVANCED','expected',409)
        self.database.execute('INSERT INTO serving_editions VALUES (?,?,?,?,?,?)',
            (generation,old.number,stamp,stable(fields),change,clock))
        return {'edition':generation,'parent':old.number,'stamp':stamp,'records':len(candidate.rows)}

    def base(self, expected):
        base = self.get()
        if base.number != integer(expected,'expected'):
            raise Problem('EDITION_ADVANCED','expected',409)
        return base


def head(connection, sequence=None):
    return Registry(connection).get(sequence)


def release(connection, expected, incoming, aliases, source, at):
    registry = Registry(connection)
    base = registry.base(expected)
    catalog, withdrawn, roles, edits, repeated = apply_changes(base,incoming)
    words = base.aliases if aliases is None else alias_entries(aliases)
    result = replace(base,rows=catalog,tombstones=withdrawn,scoped=roles,aliases=words)
    note = registry.transition(base,result,source,at)
    note['changed'],note['unchanged'] = edits,repeated
    note['impact'] = summarize_change(base.rows,result.rows)
    return note


def restore(connection, expected, target, at):
    registry = Registry(connection)
    base = registry.base(expected)
    archived = registry.get(integer(target,'target',1))
    if archived.number >= base.number:
        raise Problem('TARGET_MUST_BE_OLDER','target',409)
    allowed,suppressed,scope = recover_rows(base,archived)
    recovery = replace(archived,rows=allowed,tombstones=suppressed,scoped=scope)
    response = registry.transition(base,recovery,'restore:'+str(target),at)
    response.update(restored_from=target,suppressed=sorted(archived.rows.keys()-allowed.keys()))
    return response|{'impact':summarize_change(base.rows,allowed)}


def history(connection, cap):
    recent = connection.execute('SELECT sequence,parent,stamp,source,written_at FROM serving_editions ORDER BY sequence DESC LIMIT ?',(cap,))
    return list(map(dict,recent))
