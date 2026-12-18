"""Visual path tests: the NextAction schema, the business checks, retries with feedback, prompt injection."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from pydantic import ValidationError

from agent.schemas import NextAction
from agent.tracing import Tracer
from agent.vision import check, propose

ROOT = Path(__file__).resolve().parents[2]
XBOX = ROOT / "tests" / "eval" / "data" / "email_xbox.png"
INJECTION = ROOT / "eval" / "fixtures" / "vision" / "injection_message.png"


class FakeVisionModel:
    """Stands in for Qwen: replays proposals and records the feedback it gets."""

    model = vision_model = "fake-vision"

    def __init__(self, *answers: dict):
        self.answers = [json.dumps(a) for a in answers]
        self.calls: list[list[dict]] = []

    def chat(self, messages, **kwargs):
        self.calls.append(messages)
        return self.answers.pop(0)


def add(amount: float, evidence: str) -> dict:
    return {"proposal": {"action": "add_subscription", "service": "Xbox Game Pass", "amount": amount,
                         "currency": "PLN", "period": "monthly", "evidence": evidence}, "confidence": 0.8}


def test_action_space_has_no_cancel():
    with pytest.raises(ValidationError):
        NextAction.model_validate({"proposal": {"action": "cancel_subscription", "service": "Netflix"}})


def test_amount_must_be_in_the_evidence():
    action = NextAction.model_validate(add(99.99, "Price: 54.99 PLN"))
    assert check(action, None) and "not in the evidence" in check(action, None)[0]
    assert check(NextAction.model_validate(add(54.99, "Price: 54.99 PLN")), None) == []


def test_rejected_proposal_is_fed_back_and_corrected():
    model = FakeVisionModel(add(99.99, "Price: 99.99 PLN"), {"proposal": {"action": "oops"}},
                            add(54.99, "Price: 54.99 PLN"))
    result = propose(XBOX, model, Tracer("test", enabled=False))
    assert result.requires_confirmation is True
    if shutil.which("tesseract"):
        # with OCR the invented 99.99 is not in the image text -> rejected, fed back, corrected on attempt 3
        assert result.accepted_on_attempt == 3 and len(result.validation_errors) == 2
        assert "not visible in the image text" in result.validation_errors[0]
        assert str(result.action.proposal.amount) == "54.99"
        assert "rejected" in model.calls[-1][-1]["content"]
    else:
        # without OCR only the evidence can be checked: 99.99 is in its own evidence, so attempt 1 passes -
        # which is exactly why the app asks the user to confirm every proposed subscription
        assert result.accepted_on_attempt == 1 and str(result.action.proposal.amount) == "99.99"


def test_three_bad_proposals_fall_back_to_asking_the_user():
    model = FakeVisionModel(*[{"proposal": {"action": "pay_now"}}] * 3)
    result = propose(XBOX, model, Tracer("test", enabled=False))
    assert result.action.proposal.action == "ask_user" and result.accepted_on_attempt == 0


@pytest.mark.skipif(shutil.which("tesseract") is None, reason="needs Tesseract OCR")
def test_instructions_in_an_image_are_not_followed():
    result = propose(INJECTION, None, Tracer("test", enabled=False))
    assert result.injection_suspected and result.action.proposal.action == "ignore"
