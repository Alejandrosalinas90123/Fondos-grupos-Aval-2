"""Posición de cada fondo Aval frente a fondos parecidos de otras administradoras.

Fondos parecidos = mismo subtipo en la Superintendencia (mercado monetario, tipo general,
inmobiliario, bursátil) y mismo nivel de riesgo calculado por volatilidad. Se usan las
mismas reglas del dashboard (participación con más inversionistas, rentabilidad del último
año como media geométrica de 52 semanas). Solo para el modo asesor de la guía.
"""
from __future__ import annotations

import datetime as dt

import pandas as pd

from . import datos, metricas


def descargar(fin: dt.date) -> pd.DataFrame:
    return datos.descargar_fechas(datos.semanas(fin, 53))


def posiciones(sem: pd.DataFrame, fin: dt.date) -> dict[str, dict]:
    tabla, _ = metricas.resumen(sem, fin)
    tabla = tabla.dropna(subset=["r1", "riesgo"])
    # Abiertos se comparan con abiertos: fuera fondos cerrados y de sentencias, que no son alternativa para el cliente
    tabla["cerrado"] = tabla["nombre_patrimonio"].str.upper().str.contains("CERRAD|SENTENCIA|CAPITAL PRIVADO", regex=True)
    out = {}
    for f in tabla[tabla["aval"]].itertuples():
        pares = tabla[(tabla["nombre_subtipo_patrimonio"] == f.nombre_subtipo_patrimonio)
                      & (tabla["riesgo"] == f.riesgo) & (tabla["cerrado"] == f.cerrado)]
        otros = pares[~pares["aval"]]
        if len(otros) < 3:
            continue
        mejor = otros.sort_values("r1", ascending=False).head(3)
        out[f.fondo_id] = {
            "grupo": f"{f.nombre_subtipo_patrimonio.replace('FIC ', '').capitalize()} · {f.riesgo.lower()}",
            "n": int(len(pares)),
            "puesto": int((pares["r1"] > f.r1).sum() + 1),
            "mediana": round(float(pares["r1"].median()), 5),
            "puntos": [round(float(x), 5) for x in pares["r1"].sort_values()],
            "mejores": [[m.nombre, m.administradora, round(float(m.r1), 5)] for m in mejor.itertuples()],
        }
    return out
