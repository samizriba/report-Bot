"""Validation anti-hallucination : tout nombre cite dans le texte du LLM doit
exister dans stats.json (tolerance relative, 1 % par defaut)."""
from __future__ import annotations

import re
from typing import Any

# 1 234,5 | 1.234,5 | 12,5 | 12.5 | 1234 | -3,2
NUM_RE = re.compile(
    r"(?<![\w.])-?\d{1,3}(?:[   .,]\d{3})+(?:[.,]\d+)?(?![\w])"
    r"|(?<![\w.])-?\d+(?:[.,]\d+)?"
)
# Les petits entiers (enumerations, "3 recommandations", "top 5") ne sont pas controles.
IGNORE_INT_MAX = 10


def parse_number(token: str) -> float | None:
    t = token.replace(" ", "").replace(" ", "").replace(" ", "")
    if "," in t and "." in t:
        # le dernier separateur rencontre est le separateur decimal
        if t.rfind(",") > t.rfind("."):
            t = t.replace(".", "").replace(",", ".")
        else:
            t = t.replace(",", "")
    elif t.count(",") > 1:
        t = t.replace(",", "")
    elif t.count(".") > 1:
        t = t.replace(".", "")
    elif "," in t:
        t = t.replace(",", ".")  # convention francaise
    try:
        return float(t)
    except ValueError:
        return None


def flatten_numbers(obj: Any, acc: set[float] | None = None) -> set[float]:
    acc = set() if acc is None else acc
    if isinstance(obj, bool):
        return acc
    if isinstance(obj, (int, float)):
        acc.add(float(obj))
    elif isinstance(obj, dict):
        for k, v in obj.items():
            if k == "charts":
                continue
            flatten_numbers(v, acc)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            flatten_numbers(v, acc)
    elif isinstance(obj, str):
        # dates / libelles contenant des nombres (ex. "2024-03-01", "Magasin 3")
        for m in re.findall(r"\d+(?:\.\d+)?", obj):
            acc.add(float(m))
    return acc


def _close(x: float, ref: float, tol: float) -> bool:
    if ref == 0:
        return abs(x) < 1e-9
    return abs(x - ref) / abs(ref) <= tol


def _texts(narrative: dict) -> list[tuple[str, str]]:
    out = [("titre", narrative.get("titre", "")), ("resume", narrative.get("resume", ""))]
    for i, s in enumerate(narrative.get("sections", []) or []):
        out.append((f"sections[{i}].titre", s.get("titre", "")))
        out.append((f"sections[{i}].texte", s.get("texte", "")))
    for key in ("recommandations", "limites"):
        for i, t in enumerate(narrative.get(key, []) or []):
            out.append((f"{key}[{i}]", t if isinstance(t, str) else str(t)))
    return out


def validate_narrative(narrative: dict, stats: dict, tol: float = 0.01) -> dict:
    allowed = flatten_numbers(stats)
    # complement a 100 d'un pourcentage (ex. 18 % manquants -> 82 % complets)
    allowed |= {round(100 - a, 2) for a in list(allowed) if 0 <= a <= 100}
    unknown = []
    checked = 0
    for where, text in _texts(narrative):
        for m in NUM_RE.finditer(text or ""):
            tok = m.group(0)
            val = parse_number(tok)
            if val is None:
                continue
            if abs(val) <= IGNORE_INT_MAX and float(val).is_integer():
                continue
            checked += 1
            if not any(_close(abs(val), abs(a), tol) for a in allowed):
                unknown.append({"where": where, "token": tok, "value": val})
    return {"valid": not unknown, "checked": checked, "unknown_numbers": unknown, "tolerance": tol}


def check_schema(narrative: dict) -> list[str]:
    errs = []
    for k in ("titre", "resume", "sections", "recommandations", "limites"):
        if k not in narrative:
            errs.append(f"champ manquant : {k}")
    if not isinstance(narrative.get("sections", []), list):
        errs.append("sections doit etre une liste")
    for i, s in enumerate(narrative.get("sections", []) or []):
        if not isinstance(s, dict) or "titre" not in s or "texte" not in s:
            errs.append(f"sections[{i}] invalide (titre/texte requis)")
    return errs
