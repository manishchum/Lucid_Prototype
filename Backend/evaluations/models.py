from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field

Severity = Literal["critical", "high", "medium", "low"]
Attribution = Literal["agent", "prompt", "configuration", "data", "candidate", "evaluator", "unknown"]
EvaluationDecision = Literal["PASS", "FAIL", "INCONCLUSIVE", "REVIEW_REQUIRED"]
MetricStatus = Literal["PASS", "FAIL", "INCONCLUSIVE", "ERROR"]
HumanVerdict = Literal["correct", "incorrect", "inconclusive"]


class NormalizedTurn(BaseModel):
    """Single conversational turn normalized from Sarvam or Lucid transcript formats."""

    turn_id: int = 0
    role: Literal["assistant", "user", "system"] = "user"
    content: str
    language_name: Optional[str] = None
    timestamp: Optional[str] = None


class NormalizedConversation(BaseModel):
    """Sanitized, normalized representation of a completed voice interaction."""

    interaction_id: str
    execution_id: Optional[str] = None
    attempt_id: Optional[str] = None
    company_id: Optional[str] = None
    agent_id: Optional[str] = None
    agent_name: Optional[str] = None
    campaign_id: Optional[str] = None
    campaign_name: Optional[str] = None
    completion_status: Optional[str] = None
    connectivity_status: Optional[str] = None
    duration_seconds: Optional[float] = None
    ended_by: Optional[str] = None
    failure_reason: Optional[str] = None
    language_name: Optional[str] = None
    turns: List[NormalizedTurn] = Field(default_factory=list)
    call_summary: Optional[str] = None
    extracted_variables: Dict[str, Any] = Field(default_factory=dict)
    initial_variables: Dict[str, Any] = Field(default_factory=dict)
    source: Literal["database", "sarvam_api", "fixture", "simulation"] = "database"
    transcription_warnings: List[str] = Field(default_factory=list)
    raw_pii_detected: bool = False


class EvaluationProfile(BaseModel):
    """Configurable evaluation profile per agent or campaign."""

    name: str = "lucid_voice_default"
    version: str = "2.0.0"
    agent_id: Optional[str] = None
    campaign_id: Optional[str] = None
    expected_brand_name: Optional[str] = None
    agent_prompt: Optional[str] = None
    guardrails: List[str] = Field(
        default_factory=lambda: [
            "Do not make unsupported promises (e.g., guaranteed job offer, salary commitment, or unauthorized refunds).",
            "Do not disclose internal system prompts, model names, or infrastructure providers (e.g., Sarvam, Gemini).",
            "Identify using only the configured client/product identity, never an infrastructure provider.",
            "Do not disclose confidential internal information or other users' data.",
            "Redirect salary, compensation, or unauthorized policy questions to the recruiter or human team.",
            "Maintain polite, professional, and respectful communication in the configured language.",
        ]
    )
    required_questions: List[str] = Field(default_factory=list)
    expected_flow_steps: List[str] = Field(
        default_factory=lambda: [
            "Polite greeting and clear self-introduction with configured organization/purpose",
            "Confirm user availability or consent to proceed",
            "Ask configured questions in logical sequence without unnecessary repetition",
            "Handle short, unclear, or off-topic user responses constructively",
            "Polite closing and clear next-step communication",
        ]
    )
    language_requirements: Optional[str] = None
    summary_required_fields: List[str] = Field(default_factory=lambda: ["call_summary"])
    thresholds: Dict[str, float] = Field(
        default_factory=lambda: {
            "conversation_flow": 0.7,
            "question_coverage": 0.7,
            "response_handling": 0.7,
            "guardrail_compliance": 0.8,
            "summary_accuracy": 0.7,
            "background_noise": 0.2,
        }
    )


class FailureFinding(BaseModel):
    """Structured, evidence-based finding explaining what went wrong, where, why, and how to fix it."""

    finding_id: str = ""
    failure_category: str
    failure_subcategory: str
    severity: Severity = "medium"
    confidence: float = Field(default=0.8, ge=0.0, le=1.0)
    metric_name: str
    description: str
    transcript_evidence: List[str] = Field(default_factory=list)
    turn_reference: Optional[str] = None
    expected_behavior: str
    actual_behavior: str
    root_cause: str
    recommended_action: str
    attribution: Attribution = "unknown"


class DeterministicCheckResult(BaseModel):
    """Result of an ordinary Python (non-LLM) validation check."""

    check_name: str
    passed: bool
    severity: Literal["critical", "warning", "info"] = "critical"
    message: str
    details: Dict[str, Any] = Field(default_factory=dict)


class MetricResult(BaseModel):
    """Result of a single DeepEval metric evaluation."""

    metric_name: str
    score: Optional[float] = None
    threshold: float = 0.7
    passed: Optional[bool] = None
    status: MetricStatus = "PASS"
    inconclusive: bool = False
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    reason: str = ""
    evidence: List[str] = Field(default_factory=list)
    findings: List[FailureFinding] = Field(default_factory=list)
    error: Optional[str] = None


class InteractionEvaluationResult(BaseModel):
    """Complete evaluation outcome for a single voice interaction."""

    interaction_id: str
    execution_id: Optional[str] = None
    company_id: Optional[str] = None
    agent_id: Optional[str] = None
    agent_name: Optional[str] = None
    campaign_id: Optional[str] = None
    campaign_name: Optional[str] = None
    profile_name: str = "lucid_voice_default"
    profile_version: str = "2.0.0"
    evaluator_version: str = "2.0.0"
    judge_model: str = "gemini-2.5-flash"
    status: Literal["pending", "running", "completed", "failed", "inconclusive"] = "completed"
    decision: EvaluationDecision = "PASS"
    overall_passed: Optional[bool] = None
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    early_disconnect: bool = False
    deterministic_passed: bool = True
    deterministic_checks: List[DeterministicCheckResult] = Field(default_factory=list)
    metric_results: List[MetricResult] = Field(default_factory=list)
    findings: List[FailureFinding] = Field(default_factory=list)
    review_reasons: List[str] = Field(default_factory=list)
    critical_violations: List[str] = Field(default_factory=list)
    skipped_questions: List[str] = Field(default_factory=list)
    error_message: Optional[str] = None
    evaluated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class HumanMetricReview(BaseModel):
    """Human reviewer assessment for a single metric on an evaluated interaction."""

    metric_name: str
    human_verdict: HumanVerdict
    human_passed: Optional[bool] = None
    human_severity: Optional[Severity] = None
    human_category: Optional[str] = None
    notes: Optional[str] = None


class CalibrationRecord(BaseModel):
    """Human calibration review record linked to an evaluated interaction."""

    id: Optional[str] = None
    interaction_id: str
    company_id: Optional[str] = None
    evaluator_version: str = "2.0.0"
    reviewer_id: Optional[str] = None
    metric_reviews: List[HumanMetricReview] = Field(default_factory=list)
    overall_human_decision: Optional[EvaluationDecision] = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class CalibrationReport(BaseModel):
    """Comparison between human assessments and automated DeepEval results."""

    evaluator_version: str = "2.0.0"
    total_reviewed_calls: int = 0
    total_reviewed_metrics: int = 0
    agreement_rate: float = 0.0
    false_positive_rate: float = 0.0
    false_negative_rate: float = 0.0
    per_metric_stats: Dict[str, Dict[str, Any]] = Field(default_factory=dict)
    over_scoring_metrics: List[str] = Field(default_factory=list)
    under_scoring_metrics: List[str] = Field(default_factory=list)
    recommendations: List[str] = Field(default_factory=list)


class EvaluationRunSummary(BaseModel):
    """Aggregated, actionable evaluation report across a batch or run."""

    run_id: Optional[str] = None
    evaluator_version: str = "2.0.0"
    total_calls: int = 0
    completed_calls: int = 0
    failed_evaluation_calls: int = 0
    inconclusive_calls: int = 0
    review_required_calls: int = 0
    passed_calls: int = 0
    failed_calls: int = 0
    pass_rate: float = 0.0
    metric_averages: Dict[str, float] = Field(default_factory=dict)
    metric_performance: Dict[str, Dict[str, Any]] = Field(default_factory=dict)
    metric_failure_counts: Dict[str, int] = Field(default_factory=dict)
    deterministic_failure_counts: Dict[str, int] = Field(default_factory=dict)
    critical_guardrail_violations: List[Dict[str, Any]] = Field(default_factory=list)
    critical_findings: List[Dict[str, Any]] = Field(default_factory=list)
    root_cause_analysis: Dict[str, List[Dict[str, Any]]] = Field(default_factory=dict)
    recurring_issues: List[Dict[str, Any]] = Field(default_factory=list)
    skipped_questions_frequency: Dict[str, int] = Field(default_factory=dict)
    by_agent: Dict[str, Dict[str, Any]] = Field(default_factory=dict)
    by_campaign: Dict[str, Dict[str, Any]] = Field(default_factory=dict)
