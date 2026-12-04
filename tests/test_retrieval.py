import unittest

from evaluation.retrieval_eval import CASES, legacy, probe_scores, score
from pipl.retrieval import Library


class RetrievalRegression(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lib = Library()

    def test_ranked_units_and_article_coverage(self):
        baseline = score(legacy(self.lib))
        current = score(self.lib.search)
        self.assertEqual(len(current),len(CASES))
        self.assertGreater(sum(r[1] for r in current),sum(r[1] for r in baseline))
        for label,_,_,articles in current:
            with self.subTest(label=label):
                self.assertEqual(len(articles),7)

    def test_activity_probes(self):
        for name,_,(rank,coverage) in probe_scores(self.lib):
            with self.subTest(name=name):
                self.assertGreater(rank,0)
                self.assertEqual(coverage,1)

    def test_tree_navigation(self):
        self.assertIn("pipl_2021.art45.p2.u1",self.lib.descendants["pipl_2021.ch4"])
        self.assertEqual(self.lib.search("  "),[])
        self.assertEqual(self.lib.search("转委托",0),[])
