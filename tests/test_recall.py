from dataclasses import replace

from bulkyround.collection_days.service import head
from bulkyround.stair_request.service import prepare
from bulkyround.service_radius.postings import rank_fuse
from bulkyround.service_radius.service import retrieve
from bulkyround.street_closures.contracts import LiveView, Signal
from bulkyround.primitives import Problem, RequestFrame
from tests import Workspace


class TestRecall(Workspace):
    def search(self, *, state=None, at=None, query=None):
        with self.desk.store.transaction() as tx:
            current = head(tx)
        request = {**self.case['normal'],'at':self.at if at is None else at}
        if query is not None:
            request['query'] = query
        frame = RequestFrame.read(request,self.reader)
        terms = prepare(frame,current)
        health = LiveView(current.number,1,state or {})
        return retrieve(terms,current,frame,health)

    def test_rank_fusion_is_invariant_under_channel_scaling(self):
        # TRAP-50: unrelated scales must not swamp the other retrieval path.
        raw = {'lex':{'first':2,'second':1},'metadata':{'second':500,'first':2}}
        expected = rank_fuse(raw,20)
        scaled = {**raw,'metadata':{'second':500_000_000,'first':2_000_000}}
        self.assertEqual(rank_fuse(scaled,20),expected)
        self.assertAlmostEqual(expected['first'][0],1/29+1/30)
        self.assertEqual(expected['first'][1],('lex','metadata'))

    def test_all_masked_returns_empty(self):
        # TRAP-35: an empty authorized set cannot cause an invalid score or ranking.
        self.install_catalog()
        live={row['key']:Signal(blocked=True) for row in self.case['feed']['rows']}
        results = self.search(state=live)
        self.assertEqual(results.hits,())
        self.assertEqual(results.pool_size,0)
        self.assertEqual(sum(results.route_counts.values()),0)

    def test_protected_documents_absent_from_retrieval(self):
        self.install_catalog()
        candidates=self.search().hits
        self.assertIn('desk-a',{hit.row['key'] for hit in candidates})
        self.assertTrue(all(hit.row['key']!='restricted-proof' for hit in candidates))
        self.assertTrue(all(hit.edition==1 for hit in candidates))

    def test_expiry_is_half_open(self):
        # TRAP-23: the end boundary belongs to the following interval.
        self.install_catalog()
        row=self.case['feed']['rows'][0]
        self.assertIn('desk-a',{hit.row['key'] for hit in self.search(at=row['closes']-1).hits})
        self.assertNotIn('desk-a',{hit.row['key'] for hit in self.search(at=row['closes']).hits})

    def test_exclusion_applies_to_every_channel(self):
        self.install_catalog()
        term=self.case['feed']['rows'][0]['tags'][0]
        result=self.search(query=self.case['normal']['query']+' -'+term)
        self.assertEqual(result.hits,())

    def test_retrieval_is_version_bound(self):
        self.install_catalog()
        with self.desk.store.transaction() as tx:
            catalog=head(tx)
        frame=RequestFrame.read(self.case['normal'],self.reader)
        terms=replace(prepare(frame,catalog),stamp='outdated')
        with self.assertRaisesRegex(Problem,'RETRIEVAL_VERSION_CHANGED'):
            retrieve(terms,catalog,frame,LiveView(catalog.number,0,{}))
