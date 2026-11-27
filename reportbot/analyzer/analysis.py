"""Profilage, statistiques et graphiques. Aucun LLM ici : tout est deterministe."""
from __future__ import annotations

import io
import math
import warnings
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

warnings.filterwarnings("ignore")

MAX_NUMERIC_CHARTS = 3
MAX_CATEGORY_CHARTS = 2
TOP_N = 5


class InvalidDataError(ValueError):
    """Fichier illisible ou inexploitable."""


# ----------------------------------------------------------------------------
# Lecture
# ----------------------------------------------------------------------------
def read_table(raw: bytes, filename: str = "") -> pd.DataFrame:
    if filename and not filename.lower().endswith((".csv", ".tsv")):
        raise InvalidDataError("Extension non supportee (CSV attendu).")
    if b"\x00" in raw[:4096]:
        raise InvalidDataError("Fichier binaire : ce n'est pas un CSV.")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("latin-1")
    try:
        df = pd.read_csv(io.StringIO(text), sep=None, engine="python")
    except Exception as e:
        raise InvalidDataError(f"CSV illisible : {e}") from e
    df.columns = [str(c).strip() for c in df.columns]
    df = df.dropna(how="all").dropna(axis=1, how="all")
    if df.shape[1] < 2:
        raise InvalidDataError("Au moins 2 colonnes sont necessaires.")
    if df.shape[0] < 2:
        raise InvalidDataError("Au moins 2 lignes sont necessaires.")
    return df


def read_sql(connection_url: str, query: str) -> pd.DataFrame:
    from sqlalchemy import create_engine

    if not query.strip().lower().startswith(("select", "with")):
        raise InvalidDataError("Seules les requetes SELECT sont autorisees.")
    try:
        with create_engine(connection_url).connect() as conn:
            df = pd.read_sql_query(query, conn)
    except Exception as e:
        raise InvalidDataError(f"Requete SQL impossible : {e}") from e
    if df.shape[1] < 2 or df.shape[0] < 2:
        raise InvalidDataError("Resultat SQL trop petit (2 colonnes et 2 lignes minimum).")
    return df


# ----------------------------------------------------------------------------
# Nettoyage / typage
# ----------------------------------------------------------------------------
def _to_numeric_fr(s: pd.Series) -> pd.Series:
    cleaned = (
        s.astype(str)
        .str.strip()
        .str.replace(" ", "", regex=False)
        .str.replace(" ", "", regex=False)
        .str.replace("%", "", regex=False)
        .str.replace("€", "", regex=False)
        .str.replace(",", ".", regex=False)
    )
    return pd.to_numeric(cleaned, errors="coerce")


_DATE_RE = r"^\s*(\d{4}[-/.]\d{1,2}[-/.]\d{1,2}|\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4})([ T].*)?$"


def _parse_dates(s: pd.Series) -> pd.Series | None:
    """Detecte des dates ISO (AAAA-MM-JJ) ou JJ/MM/AAAA, formats melanges toleres."""
    txt = s.dropna().astype(str)
    if txt.empty or txt.str.match(_DATE_RE).mean() < 0.8:
        return None
    out = pd.Series(pd.NaT, index=s.index, dtype="datetime64[us]")
    iso = s.astype(str).str.match(r"^\s*\d{4}[-/.]")
    out[iso] = pd.to_datetime(s[iso], errors="coerce", format="mixed")
    out[~iso & s.notna()] = pd.to_datetime(s[~iso & s.notna()], errors="coerce", format="mixed", dayfirst=True)
    return out


def coerce_types(df: pd.DataFrame) -> tuple[pd.DataFrame, list[str]]:
    """Convertit les colonnes texte numeriques / dates. Retourne aussi des notes."""
    df = df.copy()
    notes: list[str] = []
    for col in df.columns:
        if pd.api.types.is_numeric_dtype(df[col]) or pd.api.types.is_bool_dtype(df[col]):
            continue
        s = df[col]
        non_null = int(s.notna().sum())
        if non_null == 0:
            continue
        num = _to_numeric_fr(s.where(s.notna()))
        ok = int(num.notna().sum())
        if ok / non_null >= 0.8:
            bad = non_null - ok
            df[col] = num
            if bad:
                notes.append(f"Colonne '{col}' : {bad} valeur(s) non numerique(s) ignoree(s).")
            continue
        parsed = _parse_dates(s)
        if parsed is not None and parsed.notna().sum() / non_null >= 0.8:
            df[col] = parsed
    return df, notes


# ----------------------------------------------------------------------------
# Statistiques
# ----------------------------------------------------------------------------
def _r(x, nd: int = 2):
    if x is None:
        return None
    x = float(x)
    if math.isnan(x) or math.isinf(x):
        return None
    return round(x, nd)


def _kind(s: pd.Series) -> str:
    if pd.api.types.is_bool_dtype(s):
        return "categorical"
    if pd.api.types.is_numeric_dtype(s):
        return "numeric"
    if pd.api.types.is_datetime64_any_dtype(s):
        return "datetime"
    return "categorical"


def compute_stats(df: pd.DataFrame, notes: list[str] | None = None) -> dict:
    n = len(df)
    columns = []
    for col in df.columns:
        s = df[col]
        kind = _kind(s)
        missing = int(s.isna().sum())
        info: dict = {
            "name": col,
            "kind": kind,
            "dtype": str(s.dtype),
            "missing": missing,
            "missing_pct": _r(100 * missing / n),
            "unique": int(s.nunique(dropna=True)),
        }
        if kind == "numeric" and s.notna().any():
            info["numeric"] = {
                "mean": _r(s.mean()),
                "median": _r(s.median()),
                "std": _r(s.std()),
                "min": _r(s.min()),
                "max": _r(s.max()),
                "q1": _r(s.quantile(0.25)),
                "q3": _r(s.quantile(0.75)),
                "sum": _r(s.sum()),
            }
        elif kind == "datetime" and s.notna().any():
            info["datetime"] = {"min": str(s.min().date()), "max": str(s.max().date())}
        elif kind == "categorical":
            vc = s.dropna().astype(str).value_counts().head(TOP_N)
            info["top_values"] = [
                {"value": str(k), "count": int(v), "pct": _r(100 * v / n)} for k, v in vc.items()
            ]
        columns.append(info)

    num_cols = [c["name"] for c in columns if c["kind"] == "numeric" and c["unique"] > 1]
    correlations = []
    if len(num_cols) >= 2:
        corr = df[num_cols].corr(numeric_only=True)
        pairs = []
        for i, a in enumerate(num_cols):
            for b in num_cols[i + 1 :]:
                r = corr.loc[a, b]
                if pd.notna(r):
                    pairs.append((a, b, float(r)))
        pairs.sort(key=lambda t: abs(t[2]), reverse=True)
        correlations = [{"a": a, "b": b, "r": _r(r)} for a, b, r in pairs[:TOP_N]]

    trends = []
    dt_cols = [c["name"] for c in columns if c["kind"] == "datetime"]
    if dt_cols and num_cols:
        dcol = dt_cols[0]
        for ncol in num_cols[:3]:
            sub = df[[dcol, ncol]].dropna().sort_values(dcol)
            if len(sub) < 4:
                continue
            half = len(sub) // 2
            first, second = sub[ncol].iloc[:half].mean(), sub[ncol].iloc[half:].mean()
            change = None if first == 0 else 100 * (second - first) / abs(first)
            trends.append(
                {
                    "column": ncol,
                    "over": dcol,
                    "mean_first_half": _r(first),
                    "mean_second_half": _r(second),
                    "change_pct": _r(change),
                    "direction": "hausse" if second > first else "baisse" if second < first else "stable",
                }
            )

    return {
        "n_rows": n,
        "n_cols": int(df.shape[1]),
        "duplicate_rows": int(df.duplicated().sum()),
        "total_missing_cells": int(df.isna().sum().sum()),
        "columns": columns,
        "correlations": correlations,
        "trends": trends,
        "notes": notes or [],
    }


# ----------------------------------------------------------------------------
# Graphiques
# ----------------------------------------------------------------------------
def _save(fig, path: Path) -> None:
    fig.tight_layout()
    fig.savefig(path, dpi=130)
    plt.close(fig)


def make_charts(df: pd.DataFrame, stats: dict, out_dir: Path) -> list[dict]:
    out_dir.mkdir(parents=True, exist_ok=True)
    charts: list[dict] = []
    cols = {c["name"]: c for c in stats["columns"]}
    num = [c for c, i in cols.items() if i["kind"] == "numeric" and i["unique"] > 1]
    cat = [c for c, i in cols.items() if i["kind"] == "categorical" and 1 < i["unique"] <= 30]
    dts = [c for c, i in cols.items() if i["kind"] == "datetime"]

    for i, c in enumerate(num[:MAX_NUMERIC_CHARTS], 1):
        fig, ax = plt.subplots(figsize=(6, 3.6))
        ax.hist(df[c].dropna(), bins=20, color="#2f6fb0", edgecolor="white")
        ax.set_title(f"Distribution de {c}")
        ax.set_xlabel(c)
        ax.set_ylabel("Effectif")
        fn = f"hist_{i}.png"
        _save(fig, out_dir / fn)
        charts.append({"id": f"hist_{i}", "file": fn, "title": f"Distribution de {c}", "type": "histogram", "columns": [c]})

    for i, c in enumerate(cat[:MAX_CATEGORY_CHARTS], 1):
        vc = df[c].dropna().astype(str).value_counts().head(8)
        fig, ax = plt.subplots(figsize=(6, 3.6))
        ax.barh(list(vc.index[::-1]), list(vc.values[::-1]), color="#3a9d6e")
        ax.set_title(f"Repartition de {c}")
        ax.set_xlabel("Effectif")
        fn = f"bar_{i}.png"
        _save(fig, out_dir / fn)
        charts.append({"id": f"bar_{i}", "file": fn, "title": f"Repartition de {c}", "type": "bar", "columns": [c]})

    if len(num) >= 2:
        m = df[num[:8]].corr(numeric_only=True)
        fig, ax = plt.subplots(figsize=(6, 4.6))
        im = ax.imshow(m.values, cmap="RdBu_r", vmin=-1, vmax=1)
        ax.set_xticks(range(len(m)), m.columns, rotation=45, ha="right")
        ax.set_yticks(range(len(m)), m.columns)
        for (y, x), v in np.ndenumerate(m.values):
            ax.text(x, y, f"{v:.2f}", ha="center", va="center", fontsize=7)
        fig.colorbar(im, ax=ax)
        ax.set_title("Matrice de correlation")
        _save(fig, out_dir / "corr.png")
        charts.append({"id": "corr", "file": "corr.png", "title": "Matrice de correlation", "type": "heatmap", "columns": num[:8]})

    if dts and num:
        d, n = dts[0], num[0]
        sub = df[[d, n]].dropna().sort_values(d)
        if len(sub) >= 4:
            fig, ax = plt.subplots(figsize=(6, 3.6))
            ax.plot(sub[d].to_numpy(), sub[n].to_numpy(), color="#c0562a", lw=1.2)
            ax.set_title(f"{n} dans le temps")
            ax.set_xlabel(d)
            ax.set_ylabel(n)
            fig.autofmt_xdate()
            _save(fig, out_dir / "time.png")
            charts.append({"id": "time", "file": "time.png", "title": f"{n} dans le temps", "type": "line", "columns": [d, n]})

    return charts


def analyze_dataframe(df: pd.DataFrame, out_dir: Path) -> dict:
    df, notes = coerce_types(df)
    stats = compute_stats(df, notes)
    try:
        stats["charts"] = make_charts(df, stats, out_dir)
    except Exception as e:  # un graphique rate ne doit pas bloquer le rapport
        stats["charts"] = []
        stats["notes"].append(f"Graphiques non generes : {e}")
    return stats
