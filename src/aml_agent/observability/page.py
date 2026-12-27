"""The operations page: one HTML file with no script and nothing to load (plan §9.3).

Alert IDs and details come from the service, so every value is escaped. A state is always a word beside its mark, never
a colour alone.
"""

import datetime as dt
from collections.abc import Iterable, Sequence
from html import escape
from urllib.parse import quote

from aml_agent.observability.signals import RUNBOOKS, Report, Signal

RELOAD_SECONDS = 30
"""How often an open page loads itself again."""

_STYLE = """
:root { color-scheme: light dark; --page: #ffffff; --ink: #191919; --quiet: #666666; --line: #dedede;
  --bad: #dc3c3d; --good: #0aac23; }
@media (prefers-color-scheme: dark) { :root { --page: #191919; --ink: #efefef; --quiet: #9c9c9c; --line: #3a3a3a; } }
body { margin: 0 auto; padding: 24px 16px 48px; max-width: 1100px; background: var(--page); color: var(--ink);
  font: 14px/1.45 system-ui, sans-serif; }
h1 { font-size: 20px; margin: 0; }
h2 { font-size: 16px; margin: 32px 0 8px; }
p { margin: 4px 0; color: var(--quiet); }
a { color: inherit; }
.figures { display: flex; flex-wrap: wrap; gap: 8px 40px; margin: 20px 0 0; }
.figures dt { color: var(--quiet); }
.figures dd { margin: 0; font-size: 22px; font-weight: 600; }
.wide { overflow-x: auto; }
table { border-collapse: collapse; width: 100%; font-variant-numeric: tabular-nums; }
th, td { text-align: left; vertical-align: top; padding: 6px 16px 6px 0; border-bottom: 1px solid var(--line); }
th { color: var(--quiet); font-weight: 500; white-space: nowrap; }
.act, .ok, .id, time { white-space: nowrap; }
.act { font-weight: 600; }
.act::before { content: "\\25B2\\00A0"; color: var(--bad); }
.ok::before { content: "\\25CF\\00A0"; color: var(--good); }
small { display: block; color: var(--quiet); font-size: 12px; overflow-wrap: anywhere; }
"""


def render(report: Report, run_name: str) -> str:
    past = sum(signal.past for signal in report.signals)
    name = escape(run_name)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="refresh" content="{RELOAD_SECONDS}">
<title>Operations: {name}</title>
<style>{_STYLE}</style>
</head>
<body>
<h1>Operations: {name}</h1>
<p>Written {_time(report.at)}. All times are UTC. The runbooks are in docs/runbooks.md.</p>
<p>For one alert, open the <a href="trace.html">trace</a> or the <a href="submissions.html">submissions</a>.</p>
<dl class="figures">
{_figure("Alerts finished", f"{report.finished} of {report.seen}")}
{_figure("Alerts stopped", str(report.stopped))}
{_figure("Signals to act on", str(past))}
{_figure("Model cost of the run", f"USD {report.cost_usd:.2f}")}
</dl>
{_replayed(report.replayed_calls)}
{_operator(report)}
{_signals(report.signals)}
{_breakers(report)}
{_in_progress(report)}
{_reasons(report)}
{_rejections(report)}
{_agents(report)}
</body>
</html>
"""


# ---------- the parts of the page ----------
def _operator(report: Report) -> str:
    rows = [
        (
            _alert(row.alert_id),
            _text(row.reason, row.detail),
            _time(row.at),
            _text(row.last_step or "None"),
            "Yes" if row.has_entry else "No",
            "<br>".join(_runbook(number) for number in row.runbooks),
        )
        for row in report.needs_operator
    ]
    header = ("Alert", "Reason", "When", "Last finished step", "In submissions.json", "What to do")
    note = "The figures below are about finished alerts. A stopped alert is not in them."
    return _table("Needs an operator", header, rows, empty="No alert needs an operator.", note=note)


def _signals(signals: Iterable[Signal]) -> str:
    rows = [
        (
            _text(signal.label),
            _text(signal.shown, signal.about),
            _text(signal.watch or "None"),
            _state(signal),
            _runbook(signal.runbook) if signal.past and signal.runbook else "",
        )
        for signal in signals
    ]
    return _table("Signals", ("Signal", "Now", "Watch level", "State", "What to do"), rows)


def _state(signal: Signal) -> str:
    if signal.past:
        return '<span class="act">Act</span>'
    if not signal.watch:
        return ""
    # An open breaker or a waiting alert that isn't there is good news. Any other figure with no value is unknown.
    if signal.value is None and signal.key not in ("breaker_open", "oldest_waiting"):
        return "No data"
    return '<span class="ok">OK</span>'


def _breakers(report: Report) -> str:
    rows = [
        (
            _text(breaker.name),
            _text(str(breaker.state)),
            "Never" if breaker.opened_at is None else _time(breaker.opened_at),
            str(breaker.times_opened),
            _minutes(breaker.seconds_open),
        )
        for breaker in report.breakers
    ]
    header = ("Breaker", "State", "Last opened", "Times opened", "Total time open")
    return _table("Breakers", header, rows, empty="This run has no breaker.", note="Since this run last started.")


def _in_progress(report: Report) -> str:
    rows = [
        (
            _alert(alert.alert_id),
            _time(alert.started),
            _minutes((report.at - alert.started).total_seconds()),
            _text(alert.last_step or "None"),
        )
        for alert in report.in_progress
        if alert.started is not None
    ]
    header = ("Alert", "Started", "Time so far", "Last finished step")
    return _table("In progress", header, rows, empty="No alert is in progress.")


def _reasons(report: Report) -> str:
    rows = [
        (
            _text(rate.code),
            f"{rate.overall:.0%}",
            f"{rate.recent:.0%}",
            "None yet" if rate.earlier is None else f"{rate.earlier:.0%}",
            '<span class="act">Doubled</span>' if rate.doubled else "",
        )
        for rate in report.reasons
    ]
    header = ("Reason", "Whole run", "Last 20 alerts", "Alerts before those", "Change")
    note = "The share of finished alerts that carry each reason. A change is judged from the 40th finished alert."
    return _table("Escalation rate by reason", header, rows, note=note)


def _rejections(report: Report) -> str:
    rows = [(_text(check), str(count)) for check, count in sorted(report.rejections.items())]
    return _table(
        "Reviewer rejections by check", ("Check", "Drafts refused"), rows, empty="The reviewer refused no draft."
    )


def _agents(report: Report) -> str:
    rows = [
        (
            _text(agent.name),
            str(agent.alerts),
            str(agent.calls),
            str(agent.retries),
            f"{agent.median_seconds:.1f} s",
            f"{agent.p95_seconds:.1f} s",
            f"USD {agent.mean_cost_usd:.4f}",
            f"USD {agent.highest_cost_usd:.4f}",
        )
        for agent in report.agents
    ]
    header = ("Agent", "Alerts", "Calls", "Retries", "Median time", "95th percentile", "Average cost", "Highest cost")
    note = "Time is how long the agent had a call open for one alert. Calls side by side count once."
    return _table("Work by agent, finished alerts", header, rows, empty="No alert has finished.", note=note)


def _replayed(calls: int) -> str:
    if not calls:
        return ""
    what = "1 model call was replayed" if calls == 1 else f"{calls} model calls were replayed"
    return f"<p>{what} from recordings. The cost shown is what the recorded calls cost.</p>"


# ---------- pieces ----------
def _table(title: str, header: Sequence[str], rows: Sequence[Sequence[str]], *, empty: str = "", note: str = "") -> str:
    """`rows` hold HTML, so each cell is already escaped."""
    heading = f"<h2>{title}</h2>"
    if not rows:
        return f"{heading}\n<p>{empty}</p>"
    head = "".join(f'<th scope="col">{cell}</th>' for cell in header)
    body = "\n".join("<tr>" + "".join(f"<td>{cell}</td>" for cell in row) + "</tr>" for row in rows)
    about = f"<p>{note}</p>\n" if note else ""
    return f'{heading}\n{about}<div class="wide"><table>\n<tr>{head}</tr>\n{body}\n</table></div>'


def _figure(label: str, value: str) -> str:
    return f"<div><dt>{label}</dt><dd>{value}</dd></div>"


def _text(value: str, about: str = "") -> str:
    return escape(value) + (f"<small>{escape(about)}</small>" if about else "")


def _alert(alert_id: str) -> str:
    return f'<a class="id" href="trace.html#{quote(alert_id, safe="")}">{escape(alert_id)}</a>'


def _runbook(number: int) -> str:
    return f"Runbook {number}: {RUNBOOKS[number]}"


def _time(at: dt.datetime | None) -> str:
    return "" if at is None else f"<time>{at.astimezone(dt.UTC):%Y-%m-%d %H:%M:%S}</time>"


def _minutes(seconds: float) -> str:
    return f"{seconds / 60:.1f} min"
