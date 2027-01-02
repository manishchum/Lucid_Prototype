from __future__ import annotations

from collections import defaultdict
import logging
from typing import Any, Dict, List, Optional
from uuid import uuid4

from utils.supabase_client import supabase_admin

from evaluations.models import (
    CalibrationRecord,
    CalibrationReport,
    InteractionEvaluationResult,
)

logger = logging.getLogger(__name__)


class CalibrationService:
    """Compares DeepEval automated results with human reviewer assessments."""

    @staticmethod
    def submit_review(record: CalibrationRecord) -> CalibrationRecord:
        if not record.id:
            record.id = str(uuid4())
        if record.company_id:
            try:
                supabase_admin.table("voice_evaluation_calibrations").insert(
                    {
                        "id": record.id,
                        "company_id": record.company_id,
                        "interaction_id": record.interaction_id,
                        "evaluator_version": record.evaluator_version,
                        "reviewer_id": record.reviewer_id,
                        "metric_reviews": [m.model_dump(mode="json") for m in record.metric_reviews],
                        "overall_human_decision": record.overall_human_decision,
                        "created_at": record.created_at.isoformat(),
                    }
                ).execute()
            except Exception as exc:
                logger.debug("Skipping DB calibration insert (table may not be migrated yet): %s", exc)
        return record

    @staticmethod
    def compute_calibration_report(
        *,
        eval_results: List[InteractionEvaluationResult],
        calibration_records: List[CalibrationRecord],
        evaluator_version: str = "2.0.0",
    ) -> CalibrationReport:
        """Compute agreement, false positive/negative rates, and over/under-scoring metrics."""
        by_interaction = {r.interaction_id: r for r in eval_results}

        total_metrics = 0
        agreements = 0
        false_positives = 0  # Automated flagged FAIL, human says PASS
        false_negatives = 0  # Automated said PASS, human says FAIL
        auto_fails = 0
        auto_passes = 0

        per_metric: Dict[str, Dict[str, int]] = defaultdict(
            lambda: {
                "reviewed": 0,
                "agreements": 0,
                "false_positives": 0,
                "false_negatives": 0,
                "inconclusive_by_human": 0,
            }
        )

        reviewed_calls = 0
        call_reviewed = 0
        call_agreements = 0
        call_fp = 0
        call_fn = 0
        call_auto_fails = 0
        call_auto_passes = 0

        for cal in calibration_records:
            ev = by_interaction.get(cal.interaction_id)
            if not ev:
                continue
            reviewed_calls += 1
            metric_map = {m.metric_name: m for m in ev.metric_results}

            if cal.overall_human_decision:
                call_reviewed += 1
                auto_dec = ev.decision
                human_dec = cal.overall_human_decision
                if auto_dec == "FAIL":
                    call_auto_fails += 1
                elif auto_dec == "PASS":
                    call_auto_passes += 1

                if human_dec == auto_dec:
                    call_agreements += 1
                elif auto_dec == "FAIL" and human_dec == "PASS":
                    call_fp += 1
                elif auto_dec == "PASS" and human_dec == "FAIL":
                    call_fn += 1

            for rev in cal.metric_reviews:
                m_res = metric_map.get(rev.metric_name)
                if not m_res:
                    continue
                bucket = per_metric[rev.metric_name]
                bucket["reviewed"] += 1
                total_metrics += 1

                if rev.human_verdict == "inconclusive":
                    bucket["inconclusive_by_human"] += 1
                    if m_res.inconclusive:
                        agreements += 1
                        bucket["agreements"] += 1
                    continue

                if rev.human_verdict == "correct":
                    agreements += 1
                    bucket["agreements"] += 1
                    if m_res.passed is False:
                        auto_fails += 1
                    elif m_res.passed is True:
                        auto_passes += 1
                    continue

                # rev.human_verdict == "incorrect"
                if m_res.passed is False and rev.human_passed is True:
                    # Automated failed a good call -> False Positive failure
                    false_positives += 1
                    auto_fails += 1
                    bucket["false_positives"] += 1
                elif m_res.passed is True and rev.human_passed is False:
                    # Automated passed a bad call -> False Negative (missed defect)
                    false_negatives += 1
                    auto_passes += 1
                    bucket["false_negatives"] += 1

        if call_reviewed > 0:
            agreement_rate = round((call_agreements / call_reviewed) * 100.0, 2)
            fp_rate = round((call_fp / call_auto_fails) * 100.0, 2) if call_auto_fails else 0.0
            fn_rate = round((call_fn / call_auto_passes) * 100.0, 2) if call_auto_passes else 0.0
        else:
            agreement_rate = round((agreements / total_metrics) * 100.0, 2) if total_metrics else 0.0
            fp_rate = round((false_positives / auto_fails) * 100.0, 2) if auto_fails else 0.0
            fn_rate = round((false_negatives / auto_passes) * 100.0, 2) if auto_passes else 0.0

        over_scoring: List[str] = []
        under_scoring: List[str] = []
        per_metric_stats: Dict[str, Dict[str, Any]] = {}

        for m_name, st in per_metric.items():
            rev_count = st["reviewed"]
            agr = round((st["agreements"] / rev_count) * 100.0, 2) if rev_count else 0.0
            if st["false_negatives"] > st["false_positives"] and st["false_negatives"] >= 2:
                over_scoring.append(m_name)
            if st["false_positives"] > st["false_negatives"] and st["false_positives"] >= 2:
                under_scoring.append(m_name)
            per_metric_stats[m_name] = {
                **st,
                "agreement_rate": agr,
            }

        recommendations: List[str] = []
        if under_scoring:
            recommendations.append(
                f"Metrics under-scoring (high false positives): {', '.join(under_scoring)}. Review criteria for early-disconnect or missing-data edge cases."
            )
        if over_scoring:
            recommendations.append(
                f"Metrics over-scoring (missed defects / false negatives): {', '.join(over_scoring)}. Consider tightening rubric or deterministic checks."
            )
        if not recommendations and total_metrics > 0:
            recommendations.append("Automated evaluator aligns well with human calibration sample; keep current thresholds.")

        return CalibrationReport(
            evaluator_version=evaluator_version,
            total_reviewed_calls=reviewed_calls,
            total_reviewed_metrics=total_metrics,
            agreement_rate=agreement_rate,
            false_positive_rate=fp_rate,
            false_negative_rate=fn_rate,
            per_metric_stats=per_metric_stats,
            over_scoring_metrics=over_scoring,
            under_scoring_metrics=under_scoring,
            recommendations=recommendations,
        )
