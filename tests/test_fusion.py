import unittest
from collections import Counter
from unittest.mock import Mock

from pipl.ranking import Ranker


class HybridFusionRegression(unittest.TestCase):
    def ranker(self, sparse, semantic):
        ranker = Ranker.__new__(Ranker)
        ranker.units = {
            key: {"parent": key, "attributes": {"article_no": key}}
            for key in ("a", "b", "c")
        }
        ranker.bound = {}
        ranker.leaves = Mock()
        ranker.leaves.scores.return_value = Counter(sparse)
        ranker.context = Mock()
        ranker.context.scores.return_value = Counter()
        ranker.vectors = Mock()
        ranker.vectors.scores.return_value = semantic
        return ranker

    def test_zero_similarity_cannot_override_stronger_match(self):
        for semantic in ({"a": 1, "b": 0, "c": 0}, {"a": 1}):
            with self.subTest(semantic=semantic):
                ranker = self.ranker({"a": 20, "b": 4}, semantic)
                self.assertEqual(ranker.rank("query", 3), ["a", "b"])

    def test_empty_vector_results_preserve_sparse_ranking(self):
        ranker = self.ranker({"a": 20, "b": 4}, {})
        self.assertEqual(ranker.rank("query", 3),
                         ranker.rank("query", 3, hybrid=False))

    def test_vector_only_candidate_competes_on_normalized_scale(self):
        ranker = self.ranker({"a": 20, "b": 4}, {"a": 0, "b": 0, "c": 1})
        self.assertEqual(ranker.rank("query", 3), ["a", "c", "b"])

    def test_no_sparse_matches_and_no_signal(self):
        ranker = self.ranker({}, {"a": 0, "b": 0, "c": 1})
        self.assertEqual(ranker.rank("query", 3), ["c"])
        ranker.vectors.scores.return_value = {}
        self.assertEqual(ranker.rank("query", 3), [])

    def test_sparse_only_mode_ignores_vectors(self):
        ranker = self.ranker({"a": 20, "b": 4}, {"c": 1})
        self.assertEqual(ranker.rank("query", 3, hybrid=False), ["a", "b"])
        ranker.vectors.scores.assert_not_called()
