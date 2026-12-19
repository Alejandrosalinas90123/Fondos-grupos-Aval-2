"""Métricas por fondo a partir de cortes semanales."""
from __future__ import annotations

import re
import unicodedata

import numpy as np
import pandas as pd

from .datos import ENTIDADES_AVAL

# Umbrales de volatilidad anualizada (rentabilidad semanal, último año) para agrupar por riesgo.
# Es una clasificación calculada, no el perfil oficial del reglamento.
UMBRALES = [(0.01, "Conservador"), (0.05, "Moderado"), (np.inf, "Mayor riesgo")]
ORDEN_RIESGO = [u[1] for u in UMBRALES]


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode()
    s = re.sub(r"[^A-Z0-9+ ]", " ", s.upper())
    return re.sub(r"\s+", " ", s).strip()


def nombre_corto(nombre: str) -> str:
    n = _norm(nombre)
    for pat in [r"^F I C A ", r"^F I C ", r"^FONDO DE INVERSION COLECTIVA ", r"^FONDO BURSATIL ",
                r"^FONDO ", r"^ABIERT[OA] ", r"^CERRAD[OA] ", r"^CON PACTO DE PERMANENCIA ",
                r"^SIN PACTO DE PERMANENCIA ", r"^MERCADO MONETARIO ", r"^INMOBILIARIO "]:
        for _ in range(2):
            n = re.sub(pat, "", n)
    return n.title().replace("Es+", "ES+").replace("Fic ", "FIC ")


def preparar(df: pd.DataFrame) -> pd.DataFrame:
    d = df.copy()
    d["aval"] = d["nombre_entidad"].isin(ENTIDADES_AVAL)
    grupo = np.where(d["aval"], "AVAL", d["nombre_entidad"])
    d["fondo_id"] = pd.Series(grupo, index=d.index) + "|" + d["nombre_patrimonio"].map(_norm)
    d["administradora"] = np.where(d["aval"], "Aval Fiduciaria", d["nombre_entidad"])
    return d


def representativa(d: pd.DataFrame) -> pd.DataFrame:
    """Por fondo y fecha, la participación con más inversionistas (la más común para personas)."""
    d = d.sort_values(["fondo_id", "fecha_corte", "numero_inversionistas", "valor_fondo_cierre_dia_t"],
                      ascending=[True, True, False, False])
    rep = d.drop_duplicates(["fondo_id", "fecha_corte"]).copy()
    tot = d.groupby(["fondo_id", "fecha_corte"]).agg(
        valor_fondo=("valor_fondo_cierre_dia_t", "sum"),
        inversionistas=("numero_inversionistas", "sum"))
    return rep.join(tot, on=["fondo_id", "fecha_corte"])


def resumen(df: pd.DataFrame, fin) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Devuelve (tabla por fondo, serie semanal representativa)."""
    rep = representativa(preparar(df))
    rep = rep.sort_values(["fondo_id", "fecha_corte"])
    g = rep.groupby("fondo_id")
    misma = (g["codigo_negocio"].shift() == rep["codigo_negocio"]) & \
            (g["tipo_participacion"].shift() == rep["tipo_participacion"])
    rep["ret_sem"] = np.where(misma, rep["valor_unidad_operaciones"] / g["valor_unidad_operaciones"].shift() - 1, np.nan)

    fechas = sorted(rep["fecha_corte"].unique())
    fin = fechas[-1] if fin is None else fin
    idx = fechas.index(fin)
    hace1 = fechas[idx - 52] if idx >= 52 else None
    hace_sem = fechas[idx - 1]

    ult = rep[rep["fecha_corte"] == fin].set_index("fondo_id")
    out = ult[["administradora", "aval", "nombre_patrimonio", "nombre_subtipo_patrimonio",
               "codigo_negocio", "tipo_participacion", "valor_fondo", "inversionistas"]].copy()
    out["nombre"] = out["nombre_patrimonio"].map(nombre_corto)
    # Rentabilidad efectiva anual = media geométrica de las rentabilidades semanales,
    # calculada con el valor de la unidad. Si una semana falta (cambio de código o de
    # participación) se omite sin sesgar el resultado.
    def anualizada(desde, minimo):
        v = rep[(rep["fecha_corte"] > desde) & (rep["fecha_corte"] <= fin)] if desde else rep.iloc[0:0]
        v = v.dropna(subset=["ret_sem"])
        v = v[v["ret_sem"] > -0.5]
        a = v.groupby("fondo_id")["ret_sem"].agg(lambda x: np.expm1(np.log1p(x).mean() * 52))
        n = v.groupby("fondo_id")["ret_sem"].size()
        return a.where(n >= minimo)

    out["r1"] = anualizada(hace1, 40)
    out["r3"] = anualizada(fechas[idx - 156] if idx >= 156 else None, 130)
    out["r1_oficial"] = ult["rentabilidad_anual"] / 100
    sem = rep[rep["fecha_corte"] == hace_sem].set_index("fondo_id")
    out["valor_fondo_sem_ant"] = sem["valor_fondo"]
    out["inversionistas_sem_ant"] = sem["inversionistas"]
    out["ret_ultima_sem"] = ult["ret_sem"]

    ventana = rep[(rep["fecha_corte"] > hace1) & (rep["fecha_corte"] <= fin)] if hace1 else rep
    est = ventana.groupby("fondo_id")["ret_sem"].agg(["std", "count"])
    out["vol"] = est["std"] * np.sqrt(52)
    out["n_sem"] = est["count"]
    out["riesgo"] = pd.cut(out["vol"], [-np.inf] + [u[0] for u in UMBRALES],
                           labels=ORDEN_RIESGO, right=False).astype("string")
    # Solo fondos con al menos ~9 meses de datos y valores plausibles
    out = out[(out["n_sem"] >= 40) & out["r1"].between(-0.9, 2)]
    return out.reset_index(), rep
