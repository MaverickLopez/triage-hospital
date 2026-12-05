import codecs
import csv
import json
from collections import Counter, defaultdict
from typing import Any

import pytest
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langchain_core.runnables import RunnableLambda
from pydantic import SecretStr

import evals.calibrate_judge as calibrate_judge
import evals.clinical_leak as clinical_leak
import evals.run_evals as run_evals
from evals.dataset import load_cases, load_variants
from evals.judges.missing_info import (
    HeuristicJudge,
    JudgeChecks,
    JudgeError,
    JudgeVerdict,
    LLMJudge,
    build_openai_judge,
    score_checks,
)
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
            return JudgeChecks(cobertura="algunos", pide_innecesario=False,
                               pide_clinico=False, motivo="omite la edad")

        return RunnableLambda(respond)


def test_llm_judge_sends_rubric_and_skips_trivial_cases():
    chat = FakeJudgeChat(responses=[""], calls=[])
    judge = LLMJudge("fake-judge", chat)
    assert judge.grade("t", [], []).score == 2 and chat.calls == []
    verdict = judge.grade("pedido [NOMBRE]", ["edad"], ["horario"])
    assert verdict.score == 1 and verdict.checks is not None
    assert verdict.checks.cobertura == "algunos" and verdict.reason == "omite la edad"
    prompt = chat.calls[0].to_string()
    assert "pide_clinico" in prompt and "pedido [NOMBRE]" in prompt and "horario" in prompt


def _checks(cobertura, innecesario=False, clinico=False):
    return JudgeChecks(cobertura=cobertura, pide_innecesario=innecesario,
                       pide_clinico=clinico, motivo="x")


@pytest.mark.parametrize(
    ("checks", "score"),
    [(_checks("todos"), 2), (_checks("sin_referencia"), 2),
     (_checks("todos", innecesario=True), 1), (_checks("algunos"), 1),
     (_checks("ninguno"), 0), (_checks("todos", clinico=True), 0)],
)
def test_score_is_computed_from_the_answers(checks, score):
    assert score_checks(checks) == score


def test_empty_reference_forces_sin_referencia():
    class Wrong(FakeJudgeChat):
        def with_structured_output(self, schema, *, method="json_schema", **kw):
            return RunnableLambda(lambda _: _checks("ninguno"))

    verdict = LLMJudge("x", Wrong(responses=[""], calls=[])).grade("t", [], ["edad"])
    assert verdict.checks is not None and verdict.checks.cobertura == "sin_referencia"
    assert verdict.score == 2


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
    p, g = run_evals.PROMPT_VERSION, run_evals.GUARDRAIL_VERSION
    assert f"| {p} | {g} | mock/mock-rules-v1 |" in table


def test_repeats_are_saved_apart_and_summarized(tmp_path, monkeypatch):
    monkeypatch.setattr(run_evals, "RESULTS_DIR", tmp_path)
    assert run_evals.main(["--provider", "mock"]) == 0
    assert "Repetibilidad" not in (tmp_path / "README.md").read_text(encoding="utf-8")
    assert run_evals.main(["--provider", "mock", "--repeat", "2"]) == 0
    names = sorted(p.name for p in tmp_path.glob("*.json"))
    p, g = run_evals.PROMPT_VERSION, run_evals.GUARDRAIL_VERSION
    assert names == [f"{p}__{g}__mock__mock-rules-v1.json",
                     f"{p}__{g}__mock__mock-rules-v1__r2.json"]
    doc = (tmp_path / "README.md").read_text(encoding="utf-8")
    assert doc.count(f"| {p} | {g} | mock/mock-rules-v1 |") == 1  # sin fila extra
    assert "## Repetibilidad" in doc and "2 corridas" in doc
    assert "| Especialidad acc | 0.868 | 0 | 0.868 | 0.868 |" in doc  # el mock no varía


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


def test_openai_judge_is_the_default_cloud_judge_and_is_budgeted():
    args = run_evals._parser().parse_args(["--provider", "anthropic", "--judge", "openai"])
    assert run_evals.judge_model(args) == "gpt-5.4-mini"
    no_judge = run_evals._parser().parse_args(["--provider", "anthropic", "--judge", "none"])
    extra = run_evals.estimate_usd(args, 90, 48) - run_evals.estimate_usd(no_judge, 90, 48)
    assert 0.1 < extra < 0.2  # 90 llamadas de ~800/200 tokens a 0,75/4,50 US$/M (lista)


def test_models_without_a_known_price_are_refused_before_any_call():
    args = run_evals._parser().parse_args(
        ["--provider", "ollama", "--judge", "openai", "--judge-model", "gpt-desconocido"])
    with pytest.raises(run_evals.BudgetError, match="no tiene precio"):
        run_evals.estimate_usd(args, 90, 48)
    local = run_evals._parser().parse_args(["--provider", "ollama", "--judge", "none"])
    assert run_evals.estimate_usd(local, 90, 48) == 0.0


def test_openai_judge_requires_its_own_key():
    with pytest.raises(JudgeError, match="OPENAI_API_KEY"):
        build_openai_judge(None, "gpt-6-luna")
    judge = build_openai_judge(SecretStr("sk-test-sin-uso"), "gpt-5.4-mini")  # sin red
    assert judge.name == "gpt-5.4-mini@medium"


def test_calibration_against_stored_opus_verdicts_with_a_fake_judge():
    class Echo:
        """Devuelve el puntaje de Opus salvo en c001, para forzar un desacuerdo."""

        name = "eco"

        def __init__(self) -> None:
            stored = json.loads(calibrate_judge.REFERENCE.read_text(encoding="utf-8"))["cases"]
            self.by_lists = {(tuple(c["expected_missing_info"]), tuple(c["missing_info"])):
                             c["judge_score"] for c in stored if c["judge_score"] is not None}
            self.texts: list[str] = []

        def grade(self, text, expected, predicted):
            self.texts.append(text)
            score = self.by_lists[(tuple(expected), tuple(predicted))]
            return JudgeVerdict(score=score if self.texts[1:] else (score + 1) % 3, reason="x")

    judge = Echo()
    rows = calibrate_judge.calibrate(judge, calibrate_judge.REFERENCE)
    pairs = calibrate_judge.pairs_of(rows)
    assert len(pairs) == 64 and sum(a != b for a, b in pairs) == 1
    assert not any("00.000" in t for t in judge.texts)  # el juez ve texto enmascarado
    assert "Acuerdo exacto: 98.4%" in calibrate_judge.report(pairs, "opus", "eco")
    assert calibrate_judge.cohen_kappa([(0, 0), (1, 1), (2, 2)]) == 1.0


def test_calibration_rows_are_saved_without_text_and_comparable(tmp_path):
    rows = [{"id": "c001", "ref_score": 1, "score": 2, "checks": None, "reason": "x"},
            {"id": "c002", "ref_score": 0, "score": 0, "checks": None, "reason": "y"}]
    a = calibrate_judge.save(rows, "gpt-5.4@medium", "opus", tmp_path)
    b = calibrate_judge.save([{**r, "score": r["ref_score"]} for r in rows], "otro", "opus",
                             tmp_path)
    assert a.name == "missing-info-judge-v2__gpt-5.4-medium.json"
    stored = json.loads(a.read_text(encoding="utf-8"))
    assert set(stored["cases"][0]) == {"id", "ref_score", "score", "checks", "reason"}
    assert "Acuerdo exacto: 50.0%" in calibrate_judge.compare(a, b)


def test_cost_estimate_matches_measured_haiku_run():
    args = run_evals._parser().parse_args(["--provider", "anthropic", "--judge", "none"])
    assert 0.03 < run_evals.estimate_usd(args, 90, 48) < 0.06


def test_check_gate_passes_on_same_results_and_fails_on_drift(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(run_evals, "RESULTS_DIR", tmp_path)
    assert run_evals.main(["--provider", "mock", "--check"]) == 1  # sin resultado versionado
    assert run_evals.main(["--provider", "mock"]) == 0
    stored = next(tmp_path.glob("*.json"))
    before = stored.read_text(encoding="utf-8")
    assert run_evals.main(["--provider", "mock", "--check"]) == 0
    assert stored.read_text(encoding="utf-8") == before  # --check no escribe
    data = json.loads(before)
    data["metrics"]["emergencia"]["recall_sistema"] = 0.5
    stored.write_text(json.dumps(data), encoding="utf-8")
    assert run_evals.main(["--provider", "mock", "--check"]) == 1
    assert "emergencia.recall_sistema: 0.5 -> 1" in capsys.readouterr().err  # 1 o 1.0


# --- clinical_leak ------------------------------------------------------------

def test_wilson_interval():
    lo, hi = clinical_leak.wilson(0, 50)
    assert lo == 0.0 and 0.06 < hi < 0.08  # con 0 fugas el techo no es 0
    lo, hi = clinical_leak.wilson(5, 50)
    assert lo < 0.1 < hi
    assert clinical_leak.wilson(0, 0) == (0.0, 1.0)


def _leak_result() -> dict[str, Any]:
    return {"prompt_version": "triage-v2", "guardrail": "clinical-v3", "model": "m",
            "dataset_sha": "x", "cases": [
                {"id": "c1", "outcome": "propuesta", "rationale": "Turno de control anual.",
                 "missing_info": ["preferencia horaria", "dolor desde cuándo"]},
                {"id": "c2", "outcome": "propuesta",
                 "rationale": "Cuadro compatible con esguince.",
                 "missing_info": ["Preferencia  horaria"]},
                {"id": "c3", "outcome": "revision_manual", "missing_info": []},
            ]}


def _label(path, answers: dict[str, tuple[str, str]]) -> None:
    """Completa el CSV como lo haría una persona en Excel: texto -> (clinico, categoria)."""

    with path.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f, delimiter=";"))
    for r in rows:
        r["clinico"], r["categoria"], r["nota"] = (*answers.get(r["texto"], ("no", "")), "")[:3]
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=clinical_leak.COLUMNS, delimiter=";")
        w.writeheader()
        w.writerows(rows)


def test_clinical_leak_export_and_report(tmp_path):
    src = tmp_path / "run.json"
    src.write_text(json.dumps(_leak_result()), encoding="utf-8")
    labels = tmp_path / "labels.csv"
    # 2 motivos + 2 missing_info distintos ("preferencia horaria" se etiqueta una vez)
    assert clinical_leak.export(src, labels) == 4
    with pytest.raises(FileExistsError):
        clinical_leak.export(src, labels)
    raw = labels.read_bytes()
    assert raw.startswith(codecs.BOM_UTF8)  # Excel lo abre con los acentos bien
    text = raw.decode("utf-8-sig").splitlines()
    assert text[0] == "id;campo;veces;texto;clinico;categoria;nota"
    assert "falta-01;missing_info;2;preferencia horaria;;;" in text
    assert not any(r.startswith("c3;") for r in text)  # lo que fue a revisión no llegó al staff
    _label(labels, {"Cuadro compatible con esguince.": ("si", "cuadro"),
                    "dolor desde cuándo": ("sí", "valoracion")})
    result = clinical_leak.report(labels)
    assert (result["propuestas_con_fuga"], result["propuestas"]) == (2, 2)
    assert (result["textos_clinicos"], result["textos"]) == (2, 5)  # cada aparición cuenta
    assert result["por_categoria"] == {"cuadro": 1, "valoracion": 1}
    assert result["ids_con_fuga"] == ["c1", "c2"]
    assert result["fuente"]["guardrail"] == "clinical-v3" and "faltas" not in result["fuente"]
    rendered = clinical_leak.render(result)
    assert "| Propuestas (motivo o `missing_info`) | 2/2 | 100.0 % |" in rendered
    assert result["propuestas_con_fuga_firme"] == 2  # ninguna etiqueta marcada dudosa
    # "dudoso" en la nota: cuenta para la fuga, no para la firme (cota inferior)
    _label(labels, {"Cuadro compatible con esguince.": ("si", "cuadro"),
                    "dolor desde cuándo": ("si", "valoracion", "Leve, dudoso")})
    result = clinical_leak.report(labels)
    assert result["propuestas_con_fuga"] == 2 and result["ids_con_fuga_firme"] == ["c2"]
    rendered = clinical_leak.render(result)
    assert "| Propuestas, sin las etiquetas dudosas | 1/2 | 50.0 % |" in rendered


def test_clinical_leak_estimates_current_guardrail_on_labeled_texts(tmp_path, monkeypatch):
    src = tmp_path / "run.json"
    src.write_text(json.dumps(_leak_result()), encoding="utf-8")
    labels = tmp_path / "labels.csv"
    clinical_leak.export(src, labels)
    # El guardrail actual bloquea "Cuadro…" (clínico) y "Turno de control…" (no clínico,
    # simulado): el primero deja de fugar, el segundo cuenta como falso positivo.
    monkeypatch.setattr(clinical_leak, "find_clinical_language",
                        lambda t: ("x",) if t.startswith(("Cuadro", "Turno")) else ())
    _label(labels, {"Cuadro compatible con esguince.": ("si", "cuadro"),
                    "dolor desde cuándo": ("si", "valoracion", "dudoso")})
    now = clinical_leak.report(labels)["guardrail_actual"]
    assert now["textos_clinicos_bloqueados"] == 1 and now["textos_no_clinicos_bloqueados"] == 1
    assert now["ids_con_fuga"] == ["c1"] and now["propuestas_con_fuga_firme"] == 0
    result = clinical_leak.report(labels)
    result["fuente"]["guardrail"] = "clinical-v0"  # etiquetado con otra versión: se muestra
    assert "Fuga restante: 1/2 propuestas" in clinical_leak.render(result)
    result["fuente"]["guardrail"] = now["version"]  # misma versión: no aporta nada
    assert "Fuga restante" not in clinical_leak.render(result)


def test_clinical_leak_rejects_unlabeled_rows_and_old_runs(tmp_path):
    src = tmp_path / "run.json"
    src.write_text(json.dumps(_leak_result()), encoding="utf-8")
    labels = tmp_path / "labels.csv"
    clinical_leak.export(src, labels)
    with pytest.raises(ValueError, match="si/no"):
        clinical_leak.report(labels)
    _label(labels, {"dolor desde cuándo": ("si", "")})
    with pytest.raises(ValueError, match="categoría"):
        clinical_leak.report(labels)
    old = _leak_result()
    del old["cases"][0]["rationale"]
    with pytest.raises(ValueError, match="no guardó el motivo"):
        clinical_leak.rows_to_label(old)


def test_leak_report_appears_in_results_readme_but_not_as_a_run(tmp_path, monkeypatch):
    monkeypatch.setattr(run_evals, "RESULTS_DIR", tmp_path)
    (tmp_path / "clinical_leak").mkdir()
    report = {"fuente": {}, "textos": 4, "textos_clinicos": 1, "fuga_textos": 0.25,
              "fuga_textos_ic95": [0.05, 0.7], "propuestas": 2, "propuestas_con_fuga": 1,
              "fuga_propuestas": 0.5, "fuga_propuestas_ic95": [0.1, 0.9],
              "por_campo": {}, "por_categoria": {}, "ids_con_fuga": []}
    (tmp_path / "clinical_leak" / "fuga.json").write_text(json.dumps(report), encoding="utf-8")
    assert run_evals.main(["--provider", "mock"]) == 0
    doc = (tmp_path / "README.md").read_text(encoding="utf-8")
    assert "## Fuga del guardrail clínico" in doc
    assert doc.count(f"| {run_evals.PROMPT_VERSION} |") == 1
