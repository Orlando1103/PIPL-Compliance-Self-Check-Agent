import copy
import unittest
from pipl.analysis import analyze, normalize_activity
from pipl.prompts import EXTRACT
from pipl.retrieval import Library

SCENE='王某首次安装应用时允许使用微信好友关系。卸载后重新安装时，他拒绝开放好友等信息。应用仍向他显示微信好友浏览信息。'
SENTENCES=SCENE.split('。')


class EvidenceContext(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lib=Library()

    def activity(self):
        return normalize_activity(dict(quote=SENTENCES[2]+'。',action='使用',
            transmitted_attribute=dict(value='微信好友浏览信息',quote=SENTENCES[2]+'。'),
            consent_form=dict(value='拒绝开放',quote=SENTENCES[1]+'。')),SCENE,self.lib)

    def test_b1_complete_evidence_recovers_article15(self):
        a=self.activity(); audit={}
        docs=self.lib.evidence(a,scene=SCENE,audit=audit)
        self.assertTrue(any(d['article']==15 for d in docs))
        self.assertIn(SENTENCES[1]+'。',audit['query'])
        self.assertIn('个人有权撤回其同意',audit['expanded_query'])
        self.assertLess(audit['query'].index(SENTENCES[1]),audit['query'].index(SENTENCES[2]))
        self.assertEqual(audit['source_spans'].count(SENTENCES[2]+'。'),1)
        self.assertEqual(audit['candidates'],docs)

    def run_activity(self, activity, invalid=False):
        def call(prompt,payload):
            if prompt.startswith(EXTRACT):return dict(activities=[copy.deepcopy(activity)])
            ids=[d['id'] for d in payload['candidates'] if d['article']==15]
            self.assertTrue(ids)
            chosen='invented' if invalid else ids[0]
            return dict(checks=[dict(issue='授权变化',status='信息不足',reason='需核实',
                facts=[SENTENCES[1]+'。'],ids=[chosen],question='拒绝的范围？')],
                perspectives=[dict(role=r,basis='参与方',evidence=SENTENCES[2]+'。',
                    risk='待核实',action='核对授权',ids=[chosen]) for r in ('用户','平台')])
        return analyze(self.lib,SCENE,call)

    def test_b2_sentence_links_and_full_trace(self):
        a=dict(quote='S3',action='使用',context_evidence=[
            dict(sentence_id='S2',relation='prior_state',description='同一用户在继续显示之前拒绝开放')])
        row=self.run_activity(a)[0]
        self.assertEqual(row['ci']['context_evidence'][0]['quote'],SENTENCES[1]+'。')
        self.assertEqual({s['id'] for s in row['ci']['evidence_sentences']},{'S2','S3'})
        for sentence in row['ci']['evidence_sentences']:
            self.assertEqual(SCENE[sentence['start']:sentence['end']],sentence['text'])
        trace=row['analysis_trace']
        self.assertTrue(trace['extraction_attempts'])
        self.assertEqual(len(trace['judgment_attempts']),1)
        self.assertEqual(trace['final_cited_ids'],row['checks'][0]['ids'])
        self.assertTrue(trace['uncited_candidate_ids'])

    def test_invalid_sentence_id_is_not_silently_used(self):
        a=dict(quote='S3',action='使用',context_evidence=[
            dict(sentence_id='S999',relation='condition',description='条件')])
        rows=analyze(self.lib,SCENE,lambda *args:dict(activities=[a]))
        self.assertTrue(rows[0]['pending'])
        self.assertIn('sentence_id',rows[0]['pending'])
        self.assertTrue(rows[0]['analysis_trace']['extraction_attempts'])

    def test_conflicting_quote_and_id_rejected(self):
        a=dict(quote='S3',action='使用',context_evidence=[
            dict(sentence_id='S2',quote=SENTENCES[0]+'。',relation='condition',description='条件')])
        rows=analyze(self.lib,SCENE,lambda *args:dict(activities=[a]))
        self.assertIn('编号与原句不一致',rows[0]['pending'])

    def test_rejected_citations_survive_in_failure_trace(self):
        rows=self.run_activity(self.activity(),invalid=True)
        trace=rows[0]['analysis_trace']
        self.assertEqual(len(trace['judgment_attempts']),2)
        self.assertIn('引用 ID',trace['judgment_attempts'][0]['rejected_checks'][0]['reason'])
        self.assertEqual(trace['final_cited_ids'],[])
        self.assertTrue(any(d['article']==15 for d in trace['candidates']))

    def test_no_unlinked_background_added(self):
        a=normalize_activity(dict(quote=SENTENCES[2]+'。',action='使用'),SCENE,self.lib)
        audit={};self.lib.evidence(a,scene=SCENE,audit=audit)
        self.assertNotIn(SENTENCES[1],audit['query'])
        self.assertNotIn('context_evidence',a)

    def test_unsupported_relation_rejected(self):
        with self.assertRaisesRegex(ValueError,'relation'):
            normalize_activity(dict(quote=SENTENCES[2]+'。',action='使用',context_evidence=[
                dict(quote=SENTENCES[1]+'。',relation='legal_conclusion',description='已违法')]),SCENE,self.lib)
