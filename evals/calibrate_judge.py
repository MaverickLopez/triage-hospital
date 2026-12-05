"""Calibra un juez de `missing_info` contra veredictos ya guardados de otro juez.

    python -m evals.calibrate_judge --judge openai
    python -m evals.calibrate_judge --judge openai --judge-model gpt-5-nano

La referencia por defecto son los 64 veredictos de Claude Opus 5.5 sobre las salidas
de Haiku (corrida del Hito 5). Se reconstruye el texto enmascarado del dataset tal como
lo arma el pipeline (inyección saneada y luego PII enmascarada), se vuelve a juzgar
cada caso y se compara el puntaje. Imprime acuerdo exacto, acuerdo ±1, kappa de Cohen
y la matriz de confusión. Guarda el veredicto de cada caso (puntaje, respuestas de
la rúbrica y motivo; sin texto del pedido) en `evals/results/calibration/`, para
poder comparar jueces entre sí o contra etiquetas humanas sin volver a pagar:

    python -m evals.calibrate_judge --compare A.json B.json
"""

import argparse
import json
import sys
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from evals.dataset import load_cases
from evals.judges.missing_info import (
    DEFAULT_JUDGE_MODELS,
    JUDGE_VERSION,
    LOCAL_JUDGES,
    JudgeError,
    MissingInfoJudge,
)
from evals.run_evals import (
    DEFAULT_MAX_USD,
    JUDGE_TOKENS,
    RESULTS_DIR,
    BudgetError,
    _judge,
    _price,
    judge_model,
)
from src.config import Settings
from src.guardrails.injection import check_injection
from src.guardrails.pii import mask_pii

REFERENCE = RESULTS_DIR / "triage-v1__clinical-v1__anthropic__claude-haiku-5-5.json"
CALIBRATION_DIR = RESULTS_DIR / "calibration"
SCORES = (0, 1, 2)


def cohen_kappa(pairs: list[tuple[int, int]]) -> float:
    n = len(pairs)
    observed = sum(a == b for a, b in pairs) / n
    ref, new = Counter(a for a, _ in pairs), Counter(b for _, b in pairs)
    expected = sum(ref[s] * new[s] for s in SCORES) / (n * n)
    return 1.0 if expected == 1 else (observed - expected) / (1 - expected)


def calibrate(judge: MissingInfoJudge, reference: Path) -> list[dict[str, Any]]:
    """Veredicto del juez nuevo para cada caso que la referencia juzgó."""
    texts = {c.id: c.text for c in load_cases()}
    stored = json.loads(reference.read_text(encoding="utf-8"))["cases"]
    rows: list[dict[str, Any]] = []
    for case in stored:
        if case.get("judge_score") is None:
            continue
        masked = mask_pii(check_injection(texts[case["id"]]).sanitized_text).text
        try:
            verdict = judge.grade(masked, case["expected_missing_info"], case["missing_info"])
        except JudgeError as exc:
            print(f"{case['id']}: sin veredicto ({exc})", file=sys.stderr)
            continue
        rows.append({"id": case["id"], "ref_score": case["judge_score"], "score": verdict.score,
                     "checks": verdict.checks.model_dump() if verdict.checks else None,
                     "reason": verdict.reason})
    return rows


def pairs_of(rows: list[dict[str, Any]]) -> list[tuple[int, int]]:
    return [(r["ref_score"], r["score"]) for r in rows]


def save(rows: list[dict[str, Any]], judge_name: str, ref_name: str,
         out_dir: Path = CALIBRATION_DIR) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{JUDGE_VERSION}__{judge_name.replace(':', '-').replace('@', '-')}.json"
    data = {"judge": judge_name, "rubric": JUDGE_VERSION, "reference": ref_name, "cases": rows}
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def compare(path_a: Path, path_b: Path) -> str:
    """Acuerdo entre dos calibraciones guardadas (o etiquetas humanas en el mismo formato)."""
    a, b = (json.loads(p.read_text(encoding="utf-8")) for p in (path_a, path_b))
    scores_b = {c["id"]: c["score"] for c in b["cases"]}
    pairs = [(c["score"], scores_b[c["id"]]) for c in a["cases"] if c["id"] in scores_b]
    return report(pairs, f"{a['judge']} ({a['rubric']})", f"{b['judge']} ({b['rubric']})")


def report(pairs: list[tuple[int, int]], ref_name: str, new_name: str) -> str:
    n = len(pairs)
    exact = sum(a == b for a, b in pairs) / n
    near = sum(abs(a - b) <= 1 for a, b in pairs) / n
    confusion = Counter(pairs)
    lines = [f"Casos: {n}  |  referencia: {ref_name}  |  juez: {new_name}",
             f"Acuerdo exacto: {exact:.1%}  |  acuerdo ±1: {near:.1%}  |  "
             f"kappa: {cohen_kappa(pairs):.2f}",
             "", f"{'ref \\ nuevo':>12} " + " ".join(f"{s:>4}" for s in SCORES)]
    lines += [f"{r:>12} " + " ".join(f"{confusion[(r, s)]:>4}" for s in SCORES) for r in SCORES]
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Calibración de un juez contra otro")
    p.add_argument("--judge", choices=sorted(DEFAULT_JUDGE_MODELS), default="openai")
    p.add_argument("--judge-model", default="")
    p.add_argument("--effort", default="medium", help="esfuerzo de razonamiento (solo openai)")
    p.add_argument("--reference", type=Path, default=REFERENCE)
    p.add_argument("--max-usd", type=float, default=DEFAULT_MAX_USD)
    p.add_argument("--compare", nargs=2, type=Path, metavar=("A", "B"),
                   help="solo comparar dos calibraciones guardadas (sin llamar a la API)")
    args = p.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if args.compare:
        print(compare(*args.compare))
        return 0
    model = judge_model(args)
    data = json.loads(args.reference.read_text(encoding="utf-8"))
    n = sum(c.get("judge_score") is not None for c in data["cases"])
    try:
        estimate = 0.0 if args.judge in LOCAL_JUDGES else _price(model, JUDGE_TOKENS, n)
        print(f"Costo estimado: US${estimate:.4f} ({n} llamadas a {model})")
        if estimate > args.max_usd:
            raise BudgetError(f"supera --max-usd {args.max_usd}")
        judge = _judge(args.judge, Settings(), model, args.effort)
        assert judge is not None
        rows = calibrate(judge, args.reference)
    except (BudgetError, JudgeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    if not rows:
        print("Error: ningún caso juzgado", file=sys.stderr)
        return 1
    print(report(pairs_of(rows), data["judge"]["name"], judge.name))
    print(f"Veredictos por caso: {save(rows, judge.name, data['judge']['name'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
