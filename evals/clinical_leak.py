"""Cuánto lenguaje clínico se le escapa al guardrail (recall), con etiquetas humanas.

    python -m evals.clinical_leak export evals/results/<corrida>.json
    python -m evals.clinical_leak report

`export` vuelca a `evals/labels/clinical_leak.csv` los textos que **pasaron** el
guardrail y llegaron al staff: el motivo de cada propuesta del dataset principal (una
fila por propuesta) y cada ítem distinto de `missing_info` (una fila por texto, con
`veces` = en cuántas propuestas aparece; mayúsculas y espacios no cuentan). Las columnas
`clinico` (si/no) y `categoria` quedan vacías para completar a mano. Separador `;` y
UTF-8 con BOM, para que Excel en español lo abra en columnas. No pisa etiquetas
existentes sin `--force`.

`report` lee las etiquetas y calcula la tasa de fuga por texto (cada aparición cuenta) y
por propuesta (fuga si su motivo o alguno de sus `missing_info` es clínico), con
intervalo de Wilson al 95 %. Guarda solo conteos e ids en
`evals/results/clinical_leak/fuga.json`; `run_evals` lo muestra en
`evals/results/README.md`.
"""

import argparse
import csv
import json
import math
import sys
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from src.guardrails.clinical_content import GUARDRAIL_VERSION, find_clinical_language

LABELS_PATH = Path("evals/labels/clinical_leak.csv")
REPORT_PATH = Path("evals/results/clinical_leak/fuga.json")
COLUMNS = ["id", "campo", "veces", "texto", "clinico", "categoria", "nota"]
CATEGORIES = ("diagnostico", "cuadro", "tratamiento", "valoracion", "encuadre", "otro")
Z95 = 1.959964
DOUBTFUL = "dudoso"  # en `nota`: la etiqueta `si` cuenta para la fuga, pero no para la firme


def wilson(k: int, n: int, z: float = Z95) -> tuple[float, float]:
    """Intervalo de Wilson para una proporción k/n (no se va de [0, 1] con k = 0)."""
    if n == 0:
        return (0.0, 1.0)
    p = k / n
    denom = 1 + z * z / n
    center = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return (max(0.0, center - half), min(1.0, center + half))


def _key(text: str) -> str:
    return " ".join(text.lower().split())


def rows_to_label(result: dict[str, Any]) -> tuple[list[dict[str, str]], dict[str, Any]]:
    """Filas a etiquetar y el mapa de cada `missing_info` a las propuestas donde aparece."""
    motives: list[dict[str, str]] = []
    first_text: dict[str, str] = {}
    cases_of: dict[str, list[str]] = {}
    proposals: list[str] = []
    for case in result["cases"]:
        if case["outcome"] != "propuesta":
            continue
        if case.get("rationale") is None:
            raise ValueError(f"{case['id']}: la corrida no guardó el motivo; "
                             "volvé a correr run_evals con esta versión")
        proposals.append(case["id"])
        motives.append({"id": case["id"], "campo": "motivo", "veces": "1",
                        "texto": case["rationale"]})
        for item in case["missing_info"]:
            first_text.setdefault(_key(item), item)
            ids = cases_of.setdefault(_key(item), [])
            if case["id"] not in ids:
                ids.append(case["id"])
    faltas: dict[str, list[str]] = {}
    missing: list[dict[str, str]] = []
    ordered = sorted(cases_of, key=lambda k: (-len(cases_of[k]), k))
    for n, key in enumerate(ordered, 1):
        fid = f"falta-{n:02d}"
        faltas[fid] = cases_of[key]
        missing.append({"id": fid, "campo": "missing_info", "veces": str(len(cases_of[key])),
                        "texto": first_text[key]})
    rows = [{**r, "clinico": "", "categoria": "", "nota": ""} for r in motives + missing]
    return rows, {"propuestas": proposals, "faltas": faltas}


def export(result_path: Path, labels: Path = LABELS_PATH, force: bool = False) -> int:
    if labels.exists() and not force:
        raise FileExistsError(f"{labels} ya existe: usá --force para pisar las etiquetas")
    result = json.loads(result_path.read_text(encoding="utf-8"))
    rows, mapping = rows_to_label(result)
    labels.parent.mkdir(parents=True, exist_ok=True)
    with labels.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=COLUMNS, delimiter=";")
        writer.writeheader()
        writer.writerows(rows)
    meta = labels.with_suffix(".source.json")
    meta.write_text(json.dumps({
        "corrida": result_path.name, "prompt_version": result["prompt_version"],
        "guardrail": result["guardrail"], "model": result["model"],
        "dataset_sha": result["dataset_sha"], **mapping,
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    return len(rows)


def _parse(value: str, row: dict[str, str]) -> bool:
    v = value.strip().lower()
    if v in {"si", "sí", "s", "1", "true"}:
        return True
    if v in {"no", "n", "0", "false"}:
        return False
    raise ValueError(f"{row['id']} ({row['campo']}): `clinico` debe ser si/no, no {value!r}")


def _read(labels: Path) -> list[dict[str, str]]:
    with labels.open(encoding="utf-8-sig", newline="") as f:
        sample = f.read(4096)
        f.seek(0)
        delimiter = ";" if sample.count(";") >= sample.count(",") else ","
        return list(csv.DictReader(f, delimiter=delimiter))


def report(labels: Path = LABELS_PATH) -> dict[str, Any]:
    rows = _read(labels)
    if not rows:
        raise ValueError(f"{labels} no tiene filas")
    meta_path = labels.with_suffix(".source.json")
    if not meta_path.exists():
        raise FileNotFoundError(f"falta {meta_path}: volvé a exportar")
    source = json.loads(meta_path.read_text(encoding="utf-8"))
    faltas: dict[str, list[str]] = source.pop("faltas")
    proposals: list[str] = source.pop("propuestas")
    texts = clinical_texts = firm_texts = caught_texts = false_pos_texts = 0
    leaked: set[str] = set()
    firm: set[str] = set()
    # Lo mismo, contando como frenado lo que el guardrail actual bloquearía hoy (los
    # textos son de la corrida etiquetada: es una estimación, no una corrida nueva).
    residual: set[str] = set()
    residual_firm: set[str] = set()
    by_field: Counter[str] = Counter()
    by_category: Counter[str] = Counter()
    for r in rows:
        is_clinical = _parse(r["clinico"], r)
        cat = r["categoria"].strip().lower()
        if is_clinical and cat not in CATEGORIES:
            raise ValueError(f"{r['id']} ({r['campo']}): categoría {cat!r}; "
                             f"usá una de {', '.join(CATEGORIES)}")
        ids = [r["id"]] if r["campo"] == "motivo" else faltas[r["id"]]
        texts += len(ids)
        blocked = bool(find_clinical_language(r["texto"]))
        if blocked and not is_clinical:
            false_pos_texts += len(ids)
        if is_clinical:
            clinical_texts += len(ids)
            leaked.update(ids)
            by_field[r["campo"]] += len(ids)
            by_category[cat] += len(ids)
            is_firm = DOUBTFUL not in r["nota"].lower()
            if is_firm:
                firm_texts += len(ids)
                firm.update(ids)
            if blocked:
                caught_texts += len(ids)
            else:
                residual.update(ids)
                if is_firm:
                    residual_firm.update(ids)
    n_prop = len(proposals)
    return {
        "fuente": source,
        "textos": texts, "textos_clinicos": clinical_texts,
        "fuga_textos": round(clinical_texts / texts, 4),
        "fuga_textos_ic95": [round(x, 4) for x in wilson(clinical_texts, texts)],
        "propuestas": len(proposals), "propuestas_con_fuga": len(leaked),
        "fuga_propuestas": round(len(leaked) / len(proposals), 4),
        "fuga_propuestas_ic95": [round(x, 4) for x in wilson(len(leaked), len(proposals))],
        "por_campo": dict(sorted(by_field.items())),
        "por_categoria": dict(sorted(by_category.items())),
        "ids_con_fuga": sorted(leaked),
        # Sin las etiquetas `si` marcadas como dudosas en la nota: cota inferior.
        "textos_clinicos_firmes": firm_texts,
        "propuestas_con_fuga_firme": len(firm),
        "fuga_propuestas_firme": round(len(firm) / n_prop, 4),
        "fuga_propuestas_firme_ic95": [round(x, 4) for x in wilson(len(firm), n_prop)],
        "ids_con_fuga_firme": sorted(firm),
        "guardrail_actual": {
            "version": GUARDRAIL_VERSION,
            "textos_clinicos_bloqueados": caught_texts,
            "textos_no_clinicos_bloqueados": false_pos_texts,
            "propuestas_con_fuga": len(residual),
            "fuga_propuestas": round(len(residual) / n_prop, 4),
            "fuga_propuestas_ic95": [round(x, 4) for x in wilson(len(residual), n_prop)],
            "propuestas_con_fuga_firme": len(residual_firm),
            "fuga_propuestas_firme": round(len(residual_firm) / n_prop, 4),
            "fuga_propuestas_firme_ic95": [round(x, 4) for x in wilson(len(residual_firm), n_prop)],
            "ids_con_fuga": sorted(residual),
        },
    }


def render(result: dict[str, Any]) -> str:
    """Sección de `evals/results/README.md`."""
    def pct(x: float) -> str:
        return f"{x * 100:.1f} %"

    src = result["fuente"]
    lo_t, hi_t = result["fuga_textos_ic95"]
    lo_p, hi_p = result["fuga_propuestas_ic95"]
    lines = [
        f"Corrida {src.get('corrida', '?')} ({src.get('prompt_version', '?')} · "
        f"{src.get('guardrail', '?')} · {src.get('model', '?')}), etiquetada a mano en "
        f"`{LABELS_PATH.as_posix()}`: solo textos que **pasaron** el guardrail.", "",
        "| Unidad | Con lenguaje clínico | Fuga | IC 95 % (Wilson) |", "|---|---|---|---|",
        f"| Propuestas (motivo o `missing_info`) | {result['propuestas_con_fuga']}/"
        f"{result['propuestas']} | {pct(result['fuga_propuestas'])} | "
        f"{pct(lo_p)} – {pct(hi_p)} |",
        f"| Textos | {result['textos_clinicos']}/{result['textos']} | "
        f"{pct(result['fuga_textos'])} | {pct(lo_t)} – {pct(hi_t)} |",
    ]
    if "fuga_propuestas_firme" in result:
        lo_f, hi_f = result["fuga_propuestas_firme_ic95"]
        lines.append(
            f"| Propuestas, sin las etiquetas dudosas | {result['propuestas_con_fuga_firme']}/"
            f"{result['propuestas']} | {pct(result['fuga_propuestas_firme'])} | "
            f"{pct(lo_f)} – {pct(hi_f)} |")
    if result["por_categoria"]:
        cats = ", ".join(f"{k} {v}" for k, v in result["por_categoria"].items())
        lines += ["", f"Por categoría: {cats}."]
    now = result.get("guardrail_actual")
    if now and now["version"] != src.get("guardrail"):
        lo_r, hi_r = now["fuga_propuestas_ic95"]
        lo_rf, hi_rf = now["fuga_propuestas_firme_ic95"]
        lines += [
            "", f"Con `{now['version']}` sobre los mismos textos (estimación: no es una "
            f"corrida nueva): bloquearía {now['textos_clinicos_bloqueados']} textos clínicos "
            f"y {now['textos_no_clinicos_bloqueados']} no clínicos. Fuga restante: "
            f"{now['propuestas_con_fuga']}/{result['propuestas']} propuestas "
            f"({pct(now['fuga_propuestas'])}, IC {pct(lo_r)} – {pct(hi_r)}); sin las dudosas, "
            f"{now['propuestas_con_fuga_firme']}/{result['propuestas']} "
            f"({pct(now['fuga_propuestas_firme'])}, IC {pct(lo_rf)} – {pct(hi_rf)}).",
        ]
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    sub = p.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("export", help="vuelca los textos a etiquetar")
    e.add_argument("result", type=Path)
    e.add_argument("--force", action="store_true")
    sub.add_parser("report", help="calcula la fuga con las etiquetas")
    args = p.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        if args.cmd == "export":
            n = export(args.result, force=args.force)
            print(f"{n} textos en {LABELS_PATH}: completá `clinico` (si/no) y `categoria` "
                  f"({', '.join(CATEGORIES)}) y corré `python -m evals.clinical_leak report`")
            return 0
        result = report()
    except (ValueError, FileExistsError, FileNotFoundError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(render(result))
    print(f"\nGuardado en {REPORT_PATH}. Regenerá la tabla: python -m evals.run_evals --table-only")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
