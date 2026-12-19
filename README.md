# Plagio

Detector de plagio para código Python. Versión en Python del
[detector para C#](https://github.com/danieltm-hub/Thesis-Plagiarism-Detector).

Cada entrega se reduce a un árbol que solo conserva su estructura de control
(clases, funciones, condicionales, bucles, excepciones, saltos), de modo que
renombrar variables o cambiar el formato no oculta una copia. Los árboles se
comparan función a función con distancia de edición entre árboles.

Las decisiones de diseño y sus motivos están en
[docs/decisiones.md](docs/decisiones.md).

## Uso

```powershell
uv run plagio ruta\a\entregas
```

Cada elemento de la carpeta es una entrega: un archivo `.py` suelto o una
subcarpeta con todos sus `.py`. El reporte se guarda en
`reporte-<carpeta>.html`, en la carpeta actual, y se abre en cualquier
navegador sin conexión.

| Opción | Qué hace |
|---|---|
| `-o`, `--salida RUTA` | Guarda el reporte en otra ruta |
| `--desviaciones K` | Resalta las parejas con similitud por encima de la media más K desviaciones típicas (por defecto 2) |
| `--tamano-minimo N` | Descarta funciones y código suelto de menos de N nodos estructurales (por defecto 3) |
| `--abrir` | Abre el reporte en el navegador al terminar |
| `-h`, `--ayuda` | Muestra la ayuda |

También funciona como `python -m plagio`.

## Estado

- [x] Constructor del árbol estructural
- [x] División en unidades y comparador (TED + emparejamiento)
- [x] Carga de entregas
- [x] Reporte HTML
- [x] Línea de comandos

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
