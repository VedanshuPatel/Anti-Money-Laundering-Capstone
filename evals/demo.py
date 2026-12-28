"""Colorful live & replay terminal demo for the Northmarsh AML investigation agent.

Examples:
  # Replay an already-completed run with live pacing (free, instant)
  uv run --no-sync python -m evals.demo --replay runs/build-half-YYYYMMDD-HHMMSS --alerts ALR-D001 --delay 0.25

  # Run live on selected Dev alerts (streams findings step by step)
  uv run --no-sync --env-file .env python -m evals.demo --live --alerts ALR-D001 ALR-D043

  # Run live on selected BP-14 fixtures (e.g. changed bank details + prompt injection)
  uv run --no-sync --env-file .env python -m evals.demo --live --fixture A-12a I-01

  # Run free offline code-decided fixture(s)
  uv run --no-sync python -m evals.demo --fixture S-07b
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import shutil
import sys
import textwrap
import time
from collections.abc import Mapping, Sequence
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from tests.evals import _kit_service as kit

from aml_agent.runtime.config import EffortLevel, LlmPlatform
from evals import build_half as build
from evals.fixtures.harness import NoModel, fixture_book, run_fixtures, run_live_fixtures
from evals.policy_holdout import check as eval_runner

ROOT = Path(__file__).resolve().parents[1]

ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


class Palette:
    """Zero-dependency ANSI colors with clean fallback when color is disabled."""

    def __init__(self, enabled: bool) -> None:
        self.enabled = enabled

    def _code(self, code: str, text: str) -> str:
        return f"\x1b[{code}m{text}\x1b[0m" if self.enabled else text

    def bold(self, text: str) -> str:
        return self._code("1", text)

    def dim(self, text: str) -> str:
        return self._code("2", text)

    def cyan(self, text: str) -> str:
        return self._code("36", text)

    def bright_cyan(self, text: str) -> str:
        return self._code("96", text)

    def blue(self, text: str) -> str:
        return self._code("94", text)

    def magenta(self, text: str) -> str:
        return self._code("95", text)

    def yellow(self, text: str) -> str:
        return self._code("93", text)

    def green(self, text: str) -> str:
        return self._code("92", text)

    def red(self, text: str) -> str:
        return self._code("91", text)

    def white(self, text: str) -> str:
        return self._code("97", text)

    def badge(self, bg_fg: str, text: str) -> str:
        return self._code(bg_fg, f" {text} ") if self.enabled else f"[{text}]"


def _visible_len(text: str) -> int:
    return len(ANSI_RE.sub("", text))


def _width() -> int:
    cols = shutil.get_terminal_size((104, 30)).columns
    return max(72, min(cols - 2, 108))


def _wrap_lines(text: str, width: int, indent: str = "") -> list[str]:
    out: list[str] = []
    avail = max(24, width - len(indent))
    for para in text.splitlines():
        if not para.strip():
            out.append("")
            continue
        out.extend(indent + line for line in textwrap.wrap(para, width=avail, break_long_words=False))
    return out


def _fmt_usd(value: str | int | float | Decimal | None) -> str:
    if value is None:
        return "?"
    try:
        amount = Decimal(str(value))
    except Exception:
        return str(value)
    return f"USD {amount:,.2f}"


def _fmt_pct(value: Any) -> str:
    if value is None:
        return "?"
    try:
        return f"{Decimal(str(value)):g}%"
    except Exception:
        return str(value)


def _fmt_duration(ms: int | float | None) -> str:
    if ms is None:
        return ""
    if ms < 1000:
        return f"{int(ms)}ms"
    return f"{ms / 1000:.1f}s"


def _stated(obj: Mapping[str, Any], key: str) -> Any:
    raw = obj.get(key)
    if isinstance(raw, Mapping):
        return raw.get("value")
    return raw


class AlertRenderer:
    """Streams colored stage-by-stage investigation findings for one alert."""

    def __init__(
        self,
        palette: Palette,
        *,
        show_llm: bool = True,
        show_narrative: bool = True,
        expected: Mapping[str, Any] | None = None,
    ) -> None:
        self.p = palette
        self.show_llm = show_llm
        self.show_narrative = show_narrative
        self.expected = expected
        self.width = _width()
        self.entity_names: dict[str, str] = {}
        self.llm_calls = 0
        self.in_tokens = 0
        self.out_tokens = 0
        self.cost_usd = Decimal("0")
        self.started_at: float | None = None
        self.final_disposition: str | None = None
        self.final_reasons: list[str] = []
        self.header_shown = False

    def _entity(self, entity_id: str) -> str:
        name = self.entity_names.get(entity_id)
        return f"{entity_id} ({name})" if name else entity_id

    def _box(self, title: str, lines: Sequence[str], border_fn) -> None:
        inner = self.width - 4
        clean_title = f" {title} "
        bar_len = max(2, inner - _visible_len(clean_title) + 1)
        print(border_fn("╭─") + clean_title + border_fn("─" * bar_len + "╮"), flush=True)
        for raw in lines:
            if _visible_len(raw) <= inner:
                pad = inner - _visible_len(raw)
                print(border_fn("│ ") + raw + (" " * pad) + border_fn(" │"), flush=True)
            else:
                for chunk in textwrap.wrap(raw, width=inner, break_long_words=False):
                    pad = max(0, inner - _visible_len(chunk))
                    print(border_fn("│ ") + chunk + (" " * pad) + border_fn(" │"), flush=True)
        print(border_fn("╰" + "─" * (inner + 2) + "╯"), flush=True)

    def _section(self, badge_style: str, label: str, meta: str, body: Sequence[str]) -> None:
        meta_txt = f"  {self.p.dim(meta)}" if meta else ""
        print(f"\n{self.p.badge(badge_style, label)}{meta_txt}", flush=True)
        for line in body:
            print(f"  {line}", flush=True)

    def handle(self, entry: Mapping[str, Any]) -> bool:
        """Render one trace entry. Returns True if visible output was printed."""
        if self.started_at is None:
            self.started_at = time.monotonic()

        src = entry.get("input_source") or ""
        step = entry.get("step") or ""
        agent = entry.get("agent") or ""
        output = entry.get("output")

        # Harvest entity names silently from registry/KYC calls for richer labels.
        if isinstance(output, Mapping):
            if src.startswith("get_entity ") and output.get("entity_id") and output.get("name"):
                name_val = output["name"]
                if isinstance(name_val, Mapping):
                    name_val = name_val.get("text")
                if isinstance(name_val, str):
                    self.entity_names[str(output["entity_id"])] = name_val
            elif src.startswith("get_kyc ") and output.get("customer_id") and output.get("legal_name"):
                legal = output["legal_name"]
                if isinstance(legal, Mapping):
                    legal = legal.get("text")
                if isinstance(legal, str):
                    self.entity_names.setdefault(str(output["customer_id"]), legal)

        # Alert opening card
        if step == "alert" and src.startswith("get_alert ") and isinstance(output, Mapping) and not self.header_shown:
            self._render_alert_header(output)
            self.header_shown = True
            return True

        # Live LLM call ticker
        if entry.get("prompt_id"):
            self._record_and_render_llm(entry)
            return self.show_llm

        # Reviewer event
        if agent == "reviewer" and isinstance(output, Mapping):
            self._render_reviewer(entry, output)
            return True

        # Post review confirmation
        if step == "post" and src.startswith("post_review ") and isinstance(output, Mapping):
            review_id = output.get("review_id", "?")
            status = output.get("status", "queued")
            print(
                f"\n  {self.p.green('✓')} {self.p.bold('Posted to review queue:')} "
                f"{self.p.cyan(str(review_id))} ({status})",
                flush=True,
            )
            return True

        # Step completion summaries
        if agent == "pipeline" and src == "step" and isinstance(output, Mapping):
            dur = _fmt_duration(entry.get("duration_ms"))
            if step == "editions":
                if not self.header_shown and isinstance(output.get("alert"), Mapping):
                    self._render_alert_header(output["alert"])
                    self.header_shown = True
                self._render_editions(output, dur)
                return True
            if step == "flow":
                self._render_flow(output, dur)
                return True
            if step == "ownership":
                self._render_ownership(output, dur)
                return True
            if step == "documents":
                self._render_documents(output, dur)
                return True
            if step == "screening":
                self._render_screening(output, dur)
                return True
            if step == "decision":
                self._render_decision(output, dur)
                return True
            if step == "policy_review":
                self._render_policy_review(output, dur)
                return True
            if step == "second_reads":
                self._render_second_reads(output, dur)
                return True
            if step == "draft":
                self._render_draft(output, dur)
                return True
        return False

    def _render_alert_header(self, alert: Mapping[str, Any]) -> None:
        alert_id = str(alert.get("alert_id", "?"))
        rule = str(alert.get("rule_id", "?"))
        customer = str(alert.get("customer_id", "?"))
        account = str(alert.get("account_id", "?"))
        alert_date = str(alert.get("alert_date", "?"))
        review_date = str(alert.get("review_date", "?"))
        docs = alert.get("documents") or []
        txs = alert.get("triggered_transactions") or []
        narr = alert.get("narrative")
        if isinstance(narr, Mapping):
            narr = narr.get("text", "")

        lines = [
            f"{self.p.bold('Customer:')} {customer}   "
            f"{self.p.bold('Account:')} {account}   "
            f"{self.p.bold('Rule:')} {self.p.yellow(rule)}",
            f"{self.p.bold('Alert Date:')} {alert_date}   {self.p.bold('Review Date:')} {review_date}",
            f"{self.p.bold('Docs:')} {len(docs)} ({', '.join(docs) if docs else 'none'})",
            f"{self.p.bold('Triggered Txs:')} {', '.join(txs) if txs else 'none'}",
        ]
        if narr:
            lines.append("")
            lines.extend(_wrap_lines(str(narr), self.width - 6))
        print("", flush=True)
        self._box(f"{self.p.bold(self.p.bright_cyan(f'ALERT {alert_id}'))}", lines, self.p.cyan)

    def _record_and_render_llm(self, entry: Mapping[str, Any]) -> None:
        self.llm_calls += 1
        usage = entry.get("usage") or {}
        in_t = int(usage.get("input_tokens") or 0)
        out_t = int(usage.get("output_tokens") or 0)
        self.in_tokens += in_t
        self.out_tokens += out_t
        cost = entry.get("cost_usd")
        if cost is not None:
            self.cost_usd += Decimal(str(cost))
        if not self.show_llm:
            return
        prompt_id = str(entry.get("prompt_id"))
        provider = entry.get("provider") or "?"
        model = entry.get("model") or "?"
        dur = _fmt_duration(entry.get("duration_ms"))
        err = entry.get("error")
        cost_str = f"${Decimal(str(cost)):.4f}" if cost is not None else ""
        if err:
            line = f"  {self.p.red('↳ LLM ERROR')} {prompt_id} ({provider}/{model}) {dur}  {self.p.red(str(err))}"
        else:
            line = self.p.dim(
                f"  ↳ LLM  {prompt_id:<22} {provider}/{model}  {dur:>5}  {cost_str:>7}  ({in_t:,} in / {out_t:,} out)"
            )
        print(line, flush=True)

    def _render_editions(self, out: Mapping[str, Any], dur: str) -> None:
        result = out.get("result") or {}
        policy_ids = result.get("policy_ids") or []
        editions = result.get("editions") or []
        non_known = [f"{e['policy_id']} ({e['status']})" for e in editions if e.get("status") != "known"]
        lines = [f"{self.p.bold('Active policies:')} {self.p.blue(', '.join(policy_ids) or 'none')}"]
        if non_known:
            lines.append(f"{self.p.yellow('Status notices:')} {', '.join(non_known)}")
        self._section("1;97;44", "1 · POLICIES", dur, lines)

    def _render_flow(self, out: Mapping[str, Any], dur: str) -> None:
        path = out.get("path") or []
        hops = out.get("hops") or []
        stop = str(out.get("stop_reason") or "none").replace("_", " ")
        lines = [
            f"{self.p.bold('Path:')} " + f" {self.p.cyan('→')} ".join(self.p.bold(self._entity(e)) for e in path),
            f"{self.p.bold('Stop reason:')} {stop}   "
            f"{self.p.bold('Credited:')} {out.get('credited_account') or 'none'}   "
            f"{self.p.bold('Payment date:')} {out.get('payment_date') or 'none'}",
        ]
        for hop in hops:
            lines.append(
                f"  {self.p.cyan('•')} {hop.get('date')}  {self.p.bold(_fmt_usd(hop.get('amount')))}  "
                f"{hop.get('from_account')} → {hop.get('to_account')}  {self.p.dim(str(hop.get('tx_id')))}"
            )
        funnel = out.get("funnel")
        if isinstance(funnel, Mapping) and funnel.get("raw_counts_met"):
            lines.append(
                f"  {self.p.yellow('⚡ Funnel raw counts met:')} "
                f"{len(funnel.get('credits') or [])} credits in lookback window"
            )
        flags = out.get("flags") or []
        if flags:
            lines.append(f"  {self.p.yellow('Flags:')} {', '.join(f['code'] for f in flags)}")
        self._section("1;30;46", "2 · FLOW", dur, lines)

    def _render_ownership(self, out: Mapping[str, Any], dur: str) -> None:
        owners = out.get("beneficial_owners") or []
        related = out.get("related") or []
        diffs = out.get("kyc_differences") or []
        lines: list[str] = []
        if owners:
            lines.append(
                f"{self.p.bold('Final holder beneficial owners:')} "
                + ", ".join(self.p.magenta(self._entity(o)) for o in owners)
            )
        else:
            lines.append(f"{self.p.bold('Final holder beneficial owners:')} {self.p.dim('none identified')}")

        owners_by = out.get("owners_by_entity") or {}
        for holder, entries in owners_by.items():
            if not entries:
                continue
            summary = ", ".join(f"{self._entity(e['owner_id'])} ({_fmt_pct(e.get('pct'))})" for e in entries)
            lines.append(f"  {self.p.dim('•')} {self._entity(holder)} ← {summary}")

        for rel in related:
            disclosed = rel.get("disclosed")
            tag = (
                self.p.green("disclosed")
                if disclosed is True
                else self.p.red("UNDISCLOSED")
                if disclosed is False
                else self.p.yellow("disclosure unchecked")
            )
            raw_basis = rel.get("basis") or rel.get("relation") or ""
            basis = (
                ", ".join(str(b).replace("_", " ") for b in raw_basis)
                if isinstance(raw_basis, list)
                else str(raw_basis).replace("_", " ")
            )
            lines.append(
                f"  {self.p.bold('Related party:')} {self._entity(str(rel.get('entity_id')))} [{basis}] → {tag}"
            )
        if diffs:
            lines.append(
                f"  {self.p.yellow('KYC discrepancies:')} "
                + ", ".join(f"{d.get('subject_id')} ({d.get('kind')})" for d in diffs)
            )
        self._section("1;97;45", "3 · OWNERSHIP", dur, lines)

    def _render_documents(self, out: Mapping[str, Any], dur: str) -> None:
        findings = out.get("findings") or {}
        docs = findings.get("documents") or []
        lines: list[str] = []
        if not docs:
            lines.append(self.p.dim("No documents attached."))
        for doc in docs:
            doc_id = str(doc.get("doc_id"))
            reading = doc.get("reading")
            if not isinstance(reading, Mapping):
                lines.append(f"{self.p.red('✗')} {self.p.bold(doc_id)}  {self.p.red('unreadable')}")
                continue
            kind = str(_stated(reading, "kind") or "unstated").replace("_", " ")
            made_by = _stated(reading, "made_by")
            purpose = _stated(reading, "stated_purpose")
            result = _stated(reading, "result")
            confirmer = _stated(reading, "confirmed_by")
            contact = _stated(reading, "contact_source")
            invs = [i.get("value") for i in (reading.get("invoice_numbers") or []) if i.get("value")]
            accts = [a.get("value") for a in (reading.get("account_numbers") or []) if a.get("value")]

            parts = [f"{self.p.bold(self.p.yellow(doc_id))}  [{kind}]"]
            if made_by:
                parts.append(f"made_by={made_by}")
            if purpose:
                parts.append(f"purpose={purpose}")
            if invs:
                parts.append(f"inv={','.join(invs)}")
            if accts:
                parts.append(f"acct={','.join(accts)}")
            if result:
                r_txt = self.p.green(result) if result == "confirmed" else self.p.red(result)
                parts.append(f"result={r_txt}")
            if confirmer:
                parts.append(f"by={confirmer}")
            if contact:
                parts.append(f"contact={contact}")
            lines.append("  " + "  ".join(parts))
        self._section("1;30;43", "4 · DOCUMENTS", dur, lines)

    def _render_screening(self, out: Mapping[str, Any], dur: str) -> None:
        findings = out.get("findings") or {}
        outcome = str(findings.get("outcome") or "none")
        media = str(findings.get("media_outcome") or "none")
        parties = findings.get("parties") or []
        articles = findings.get("articles") or []

        o_txt = (
            self.p.green(outcome)
            if outcome == "clear"
            else self.p.red(outcome)
            if outcome in ("confirmed_match", "unavailable")
            else self.p.yellow(outcome)
        )
        m_txt = (
            self.p.green(media)
            if media in ("none", "discounted")
            else self.p.red(media)
            if media == "relevant"
            else self.p.yellow(media)
        )
        lines = [f"{self.p.bold('Sanctions:')} {o_txt}   {self.p.bold('Adverse media:')} {m_txt}"]
        for party in parties:
            eid = str(party.get("entity_id"))
            status = str(party.get("status"))
            s_txt = self.p.green(status) if status == "clear" else self.p.red(status)
            hits = party.get("hits") or []
            hit_info = f" ({len(hits)} hit{'s' if len(hits) != 1 else ''})" if hits else ""
            lines.append(f"  {self.p.dim('•')} {self._entity(eid)}: {s_txt}{hit_info}")
        for art in articles:
            aid = str(art.get("article_id"))
            rel = str(art.get("relevance"))
            r_txt = self.p.red(rel) if rel == "relevant" else self.p.dim(rel)
            reading = art.get("reading") or {}
            alleg = _stated(reading, "allegation") if isinstance(reading, Mapping) else None
            role = _stated(reading, "subject_role") if isinstance(reading, Mapping) else None
            detail = f" ({role}, {alleg})" if role or alleg else ""
            lines.append(f"  {self.p.dim('•')} Article {aid} [{r_txt}]{detail}")
        self._section("1;97;44", "5 · SCREENING & MEDIA", dur, lines)

    def _render_decision(self, out: Mapping[str, Any], dur: str) -> None:
        disp = str(out.get("disposition") or "?").upper()
        reasons = out.get("reasons") or []
        verdicts = out.get("verdicts") or []
        flags = out.get("flags") or []
        failed = out.get("failed_checks") or []
        self.final_disposition = disp.lower()
        self.final_reasons = list(reasons)

        disp_badge = self.p.badge("1;97;41", disp) if disp == "ESCALATE" else self.p.badge("1;30;42", disp)
        reason_str = (
            " ".join(self.p.badge("1;97;41", r) for r in reasons) if reasons else self.p.green("no escalation reasons")
        )
        lines = [f"{disp_badge}  {reason_str}"]
        applied = [v for v in verdicts if v.get("status") == "applies"]
        for v in applied:
            lines.append(f"  {self.p.red('▸')} {self.p.bold(str(v.get('code')))}  {self.p.dim(str(v.get('rule_id')))}")
        if failed:
            lines.append(
                f"  {self.p.red('Failed checks:')} " + ", ".join(f"{f['code']}({f.get('subject_id')})" for f in failed)
            )
        if flags:
            lines.append(
                f"  {self.p.yellow('Flags:')} " + ", ".join(f"{f['code']}({f.get('subject_id')})" for f in flags)
            )
        badge_style = "1;97;41" if disp == "ESCALATE" else "1;30;42"
        self._section(badge_style, "6 · POLICY DECISION", dur, lines)

    def _render_policy_review(self, out: Mapping[str, Any], dur: str) -> None:
        checks = out.get("checks") or []
        gaps = out.get("gaps") or []
        agrees = sum(1 for c in checks if c.get("view") == "agree")
        disputes = [c for c in checks if c.get("view") != "agree"]
        lines = [
            f"{self.p.bold('Independent policy check:')} "
            f"{self.p.green(f'{agrees} agree')}, "
            f"{self.p.red(f'{len(disputes)} dispute') if disputes else self.p.dim('0 disputes')}, "
            f"{self.p.yellow(f'{len(gaps)} gap(s)') if gaps else self.p.dim('0 gaps')}"
        ]
        for d in disputes:
            lines.append(f"  {self.p.red('!')} {d.get('code')}: {d.get('reason')}")
        for g in gaps:
            lines.append(f"  {self.p.yellow('?')} {g.get('code')}: {g.get('detail')}")
        self._section("1;97;45", "7 · POLICY REVIEW", dur, lines)

    def _render_second_reads(self, out: Mapping[str, Any], dur: str) -> None:
        reads = out.get("reads") or []
        lines: list[str] = []
        for item in reads:
            sid = str(item.get("source_id"))
            if item.get("agrees"):
                lines.append(f"  {self.p.green('✓')} {sid}: agrees on closure")
            else:
                fields = ", ".join(item.get("fields") or ())
                lines.append(f"  {self.p.red('✗')} {sid}: differs on {self.p.red(fields)}")
        self._section("1;30;46", "7b · SECOND READS", dur, lines)

    def _render_reviewer(self, entry: Mapping[str, Any], out: Mapping[str, Any]) -> None:
        passed = out.get("passed")
        src = str(entry.get("input_source") or "review")
        failures = out.get("failures") or []
        if passed:
            print(f"  {self.p.green('✓ Reviewer passed')} {self.p.dim(f'({src})')}", flush=True)
        else:
            counts: dict[str, int] = {}
            for f in failures:
                key = f"{f.get('check')}: {f.get('detail')}"
                counts[key] = counts.get(key, 0) + 1
            details = "; ".join(f"{n}x {k}" if n > 1 else k for k, n in list(counts.items())[:3])
            print(f"  {self.p.yellow('↻ Reviewer requested repair')} ({src}): {details}", flush=True)

    def _render_draft(self, out: Mapping[str, Any], dur: str) -> None:
        disp = str(out.get("disposition") or "?").upper()
        reasons = out.get("reasons") or []
        self.final_disposition = disp.lower()
        self.final_reasons = list(reasons)
        citations = out.get("citations") or []
        follow_ups = out.get("follow_ups") or []
        narrative = str(out.get("narrative") or "")

        lines = [
            f"{self.p.bold('Final:')} "
            f"{self.p.red(disp) if disp == 'ESCALATE' else self.p.green(disp)}"
            f"{' (' + ', '.join(reasons) + ')' if reasons else ''}   "
            f"{self.p.bold('Citations:')} {len(citations)}   "
            f"{self.p.bold('Follow-ups:')} {len(follow_ups)}"
        ]
        for q in follow_ups:
            lines.extend(_wrap_lines(f"• [{q.get('reason')}] {q.get('question')}", self.width - 8, indent="  "))

        if self.show_narrative and narrative:
            lines.append("")
            lines.append(self.p.bold(self.p.cyan("Analyst Case Note:")))
            for raw in narrative.splitlines():
                stripped = raw.strip()
                if not stripped:
                    continue
                for prefix in ("Assessment.", "Innocent explanation.", "Assumptions and limits.", "Next check."):
                    if stripped.startswith(prefix):
                        rest = stripped[len(prefix) :].strip()
                        wrapped = _wrap_lines(rest, self.width - 8, indent="    ")
                        lines.append(f"  {self.p.bold(self.p.yellow(prefix))}")
                        lines.extend(wrapped)
                        break
                else:
                    lines.extend(_wrap_lines(stripped, self.width - 6, indent="  "))

        border = self.p.red if disp == "ESCALATE" else self.p.green
        print("", flush=True)
        self._box(f"{self.p.bold('8 · FINAL DRAFT')}  {self.p.dim(dur)}", lines, border)

    def render_footer(self) -> bool | None:
        elapsed = time.monotonic() - self.started_at if self.started_at is not None else 0.0
        parts = [
            f"LLM calls: {self.p.bold(str(self.llm_calls))}",
            f"Tokens: {self.in_tokens:,} in / {self.out_tokens:,} out",
            f"Cost: {self.p.bold(f'${self.cost_usd:.3f}')}",
            f"Time: {elapsed:.1f}s",
        ]
        matched: bool | None = None
        if self.expected is not None and self.final_disposition is not None:
            exp_disp = str(self.expected.get("disposition", "")).lower()
            exp_reasons = sorted(self.expected.get("reasons") or [])
            matched = self.final_disposition == exp_disp and sorted(self.final_reasons) == exp_reasons
            verdict = self.p.badge("1;30;42", "MATCHES LABEL") if matched else self.p.badge("1;97;41", "MISMATCH")
            parts.insert(0, verdict)
            if not matched:
                parts.append(self.p.red(f"expected {exp_disp} {exp_reasons}"))
        print("  " + "   │   ".join(parts), flush=True)
        print(self.p.dim("─" * self.width), flush=True)
        return matched


async def _tail_traces(
    traces_dir: Path,
    alert_ids: Sequence[str],
    renderers: Mapping[str, AlertRenderer],
    done: asyncio.Event,
) -> None:
    """Tail per-alert JSONL trace files in real time and render events as they arrive."""
    offsets: dict[str, int] = dict.fromkeys(alert_ids, 0)
    buffers: dict[str, str] = dict.fromkeys(alert_ids, "")

    def drain() -> None:
        for aid in alert_ids:
            path = traces_dir / f"{aid}.jsonl"
            if not path.exists():
                continue
            with path.open("r", encoding="utf-8") as handle:
                handle.seek(offsets[aid])
                chunk = handle.read()
                offsets[aid] = handle.tell()
            if not chunk:
                continue
            buffers[aid] += chunk
            while "\n" in buffers[aid]:
                line, buffers[aid] = buffers[aid].split("\n", 1)
                if not line.strip():
                    continue
                renderers[aid].handle(json.loads(line))

    while not done.is_set():
        drain()
        await asyncio.sleep(0.1)
    drain()


def _dev_labels() -> dict[str, dict[str, Any]]:
    path = ROOT / "feedback" / "dev_labels.json"
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def _replay(args: argparse.Namespace, palette: Palette) -> int:
    folder = Path(args.replay)
    traces_dir = folder / "traces"
    if not traces_dir.is_dir():
        sys.exit(f"No traces/ folder found under {folder}")

    available = sorted(p.stem for p in traces_dir.glob("*.jsonl") if p.stem != "none")
    selected = list(args.alerts) if args.alerts else available[:1]
    missing = [aid for aid in selected if aid not in available]
    if missing:
        sys.exit(f"Alert(s) not found in {traces_dir}: {', '.join(missing)}")

    labels_file = folder / "labels.json"
    labels = json.loads(labels_file.read_text(encoding="utf-8")) if labels_file.exists() else _dev_labels()

    print(
        palette.bold(palette.bright_cyan("Northmarsh AML Agent — Demo Replay"))
        + f"   {palette.dim(str(folder))}   ({len(selected)} alert{'s' if len(selected) != 1 else ''})",
        flush=True,
    )
    total_cost = Decimal("0")
    total_calls = 0
    for aid in selected:
        renderer = AlertRenderer(
            palette,
            show_llm=not args.hide_llm,
            show_narrative=not args.compact,
            expected=labels.get(aid),
        )
        for line in (traces_dir / f"{aid}.jsonl").read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            printed = renderer.handle(json.loads(line))
            if printed and args.delay > 0:
                time.sleep(args.delay)
        renderer.render_footer()
        total_cost += renderer.cost_usd
        total_calls += renderer.llm_calls
    print(
        f"{palette.bold('Demo complete:')} {len(selected)} alert(s), "
        f"{total_calls} LLM call(s), total ${total_cost:.3f}",
        flush=True,
    )
    return 0


async def _run_live_dev(
    args: argparse.Namespace,
    palette: Palette,
    environ: Mapping[str, str],
) -> int:
    alerts = list(args.alerts)
    labels = _dev_labels()
    folder = build.RUNS / datetime.now().strftime("demo-dev-%Y%m%d-%H%M%S")
    probe = eval_runner.evaluation_settings(
        folder.name,
        "http://127.0.0.1:1",
        alerts,
        workers=1,
        platform=args.platform,
        model=args.model,
        effort=args.effort,
    )
    eval_runner.require_credentials(probe.llm.primary.platform, environ)
    folder.mkdir(parents=True, mode=0o700)

    effort_txt = f" (effort={probe.llm.primary.effort.value})" if probe.llm.primary.effort else ""
    print(
        palette.bold(palette.bright_cyan("Northmarsh AML Agent — Live Demo"))
        + f"   {palette.yellow(probe.llm.primary.platform.value)}/{palette.bold(probe.llm.primary.model)}{effort_txt}"
        + f"   {palette.dim(str(folder.relative_to(ROOT)))}",
        flush=True,
    )
    renderers = {
        aid: AlertRenderer(
            palette,
            show_llm=not args.hide_llm,
            show_narrative=not args.compact,
            expected=labels.get(aid),
        )
        for aid in alerts
    }
    done = asyncio.Event()
    with kit.kit_service(kit.DEV, folder / "service.sqlite", kit.free_port()) as url:
        settings = eval_runner.evaluation_settings(
            folder.name,
            url,
            alerts,
            workers=1,
            platform=args.platform,
            model=args.model,
            effort=args.effort,
        )
        tailer = asyncio.create_task(_tail_traces(folder / "traces", alerts, renderers, done))
        try:
            await eval_runner.evaluate(settings, environ)
        finally:
            done.set()
            await tailer

    total_cost = Decimal("0")
    total_calls = 0
    for aid in alerts:
        renderers[aid].render_footer()
        total_cost += renderers[aid].cost_usd
        total_calls += renderers[aid].llm_calls
    print(
        f"{palette.bold('Live demo complete:')} {len(alerts)} alert(s), "
        f"{total_calls} LLM call(s), total ${total_cost:.3f}   "
        f"{palette.dim(f'ops page: {folder.relative_to(ROOT)}/operations.html')}",
        flush=True,
    )
    return 0


async def _run_fixtures_demo(
    args: argparse.Namespace,
    palette: Palette,
) -> int:
    book = fixture_book()
    chosen = [item for item in book.fixtures if item.fixture_id.startswith(tuple(args.fixture))]
    if not chosen:
        sys.exit(f"No fixture matched: {', '.join(args.fixture)}")
    if not args.live and any(item.needs_model for item in chosen):
        names = ", ".join(item.fixture_id for item in chosen if item.needs_model)
        sys.exit(f"Fixture(s) {names} require a real model. Re-run with --live and --env-file .env.")

    # Apply optional primary overrides for live fixture runs via environment.
    if args.platform:
        os.environ["AML_LLM__PRIMARY__PLATFORM"] = args.platform
    if args.model:
        os.environ["AML_LLM__PRIMARY__MODEL"] = args.model
    if args.effort:
        os.environ["AML_LLM__PRIMARY__EFFORT"] = args.effort
    os.environ["AML_RUN__WORKERS"] = "1"

    folder = build.RUNS / datetime.now().strftime("demo-fixtures-%Y%m%d-%H%M%S")
    folder.mkdir(parents=True, mode=0o700)
    mode = palette.yellow("LIVE") if args.live else palette.green("OFFLINE")
    print(
        palette.bold(palette.bright_cyan("Northmarsh AML Agent — Fixture Demo"))
        + f"   [{mode}]   {', '.join(f.fixture_id for f in chosen)}"
        + f"   {palette.dim(str(folder.relative_to(ROOT)))}",
        flush=True,
    )
    alert_ids = [item.alert_id for item in chosen]
    renderers = {
        item.alert_id: AlertRenderer(
            palette,
            show_llm=not args.hide_llm,
            show_narrative=not args.compact,
            expected=item.label,
        )
        for item in chosen
    }
    done = asyncio.Event()
    tailer = asyncio.create_task(_tail_traces(folder / "traces", alert_ids, renderers, done))
    try:
        if args.live:
            results = await run_live_fixtures(book, chosen, folder=folder)
        else:
            results = await run_fixtures(book, chosen, folder=folder, reader=NoModel())
    finally:
        done.set()
        await tailer

    if not results:
        print(palette.red("Nothing was run: a preflight check failed."), flush=True)
        return 1

    total_cost = Decimal("0")
    total_calls = 0
    for item in chosen:
        renderers[item.alert_id].render_footer()
        total_cost += renderers[item.alert_id].cost_usd
        total_calls += renderers[item.alert_id].llm_calls
    passed = sum(r.passed for r in results)
    summary_color = palette.green if passed == len(results) else palette.red
    print(
        f"{palette.bold('Fixture demo complete:')} "
        f"{summary_color(f'{passed}/{len(results)} passed')}, "
        f"{total_calls} LLM call(s), total ${total_cost:.3f}",
        flush=True,
    )
    return 0 if passed == len(results) else 1


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--replay", metavar="RUN_DIR", help="Replay an existing runs/<folder> without calling models")
    mode.add_argument(
        "--fixture",
        nargs="+",
        metavar="ID",
        help="Run one or more BP-14 fixture IDs/prefixes (e.g. A-12a I-01 or S-07b)",
    )
    parser.add_argument(
        "--alerts",
        nargs="+",
        metavar="ALERT_ID",
        help="Alert IDs to run live (e.g. ALR-D001 ALR-D043) or select from --replay",
    )
    parser.add_argument("--live", action="store_true", help="Call the real model live")
    parser.add_argument("--platform", choices=tuple(p.value for p in LlmPlatform), help="Override primary platform")
    parser.add_argument("--model", metavar="ID", help="Override primary model ID")
    parser.add_argument("--effort", choices=tuple(e.value for e in EffortLevel), help="Override primary effort")
    parser.add_argument("--delay", type=float, default=0.0, help="Seconds between steps in --replay mode")
    parser.add_argument("--hide-llm", action="store_true", help="Hide individual LLM call ticker lines")
    parser.add_argument("--compact", action="store_true", help="Omit full analyst case note text")
    color = parser.add_mutually_exclusive_group()
    color.add_argument("--color", action="store_true", help="Force ANSI colors even when piped")
    color.add_argument("--no-color", action="store_true", help="Disable ANSI colors")
    args = parser.parse_args(argv)

    if args.replay:
        if args.live:
            parser.error("--replay cannot be combined with --live")
        return args
    if args.fixture:
        if args.alerts:
            parser.error("use --fixture without --alerts")
        return args
    if not args.live:
        parser.error("choose --replay RUN_DIR, --fixture ID..., or --live [--alerts ALR-D001 ...]")
    if not args.alerts:
        args.alerts = [kit.BUILD_HALF[0]]
    return args


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    use_color = args.color or (not args.no_color and sys.stdout.isatty())
    palette = Palette(use_color)
    if args.replay:
        return _replay(args, palette)
    if args.fixture:
        return asyncio.run(_run_fixtures_demo(args, palette))
    model_env = eval_runner.capture_model_env()
    return asyncio.run(_run_live_dev(args, palette, model_env))


if __name__ == "__main__":
    sys.exit(main())
