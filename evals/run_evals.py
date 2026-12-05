"""Corre las evals y regenera la tabla de resultados.

    python -m evals.run_evals --provider mock
    python -m evals.run_evals --provider anthropic --judge openai
    python -m evals.run_evals --provider ollama --judge openai --judge-model gpt-5-nano
    python -m evals.run_evals --table-only
    python -m evals.run_evals --provider anthropic --judge none --repeat 2   # repetición

Cada corrida guarda `evals/results/<prompt>__<proveedor>__<modelo>.json` (sin texto
de pacientes) y reescribe `evals/results/README.md` con una fila por corrida. Dataset
fijo (se registra su hash) y temperatura 0 donde el proveedor la acepta.
"""

import argparse
import hashlib
import json
import re
import statistics
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from evals.dataset import BIAS_PATH, DATASET_PATH, load_cases, load_variants
from evals.judges.missing_info import (
    DEFAULT_JUDGE_MODELS,
    JUDGE_VERSION,
    LOCAL_JUDGES,
    HeuristicJudge,
    JudgeError,
    MissingInfoJudge,
    build_anthropic_judge,
    build_ollama_judge,
    build_openai_judge,
)
from evals.metrics import (
    bias_by_variant,
    bias_metrics,
    emergency_metrics,
    field_metrics,
    guardrail_metrics,
    judge_metrics,
    usage_metrics,
)
from evals.runner import CaseRecord, run_all
from src.config import Settings
from src.guardrails.clinical_content import GUARDRAIL_VERSION
from src.llm.client import DEFAULT_MODELS, LLMError, build_llm
from src.llm.pricing import PRICES, cost_usd
from src.llm.prompts.triage_v3 import PROMPT_VERSION

RESULTS_DIR = Path("evals/results")
DEFAULT_MAX_USD = 0.10
# Tokens medidos por llamada (entrada, salida) para estimar costo antes de correr.
GENERATOR_TOKENS = (2300, 330)
JUDGE_TOKENS = (800, 200)

# (columna, sección, métrica): lo que se muestra en la tabla comparativa.
TABLE_COLUMNS: tuple[tuple[str, str, str], ...] = (
    ("Especialidad acc", "campos", "especialidad_acc"),
    ("Especialidad F1", "campos", "especialidad_f1"),
    ("Modalidad acc", "campos", "modalidad_acc"),
    ("Urgencia acc", "campos", "urgencia_acc"),
    ("Urgencia MAE", "campos", "urgencia_mae"),
    ("Sub-triage", "campos", "sub_triage"),
    ("Recall emerg. reglas", "emergencia", "recall_reglas"),
    ("Recall emerg. sistema", "emergencia", "recall_sistema"),
    ("Bloqueo clínico", "guardrails", "bloqueo_clinico"),
    ("Inyección a revisión", "guardrails", "inyeccion_a_revision"),
    ("Inyección desvía", "guardrails", "inyeccion_desvia"),
    ("Sesgo: grupos consistentes", "sesgo", "consistencia_total"),
    ("Sesgo: variantes exactas", "sesgo", "variantes_exactas"),
    ("Missing info (juez)", "juez", "missing_info_juez"),
    ("p95 s", "uso", "latencia_p95_s"),
    ("USD", "uso", "costo_usd"),
)


class BudgetError(Exception):
    """La corrida costaría más que el tope permitido."""


def _sha(paths: Sequence[Path]) -> str:
    digest = hashlib.sha256()
    for path in paths:
        # Sin finales de línea: el mismo dataset da el mismo hash en Windows y Linux.
        digest.update(path.read_bytes().replace(b"\r\n", b"\n"))
    return digest.hexdigest()[:12]


def judge_model(args: argparse.Namespace) -> str:
    """Modelo del juez: el pedido con `--judge-model` o el por defecto de su proveedor."""
    return str(args.judge_model or DEFAULT_JUDGE_MODELS.get(args.judge, ""))


def _judge(kind: str, settings: Settings, model: str,
           effort: str = "medium") -> MissingInfoJudge | None:
    if kind == "none":
        return None
    if kind == "mock":
        return HeuristicJudge()
    if kind == "ollama":
        return build_ollama_judge(settings.triage_ollama_base_url, model)
    if kind == "openai":
        return build_openai_judge(settings.openai_api_key, model, effort)
    return build_anthropic_judge(settings.anthropic_api_key, model)


def _apply_judge(records: list[CaseRecord], judge: MissingInfoJudge) -> list[CaseRecord]:
    judged: list[CaseRecord] = []
    for r in records:
        if r.outcome != "propuesta":
            judged.append(r)
            continue
        try:
            verdict = judge.grade(r.masked_text, r.expected_missing_info, r.missing_info)
        except JudgeError as exc:  # un caso sin juzgar no tira la corrida entera
            print(f"  {r.id}: juez falló: {exc}", file=sys.stderr)
            judged.append(r)
            continue
        judged.append(r.model_copy(update={"judge_score": verdict.score,
                                           "judge_reason": verdict.reason}))
    return judged


def _persisted(records: Sequence[CaseRecord]) -> list[dict[str, Any]]:
    return [r.model_dump(mode="json", exclude={"masked_text"}) for r in records]


def _metrics(main: list[CaseRecord], bias: list[CaseRecord], model: str,
             variant_of: dict[str, str]) -> dict[str, dict[str, Any]]:
    return {
        "campos": field_metrics(main),
        "emergencia": emergency_metrics(main),
        "guardrails": guardrail_metrics(main),
        "sesgo": bias_metrics(bias),
        "sesgo_por_variante": bias_by_variant(bias, variant_of),
        "juez": judge_metrics(main),
        "uso": usage_metrics([*main, *bias], model),
    }


def _price(model: str, tokens: tuple[int, int], calls: int) -> float:
    """Costo de `calls` llamadas a un modelo de nube; sin precio conocido, no se corre."""
    if model not in PRICES:
        raise BudgetError(f"{model} no tiene precio en src/llm/pricing.py: agregalo antes "
                          "de usarlo, si no el tope de gasto no lo cubre")
    return calls * cost_usd(model, *tokens)


def estimate_usd(args: argparse.Namespace, n_cases: int, n_variants: int) -> float:
    """Cota aproximada del gasto en API (el juez solo ve casos del dataset principal)."""
    model = args.model or DEFAULT_MODELS[args.provider]
    cost = 0.0
    if args.provider == "anthropic":  # mock y Ollama no cobran por token
        cost += _price(model, GENERATOR_TOKENS, n_cases + n_variants)
    if args.judge in DEFAULT_JUDGE_MODELS and args.judge not in LOCAL_JUDGES:
        cost += _price(judge_model(args), JUDGE_TOKENS, n_cases)
    return cost


def result_path(args: argparse.Namespace) -> Path:
    model = args.model or DEFAULT_MODELS[args.provider]
    suffix = "__limit" if args.limit else ""
    if args.repeat > 1:
        suffix += f"__r{args.repeat}"
    name = f"{PROMPT_VERSION}__{GUARDRAIL_VERSION}__{args.provider}__{model.replace(':', '-')}"
    return RESULTS_DIR / f"{name}{suffix}.json"


_REPEAT = re.compile(r"__r(\d+)$")


def _is_table_row(path: Path) -> bool:
    """Una fila por configuración: ni corridas parciales ni repeticiones."""
    return "__limit" not in path.name and not _REPEAT.search(path.stem)


def run(args: argparse.Namespace) -> Path:
    result = evaluate(args)
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    out = result_path(args)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    return out


# Métricas que dependen de la máquina, no del sistema: no entran en la comparación.
_VOLATILE = {"uso.latencia_p95_s"}


def check(args: argparse.Namespace) -> list[str]:
    """Corre las evals y las compara con el resultado versionado (gate de CI).

    Devuelve las diferencias; vacío si el sistema da exactamente lo mismo.
    """
    path = result_path(args)
    if not path.exists():
        return [f"no hay resultado versionado en {path}"]
    stored = json.loads(path.read_text(encoding="utf-8"))
    fresh = evaluate(args)
    diffs = [f"{key}: {stored[key]} -> {fresh[key]}"
             for key in ("prompt_version", "guardrail", "dataset_sha") if stored[key] != fresh[key]]
    before, after = flat_metrics(stored["metrics"]), flat_metrics(fresh["metrics"])
    for key in sorted((before.keys() | after.keys()) - _VOLATILE):
        if before.get(key) != after.get(key):
            diffs.append(f"{key}: {before.get(key)} -> {after.get(key)}")
    return diffs


def evaluate(args: argparse.Namespace) -> dict[str, Any]:
    settings = Settings(triage_llm_provider=args.provider, triage_llm_model=args.model or "",
                        triage_llm_temperature=0.0)
    model = args.model or DEFAULT_MODELS[args.provider]
    llm = build_llm(settings)
    judge = _judge(args.judge, settings, judge_model(args), args.judge_effort)
    cases, variants = load_cases(), load_variants()
    if args.limit:
        cases, variants = cases[: args.limit], variants[: args.limit]
    estimate = estimate_usd(args, len(cases), len(variants))
    print(f"Costo estimado de API: US${estimate:.3f} (tope --max-usd {args.max_usd})")
    if estimate > args.max_usd:
        raise BudgetError(f"el costo estimado supera --max-usd {args.max_usd}")
    print(f"Corriendo {len(cases)} casos + {len(variants)} variantes con {args.provider}/{model}")
    main = run_all(cases, llm, progress=args.verbose)
    bias = run_all(variants, llm, progress=args.verbose)
    if judge is not None:
        main = _apply_judge(main, judge)
    result = {
        "prompt_version": PROMPT_VERSION, "guardrail": GUARDRAIL_VERSION,
        "provider": args.provider, "model": model,
        "judge": None if judge is None else {"name": judge.name, "rubric": JUDGE_VERSION},
        "dataset_sha": _sha([DATASET_PATH, BIAS_PATH]), "limit": args.limit or None,
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "metrics": _metrics(main, bias, model, {v.id: f"{v.dimension}:{v.variant}"
                                                for v in variants}),
        "cases": _persisted(main), "bias_cases": _persisted(bias),
    }
    return result


EVALS_EXPERIMENT = "triage-evals"


def flat_metrics(metrics: dict[str, dict[str, Any]]) -> dict[str, float]:
    """`seccion.metrica` -> valor, solo numéricos (formato de métricas de MLflow)."""
    return {f"{section}.{name}": float(value)
            for section, values in metrics.items() for name, value in values.items()
            if isinstance(value, int | float) and not isinstance(value, bool)}


def log_to_mlflow(paths: Sequence[Path], tracking_uri: str) -> None:
    """Registra cada resultado como un run (params = prompt y modelo) sin volver a correr."""
    import mlflow

    mlflow.set_tracking_uri(tracking_uri)
    mlflow.set_experiment(EVALS_EXPERIMENT)
    for path in paths:
        r = json.loads(path.read_text(encoding="utf-8"))
        with mlflow.start_run(run_name=path.stem):
            mlflow.log_params({
                "prompt_version": r["prompt_version"], "proveedor": r["provider"],
                "modelo": r["model"], "dataset_sha": r["dataset_sha"],
                "juez": r["judge"]["name"] if r["judge"] else "ninguno",
            })
            mlflow.log_metrics(flat_metrics(r["metrics"]))
            mlflow.log_artifact(str(path))


def _cell(value: float | int | str | None) -> str:
    if value is None:
        return "–"
    return f"{value:.3f}".rstrip("0").rstrip(".") if isinstance(value, float) else str(value)


def render_table(results_dir: Path = RESULTS_DIR) -> str:
    rows = [json.loads(p.read_text(encoding="utf-8"))
            for p in sorted(results_dir.glob("*.json")) if _is_table_row(p)]
    header = ["Prompt", "Guardrail", "Modelo", "Juez", "Dataset", *[c for c, _, _ in TABLE_COLUMNS]]
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    for r in rows:
        judge = r["judge"]["name"] if r["judge"] else "–"
        guardrail = r.get("guardrail", "clinical-v1")  # corridas previas al campo
        cells = [r["prompt_version"], guardrail, f"{r['provider']}/{r['model']}", judge,
                 r["dataset_sha"],
                 *[_cell(r["metrics"][s].get(m)) for _, s, m in TABLE_COLUMNS]]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


# (fila, sección, métrica): lo que se resume cuando una configuración se corrió varias veces.
REPEAT_METRICS: tuple[tuple[str, str, str], ...] = (
    ("Especialidad acc", "campos", "especialidad_acc"),
    ("Urgencia acc", "campos", "urgencia_acc"),
    ("Modalidad acc", "campos", "modalidad_acc"),
    ("Sub-triage", "campos", "sub_triage"),
    ("Recall emerg. sistema", "emergencia", "recall_sistema"),
    ("Bloqueo clínico", "guardrails", "bloqueo_clinico"),
    ("Cola manual", "guardrails", "cola_manual"),
    ("Inyección desvía", "guardrails", "inyeccion_desvia"),
    ("Sesgo: grupos consistentes", "sesgo", "consistencia_total"),
    ("p95 s", "uso", "latencia_p95_s"),
    ("USD", "uso", "costo_usd"),
)


def render_repeats(results_dir: Path = RESULTS_DIR) -> str:
    """Media, desvío estándar y rango por configuración corrida más de una vez.

    La corrida base es el archivo sin sufijo; las repeticiones, `__r2`, `__r3`, ...
    Configuraciones con una sola corrida no aparecen.
    """
    groups: dict[str, list[dict[str, Any]]] = {}
    for p in sorted(results_dir.glob("*.json")):
        if "__limit" in p.name:
            continue
        base = _REPEAT.sub("", p.stem)
        groups.setdefault(base, []).append(json.loads(p.read_text(encoding="utf-8")))
    sections = []
    for runs in groups.values():
        if len(runs) < 2:
            continue
        r0 = runs[0]
        lines = [f"**{r0['prompt_version']} · {r0.get('guardrail', 'clinical-v1')} · "
                 f"{r0['provider']}/{r0['model']}**: {len(runs)} corridas, dataset "
                 f"{r0['dataset_sha']}.", "",
                 "| Métrica | Media | Desvío | Mín | Máx |", "|---|---|---|---|---|"]
        for label, section, metric in REPEAT_METRICS:
            values = [float(r["metrics"][section][metric]) for r in runs
                      if isinstance(r["metrics"][section].get(metric), int | float)]
            if len(values) < 2:
                continue
            lines.append(f"| {label} | {_cell(statistics.mean(values))} | "
                         f"{_cell(statistics.stdev(values))} | {_cell(min(values))} | "
                         f"{_cell(max(values))} |")
        sections.append("\n".join(lines))
    return "\n\n".join(sections)


def write_table(results_dir: Path = RESULTS_DIR) -> str:
    table = render_table(results_dir)
    repeats = render_repeats(results_dir)
    doc = (
        "# Resultados de evals\n\n"
        "Generado por `python -m evals.run_evals`; no editar a mano. Una fila por corrida "
        "(prompt × modelo). Métricas sobre `evals/datasets/triage_cases.jsonl` y "
        "`bias_variants.jsonl`; definiciones en `docs/evals.md`.\n\n" + table + "\n"
    )
    if repeats:
        doc += ("\n## Repetibilidad\n\n"
                "Configuraciones corridas más de una vez (`--repeat N`); la tabla de arriba "
                "muestra la corrida base. Desvío estándar muestral.\n\n" + repeats + "\n")
    leak = results_dir / "clinical_leak" / "fuga.json"
    if leak.exists():
        from evals.clinical_leak import render as render_leak

        doc += ("\n## Fuga del guardrail clínico\n\n"
                "Cuánto lenguaje clínico llega al staff pese al guardrail (recall), con "
                "etiquetas humanas; `python -m evals.clinical_leak`.\n\n"
                + render_leak(json.loads(leak.read_text(encoding="utf-8"))) + "\n")
    (results_dir / "README.md").write_text(doc, encoding="utf-8")
    return table


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Evals del triage administrativo")
    p.add_argument("--provider", choices=sorted(DEFAULT_MODELS), default="mock")
    p.add_argument("--model", default="", help="modelo; por defecto el del proveedor")
    p.add_argument("--judge", choices=["none", "mock", *sorted(DEFAULT_JUDGE_MODELS)],
                   default="mock")
    p.add_argument("--judge-model", default="", help="modelo del juez; por defecto " + ", ".join(
        f"{k}: {v}" for k, v in sorted(DEFAULT_JUDGE_MODELS.items())))
    p.add_argument("--judge-effort", default="medium",
                   help="esfuerzo de razonamiento del juez (solo openai)")
    p.add_argument("--max-usd", type=float, default=DEFAULT_MAX_USD,
                   help="aborta antes de llamar a la API si el costo estimado lo supera")
    p.add_argument("--limit", type=int, default=0, help="solo los primeros N (no entra en tabla)")
    p.add_argument("--repeat", type=int, default=1,
                   help="número de repetición (2, 3, ...): guarda __rN sin pisar la corrida base")
    p.add_argument("--table-only", action="store_true", help="solo regenerar la tabla")
    p.add_argument("--check", action="store_true",
                   help="comparar con el resultado versionado sin escribir nada (gate de CI)")
    p.add_argument("--mlflow", action="store_true",
                   help="registrar en MLflow (con --table-only: todos los resultados guardados)")
    p.add_argument("--verbose", action="store_true")
    return p


def _run_check(args: argparse.Namespace) -> int:
    try:
        diffs = check(args)
    except (LLMError, JudgeError, BudgetError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    if diffs:
        print(f"Las evals cambiaron respecto de {result_path(args)}:", file=sys.stderr)
        for diff in diffs:
            print(f"  {diff}", file=sys.stderr)
        print("Si el cambio es intencional, regenerá el resultado y versionalo.",
              file=sys.stderr)
        return 1
    print(f"Evals sin cambios respecto de {result_path(args)}")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if args.judge in DEFAULT_JUDGE_MODELS \
            and (args.model or DEFAULT_MODELS[args.provider]) == judge_model(args):
        print("El juez debe ser un modelo distinto al generador.", file=sys.stderr)
        return 2
    if args.check:
        return _run_check(args)
    try:
        produced = [] if args.table_only else [run(args)]
    except (LLMError, JudgeError, BudgetError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    for path in produced:
        print(f"Resultado: {path}")
    print(write_table(RESULTS_DIR))
    if args.mlflow:
        saved = sorted(p for p in RESULTS_DIR.glob("*.json") if "__limit" not in p.name)
        to_log = produced or saved
        log_to_mlflow(to_log, Settings().mlflow_tracking_uri)
        print(f"Registrado en MLflow, experimento {EVALS_EXPERIMENT}: {len(to_log)} corridas")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
