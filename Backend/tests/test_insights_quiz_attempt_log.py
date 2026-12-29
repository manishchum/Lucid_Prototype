"""Quiz attempt log: company comes from the authenticated user, never from the assessment row."""
import os
import sys
import uuid

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from services import quiz_attempt_log as qal


class _Result:
    def __init__(self, data=None):
        self.data = data


class _Table:
    def __init__(self, db, name):
        self.db, self.name, self.filters, self.payload = db, name, {}, None

    def select(self, *_):
        return self

    def eq(self, k, v):
        self.filters[k] = v
        return self

    def maybe_single(self):
        return self

    def insert(self, row):
        self.payload = row
        self.db.inserts.append((self.name, row))
        return self

    def execute(self):
        if self.name == "users":
            return _Result({"company_id": self.db.user_company})
        return _Result([])


class _DB:
    def __init__(self, user_company):
        self.user_company, self.inserts = user_company, []

    def table(self, name):
        return _Table(self, name)


def test_build_attempt_row_rounds_and_handles_zero_max():
    u, m = str(uuid.uuid4()), str(uuid.uuid4())
    row = qal.build_attempt_row(u, m, None, "module", 7, 10, True, None)
    assert row["score_pct"] == 70.0 and row["passed"] is True and row["company_id"] is None
    zero = qal.build_attempt_row(u, m, None, "module", 0, 0, None, None)
    assert zero["score_pct"] == 0.0 and zero["passed"] is None


def test_company_is_the_users_own_not_the_assessments(monkeypatch):
    own_company = str(uuid.uuid4())
    db = _DB(own_company)
    monkeypatch.setattr("utils.auth_bridge.get_service_supabase_client", lambda: db)
    ok = qal.log_quiz_attempt(str(uuid.uuid4()), str(uuid.uuid4()), str(uuid.uuid4()), "module", 8, 10, True)
    assert ok is True
    table, row = db.inserts[0]
    assert table == "quiz_attempt_log" and row["company_id"] == own_company
    # the function has no way to receive another company id
    import inspect
    assert "company_id" not in inspect.signature(qal.log_quiz_attempt).parameters


def test_logging_never_raises(monkeypatch):
    def boom():
        raise RuntimeError("db down")

    monkeypatch.setattr("utils.auth_bridge.get_service_supabase_client", boom)
    assert qal.log_quiz_attempt("u", str(uuid.uuid4()), None, None, 1, 2, None) is False
