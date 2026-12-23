# Plagio

Detector de plagio para código Python. Versión en Python del
[detector para C#](https://github.com/danieltm-hub/Thesis-Plagiarism-Detector).

Cada entrega se divide en unidades (funciones, métodos y el código suelto) y
cada unidad se mira con tres criterios que no dependen de los nombres ni del
formato, de modo que renombrar variables o reordenar el código no oculta una
copia:

| Criterio | Qué compara |
|---|---|
| `control` | El árbol de estructuras de control (clases, funciones, condicionales, bucles, excepciones, saltos), con distancia de edición entre árboles. |
| `datos-wl` | El grafo de dependencias de datos (qué sentencia usa lo que otra definió), con Weisfeiler–Lehman. Rápido. |
| `datos-ged` | El mismo grafo, con distancia de edición aproximada (Riesen–Bunke). Más fino y más lento. |

Los criterios se combinan en un **plan**: etapas en cascada que van filtrando
las parejas de entregas y un orden final por un criterio o por una media
ponderada. Las decisiones de diseño y sus motivos están en
[docs/decisiones.md](docs/decisiones.md).

## En GitHub Actions, desde una página web

El repositorio incluye una página (`web/`) y dos workflows para usar el
detector sin instalar nada:

1. **Extraer** ([`extraer.yml`](.github/workflows/extraer.yml)): recibe los
   links de los repositorios de las entregas, los clona y guarda sus árboles y
   grafos como artefacto del run.
2. **Comparar** ([`comparar.yml`](.github/workflows/comparar.yml)): toma una
   extracción y un plan de criterios, genera el reporte y lo publica en GitHub
   Pages, en `reportes/<id del run>/`.

```mermaid
flowchart LR
  P[Página en GitHub Pages] -- token, workflow_dispatch --> E[Extraer]
  E -- artefacto extraccion.json --> C[Comparar]
  P -- token, workflow_dispatch --> C
  C -- push a gh-pages --> R[reportes/&lt;run&gt;/ + indice.json]
  R -- sin token --> P
```

### Puesta en marcha (una vez)

1. Fusiona los workflows en la rama por defecto: GitHub solo deja lanzar un
   `workflow_dispatch` que esté en ella.
2. Lanza una vez el workflow **Página** (pestaña *Actions → Página → Run
   workflow*) para crear la rama `gh-pages`, o lanza directamente una
   comparación.
3. Activa Pages: *Settings → Pages → Build and deployment → Deploy from a
   branch → `gh-pages` / `(root)`*. La página queda en
   `https://<usuario>.github.io/<repositorio>/`.
4. Crea un token de grano fino solo para este repositorio con el permiso
   *Actions: Read and write*. La página lo guarda en el navegador y solo lo
   envía a `api.github.com`.
5. Opcional, para clonar repositorios privados de los alumnos: crea el secreto
   `PLAGIO_TOKEN` (*Settings → Secrets and variables → Actions*) con un token
   que tenga lectura de contenidos de esos repositorios.

> **Los reportes publicados son públicos** (GitHub Pages es público salvo en
> GitHub Enterprise): cualquiera con el enlace ve el código de las entregas y el
> ranking. Desmarca *Publicar* en la página para dejar el reporte solo como
> artefacto del run.

También se pueden lanzar los workflows a mano desde *Actions → Run workflow*;
en el formulario, los repositorios se separan con `;`.

### Planes de criterios

La página ofrece presets y un modo personalizado; a mano, un plan es un JSON:

```json
{
  "etapas": [
    {"criterio": "datos-wl", "metrica": "similitud", "corte": {"tipo": "relativo", "valor": 0}},
    {"criterio": "control", "metrica": "similitud", "corte": {"tipo": "absoluto", "valor": 0.7}}
  ],
  "orden": {"por": "ponderado", "pesos": {"control": 2, "datos-wl": 1}},
  "tamano_minimo": 3
}
```

| Clave | Valores |
|---|---|
| `etapas[].criterio` | `control`, `datos-wl`, `datos-ged` |
| `etapas[].metrica` | `similitud` (por defecto) o `cobertura` (la mayor de las dos coberturas: copias parciales) |
| `etapas[].corte.tipo` | `ninguno`; `absoluto` (≥ `valor`, de 0 a 1); `relativo` (> media + `valor`·σ de las parejas que llegan a la etapa); `mejores` (las `valor` primeras) |
| `orden.por` | Un criterio, o `ponderado` con `pesos` por criterio |
| `orden.metrica` | `similitud` (por defecto) o `cobertura` |
| `tamano_minimo` | Unidades más pequeñas se ignoran: nodos del árbol en `control`, sentencias del grafo en los criterios de datos (por defecto 3) |

Cada etapa calcula su criterio solo para las parejas que siguen vivas; el
reporte resalta las que superan todas las etapas con corte. Un corte relativo
se calcula sobre las parejas que llegan a su etapa, así que conviene usarlo en
la primera y cortes absolutos en las siguientes.

| Preset | Plan |
|---|---|
| `control` | `control` con corte relativo de 2σ (el comportamiento original; plan por defecto) |
| `datos-control` | `datos-wl` por encima de su media → `control` ≥ 70 % |
| `datos` | `datos-wl` por encima de su media → `datos-ged` ≥ 70 % |
| `completo` | `datos-wl` por encima de su media → `datos-ged` ≥ 60 % → `control` ≥ 60 %, orden por la media de `control` y `datos-ged` |

## En local

```powershell
uv run plagio ruta\a\entregas
uv run plagio ruta\a\entregas --criterios datos-control
uv run plagio ruta\a\entregas --criterios plan.json --procesos 0
```

Cada elemento de la carpeta es una entrega: un archivo `.py` suelto o una
subcarpeta con todos sus `.py`. No se leen las carpetas ocultas, `__pycache__`,
`site-packages`, `node_modules` ni los entornos virtuales o instalaciones de
Python que vengan dentro, tengan el nombre que tengan. El reporte se guarda en
`reporte-<carpeta>.html`, en la carpeta actual, y se abre en cualquier
navegador sin conexión.

| Opción | Qué hace |
|---|---|
| `-o`, `--salida RUTA` | Guarda el reporte en otra ruta |
| `--criterios PLAN` | Archivo JSON con el plan, o el nombre de un preset |
| `--procesos N` | Procesos para analizar y comparar (0: uno por núcleo; por defecto 1) |
| `--desviaciones K` | Sin `--criterios`: resalta las parejas por encima de la media más K desviaciones típicas (por defecto 2) |
| `--tamano-minimo N` | Sustituye el tamaño mínimo de unidad del plan (por defecto 3) |
| `--abrir` | Abre el reporte en el navegador al terminar |
| `-h`, `--ayuda` | Muestra la ayuda |

También funciona como `python -m plagio`. Los pasos de los workflows son
comandos que también se pueden usar a mano:

```powershell
uv run plagio-extraer --repos repositorios.txt -o extraccion.json --nombre tarea3
uv run plagio-extraer --carpeta ruta\a\entregas -o extraccion.json
uv run plagio-comparar extraccion.json --criterios completo -o reporte.html --resumen resumen.md
uv run plagio-publicar reporte.html ruta\a\gh-pages --id 1 --metadatos metadatos.json
```

`repositorios.txt` tiene una entrega por línea: `URL` o `nombre URL`, solo
repositorios `https://github.com/...`; `#` empieza un comentario. Si existe la
variable de entorno `PLAGIO_TOKEN`, se usa para clonar repositorios privados.
Los repositorios se clonan de 8 en 8; con `--procesos N` (0: uno por núcleo),
`plagio-extraer` analiza los archivos en N procesos, y `plagio-comparar`
reparte las comparaciones.

## Desarrollo

Requiere [uv](https://docs.astral.sh/uv/).

```powershell
uv sync
uv run pytest
uv run ruff check
uv run ruff format --check
```

Para ver el árbol de un archivo durante el desarrollo:

```powershell
uv run python -m plagio.builder ruta\al\archivo.py
```
