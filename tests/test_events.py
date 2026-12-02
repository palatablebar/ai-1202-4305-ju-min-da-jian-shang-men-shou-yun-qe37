from bulkyround.collection_days.service import head
from bulkyround.street_closures.fold import fold
from bulkyround.primitives import Problem
from tests import Workspace


class TestLiveSignals(Workspace):
    def signal(self,kind,values=None,**changes):
        return {'event':'input-1','target':'desk-a','revision':1,'kind':kind,'at':self.at+10,
                'data':{} if values is None else values,**changes}

    def state(self,at,enforce=None):
        with self.desk.store.transaction() as tx:
            return fold(tx,head(tx),at,at if enforce is None else enforce)

    def test_future_reading_cannot_reach_earlier_lookup(self):
        # TRAP-42: the observable feature view must exclude future data.
        self.install_catalog()
        self.desk.update(self.signal('reading',{'schema':'probe','quantity':99}))
        self.assertEqual(self.state(self.at).states,{})
        reading=self.state(self.at+10).states['desk-a'].reading
        self.assertEqual(reading['quantity'],99)
        self.assertEqual(reading['observed_at'],self.at+10)

    def test_rollback_snapshot_enforces_later_permission_change(self):
        self.install_catalog()
        self.desk.update(self.signal('access',{'roles':['reviewer']}))
        evidence=self.state(self.at,enforce=self.at+120)
        self.assertEqual(evidence.states['desk-a'].audience,('reviewer',))
        self.assertEqual(evidence.sequence,1)

    def test_event_is_idempotent_and_detects_reuse(self):
        self.install_catalog()
        first=self.signal('block')
        self.assertEqual(self.desk.update(first),{'event':'input-1','sequence':1,'replayed':False})
        self.assertEqual(self.desk.update(first)['replayed'],True)
        with self.assertRaisesRegex(Problem,'EVENT_ID_CONFLICT'):
            self.desk.update({**first,'kind':'resume'})

    def test_stale_resume_cannot_undo_a_newer_block(self):
        self.install_catalog()
        self.desk.update(self.signal('block',at=self.at+100))
        with self.assertRaisesRegex(Problem,'STALE_RESUME'):
            self.desk.update(self.signal('resume',event='old-update',at=self.at+80))
        self.assertTrue(self.state(self.at+120).states['desk-a'].blocked)

    def test_observations_follow_entity_revisions(self):
        self.install_catalog()
        self.desk.update(self.signal('reading',{'schema':'probe'}))
        self.desk.stage(self.case['delta'])
        self.desk.release({'expected':1,'batch':self.case['delta']['batch']})
        self.assertNotIn('desk-a',self.state(self.at+250).states)
        with self.assertRaisesRegex(Problem,'STALE_EVENT_REVISION'):
            self.desk.update(self.signal('reading',{'schema':'probe'},event='old-probe'))

    def test_impossible_reservation_rejected(self):
        self.install_catalog()
        with self.assertRaisesRegex(Problem,'EMPTY_RESERVATION'):
            self.desk.update(self.signal('reservation',{'opens':self.at,'closes':self.at,'request':'queue'}))
        self.assertEqual(self.state(self.at+200).sequence,0)
