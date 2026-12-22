"""Small contract objects the suites share."""

from datetime import UTC, datetime

from aml_agent.contracts import (
    ActivityJudgment,
    AlertSummary,
    DataBlock,
    Draft,
    ModelCall,
    ModelCallContext,
    Prompt,
    RunInfo,
    TraceEntry,
    UntrustedText,
)

STARTED = datetime(2026, 12, 21, 10, 0, tzinfo=UTC)
RUN = RunInfo(run_name="suite-run", service_url="http://127.0.0.1:8765", dataset="suite-world")


def alert_row(alert_id: str = "ALR-W001", review_date: str = "2026-06-10") -> AlertSummary:
    return AlertSummary.model_validate(
        {
            "alert_id": alert_id,
            "customer_id": "ENT-10002",
            "account_id": "NMB-1000001",
            "rule_id": "RM-07",
            "alert_date": "2026-06-04",
            "review_date": review_date,
        }
    )


def draft(alert_id: str = "ALR-W001") -> Draft:
    return Draft.model_validate(
        {
            "alert_id": alert_id,
            "disposition": "close",
            "reasons": [],
            "policy_ids": ["POL-ALERT-2026", "POL-SCREEN-2026"],
            "flow_path": ["ENT-10002", "ENT-10003"],
            "beneficial_owners": ["ENT-10001"],
            "screening_result": "clear",
            "adverse_media": "none",
            "citations": [],
            "follow_ups": [],
            "narrative": "Recommendation: close.",
        }
    )


def trace_entry(alert_id: str = "ALR-W001", step: str = "flow") -> TraceEntry:
    return TraceEntry(
        alert_id=alert_id,
        step=step,
        agent=step,
        input_source="ALR-W001",
        output={"step": step},
        started_at=STARTED,
        duration_ms=5,
        retries=0,
    )


def activity_call(alert_id: str = "ALR-W001") -> ModelCall[ActivityJudgment]:
    return ModelCall[ActivityJudgment](
        prompt=Prompt(
            prompt_id="funnel_activity",
            version="1",
            prompt_hash="0" * 64,
            instructions="Compare the activity with the expected activity.",
            parameters={},
        ),
        data=(DataBlock(label="expected_activity", content=UntrustedText(text="Freight receipts", source_id="ENT-1")),),
        output_model=ActivityJudgment,
        context=ModelCallContext(alert_id=alert_id, step="funnel_activity", agent="documents"),
    )


ACTIVITY = ActivityJudgment(judgment="consistent", quote="Freight receipts")
