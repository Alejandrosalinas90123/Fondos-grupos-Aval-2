"""Arma el JSON de datos y la página del dashboard."""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import numpy as np
import pandas as pd

from . import historia, metricas

PLANTILLA = Path(__file__).with_name("plantilla.html")


def _r(x, n=5):
    return None if x is None or (isinstance(x, float) and not np.isfinite(x)) or pd.isna(x) else round(float(x), n)


def datos_dashboard(tabla: pd.DataFrame, rep: pd.DataFrame, cierres: pd.DataFrame, mensual: pd.DataFrame,
                    comp: pd.DataFrame, comp_prev: pd.DataFrame, fin: dt.date) -> dict:
    aval = tabla[tabla["aval"]].copy()
    ids = set(aval["fondo_id"])
    anual = historia.anual_calendario(cierres, rep, fin)
    anual = anual[anual["fondo_id"].isin(ids)]
    movil = historia.rent_12m_movil(rep[rep["fondo_id"].isin(ids)])
    hist = historia.historico_mensual(mensual, rep[rep["fondo_id"].isin(ids)], fin)

    def comp_de(df, codigo):
        if df is None or df.empty:
            return None, {}
        x = df[df["codigo_negocio"].astype(str) == str(codigo)]
        if x.empty:
            return None, {}
        out = {}
        for dim, g in x.groupby("dimension"):
            out[dim] = [[c, _r(p)] for c, p in zip(g["categoria"], g["peso"])]
        return str(x["corte"].iloc[0]), out

    fondos = []
    for f in aval.sort_values("valor_fondo", ascending=False).itertuples():
        corte, cmp = comp_de(comp, f.codigo_negocio)
        corte_ant, cmp_ant = comp_de(comp_prev, f.codigo_negocio)
        if corte_ant == corte:
            corte_ant, cmp_ant = None, {}
        a = anual[anual["fondo_id"] == f.fondo_id].sort_values("anio")
        m = movil[movil["fondo_id"] == f.fondo_id]
        h = hist[hist["fondo_id"] == f.fondo_id]
        # Rentabilidad 12 meses: mensual antes de que empiece la serie semanal, semanal después
        ini_sem = m["fecha_corte"].min() if len(m) else fin
        r12 = [[str(d), _r(v)] for d, v in zip(h["fecha_corte"], h["r12"]) if d < ini_sem and pd.notna(v)]
        r12 += [[str(d), _r(v)] for d, v in zip(m["fecha_corte"], m["r12"])]
        fondos.append({
            "id": f.fondo_id, "nombre": f.nombre, "nombre_largo": f.nombre_patrimonio,
            "codigo": f.codigo_negocio, "tipo": f.nombre_subtipo_patrimonio.replace("FIC ", "").capitalize(),
            "riesgo": f.riesgo, "vol": _r(f.vol), "r1": _r(f.r1), "r3": _r(getattr(f, "r3", None)),
            "ret_sem": _r(f.ret_ultima_sem, 7),
            "valor": _r(f.valor_fondo / 1e6, 0), "valor_ant": _r(f.valor_fondo_sem_ant / 1e6, 0),
            "inv": int(f.inversionistas), "inv_ant": None if pd.isna(f.inversionistas_sem_ant) else int(f.inversionistas_sem_ant),
            "anual": [[int(y), _r(v), bool(p)] for y, v, p in zip(a["anio"], a["rent"], a["parcial"])],
            "r12": r12,
            "crec": [[str(d), _r(v, 0)] for d, v in zip(h["fecha_corte"], h["indice"])],
            "comp": cmp, "comp_corte": corte, "comp_ant": cmp_ant, "comp_corte_ant": corte_ant,
        })
    return {"fecha": str(fin), "generado": dt.datetime.now(dt.timezone(dt.timedelta(hours=-5))).strftime("%Y-%m-%d %H:%M"),
            "riesgos": metricas.ORDEN_RIESGO,
            "umbrales": [u[0] for u in metricas.UMBRALES[:-1]],
            "fondos": fondos}


def escribir_sitio(datos: dict, destino: Path, plotly_js: Path | None = None,
                   nombre: str = "index.html") -> Path:
    destino.mkdir(parents=True, exist_ok=True)
    html = PLANTILLA.read_text(encoding="utf-8").replace(
        "/*__DATOS__*/null", json.dumps(datos, ensure_ascii=False, separators=(",", ":")))
    if plotly_js:  # versión autocontenida, sin depender del CDN
        html = html.replace("<script>\n// Carga la librería", "<script>" + plotly_js.read_text(encoding="utf-8") + "</script>\n<script>\n// Carga la librería", 1)
    vendor = Path(__file__).with_name("vendor") / "plotly-2.35.2.min.js"
    if vendor.exists() and not plotly_js:  # copia local de la librería de gráficas
        (destino / vendor.name).write_bytes(vendor.read_bytes())
    out = destino / nombre
    out.write_text(html, encoding="utf-8")
    return out
