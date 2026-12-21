import pytest

from gmail_parser.corpus import GMailCorpus


class FakeCall:
    def __init__(self, result):
        self.result = result

    def execute(self):
        return self.result


class FakeMessages:
    """Stands in for ``service.users().messages()``; every listed message id
    exists, and full gets return a minimal parseable message."""

    def __init__(self, svc):
        self.svc = svc

    def list(self, userId, maxResults=100, pageToken=None, q=None, labelIds=None):
        self.svc.list_calls.append({"q": q, "maxResults": maxResults})
        ids = self.svc.query_ids if q is not None else self.svc.recent_ids
        start = int(pageToken or 0)
        page = ids[start : start + maxResults]
        response = {"messages": [{"id": i, "threadId": i} for i in page]}
        if start + maxResults < len(ids):
            response["nextPageToken"] = str(start + maxResults)
        return FakeCall(response)

    def get(self, userId, id):
        self.svc.fetched.append(id)
        return FakeCall(
            {
                "id": id,
                "labelIds": ["Label_1"],
                "internalDate": "1700000000000",
                "payload": {"headers": [], "body": {"data": ""}},
            }
        )


class FakeService:
    def __init__(self, recent_ids, query_ids):
        self.recent_ids = recent_ids
        self.query_ids = query_ids
        self.list_calls = []
        self.fetched = []

    def users(self):
        return self

    def messages(self):
        return FakeMessages(self)

    def labels(self):
        return self

    # labels().list(...) for getLabelMap
    def list(self, userId):
        return FakeCall({"labels": [{"id": "Label_1", "name": "Grandparents"}]})


def make_corpus(recent_ids=(), query_ids=()):
    corpus = GMailCorpus.__new__(GMailCorpus)
    corpus.service = FakeService(list(recent_ids), list(query_ids))
    corpus.userID = "me@example.com"
    corpus.enable_logging = False
    corpus.messages = []
    return corpus


def test_load_query_fetches_only_matches(monkeypatch):
    corpus = make_corpus(recent_ids=["r1", "r2"], query_ids=["q1", "q2", "q3"])
    monkeypatch.setattr(
        corpus, "_get_all_mail", lambda *a, **k: pytest.fail("listed all mail")
    )
    corpus.loadQuery("label:Grandparents -in:trash")
    assert [m.getId() for m in corpus.messages] == ["q1", "q2", "q3"]
    assert corpus.service.fetched == ["q1", "q2", "q3"]
    assert all(c["q"] == "label:Grandparents -in:trash" for c in corpus.service.list_calls)


def test_load_query_respects_cap():
    corpus = make_corpus(query_ids=["q%d" % i for i in range(10)])
    corpus.loadQuery("label:X", limit=4)
    assert corpus.service.fetched == ["q0", "q1", "q2", "q3"]


def test_process_with_query_uses_search(monkeypatch, tmp_path):
    corpus = make_corpus(recent_ids=["r1"], query_ids=["q1", "q2"])
    seen = {}

    def fake_process_messages(messages, rules, label_map, root, **kwargs):
        seen["ids"] = [m.getId() for m in messages]
        return {"processed": len(messages)}

    monkeypatch.setattr(
        "gmail_parser.processor.process_messages", fake_process_messages
    )
    summary = corpus.process([], str(tmp_path), query="label:Grandparents")
    assert seen["ids"] == ["q1", "q2"]
    assert summary == {"processed": 2}


def test_process_without_query_loads_recent(monkeypatch, tmp_path):
    corpus = make_corpus(recent_ids=["r%d" % i for i in range(5)], query_ids=["q1"])
    seen = {}

    def fake_process_messages(messages, rules, label_map, root, **kwargs):
        seen["ids"] = [m.getId() for m in messages]
        return {}

    monkeypatch.setattr(
        "gmail_parser.processor.process_messages", fake_process_messages
    )
    corpus.process([], str(tmp_path), num_messages=3)
    assert seen["ids"] == ["r0", "r1", "r2"]
    assert all(c["q"] is None for c in corpus.service.list_calls)
