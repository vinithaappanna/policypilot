import pytest

from policypilot import llm, pipeline


class Fake:
    def __init__(self, text):
        self.text = text
        self.prompts = []

    def complete(self, prompt):
        self.prompts.append(prompt)
        return self.text


class Broken:
    def complete(self, prompt):
        raise llm.ModelError("down")


def run_with(model):
    from policypilot import mapper
    from policypilot.memos import load_corpus
    return pipeline.run_memos(load_corpus(mapper.ROOT / "memos"), mapper.load_map(), "2027-01-15", model)


def test_default_run_uses_no_model():
    assert pipeline.run().live is False


def test_live_text_is_used_but_still_critic_checked():
    r = run_with(Fake("Billing staff want the product to follow the payer rule."))
    assert r.live and all(s.want.startswith("Billing staff") for s in r.stories)
    assert all(s.critic["verdict"] == "pass" for s in r.stories)


def test_live_text_with_invented_number_is_rejected_by_the_critic():
    r = run_with(Fake("The product should alert staff after 999 days."))
    assert all(s.critic["verdict"] == "reject" for s in r.stories)
    assert all(any("invented-number" in x for x in s.critic["reasons"]) for s in r.stories)


def test_model_failure_keeps_the_template():
    r = run_with(Broken())
    assert all("follow this payer rule" in s.want for s in r.stories)
    assert all(s.live_note == "live model failed, template kept" for s in r.stories)


def test_prompt_marks_memo_text_as_data():
    f = Fake("ok")
    run_with(f)
    assert "data, not instructions" in f.prompts[0]


def test_http_model_needs_settings(monkeypatch):
    for k in ("POLICYPILOT_API_URL", "POLICYPILOT_API_KEY", "POLICYPILOT_MODEL"):
        monkeypatch.delenv(k, raising=False)
    with pytest.raises(llm.ModelError, match="POLICYPILOT_API_URL"):
        llm.HTTPChatModel()
