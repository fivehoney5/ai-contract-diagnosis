import unittest

from ai.corpus_search import COLLECTIONS, KNOWLEDGE_BASE, _read_records
from ai.runtime_retrieval import TOPICS, evidence_for, make_retriever


class TopicSources(unittest.TestCase):
    def test_approved_sources_are_present_and_reachable_locally(self):
        records = {kind: {r.id: r for r in _read_records(KNOWLEDGE_BASE, kind)}
                   for kind in COLLECTIONS}
        retrieve = make_retriever()
        for topic, rules in TOPICS.items():
            with self.subTest(topic=topic):
                allowed = {}
                for kind, _, summaries in rules:
                    for key in summaries:
                        record = records[kind][key]
                        self.assertTrue(record.text.strip())
                        self.assertTrue(record.url.startswith("https://"))
                        allowed[key] = record
                citations = evidence_for(topic, retrieve)
                self.assertTrue(citations)
                for citation in citations:
                    self.assertEqual(citation["url"], allowed[citation["id"]].url)
                    self.assertTrue(citation["summary"].strip())
