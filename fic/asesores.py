"""Página de apoyo para asesores: perfil del cliente, fondos que le sirven, argumentos y guía de indicadores.

Toma los mismos datos del dashboard (rentabilidad, riesgo, historia) y les suma las
condiciones comerciales de cada fondo (monto mínimo, pacto de permanencia, gastos,
calificación), que se copian a mano de las fichas técnicas en data/producto_fondos.csv.
"""
from __future__ import annotations

import csv
import json
import re
from pathlib import Path

import pandas as pd

from . import referencias

PLANTILLA = Path(__file__).with_name("plantilla_asesores.html")
PRODUCTO = Path(__file__).resolve().parent.parent / "data" / "producto_fondos.csv"
SMMLV_APROX = 1_750_905  # para comparar montos expresados en salarios mínimos


def _monto(txt: str) -> float | None:
    """'30000' -> 30000; '6 SMMLV' -> 6 * salario mínimo; vacío -> None."""
    t = (txt or "").strip()
    if not t:
        return None
    m = re.match(r"(\d+)\s*SMMLV", t, re.I)
    if m:
        return int(m.group(1)) * SMMLV_APROX
    t = t.replace(".", "").replace(",", ".")
    try:
        return float(t)
    except ValueError:
        return None


def _dias(txt: str) -> int | None:
    t = (txt or "").lower()
    if not t:
        return 0
    if "cerrado" in t:
        return None
    if "bolsa" in t:
        return 0
    m = re.search(r"(\d+)\s*(día|dias|días|año|años)?", t)
    if not m:
        return 0
    n = int(m.group(1))
    return n * 365 if m.group(2) and m.group(2).startswith("año") else n


def leer_producto(ruta: Path = PRODUCTO) -> dict[str, dict]:
    if not ruta.exists():
        return {}
    with ruta.open(encoding="utf-8") as f:
        filas = list(csv.DictReader(f))
    out = {}
    for r in filas:
        r["minimo_cop"] = _monto(r["minimo"])
        r["pacto_dias"] = _dias(r["pacto"])
        out[r["codigo"]] = r
    return out


def _ventanas_12m(crec: list) -> list:
    """Rentabilidad de cada periodo de 12 meses, con cierres de mes del crecimiento de $1 millón."""
    if not crec or len(crec) < 13:
        return []
    s = pd.Series([v for _, v in crec], index=pd.to_datetime([d for d, _ in crec]))
    s = s[~s.index.duplicated(keep="last")]
    m = s.resample("ME").last().dropna()
    r = (m / m.shift(12) - 1).dropna()
    return [[d.strftime("%Y-%m"), round(float(v), 5)] for d, v in r.items()]


def datos_asesores(dash: dict, producto: dict[str, dict] | None = None) -> dict:
    producto = leer_producto() if producto is None else producto
    fondos = []
    for f in dash["fondos"]:
        p = producto.get(str(f["codigo"]), {})
        v12 = _ventanas_12m(f.get("crec") or [])
        fondos.append({
            "id": f["id"], "nombre": f["nombre"], "nombre_largo": f["nombre_largo"], "codigo": f["codigo"],
            "tipo": f["tipo"], "riesgo": f["riesgo"], "vol": f["vol"], "r1": f["r1"], "r3": f["r3"],
            "ret_sem": f["ret_sem"], "valor": f["valor"], "inv": f["inv"], "anual": f["anual"],
            "crec": f.get("crec") or [], "v12": v12,
            "top": sorted((f.get("comp") or {}).get("Emisor", []), key=lambda x: -(x[1] or 0))[:3],
            "renta": (f.get("comp") or {}).get("Tipo de renta", []),
            "comp": {k: v for k, v in (f.get("comp") or {}).items() if k in ("Emisor", "Tipo de renta", "Activo", "Calificación", "Moneda")},
            "comp_corte": f.get("comp_corte"),
            "comp_ant": {k: v for k, v in (f.get("comp_ant") or {}).items() if k in ("Emisor", "Tipo de renta")},
            "comp_corte_ant": f.get("comp_corte_ant"),
            "r1_hace4": (f.get("r12") or [[None, None]] * 5)[-5][1] if len(f.get("r12") or []) >= 5 else None,
            "p": {k: p.get(k) for k in ["participacion", "tipo_fic", "minimo", "minimo_cop", "preaviso", "pacto",
                                        "pacto_dias", "sancion", "admin", "gastos", "calificacion", "inicio",
                                        "perfil_reglamento", "nivel_reglamento", "invierte_en", "para_quien", "custodio", "gestion", "duracion_dias"]} if p else None,
        })
    return {"fecha": dash["fecha"], "generado": dash.get("generado"), "riesgos": dash["riesgos"],
            "umbrales": dash["umbrales"], "estado": dash.get("estado"),
            "fichas_corte": (dash.get("estado") or {}).get("composicion_hasta"), "fondos": fondos}


def escribir_pagina(dash: dict, destino: Path, nombre: str = "asesores.html", ref: dict | None = None,
                    mercado: dict | None = None) -> Path:
    datos = datos_asesores(dash)
    mercado = mercado if mercado is not None else (dash.get("mercado") or {})
    dash["mercado"] = mercado
    for f in datos["fondos"]:
        f["mercado"] = mercado.get(f["id"])
    if ref is None:
        try:
            ref = referencias.tasas()
        except Exception as e:  # noqa: BLE001 — la guía se publica aunque falle la fuente de CDT
            print(f"Aviso: sin tasas de CDT ({type(e).__name__}: {e})")
            ref = (dash.get("ref") or None)
    datos["ref"] = ref
    dash["ref"] = ref
    html = PLANTILLA.read_text(encoding="utf-8").replace(
        "/*__DATOS__*/null", json.dumps(datos, ensure_ascii=False, separators=(",", ":")))
    destino.mkdir(parents=True, exist_ok=True)
    out = destino / nombre
    out.write_text(html, encoding="utf-8")
    return out
