
const STEPS = {
  alert: "Open the alert", editions: "Policy editions", flow: "Flow", ownership: "Ownership", documents: "Documents",
  screening: "Screening and news", funnel_activity: "Funnel comparison", decision: "Decision",
  policy_review: "Policy review", second_reads: "Second reads", draft: "Case note and review", post: "Post",
};

/** The value with each long text put back from the page's list. */
function unpack(value) {
  if (Array.isArray(value)) return value.map(unpack);
  if (value === null || typeof value !== "object") return value;
  if (Object.keys(value).length === 1 && Number.isInteger(value.$text)) return DATA.texts[value.$text];
  return Object.fromEntries(Object.entries(value).map(([key, item]) => [key, unpack(item)]));
}

function seconds(milliseconds) {
  return milliseconds < 1000 ? `${milliseconds} ms` : `${(milliseconds / 1000).toFixed(1)} s`;
}

/** The text, with each placeholder marked. */
function withPlaceholders(text) {
  return text.split(/(\[\[[^[\]]*\]\])/).map((part, place) => (place % 2 ? el("mark", {}, part) : part));
}

function laidOut(text) {
  try {
    const value = JSON.parse(text);
    if (value !== null && typeof value === "object") return [JSON.stringify(value, null, 2), true];
  } catch { /* It is plain text. */ }
  return [text, false];
}

function sentPart(entry) {
  const title = el("h4", {}, "Sent to the AI model");
  if (!entry.sent) {
    return [title, el("p", { class: "quiet" },
      "Not recorded. Either the call was refused before it was sent, or the trace is from before contract 1.11.0.")];
  }
  const about = "The text after masking. Placeholders are highlighted. The instructions are in the prompt file.";
  const blocks = entry.sent.flatMap((block) => {
    const [text, changed] = laidOut(unpack(block.content.text));
    const note = `${block.label}, from ${unpack(block.content.source_id)}`
      + (changed ? ". Laid out for reading: the trace file has the exact text." : "");
    return [el("p", {}, el("small", {}, note)), el("pre", { tabindex: "0" }, ...withPlaceholders(text))];
  });
  const failed = entry.error ? " The call failed, so this may not have left." : "";
  return [title, el("p", { class: "quiet" }, about + failed), ...blocks];
}

function detail(entry) {
  const parts = [];
  if (entry.error) parts.push(el("p", { class: "bad" }, `Failed: ${entry.error}`));
  if (entry.type === "model") {
    const usage = entry.usage ? `${entry.usage.input_tokens} in, ${entry.usage.output_tokens} out` : null;
    parts.push(facts([
      ["Model", entry.model], ["Platform", entry.provider && entry.provider + (entry.fallback ? " (fallback)" : "")],
      ["Prompt", `${entry.prompt_id} ${entry.prompt_version ?? ""}`], ["Tokens", usage],
      ["Cost", entry.cost_usd ? `USD ${entry.cost_usd}` : null], ["Sources", entry.input_source],
    ]));
    parts.push(...sentPart(entry));
  }
  if (entry.output !== undefined) {
    const titles = { model: "Answer, with the real names put back", saved: "Findings saved to the journal" };
    parts.push(el("h4", {}, titles[entry.type] ?? "Result"),
      el("pre", { tabindex: "0" }, JSON.stringify(unpack(entry.output), null, 2)));
  }
  return parts;
}

function title(entry) {
  if (entry.type === "model") return `AI model: ${entry.prompt_id}`;
  if (entry.type === "saved") return "Step finished, findings saved";
  if (entry.type === "review") return `Review of the ${entry.input_source}`;
  return entry.input_source;
}

function outcome(entry) {
  if (entry.error) return el("span", { class: "bad" }, entry.error);
  if (entry.type === "review") {
    return entry.output.passed ? el("span", { class: "good" }, "Passed") : el("span", { class: "bad" }, "Refused");
  }
  const retries = entry.retries ? `, ${entry.retries} ${entry.retries === 1 ? "retry" : "retries"}` : "";
  return el("span", { class: "time" }, seconds(entry.duration_ms) + retries);
}

function row(entry, start) {
  const after = `+${((Date.parse(entry.started_at) - start) / 1000).toFixed(2)} s`;
  const node = el("details", {}, el("summary", {},
    el("span", { class: "time" }, after), el("span", {}, entry.agent), el("span", {}, title(entry)), outcome(entry)));
  // Filled when first opened, so an alert with many calls still opens at once.
  node.addEventListener("toggle", () => {
    if (node.open && node.childElementCount === 1) node.append(el("div", { class: "body" }, ...detail(entry)));
  });
  return node;
}

function drawTrace(alert) {
  const count = (type) => String(alert.entries.filter((entry) => entry.type === type).length);
  const times = alert.entries.map((entry) => Date.parse(entry.started_at));
  const start = Math.min(...times);
  const took = alert.started && alert.finished ? seconds(Date.parse(alert.finished) - Date.parse(alert.started)) : null;
  const steps = new Map();
  for (const entry of alert.entries) steps.set(entry.step, [...(steps.get(entry.step) ?? []), entry]);
  return [
    el("h2", {}, alert.id),
    facts([
      ["Decision", sentence(alert.disposition ?? "none")], ["Reasons", sentence(alert.reasons.map(words).join(", "))],
      ["State", sentence(alert.state) + (alert.why ? `: ${words(alert.why)}` : "")], ["Time", took],
      ["Bank calls", count("bank")], ["AI calls", count("model")], ["AI cost", `USD ${Number(alert.cost).toFixed(4)}`],
    ]),
    ...alert.exceptions.map((item) => el("p", { class: "bad" }, `${words(item.kind)}: ${item.detail}`)),
    alert.disposition ? el("p", {}, linkTo("submissions.html", alert.id, "See the submission for this alert")) : null,
    alert.entries.length ? null : el("p", {}, "No work has been traced for this alert yet."),
    ...[...steps].map(([step, entries]) => el("section", {},
      el("h3", {}, STEPS[step] ?? words(step)), ...entries.map((entry) => row(entry, start)))),
  ].filter((node) => node !== null);
}

startPage({
  idOf: (alert) => alert.id,
  describe: (alert) => [alert.disposition ?? "no decision", alert.state, ...alert.reasons.map(words)].join(", "),
  searchText: (alert) => [alert.id, ...alert.reasons, ...alert.reasons.map(words)].join(" "),
  filters: {
    "All alerts": () => true,
    "Escalate": (alert) => alert.disposition === "escalate",
    "Close": (alert) => alert.disposition === "close",
    "Held or stopped": (alert) => alert.state === "held" || alert.state === "stopped",
    "Not finished yet": (alert) => alert.state === "waiting" || alert.state === "in progress",
  },
  draw: drawTrace,
});
