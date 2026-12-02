"""班表回滚后的上门时窗承诺回归。

覆盖需求：
1. 现有 find-pickup 入口在回滚到旧版班表后，只承诺旧班次窗口内、可兑现的时窗；
2. 旧班次提前收车时，新版已约时段跨回滚仍占用同一车次时段，避免重复承诺；
3. 回滚后用同一幂等键重试原查询，提示班表版本变化，且不覆盖已签发回执；
4. 已封车（block）与已撤回（withdraw）的班次在稀疏召回与时窗排序中都被排除。
"""

import os
from unittest.mock import patch

from bulkyround.collection_days.service import head
from bulkyround.domain import ROUTE
from bulkyround.http_api import dispatch
from bulkyround.lift_constraints.service import decide
from bulkyround.pickup_offer.service import stored
from bulkyround.primitives import Problem, RequestFrame, stable
from bulkyround.service_radius.service import retrieve
from bulkyround.stair_request.service import prepare
from bulkyround.street_closures.service import snapshot
from tests import Workspace


T = 1796176800
OLD_CLOSE = T + 2 * 3600      # 旧版班次提前收车
NEW_CLOSE = T + 8 * 3600      # 发错的新版班表把收车延后


def furniture_row(key, revision, opens, closes, **over):
    row = {
        'key': key,
        'revision': revision,
        'label': '家具收运升降车',
        'body': '家具收运采用短轴升降车，两位搬运员随车，北桥小区窄巷内可停车。',
        'market': 'depot',
        'group': 'north',
        'opens': opens,
        'closes': closes,
        'audience': ['reader', 'reviewer'],
        'tags': ['家具', '收运'],
        'fields': {
            'crew': 2, 'platform': True, 'radius_km': 8.0,
            'remaining_kg': 200.0, 'remaining_l': 800, 'stairs': 4,
            'travel_min': 10, 'truck': 'short-lift',
        },
    }
    fields_over = over.pop('fields', None)
    row.update(over)
    if fields_over:
        merged = dict(row['fields'])
        merged.update(fields_over)
        row['fields'] = merged
    return row


FACTS = {'floor': 3, 'has_lift': False, 'weight_kg': 75.0, 'volume_l': 360,
         'distance_km': 3.5, 'kerb_ok': False}
ALIASES = [{'term': '拉旧家具', 'target': '家具 收运', 'priority': 5}]
OWNER = 'depot:reader:testing-desk'


def query(request, at=T + 150, **over):
    payload = {'at': at, 'request': request, 'query': '约 拉旧家具',
               'facts': dict(FACTS), 'limit': 6}
    payload.update(over)
    return payload


class RollbackPromise(Workspace):
    def seed(self, *, original=True, rollback=True):
        """v1 旧班表 -> v2 错版班表（延后收车+撤回）-> v2 在途预约/封车。

        可选地以调度员身份签发原查询回执，并执行回滚。
        """
        old_feed = {'batch': 'old-schedule', 'rows': [
            furniture_row('trunk-a', 1, T - 3600, OLD_CLOSE),
            furniture_row('trunk-fast', 1, T - 3600, NEW_CLOSE, group='north',
                          label='家具收运快线', body='家具收运快线，随车两位搬运员，电梯直达。',
                          fields={'truck': 'fast-van', 'travel_min': 0}),
            furniture_row('trunk-seal', 1, T - 3600, NEW_CLOSE, group='south',
                          label='家具封车候选', fields={'truck': 'seal-van', 'travel_min': 0}),
            furniture_row('trunk-gone', 1, T - 3600, NEW_CLOSE, group='south',
                          label='家具撤回候选', fields={'truck': 'gone-van', 'travel_min': 0}),
        ]}
        self.desk.stage(old_feed)
        first_release = self.desk.release(
            {'batch': 'old-schedule', 'expected': 0, 'aliases': ALIASES, 'at': T})
        self.assertEqual(first_release['edition'], 1)

        wrong = {'batch': 'wrong-schedule', 'rows': [
            furniture_row('trunk-a', 2, T - 3600, NEW_CLOSE, label='家具收运升降车新版'),
            furniture_row('trunk-seal', 2, T - 3600, NEW_CLOSE, group='south',
                          label='家具封车候选', fields={'truck': 'seal-van', 'travel_min': 0}),
            {'key': 'trunk-gone', 'revision': 2, 'withdraw': True},
        ]}
        staged = self.desk.stage(wrong)
        self.assertEqual(staged['accepted'], 3, staged['quarantine'])
        second_release = self.desk.release(
            {'batch': 'wrong-schedule', 'expected': 1, 'aliases': ALIASES, 'at': T + 100})
        self.assertEqual(second_release['edition'], 2)

        for event in (
            {'event': 'res-near', 'target': 'trunk-a', 'revision': 2, 'kind': 'reservation',
             'at': T + 120, 'data': {'opens': T + 1200, 'closes': T + 2400, 'request': 'booked-near'}},
            {'event': 'res-tight', 'target': 'trunk-a', 'revision': 2, 'kind': 'reservation',
             'at': T + 121, 'data': {'opens': T + 5400, 'closes': T + 6600, 'request': 'booked-tight'}},
            {'event': 'res-late', 'target': 'trunk-a', 'revision': 2, 'kind': 'reservation',
             'at': T + 122, 'data': {'opens': T + 10800, 'closes': T + 14400, 'request': 'booked-late'}},
            {'event': 'seal-trunk', 'target': 'trunk-seal', 'revision': 2, 'kind': 'block',
             'at': T + 130, 'data': {}},
        ):
            self.desk.update(event)

        original_payload = query('dispatcher-original')
        first_receipt = self.desk.lookup(original_payload, self.reader) if original else None

        rollback_record = None
        if rollback:
            rollback_record = self.desk.restore(
                {'expected': 2, 'target': 1, 'at': T + 200})
            self.assertEqual(rollback_record['edition'], 3)
            self.assertEqual(rollback_record['parent'], 2)
            self.assertEqual(rollback_record['restored_from'], 1)
            self.assertEqual(rollback_record['suppressed'], ['trunk-gone'])
        return {'original': original_payload, 'first': first_receipt, 'rollback': rollback_record}

    def pipeline(self, payload):
        with self.desk.store.transaction() as conn:
            edition = head(conn)
            live = snapshot(conn, edition, payload['at'])
            frame = RequestFrame.read(payload, self.reader)
            terms = prepare(frame, edition)
            supply = retrieve(terms, edition, frame, live)
            decision = decide(supply, live, frame, terms)
        return edition, live, supply, decision

    def test_post_rollback_promise_uses_old_windows_and_occupancy(self):
        self.seed()
        answer = self.desk.lookup(query('post-rollback-1'), self.reader)
        self.assertEqual(answer['edition'], 3)
        self.assertEqual(set(answer['versions'].values()), {3})
        self.assertEqual(answer['status'], 'matched')
        self.assertEqual([row['key'] for row in answer['rows']], ['trunk-fast', 'trunk-a'])

        fast, affected = answer['rows']
        self.assertEqual(fast['key'], 'trunk-fast')
        self.assertEqual(fast['details']['finish'], T + 1050)

        # 旧班表提前收车：回执绑定的 closes 是旧版边界，对象修订回到 1。
        self.assertEqual(affected['revision'], 1)
        self.assertEqual(affected['details']['record_closes'], OLD_CLOSE)
        # 新版在途预约 booked-near 占用 [T+1200,T+2400)，新承诺顺延到该时段闭区间之后。
        self.assertEqual(affected['details']['arrival'], T + 2400)
        self.assertEqual(affected['details']['finish'], T + 3300)
        self.assertEqual(affected['details']['occupied_slots'],
                         [{'request': 'booked-near', 'opens': T + 1200, 'closes': T + 2400}])

        # 承诺时窗与所有仍在途的预约时段互不重叠（时间窗左闭右开）。
        _, live, _, _ = self.pipeline(query('post-rollback-1'))
        claims = {(c['opens'], c['closes']) for c in live.states['trunk-a'].reservations}
        promised = (affected['details']['arrival'], affected['details']['finish'])
        for left, right in claims:
            self.assertTrue(promised[1] <= left or promised[0] >= right,
                            f'promise {promised} overlaps reservation {(left, right)}')

    def test_retry_original_after_rollback_signals_version_and_keeps_receipt(self):
        ctx = self.seed()
        first = ctx['first']
        with self.desk.store.transaction() as conn:
            before = conn.execute(
                'SELECT edition,response FROM served_requests '
                'WHERE owner=? AND request_id=?', (OWNER, 'dispatcher-original')).fetchone()
        self.assertEqual(before['edition'], 2)
        self.assertEqual(before['response'], stable(first))

        with self.assertRaisesRegex(Problem, 'EDITION_ADVANCED') as raised:
            self.desk.lookup(ctx['original'], self.reader)
        error = raised.exception
        self.assertEqual(error.status, 409)
        self.assertEqual(error.field, 'request')
        self.assertRegex(str(error), 'SCHEDULE_VERSION_CHANGED')
        self.assertEqual(error.details['reason'], 'SCHEDULE_VERSION_CHANGED')
        self.assertEqual(error.details['receipt_edition'], 2)
        self.assertEqual(error.details['edition'], 3)
        self.assertEqual(error.details['rollback_from'], 2)
        self.assertEqual(error.details['restored_from'], 1)

        # 已签发回执原样保留，没有被回滚后的重算覆盖。
        with self.desk.store.transaction() as conn:
            saved = stored(conn, OWNER, 'dispatcher-original')
            raw = conn.execute(
                'SELECT response FROM served_requests '
                'WHERE owner=? AND request_id=?', (OWNER, 'dispatcher-original')).fetchone()
        self.assertEqual(saved['edition'], 2)
        self.assertEqual(saved['result'], first)
        self.assertEqual(raw['response'], stable(first))

    def test_http_retry_after_rollback_returns_409_without_overwrite(self):
        self.seed(original=False, rollback=False)
        original = query('http-original')
        auth = 'Bearer reader-rollback-token'
        with patch.dict(os.environ, {'SERVICE_READER_TOKEN': 'reader-rollback-token'}):
            status, first = dispatch(self.desk, 'POST', ROUTE, original, authorization=auth)
            self.assertEqual((status, first['edition']), (200, 2))
            self.desk.restore({'expected': 2, 'target': 1, 'at': T + 200})
            with self.assertRaises(Problem) as raised:
                dispatch(self.desk, 'POST', ROUTE, original, authorization=auth)
        self.assertEqual(raised.exception.code, 'EDITION_ADVANCED')
        self.assertEqual(raised.exception.status, 409)
        owner = 'depot:reader:http-reader'
        with self.desk.store.transaction() as conn:
            saved = stored(conn, owner, 'http-original')
        self.assertEqual(saved['edition'], 2)
        self.assertEqual(saved['result'], first)

    def test_new_edition_reservations_survive_rollback_and_can_overflow_old_close(self):
        self.seed()
        with self.desk.store.transaction() as conn:
            edition = head(conn)
            live = snapshot(conn, edition, T + 200)
            restored_revision = edition.rows['trunk-a']['revision']
        self.assertEqual(live.edition, 3)
        self.assertEqual(restored_revision, 1)
        self.assertEqual({c['request'] for c in live.states['trunk-a'].reservations},
                         {'booked-near', 'booked-tight', 'booked-late'})

        # 较晚的查询撞上 booked-tight：排队后完工时刻越过旧版收车边界。
        payload = query('post-rollback-late', at=T + 4800)
        _, _, supply, decision = self.pipeline(payload)
        self.assertEqual({hit.row['key'] for hit in supply.hits}, {'trunk-fast', 'trunk-a'})
        refused = {d.hit.row['key']: d for d in decision.withheld}
        self.assertIn('trunk-a', refused)
        self.assertEqual(refused['trunk-a'].reason, 'LOADING_EXCEEDS_PICKUP_WINDOW')
        self.assertEqual(refused['trunk-a'].details['finishes_at'], T + 7500)
        self.assertEqual(refused['trunk-a'].details['occupied_slots'],
                         [{'request': 'booked-tight', 'opens': T + 5400, 'closes': T + 6600}])

        answer = self.desk.lookup(query('post-rollback-late-receipt', at=T + 4800), self.reader)
        self.assertEqual(answer['filters'], {'LOADING_EXCEEDS_PICKUP_WINDOW': 1})
        self.assertEqual(answer['metrics']['eligible'], 1)
        self.assertEqual(answer['metrics']['withheld'], 1)
        self.assertEqual([r['key'] for r in answer['rows']], ['trunk-fast'])

    def test_sealed_and_withdrawn_shifts_are_absent_from_recall_and_sorting(self):
        self.seed()
        payload = query('recall-sort')
        edition, live, supply, decision = self.pipeline(payload)

        # 稀疏召回集合：封车的 trunk-seal 被 block 信号屏蔽，撤回的 trunk-gone
        # 已不在回滚后的目录与倒排集合中。
        hit_keys = {hit.row['key'] for hit in supply.hits}
        self.assertEqual(hit_keys, {'trunk-fast', 'trunk-a'})
        self.assertEqual(supply.pool_size, 2)
        self.assertTrue(live.states['trunk-seal'].blocked)

        with self.desk.store.transaction() as conn:
            catalog = head(conn)
            self.assertNotIn('trunk-gone', catalog.rows)
            self.assertEqual(catalog.tombstones['trunk-gone'], 2)

        # 时窗排序只包含可承诺班次，且按最早完工排序；同样最快的封车班次不会被放行。
        ordered = [entry.hit.row['key'] for entry in decision.allowed]
        self.assertEqual(ordered, ['trunk-fast', 'trunk-a'])
        dispositions = {entry.hit.row['key']: entry.reason
                        for entry in (*decision.allowed, *decision.withheld)}
        self.assertNotIn('trunk-seal', dispositions)
        self.assertNotIn('trunk-gone', dispositions)

        answer = self.desk.lookup(query('recall-sort-receipt'), self.reader)
        self.assertEqual([row['key'] for row in answer['rows']], ['trunk-fast', 'trunk-a'])
        self.assertNotIn('trunk-seal', [row['key'] for row in answer['rows']])
        self.assertNotIn('trunk-gone', [row['key'] for row in answer['rows']])

    def test_batch_retry_after_rollback_is_rejected_atomically(self):
        ctx = self.seed()
        with self.assertRaisesRegex(Problem, 'EDITION_ADVANCED'):
            self.desk.lookup_many({'queries': [query('fresh-batch'), ctx['original']]}, self.reader)
        with self.desk.store.transaction() as conn:
            saved = stored(conn, OWNER, 'dispatcher-original')
        self.assertEqual(saved['edition'], 2)
