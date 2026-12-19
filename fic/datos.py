"""Descarga de rentabilidades de FIC desde datos.gov.co (Superintendencia Financiera).

Fuente: dataset qhpu-8ixx "Rentabilidades de los Fondos de Inversión Colectiva (FIC)",
reporte F-523 que las administradoras transmiten a diario a la Superfinanciera.
"""
from __future__ import annotations

import datetime as dt
import io
import time

import pandas as pd
import requests

URL = "https://www.datos.gov.co/resource/qhpu-8ixx.csv"
URL_META = "https://www.datos.gov.co/api/views/qhpu-8ixx.json"

COLUMNAS = [
    "fecha_corte", "nombre_entidad", "nombre_tipo_entidad", "codigo_negocio",
    "nombre_patrimonio", "nombre_subtipo_patrimonio", "tipo_participacion",
    "valor_unidad_operaciones", "valor_fondo_cierre_dia_t", "numero_inversionistas",
    "rentabilidad_anual",
]

# Administradoras del Grupo Aval. Desde el 1-ene-2026 las fiduciarias del grupo se
# integraron en Aval Fiduciaria ("Fiduaval" en el dataset); antes reportaban por separado.
ENTIDADES_AVAL = [
    "Fiduaval",
    "Fiduciaria Bogotá S.A.",
    "Fiduciaria De Occidente S.A.  - Fiduoccidente S.A.",
    "Fiduciaria Popular S.A. - Fiduciar S.A.",
]

EXCLUIR_SUBTIPO = "FONDOS DE CAPITAL PRIVADO"


class FormatoCambiado(RuntimeError):
    """La fuente cambió de estructura y el dashboard no se puede actualizar sin revisión."""


def _get(params: dict, intentos: int = 4) -> pd.DataFrame:
    for k in range(intentos):
        try:
            r = requests.get(URL, params=params, timeout=180)
            r.raise_for_status()
            return pd.read_csv(io.StringIO(r.text))
        except requests.RequestException:
            if k == intentos - 1:
                raise
            time.sleep(10 * (k + 1))
    raise AssertionError


def validar_esquema() -> None:
    """Falla con un mensaje claro si el dataset ya no tiene las columnas esperadas."""
    meta = requests.get(URL_META, timeout=60).json()
    presentes = {c["fieldName"] for c in meta.get("columns", [])}
    faltan = [c for c in COLUMNAS if c not in presentes]
    if faltan:
        raise FormatoCambiado(
            "El dataset qhpu-8ixx de datos.gov.co ya no tiene las columnas: "
            + ", ".join(faltan)
        )


def ultima_fecha(entidades: list[str] | None = None) -> dt.date:
    where = f"nombre_subtipo_patrimonio != '{EXCLUIR_SUBTIPO}'"
    if entidades:
        where += " AND nombre_entidad in (" + ",".join(f"'{e}'" for e in entidades) + ")"
    df = _get({"$select": "max(fecha_corte) as mx", "$where": where})
    return pd.to_datetime(df["mx"].iloc[0]).date()


def descargar_fechas(fechas: list[dt.date], entidades: list[str] | None = None) -> pd.DataFrame:
    """Todas las filas de FIC (sin capital privado) para las fechas pedidas."""
    frames = []
    for i in range(0, len(fechas), 20):
        lote = ",".join(f"'{d:%Y-%m-%d}T00:00:00'" for d in fechas[i:i + 20])
        where = f"fecha_corte in ({lote}) AND nombre_subtipo_patrimonio != '{EXCLUIR_SUBTIPO}'"
        if entidades:
            where += " AND nombre_entidad in (" + ",".join(f"'{e}'" for e in entidades) + ")"
        offset = 0
        while True:
            df = _get({"$select": ",".join(COLUMNAS), "$where": where,
                       "$limit": 50000, "$offset": offset, "$order": ":id"})
            frames.append(df)
            if len(df) < 50000:
                break
            offset += 50000
    out = pd.concat(frames, ignore_index=True)
    faltan = [c for c in COLUMNAS if c not in out.columns]
    if faltan:
        raise FormatoCambiado("Columnas ausentes en la descarga: " + ", ".join(faltan))
    out["fecha_corte"] = pd.to_datetime(out["fecha_corte"]).dt.date
    for c in ["valor_unidad_operaciones", "valor_fondo_cierre_dia_t",
              "numero_inversionistas", "rentabilidad_anual"]:
        out[c] = pd.to_numeric(out[c], errors="coerce")
    out["codigo_negocio"] = out["codigo_negocio"].astype(str)
    out["tipo_participacion"] = out["tipo_participacion"].astype(str)
    return out


def semanas(fin: dt.date, n: int) -> list[dt.date]:
    return [fin - dt.timedelta(weeks=k) for k in range(n)]
