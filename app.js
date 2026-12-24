// Página del detector de plagio (D10): lanza los workflows «Extraer» y
// «Comparar» en el repositorio de cada persona y muestra los reportes guardados
// en él (D15). El token solo vive en este navegador y solo se envía a
// api.github.com; el sitio no guarda resultados de nadie.
(() => {
  "use strict";

  const API = "https://api.github.com";
  const WORKFLOWS = { extraer: "extraer.yml", comparar: "comparar.yml" };
  const RAMA_RESULTADOS = "resultados";
  const CRITERIOS = {
    control: "Flujo de control",
    "datos-wl": "Datos (Weisfeiler–Lehman)",
    "datos-ged": "Datos (edición aproximada)",
  };
  const METRICAS = { similitud: "similitud", cobertura: "cobertura (la mayor de las dos)" };
  const CORTES = {
    ninguno: "sin corte",
    absoluto: "absoluto (≥ %)",
    relativo: "relativo (media + K·σ)",
    mejores: "las N mejores",
  };

  // Copia de plagio.plan.PRESETS; tests/test_web.py comprueba que coinciden.
  // prettier-ignore
  const PRESETS = /* presets */ {"control": {"etapas": [{"criterio": "control", "metrica": "similitud", "corte": {"tipo": "relativo", "valor": 2.0}}], "orden": {"por": "control", "metrica": "similitud"}, "tamano_minimo": 3}, "datos-control": {"etapas": [{"criterio": "datos-wl", "metrica": "similitud", "corte": {"tipo": "relativo", "valor": 0.0}}, {"criterio": "control", "metrica": "similitud", "corte": {"tipo": "absoluto", "valor": 0.7}}], "orden": {"por": "control", "metrica": "similitud"}, "tamano_minimo": 3}, "datos": {"etapas": [{"criterio": "datos-wl", "metrica": "similitud", "corte": {"tipo": "relativo", "valor": 0.0}}, {"criterio": "datos-ged", "metrica": "similitud", "corte": {"tipo": "absoluto", "valor": 0.7}}], "orden": {"por": "datos-ged", "metrica": "similitud"}, "tamano_minimo": 3}, "completo": {"etapas": [{"criterio": "datos-wl", "metrica": "similitud", "corte": {"tipo": "relativo", "valor": 0.0}}, {"criterio": "datos-ged", "metrica": "similitud", "corte": {"tipo": "absoluto", "valor": 0.6}}, {"criterio": "control", "metrica": "similitud", "corte": {"tipo": "absoluto", "valor": 0.6}}], "orden": {"por": "ponderado", "metrica": "similitud", "pesos": {"control": 0.5, "datos-ged": 0.5}}, "tamano_minimo": 3}} /* fin presets */;

  const OPCIONES_PRESET = [
    ["datos-control", "Datos → Control",
      "Filtra con Weisfeiler–Lehman (se quedan las parejas por encima de la media) y exige " +
      "después un 70 % de similitud en el flujo de control."],
    ["control", "Solo control",
      "El criterio original: flujo de control, resaltando las parejas por encima de la " +
      "media más 2 desviaciones típicas."],
    ["datos", "Solo datos",
      "Weisfeiler–Lehman por encima de la media y después edición aproximada del grafo de " +
      "datos ≥ 70 %."],
    ["completo", "Completo",
      "Weisfeiler–Lehman, edición aproximada ≥ 60 % y control ≥ 60 %; ordena por la media " +
      "de control y edición aproximada."],
    ["personalizado", "Personalizado",
      "Elige las etapas, sus cortes y el orden final."],
  ];

  // Las mismas reglas que plagio.extraction.parse_repository_list.
  const URL_REPO =
    /^https:\/\/github\.com\/([A-Za-z0-9](?:[A-Za-z0-9-]{0,38}))\/([A-Za-z0-9._-]{1,100}?)(?:\.git)?\/?$/;
  const NOMBRE_ENTREGA = /^[\p{L}\p{N}_@+-][\p{L}\p{N}_ .@+\/-]{0,99}$/u;
  const ID_REPORTE = /^[A-Za-z0-9_-]{1,64}$/;
  const NOMBRE_REPO = /^[A-Za-z0-9-]+\/[A-Za-z0-9._-]+$/;

  const $ = (id) => document.getElementById(id);
  const estado = {
    // Datos del repositorio ya comprobado; null hasta comprobar el acceso.
    acceso: null,
    // Cambia con el token o el repositorio: lo pedido antes se descarta.
    sesion: 0,
    ejecuciones: [],
    reportes: new Map(),
    abierto: null,
    plan: copia(PRESETS["datos-control"]),
    preset: "datos-control",
    temporizador: null,
  };

  // Acceso ------------------------------------------------------------------------

  function iniciarAcceso() {
    $("repositorio").value = localStorage.getItem("plagio.repositorio") || "";
    const guardado = localStorage.getItem("plagio.token");
    $("token").value = guardado || sessionStorage.getItem("plagio.token") || "";
    $("recordar").checked = Boolean(guardado);

    $("repositorio").addEventListener("change", () => {
      localStorage.setItem("plagio.repositorio", $("repositorio").value.trim());
      olvidarResultados();
    });
    $("token").addEventListener("change", () => {
      guardarToken();
      olvidarResultados();
    });
    $("recordar").addEventListener("change", guardarToken);
    $("olvidar").addEventListener("click", () => {
      $("token").value = "";
      $("recordar").checked = false;
      guardarToken();
      olvidarResultados();
      mostrar("estado-acceso", "Token olvidado.", "");
    });
    $("comprobar").addEventListener("click", comprobarAcceso);
    if ($("token").value && $("repositorio").value) comprobarAcceso();
  }

  // Nada de una persona o de un repositorio debe quedar a la vista de otro.
  function olvidarResultados() {
    clearTimeout(estado.temporizador);
    estado.sesion += 1;
    estado.acceso = null;
    estado.ejecuciones = [];
    estado.reportes = new Map();
    cerrarReporte();
    vaciar("lista-ejecuciones", 5, "Comprueba el acceso para verlas.");
    vaciar("lista-reportes", 7, "Comprueba el acceso para verlos.");
    $("extraccion").replaceChildren(
      el("option", { value: "" }, "(comprueba el acceso para ver las extracciones)"));
    $("aviso-publico").hidden = true;
    $("guardar").checked = false;
    for (const id of ["estado-acceso", "estado-ejecuciones", "estado-comparacion"]) mostrar(id, "", "");
  }

  function guardarToken() {
    const token = $("token").value.trim();
    localStorage.removeItem("plagio.token");
    sessionStorage.removeItem("plagio.token");
    if (token) ($("recordar").checked ? localStorage : sessionStorage).setItem("plagio.token", token);
  }

  async function comprobarAcceso() {
    olvidarResultados();
    const sesion = estado.sesion;
    try {
      mostrar("estado-acceso", "Comprobando…", "");
      await asegurarAcceso();
      await actualizarEjecuciones();
    } catch (error) {
      if (sesion === estado.sesion) mostrar("estado-acceso", error.message, "mal");
    }
  }

  // Comprueba una vez que el repositorio es de quien tiene el token y que está
  // listo; devuelve su nombre.
  async function asegurarAcceso() {
    const repositorio = repositorioActual();
    if (estado.acceso) return repositorio;
    const sesion = estado.sesion;
    const datos = await api(`/repos/${repositorio}`);
    if (!datos.permissions?.push) {
      throw new Error("Ese repositorio no es tuyo: usa tu propia copia, en la que puedas escribir.");
    }
    const flujo = await api(
      `/repos/${repositorio}/contents/.github/workflows/${WORKFLOWS.comparar}`, { crudo: true });
    if (!/^ {6}guardar:/m.test(flujo)) {
      throw new Error("La copia del detector en ese repositorio es antigua: actualízala.");
    }
    await api(`/repos/${repositorio}/actions/workflows/${WORKFLOWS.extraer}`);
    comprobarSesion(sesion);
    estado.acceso = { rama: datos.default_branch, privado: datos.private };
    $("aviso-publico").hidden = datos.private;
    $("guardar").checked = datos.private;
    mostrar("estado-acceso",
      `Acceso correcto a ${datos.full_name} (${datos.private ? "privado" : "público"}).`, "bien");
    return repositorio;
  }

  function comprobarSesion(sesion) {
    if (sesion !== estado.sesion) throw new Error("Cambió el acceso: vuelve a intentarlo.");
  }

  function repositorioActual() {
    const repositorio = $("repositorio").value.trim();
    if (!NOMBRE_REPO.test(repositorio)) {
      throw new Error("Escribe tu repositorio como usuario/repositorio.");
    }
    if (!$("token").value.trim()) throw new Error("Falta el token de GitHub.");
    return repositorio;
  }

  // Con «crudo» devuelve el texto de un archivo en lugar de JSON.
  async function api(ruta, { crudo = false, ...opciones } = {}) {
    const cabeceras = {
      Accept: crudo ? "application/vnd.github.raw+json" : "application/vnd.github+json",
      Authorization: `Bearer ${$("token").value.trim()}`,
      "X-GitHub-Api-Version": "2022-11-28",
    };
    if (opciones.body) cabeceras["Content-Type"] = "application/json";
    let respuesta;
    try {
      respuesta = await fetch(API + ruta, { cache: "no-store", ...opciones, headers: cabeceras });
    } catch {
      throw new Error("No se pudo contactar con GitHub (¿sin conexión?).");
    }
    if (respuesta.ok) {
      const texto = await respuesta.text();
      if (crudo) return texto;
      return texto ? JSON.parse(texto) : null;
    }
    let detalle = "";
    try {
      detalle = (await respuesta.json()).message || "";
    } catch {
      // Sin cuerpo JSON.
    }
    const error = new Error(explicarError(respuesta.status, detalle));
    error.codigo = respuesta.status;
    throw error;
  }

  function explicarError(codigo, detalle) {
    if (codigo === 401) return "GitHub no acepta el token: puede estar mal copiado o caducado.";
    if (codigo === 403 && /rate limit/i.test(detalle)) {
      return "Se alcanzó el límite de peticiones de GitHub; espera unos minutos.";
    }
    if (codigo === 403) {
      return "El token no tiene permiso: necesita Actions (lectura y escritura) y Contents " +
        "(lectura) sobre tu repositorio.";
    }
    if (codigo === 404) {
      return "No se encuentra el repositorio o el workflow. Comprueba el nombre, que el token " +
        "incluya ese repositorio con Actions y Contents, y que los workflows estén en la rama " +
        "por defecto.";
    }
    return `GitHub respondió ${codigo}${detalle ? `: ${detalle}` : ""}.`;
  }

  // Paso 1: extraer -----------------------------------------------------------------

  function iniciarExtraccion() {
    $("repositorios").addEventListener("input", () => validarRepositorios(false));
    $("lanzar-extraccion").addEventListener("click", lanzarExtraccion);
  }

  function leerRepositorios() {
    const entregas = [];
    const errores = [];
    const vistos = new Set();
    $("repositorios").value.split(/\r\n|\r|\n|;/).forEach((cruda, k) => {
      const linea = cruda.split("#")[0].trim();
      if (!linea) return;
      const corte = linea.lastIndexOf(" ");
      let nombre = corte < 0 ? "" : linea.slice(0, corte).trim();
      const url = corte < 0 ? linea : linea.slice(corte + 1);
      const partes = URL_REPO.exec(url);
      if (!partes) {
        errores.push(`Línea ${k + 1}: no es la URL de un repositorio de GitHub (${url}).`);
        return;
      }
      if (!nombre) nombre = `${partes[1]}/${partes[2]}`;
      else if (!NOMBRE_ENTREGA.test(nombre)) {
        errores.push(`Línea ${k + 1}: nombre no válido (${nombre}).`);
        return;
      }
      if (vistos.has(nombre)) errores.push(`Nombre de entrega repetido: ${nombre}.`);
      vistos.add(nombre);
      entregas.push(`${nombre} https://github.com/${partes[1]}/${partes[2]}`);
    });
    return { entregas, errores };
  }

  function validarRepositorios(estricta) {
    const { entregas, errores } = leerRepositorios();
    if (errores.length) {
      mostrar("validacion-repositorios", errores.join(" "), "mal");
    } else if (entregas.length === 0) {
      mostrar("validacion-repositorios", estricta ? "Escribe al menos un repositorio." : "", estricta ? "mal" : "");
    } else {
      const aviso = entregas.length < 2 ? " Hacen falta al menos 2 para comparar." : "";
      mostrar("validacion-repositorios", `${entregas.length} entregas.${aviso}`, aviso ? "" : "bien");
    }
    return errores.length || entregas.length === 0 ? null : entregas;
  }

  async function lanzarExtraccion() {
    const entregas = validarRepositorios(true);
    const nombre = $("nombre-extraccion").value.trim();
    if (!entregas) return;
    if (!nombre) {
      mostrar("validacion-repositorios", "Ponle un nombre a la extracción.", "mal");
      return;
    }
    await lanzar("extraer", { nombre, repositorios: entregas.join("\n") }, "validacion-repositorios");
  }

  // Paso 2: comparar ----------------------------------------------------------------

  function iniciarComparacion() {
    const contenedor = $("presets");
    for (const [clave, titulo] of OPCIONES_PRESET) {
      const opcion = el("label", { className: "opcion" },
        el("input", { type: "radio", name: "preset", value: clave, checked: clave === estado.preset }),
        ` ${titulo}`);
      opcion.querySelector("input").addEventListener("change", () => elegirPreset(clave));
      contenedor.append(opcion);
    }
    rellenar($("orden-metrica"), METRICAS);
    $("orden-por").addEventListener("change", () => {
      estado.plan.orden.por = $("orden-por").value;
      if (estado.plan.orden.por === "ponderado" && !estado.plan.orden.pesos) {
        estado.plan.orden.pesos = { control: 1, "datos-wl": 0, "datos-ged": 1 };
      }
      dibujarPlan();
    });
    $("orden-metrica").addEventListener("change", () => {
      estado.plan.orden.metrica = $("orden-metrica").value;
      dibujarPlan();
    });
    $("tamano-minimo").addEventListener("input", () => {
      estado.plan.tamano_minimo = Number($("tamano-minimo").value);
      dibujarPlan();
    });
    $("nueva-etapa").addEventListener("click", () => {
      estado.plan.etapas.push({
        criterio: "control", metrica: "similitud", corte: { tipo: "absoluto", valor: 0.7 },
      });
      dibujarPlan();
    });
    $("lanzar-comparacion").addEventListener("click", lanzarComparacion);
    elegirPreset(estado.preset);
  }

  function elegirPreset(clave) {
    // «Personalizado» parte del último preset elegido.
    if (clave !== "personalizado") estado.plan = copia(PRESETS[clave]);
    estado.preset = clave;
    $("descripcion-preset").textContent = OPCIONES_PRESET.find((o) => o[0] === clave)[2];
    $("personalizado").hidden = clave !== "personalizado";
    dibujarPlan();
  }

  function dibujarPlan() {
    const plan = estado.plan;
    const lista = $("etapas");
    lista.replaceChildren(...plan.etapas.map((etapa, k) => filaEtapa(etapa, k)));

    const opcionesOrden = { ...CRITERIOS, ponderado: "media ponderada" };
    rellenar($("orden-por"), opcionesOrden, plan.orden.por);
    $("orden-metrica").value = plan.orden.metrica || "similitud";
    $("tamano-minimo").value = plan.tamano_minimo;

    const pesos = $("pesos");
    pesos.hidden = plan.orden.por !== "ponderado";
    if (!pesos.hidden) {
      pesos.replaceChildren(...Object.entries(CRITERIOS).map(([clave, titulo]) => {
        const entrada = el("input", { type: "number", min: "0", step: "0.1",
          value: String(plan.orden.pesos?.[clave] ?? 0) });
        entrada.addEventListener("input", () => {
          plan.orden.pesos[clave] = Number(entrada.value);
          mostrarPlan();
        });
        return el("label", {}, `Peso de ${titulo}`, entrada);
      }));
    }
    mostrarPlan();
  }

  function filaEtapa(etapa, k) {
    const criterio = el("select", { "aria-label": "Criterio" });
    rellenar(criterio, CRITERIOS, etapa.criterio);
    const metrica = el("select", { "aria-label": "Métrica" });
    rellenar(metrica, METRICAS, etapa.metrica);
    const corte = el("select", { "aria-label": "Corte" });
    rellenar(corte, CORTES, etapa.corte.tipo);
    const valor = el("input", { type: "number", "aria-label": "Valor del corte" });
    const unidad = el("span", { className: "unidad" });
    ajustarValor(etapa, valor, unidad);

    criterio.addEventListener("change", () => { etapa.criterio = criterio.value; mostrarPlan(); });
    metrica.addEventListener("change", () => { etapa.metrica = metrica.value; mostrarPlan(); });
    corte.addEventListener("change", () => {
      const porDefecto = { absoluto: 0.7, relativo: 2, mejores: 10 };
      etapa.corte = corte.value === "ninguno" ? { tipo: "ninguno" }
        : { tipo: corte.value, valor: porDefecto[corte.value] };
      ajustarValor(etapa, valor, unidad);
      mostrarPlan();
    });
    valor.addEventListener("input", () => {
      const numero = Number(valor.value);
      etapa.corte.valor = etapa.corte.tipo === "absoluto" ? numero / 100 : numero;
      mostrarPlan();
    });

    const botones = [
      ["↑", "Subir", k > 0, () => mover(k, -1)],
      ["↓", "Bajar", k < estado.plan.etapas.length - 1, () => mover(k, 1)],
      ["✕", "Quitar", true, () => { estado.plan.etapas.splice(k, 1); dibujarPlan(); }],
    ].map(([texto, titulo, activo, accion]) => {
      const boton = el("button", { type: "button", className: "icono", title: titulo,
        "aria-label": titulo, disabled: !activo }, texto);
      boton.addEventListener("click", accion);
      return boton;
    });
    return el("li", { className: "etapa" }, criterio, metrica, corte, valor, unidad, ...botones);
  }

  function ajustarValor(etapa, valor, unidad) {
    const tipo = etapa.corte.tipo;
    valor.hidden = tipo === "ninguno";
    const ajustes = {
      absoluto: ["0", "100", "1", "%", Math.round(etapa.corte.valor * 1000) / 10],
      relativo: ["0", "", "0.5", "σ", etapa.corte.valor],
      mejores: ["1", "", "1", "parejas", etapa.corte.valor],
    };
    if (tipo === "ninguno") {
      unidad.textContent = "";
      return;
    }
    const [min, max, paso, texto, actual] = ajustes[tipo];
    Object.assign(valor, { min, max, step: paso, value: String(actual) });
    unidad.textContent = texto;
  }

  function mover(k, paso) {
    const etapas = estado.plan.etapas;
    [etapas[k], etapas[k + paso]] = [etapas[k + paso], etapas[k]];
    dibujarPlan();
  }

  function mostrarPlan() {
    const personalizado = estado.preset === "personalizado";
    const plan = personalizado ? JSON.parse(planParaEnviar()) : estado.plan;
    $("plan-json").textContent = JSON.stringify(plan, null, 2);
    if (personalizado) {
      const { errores, avisos } = revisarPlan(estado.plan);
      mostrar("avisos-plan", [...errores, ...avisos].join(" "), errores.length ? "mal" : "");
    }
  }

  // Las mismas reglas que plagio.plan.parse_plan, para avisar antes de lanzar.
  function revisarPlan(plan) {
    const errores = [];
    const avisos = [];
    plan.etapas.forEach((etapa, k) => {
      const { tipo, valor } = etapa.corte;
      const donde = `Etapa ${k + 1}:`;
      if (tipo !== "ninguno" && !Number.isFinite(valor)) errores.push(`${donde} falta el valor del corte.`);
      else if (tipo === "absoluto" && (valor < 0 || valor > 1)) errores.push(`${donde} el corte absoluto va de 0 a 100 %.`);
      else if (tipo === "relativo" && valor < 0) errores.push(`${donde} K no puede ser negativo.`);
      else if (tipo === "mejores" && (valor < 1 || !Number.isInteger(valor))) errores.push(`${donde} N debe ser un entero desde 1.`);
      if (tipo === "relativo" && k > 0) {
        avisos.push(`${donde} un corte relativo tras otra etapa se calcula sobre pocas parejas y puede ser inalcanzable.`);
      }
    });
    if (plan.orden.por === "ponderado") {
      const pesos = Object.values(plan.orden.pesos || {});
      if (pesos.some((p) => !Number.isFinite(p) || p < 0)) errores.push("Los pesos no pueden ser negativos.");
      else if (!pesos.some((p) => p > 0)) errores.push("Al menos un peso debe ser mayor que 0.");
    }
    if (!Number.isInteger(plan.tamano_minimo) || plan.tamano_minimo < 1) {
      errores.push("El tamaño mínimo debe ser un entero desde 1.");
    }
    if (plan.etapas.length === 0) avisos.push("Sin etapas no se filtra ni se resalta nada.");
    return { errores, avisos };
  }

  function planParaEnviar() {
    if (estado.preset !== "personalizado") return estado.preset;
    const plan = copia(estado.plan);
    if (plan.orden.por === "ponderado") {
      plan.orden.pesos = Object.fromEntries(Object.entries(plan.orden.pesos).filter(([, p]) => p > 0));
    } else {
      delete plan.orden.pesos;
    }
    return JSON.stringify(plan);
  }

  async function lanzarComparacion() {
    const extraccion = $("extraccion").value;
    const nombre = $("nombre-reporte").value.trim()
      || $("extraccion").selectedOptions[0]?.dataset.nombre || "";
    if (!extraccion) {
      mostrar("estado-comparacion", "Elige una extracción terminada.", "mal");
      return;
    }
    if (estado.preset === "personalizado" && revisarPlan(estado.plan).errores.length) {
      mostrar("estado-comparacion", "Corrige el plan antes de lanzar la comparación.", "mal");
      return;
    }
    await lanzar("comparar", {
      extraccion,
      criterios: planParaEnviar(),
      nombre: nombre || "reporte",
      guardar: $("guardar").checked ? "true" : "false",
    }, "estado-comparacion");
  }

  // Lanzar y seguir los workflows ---------------------------------------------------

  function iniciarEjecuciones() {
    $("actualizar").addEventListener("click", () => actualizarEjecuciones());
  }

  async function lanzar(paso, entradas, salida) {
    let sesion = estado.sesion;
    try {
      if (!estado.acceso) {
        // La casilla «Guardar» depende de si el repositorio es público.
        await asegurarAcceso();
        await actualizarEjecuciones();
        mostrar(salida, "Acceso comprobado: revisa las opciones y vuelve a lanzar.", "");
        return;
      }
      const repositorio = await asegurarAcceso();
      sesion = estado.sesion;
      // La API no devuelve el run: se busca por la solicitud que va en su nombre.
      const solicitud = crypto.randomUUID().slice(0, 8);
      await api(`/repos/${repositorio}/actions/workflows/${WORKFLOWS[paso]}/dispatches`, {
        method: "POST",
        body: JSON.stringify({ ref: estado.acceso.rama, inputs: { ...entradas, solicitud } }),
      });
      mostrar(salida, "Lanzado; esperando a que GitHub cree el run…", "bien");
      for (let intento = 0; intento < 12; intento++) {
        await esperar(5000);
        if (sesion !== estado.sesion) return;
        await actualizarEjecuciones();
        const run = estado.ejecuciones.find((r) => r.display_title.endsWith(`[${solicitud}]`));
        if (run) {
          mostrar(salida, `Run ${run.run_number} de «${run.name}» en marcha.`, "bien");
          return;
        }
      }
      mostrar(salida, "GitHub aún no muestra el run; pulsa «Actualizar» en un momento.", "");
    } catch (error) {
      if (sesion === estado.sesion) mostrar(salida, error.message, "mal");
    }
  }

  async function actualizarEjecuciones() {
    clearTimeout(estado.temporizador);
    const sesion = estado.sesion;
    try {
      const repositorio = await asegurarAcceso();
      const [extracciones, comparaciones] = await Promise.all(
        Object.values(WORKFLOWS).map((archivo) =>
          api(`/repos/${repositorio}/actions/workflows/${archivo}/runs?per_page=30`)),
      );
      // Después de los runs: un run terminado ya ha guardado su reporte.
      const reportes = await leerIndice(repositorio);
      if (sesion !== estado.sesion) return;
      dibujarReportes(reportes);
      estado.ejecuciones = [...extracciones.workflow_runs, ...comparaciones.workflow_runs]
        .sort((a, b) => b.created_at.localeCompare(a.created_at));
      dibujarEjecuciones();
      dibujarExtracciones(extracciones.workflow_runs);
      mostrar("estado-ejecuciones", `Actualizado a las ${new Date().toLocaleTimeString()}.`, "");
      if (estado.ejecuciones.some((r) => r.status !== "completed")) {
        estado.temporizador = setTimeout(actualizarEjecuciones, 15000);
      }
    } catch (error) {
      if (sesion === estado.sesion) mostrar("estado-ejecuciones", error.message, "mal");
    }
  }

  function dibujarEjecuciones() {
    const filas = estado.ejecuciones.slice(0, 30).map((run) => {
      const paso = run.path.endsWith(WORKFLOWS.extraer) ? "Extraer" : "Comparar";
      const enlaces = [el("a", { href: run.html_url, target: "_blank", rel: "noopener noreferrer" }, "run")];
      const reporte = estado.reportes.get(String(run.id));
      if (paso === "Comparar" && reporte) {
        enlaces.push(" · ", botonReporte(reporte, "reporte"));
      }
      return el("tr", {},
        el("td", {}, paso),
        el("td", {}, nombreDeRun(run)),
        el("td", {}, el("span", { className: `insignia ${claseEstado(run)}` }, textoEstado(run))),
        el("td", {}, fecha(run.created_at)),
        el("td", {}, ...enlaces));
    });
    $("lista-ejecuciones").replaceChildren(...(filas.length ? filas
      : [el("tr", {}, el("td", { colSpan: 5, className: "vacio" }, "Todavía no hay ejecuciones."))]));
  }

  function dibujarExtracciones(runs) {
    const select = $("extraccion");
    const anterior = select.value;
    const listas = runs.filter((run) => run.conclusion === "success");
    select.replaceChildren(el("option", { value: "" },
      listas.length ? "Elige una extracción" : "No hay extracciones terminadas"));
    for (const run of listas) {
      const nombre = nombreDeRun(run);
      const opcion = el("option", { value: String(run.id) }, `${nombre} · ${fecha(run.created_at)}`);
      opcion.dataset.nombre = nombre;
      select.append(opcion);
    }
    select.value = anterior;
  }

  function nombreDeRun(run) {
    // run-name: «Extraer <nombre> [<solicitud>]».
    return run.display_title.replace(/^(Extraer|Comparar) /, "").replace(/ \[[^\]]*\]$/, "");
  }

  function textoEstado(run) {
    if (run.status !== "completed") {
      return { queued: "en cola", in_progress: "en marcha", waiting: "esperando" }[run.status] || run.status;
    }
    return { success: "terminado", failure: "falló", cancelled: "cancelado", timed_out: "agotó el tiempo" }[run.conclusion]
      || run.conclusion;
  }

  function claseEstado(run) {
    if (run.status !== "completed") return "marcha";
    return run.conclusion === "success" ? "bien" : "mal";
  }

  // Reportes guardados en el repositorio de cada persona -----------------------------

  function iniciarReportes() {
    $("cerrar-reporte").addEventListener("click", cerrarReporte);
    $("descargar-reporte").addEventListener("click", descargarReporte);
  }

  async function leerIndice(repositorio) {
    let texto;
    try {
      texto = await api(rutaResultado(repositorio, "indice.json"), { crudo: true });
    } catch (error) {
      if (error.codigo === 404) return []; // Todavía no se ha guardado ninguno.
      throw error;
    }
    const entradas = JSON.parse(texto).reportes;
    return Array.isArray(entradas) ? entradas.filter((e) => ID_REPORTE.test(e?.id)) : [];
  }

  function rutaResultado(repositorio, archivo) {
    return `/repos/${repositorio}/contents/reportes/${archivo}?ref=${RAMA_RESULTADOS}`;
  }

  function dibujarReportes(entradas) {
    estado.reportes = new Map(entradas.map((e) => [e.id, e]));
    if (!entradas.length) {
      vaciar("lista-reportes", 7, "Aún no hay reportes guardados en tu repositorio.");
      return;
    }
    $("lista-reportes").replaceChildren(...entradas.map((e) => el("tr", {},
      el("td", {}, e.nombre || `Reporte ${e.id}`),
      el("td", {}, e.publicado ? fecha(e.publicado) : "—"),
      el("td", { className: "numero" }, String(e.entregas ?? "—")),
      el("td", { className: "numero" }, String(e.parejas ?? "—")),
      el("td", { className: "numero" }, String(e.resaltadas ?? "—")),
      el("td", {}, resumenCriterios(e.criterios)),
      el("td", {}, botonReporte(e, "ver")))));
  }

  function botonReporte(entrada, texto) {
    const boton = el("button", { type: "button", className: "enlace" }, texto);
    boton.addEventListener("click", () => abrirReporte(entrada));
    return boton;
  }

  async function abrirReporte(entrada) {
    cerrarReporte();
    const sesion = estado.sesion;
    const nombre = entrada.nombre || `Reporte ${entrada.id}`;
    try {
      mostrar("estado-reporte", "Abriendo…", "");
      const repositorio = await asegurarAcceso();
      const html = await api(rutaResultado(repositorio, `${entrada.id}/index.html`), { crudo: true });
      if (sesion !== estado.sesion) return;
      estado.abierto = { nombre, html };
      $("titulo-reporte").textContent = nombre;
      // Sin allow-same-origin: el reporte no puede leer el token ni la página.
      const marco = el("iframe", { title: nombre });
      marco.setAttribute("sandbox", "allow-scripts allow-popups allow-popups-to-escape-sandbox");
      marco.src = "visor.html";
      const entregar = (evento) => {
        if (evento.source !== marco.contentWindow || evento.data !== "visor-listo") return;
        removeEventListener("message", entregar);
        marco.contentWindow.postMessage(html, "*");
      };
      addEventListener("message", entregar);
      $("marco-reporte").replaceChildren(marco);
      $("reporte").hidden = false;
      mostrar("estado-reporte", "", "");
      $("reporte").scrollIntoView();
    } catch (error) {
      if (sesion === estado.sesion) mostrar("estado-reporte", error.message, "mal");
    }
  }

  function cerrarReporte() {
    estado.abierto = null;
    $("reporte").hidden = true;
    $("marco-reporte").replaceChildren();
    mostrar("estado-reporte", "", "");
  }

  function descargarReporte() {
    if (!estado.abierto) return;
    const url = URL.createObjectURL(new Blob([estado.abierto.html], { type: "text/html" }));
    const archivo = estado.abierto.nombre.replace(/[^\p{L}\p{N}._-]+/gu, "-");
    el("a", { href: url, download: `${archivo}.html` }).click();
    setTimeout(() => URL.revokeObjectURL(url), 10000);
  }

  function resumenCriterios(plan) {
    if (!plan || !Array.isArray(plan.etapas)) return "—";
    const etapas = plan.etapas.map((e) => CRITERIOS[e.criterio] || e.criterio).join(" → ");
    return etapas || "sin etapas";
  }

  // Utilidades ----------------------------------------------------------------------

  function el(etiqueta, propiedades, ...hijos) {
    const nodo = document.createElement(etiqueta);
    for (const [clave, valor] of Object.entries(propiedades)) {
      if (clave.startsWith("aria-")) nodo.setAttribute(clave, valor);
      else nodo[clave] = valor;
    }
    nodo.append(...hijos);
    return nodo;
  }

  function rellenar(select, opciones, elegida) {
    select.replaceChildren(...Object.entries(opciones).map(([valor, texto]) =>
      el("option", { value: valor }, texto)));
    if (elegida !== undefined) select.value = elegida;
  }

  function vaciar(id, columnas, texto) {
    $(id).replaceChildren(
      el("tr", {}, el("td", { colSpan: columnas, className: "vacio" }, texto)));
  }

  function mostrar(id, texto, clase) {
    const nodo = $(id);
    nodo.textContent = texto;
    nodo.className = `estado ${clase || ""}`.trim();
  }

  function fecha(iso) {
    const momento = new Date(iso);
    return Number.isNaN(momento.getTime()) ? "—"
      : momento.toLocaleString("es", { dateStyle: "short", timeStyle: "short" });
  }

  function copia(valor) {
    return JSON.parse(JSON.stringify(valor));
  }

  function esperar(ms) {
    return new Promise((resolver) => setTimeout(resolver, ms));
  }

  iniciarExtraccion();
  iniciarComparacion();
  iniciarEjecuciones();
  iniciarReportes();
  iniciarAcceso();
})();
