# Dashboard de fondos de inversión colectiva del Grupo Aval

Página estática con la rentabilidad, el nivel de riesgo, los cambios semanales, el historial anual y la composición del portafolio de los fondos de inversión colectiva que administra Aval Fiduciaria. Se actualiza sola cada lunes con GitHub Actions y se publica en GitHub Pages, sin costo.

## Qué se actualiza y con qué frecuencia

| Dato | Fuente | Frecuencia real de la fuente |
|---|---|---|
| Rentabilidad, valor de la unidad, valor del fondo, inversionistas | Superintendencia Financiera, formato 523, en datos.gov.co (conjunto `qhpu-8ixx`) | Diaria (con unos días de rezago) |
| Composición del portafolio (activo, tipo de renta, calificación, sector, moneda, país, 10 principales emisores) | Fichas técnicas de Aval Fiduciaria | **Mensual**, corte a fin de mes, publicada en los 5 días hábiles siguientes |

La Superfinanciera no publica la composición del portafolio de cada fondo semana a semana; por eso la composición cambia una vez al mes y el dashboard muestra la diferencia frente a la ficha del mes anterior.

## Cómo se calcula

- Por fondo se toma la participación (tipo de participación) con más inversionistas.
- Rentabilidad efectiva anual: media geométrica de las rentabilidades semanales del valor de la unidad (neta de comisiones).
- Nivel de riesgo: volatilidad anualizada de las rentabilidades semanales del último año. Conservador < 1 %, moderado 1–5 %, mayor riesgo > 5 %. No es el perfil oficial del reglamento.
- Desde el 1 de enero de 2026 los fondos de Fiduciaria Bogotá, Fiduoccidente y Fiduciaria Popular pasaron a Aval Fiduciaria con códigos nuevos; el historial se une por el nombre del fondo.

## Alertas

Si una fuente cambia de formato o deja de actualizarse, el flujo falla, el sitio conserva la última versión buena y se abre un *issue* con la etiqueta `actualizacion-fallida` asignado al dueño del repositorio (GitHub envía un correo). Cuando vuelve a funcionar, el *issue* se cierra solo.

## Uso local

```bash
sudo apt-get install poppler-utils   # pdftotext, para leer las fichas
pip install -r requirements.txt
python actualizar.py                 # descarga todo y genera site/index.html
python actualizar.py --cache         # reutiliza las descargas de data/cache
```

Para correrlo a mano en GitHub: pestaña **Actions → Actualizar dashboard → Run workflow**.

*Rentabilidades pasadas no garantizan rentabilidades futuras. Información pública con fines informativos; no es una recomendación de inversión.*

## Guía del asesor (`site/asesores.html`)

Página complementaria para quienes venden los fondos: el asesor elige el perfil del cliente (plazo, tolerancia a caídas y monto) y ve los fondos que le sirven, con argumentos de venta, frases para el cliente y una explicación de cómo se calcula cada indicador. Usa los mismos datos del dashboard más `data/producto_fondos.csv`, que trae monto mínimo, pacto, preaviso, comisión, gastos, calificación y perfil de cada fondo copiados de las fichas técnicas (participación con más inversionistas). Ese archivo se revisa a mano cuando cambien las fichas.
