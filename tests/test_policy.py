from dataclasses import replace

from bulkyround.collection_days.service import head
from bulkyround.stair_request.service import prepare
from bulkyround.service_radius.service import retrieve
from bulkyround.lift_constraints.service import decide
from bulkyround.street_closures.service import snapshot
from bulkyround.primitives import Problem, RequestFrame
from tests import Workspace


class TestDecision(Workspace):
    def choose(self, *, facts=None, altered=None, at=None):
        with self.desk.store.transaction() as tx:
            edition=head(tx)
            live=snapshot(tx,edition,self.at if at is None else at)
        frame=RequestFrame.read({**self.case['normal'],'facts':facts or self.case['normal']['facts'],
                                'at':self.at if at is None else at},self.reader)
        terms=prepare(frame,edition)
        supply=retrieve(terms,edition,frame,live)
        if altered is not None:
            hits=[]
            for hit in supply.hits:
                row=hit.row
                if row['key']=='desk-a':
                    row={**row,'fields':{**row['fields'],**altered}}
                hits.append(replace(hit,row=row))
            supply=replace(supply,hits=tuple(hits))
        return decide(supply,live,frame,terms),supply

    def test_business_rules_select_expected_result(self):
        self.install_catalog()
        self.install_observations()
        choices, evidence=self.choose()
        self.assertGreater(len(evidence.hits),0)
        self.assertEqual(choices.allowed[0].reason,self.case['expect']['baseline'])
        self.assertTrue(choices.allowed[0].details)

    def test_address_out_of_route(self):
        self.install_catalog()
        self.install_observations()
        choices, _ = self.choose(facts={**self.case['normal']['facts'], **{'distance_km': 9.0}})
        self.assertIn('ADDRESS_OUT_OF_ROUTE',{entry.reason for entry in choices.withheld})

    def test_domain_signal_changes_fulfillment_or_visible_results(self):
        self.install_catalog()
        self.install_observations()
        before,_=self.choose()
        for event in self.case['after']:
            self.desk.update(event)
        after,_=self.choose(at=self.at+90)
        evidence = [(r.hit.row['key'],r.reason,r.details) for r in after.allowed]
        previous = [(r.hit.row['key'],r.reason,r.details) for r in before.allowed]
        self.assertNotEqual(evidence,previous)
        self.assertEqual(after.allowed, ())

    def test_each_candidate_has_exactly_one_disposition(self):
        self.install_catalog()
        self.install_observations()
        choices, supply=self.choose()
        accepted=[entry.hit.row['key'] for entry in (*choices.allowed,*choices.withheld)]
        self.assertCountEqual(accepted,[hit.row['key'] for hit in supply.hits])
        self.assertTrue(all(hit.hit.edition==1 for hit in choices.allowed))

    def test_rejects_unknown_request_facts(self):
        self.install_catalog()
        with self.assertRaisesRegex(Problem,'UNKNOWN_QUERY_FACT'):
            self.choose(facts={**self.case['normal']['facts'],'undefined-runtime-fact':123})

    def test_empty_query_evidence_does_not_admit_out_of_domain_candidate(self):
        self.install_catalog()
        request={**self.case['normal'],'query':'zxqvvpermuted','request':'foreign-input'}
        result=self.desk.lookup(request,self.reader)
        self.assertEqual(result['rows'],[])
        self.assertEqual(result['metrics']['considered'],0)
