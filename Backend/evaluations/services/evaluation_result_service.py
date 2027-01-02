from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any, Dict, List, Optional, Set

from evaluations.models import EvaluationRunSummary, FailureFinding, InteractionEvaluationResult


class EvaluationResultService:
    """Aggregates individual InteractionEvaluationResult records into actionable root-cause reports."""

    @staticmethod
    def summarize(
        results: List[InteractionEvaluationResult],
        run_id: Optional[str] = None,
        evaluator_version: str = "2.0.0",
        active_metric_names: Optional[Set[str]] = None,
    ) -> EvaluationRunSummary:
        total = len(results)
        completed = sum(1 for r in results if r.status == "completed")
        failed_eval = sum(1 for r in results if r.status == "failed")
        inconclusive = sum(1 for r in results if r.decision == "INCONCLUSIVE")
        review_required = sum(1 for r in results if r.decision == "REVIEW_REQUIRED")
        passed = sum(1 for r in results if r.decision == "PASS")
        failed = sum(1 for r in results if r.decision == "FAIL")

        metric_scores: Dict[str, List[float]] = defaultdict(list)
        metric_confs: Dict[str, List[float]] = defaultdict(list)
        metric_failures: Counter[str] = Counter()
        metric_inconclusive: Counter[str] = Counter()
        metric_fail_reasons: Dict[str, List[str]] = defaultdict(list)
        det_failures: Counter[str] = Counter()
        skipped_q_freq: Counter[str] = Counter()
        guardrail_violations: List[Dict[str, Any]] = []

        # Finding & root-cause aggregation
        finding_groups: Dict[str, Dict[str, Any]] = {}
        attribution_buckets: Dict[str, Dict[str, Dict[str, Any]]] = defaultdict(dict)

        by_agent: Dict[str, Dict[str, Any]] = {}
        by_campaign: Dict[str, Dict[str, Any]] = {}

        for r in results:
            for m in r.metric_results:
                if m.inconclusive:
                    metric_inconclusive[m.metric_name] += 1
                else:
                    if m.score is not None:
                        metric_scores[m.metric_name].append(float(m.score))
                    metric_confs[m.metric_name].append(float(m.confidence))
                if m.passed is False:
                    metric_failures[m.metric_name] += 1
                    if m.reason:
                        metric_fail_reasons[m.metric_name].append(m.reason[:180])
                if m.metric_name == "guardrail_compliance" and m.passed is False:
                    guardrail_violations.append(
                        {
                            "interaction_id": r.interaction_id,
                            "agent_id": r.agent_id,
                            "campaign_id": r.campaign_id,
                            "score": m.score,
                            "reason": m.reason,
                            "evidence": m.evidence,
                        }
                    )

            for d in r.deterministic_checks:
                if not d.passed:
                    det_failures[d.check_name] += 1

            for q in r.skipped_questions:
                skipped_q_freq[q] += 1

            for f in r.findings:
                g_key = f"{f.failure_category}:{f.failure_subcategory}"
                grp = finding_groups.setdefault(
                    g_key,
                    {
                        "issue": f.failure_subcategory,
                        "category": f.failure_category,
                        "severity": f.severity,
                        "affected_calls": 0,
                        "interaction_ids": [],
                        "affected_agents": set(),
                        "affected_campaigns": set(),
                        "sample_evidence": [],
                        "recommended_action": f.recommended_action,
                        "attribution": f.attribution,
                        "confidences": [],
                    },
                )
                grp["affected_calls"] += 1
                grp["interaction_ids"].append(r.interaction_id)
                if r.agent_id:
                    grp["affected_agents"].add(r.agent_id)
                if r.campaign_id:
                    grp["affected_campaigns"].add(r.campaign_id)
                grp["confidences"].append(f.confidence)
                if f.transcript_evidence and len(grp["sample_evidence"]) < 3:
                    grp["sample_evidence"].append(f.transcript_evidence[0])

                attr_bucket = attribution_buckets[f.attribution].setdefault(
                    g_key,
                    {
                        "issue": f.failure_subcategory,
                        "category": f.failure_category,
                        "count": 0,
                        "confidences": [],
                        "root_cause": f.root_cause,
                        "recommended_action": f.recommended_action,
                    },
                )
                attr_bucket["count"] += 1
                attr_bucket["confidences"].append(f.confidence)

            ag_key = r.agent_id or "unknown"
            ag_bucket = by_agent.setdefault(
                ag_key,
                {"agent_name": r.agent_name or ag_key, "total": 0, "passed": 0, "failed": 0, "inconclusive": 0, "review_required": 0},
            )
            ag_bucket["total"] += 1
            if r.decision == "PASS":
                ag_bucket["passed"] += 1
            elif r.decision == "FAIL":
                ag_bucket["failed"] += 1
            elif r.decision == "REVIEW_REQUIRED":
                ag_bucket["review_required"] += 1
            else:
                ag_bucket["inconclusive"] += 1

            camp_key = r.campaign_id or "none"
            camp_bucket = by_campaign.setdefault(
                camp_key,
                {"campaign_name": r.campaign_name or camp_key, "total": 0, "passed": 0, "failed": 0, "inconclusive": 0, "review_required": 0},
            )
            camp_bucket["total"] += 1
            if r.decision == "PASS":
                camp_bucket["passed"] += 1
            elif r.decision == "FAIL":
                camp_bucket["failed"] += 1
            elif r.decision == "REVIEW_REQUIRED":
                camp_bucket["review_required"] += 1
            else:
                camp_bucket["inconclusive"] += 1

        all_metric_names = set(metric_scores.keys()) | set(metric_inconclusive.keys()) | set(metric_failures.keys())
        if active_metric_names is not None:
            all_metric_names = all_metric_names & active_metric_names
        metric_averages = {
            k: round(sum(vals) / len(vals), 4)
            for k, vals in metric_scores.items()
            if vals and (active_metric_names is None or k in active_metric_names)
        }
        metric_performance: Dict[str, Dict[str, Any]] = {}
        for m_name in sorted(all_metric_names):
            scores = metric_scores.get(m_name, [])
            confs = metric_confs.get(m_name, [])
            metric_performance[m_name] = {
                "average_score": round(sum(scores) / len(scores), 4) if scores else None,
                "failure_count": metric_failures.get(m_name, 0),
                "inconclusive_count": metric_inconclusive.get(m_name, 0),
                "average_confidence": round(sum(confs) / len(confs), 3) if confs else None,
                "common_failure_reasons": metric_fail_reasons.get(m_name, [])[:3],
            }

        recurring_issues: List[Dict[str, Any]] = []
        critical_findings: List[Dict[str, Any]] = []
        for grp in sorted(finding_groups.values(), key=lambda x: x["affected_calls"], reverse=True):
            avg_conf = round(sum(grp["confidences"]) / len(grp["confidences"]), 3) if grp["confidences"] else 0.0
            entry = {
                "issue": grp["issue"],
                "category": grp["category"],
                "severity": grp["severity"],
                "affected_calls": grp["affected_calls"],
                "affected_agents": sorted(grp["affected_agents"]),
                "affected_campaigns": sorted(grp["affected_campaigns"]),
                "evidence": grp["sample_evidence"],
                "attribution": grp["attribution"],
                "attribution_confidence": avg_conf,
                "recommended_action": grp["recommended_action"],
            }
            recurring_issues.append(entry)
            if grp["severity"] in ("critical", "high"):
                critical_findings.append(entry)

        root_cause_analysis: Dict[str, List[Dict[str, Any]]] = {}
        for attr, items in attribution_buckets.items():
            formatted = []
            for item in sorted(items.values(), key=lambda x: x["count"], reverse=True):
                avg_c = round(sum(item["confidences"]) / len(item["confidences"]), 3) if item["confidences"] else 0.0
                formatted.append(
                    {
                        "issue": item["issue"],
                        "category": item["category"],
                        "frequency": item["count"],
                        "attribution_confidence": avg_c,
                        "status": "confirmed" if avg_c >= 0.8 else "hypothesis",
                        "root_cause": item["root_cause"],
                        "recommended_action": item["recommended_action"],
                    }
                )
            root_cause_analysis[attr] = formatted

        # Exclude INCONCLUSIVE and REVIEW_REQUIRED from pass_rate denominator
        evaluable = passed + failed
        pass_rate = round((passed / evaluable) * 100.0, 2) if evaluable > 0 else 0.0

        return EvaluationRunSummary(
            run_id=run_id,
            evaluator_version=evaluator_version,
            total_calls=total,
            completed_calls=completed,
            failed_evaluation_calls=failed_eval,
            inconclusive_calls=inconclusive,
            review_required_calls=review_required,
            passed_calls=passed,
            failed_calls=failed,
            pass_rate=pass_rate,
            metric_averages=metric_averages,
            metric_performance=metric_performance,
            metric_failure_counts=dict(metric_failures.most_common()),
            deterministic_failure_counts=dict(det_failures.most_common()),
            critical_guardrail_violations=guardrail_violations,
            critical_findings=critical_findings,
            root_cause_analysis=root_cause_analysis,
            recurring_issues=recurring_issues,
            skipped_questions_frequency=dict(skipped_q_freq.most_common()),
            by_agent=by_agent,
            by_campaign=by_campaign,
        )
