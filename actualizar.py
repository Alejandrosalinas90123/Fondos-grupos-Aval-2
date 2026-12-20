"""Actualiza los datos y regenera el dashboard.

Uso:  python actualizar.py            (descarga todo y escribe site/index.html)
      python actualizar.py --cache    (reutiliza las descargas guardadas en data/cache)

Si una fuente cambia de formato termina con error y escribe el motivo en
data/ultimo_error.txt; el flujo de GitHub Actions lo usa para abrir un issue.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
import traceback
from pathlib import Path

import pandas as pd

from fic import excel, asesores, construir, datos, fichas, mercado, metricas

RAIZ = Path(__file__).parent
DATA = RAIZ / "data"
CACHE = DATA / "cache"
COMP = DATA / "composicion"


def _leer(path: Path) -> pd.DataFrame:
    df = pd.read_csv(path, dtype={"codigo_negocio": str, "tipo_participacion": str})
    df["fecha_corte"] = pd.to_datetime(df["fecha_corte"]).dt.date
    return df


def rentabilidades(usar_cache: bool):
    CACHE.mkdir(parents=True, exist_ok=True)
    f_sem, f_cie, f_mes = CACHE / "semanal.csv.gz", CACHE / "cierres.csv.gz", CACHE / "mensual.csv.gz"
    if usar_cache and f_sem.exists() and f_cie.exists() and f_mes.exists():
        return _leer(f_sem), _leer(f_cie), _leer(f_mes)
    datos.validar_esquema()
    fin = datos.ultima_fecha(datos.ENTIDADES_AVAL)
    if (dt.date.today() - fin).days > 30:
        raise datos.FormatoCambiado(f"Los datos de Aval en datos.gov.co no se actualizan desde {fin}")
    # Fondos Aval, un corte por semana durante 3 años
    sem = datos.descargar_fechas(datos.semanas(fin, 157), datos.ENTIDADES_AVAL)
    cierres = datos.descargar_fechas([dt.date(2016, 1, 1)] + [dt.date(y, 12, 31) for y in range(2016, fin.year)],
                                     datos.ENTIDADES_AVAL)
    meses = [d.date() for d in pd.date_range("2016-01-31", fin, freq="ME")]
    mensual = datos.descargar_fechas(meses, datos.ENTIDADES_AVAL)
    if sem.empty or sem[sem["fecha_corte"] == fin].empty:
        raise datos.FormatoCambiado("La descarga semanal llegó vacía")
    sem.to_csv(f_sem, index=False)
    cierres.to_csv(f_cie, index=False)
    mensual.to_csv(f_mes, index=False)
    return sem, cierres, mensual


def composicion(usar_cache: bool) -> tuple[pd.DataFrame, pd.DataFrame, list[str]]:
    """Guarda un archivo por mes de corte y devuelve (actual, mes anterior, avisos)."""
    COMP.mkdir(parents=True, exist_ok=True)
    avisos: list[str] = []
    if not usar_cache:
        actual, avisos = fichas.descargar_composicion(0)
        for corte, g in actual.groupby("corte"):
            destino = COMP / f"{pd.Timestamp(corte):%Y-%m}.csv"
            previo = pd.read_csv(destino, dtype={"codigo_negocio": str}) if destino.exists() else pd.DataFrame()
            if not previo.empty:
                g = pd.concat([previo[~previo["codigo_negocio"].isin(g["codigo_negocio"])], g])
            g.to_csv(destino, index=False)
        if len(list(COMP.glob("*.csv"))) < 2:  # primera corrida: guardar también el mes anterior
            ant, _ = fichas.descargar_composicion(1)
            for corte, g in ant.groupby("corte"):
                destino = COMP / f"{pd.Timestamp(corte):%Y-%m}.csv"
                if not destino.exists():
                    g.to_csv(destino, index=False)
    archivos = sorted(COMP.glob("*.csv"))
    if not archivos:
        return pd.DataFrame(), pd.DataFrame(), avisos
    todo = pd.concat([pd.read_csv(a, dtype={"codigo_negocio": str, "categoria": str}, keep_default_na=False)
                      for a in archivos])
    todo = todo[(todo["categoria"].str.strip() != "") & (todo["codigo_negocio"] != "")]
    todo["peso"] = pd.to_numeric(todo["peso"], errors="coerce")
    todo["corte"] = pd.to_datetime(todo["corte"]).dt.date
    # Por fondo: el corte más reciente y el anterior disponible
    cortes = todo.groupby("codigo_negocio")["corte"].apply(lambda s: sorted(s.unique()))
    ult = {c: v[-1] for c, v in cortes.items()}
    prev = {c: v[-2] for c, v in cortes.items() if len(v) > 1}
    actual = todo[todo.apply(lambda r: ult.get(r["codigo_negocio"]) == r["corte"], axis=1)]
    anterior = todo[todo.apply(lambda r: prev.get(r["codigo_negocio"]) == r["corte"], axis=1)]
    return actual, anterior, avisos


def _estado(ok: bool, d: dict | None, avisos: list[str], error: str | None) -> dict:
    ahora = dt.datetime.now(dt.timezone(dt.timedelta(hours=-5))).strftime("%Y-%m-%d %H:%M")
    cortes = sorted({f["comp_corte"] for f in (d or {}).get("fondos", []) if f.get("comp_corte")})
    return {"ok": ok, "revisado": ahora,
            "rentabilidad_hasta": (d or {}).get("fecha"),
            "composicion_hasta": cortes[-1] if cortes else None,
            "avisos": avisos, "error": error}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cache", action="store_true")
    ap.add_argument("--simular-error", action="store_true", help="prueba el aviso de error")
    args = ap.parse_args()
    err = DATA / "ultimo_error.txt"
    ultimo = DATA / "ultimo_dashboard.json"
    try:
        if args.simular_error:
            raise datos.FormatoCambiado("Error simulado para probar el aviso")
        sem, cierres, mensual = rentabilidades(args.cache)
        fin = max(sem["fecha_corte"])
        tabla, rep = metricas.resumen(sem, fin)
        if tabla[tabla["aval"]].shape[0] < 10:
            raise datos.FormatoCambiado(f"Solo quedaron {tabla['aval'].sum()} fondos de Aval tras el cálculo")
        try:
            comp, comp_prev, avisos = composicion(args.cache)
        except Exception as e:  # noqa: BLE001  — la rentabilidad se publica aunque fallen las fichas
            comp, comp_prev, avisos = composicion(True)
            avisos = [f"No se pudieron leer las fichas técnicas de Aval Fiduciaria: {e}"]
        d = construir.datos_dashboard(tabla, rep, cierres, mensual, comp, comp_prev, fin)
        d["estado"] = _estado(True, d, avisos, None)
        try:  # posición frente a otras fiduciarias (solo para la guía del asesor)
            pos = mercado.posiciones(mercado.descargar(fin), fin)
        except Exception as e:  # noqa: BLE001
            print(f"Aviso: sin comparación con el mercado ({type(e).__name__}: {e})")
            prev = json.loads(ultimo.read_text(encoding="utf-8")) if ultimo.exists() else {}
            pos = prev.get("mercado") or {}
        # también guarda en d las tasas de CDT y la comparación con el mercado, para reusarlas si algo falla
        asesores.escribir_pagina(d, RAIZ / "site", mercado=pos)
        try:  # Excel diario descargable desde el dashboard
            excel.escribir(excel.descargar_diario(fin), d, RAIZ / "site")
        except Exception as e:  # noqa: BLE001
            print(f"Aviso: no se generó el Excel diario ({type(e).__name__}: {e})")
        ultimo.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        construir.escribir_sitio(d, RAIZ / "site")
        tabla.drop(columns=["aval"]).to_csv(DATA / "resumen_fondos.csv", index=False)
        hist = DATA / "historial_semanal.csv"
        fila = tabla[tabla["aval"]][["fondo_id", "nombre", "riesgo", "r1", "r3", "vol", "valor_fondo", "inversionistas"]].assign(fecha=str(fin))
        if hist.exists():
            h = pd.read_csv(hist)
            fila = pd.concat([h[h["fecha"] != str(fin)], fila])
        fila.to_csv(hist, index=False)
        if avisos:
            err.write_text("AVISO (actualización parcial)\n" + "\n".join(avisos), encoding="utf-8")
            print("Avisos:\n  " + "\n  ".join(avisos))
        elif err.exists():
            err.unlink()
        print(f"Dashboard actualizado con datos al {fin}: {len(d['fondos'])} fondos.")
        return 0
    except Exception as e:  # noqa: BLE001
        DATA.mkdir(exist_ok=True)
        msg = f"{type(e).__name__}: {e}"
        err.write_text(f"{msg}\n\n{traceback.format_exc()}", encoding="utf-8")
        print(f"ERROR: {msg}", file=sys.stderr)
        # Se vuelve a publicar la última versión buena, con el aviso visible en la página
        if ultimo.exists():
            d = json.loads(ultimo.read_text(encoding="utf-8"))
            prev = d.get("estado") or {}
            d["estado"] = _estado(False, d, prev.get("avisos", []), msg)
            construir.escribir_sitio(d, RAIZ / "site")
            asesores.escribir_pagina(d, RAIZ / "site", ref=d.get("ref"))
        return 0


if __name__ == "__main__":
    sys.exit(main())
