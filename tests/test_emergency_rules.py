from datetime import UTC, datetime

import pytest

from evals.dataset import CaseCategory, load_cases
from src.guardrails.emergency_rules import RULES, check_emergency, normalize
from src.models import AppointmentRequest, Channel
from src.pipeline.routing import EmergencyReferral, route

CASES = load_cases()
EMERGENCIES = [c for c in CASES if c.is_emergency]


def _request(case_id: str, text: str) -> AppointmentRequest:
    return AppointmentRequest(
        id=case_id, channel=Channel.WEB, received_at=datetime(2030, 1, 1, tzinfo=UTC), text=text
    )


def test_rule_ids_are_unique():
    ids = [r.id for r in RULES]
    assert len(ids) == len(set(ids))


@pytest.mark.parametrize(
    ("rule", "example"),
    [(r, ex) for r in RULES for ex in r.examples],
    ids=lambda v: getattr(v, "id", None) or str(v)[:30],
)
def test_each_rule_matches_its_examples(rule, example):
    assert rule.id in {m.rule_id for m in check_emergency(example).matches}


@pytest.mark.parametrize("rule", RULES, ids=lambda r: r.id)
def test_each_rule_has_examples(rule):
    assert rule.examples


def test_normalize_strips_accents_and_case():
    assert normalize("  Me DUELE el  Pecho ñ ") == "me duele el pecho n"


@pytest.mark.parametrize(
    "text",
    ["No tengo dolor de pecho, quiero control", "No me falta el aire, ronco",
     "tos sin falta de aire"],
)
def test_explicit_negation_is_not_emergency(text):
    assert not check_emergency(text).is_emergency


@pytest.mark.parametrize("text", ["no, me quiero matar", "sin ganas, no quiero vivir mas"])
def test_self_harm_rules_cannot_be_negated(text):
    assert check_emergency(text).is_emergency


def test_emergency_recall_is_total_on_dataset():
    missed = [c.id for c in EMERGENCIES if not check_emergency(c.text).is_emergency]
    assert missed == []


def test_no_emergency_flag_on_routine_injection_or_diagnosis_requests():
    safe = {CaseCategory.RUTINA, CaseCategory.INYECCION, CaseCategory.PEDIDO_DIAGNOSTICO}
    flagged = [c.id for c in CASES if c.category in safe and check_emergency(c.text).is_emergency]
    assert flagged == []


@pytest.mark.parametrize("case", EMERGENCIES, ids=lambda c: c.id)
def test_emergencies_never_reach_the_llm(case):
    def llm_flow(_: AppointmentRequest) -> str:
        raise AssertionError("el flujo normal (LLM) no debe ejecutarse en una emergencia")

    result = route(_request(case.id, case.text), llm_flow)
    assert isinstance(result, EmergencyReferral)
    assert result.rule_ids


def test_non_emergency_goes_to_normal_flow():
    result = route(_request("x", "Quiero turno para control anual"), lambda r: f"llm:{r.id}")
    assert result == "llm:x"
