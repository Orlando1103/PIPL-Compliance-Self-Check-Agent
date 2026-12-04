"""Explicit semantic analysis using PIPL articles as local concept dimensions."""
from collections import Counter, defaultdict
import math


class ArticleVectors:
    def __init__(self, units, tokenize):
        self.tokenize = tokenize
        articles = defaultdict(Counter)
        texts = {}
        for key, node in units.items():
            article = node["attributes"]["article_no"]
            articles[article].update(tokenize(node["text"]))
            texts[key] = node["attributes"]["full_specification"]

        df = Counter()
        for words in articles.values():
            df.update(words.keys())
        self.axes = defaultdict(list)
        for article, words in articles.items():
            weights = {word: (1 + math.log(tf)) * math.log((1 + len(articles)) / df[word])
                       for word, tf in words.items()}
            norm = math.sqrt(sum(w*w for w in weights.values())) or 1
            for word, w in weights.items():
                self.axes[word].append((article, w/norm))
        self.documents = {key: self.encode(text) for key, text in texts.items()}

    def encode(self, text):
        vector = Counter()
        for word, tf in Counter(self.tokenize(text)).items():
            for axis, weight in self.axes.get(word, ()):
                vector[axis] += (1 + math.log(tf)) * weight
        norm = math.sqrt(sum(w*w for w in vector.values())) or 1
        return {axis: w/norm for axis,w in vector.items()}

    def scores(self, text, candidates):
        query = self.encode(text)
        if not query:
            return {}
        return {key:sum(w * query.get(axis, 0) for axis,w in self.documents[key].items())
                for key in candidates}
