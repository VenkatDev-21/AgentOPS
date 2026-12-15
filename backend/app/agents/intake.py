"""Intake agent: normalise the report, find scope and first anomaly."""

from __future__ import annotations

from app.agents.base import Agent, AgentContext, AgentOutcome, EvidenceDraft, as_list, clamp_confidence

_SEVERITY_ORDER = ["info", "low", "medium", "high", "critical"]


class IntakeAgent(Agent):
    name = "intake"
    title = "Intake Agent"

    def run(self, ctx: AgentContext) -> AgentOutcome:
        incident = ctx.tools.incident_context()
        clusters = ctx.tools.log_clusters(limit=6)
        alerts = ctx.tools.alerts(limit=6)
        health = ctx.tools.service_health()

        incident_data = incident.data
        affected = sorted(
            {
                *([incident_data["service"]["name"]] if incident_data.get("service") else []),
                *[item["service"] for item in clusters.data if item.get("service")],
            }
        )
        error_total = sum(item["count"] for item in clusters.data)
        critical_total = sum(item["count"] for item in clusters.data if item["level"] == "CRITICAL")

        reported = str(incident_data["severity"])
        recommended = reported
        if critical_total and _SEVERITY_ORDER.index(reported) < _SEVERITY_ORDER.index("critical"):
            recommended = "critical"
        elif error_total >= 50 and _SEVERITY_ORDER.index(reported) < _SEVERITY_ORDER.index("high"):
            recommended = "high"

        first_anomaly = clusters.data[0]["first_seen"] if clusters.data else incident_data["detected_at"]
        missing = []
        if not clusters.data:
            missing.append("No error logs were ingested for the incident window.")
        if not incident_data.get("service"):
            missing.append("No service is attached to the incident.")
        if not incident_data.get("description"):
            missing.append("The incident has no description.")

        mock_payload = {
            "summary": (
                f"{incident_data['title']} on {', '.join(affected) or 'unknown service'}; "
                f"{error_total} error events across {len(clusters.data)} patterns."
            ),
            "severity_assessment": recommended,
            "severity_rationale": (
                f"Reported severity is {reported}; {critical_total} critical log events and "
                f"{len(alerts.data)} related alerts were observed."
            ),
            "affected_services": affected,
            "first_anomaly_at": first_anomaly,
            "impact": incident_data["impact_summary"] or "Impact not yet quantified.",
            "missing_information": missing,
            "recommended_focus": (
                "Correlate the dominant error pattern with downstream dependencies."
                if clusters.data
                else "Ingest logs for the affected service to enable correlation."
            ),
        }

        merged, degraded = self.ask(
            ctx,
            instruction=(
                "Produce the intake assessment for this incident. "
                "Return JSON with keys: summary, severity_assessment, severity_rationale, "
                "affected_services, first_anomaly_at, impact, missing_information, recommended_focus."
            ),
            sections=[
                ("incident", str(incident.data)),
                ("log_clusters", str(clusters.data)),
                ("alerts", str(alerts.data)),
                ("service_health", str(health.data)),
            ],
            mock_payload=mock_payload,
        )

        evidence: list[EvidenceDraft] = [
            EvidenceDraft(
                kind="incident",
                title=f"Incident {incident_data['reference']} reported",
                description=(
                    f"{incident_data['title']} "
                    f"({incident_data['severity']}, {incident_data['status']})"
                ),
                source_type="incident",
                source_id=ctx.incident.id,
                source_ref={"reference": incident_data["reference"]},
                relevance=1.0,
            )
        ]
        for cluster in clusters.data[:3]:
            evidence.append(
                EvidenceDraft(
                    kind="log_pattern",
                    title=f"{cluster['level']} pattern repeated {cluster['count']}x",
                    description=cluster["message"],
                    source_type="log_event",
                    source_ref={
                        "fingerprint": cluster["fingerprint"],
                        "count": cluster["count"],
                        "event_ids": cluster["event_ids"],
                    },
                    relevance=min(1.0, 0.4 + cluster["count"] / 50),
                )
            )
        for alert in alerts.data[:2]:
            evidence.append(
                EvidenceDraft(
                    kind="alert",
                    title=alert["name"],
                    description=f"{alert['severity']} alert from {alert['source']}",
                    source_type="alert",
                    source_ref={"name": alert["name"]},
                    relevance=0.6,
                )
            )

        output = {
            "summary": str(merged.get("summary") or mock_payload["summary"])[:2000],
            "severity_assessment": str(merged.get("severity_assessment") or recommended),
            "severity_rationale": str(merged.get("severity_rationale") or "")[:1000],
            "affected_services": as_list(merged.get("affected_services"), limit=10),
            "first_anomaly_at": merged.get("first_anomaly_at") or first_anomaly,
            "impact": str(merged.get("impact") or "")[:1000],
            "missing_information": as_list(merged.get("missing_information"), limit=8),
            "recommended_focus": str(merged.get("recommended_focus") or "")[:600],
            "confidence": clamp_confidence(0.8 if clusters.data else 0.45),
            "llm_degraded": degraded,
        }
        return AgentOutcome(
            summary=f"Intake complete: {len(affected)} service(s), {error_total} error events",
            output=output,
            evidence=evidence,
        )
