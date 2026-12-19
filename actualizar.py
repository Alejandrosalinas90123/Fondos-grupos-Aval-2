"""Actualiza los datos y regenera el dashboard.

Uso:  python actualizar.py            (descarga todo y escribe site/index.html)
      python actualizar.py --cache    (reutiliza las descargas guardadas en data/cache)

Si una fuente cambia de formato termina con error y escribe el motivo en
data/ultimo_error.txt; el flujo de GitHub Actions lo usa para abrir un issue.
"""
from __future__ import annotations

import argparse
import datetime as dt
import sys
import traceback
from pathlib import Path

import pandas as pd

from fic import construir, datos, fichas, metricas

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


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cache", action="store_true")
    args = ap.parse_args()
    err = DATA / "ultimo_error.txt"
    try:
        sem, cierres, mensual = rentabilidades(args.cache)
        fin = max(sem["fecha_corte"])
        tabla, rep = metricas.resumen(sem, fin)
        if tabla[tabla["aval"]].shape[0] < 10:
            raise datos.FormatoCambiado(f"Solo quedaron {tabla['aval'].sum()} fondos de Aval tras el cálculo")
        comp, comp_prev, avisos = composicion(args.cache)
        d = construir.datos_dashboard(tabla, rep, cierres, mensual, comp, comp_prev, fin)
        construir.escribir_sitio(d, RAIZ / "site")
        tabla.drop(columns=["aval"]).to_csv(DATA / "resumen_fondos.csv", index=False)
        hist = DATA / "historial_semanal.csv"
        fila = tabla[tabla["aval"]][["fondo_id", "nombre", "riesgo", "r1", "r3", "vol", "valor_fondo", "inversionistas"]].assign(fecha=str(fin))
        if hist.exists():
            h = pd.read_csv(hist)
            fila = pd.concat([h[h["fecha"] != str(fin)], fila])
        fila.to_csv(hist, index=False)
        if avisos:
            print("Avisos de fichas técnicas:\n  " + "\n  ".join(avisos))
        if err.exists():
            err.unlink()
        print(f"Dashboard actualizado con datos al {fin}: {len(d['fondos'])} fondos.")
        return 0
    except Exception as e:  # noqa: BLE001
        DATA.mkdir(exist_ok=True)
        err.write_text(f"{type(e).__name__}: {e}\n\n{traceback.format_exc()}", encoding="utf-8")
        print(f"ERROR: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
