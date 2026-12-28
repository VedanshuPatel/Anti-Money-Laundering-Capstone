
function list(items) {
  return items.length ? items.join(", ") : "None";
}

function citation(item) {
  return el("li", {}, el("p", {}, item.claim), el("blockquote", {}, item.quote), el("small", {}, item.source_id));
}

function drawSubmission(entry) {
  return [
    el("h2", {}, entry.alert_id),
    facts([
      ["Decision", sentence(entry.disposition)], ["Reasons", sentence(list(entry.reasons.map(words)))],
      ["Screening result", sentence(words(entry.screening_result))],
      ["Adverse media", sentence(words(entry.adverse_media))],
      ["Policies", list(entry.policy_ids)], ["Flow path", entry.flow_path.join(" \u2192 ")],
      ["Beneficial owners", list(entry.beneficial_owners)],
    ]),
    el("p", {}, linkTo("trace.html", entry.alert_id, "See how the agent got here")),
    el("h3", {}, "Case note"),
    ...entry.narrative.split("\n").filter((line) => line.trim()).map((line) => el("p", { class: "text" }, line)),
    el("h3", {}, "Follow-ups"),
    entry.follow_ups.length
      ? el("ul", {}, ...entry.follow_ups.map((item) => el("li", {}, `${words(item.reason)}: ${item.question}`)))
      : el("p", {}, "None"),
    el("h3", {}, `Citations (${entry.citations.length})`),
    el("ol", { class: "text" }, ...entry.citations.map(citation)),
    el("h3", {}, "As submitted"),
    el("details", {}, el("summary", { class: "plain" }, "Show the JSON"),
      el("pre", { tabindex: "0" }, JSON.stringify(entry, null, 2))),
  ];
}

startPage({
  idOf: (entry) => entry.alert_id,
  describe: (entry) => [entry.disposition, ...entry.reasons.map(words)].join(", "),
  searchText: (entry) => [entry.alert_id, ...entry.reasons, ...entry.reasons.map(words)].join(" "),
  filters: {
    "All entries": () => true,
    "Escalate": (entry) => entry.disposition === "escalate",
    "Close": (entry) => entry.disposition === "close",
  },
  draw: drawSubmission,
});

if (DATA.missing.length) {
  LIST.after(el("details", {},
    el("summary", { class: "plain" }, `${DATA.missing.length} alerts with no entry`),
    el("ul", {}, ...DATA.missing.map((id) => el("li", {}, linkTo("trace.html", id, id))))));
}
