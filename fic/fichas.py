"""Composición del portafolio desde las fichas técnicas mensuales de Aval Fiduciaria.

Las fichas (formato Circular Externa 026 de 2014, anexo 6) se publican una vez al mes,
con corte al último día del mes y dentro de los 5 días hábiles siguientes. La web de
Aval Fiduciaria las lista en tres índices JSON; el nombre de cada PDF trae el código
del fondo en la Superfinanciera, que es la llave con los datos de rentabilidad.
"""
from __future__ import annotations

import io
import re
import subprocess
import time

import pandas as pd
import requests

BASE = "https://www.avalfiduciaria.com"
INDICES = [
    "/documents/d/global/fichas-tecnicas-avalfiduciaria",
    "/documents/d/global/fichas-tecnicas-fiduocc",
    "/documents/d/global/fichas-tecnicas-fidubogota-fidupopular",
]
HEADERS = {"User-Agent": "Mozilla/5.0 (dashboard-fondos; actualizacion semanal)"}

SECCIONES = {
    "12.1": "Calificación", "12.2": "Tipo de renta", "12.3": "Sector económico",
    "12.4": "País emisor", "12.5": "Moneda", "12.6": "Activo",
}
MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
         "septiembre", "octubre", "noviembre", "diciembre"]


class FormatoFichaCambiado(RuntimeError):
    pass


def _get(url: str) -> requests.Response:
    for k in range(4):
        try:
            r = requests.get(url, headers=HEADERS, timeout=90)
            r.raise_for_status()
            return r
        except requests.RequestException:
            if k == 3:
                raise
            time.sleep(10 * (k + 1))
    raise AssertionError


def ultimas_fichas(atras: int = 0) -> pd.DataFrame:
    """Ficha publicada de cada fondo (atras=0 la última, 1 la anterior...): page, url, codigo_negocio."""
    filas = []
    for ind in INDICES:
        try:
            data = _get(BASE + ind).json()
        except ValueError as e:
            raise FormatoFichaCambiado(f"El índice {ind} ya no es JSON") from e
        if not isinstance(data, list) or not data or "documents" not in data[0]:
            raise FormatoFichaCambiado(f"El índice {ind} cambió de estructura")
        for sec in data:
            for orden, doc in enumerate(sec.get("documents", [])):
                url = doc.get("url", "")
                m = re.search(r"(\d{5,6})[-_]of+icial\.pdf$", url, re.I)
                anio = re.search(r"(20\d\d)", sec.get("title", ""))
                filas.append({"page": sec.get("page"), "titulo": sec.get("title"),
                              "anio": int(anio.group(1)) if anio else 0, "orden": orden,
                              "url": BASE + url if url.startswith("/") else url,
                              "codigo_negocio": str(int(m.group(1))) if m else None})
    df = pd.DataFrame(filas)
    df = df[df["codigo_negocio"].notna()]
    df = df.sort_values(["page", "anio", "orden"])
    df = df[df.groupby("page").cumcount(ascending=False) == atras]
    return df.reset_index(drop=True)


_PCT = r"(-?\d{1,3}(?:\.\d{3})*,\d+)\s*%"


def _num(s: str) -> float:
    return float(s.replace(".", "").replace(",", ".")) / 100


def _texto_pdf(pdf_bytes: bytes) -> str:
    """Texto con disposición conservada (poppler pdftotext)."""
    r = subprocess.run(["pdftotext", "-layout", "-", "-"], input=pdf_bytes,
                       capture_output=True, check=True)
    return r.stdout.decode("utf-8", "ignore")


_PAR = re.compile(r"(\S.*?)\s+" + _PCT)


def leer_ficha(pdf_bytes: bytes) -> dict:
    """Extrae fecha de corte, composición (12.1–12.6) y principales emisores (13)."""
    texto = _texto_pdf(pdf_bytes)
    lineas = texto.splitlines()

    m = re.search(r"Fecha de corte:?[^\n]*\n\s*(\d{2}/\d{2}/\d{4})", texto)
    if not m:
        raise FormatoFichaCambiado("No se encontró la fecha de corte en la ficha")
    corte = pd.to_datetime(m.group(1), dayfirst=True).date()

    comp = []
    dims: list[str] = []
    corte_col = 10**6
    en_13 = False
    for ln in lineas:
        enc = list(re.finditer(r"(12\.[1-6])\.?\s*Por", ln))
        if enc:
            dims = [SECCIONES[e.group(1)] for e in enc]
            corte_col = enc[1].start() - 15 if len(enc) > 1 else 10**6
            continue
        if re.search(r"12\.7|13\.\s*Principales", ln):
            dims = []
        if re.search(r"13\.\s*Principales inversiones", ln):
            en_13 = True
            continue
        if en_13:
            if re.match(r"\s*(Total|Información adicional)", ln):
                en_13 = False
                continue
            mm = re.match(r"\s*(.+?)\s{2,}" + _PCT + r"\s*$", ln)
            if mm and "Participación" not in mm.group(1):
                comp.append({"dimension": "Emisor", "categoria": mm.group(1).strip(),
                             "peso": _num(mm.group(2))})
            continue
        if dims:
            for mt in _PAR.finditer(ln):
                lado = 0 if mt.start(1) < corte_col else 1
                comp.append({"dimension": dims[min(lado, len(dims) - 1)],
                             "categoria": re.sub(r"\s{2,}", " ", mt.group(1).strip()),
                             "peso": _num(mt.group(2))})

    comp = [c for c in comp if c["categoria"] and c["categoria"].lower() not in ("nan", "n/a")]
    if not comp:
        raise FormatoFichaCambiado("La ficha no tiene las secciones 12 ni 13 en el formato esperado")
    return {"corte": corte, "composicion": comp}


def descargar_composicion(atras: int = 0) -> tuple[pd.DataFrame, list[str]]:
    """Composición de cada fondo según su ficha más reciente (o anterior). Devuelve (tabla, avisos)."""
    fichas = ultimas_fichas(atras)
    filas, avisos, ok = [], [], 0
    for f in fichas.itertuples():
        try:
            info = leer_ficha(_get(f.url).content)
        except FormatoFichaCambiado as e:
            avisos.append(f"{f.page}: {e}")
            continue
        except requests.RequestException as e:
            avisos.append(f"{f.page}: no se pudo descargar ({e.__class__.__name__})")
            continue
        ok += 1
        for c in info["composicion"]:
            filas.append({"codigo_negocio": f.codigo_negocio, "page": f.page, "url": f.url,
                          "corte": info["corte"], **c})
    if ok < max(3, len(fichas) // 2):
        raise FormatoFichaCambiado(
            f"Solo se pudieron leer {ok} de {len(fichas)} fichas técnicas: " + "; ".join(avisos[:5]))
    return pd.DataFrame(filas), avisos
