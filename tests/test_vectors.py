import unittest
from pipl.ranking import terms
from pipl.vectors import ArticleVectors


class VectorRetrieval(unittest.TestCase):
    def test_indirect_match_and_candidate_boundary(self):
        texts=[("a",1,"病历"),("b",1,"医疗健康"),("c",2,"转委托")]
        units={i:{"text":text,"attributes":{"article_no":article,"full_specification":text}}
               for i,article,text in texts}
        index=ArticleVectors(units,terms)
        self.assertFalse(set(terms("病历")) & set(terms("医疗健康")))
        scores=index.scores("病历",["b","c"])
        self.assertEqual(set(scores),{"b","c"})
        self.assertGreater(scores["b"],scores["c"])
        self.assertEqual(index.scores("zzz",units),{})
