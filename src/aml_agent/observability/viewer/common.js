
"use strict";
// Shared by trace.html and submissions.html. Case text is only ever added as a text node, never as HTML.
const DATA = JSON.parse(document.getElementById("data").textContent);
const LIST = document.getElementById("alerts");
const MAIN = document.getElementById("alert");
const FIND = document.getElementById("find");
const SHOW = document.getElementById("show");

/** A new element. `attributes` sets each name it holds, and each child is an element or plain text. */
function el(tag, attributes = {}, ...children) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
  node.append(...children.filter((child) => child !== null && child !== undefined));
  return node;
}

function facts(pairs) {
  const shown = pairs.filter(([, value]) => value !== null && value !== undefined && value !== "");
  return el("dl", { class: "facts" }, ...shown.map(([name, value]) =>
    el("div", {}, el("dt", {}, name), el("dd", {}, value))));
}

function linkTo(page, id, text) {
  return el("a", { href: page + "#" + encodeURIComponent(id) }, text);
}

function words(code) {
  return code.replaceAll("_", " ");
}

function sentence(text) {
  return text.charAt(0).toUpperCase() + text.slice(1);
}

function selected() {
  try {
    return decodeURIComponent(location.hash.slice(1));
  } catch {
    return "";
  }
}

/** Keep the list and the chosen alert in step with the search, the filter and the address. */
function startPage({ idOf, describe, searchText, filters, draw }) {
  for (const name of Object.keys(filters)) SHOW.append(el("option", {}, name));

  function drawList() {
    const wanted = FIND.value.trim().toLowerCase();
    const rows = DATA.alerts.filter((alert) =>
      filters[SHOW.value](alert) && searchText(alert).toLowerCase().includes(wanted));
    LIST.replaceChildren(...rows.map((alert) => {
      const link = linkTo("", idOf(alert), idOf(alert));
      link.append(el("small", {}, sentence(describe(alert))));
      if (idOf(alert) === current()) link.setAttribute("aria-current", "true");
      return el("li", {}, link);
    }));
    document.getElementById("count").textContent = `${rows.length} of ${DATA.alerts.length} alerts`;
  }

  function current() {
    return selected() || (DATA.alerts.length ? idOf(DATA.alerts[0]) : "");
  }

  function drawAlert() {
    const id = current();
    const alert = DATA.alerts.find((item) => idOf(item) === id);
    if (alert) MAIN.replaceChildren(...draw(alert));
    else MAIN.replaceChildren(el("p", {}, id ? `This page has nothing for ${id}.` : "No alert yet."));
  }

  FIND.addEventListener("input", drawList);
  SHOW.addEventListener("change", drawList);
  addEventListener("hashchange", () => {
    drawList();
    drawAlert();
    MAIN.focus({ preventScroll: true });
    if (MAIN.getBoundingClientRect().top < 0) MAIN.scrollIntoView();
  });
  drawList();
  drawAlert();
  // Moves only the list. `scrollIntoView` would move the page too and hide its title.
  LIST.scrollTop = (LIST.querySelector("[aria-current]")?.offsetTop ?? 0) - LIST.clientHeight / 2;
}
