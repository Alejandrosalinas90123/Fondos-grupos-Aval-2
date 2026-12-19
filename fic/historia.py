"""Rentabilidad por año calendario y serie de rentabilidad a 12 meses."""
from __future__ import annotations

import datetime as dt

import numpy as np
import pandas as pd

from . import metricas


def anual_calendario(cierres: pd.DataFrame, rep_semanal: pd.DataFrame, fin: dt.date) -> pd.DataFrame:
    """cierres: filas de los 31 de diciembre (todas las participaciones) de los fondos Aval.

    Año Y = valor unidad 31-dic-Y / 31-dic-(Y-1) - 1, en la participación con más
    inversionistas al cierre de Y (mismo código y participación en ambos extremos).
    El año en curso se calcula encadenando las rentabilidades semanales ("año corrido").
    """
    d = metricas.preparar(cierres)
    # El 1-ene-2016 (primer dato disponible) hace las veces del cierre de 2015
    d["anio"] = (pd.to_datetime(d["fecha_corte"]) - pd.Timedelta(days=1)).dt.year
    rep = metricas.representativa(d)
    llave = d.set_index(["fondo_id", "codigo_negocio", "tipo_participacion", "anio"])["valor_unidad_operaciones"]
    llave = llave[~llave.index.duplicated()]
    filas = []
    for r in rep.itertuples():
        prev = llave.get((r.fondo_id, r.codigo_negocio, r.tipo_participacion, r.anio - 1))
        if prev and prev > 0 and r.valor_unidad_operaciones > 0:
            filas.append({"fondo_id": r.fondo_id, "anio": r.anio,
                          "rent": r.valor_unidad_operaciones / prev - 1, "parcial": False})
    out = pd.DataFrame(filas)
    # Saltos imposibles del valor de unidad (fusiones, reexpresiones) no son rentabilidad
    out = out[out["rent"].between(-0.6, 1.0)]

    # Año corrido
    ini = dt.date(fin.year, 1, 1)
    s = rep_semanal[(rep_semanal["fecha_corte"] > ini) & (rep_semanal["fecha_corte"] <= fin)]
    s = s.dropna(subset=["ret_sem"])
    s = s[s["ret_sem"] > -0.5]
    semanas_totales = s["fecha_corte"].nunique()
    g = s.groupby("fondo_id")["ret_sem"]
    # Las semanas sin dato (cambio de código) se completan con la media geométrica del fondo
    ytd = np.expm1(g.apply(lambda x: np.log1p(x).mean()) * semanas_totales)
    ytd = ytd[g.size() >= semanas_totales * 0.8]
    out = pd.concat([out, pd.DataFrame({"fondo_id": ytd.index, "anio": fin.year,
                                        "rent": ytd.values, "parcial": True})], ignore_index=True)
    return out


def rent_12m_movil(rep_semanal: pd.DataFrame) -> pd.DataFrame:
    """Rentabilidad efectiva anual de las últimas 52 semanas, semana a semana."""
    s = rep_semanal[["fondo_id", "fecha_corte", "ret_sem"]].copy()
    s["lr"] = np.log1p(s["ret_sem"].where(s["ret_sem"] > -0.5))
    s = s.sort_values(["fondo_id", "fecha_corte"])
    roll = s.groupby("fondo_id")["lr"].rolling(52, min_periods=44).mean().reset_index(level=0, drop=True)
    s["r12"] = np.expm1(roll * 52)
    return s.dropna(subset=["r12"])[["fondo_id", "fecha_corte", "r12"]]


def historico_mensual(mensual: pd.DataFrame, rep_semanal: pd.DataFrame, fin: dt.date) -> pd.DataFrame:
    """Serie mensual desde 2016: crecimiento de 1.000.000 COP y rentabilidad de 12 meses.

    Cada mes usa la participación con más inversionistas; el retorno del mes solo se
    calcula si código y participación coinciden con el mes anterior. Los meses sin
    retorno (cambios de código) se completan con el promedio de los meses vecinos.
    El tramo desde el último cierre de mes hasta la fecha de corte se toma de los datos semanales.
    """
    rep = metricas.representativa(metricas.preparar(mensual)).sort_values(["fondo_id", "fecha_corte"])
    g = rep.groupby("fondo_id")
    misma = (g["codigo_negocio"].shift() == rep["codigo_negocio"]) & \
            (g["tipo_participacion"].shift() == rep["tipo_participacion"])
    rep["ret"] = np.where(misma, rep["valor_unidad_operaciones"] / g["valor_unidad_operaciones"].shift() - 1, np.nan)
    rep.loc[~rep["ret"].between(-0.4, 0.5), "ret"] = np.nan
    primero = g.cumcount() == 0
    vecinos = (g["ret"].shift() + g["ret"].shift(-1)) / 2
    rep["ret"] = rep["ret"].fillna(vecinos.where(~primero))
    rep.loc[primero, "ret"] = 0.0
    rep = rep.dropna(subset=["ret"])
    partes = [rep[["fondo_id", "fecha_corte", "ret"]]]

    ult_mes = rep["fecha_corte"].max()
    w = rep_semanal[(rep_semanal["fecha_corte"] > ult_mes) & (rep_semanal["fecha_corte"] <= fin)]
    w = w.dropna(subset=["ret_sem"])[["fondo_id", "fecha_corte", "ret_sem"]].rename(columns={"ret_sem": "ret"})
    # El primer tramo semanal arranca en el corte semanal previo al cierre de mes: ajuste proporcional
    partes.append(w)
    s = pd.concat(partes).sort_values(["fondo_id", "fecha_corte"])
    s["indice"] = s.groupby("fondo_id")["ret"].transform(lambda x: (1 + x).cumprod()) * 1_000_000

    mens = s[s["fecha_corte"] <= ult_mes].copy()
    mens["r12"] = mens.groupby("fondo_id")["indice"].transform(lambda x: x / x.shift(12) - 1)
    s = s.merge(mens[["fondo_id", "fecha_corte", "r12"]], how="left")
    return s[["fondo_id", "fecha_corte", "indice", "r12"]]
