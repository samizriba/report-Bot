"""Service Python de ReportBot : /analyze, /validate, /render, /health."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import uuid
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from jinja2 import Environment, FileSystemLoader, select_autoescape
from pydantic import BaseModel

import analysis
import validator

DATA_DIR = Path(os.getenv("DATA_DIR", "./data")).resolve()
MAX_UPLOAD_MB = float(os.getenv("MAX_UPLOAD_MB", "10"))
TEMPLATES = Path(__file__).parent / "templates"
JOB_RE = re.compile(r"^[0-9a-f]{12}$")

app = FastAPI(title="ReportBot analyzer", version="1.0.0")

html_env = Environment(loader=FileSystemLoader(TEMPLATES), autoescape=select_autoescape(["html", "j2"]))
tex_env = Environment(
    loader=FileSystemLoader(TEMPLATES),
    block_start_string="<%", block_end_string="%>",
    variable_start_string="<<", variable_end_string=">>",
    comment_start_string="<#", comment_end_string="#>",
)

_TEX_MAP = {
    "\\": r"\textbackslash{}", "&": r"\&", "%": r"\%", "$": r"\$", "#": r"\#",
    "_": r"\_", "{": r"\{", "}": r"\}", "~": r"\textasciitilde{}", "^": r"\textasciicircum{}",
}


def tex_escape(value: Any) -> str:
    return "".join(_TEX_MAP.get(c, c) for c in str(value if value is not None else ""))


tex_env.filters["tex"] = tex_escape

LABELS = {
    "fr": {"summary": "Résumé", "reco": "Recommandations", "limits": "Limites", "data": "Données", "rows": "lignes", "cols": "colonnes", "missing": "valeurs manquantes", "generated": "Rapport généré automatiquement par ReportBot", "objective": "Objectif"},
    "en": {"summary": "Summary", "reco": "Recommendations", "limits": "Limitations", "data": "Data", "rows": "rows", "cols": "columns", "missing": "missing values", "generated": "Report generated automatically by ReportBot", "objective": "Objective"},
}


def job_dir(job_id: str) -> Path:
    if not JOB_RE.match(job_id):
        raise HTTPException(400, "job_id invalide")
    d = DATA_DIR / job_id
    if not d.exists():
        raise HTTPException(404, "job inconnu")
    return d


@app.get("/health")
def health():
    return {"status": "ok", "weasyprint": _has_weasyprint(), "pdflatex": shutil.which("pdflatex") is not None}


def _has_weasyprint() -> bool:
    try:
        import weasyprint  # noqa: F401
        return True
    except Exception:
        return False


@app.post("/analyze")
async def analyze(file: UploadFile = File(...)):
    raw = await file.read()
    if len(raw) > MAX_UPLOAD_MB * 1024 * 1024:
        raise HTTPException(413, f"Fichier trop gros (max {MAX_UPLOAD_MB:g} Mo)")
    try:
        df = analysis.read_table(raw, file.filename or "")
        job_id = uuid.uuid4().hex[:12]
        stats = analysis.analyze_dataframe(df, DATA_DIR / job_id / "charts")
    except analysis.InvalidDataError as e:
        raise HTTPException(422, str(e))
    stats["source_file"] = file.filename
    return {"job_id": job_id, "stats": stats}


class SqlRequest(BaseModel):
    connection_url: str
    query: str


@app.post("/analyze_sql")
def analyze_sql(req: SqlRequest):
    try:
        df = analysis.read_sql(req.connection_url, req.query)
        job_id = uuid.uuid4().hex[:12]
        stats = analysis.analyze_dataframe(df, DATA_DIR / job_id / "charts")
    except analysis.InvalidDataError as e:
        raise HTTPException(422, str(e))
    stats["source_file"] = "requete SQL"
    return {"job_id": job_id, "stats": stats}


class ValidateRequest(BaseModel):
    narrative: dict
    stats: dict
    tolerance: float = 0.01


@app.post("/validate")
def validate(req: ValidateRequest):
    schema_errors = validator.check_schema(req.narrative)
    result = validator.validate_narrative(req.narrative, req.stats, req.tolerance)
    result["schema_errors"] = schema_errors
    result["valid"] = result["valid"] and not schema_errors
    return result


class RenderRequest(BaseModel):
    job_id: str
    narrative: dict
    stats: dict
    format: str = "pdf"  # pdf | latex
    lang: str = "fr"
    objective: str = ""


@app.post("/render")
def render(req: RenderRequest):
    d = job_dir(req.job_id)
    charts_dir = d / "charts"
    lang = req.lang if req.lang in LABELS else "fr"
    chart_by_id = {c["id"]: c for c in req.stats.get("charts", [])}
    sections = []
    for s in req.narrative.get("sections", []) or []:
        ch = chart_by_id.get(s.get("graphique") or "")
        sections.append({"titre": s.get("titre", ""), "texte": s.get("texte", ""), "chart": ch})
    ctx = {
        "n": req.narrative, "sections": sections, "stats": req.stats, "L": LABELS[lang],
        "lang": lang, "objective": req.objective, "charts_dir": str(charts_dir),
    }
    files = []
    if req.format == "latex":
        tex = tex_env.get_template("report.tex.j2").render(**ctx)
        (d / "rapport.tex").write_text(tex, encoding="utf-8")
        files.append("rapport.tex")
        if shutil.which("pdflatex"):
            for _ in range(2):
                subprocess.run(
                    ["pdflatex", "-interaction=nonstopmode", "-halt-on-error", "rapport.tex"],
                    cwd=d, capture_output=True, timeout=120,
                )
            if (d / "rapport.pdf").exists():
                files.append("rapport.pdf")
    else:
        html = html_env.get_template("report.html.j2").render(**ctx)
        (d / "rapport.html").write_text(html, encoding="utf-8")
        try:
            from weasyprint import HTML
            HTML(string=html, base_url=str(d) + "/").write_pdf(str(d / "rapport.pdf"))
            files.append("rapport.pdf")
        except Exception as e:
            raise HTTPException(500, f"Echec du rendu PDF : {e}")
        files.append("rapport.html")
    return {"job_id": req.job_id, "files": files, "urls": {f: f"/files/{req.job_id}/{f}" for f in files}}


@app.get("/files/{job_id}/{name}")
def get_file(job_id: str, name: str):
    d = job_dir(job_id)
    if not re.match(r"^[\w.\-]+$", name):
        raise HTTPException(400, "nom invalide")
    p = d / name
    if not p.is_file():
        p = d / "charts" / name
    if not p.is_file():
        raise HTTPException(404, "fichier introuvable")
    return FileResponse(p)
