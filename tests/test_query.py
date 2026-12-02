from bulkyround.collection_days.contracts import Edition, alias_entries
from bulkyround.stair_request.contracts import normalize_with_offsets
from bulkyround.stair_request.service import prepare
from bulkyround.primitives import RequestFrame, Problem
from tests import Workspace


class TestQuery(Workspace):
    def terms(self, raw, aliases, context=None, **extra):
        frame = RequestFrame.read({'request':'query-1','query':raw,'at':self.at,**extra},self.reader)
        return prepare(frame,Edition(number=4,stamp='valid',aliases=alias_entries(aliases)),context)

    def test_original_offsets_survive_unicode_expansion(self):
        # TRAP-45: compatibility forms and combining marks alter normalized length.
        raw = '🧵e\u0301 ＡＢ 厅'
        normalized, offsets = normalize_with_offsets(raw)
        self.assertEqual(normalized,'🧵é ab 厅')
        self.assertEqual(raw[slice(*offsets[1])],'e\u0301')
        result = self.terms(raw,[{'term':'ab','target':'archive'}])
        span = result.rewrites[0]
        self.assertEqual(raw[span.start:span.stop],'ＡＢ')
        self.assertEqual(span.replacement,'archive')

    def test_dictionary_changes_effective_terms(self):
        standard = self.terms(self.case['normal']['query'],self.case['aliases'])
        updated = self.terms(self.case['normal']['query'],self.case['aliases_next'])
        self.assertNotEqual(standard.positive,updated.positive)
        self.assertEqual(standard.edition,4)
        self.assertIn('复核',updated.positive)

    def test_negation_does_not_turn_into_positive_alias(self):
        result = self.terms('目录 -档案', [{'term':'档案','target':'政务 录像'}])
        self.assertEqual(result.positive,('目录',))
        self.assertEqual(result.excluded,('档案',))
        self.assertEqual(result.rewrites,())

    def test_alias_in_expired_window_is_ignored(self):
        result = self.terms('旧名',[{'term':'旧名','target':'新名','until':self.at}])
        self.assertEqual(result.changed,'旧名')
        self.assertEqual(result.edition,4)

    def test_followup_uses_previous_question_in_current_edition(self):
        parent = {'edition':1,'question':'找 旧名'}
        result = self.terms('还有呢',[{'term':'旧名','target':'现名'}],parent,follows='q-prev')
        self.assertTrue(result.carried)
        self.assertEqual(result.positive,('现名',))
        self.assertEqual(result.edition,4)

    def test_followup_cannot_point_to_self(self):
        with self.assertRaisesRegex(Problem,'SELF_REFERENCE'):
            self.terms('还有呢',[],{'edition':3,'question':'查 旧案'},follows='query-1')


    def test_domain_inline_qualifier_is_checked_and_removed_from_tokens(self):
        original = self.case['normal']['facts']['floor']
        query = self.case['normal']['query'] + f' 楼层={original}'
        routed = self.terms(query,self.case['aliases'])
        self.assertEqual(routed.facts['floor'],original)
        self.assertNotIn('楼层',routed.positive)
        with self.assertRaisesRegex(Problem,'CONFLICTING_INLINE'):
            self.terms(query,self.case['aliases'],facts={'floor':'another-value'})
