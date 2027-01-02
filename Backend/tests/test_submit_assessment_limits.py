"""
Submit assessment: the score is always saved, the rate limit only restricts AI feedback,
and a repeat submission returns the saved result.
"""
import asyncio
import json
import os
import sys
import uuid

import pytest
from fastapi import HTTPException

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from submit_assessment import route  # noqa: E402

USER = str(uuid.uuid4())
ASSESSMENT = str(uuid.uuid4())
QUESTIONS = [
    {"question": "q1", "options": ["a", "b"], "correctIndex": 0},
    {"question": "q2", "options": ["a", "b"], "correctIndex": 1},
]


class _Result:
    def __init__(self, data=None):
        self.data = data
        self.error = None


class _Query:
    def __init__(self, db, table):
        self.db, self.table_name, self.op, self.payload = db, table, "select", None

    def select(self, *_):
        return self

    def eq(self, *_):
        return self

    def single(self):
        return self

    def maybe_single(self):
        return self

    def limit(self, *_):
        return self

    def order(self, *_, **__):
        return self

    def upsert(self, row, ignore_duplicates=False, **_):
        self.op, self.payload, self.ignore_duplicates = "upsert", row, ignore_duplicates
        return self

    def is_(self, *_):
        self.only_unanswered = True
        return self

    def update(self, row):
        self.op, self.payload = "update", row
        return self

    def execute(self):
        if self.table_name == "assessments":
            return _Result({"questions": QUESTIONS, "type": "module", "processed_module_id": None, "company_id": "c"})
        if self.op == "select":
            if self.db.hidden_lookups:  # a concurrent request has not written yet
                self.db.hidden_lookups -= 1
                return _Result(None)
            return _Result(self.db.saved)
        if self.op == "upsert" and self.ignore_duplicates and self.db.saved:
            return _Result([])
        if getattr(self, "only_unanswered", False) and (not self.db.saved or self.db.saved["answers"] is not None):
            return _Result([])
        self.db.events.append((self.op, self.table_name, self.payload))
        if self.op == "upsert" or getattr(self, "only_unanswered", False):
            return _Result([{"employee_assessment_id": "ea-1", **self.payload}])
        return _Result([])


class _DB:
    def __init__(self, saved=None, hidden_lookups=0):
        self.saved, self.events, self.hidden_lookups = saved, [], hidden_lookups

    def table(self, name):
        return _Query(self, name)


class _Request:
    async def json(self):
        return {"user_id": USER, "assessment_id": ASSESSMENT, "answers": ["a", "a"]}


class _Auth:
    claims = {"sub": "x"}
    user_id = USER


def _run(monkeypatch, db, blocked=(), ai_fails=False):
    """Run the route with fakes. `blocked` names the rate limit keys that are exhausted."""

    async def limit(user_id, endpoint, **_):
        db.events.append(("limit", endpoint, None))
        if endpoint in blocked:
            raise HTTPException(status_code=429, detail="Rate limit exceeded.")

    async def execute(_request):
        db.events.append(("ai", None, None))
        if ai_fails:
            raise RuntimeError("model down")
        return type("R", (), {"content": "AI says well done"})()

    monkeypatch.setattr(route, "get_request_auth_required_from_request", lambda _r: _Auth())
    monkeypatch.setattr(route, "get_service_supabase_client", lambda: db)
    monkeypatch.setattr(route, "check_rate_limit", limit)
    monkeypatch.setattr(route.AI, "execute", execute)
    monkeypatch.setattr(route, "AIRequest", lambda **kw: kw)
    monkeypatch.setattr("utils.redis_client.invalidate_user_caches", lambda _u: None)
    response = asyncio.run(route.POST(_Request()))
    return response.status_code, json.loads(response.body)


def _kinds(db):
    return [e[0] for e in db.events]


def test_score_is_saved_before_ai_feedback_then_feedback_is_added(monkeypatch):
    db = _DB()
    status, body = _run(monkeypatch, db)
    assert status == 200 and body["score"] == 1 and body["feedback"] == "AI says well done"
    assert _kinds(db).index("upsert") < _kinds(db).index("ai")
    assert ("update", "employee_assessments", {"feedback": "AI says well done"}) in db.events


def test_over_the_ai_limit_still_saves_the_score_with_standard_feedback(monkeypatch):
    db = _DB()
    status, body = _run(monkeypatch, db, blocked=("gpt-feedback",))
    assert status == 200 and body["score"] == 1
    assert "You scored 50%" in body["feedback"]
    assert "upsert" in _kinds(db) and "ai" not in _kinds(db)


def test_ai_failure_keeps_standard_feedback(monkeypatch):
    db = _DB()
    status, body = _run(monkeypatch, db, ai_fails=True)
    assert status == 200 and "You scored 50%" in body["feedback"]
    saved = [e for e in db.events if e[0] == "upsert"][0][2]
    assert saved["score"] == 1 and "You scored 50%" in saved["feedback"]


@pytest.mark.parametrize("stored_answers", [["b", "b"], json.dumps(["b", "b"])])
def test_repeat_submission_returns_the_saved_result(monkeypatch, stored_answers):
    saved = {"employee_assessment_id": "ea-0", "answers": stored_answers, "feedback": "first feedback"}
    db = _DB(saved=saved)
    status, body = _run(monkeypatch, db)
    # the request sends ["a","a"]; the saved ["b","b"] must be what comes back
    assert status == 200 and body["employee_assessment_id"] == "ea-0"
    assert body["feedback"] == "first feedback"
    assert body["score"] == 1  # this row has no stored grade, so the saved ["b","b"] is graded
    assert not {"upsert", "update", "ai"} & set(_kinds(db))
    assert ("limit", "gpt-feedback", None) not in db.events


def _saved_row(**overrides):
    # answered ["b","b"]: q1 wrong, q2 right
    row = {"employee_assessment_id": "ea-0", "answers": json.dumps(["b", "b"]), "score": 1, "max_score": 2,
           "feedback": "first feedback",
           "question_feedback": json.dumps(['Incorrect. The correct answer is: "a". You answered: "b".',
                                            "Correct! Well done."])}
    return {**row, **overrides}


def test_losing_a_concurrent_first_submission_returns_the_winner(monkeypatch):
    db = _DB(saved=_saved_row(), hidden_lookups=1)
    status, body = _run(monkeypatch, db)
    assert status == 200 and body["employee_assessment_id"] == "ea-0" and body["feedback"] == "first feedback"
    assert not {"upsert", "update", "ai"} & set(_kinds(db))


def test_retry_never_rebuilds_the_attempt_from_todays_questions(monkeypatch):
    # editing a correctly answered question leaves the grade and feedback identical
    edited = [QUESTIONS[0], dict(QUESTIONS[1], question="edited after the attempt")]
    monkeypatch.setattr(sys.modules[__name__], "QUESTIONS", edited)
    status, body = _run(monkeypatch, _DB(saved=_saved_row()))
    assert status == 200 and body["score"] == 1 and body["correctAnswers"] is None
    assert body["questionFeedback"] == json.loads(_saved_row()["question_feedback"])


def test_retry_after_the_quiz_changed_returns_the_stored_grade(monkeypatch):
    old = _saved_row(score=3, max_score=3, question_feedback=json.dumps(["Correct! Well done."] * 3))
    status, body = _run(monkeypatch, _DB(saved=old))
    assert status == 200 and (body["score"], body["maxScore"], body["percentage"]) == (3, 3, 100)
    assert body["questionFeedback"] == ["Correct! Well done."] * 3
    assert body["correctAnswers"] is None


def test_a_row_without_answers_is_filled_once(monkeypatch):
    db = _DB(saved={"employee_assessment_id": "ea-0", "answers": None})
    status, body = _run(monkeypatch, db)
    assert status == 200 and body["score"] == 1 and "update" in _kinds(db) and "ai" in _kinds(db)


def test_abuse_guard_rejects_a_flood(monkeypatch):
    db = _DB()
    status, _ = _run(monkeypatch, db, blocked=("submit-assessment",))
    assert status == 429 and "upsert" not in _kinds(db)
