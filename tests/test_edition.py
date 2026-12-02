from concurrent.futures import ThreadPoolExecutor

from bulkyround.collection_days.service import head
from bulkyround.primitives import Problem
from tests import Workspace


class TestEdition(Workspace):
    def test_stale_release_rejected(self):
        # TRAP-26: a late publisher cannot advance an already replaced head.
        self.install_catalog()
        with self.assertRaisesRegex(Problem,'EDITION_ADVANCED'):
            self.desk.release({'expected':0,'aliases':self.case['aliases_next']})
        self.assertEqual(self.desk.inspect()['edition'],1)

    def test_concurrent_publishers_compare_same_head(self):
        self.install_catalog()
        def contender(target):
            try:
                return self.desk.release({'expected':1,'aliases':[{'term':'changed','target':target}]})['edition']
            except Problem as error:
                return error.code
        with ThreadPoolExecutor(2) as runners:
            observed=list(runners.map(contender,('first','second')))
        self.assertCountEqual(observed,[2,'EDITION_ADVANCED'])
        self.assertEqual([entry['sequence'] for entry in self.desk.inspect()['history']],[2,1])

    def test_restore_does_not_resurrect_withdrawal(self):
        self.install_catalog()
        follow = self.desk.stage(self.case['delta'])
        self.desk.release({'expected':1,'batch':follow['batch']})
        restored = self.desk.restore({'expected':2,'target':1})
        self.assertEqual(restored['edition'],3)
        self.assertEqual(restored['suppressed'],['archived-proof'])
        with self.desk.store.transaction() as tx:
            self.assertEqual(head(tx).tombstones,{'archived-proof':2})

    def test_new_audience_is_enforced_after_restore(self):
        self.install_catalog()
        base = self.case['feed']['rows'][0]
        shipment = self.desk.stage({'batch':'scope-update','rows':[{**base,'revision':2,'audience':['reviewer']}]})
        self.desk.release({'expected':1,'batch':shipment['batch']})
        self.desk.restore({'expected':2,'target':1})
        with self.desk.store.transaction() as tx:
            self.assertEqual(head(tx).rows['desk-a']['audience'],['reviewer'])
            self.assertEqual(head(tx,1).rows['desk-a']['audience'],['reader','reviewer'])

    def test_empty_and_overlapping_dictionary_are_rejected_atomically(self):
        self.install_catalog()
        with self.assertRaisesRegex(Problem,'EMPTY_EDITION'):
            self.desk.release({'expected':1,'aliases':self.case['aliases']})
        with self.assertRaisesRegex(Problem,'OVERLAPPING_ALIASES'):
            self.desk.release({'expected':1,'aliases':self.case['aliases']*2})
        self.assertEqual(len(self.desk.inspect()['history']),1)

    def test_older_source_change_cannot_overwrite_new_revision(self):
        self.install_catalog()
        first = self.case['feed']['rows'][0]
        self.desk.stage(self.case['delta'])
        self.desk.release({'expected':1,'batch':self.case['delta']['batch']})
        self.desk.stage({'batch':'older-feed','rows':[first]})
        with self.assertRaisesRegex(Problem,'STALE_SOURCE_REVISION'):
            self.desk.release({'expected':2,'batch':'older-feed'})
        self.assertEqual(self.desk.inspect()['edition'],2)

    def test_release_impact_carries_the_operational_catalog(self):
        release = self.install_catalog()
        self.assertIsInstance(release['impact'], dict)
        self.assertTrue(release['impact']['dispatch_capacity'])
        self.assertEqual(release['records'],self.desk.inspect()['current_records'])
