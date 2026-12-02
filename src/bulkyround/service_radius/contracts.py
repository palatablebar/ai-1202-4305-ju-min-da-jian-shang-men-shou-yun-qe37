from dataclasses import dataclass


@dataclass(frozen=True)
class Hit:
    row: dict
    score: float
    routes: tuple[str, ...]
    overlap: tuple[str, ...]
    edition: int


@dataclass(frozen=True)
class Retrieval:
    edition: int
    stamp: str
    hits: tuple[Hit, ...]
    pool_size: int
    route_counts: dict


def visible_listing(row, actor, instant, signal):
    if row['market'] != actor.market or not row['opens'] <= instant < row['closes']:
        return False
    if signal is not None:
        if signal.blocked or (signal.audience is not None and not actor.permits(signal.audience)):
            return False
    return bool(row['audience']) and (signal is None or signal.audience != ()) and actor.permits(row['audience'])
