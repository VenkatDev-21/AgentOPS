"""Investigation agent: correlate logs, dependencies, alerts and runbooks."""

from __future__ import annotations

from app.agents.base import Agent, AgentContext, AgentOutcome, EvidenceDraft, clamp_confidence

_SATURATION_WORDS = (
    "timeout",
    "timed out",
    "connection pool",
    "pool exhausted",
    "too many connections",
    "latency",
    "slow",
    "queue",
    "backlog",
    "cpu",
    "memory",
    "oom",
)
_DEPLOY_WORDS = ("deploy", "rollout", "release", "version", "canary", "config change", "migration")
_RESOURCE_WORDS = ("disk", "space", "quota", "rate limit", "throttle", "429")


class InvestigationAgent(Agent):
    name = "investigation"
    title = "Investigation Agent"

    def run(self, ctx: AgentContext) -> AgentOutcome:
        intake = ctx.finding("intake")
        incident = ctx.tools.incident_context().data
        clusters = ctx.tools.log_clusters(limit=8)
        deps = ctx.tools.dependency_context()
        health = ctx.tools.service_health()
        similar = ctx.tools.similar_incidents(limit=4)

        query = " ".join(
            [
                incident["title"],
                *[cluster["message"][:120] for cluster in clusters.data[:3]],
            ]
        )
        runbooks = ctx.tools.runbooks(query=query, top_k=4)

        # ---------------------------------------------------------- signals
        unhealthy_neighbours = [
            item
            for item in health.data
            if item["status"] in {"down", "degraded"} and item["name"] != deps.data.get("service")
        ]
        error_total = sum(item["count"] for item in clusters.data)
        critical_total = sum(item["count"] for item in clusters.data if item["level"] == "CRITICAL")
        text_blob = " ".join(item["message"].lower() for item in clusters.data)
        start, _ = ctx.tools.window()
        level_counts = ctx.tools.repo.log_level_counts(
            ctx.incident.organization_id,
            since=start,
            service_name=(incident["service"] or {}).get("name") if incident.get("service") else None,
        )

        signals = [
            {
                "signal": "error_volume",
                "detail": f"{error_total} error/critical events in {len(clusters.data)} patterns",
                "weight": min(1.0, error_total / 40),
            }
        ]
        if critical_total:
            signals.append(
                {
                    "signal": "critical_logs",
                    "detail": f"{critical_total} critical-level events observed",
                    "weight": 0.9,
                }
            )
        for neighbour in unhealthy_neighbours[:3]:
            signals.append(
                {
                    "signal": "dependency_unhealthy",
                    "detail": (
                        f"{neighbour['name']} is {neighbour['status']} "
                        f"(error rate {neighbour['error_rate']})"
                    ),
                    "weight": 0.8,
                }
            )
        if any(word in text_blob for word in _SATURATION_WORDS):
            signals.append(
                {
                    "signal": "saturation",
                    "detail": "Saturation/timeout vocabulary in error logs",
                    "weight": 0.75,
                }
            )
        if any(word in text_blob for word in _DEPLOY_WORDS):
            signals.append(
                {
                    "signal": "change_event",
                    "detail": "Deployment/config vocabulary in error logs",
                    "weight": 0.7,
                }
            )
        if any(word in text_blob for word in _RESOURCE_WORDS):
            signals.append(
                {
                    "signal": "resource_limit",
                    "detail": "Quota or throttling vocabulary in logs",
                    "weight": 0.65,
                }
            )

        # ------------------------------------------------------- hypotheses
        hypotheses: list[dict] = []
        service_name = (incident.get("service") or {}).get("name") or "the affected service"

        if unhealthy_neighbours:
            neighbour = unhealthy_neighbours[0]
            hypotheses.append(
                {
                    "id": "H1",
                    "statement": (
                        f"{neighbour['name']} is {neighbour['status']}, so {service_name} inherits "
                        "its failures."
                    ),
                    "confidence": 0.55 if error_total < 20 else 0.7,
                    "supporting": [
                        f"{neighbour['name']} status={neighbour['status']}",
                        f"error events={neighbour['error_rate']}",
                    ],
                    "contradicting": [],
                    "test": (
                        f"Compare error onset in {service_name} with "
                        f"{neighbour['name']} health transitions."
                    ),
                }
            )
        if any(word in text_blob for word in _SATURATION_WORDS):
            hypotheses.append(
                {
                    "id": f"H{len(hypotheses) + 1}",
                    "statement": (
                        f"{service_name} is exhausting a finite resource (connection pool, queue or CPU), "
                        "producing timeouts under load."
                    ),
                    "confidence": 0.6 if error_total < 20 else 0.75,
                    "supporting": ["timeout/saturation vocabulary in dominant error patterns"],
                    "contradicting": [],
                    "test": "Check pool saturation and p99 latency over the incident window.",
                }
            )
        if similar.data:
            prior = similar.data[0]
            hypotheses.append(
                {
                    "id": f"H{len(hypotheses) + 1}",
                    "statement": f"Recurrence of {prior['reference']}: {prior['root_cause_summary'][:220]}",
                    "confidence": 0.5,
                    "supporting": [f"similar past incident {prior['reference']}"],
                    "contradicting": [],
                    "test": "Confirm whether the same dependency and error signature are present.",
                }
            )
        if not hypotheses:
            hypotheses.append(
                {
                    "id": "H1",
                    "statement": f"Unclassified application error in {service_name}.",
                    "confidence": 0.35,
                    "supporting": ["error logs present, no dependency correlation found"],
                    "contradicting": ["no saturation or change-event signal"],
                    "test": "Ingest more logs or add a runbook for this service.",
                }
            )

        mock_payload = {
            "narrative": (
                f"Investigated {len(clusters.data)} error patterns, {len(health.data)} services and "
                f"{len(runbooks.data)} runbook passages. {len(hypotheses)} hypotheses generated."
            ),
            "hypotheses": hypotheses,
            "signals": signals,
            "correlated_services": [item["name"] for item in unhealthy_neighbours[:5]],
            "log_level_counts": level_counts,
            "runbook_references": [item["document_title"] for item in runbooks.data],
        }

        merged, degraded = self.ask(
            ctx,
            instruction=(
                "Investigate the incident. Correlate the evidence and return JSON with keys: "
                "narrative, hypotheses (max 3, each with id, statement, confidence 0-1, supporting, "
                "contradicting, test), signals, correlated_services, log_level_counts, "
                "runbook_references. Never invent evidence."
            ),
            sections=[
                ("intake", str(intake)),
                ("incident", str(incident)),
                ("log_patterns", str(clusters.data)),
                ("dependencies", str(deps.data)),
                ("service_health", str(health.data)),
                ("runbook_passages", str(runbooks.data)),
                ("similar_incidents", str(similar.data)),
            ],
            mock_payload=mock_payload,
        )

        raw_hypotheses = merged.get("hypotheses")
        refined: list[dict] = []
        if isinstance(raw_hypotheses, list):
            for index, item in enumerate(raw_hypotheses[:3]):
                if not isinstance(item, dict) or not item.get("statement"):
                    continue
                refined.append(
                    {
                        "id": str(item.get("id") or f"H{index + 1}")[:8],
                        "statement": str(item["statement"])[:500],
                        "confidence": clamp_confidence(item.get("confidence"), 0.4),
                        "supporting": [str(value)[:240] for value in (item.get("supporting") or [])][:5],
                        "contradicting": [
                            str(value)[:240] for value in (item.get("contradicting") or [])
                        ][:5],
                        "test": str(item.get("test") or "")[:300],
                    }
                )
        if not refined:
            refined = hypotheses

        evidence: list[EvidenceDraft] = []
        for cluster in clusters.data[:4]:
            evidence.append(
                EvidenceDraft(
                    kind="log_pattern",
                    title=f"{cluster['level']} x{cluster['count']}: {cluster['message'][:120]}",
                    description=cluster["message"],
                    source_type="log_event",
                    source_ref={"fingerprint": cluster["fingerprint"], "count": cluster["count"]},
                    relevance=min(1.0, 0.45 + cluster["count"] / 60),
                )
            )
        for neighbour in unhealthy_neighbours[:3]:
            evidence.append(
                EvidenceDraft(
                    kind="service_health",
                    title=f"{neighbour['name']} is {neighbour['status']}",
                    description=(
                        f"response_time_ms={neighbour['response_time_ms']}, "
                        f"error_rate={neighbour['error_rate']}"
                    ),
                    source_type="service",
                    source_ref={"service": neighbour["name"], "status": neighbour["status"]},
                    relevance=0.8,
                )
            )
        for passage in runbooks.data[:3]:
            evidence.append(
                EvidenceDraft(
                    kind="runbook",
                    title=f"{passage['document_title']} — {passage['section_title'] or 'passage'}",
                    description=passage["content"][:600],
                    source_type="knowledge_chunk",
                    source_id=None,
                    source_ref={"chunk_id": passage["chunk_id"], "score": passage["score"]},
                    relevance=min(1.0, passage["score"] + 0.2),
                )
            )
        for prior in similar.data[:2]:
            evidence.append(
                EvidenceDraft(
                    kind="similar_incident",
                    title=f"Prior incident {prior['reference']}",
                    description=prior["root_cause_summary"],
                    source_type="incident",
                    source_ref={"reference": prior["reference"]},
                    relevance=0.5,
                )
            )

        return AgentOutcome(
            summary=f"Investigation complete: {len(refined)} hypotheses, {len(signals)} signals",
            output={
                "narrative": str(merged.get("narrative") or mock_payload["narrative"])[:2000],
                "hypotheses": refined,
                "signals": merged.get("signals") if isinstance(merged.get("signals"), list) else signals,
                "correlated_services": [
                    str(value)[:120] for value in (merged.get("correlated_services") or [])
                ][:8],
                "log_level_counts": merged.get("log_level_counts") or level_counts,
                "runbook_references": [
                    str(value)[:160] for value in (merged.get("runbook_references") or [])
                ][:6],
                "llm_degraded": degraded,
            },
            evidence=evidence,
        )
