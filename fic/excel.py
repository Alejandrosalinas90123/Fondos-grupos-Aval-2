"""Archivo Excel descargable con los datos diarios de la Superfinanciera para los fondos Aval."""
from __future__ import annotations

import datetime as dt
from pathlib import Path

import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from . import datos, metricas

NAVY = "081F3A"
AZUL = "0075BC"
FUENTE_URL = "https://www.datos.gov.co/Hacienda-y-Cr-dito-P-blico/Rentabilidades-de-los-Fondos-de-Inversi-n-Colectiva/qhpu-8ixx"
FICHAS_URL = "https://www.avalfiduciaria.com"


def descargar_diario(fin: dt.date, dias: int = 120) -> pd.DataFrame:
    """Todas las participaciones de los fondos Aval, un registro por día."""
    ents = ",".join(f"'{e}'" for e in datos.ENTIDADES_AVAL)
    where = (f"fecha_corte >= '{fin - dt.timedelta(days=dias):%Y-%m-%d}T00:00:00' "
             f"AND nombre_subtipo_patrimonio != '{datos.EXCLUIR_SUBTIPO}' AND nombre_entidad in ({ents})")
    frames, offset = [], 0
    while True:
        df = datos._get({"$select": ",".join(datos.COLUMNAS), "$where": where,
                         "$limit": 50000, "$offset": offset, "$order": ":id"})
        frames.append(df)
        if len(df) < 50000:
            break
        offset += 50000
    d = pd.concat(frames, ignore_index=True)
    d["fecha_corte"] = pd.to_datetime(d["fecha_corte"]).dt.date
    for c in ["valor_unidad_operaciones", "valor_fondo_cierre_dia_t", "numero_inversionistas", "rentabilidad_anual"]:
        d[c] = pd.to_numeric(d[c], errors="coerce")
    d["codigo_negocio"] = d["codigo_negocio"].astype(str)
    d["tipo_participacion"] = d["tipo_participacion"].astype(str)
    return d


def tabla_diaria(d: pd.DataFrame) -> pd.DataFrame:
    d = d.sort_values(["codigo_negocio", "tipo_participacion", "fecha_corte"]).copy()
    g = d.groupby(["codigo_negocio", "tipo_participacion"])
    d["var_vu"] = d["valor_unidad_operaciones"] / g["valor_unidad_operaciones"].shift() - 1
    d["var_valor"] = d["valor_fondo_cierre_dia_t"] - g["valor_fondo_cierre_dia_t"].shift()
    d["var_inv"] = d["numero_inversionistas"] - g["numero_inversionistas"].shift()
    d["fondo"] = d["nombre_patrimonio"].map(metricas.nombre_corto)
    out = pd.DataFrame({
        "Fecha": d["fecha_corte"],
        "Fondo": d["fondo"],
        "Nombre en la Superfinanciera": d["nombre_patrimonio"],
        "Código SFC": d["codigo_negocio"],
        "Participación": d["tipo_participacion"],
        "Valor de la unidad ($)": d["valor_unidad_operaciones"],
        "Cambio del valor de la unidad vs. día anterior (%)": d["var_vu"],
        "Rentabilidad anual reportada (%)": d["rentabilidad_anual"] / 100,
        "Valor del fondo ($)": d["valor_fondo_cierre_dia_t"],
        "Cambio del valor del fondo vs. día anterior ($)": d["var_valor"],
        "Inversionistas": d["numero_inversionistas"],
        "Cambio de inversionistas vs. día anterior": d["var_inv"],
    })
    return out.sort_values(["Fondo", "Participación", "Fecha"], ascending=[True, True, False]).reset_index(drop=True)


def _hoja(ws, df: pd.DataFrame, formatos: dict[str, str], anchos: dict[str, int]) -> None:
    ws.append(list(df.columns))
    for fila in df.itertuples(index=False):
        ws.append([None if (isinstance(v, float) and pd.isna(v)) else v for v in fila])
    for j, col in enumerate(df.columns, 1):
        c = ws.cell(row=1, column=j)
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor=NAVY)
        c.alignment = Alignment(wrap_text=True, vertical="center")
        ws.column_dimensions[get_column_letter(j)].width = anchos.get(col, 16)
        if col in formatos:
            for row in ws.iter_rows(min_row=2, min_col=j, max_col=j):
                row[0].number_format = formatos[col]
    ws.row_dimensions[1].height = 48
    ws.freeze_panes = "C2"
    ws.auto_filter.ref = ws.dimensions


FMT = {
    "Fecha": "yyyy-mm-dd",
    "Valor de la unidad ($)": "#,##0.0000",
    "Cambio del valor de la unidad vs. día anterior (%)": "+0.0000%;-0.0000%;0.0000%",
    "Rentabilidad anual reportada (%)": "0.00%",
    "Valor del fondo ($)": "#,##0",
    "Cambio del valor del fondo vs. día anterior ($)": "+#,##0;-#,##0;0",
    "Inversionistas": "#,##0",
    "Cambio de inversionistas vs. día anterior": "+#,##0;-#,##0;0",
    "% del fondo": "0.00%", "% mes anterior": "0.00%", "Cambio (puntos porcentuales)": "+0.00;-0.00;0.00",
}
ANCHOS = {"Fecha": 12, "Fondo": 30, "Nombre en la Superfinanciera": 48, "Código SFC": 11, "Participación": 13,
          "Dimensión": 16, "Concepto": 44}


def escribir(diario: pd.DataFrame, dash: dict, destino: Path, nombre: str = "fondos_aval_diario.xlsx") -> Path:
    tabla = tabla_diaria(diario)
    fin = tabla["Fecha"].max()
    wb = Workbook()

    # 1. Léame y fuentes
    ws = wb.active
    ws.title = "Léame y fuentes"
    filas = [
        ("Fondos de inversión colectiva de Aval Fiduciaria: datos diarios", None),
        (None, None),
        ("Datos al", fin.isoformat()),
        ("Generado", dt.datetime.now().strftime("%Y-%m-%d %H:%M")),
        ("Periodo", f"{tabla['Fecha'].min().isoformat()} a {fin.isoformat()} (un registro por día y participación)"),
        (None, None),
        ("Fuente de las hojas «Último día» y «Diario»", "Superintendencia Financiera de Colombia, formato 523 (rentabilidades de los FIC), "
         "publicado en Datos Abiertos Colombia, conjunto qhpu-8ixx."),
        ("Enlace", FUENTE_URL),
        ("Fuente de la hoja «Composición»", "Fichas técnicas mensuales de Aval Fiduciaria."),
        ("Enlace", FICHAS_URL),
        (None, None),
        ("Importante", "Aval Fiduciaria transmite estos datos a diario, pero llegan a datos.gov.co con cerca de una semana de atraso. "
                       "Por eso la fecha más reciente puede ser de hace unos días."),
        ("Cambio vs. día anterior", "Se compara con el registro anterior de la misma participación (mismo código SFC y tipo de participación)."),
        ("Valor de la unidad", "Ya descuenta la comisión; su cambio diario es lo que ganó o perdió el inversionista ese día."),
        ("Rentabilidad anual reportada", "Columna rentabilidad_anual que reporta la fiduciaria a la Superfinanciera, en efectivo anual."),
        ("Participación", "Cada fondo puede tener varias clases de participación con comisiones distintas. "
                          "En «Último día» se muestra la de más inversionistas, que es la que usa el dashboard."),
    ]
    for a, b in filas:
        ws.append([a, b])
    ws["A1"].font = Font(bold=True, size=14, color=NAVY)
    for r in range(3, len(filas) + 1):
        ws.cell(row=r, column=1).font = Font(bold=True)
        ws.cell(row=r, column=2).alignment = Alignment(wrap_text=True, vertical="top")
    for r in (8, 10):
        c = ws.cell(row=r, column=2)
        c.hyperlink = c.value
        c.font = Font(color=AZUL, underline="single")
    ws.column_dimensions["A"].width = 34
    ws.column_dimensions["B"].width = 110

    # 2. Último día: la participación con más inversionistas de cada fondo
    ult = tabla[tabla["Fecha"] == fin].sort_values("Inversionistas", ascending=False).drop_duplicates("Fondo")
    ult = ult.sort_values("Fondo")
    _hoja(wb.create_sheet("Último día"), ult, FMT, ANCHOS)

    # 3. Diario: todas las participaciones
    _hoja(wb.create_sheet("Diario"), tabla, FMT, ANCHOS)

    # 4. Composición (fichas técnicas, mensual)
    filas = []
    for f in dash.get("fondos", []):
        ant = f.get("comp_ant") or {}
        for dim, items in (f.get("comp") or {}).items():
            a = dict(ant.get(dim) or [])
            for n, v in sorted(items, key=lambda x: -(x[1] or 0)):
                pa = a.get(n)
                filas.append({"Fondo": f["nombre"], "Código SFC": f.get("codigo"), "Corte de la ficha": f.get("comp_corte"),
                              "Dimensión": dim, "Concepto": n, "% del fondo": v, "% mes anterior": pa,
                              "Cambio (puntos porcentuales)": None if pa is None or v is None else (v - pa) * 100})
    if filas:
        _hoja(wb.create_sheet("Composición"), pd.DataFrame(filas), FMT, ANCHOS)

    destino.mkdir(parents=True, exist_ok=True)
    ruta = destino / nombre
    wb.save(ruta)
    return ruta
