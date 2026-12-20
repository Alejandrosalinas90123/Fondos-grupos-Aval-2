"""Tasas de referencia para comparar los fondos: CDT y cuentas de ahorro de los bancos.

Fuente: Superintendencia Financiera, "Tasas de interés de captación y operaciones del
mercado monetario" (formato 441) en datos.gov.co, conjunto axk9-g2nh. Se publica a diario.
Se toma el promedio de las últimas cuatro semanas, ponderado por el monto captado.
"""
from __future__ import annotations

import datetime as dt

import requests

URL = "https://www.datos.gov.co/resource/axk9-g2nh.json"
PLAZOS = {"30": "A 30 DIAS", "90": "A 90 DIAS", "180": "A 180 DIAS", "360": "A 360 DIAS"}
AHORRO = "SALDO EN DEPOSITOS DE AHORRO ACTIVOS PERSONA NATURAL"
BANCOS_AVAL = {"Banco de Bogotá S.A.": "Banco de Bogotá", "Banco de Occidente": "Banco de Occidente",
               "Banco Popular": "Banco Popular", "AV Villas": "AV Villas"}


def _q(params: dict) -> list[dict]:
    r = requests.get(URL, params=params, timeout=60)
    r.raise_for_status()
    return r.json()


def tasas(dias: int = 28) -> dict:
    hasta = _q({"$select": "max(fechacorte) as f", "$where": "tipoentidad='1'"})[0]["f"][:10]
    desde = (dt.date.fromisoformat(hasta) - dt.timedelta(days=dias)).isoformat()
    base = f"tipoentidad='1' and fechacorte>'{desde}'"
    out = {"desde": desde, "hasta": hasta, "cdt": {}, "ahorro": None, "cdt360_aval": {}}
    for k, d in PLAZOS.items():
        r = _q({"$select": "sum(tasa*monto)/sum(monto) as p", "$where": f"{base} and descripcion='{d}'"})
        if r and r[0].get("p"):
            out["cdt"][k] = round(float(r[0]["p"]) / 100, 5)
    r = _q({"$select": "sum(tasa*monto)/sum(monto) as p", "$where": f"{base} and descripcion='{AHORRO}'"})
    if r and r[0].get("p"):
        out["ahorro"] = round(float(r[0]["p"]) / 100, 5)
    r = _q({"$select": "nombreentidad, sum(tasa*monto)/sum(monto) as p",
            "$where": f"{base} and descripcion='{PLAZOS['360']}'", "$group": "nombreentidad", "$limit": "100"})
    for x in r:
        if x.get("nombreentidad") in BANCOS_AVAL and x.get("p"):
            out["cdt360_aval"][BANCOS_AVAL[x["nombreentidad"]]] = round(float(x["p"]) / 100, 5)
    if "360" not in out["cdt"]:
        raise ValueError("No llegaron tasas de CDT a 360 días")
    return out
