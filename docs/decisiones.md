# Registro de decisiones de diseño

Versión en Python del detector de plagio, para código escrito en Python.
Referencia: `danieltm-hub/Thesis-Plagiarism-Detector` (C#, Roslyn), último commit `5023318`.

## Estado del original (punto de partida)

- `DependencyControlFlowWalker` recorre el árbol de Roslyn y construye un árbol
  reducido solo con nodos estructurales: `NAMESPACE`, `CLASS`, `STRUCT`,
  `INTERFACE`, `METHOD`, `LOCAL_FUNCTION`, `CONDITIONAL` (if, else, switch,
  ternario), `LOOP` (for, foreach, while, do), `LAMBDA`, `ANONYMOUS_METHOD`.
  Descarta identificadores, asignaciones y llamadas.
- No tiene comparación entre códigos, puntuación ni reporte.
- Fallos observados en el código (sin compilar):
  1. `Program.cs` instancia `DependencyFlowWalker`, renombrada a
     `DependencyControlFlowWalker` en el último commit.
  2. `DependencyNode.Equals` usa `Label` y `GetHashCode` usa `UniqueID`
     (contrato de `HashSet` roto); `HashSet` no garantiza el orden de los hijos.
  3. `else` comparte etiqueta con `if` y cuelga de él: `if/else` e `if { if }`
     producen el mismo árbol.

---

## D1 — Alcance de la primera versión

**Decisión:** detector completo: construcción del árbol + algoritmo de
comparación + línea de comandos que compara un conjunto de entregas y genera
un reporte.

**Alternativas descartadas:** portar solo el constructor del árbol (corregido
o literal) y dejar el comparador para después.

**Consecuencias:** el comparador no existe en el original y hay que diseñarlo
desde cero. Los fallos 2 y 3 del original se corrigen en esta versión.

## D2 — Librería de parseo

**Decisión:** LibCST (árbol sintáctico concreto).

**Alternativas descartadas:** `ast` de la biblioteca estándar (sin
dependencias, pero descarta comentarios y formato); tree-sitter (multilenguaje,
dependencia nativa, árbol menos ergonómico).

**Consecuencias:**
- Dependencia externa: `libcst` (1.10.0 publica wheels para CPython 3.9–3.15,
  incluido `win_amd64`).
- Conserva comentarios y espacios, por si en el futuro se usan como señal.
- Ofrece proveedores de metadatos (`ScopeProvider`, `PositionProvider`,
  `QualifiedNameProvider`), equivalente aproximado al `SemanticModel` de Roslyn,
  útil para dependencias de datos más adelante.
- El recorrido se hace con `libcst.CSTVisitor` (`visit_X` / `leave_X`); el
  ancestro estructural se mantiene con una pila en lugar del diccionario por
  hash del original.

## D3 — Tabla de equivalencias de nodos

**Decisión:**
- Se reutiliza el vocabulario de etiquetas de la versión C# y solo se añaden
  las que Python necesita, para que los árboles de ambas versiones sean
  comparables.
- Nivel de detalle: estructuras de control más excepciones, `with` y hojas de
  salto (`return`, `break`, `continue`, `raise`, `yield`).
- Las comprehensions se tratan como bucles.

| Etiqueta | Python (nodo LibCST) | Origen |
|---|---|---|
| `CLASS_NODE` | `ClassDef` | C# |
| `METHOD_NODE` | `FunctionDef` cuya definición contenedora más cercana es una clase | C# |
| `LOCAL_FUNCTION_NODE` | `FunctionDef` cuya definición contenedora más cercana es una función | C# |
| `FUNCTION_NODE` | `FunctionDef` sin clase ni función contenedora | nueva |
| `CONDITIONAL_NODE` | `If`, `IfExp`, `Match`, `CompIf` | C# |
| `ELSE_NODE` | `Else` de `if`, `for`, `while` y `try` | nueva (corrige fallo 3) |
| `CASE_NODE` | `MatchCase` | nueva |
| `LOOP_NODE` | `For`, `While`, `CompFor` | C# |
| `LAMBDA_NODE` | `Lambda` | C# |
| `TRY_NODE` | `Try`, `TryStar` | nueva |
| `EXCEPT_NODE` | `ExceptHandler`, `ExceptStarHandler` | nueva |
| `FINALLY_NODE` | `Finally` | nueva |
| `WITH_NODE` | `With` | nueva |
| `RETURN_NODE` | `Return` | nueva |
| `BREAK_NODE` | `Break` | nueva |
| `CONTINUE_NODE` | `Continue` | nueva |
| `RAISE_NODE` | `Raise` | nueva |
| `YIELD_NODE` | `Yield` (incluye `yield from`) | nueva |

Sin equivalente en Python: `NAMESPACE_NODE`, `STRUCT_NODE`, `INTERFACE_NODE`,
`ANONYMOUS_METHOD_NODE`.

**Normalizaciones:**
- `elif` se representa como `ELSE_NODE` → `CONDITIONAL_NODE`, igual que el
  `else if` de C#.
- Una comprehension `[x for a in A for b in B if c]` produce
  `LOOP_NODE` → `LOOP_NODE` → `CONDITIONAL_NODE`.
- `async def`, `async for` y `async with` reciben la misma etiqueta que su
  forma síncrona.
- Se ignoran decoradores, anotaciones de tipo, docstrings, comentarios y todo
  nodo no listado; sus hijos estructurales cuelgan del ancestro estructural más
  cercano.
- El código a nivel de módulo cuelga de la raíz `START`.
- Los hijos se guardan en una lista en el orden del código fuente (corrige el
  fallo 2).

**Alternativas descartadas:** vocabulario propio de Python; solo estructuras de
control como el original; añadir hojas para sentencias simples; etiqueta
propia para comprehensions o ignorarlas.

**Revisión tras implementar el constructor (2026-12-19):** se consideró
convertir `return`, `yield` y `raise` en hojas y colocar delante, como hermanos,
las estructuras de su expresión (el orden en que Python las evalúa), para que
`return [x for x in xs]` y su versión con bucle dieran el mismo árbol. Se
decidió mantenerlos como nodos con hijos: `return [...]` produce
`RETURN_NODE` → `LOOP_NODE`.

**Consecuencias:** para que los árboles sigan siendo comparables entre
lenguajes, la versión C# tendría que adoptar las etiquetas nuevas (`ELSE_NODE`,
`CASE_NODE`, `TRY_NODE`, etc.); eso queda pendiente en el otro repositorio.

## D4 — Algoritmo de comparación

**Decisión:** distancia de edición entre árboles (TED) por unidad, con
emparejamiento óptimo entre las unidades de dos entregas.

1. **Unidades.** Cada entrega se divide en unidades:
   - cada subárbol `FUNCTION_NODE` o `METHOD_NODE` (las funciones locales y
     lambdas quedan dentro de la unidad que las contiene);
   - por cada archivo, una unidad de módulo con lo que queda fuera de funciones
     y métodos, para no perder los programas escritos como script.
   Las unidades con menos de 3 nodos se descartan (parámetro configurable),
   porque funciones triviales como un getter coinciden en todas las entregas.
2. **Similitud entre unidades.**
   `sim(a, b) = max(0, 1 - TED(a, b) / max(|a|, |b|))`, con coste 1 para
   insertar, borrar o renombrar un nodo. Rango [0, 1].
3. **Emparejamiento.** Algoritmo húngaro sobre la matriz de pesos
   `sim(a, b) · (|a| + |b|)` para asignar a cada unidad de A como máximo una
   de B, maximizando la puntuación simétrica del punto 4. Las unidades sin
   pareja aportan 0.
4. **Puntuación de la pareja de entregas.**
   - Simétrica: `Σ sim(a, b) · (|a| + |b|) / (Σ|A| + Σ|B|)` sobre las parejas
     emparejadas.
   - Cobertura de A: `Σ sim(a, b) · |a| / Σ|A|`, la fracción de A (ponderada
     por tamaño y similitud) que encuentra pareja en B; la de B, igual. Sirve
     para detectar a quien copió solo una parte de un trabajo más grande.

**Ajustes al implementar (2026-12-19):**
- La distancia puede superar el tamaño del árbol mayor (una cadena de 6 nodos
  frente a una estrella de 6 tiene distancia 8), así que la similitud se acota
  a 0 para mantenerla en [0, 1].
- El emparejamiento pondera por tamaño en lugar de maximizar la similitud sin
  ponderar, para que optimice exactamente la puntuación que se reporta.

**La etiqueta de la raíz de una unidad no cuenta (2026-12-19):** al comparar
dos unidades, sus raíces (`START` del módulo, `FUNCTION_NODE` o `METHOD_NODE`)
cuentan como iguales.
- *Motivo:* en las entregas de ejemplo, la función `area` copiada dentro de una
  clase daba 80 % con el cuerpo idéntico, porque renombrar la raíz costaba 1
  de sus 5 nodos; cuanto más pequeña la unidad, más pesa. Que la unidad sea
  función, método o código del módulo no aporta estructura, y tanto meter
  funciones en una clase como envolver un script en `def main():` son
  disfraces habituales. Ahora los dos casos dan 100 %.
- *Cómo:* `tree_edit_distance` admite `ignore_root_labels`, y
  `unit_similarity` lo activa siempre. Las unidades conservan su etiqueta real.
  Dentro de la unidad las etiquetas se siguen comparando: un
  `LOCAL_FUNCTION_NODE` frente a un `METHOD_NODE` anidado sigue costando 1.
- *Se decidió en dos pasos:* primero solo función y método, y después también
  la unidad de módulo.
- *Consecuencia:* la unidad de módulo pasa a ser una candidata más para
  emparejarse con funciones. En el ejemplo, la pareja ana/carla sube de 40 % a
  51 % y la copia ana/bob sigue siendo la única que supera el umbral.

**Alternativas descartadas:**
- TED del árbol completo: reordenar funciones hunde la similitud.
- Huellas de subárboles: solo cuenta coincidencias exactas.
- Secuencia de etiquetas + Greedy String Tiling: pierde parte de la estructura.

**Consecuencias:**
- No le afecta reordenar funciones ni moverlas de archivo.
- El reporte puede listar qué funciones de A se corresponden con cuáles de B.
- Coste: n entregas generan n(n-1)/2 parejas, y cada pareja |A|·|B| cálculos
  de TED sobre árboles pequeños (los árboles reducidos tienen muchos menos
  nodos que el AST).

## D5 — Unidad de entrega

**Decisión:** la entrada es una carpeta; cada elemento directo es una entrega:
- un archivo `.py` suelto es una entrega de un solo archivo;
- una subcarpeta es una entrega con todos sus `.py`, buscados recursivamente.

Detalles por defecto:
- Se ignoran otros tipos de archivo, carpetas ocultas, `__pycache__` y
  entornos virtuales (`venv`, `.venv`, `env`).
- Un archivo que LibCST no puede parsear se informa como error y se excluye,
  sin detener el análisis del resto.
- Las unidades de todos los archivos de una entrega se juntan en un solo
  conjunto, así que mover una función a otro archivo no oculta la copia.

**Alternativas descartadas:** exactamente un `.py` por entrega; solo
subcarpetas por alumno.

### Ajustes al implementar (2026-12-19)

- **Nombre de la entrega:** es el nombre del elemento tal cual, con `.py` si
  es un archivo. Así `ana.py` y la carpeta `ana/` no chocan.
- **Archivos ocultos:** también se ignoran los archivos que empiezan por
  punto, no solo las carpetas. Los `.pyi` y otras extensiones no se leen.
- **Entregas sin nada analizable:** una carpeta sin ningún `.py`, o cuyos
  archivos fallan todos, se excluye y se informa como error de la entrega
  completa, además del error de cada archivo. Una entrega que se analiza pero
  no tiene unidades (solo asignaciones sueltas) se conserva y saldrá con
  similitud 0.
- **Decodificación:** la hace el cargador como Python (declaración de
  codificación o BOM; si no, UTF-8) y le pasa el texto a LibCST. Así el
  reporte muestra exactamente el código que se analizó.
- **Errores que excluyen un archivo:** errores de sintaxis (incluido código de
  Python 2, por ejemplo `print 'hola'`), bytes que no se pueden decodificar,
  declaración de codificación inválida o bytes nulos, anidamiento demasiado
  profundo y fallos de lectura. Cualquier otro error es un fallo del programa
  y lo detiene.
- **Orden:** las entregas se ordenan por nombre sin distinguir mayúsculas.
  Dentro de una carpeta, los archivos se ordenan por nombre y los de cada
  carpeta van antes que los de sus subcarpetas. Las carpetas ignoradas no se
  recorren, así que un `venv` dentro de una entrega no ralentiza la carga.
- **Texto para el reporte:** cada entrega guarda el texto de sus archivos
  analizados con la ruta relativa a la entrega (`lib/busqueda.py`), que es la
  que aparece en las unidades.

### Ajuste con entregas reales (2026-12-23)

Al probar con proyectos reales apareció un proyecto de Godot que trae un
Python completo para cada plataforma (`addons/pythonscript/windows-64`,
`x11-64`…): 34 de sus 50 archivos `.py` eran de esa instalación (biblioteca
estándar, `site-packages`, lanzadores de pip) y 2 ni siquiera parseaban. Dos
alumnos con el mismo complemento parecerían copiarse.

- **También se ignoran** `site-packages`, `dist-packages` y `node_modules`
  (este puede traer `.py` de herramientas de Node), en cualquier lugar.
- **Instalaciones y entornos con cualquier nombre:** una carpeta con
  `pyvenv.cfg`, con `python.exe` o con `bin/python3` es una instalación. De
  ella se ignoran sus carpetas de instalación (`Lib`, `Scripts`, `bin`,
  `include`, `DLLs`, `tcl`…), sin distinguir mayúsculas, pero no los `.py`
  que estén a su lado: a veces el entorno se crea en la raíz del proyecto.
- Una carpeta `lib` o `bin` sin intérprete se lee como siempre.
- En ese proyecto quedan sus 16 archivos y 0 errores; en otros 15 proyectos
  reales de la misma tarea la carga no cambia.

## D6 — Implementación de los algoritmos

**Decisión:** implementación propia de la distancia de edición entre árboles
(Zhang–Shasha) y del emparejamiento óptimo (algoritmo húngaro), con tests
contra ejemplos de resultado conocido.

**Alternativas descartadas:**
- `apted` + `scipy`: `scipy` pesa decenas de MB para una sola función, y
  `apted` publicó la 1.1.0 el 2026-12-14 tras no tener versiones desde 2017,
  lo que obligaría a revisarla antes de depender de ella.
- Distancia propia + `scipy.optimize.linear_sum_assignment`.
- `zss`: sin versiones desde 2018 y sin wheel.

**Consecuencias:** la única dependencia de ejecución sigue siendo `libcst`. Los
costes de inserción, borrado y renombrado quedan bajo control del proyecto, por
si más adelante se ponderan por etiqueta.

## D7 — Formato del reporte

**Decisión:** un reporte HTML como única salida de resultados.

- Archivo único autocontenido (CSS y JS incrustados, sin recursos externos),
  para abrirlo sin conexión o enviarlo por correo.
- Contenido: ranking de parejas de entregas ordenado por similitud, con las que
  superan el umbral resaltadas; para cada pareja, puntuación simétrica,
  cobertura de cada lado y las unidades emparejadas lado a lado con su código
  fuente y su similitud.
- Las líneas de cada unidad se obtienen con el `PositionProvider` de LibCST.
- Se genera con la biblioteca estándar (`html.escape` y plantillas propias),
  sin Jinja2 ni resaltado de sintaxis, para no añadir dependencias.
- La consola solo muestra progreso, errores de parseo y la ruta del reporte.

**Alternativas descartadas:** tabla en consola, JSON y CSV.

**Consecuencias:** no hay salida legible por máquina; si la tesis necesita
calcular métricas sobre los resultados, habrá que añadir JSON más adelante.

### Concreción del reporte (2026-12-19)

- **Detalle de todas las parejas, armado con JavaScript.** El código de cada
  entrega se incrusta una sola vez como JSON, junto con sus unidades y las
  parejas con sus emparejamientos. Al pulsar una pareja, el JavaScript arma
  su detalle. Así el tamaño crece con el número de entregas y no con el de
  parejas (50 entregas son 1225 parejas). El ranking, el resumen y los
  errores son HTML estático y se ven sin JavaScript; el detalle no.
  *Descartadas:* detalle estático solo para las parejas sobre el umbral, y
  detalle estático de todas (archivo de decenas de MB).
- **Ranking ordenable por columna.** Por defecto se ordena por similitud
  simétrica; pulsando la cabecera se ordena por la cobertura de A o la de B,
  que detectan la copia parcial (A con 3 funciones copiadas de las 10 de B
  tiene cobertura 1.0 y similitud 0.46). *Descartadas:* orden fijo por
  similitud y orden fijo por cobertura máxima.
- **Umbral relativo: media + 2σ.** Se resaltan las parejas cuya similitud
  supera la media más 2 desviaciones típicas (poblacionales) de todas las
  parejas, porque las entregas de un mismo enunciado se parecen mucho por
  estructura y un umbral fijo depende de cada enunciado. Las celdas de
  cobertura se resaltan con la misma regla aplicada a todas las coberturas.
  El reporte muestra la cuenta (media, σ y umbral). El número de
  desviaciones se podrá cambiar desde la línea de comandos.
  *Descartadas:* umbral fijo de 0.8 configurable; degradado de color sin
  umbral.
- **Secciones extra:** errores de carga (entregas y archivos excluidos con su
  motivo) y resumen por entrega (su pareja más parecida y la puntuación).
  *Descartadas por ahora:* matriz de similitud N×N y resaltado de las líneas
  emparejadas, que necesitaría reconstruir el emparejamiento de nodos de
  Zhang–Shasha.
- **Comparación de todas las parejas:** va en un módulo nuevo, `analysis.py`,
  que se añade a la tabla de D8. Ahí calcula también el umbral, para que la
  consola pueda decir cuántas parejas lo superan, y ahí irían más adelante
  las optimizaciones de rendimiento.

*Consecuencias del umbral relativo:*
- Con n parejas, el valor más alejado posible está a (n−1)/√n desviaciones de
  la media. Con 2σ hacen falta al menos 6 parejas (4 entregas) para que alguna
  pueda resaltarse, y el reporte lo avisa.
- Si casi todo el curso copia de la misma fuente, la media sube y el umbral
  deja de resaltar a esa mayoría; el ranking ordenado sigue mostrándola
  arriba.

## D8 — Configuración del proyecto

**Decisión:**
- Python `>=3.12` para ejecutar el detector. Se desarrolla con 3.15 (instalado);
  ruff apunta a `py312` para detectar sintaxis más nueva que el mínimo.
- uv para entorno y dependencias; `uv.lock` se versiona para que los resultados
  sean reproducibles. Backend de construcción: `uv_build`.
- pytest para tests y ruff como linter y formateador.

Valores por defecto adoptados sin consulta:
- Paquete y comando `plagio`, código en `src/plagio/`, tests en `tests/`.
- Línea de comandos con `argparse`: `plagio <carpeta> -o reporte.html`.
- Identificadores y comentarios del código en inglés, como el original; textos
  para el usuario (consola y reporte) en español.
- Repositorio git local en la rama `main`.

**Alternativas descartadas:** Python `>=3.11` o solo 3.15; pip + venv; Poetry;
añadir mypy o prescindir de ruff.

**Estructura de módulos prevista:**

| Módulo | Responsabilidad |
|---|---|
| `labels.py` | Enumeración `Label` con el vocabulario de D3 |
| `tree.py` | `Node`: etiqueta, líneas de origen e hijos ordenados |
| `builder.py` | Recorrido LibCST que construye el árbol estructural |
| `units.py` | División del árbol en unidades (D4) |
| `ted.py` | Distancia de edición Zhang–Shasha (D6) |
| `matching.py` | Algoritmo húngaro (D6) |
| `similarity.py` | Similitud entre unidades y entre entregas (D4) |
| `submissions.py` | Carga de entregas desde la carpeta de entrada (D5) |
| `analysis.py` | Comparación de todas las parejas y umbral relativo (D7) |
| `report.py` | Reporte HTML (D7); CSS y JS en `assets/` |
| `cli.py` | Línea de comandos (D9); también `python -m plagio` |

## D9 — Línea de comandos

**Decisión:**

```
plagio <carpeta> [-o RUTA] [--desviaciones K] [--tamano-minimo N] [--abrir]
```

- **Opciones en español:** `-o/--salida`, `--desviaciones` (umbral de D7, por
  defecto 2), `--tamano-minimo` (unidades más pequeñas se descartan, D4; por
  defecto 3), `--abrir` y `-h/--ayuda`. La ayuda y los mensajes de error de
  `argparse` se traducen con un formateador y una tabla de mensajes propios.
  *Descartada:* opciones en inglés (`--output`, `--sigmas`...) con los
  mensajes internos de `argparse` sin traducir.
- **Salida por defecto:** `reporte-<carpeta>.html` en la carpeta actual (por
  ejemplo `reporte-tarea3.html`), para que los reportes de tareas distintas no
  se pisen. *Descartadas:* `reporte.html` fijo; `-o` obligatorio.
- **Abrir el reporte solo con `--abrir`**, en el navegador predeterminado; por
  defecto solo se muestra la ruta, para no molestar en scripts ni en
  servidores sin pantalla. *Descartadas:* abrir siempre salvo `--no-abrir`;
  no ofrecerlo.

Valores por defecto adoptados sin consulta:
- El progreso, los errores de carga y los avisos van a la salida de error; la
  ruta del reporte, a la salida estándar. El progreso se actualiza en una
  sola línea solo si la salida de error es una terminal.
- La consola también dice cuántas parejas superan el umbral.
- Códigos de salida: 0 si se escribió el reporte, 1 si no se pudo escribir,
  2 si los argumentos no son válidos (incluida una carpeta que no existe).
- Con menos de 2 entregas se avisa, pero el reporte se escribe igual, con los
  errores de carga.
- Si el archivo de salida ya existe, se sobrescribe.
- Las opciones no admiten abreviaturas (`--desv` no vale), para que añadir
  opciones más adelante no rompa scripts.

**Ampliación con la versión para Actions (D10, D13):**
- `plagio` acepta `--criterios PLAN` (un archivo JSON o el nombre de un preset)
  y `--procesos N` (0: uno por núcleo), que reparte la carga de las entregas y
  las comparaciones. `--desviaciones` solo vale sin
  `--criterios`, porque el plan ya lleva sus cortes; `--tamano-minimo`
  sustituye el del plan. La consola resume cada etapa (umbral y parejas que
  pasan) y cuántas parejas superan todas.
- Los pasos de los workflows son comandos propios, con las mismas reglas
  (español, errores con código 2):
  - `plagio-extraer (--repos LISTA | --carpeta RUTA) -o JSON [--nombre N]
    [--resumen MD] [--procesos N]`. Termina con código 1 si no se pudo cargar
    ninguna entrega. El progreso de cada repositorio se muestra al terminarlo,
    en el orden en que terminan.
  - `plagio-comparar EXTRACCION -o HTML [--criterios PLAN] [--procesos N]
    [--resumen MD] [--metadatos JSON] [--enlace URL]`.
  - `plagio-publicar REPORTE SITIO --id ID [--metadatos JSON] [--extra
    CLAVE=VALOR]...`.
- La carga ya no descarta unidades pequeñas: el tamaño mínimo se aplica al
  comparar, con la medida de cada criterio (D13).

## D10 — Versión para GitHub Actions con página web

**Decisión:** los cálculos corren en GitHub Actions y una página estática los
lanza:

1. **Extraer** (`extraer.yml`): recibe los links de los repositorios, los clona
   y guarda por cada unidad su árbol de control (D3) y su grafo de datos (D11)
   en un JSON, que queda como artefacto del run.
2. **Comparar** (`comparar.yml`): toma una extracción ya hecha (por el id de
   su run) y un JSON de criterios (D13), genera el reporte y lo publica (D14).
   Separar los pasos permite probar varias combinaciones de criterios sin
   volver a clonar.
3. **Página** (`web/`): formulario para los links y constructor de criterios.
   Lanza los workflows con la API REST (`workflow_dispatch`) usando un token
   de grano fino del usuario (permiso *Actions* de lectura y escritura sobre
   el repositorio), que solo vive en el navegador y solo se envía a
   `api.github.com`. Sigue el estado de los runs y lista los reportes.

*Descartadas:* una página que abre issues prellenados (sin token, pero rígida
para repetir comparaciones) y usar solo el formulario *Run workflow* de la
pestaña Actions.

**Consecuencias:**
- Un `workflow_dispatch` solo se puede lanzar si el workflow existe en la
  rama por defecto: el flujo completo se prueba después de fusionar.
- La API no devuelve el id del run lanzado; la página manda un identificador
  de solicitud que el workflow pone en su `run-name`, y lo busca ahí.
- Los repositorios privados de los alumnos se pueden clonar si el repositorio
  de ejecución tiene el secreto `PLAGIO_TOKEN`; si no, solo los públicos.
- Las entradas de los formularios nunca se interpolan en comandos de shell:
  pasan por variables de entorno y archivos, para evitar inyecciones.
- Los repositorios se clonan de 8 en 8, porque cada clonado espera sobre todo a
  la red (1,7 s de media en las pruebas), y se analizan en un proceso por
  núcleo. La extracción guarda las entregas en el orden de la lista, termine
  cada una cuando termine.

## D11 — Grafo de datos

**Decisión:** por cada unidad (D4), un grafo dirigido de dependencias de datos:
- **Nodos:** las sentencias que leen o escriben datos, etiquetadas por su
  tipo (`ASSIGN`, `AUG_ASSIGN`, `CALL`, `EXPR`, `RETURN`, `RAISE`, `DEL`,
  `ASSERT`, `PARAM`, `IF`, `WHILE`, `FOR`, `WITH`, `EXCEPT`, `MATCH`,
  `CASE`, `DEF`, `CLASS`), nunca por los nombres de las variables. Las
  cabeceras de las sentencias compuestas (la condición de un `if`, el
  objetivo e iterable de un `for`...) son un nodo; su cuerpo, otros.
- **Aristas:** de la sentencia que define un nombre a cada sentencia que lo
  usa, según el `ScopeProvider` de LibCST (previsto en D2). LibCST enlaza cada
  uso con las definiciones del mismo nombre que lo preceden en el código, o
  con todas si el uso está en una función anidada; un `x += 1` cuenta además
  como uso de las otras definiciones de `x`.
- **Fuera del grafo:** importaciones, docstrings, `pass`, `...`, `global` y
  `nonlocal` (no aportan lógica propia), los bucles sobre sí misma y las
  aristas entre unidades distintas.

**Consecuencias:** el grafo no es sensible al flujo (no calcula definiciones
alcanzables sobre un grafo de control), y los atributos (`self.x`) no se
siguen como variables. Ambas cosas quedan como mejora posible.

## D12 — Distancias del grafo de datos

**Decisión:** dos criterios, que se eligen en la cascada (D13):
- **`datos-wl`, Weisfeiler–Lehman** (Shervashidze et al., 2011): cada nodo se
  re-etiqueta 2 veces con su etiqueta y las de sus vecinos de entrada y de
  salida (con un hash estable, BLAKE2), y se compara el multiconjunto de
  etiquetas: `Σ min / Σ max`. Lineal en el tamaño del grafo: buen primer
  filtro.
- **`datos-ged`, edición aproximada** (Riesen y Bunke, 2009): se asignan los
  nodos con el algoritmo húngaro sobre costes que incluyen la diferencia de
  grado de entrada y de salida, y se cuenta el coste real de esa asignación
  (nodos y aristas), que es una cota superior de la distancia de edición.
  Similitud `max(0, 1 − d / max(|V|+|E|))`. O(n²·m) por par de unidades de
  n ≤ m sentencias.

*Descartadas:* solo una de las dos.

**Revisión de rendimiento** (la distancia de edición era el 85 % del coste de
una comparación con los dos criterios de datos):
- **Matriz reducida** (Serratosa, 2014): la matriz de asignación es de n × m en
  lugar de (n+m)². Con nuestros costes, sustituir un nodo nunca cuesta más que
  borrarlo e insertar otro, así que una asignación óptima sustituye tantos
  nodos como tiene el grafo menor; basta cobrar cada sustitución menos la
  inserción (o el borrado) que ahorra. Es de 8 a 15 veces más rápida.
  - El coste óptimo es el mismo: comprobado en 3000 de 3000 pares de grafos
    reales y, en las pruebas, contra fuerza bruta.
  - Cuando hay empates puede elegir otra asignación óptima, y la distancia
    cambia en un 32 % de los pares de unidades, en promedio a mejor: exacta en
    el 58 % de los pares aleatorios de las pruebas, frente al 54 %.
  - En una clase de 33 entregas, la similitud de las parejas se movió un 0,7 %
    de media (3,7 % como máximo) y se resaltaron las mismas.
- Dos grafos idénticos están a distancia 0 sin calcular la asignación (con
  nodos intercambiables, la asignación sola podría cruzarlos).
- Cada proceso guarda las distancias por forma del grafo (etiquetas y
  aristas), hasta 65 536: en una clase, más de la mitad de las comparaciones
  se repiten, sobre todo entre funciones cortas. Ahorra un 26 % más.
- Weisfeiler–Lehman calcula `Σ max` como `Σ a + Σ b − Σ min`, con los totales
  guardados en cada grafo: 6 veces más rápido y el mismo resultado.

## D13 — Combinación de criterios

**Decisión:** una comparación sigue un plan en JSON:
- **Etapas en cascada:** cada etapa calcula un criterio (`control`,
  `datos-wl` o `datos-ged`) para las parejas que siguen vivas y las filtra
  por una métrica (`similitud`, o `cobertura`, la mayor de las dos) con un
  corte: `ninguno`, `absoluto` (≥ valor), `relativo` (> media + K·σ de esa
  etapa, D7) o `mejores` (las N primeras).
- **Orden final:** por la métrica de un criterio, o `ponderado`: media
  ponderada de la similitud de varios criterios, que se calculan para las
  parejas que superan todas las etapas.
- **Tamaño mínimo:** se aplica al comparar, con la medida de cada criterio
  (nodos del árbol de control o sentencias del grafo de datos), así que la
  extracción guarda todas las unidades.
- Se resaltan las parejas que superan todas las etapas con corte. El plan por
  defecto (una etapa `control` con corte relativo de 2σ) reproduce el
  comportamiento de D7.
- La página ofrece presets y un modo personalizado. Los presets son:
  - `control`: una etapa `control` con corte relativo de 2σ, el plan por defecto.
  - `datos-control`: `datos-wl` por encima de su media, luego `control` ≥ 70 %.
  - `datos`: `datos-wl` por encima de su media, luego `datos-ged` ≥ 70 %.
  - `completo`: `datos-wl` por encima de su media, `datos-ged` ≥ 60 %,
    `control` ≥ 60 %, y orden por la media de `control` y `datos-ged`.

*Descartadas:* solo cascada; solo media ponderada.

**Consecuencias:**
- Sobre D7: ya no se resaltan por separado las celdas de cobertura; para buscar
  copias parciales se usa la métrica `cobertura`.
- El corte relativo de una etapa se calcula sobre las parejas que llegan a
  ella. En la primera son todas; en las siguientes son pocas y de puntuación
  alta, y media + 2σ puede ser inalcanzable (con 3 parejas, por ejemplo). Por
  eso los presets usan el corte relativo solo en la primera etapa y cortes
  absolutos después, y el reporte avisa cuando un corte relativo no se puede
  superar.
- Las escalas de los criterios difieren: con Weisfeiler–Lehman el código no
  relacionado ronda el 10 % y una copia con nombres cambiados el 75 %, mientras
  que con `control` y `datos-ged` rondan el 30 % y el 95 %. Un mismo corte
  absoluto no significa lo mismo en todos.

## D14 — Publicación de los reportes

> **Sustituida por D15 para los reportes** (2026-12-23). Sigue vigente para la
> página, que se publica en `gh-pages`, y para los reintentos del push.

**Decisión:** cada comparación publica su reporte en GitHub Pages, en la rama
`gh-pages`: `reportes/<id del run>/index.html`, más un índice
`reportes/indice.json` que la página lee sin token. La página misma también se
publica en esa rama (workflow `pagina.yml`). El reporte queda además como
artefacto del run.

*Descartadas:* una rama de resultados leída con el token; solo artefactos.

**Consecuencias:**
- **Los reportes son públicos** si el sitio lo es (Pages privado solo existe en
  GitHub Enterprise): cualquiera con el enlace ve el código y el ranking.
- Hay que activar Pages una vez a mano: *Settings → Pages → Deploy from a
  branch → `gh-pages` / root*.
- Dos runs pueden publicar a la vez. Al implementarlo se descartó serializarlos
  con `concurrency`: GitHub deja un solo run pendiente por grupo y cancela los
  demás, así que con tres comparaciones seguidas se perdería una. En su lugar,
  `.github/scripts/publicar-sitio.sh` hace push y, si otro run publicó antes,
  vuelve a partir de la rama remota, regenera el índice y lo reintenta (hasta 5
  veces).
- Cada publicación copia también `web/` a la raíz del sitio, así que la
  página siempre corresponde al código con que se generó el último reporte; el
  workflow `pagina.yml` la actualiza cuando cambia `web/` en la rama por
  defecto.

## D15 — Resultados separados por persona

**Decisión (2026-12-23):** cada persona usa la página con un token de su propio
repositorio, público o privado, y solo ve los resultados de ese repositorio.

**Cómo se hace:**
- El repositorio de cada persona es una copia de este, creada como plantilla.
  Los workflows corren en ella y con sus minutos de Actions.
- «Comparar» guarda el reporte en la rama `resultados` de la copia
  (`reportes/<id del run>/` y `reportes/indice.json`) y la página lo lee con el
  token. Era la opción descartada en D14; ahora hace falta porque Pages es
  público. Ya no se publican reportes en Pages.
- La página común no propone ningún repositorio ni lista reportes sin token. Al
  cambiar el token o el repositorio borra lo mostrado y descarta las respuestas
  pendientes del anterior.
- Solo acepta repositorios en los que la persona puede escribir, y avisa si la
  copia es antigua (su `comparar.yml` no tiene la entrada `guardar`).
- El token necesita además *Contents: Read-only*.

*Descartadas:*
- Calcular en el repositorio central y escribir en el de cada persona: habría
  que entregar su token al workflow, y las ejecuciones serían públicas.
- Leer los artefactos: caducan a los 30 días y vienen en zip.

**Consecuencias:**
- La privacidad la da GitHub, no la página: con una copia **pública**, sus runs,
  artefactos y rama `resultados` los ve cualquiera. La página lo avisa y en ese
  caso no marca *Guardar*.
- El reporte se abre en `visor.html`, dentro de un `<iframe sandbox>` sin
  `allow-same-origin` y sin red, porque contiene código de terceros y no debe
  poder leer el token. El visor se niega a funcionar sin ese aislamiento.
- Las copias no se actualizan solas.
- El CI y la publicación automática de la página solo corren en el repositorio
  original. En una copia privada el CI fallaba al clonarse a sí misma.
