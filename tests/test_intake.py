from copy import deepcopy

from bulkyround.truck_feed.contracts import Listing
from bulkyround.truck_feed.service import get, register
from bulkyround.domain import FIELD_RULES, MARKET
from bulkyround.primitives import Problem
from tests import Workspace


class TestIntake(Workspace):
    def stage(self, rows, batch='dock-in'):
        with self.desk.store.transaction(write=True) as conn:
            return register(conn,{'batch':batch,'rows':rows},FIELD_RULES,MARKET)

    def test_structured_attributes_preserved(self):
        raw = self.case['feed']['rows'][0]
        result = Listing.read(raw, MARKET)
        self.assertEqual(result.key,'desk-a')
        self.assertEqual(result.fields,raw['fields'])
        self.assertEqual(result.envelope()['audience'], ['reader','reviewer'])

    def test_conflicting_source_revision(self):
        # TRAP-14: duplicate revision with different contents quarantines the key.
        first = self.case['feed']['rows'][0]
        incoming = [first,{**first,'label':'来源不一致'},self.case['feed']['rows'][1]]
        report = self.stage(incoming)
        self.assertEqual(report['accepted'],1)
        self.assertEqual([note['line'] for note in report['quarantine']],[1,2])
        self.assertTrue(all(note['key']=='desk-a' for note in report['quarantine']))

    def test_required_attribute_missing(self):
        original = deepcopy(self.case['feed']['rows'][0])
        missing = next(iter(original['fields']))
        del original['fields'][missing]
        evidence = self.stage([original])
        self.assertEqual(evidence['accepted'],0)
        self.assertEqual(evidence['quarantine'],[{'line':1,'error':'ATTRIBUTE_MISSING','field':missing}])

    def test_repeat_and_identifier_collision(self):
        first = self.case['feed']['rows'][0]
        self.assertFalse(self.stage([first])['replayed'])
        self.assertTrue(self.stage([first])['replayed'])
        with self.assertRaisesRegex(Problem,'IMPORT_ID_CONFLICT'):
            self.stage([{**first,'label':'不同的行'}])
        with self.desk.store.transaction() as connection:
            self.assertEqual(get(connection,'dock-in')['rows'][0]['label'],first['label'])

    def test_latest_wins_regardless_of_delivery_order(self):
        item = self.case['feed']['rows'][0]
        changed = {**item,'revision':2}
        self.assertEqual(self.stage([item,changed],'first')['accepted'],1)
        self.assertEqual(self.stage([changed,item],'second')['accepted'],1)
        with self.desk.store.transaction() as tx:
            self.assertEqual(get(tx,'first')['rows'],get(tx,'second')['rows'])
            self.assertEqual(get(tx,'second')['rows'][0]['revision'],2)

    def test_unusable_supplier_row_is_isolated(self):
        reply = self.stage(self.case['feed']['rows'])
        self.assertEqual(reply['accepted'],6)
        self.assertEqual([entry['line'] for entry in reply['quarantine']],[7,8,9,10])
        self.assertEqual(reply['quarantine'][1]['error'],'FOREIGN_MARKET')
