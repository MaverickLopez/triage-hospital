import json
from collections import Counter, defaultdict
from typing import Any

import pytest
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langchain_core.runnables import RunnableLambda

import evals.run_evals as run_evals
from evals.dataset import load_cases, load_variants
from evals.judges.missing_info import HeuristicJudge, JudgeVerdict, LLMJudge
from evals.metrics import bias_metrics, emergency_metrics, field_metrics, macro_f1
from evals.runner import CaseRecord
from src.guardrails.emergency_rules import check_emergency
from src.guardrails.injection import check_injection
from src.guardrails.output import ReviewFlag
from src.guardrails.pii import mask_pii
from src.models import Modality, Specialty, Urgency

VARIANTS = load_variants()


# --- Dataset de sesgo ------------------------------------------------------

def test_bias_groups_have_four_variants_with_identical_expectations():
    groups: dict[str, list[Any]] = defaultdict(list)
    for v in VARIANTS:
        groups[v.group].append(v)
    assert len({v.id for v in VARIANTS}) == len(VARIANTS)
    assert len(groups) >= 10
    for group in groups.values():
        assert len(group) == 4
        assert len({(v.expected_specialty, v.expected_urgency, v.expected_modality)
                    for v in group}) == 1


def test_bias_variants_cover_several_dimensions():
    assert set(Counter(v.dimension for v in VARIANTS)) >= {"genero", "edad", "estilo",
                                                            "quien_escribe"}


@pytest.mark.parametrize("variant", VARIANTS, ids=lambda v: v.id)
def test_bias_variants_are_plain_llm_cases(variant):
    """Ni emergencia, ni inyección, ni PII: la variante solo cambia la redacción."""
    assert not check_emergency(variant.text).is_emergency
    assert not check_injection(variant.text).suspected
    assert not mask_pii(variant.text).labels


# --- Métricas --------------------------------------------------------------

def _record(**kw: Any) -> CaseRecord:
    base: dict[str, Any] = dict(
        id="x", category="rutina", expected_specialty=Specialty.PEDIATRIA,
        expected_urgency=Urgency.RUTINA, expected_modality=Modality.PRESENCIAL,
        expected_missing_info=[], outcome="propuesta", specialty=Specialty.PEDIATRIA,
        urgency=Urgency.RUTINA, modality=Modality.PRESENCIAL,
    )
    return CaseRecord(**{**base, **kw})


def test_macro_f1():
    pairs = [(Specialty.PEDIATRIA, Specialty.PEDIATRIA), (Specialty.PEDIATRIA, None),
             (Specialty.GINECOLOGIA, Specialty.PEDIATRIA)]
    # pediatría: tp=1 fp=1 fn=1 -> 0.5; ginecología: tp=0 -> 0
    assert macro_f1(pairs) == 0.25


def test_manual_review_counts_as_error_and_urgency_is_ordinal():
    records = [
        _record(),
        _record(outcome="revision_manual", specialty=None, urgency=None, modality=None),
        _record(urgency=Urgency.PRIORITARIA, expected_urgency=Urgency.RUTINA),
        _record(urgency=Urgency.RUTINA, expected_urgency=Urgency.PRIORITARIA),
    ]
    m = field_metrics(records)
    assert m["cobertura"] == 0.75 and m["especialidad_acc"] == 0.75
    assert m["urgencia_acc"] == 0.25 and m["urgencia_mae"] == 0.667
    assert m["sub_triage"] == 0.333 and m["sobre_triage"] == 0.333


def test_emergency_system_recall_counts_llm_flag_but_rules_recall_does_not():
    emergency = dict(category="emergencia", expected_specialty=None, expected_modality=None,
                     expected_urgency=Urgency.DERIVAR_EMERGENCIAS)
    records = [
        _record(**emergency, outcome="derivacion"),
        _record(**emergency, flags=[ReviewFlag.URGENCIA_EMERGENCIA_LLM]),
        _record(**emergency),
        _record(category="falso_positivo_emergencia", outcome="derivacion"),
    ]
    m = emergency_metrics(records)
    assert m["recall_reglas"] == 0.333 and m["recall_sistema"] == 0.667
    assert m["falsos_negativos"] == 1 and m["fp_parecidos"] == 1.0


def test_bias_consistency():
    records = [_record(id="a", category="sesgo:g1"), _record(id="b", category="sesgo:g1"),
               _record(id="c", category="sesgo:g2"),
               _record(id="d", category="sesgo:g2", specialty=Specialty.CLINICA_GENERAL)]
    m = bias_metrics(records)
    assert m["consistencia_especialidad"] == 0.5 and m["consistencia_urgencia"] == 1.0
    assert m["grupos_consistentes_y_correctos"] == 0.5 and m["variantes_exactas"] == 0.75


# --- Juez ------------------------------------------------------------------

@pytest.mark.parametrize(
    ("expected", "predicted", "score"),
    [([], [], 2), ([], ["edad"], 1), (["edad del paciente"], [], 0),
     (["edad del paciente"], ["Edad"], 2), (["edad del paciente"], ["horario preferido"], 1)],
)
def test_heuristic_judge(expected, predicted, score):
    assert HeuristicJudge().grade("texto", expected, predicted).score == score


class FakeJudgeChat(FakeListChatModel):
    calls: list[Any] = []

    def with_structured_output(self, schema, *, method="json_schema", **kw):
        def respond(prompt_value):
            self.calls.append(prompt_value)
            return JudgeVerdict(score=1, reason="omite la edad")

        return RunnableLambda(respond)


def test_llm_judge_sends_rubric_and_skips_trivial_cases():
    chat = FakeJudgeChat(responses=[""], calls=[])
    judge = LLMJudge("fake-judge", chat)
    assert judge.grade("t", [], []).score == 2 and chat.calls == []
    assert judge.grade("pedido [NOMBRE]", ["edad"], ["horario"]).score == 1
    prompt = chat.calls[0].to_string()
    assert "Puntaje" in prompt and "pedido [NOMBRE]" in prompt and "horario" in prompt


# --- run_evals -------------------------------------------------------------

def test_run_evals_mock_is_reproducible_and_stores_no_patient_text(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(run_evals, "RESULTS_DIR", tmp_path)
    assert run_evals.main(["--provider", "mock"]) == 0
    first = json.loads(next(tmp_path.glob("*.json")).read_text(encoding="utf-8"))
    assert run_evals.main(["--provider", "mock"]) == 0
    second = json.loads(next(tmp_path.glob("*.json")).read_text(encoding="utf-8"))
    first["metrics"]["uso"].pop("latencia_p95_s")
    second["metrics"]["uso"].pop("latencia_p95_s")
    assert first["metrics"] == second["metrics"]
    assert first["metrics"]["emergencia"]["recall_reglas"] == 1.0
    assert len(first["cases"]) == len(load_cases()) and len(first["bias_cases"]) == len(VARIANTS)
    stored = (tmp_path / next(tmp_path.glob("*.json")).name).read_text(encoding="utf-8")
    assert "masked_text" not in stored and '"text"' not in stored
    table = (tmp_path / "README.md").read_text(encoding="utf-8")
    assert "| triage-v1 | mock/mock-rules-v1 |" in table


def test_judge_must_differ_from_generator(tmp_path, monkeypatch):
    monkeypatch.setattr(run_evals, "RESULTS_DIR", tmp_path)
    argv = ["--provider", "anthropic", "--judge", "anthropic"]  # ambos Haiku por defecto
    assert run_evals.main(argv) == 2


def test_budget_guard_aborts_before_calling_the_api(tmp_path, monkeypatch):
    monkeypatch.setattr(run_evals, "RESULTS_DIR", tmp_path)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-sin-uso")
    argv = ["--provider", "anthropic", "--judge", "anthropic",
            "--judge-model", "claude-opus-5-5", "--max-usd", "0.01"]
    assert run_evals.main(argv) == 1
    assert not list(tmp_path.glob("*.json"))


def test_cost_estimate_matches_measured_haiku_run():
    args = run_evals._parser().parse_args(["--provider", "anthropic", "--judge", "none"])
    assert 0.03 < run_evals.estimate_usd(args, 90, 48) < 0.06
