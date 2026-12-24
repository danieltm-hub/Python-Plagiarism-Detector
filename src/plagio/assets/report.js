"use strict";

// Report behaviour: sortable tables and the side-by-side view of a pair,
// built on demand from the JSON embedded in #datos. All text goes through
// textContent, so code and names from the submissions are never parsed as HTML.
(() => {
  const data = JSON.parse(document.getElementById("datos").textContent);
  const main = document.getElementById("principal");
  const detail = document.getElementById("detalle");
  const collator = new Intl.Collator("es", { numeric: true, sensitivity: "base" });
  let rankingScroll = 0;

  // Sorting --------------------------------------------------------------

  for (const table of document.querySelectorAll("table.ordenable")) {
    Array.from(table.tHead.rows[0].cells).forEach((th, column) => {
      th.tabIndex = 0;
      const sort = () => sortTable(table, column, th);
      th.addEventListener("click", sort);
      th.addEventListener("keydown", (event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          sort();
        }
      });
    });
  }

  function sortTable(table, column, th) {
    const numeric = th.dataset.type === "num";
    const current = th.getAttribute("aria-sort");
    // A new column starts with the highest numbers or with A; a second click flips it.
    const descending = current ? current === "ascending" : numeric;
    for (const other of table.tHead.rows[0].cells) other.removeAttribute("aria-sort");
    th.setAttribute("aria-sort", descending ? "descending" : "ascending");

    const key = (row) => {
      const cell = row.cells[column];
      return numeric ? Number(cell.dataset.value) : cell.textContent;
    };
    const body = table.tBodies[0];
    const rows = Array.from(body.rows);
    rows.sort((first, second) => {
      const a = key(first);
      const b = key(second);
      const order = numeric ? a - b : collator.compare(a, b);
      return descending ? -order : order;
    });
    body.append(...rows);
  }

  // Opening a pair ---------------------------------------------------------

  const pairsTable = document.getElementById("tabla-parejas");
  if (pairsTable) {
    pairsTable.tBodies[0].addEventListener("click", (event) => {
      if (event.target.closest("a")) return;
      const row = event.target.closest("tr[data-pair]");
      if (row) location.hash = `pareja-${row.dataset.pair}`;
    });
  }

  function route() {
    const match = /^#pareja-(\d+)$/.exec(location.hash);
    const pair = match ? data.pairs[Number(match[1])] : undefined;
    if (pair) {
      if (detail.hidden) rankingScroll = window.scrollY;
      renderPair(pair);
      main.hidden = true;
      detail.hidden = false;
      window.scrollTo(0, 0);
    } else if (!detail.hidden) {
      detail.hidden = true;
      main.hidden = false;
      detail.replaceChildren();
      window.scrollTo(0, rankingScroll);
    }
  }

  window.addEventListener("hashchange", route);
  route();

  // Detail view -------------------------------------------------------------

  function renderPair(pair) {
    const a = data.submissions[pair.a];
    const b = data.submissions[pair.b];
    const available = data.criteria.filter((c) => c.key in pair.comparisons);
    const content = [
      el("a", { href: "#" }, "← Volver al ranking"),
      el("h2", {}, `${a.name}  ↔  ${b.name}`),
    ];
    if (pair.score !== null) {
      content.push(el("p", { className: "meta" }, `Puntuación ${percent(pair.score)}`));
    }
    const body = el("div", {});
    if (available.length === 0) {
      body.append(el("p", {}, "Esta pareja no llegó a compararse con ningún criterio."));
    } else {
      const initial = available.find((c) => c.key === data.ranking) ?? available[0];
      const tabs = el("div", { className: "pestanas", role: "tablist" });
      for (const criterion of available) {
        const tab = el("button", { type: "button", role: "tab" }, criterion.title);
        tab.addEventListener("click", () => select(criterion, tab));
        tabs.append(tab);
        if (criterion === initial) select(criterion, tab);
      }
      content.push(tabs);
      function select(criterion, tab) {
        for (const other of tabs.children) other.setAttribute("aria-selected", "false");
        tab.setAttribute("aria-selected", "true");
        body.replaceChildren(...criterionView(pair, criterion, a, b));
      }
    }
    content.push(body);
    detail.replaceChildren(...content);
  }

  function criterionView(pair, criterion, a, b) {
    const comparison = pair.comparisons[criterion.key];
    const view = [
      el(
        "p",
        { className: "meta" },
        `Similitud ${percent(comparison.similarity)} · cobertura de ${a.name}: ` +
          `${percent(comparison.coverageA)} · cobertura de ${b.name}: ` +
          `${percent(comparison.coverageB)}`,
      ),
    ];
    if (comparison.matches.length === 0) {
      view.push(el("p", {}, "No hay unidades emparejadas."));
    }
    for (const [unitA, unitB, similarity] of comparison.matches) {
      view.push(matchView(a, a.units[unitA], b, b.units[unitB], similarity));
    }
    view.push(
      ...unmatchedView(a, b, criterion, new Set(comparison.matches.map((m) => m[0]))),
      ...unmatchedView(b, a, criterion, new Set(comparison.matches.map((m) => m[1]))),
    );
    return view;
  }

  function matchView(a, unitA, b, unitB, similarity) {
    const badge = el("span", { className: "marca" }, percent(similarity));
    badge.style.setProperty("--s", similarity);
    return el(
      "article",
      { className: "emparejamiento" },
      el("h3", {}, badge, ` ${unitA.name}  ↔  ${unitB.name}`),
      el("div", { className: "lado-a-lado" }, unitView(a, unitA), unitView(b, unitB)),
    );
  }

  function unitView(submission, unit) {
    const file = submission.files[unit.file];
    const first = unit.ranges.length ? unit.ranges[0][0] : 0;
    const last = unit.ranges.length ? unit.ranges[unit.ranges.length - 1][1] : 0;
    const where = first === last ? `línea ${first}` : `líneas ${first}–${last}`;
    // A single-file submission is named after its file: no need to repeat it.
    const place = [submission.name, file.path === submission.name ? null : file.path, where];
    return el(
      "div",
      { className: "unidad" },
      el(
        "div",
        { className: "cabecera" },
        el("strong", {}, unit.name),
        el("span", { className: "ubicacion" }, ` · ${place.filter(Boolean).join(" · ")}`),
      ),
      codeView(file, unit.ranges),
    );
  }

  function codeView(file, ranges) {
    const pre = el("pre", { className: "codigo" });
    ranges.forEach(([start, end], k) => {
      if (k > 0) pre.append(el("span", { className: "salto" }, "⋯"));
      for (let number = start; number <= end; number++) {
        pre.append(
          el(
            "span",
            { className: "linea" },
            el("span", { className: "num" }, String(number)),
            file.lines[number - 1] ?? "",
          ),
        );
      }
    });
    return pre;
  }

  function unmatchedView(submission, other, criterion, matched) {
    // Only the units large enough for this criterion took part.
    const eligible = submission.eligible[criterion.key] ?? [];
    const left = eligible.filter((k) => !matched.has(k)).map((k) => submission.units[k]);
    if (left.length === 0) return [];
    const items = left.map((unit) =>
      el(
        "li",
        {},
        `${unit.name} (${submission.files[unit.file].path}, ` +
          `${unit.sizes[criterion.key]} ${criterion.unit})`,
      ),
    );
    return [
      el(
        "div",
        { className: "sin-pareja" },
        el("h3", {}, `Unidades de ${submission.name} sin pareja en ${other.name}`),
        el("ul", {}, ...items),
      ),
    ];
  }

  // Helpers -------------------------------------------------------------------

  function el(tag, properties, ...children) {
    const element = Object.assign(document.createElement(tag), properties);
    element.append(...children);
    return element;
  }

  function percent(value) {
    return `${Math.round(value * 100)} %`;
  }
})();
