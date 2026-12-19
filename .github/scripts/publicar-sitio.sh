#!/usr/bin/env bash
# Publica en la rama gh-pages (D14): la página de web/ en la raíz y, si se
# indica, un reporte en reportes/<id>/ con su entrada en reportes/indice.json.
#
# Uso: publicar-sitio.sh CODIGO [CARPETA_DEL_REPORTE ID]
#
#   CODIGO               copia del repositorio hecha con actions/checkout (sus
#                        credenciales sirven para hacer push).
#   CARPETA_DEL_REPORTE  carpeta con index.html y metadatos.json.
#   ID                   identificador del reporte (el id del run).
#
# Datos extra para el índice, por variables de entorno (opcionales):
#   INDICE_RUN, INDICE_SOLICITUD, INDICE_EXTRACCION, INDICE_PUBLICADO.
#
# No usa un grupo de concurrency: GitHub solo deja un run pendiente por grupo
# y cancela los demás. Si otro run publicó a la vez, el push falla; entonces
# se vuelve a partir de la rama remota y se repite, regenerando el índice.
set -euo pipefail

codigo=$(cd "$1" && pwd)
reporte=${2:-}
id=${3:-}
sitio="${RUNNER_TEMP:-/tmp}/sitio-gh-pages"

git -C "$codigo" config user.name "github-actions[bot]"
git -C "$codigo" config user.email "41898282+github-actions[bot]@users.noreply.github.com"

extras=()
for clave in run solicitud extraccion publicado; do
  variable="INDICE_${clave^^}"
  if [ -n "${!variable:-}" ]; then
    extras+=(--extra "$clave=${!variable}")
  fi
done

for intento in 1 2 3 4 5; do
  git -C "$codigo" worktree remove --force "$sitio" 2>/dev/null || rm -rf "$sitio"
  git -C "$codigo" worktree prune
  git -C "$codigo" branch -D gh-pages >/dev/null 2>&1 || true
  if git -C "$codigo" fetch --quiet --depth 1 origin gh-pages 2>/dev/null; then
    git -C "$codigo" worktree add --quiet -B gh-pages "$sitio" FETCH_HEAD
  else
    echo "La rama gh-pages no existe todavía: se crea."
    git -C "$codigo" worktree add --quiet --orphan -b gh-pages "$sitio"
  fi

  # La página: todo lo de la raíz menos los reportes se sustituye por web/.
  find "$sitio" -mindepth 1 -maxdepth 1 ! -name .git ! -name reportes -exec rm -rf {} +
  cp -R "$codigo/web/." "$sitio/"
  touch "$sitio/.nojekyll"

  mensaje="Página actualizada desde ${GITHUB_SHA:-local}"
  if [ -n "$reporte" ]; then
    uv run --project "$codigo" --frozen --quiet plagio-publicar \
      "$reporte/index.html" "$sitio" --id "$id" \
      --metadatos "$reporte/metadatos.json" "${extras[@]}"
    mensaje="Reporte $id"
  fi

  git -C "$sitio" add -A
  if git -C "$sitio" diff --cached --quiet; then
    echo "No hay cambios que publicar."
    exit 0
  fi
  git -C "$sitio" commit --quiet -m "$mensaje"
  if git -C "$sitio" push --quiet origin HEAD:gh-pages; then
    echo "Publicado en gh-pages (intento $intento)."
    exit 0
  fi
  echo "::warning::Otro run publicó a la vez; se reintenta (intento $intento)."
  sleep $((intento * 5))
done

echo "::error::No se pudo publicar en gh-pages tras 5 intentos."
exit 1
