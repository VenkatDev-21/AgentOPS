"""Root cause agent: rank hypotheses and commit to one explanation."""

from __future__ import annotations

from app.agents.base import Agent, AgentContext, AgentOutcome, EvidenceDraft, clamp_confidence


class RootCauseAgent(Agent):
    name = "root_cause"
    title = "Root Cause Agent"

    def run(self, ctx: AgentContext) -> AgentOutcome:
        investigation = ctx.finding("investigation")
        intake = ctx.finding("intake")
        hypotheses = investigation.get("hypotheses") or []

        ranked = sorted(
            (item for item in hypotheses if isinstance(item, dict)),
            key=lambda item: float(item.get("confidence") or 0),
            reverse=True,
        )
        primary = ranked[0] if ranked else {
            "id": "H1",
            "statement": "Insufficient evidence to determine a root cause.",
            "confidence": 0.2,
            "supporting": [],
            "contradicting": [],
            "test": "",
        }

        supporting = [str(value)[:240] for value in (primary.get("supporting") or [])][:5]
        contradicting = [str(value)[:240] for value in (primary.get("contradicting") or [])][:5]
        reasoning = [
            {
                "step": "Observed symptom",
                "detail": intake.get("summary") or "Incident reported without intake summary.",
                "evidence": "Incident intake assessment",
            },
            {
                "step": "Dominant signal",
                "detail": supporting[0] if supporting else "No dominant signal was isolated.",
                "evidence": "Investigation signals",
            },
            {
                "step": "Alternative explanations",
                "detail": (
                    "; ".join(item["statement"] for item in ranked[1:3])
                    or "No competing hypothesis survived the evidence review."
                ),
                "evidence": "Hypothesis ranking",
            },
            {
                "step": "Conclusion",
                "detail": primary["statement"],
                "evidence": f"Hypothesis {primary.get('id', 'H1')}",
            },
        ]

        confidence = clamp_confidence(primary.get("confidence"), 0.3)
        if contradicting:
            confidence = round(max(0.05, confidence - 0.1), 2)

        mock_payload = {
            "root_cause": primary["statement"],
            "confidence": confidence,
            "reasoning_steps": reasoning,
            "contributing_factors": supporting[:4],
            "contradicting_evidence": contradicting,
            "unknowns": [
                "Post-fix verification is simulated in this build.",
                *[
                    str(value)[:200]
                    for value in (intake.get("missing_information") or [])
                ][:3],
            ],
            "recommended_hypothesis_id": primary.get("id", "H1"),
        }

        merged, degraded = self.ask(
            ctx,
            instruction=(
                "Select the single most likely root cause from the hypotheses. "
                "Return JSON with keys: root_cause, confidence (0-1), reasoning_steps "
                "(list of {step, detail, evidence}), contributing_factors, "
                "contradicting_evidence, unknowns, recommended_hypothesis_id. "
                "Only reference evidence that was supplied."
            ),
            sections=[
                ("intake", str(intake)),
                ("hypotheses", str(hypotheses)),
                ("signals", str(investigation.get("signals"))),
                ("runbook_references", str(investigation.get("runbook_references"))),
            ],
            mock_payload=mock_payload,
        )

        raw_steps = merged.get("reasoning_steps")
        steps = []
        if isinstance(raw_steps, list):
            for item in raw_steps[:6]:
                if not isinstance(item, dict):
                    continue
                steps.append(
                    {
                        "step": str(item.get("step") or "Step")[:120],
                        "detail": str(item.get("detail") or "")[:600],
                        "evidence": str(item.get("evidence") or "")[:200],
                    }
                )
        if not steps:
            steps = reasoning

        root_cause = str(merged.get("root_cause") or primary["statement"])[:2000]
        evidence = [
            EvidenceDraft(
                kind="root_cause",
                title="Root cause conclusion",
                description=root_cause,
                source_type="agent",
                source_ref={"hypothesis_id": primary.get("id", "H1")},
                relevance=confidence,
            )
        ]
        for factor in supporting[:3]:
            evidence.append(
                EvidenceDraft(
                    kind="supporting_signal",
                    title=factor[:120],
                    description="Supporting signal used in the root cause chain",
                    source_type="agent",
                    source_ref={"kind": "supporting"},
                    relevance=0.6,
                )
            )

        return AgentOutcome(
            summary=f"Root cause identified with {int(confidence * 100)}% confidence",
            output={
                "root_cause": root_cause,
                "confidence": confidence,
                "reasoning_steps": steps,
                "contributing_factors": [
                    str(value)[:300] for value in (merged.get("contributing_factors") or [])
                ][:6],
                "contradicting_evidence": [
                    str(value)[:300] for value in (merged.get("contradicting_evidence") or [])
                ][:6],
                "unknowns": [
                    str(value)[:300] for value in (merged.get("unknowns") or [])
                ][:6],
                "selected_hypothesis_id": str(
                    merged.get("recommended_hypothesis_id") or primary.get("id", "H1")
                )[:8],
                "llm_degraded": degraded,
            },
            evidence=evidence,
        )
