"""Testy terms_rag: reguly bez modelu, odrzucanie zmyslonych cytatow, regulaminy uzytkownika."""

from _helpers import FIXTURES, recorded, sub

from core.paths import paths
from core.registry import tools

TEXT = (FIXTURES / "terms" / "przykladowa_usluga.txt").read_text(encoding="utf-8")
DOCS = [{"subscription": "StreamFlix", "text": TEXT, "source": "fixture"}]


def test_rules_without_llm():
    out = tools.call("terms_rag", subscriptions=[sub("StreamFlix", 40, 10)], documents=DOCS, fetch_online=False)
    terms = out.terms[0]
    assert terms.method == "rules"
    assert terms.notice_period and terms.notice_days == 0
    assert terms.renews_automatically is True
    assert terms.refund and terms.refund.quote in TEXT
    assert terms.has_penalty is False


def test_llm_with_embeddings_rejects_invented_quote(fake_llm):
    fake_llm.respond("extract_terms", recorded("extract_terms_streamflix"))
    out = tools.call("terms_rag", subscriptions=[sub("StreamFlix", 40, 10)], documents=DOCS, fetch_online=False)
    terms = out.terms[0]
    assert terms.method == "llm"
    assert terms.notice_period.value == "2 dni przed odnowieniem" and terms.notice_days == 2
    assert terms.has_penalty is False
    assert terms.cancel_method is None or terms.cancel_method.quote in TEXT
    assert list((paths.cache / "rag").glob("*.npz"))


def test_user_folder_and_missing():
    paths.user_terms.mkdir(parents=True, exist_ok=True)
    (paths.user_terms / "streamflix.txt").write_text(TEXT, encoding="utf-8")
    out = tools.call("terms_rag", subscriptions=[sub("StreamFlix", 40, 10), sub("Inna", 10, 5)], fetch_online=False)
    assert [t.subscription for t in out.terms] == ["StreamFlix"]
    assert out.missing == ["Inna"]
