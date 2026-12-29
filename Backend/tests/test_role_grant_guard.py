"""Role grants: never above the requester's own level; DEVELOPER only by a developer."""
import os
import sys

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import utils.db.role_grant_guard as guard


@pytest.fixture
def anyio_backend():
    return "asyncio"


class _Q:
    def __init__(self, db, table): self.db, self.table = db, table
    def select(self, *a): return self
    def eq(self, *a): return self
    def maybe_single(self): return self
    def execute(self):
        class R: pass
        r = R()
        r.data = self.db.role if self.table == "roles" else self.db.assignments
        return r


class _DB:
    def __init__(self, role, assignments): self.role, self.assignments = role, assignments
    def table(self, name): return _Q(self, name)


def _assignment(level, name="X", active=True, expires=None):
    return {"is_active": active, "expires_at": expires, "role": {"level": level, "name": name}}


def _setup(monkeypatch, role, requester_level, assignments=None):
    """requester_level -> one live assignment of that level (unless explicit assignments are given)."""
    if assignments is None:
        assignments = [_assignment(requester_level)] if requester_level else []
    monkeypatch.setattr(guard, "get_service_supabase_client", lambda: _DB(role, assignments))


REQ = "11111111-1111-4111-8111-111111111111"
TGT = "22222222-2222-4222-8222-222222222222"

DEV = {"name": "DEVELOPER", "level": 6}
SUPER = {"name": "SUPER_ADMIN", "level": 4}
ADMIN = {"name": "ADMIN", "level": 3}
MANAGER = {"name": "MANAGER", "level": 2}


@pytest.mark.anyio
@pytest.mark.parametrize("role,requester,allowed", [
    (DEV, 3, False),        # company admin cannot grant DEVELOPER
    (DEV, 4, False),        # nor can a super admin
    (DEV, 6, True),         # a developer can
    (SUPER, 3, False),      # no grant above own level
    (SUPER, 4, True),
    (ADMIN, 3, True),       # same level is fine
    (MANAGER, 3, True),
    (ADMIN, 2, False),
])
async def test_grant_matrix(monkeypatch, role, requester, allowed):
    _setup(monkeypatch, role, requester)
    ok, err = await guard.can_grant_role(REQ, "role-1", TGT)
    assert ok is allowed
    assert (err is None) == allowed


@pytest.mark.anyio
async def test_role_name_raises_level_even_if_level_column_is_low(monkeypatch):
    _setup(monkeypatch, {"name": "Developer", "level": 1}, 3)
    ok, _ = await guard.can_grant_role(REQ, "role-1", TGT)
    assert ok is False


@pytest.mark.anyio
async def test_unknown_role_missing_id_and_lookup_errors_fail_closed(monkeypatch):
    _setup(monkeypatch, None, 6)
    assert (await guard.can_grant_role(REQ, "role-1", TGT))[0] is False
    assert (await guard.can_grant_role(REQ, None, TGT))[0] is False

    def boom():
        raise RuntimeError("db down")

    monkeypatch.setattr(guard, "get_service_supabase_client", boom)
    ok, err = await guard.can_grant_role(REQ, "role-1", TGT)
    assert ok is False and "db down" not in err


@pytest.mark.anyio
async def test_assign_user_role_blocks_developer_grant_by_company_admin(monkeypatch):
    import utils.db.roles_db as roles_db

    writes = []

    class T:
        def __init__(self, name): self.name = name
        def select(self, *a): return self
        def eq(self, *a): return self
        def single(self): return self
        def maybe_single(self): return self
        def insert(self, row): writes.append(("insert", row)); return self
        def update(self, row): writes.append(("update", row)); return self
        def execute(self):
            class R: pass
            r = R()
            r.data = {"company_id": "c1"} if self.name == "users" else []
            return r

    class DB:
        def table(self, name): return T(name)

    async def perm(user_id, required): return True       # is a company admin with access
    async def access(user_id, company): return True

    monkeypatch.setattr(roles_db, "get_service_supabase_client", lambda: DB())
    monkeypatch.setattr(roles_db, "check_user_permission", perm)
    monkeypatch.setattr(roles_db, "check_company_access", access)

    async def deny(requesting_user_id, role_id, target_user_id=None): return False, "Permission denied: only a developer can grant the DEVELOPER role"
    monkeypatch.setattr("utils.db.role_grant_guard.can_grant_role", deny)

    out = await roles_db.assign_user_role("admin-1", "target-1", {"role_id": "dev-role", "scope_type": "COMPANY"})
    assert out["data"] is None and "developer" in out["error"].lower()
    assert writes == []                                   # nothing inserted or reactivated


@pytest.mark.anyio
async def test_reactivating_a_developer_assignment_is_guarded(monkeypatch):
    import utils.db.roles_db as roles_db

    writes = []

    class T:
        def __init__(self, name): self.name = name
        def select(self, *a): return self
        def eq(self, *a): return self
        def single(self): return self
        def update(self, row): writes.append(row); return self
        def execute(self):
            class R: pass
            r = R()
            if self.name == "user_role_assignments":
                r.data = {"user_id": "u1", "role_id": "dev-role"}
            else:
                r.data = {"company_id": "c1"}
            return r

    class DB:
        def table(self, name): return T(name)

    async def yes(*a, **k): return True
    monkeypatch.setattr(roles_db, "get_service_supabase_client", lambda: DB())
    monkeypatch.setattr(roles_db, "check_user_permission", yes)
    monkeypatch.setattr(roles_db, "check_company_access", yes)

    async def deny(requesting_user_id, role_id, target_user_id=None):
        assert role_id == "dev-role"
        return False, "Permission denied: only a developer can grant the DEVELOPER role"
    monkeypatch.setattr("utils.db.role_grant_guard.can_grant_role", deny)

    out = await roles_db.update_role_assignment("admin-1", "assign-1", {"is_active": True})
    assert out["data"] is None and writes == []

    # Deactivating (revoking) is never blocked by the grant guard.
    out = await roles_db.update_role_assignment("admin-1", "assign-1", {"is_active": False})
    assert out["error"] is None and writes == [{"is_active": False}]


@pytest.mark.anyio
@pytest.mark.parametrize("bad", ["true", "True", 1, "1", "yes", None.__class__.__name__])
async def test_non_boolean_is_active_cannot_bypass_the_guard(monkeypatch, bad):
    import utils.db.roles_db as roles_db

    writes = []

    class T:
        def __init__(self, name): self.name = name
        def select(self, *a): return self
        def eq(self, *a): return self
        def single(self): return self
        def update(self, row): writes.append(row); return self
        def execute(self):
            class R: pass
            r = R()
            r.data = {"user_id": "u1", "role_id": "dev-role"} if self.name == "user_role_assignments" else {"company_id": "c1"}
            return r

    class DB:
        def table(self, name): return T(name)

    async def yes(*a, **k): return True
    guard_calls = []

    async def deny(requesting_user_id, role_id, target_user_id=None):
        guard_calls.append(role_id)
        return False, "denied"

    monkeypatch.setattr(roles_db, "get_service_supabase_client", lambda: DB())
    monkeypatch.setattr(roles_db, "check_user_permission", yes)
    monkeypatch.setattr(roles_db, "check_company_access", yes)
    monkeypatch.setattr("utils.db.role_grant_guard.can_grant_role", deny)

    out = await roles_db.update_role_assignment("admin-1", "assign-1", {"is_active": bad})
    assert out["data"] is None and "boolean" in out["error"]
    assert writes == []                       # nothing written; rejected before the database


# ---- expires_at changes are grants when they extend the role ---------------

def test_expiry_extension_rules():
    from datetime import datetime, timezone
    from utils.db.roles_db import _expiry_is_extended as ext, _parse_expiry as P

    old = "2027-01-01T00:00:00+00:00"
    assert ext(P("2027-06-01T00:00:00Z"), old) is True                 # later
    assert ext(P("2026-06-01T00:00:00Z"), old) is False                # earlier (shortening)
    assert ext(None, old) is True                                      # expiry removed
    assert ext(None, None) is False                                    # no change
    assert ext(P("2027-01-01T00:00:00Z"), None) is False               # adds an expiry
    assert ext(P("2027-01-01T00:00:00Z"), "garbage") is True           # unparseable stored -> fail closed
    assert ext(P("2027-01-01T00:00:00"), "2026-12-31T00:00:00+00:00") is True   # naive treated as UTC
    # offsets are normalised: 2027-01-01T05:30+05:30 == 2027-01-01T00:00Z, so not later than itself
    assert ext(P("2027-01-01T05:30:00+05:30"), old) is False


def test_parse_expiry_canonicalises_to_utc_and_rejects_garbage():
    from utils.db.roles_db import _parse_expiry as P

    assert P("2027-01-01T05:30:00+05:30").isoformat() == "2027-01-01T00:00:00+00:00"
    assert P("2027-01-01T00:00:00").isoformat() == "2027-01-01T00:00:00+00:00"
    with pytest.raises(ValueError):
        P("not-a-date")


async def _run_update(monkeypatch, updates, stored_expiry="2027-01-01T00:00:00+00:00", guard_allows=False):
    import utils.db.roles_db as roles_db

    writes, guard_calls = [], []

    class T:
        def __init__(self, name): self.name = name
        def select(self, *a): return self
        def eq(self, *a): return self
        def single(self): return self
        def update(self, row): writes.append(row); return self
        def execute(self):
            class R: pass
            r = R()
            r.data = ({"user_id": TGT, "role_id": "dev-role", "expires_at": stored_expiry}
                      if self.name == "user_role_assignments" else {"company_id": "c1"})
            return r

    class DB:
        def table(self, name): return T(name)

    async def yes(*a, **k): return True

    async def guard(requesting_user_id, role_id, target_user_id=None):
        guard_calls.append(role_id)
        return (guard_allows, None if guard_allows else "denied")

    monkeypatch.setattr(roles_db, "get_service_supabase_client", lambda: DB())
    monkeypatch.setattr(roles_db, "check_user_permission", yes)
    monkeypatch.setattr(roles_db, "check_company_access", yes)
    monkeypatch.setattr("utils.db.role_grant_guard.can_grant_role", guard)
    out = await roles_db.update_role_assignment(REQ, "assign-1", updates)
    return out, writes, guard_calls


@pytest.mark.anyio
async def test_extending_or_clearing_expiry_runs_the_guard(monkeypatch):
    for new in ("2028-01-01T00:00:00Z", None, ""):
        out, writes, calls = await _run_update(monkeypatch, {"expires_at": new})
        assert out["data"] is None and writes == [] and calls == ["dev-role"], new


@pytest.mark.anyio
async def test_unparseable_expiry_is_rejected_before_anything_else(monkeypatch):
    for bad in ("garbage", "2027-13-45", "tomorrow", 12345678901234567890):
        out, writes, calls = await _run_update(monkeypatch, {"expires_at": bad})
        assert out["data"] is None and "ISO-8601" in out["error"] and writes == [] and calls == [], bad


@pytest.mark.anyio
async def test_database_receives_the_canonical_utc_value_that_was_compared(monkeypatch):
    # shortening (+05:30 offset) needs no guard, and what is written is the UTC form we compared
    out, writes, calls = await _run_update(monkeypatch, {"expires_at": "2026-06-01T05:30:00+05:30"})
    assert out["error"] is None and calls == []
    assert writes == [{"expires_at": "2026-06-01T00:00:00+00:00"}]
    # naive input is stored as explicit UTC, never left for the database to interpret
    out, writes, calls = await _run_update(monkeypatch, {"expires_at": "2026-06-01T00:00:00"})
    assert writes == [{"expires_at": "2026-06-01T00:00:00+00:00"}]


@pytest.mark.anyio
async def test_shortening_expiry_and_notes_do_not_need_the_guard(monkeypatch):
    out, writes, calls = await _run_update(monkeypatch, {"expires_at": "2026-06-01T00:00:00Z"})
    assert out["error"] is None and calls == [] and writes == [{"expires_at": "2026-06-01T00:00:00+00:00"}]
    out, writes, calls = await _run_update(monkeypatch, {"notes": "hello"})
    assert out["error"] is None and calls == []


@pytest.mark.anyio
async def test_extending_expiry_is_allowed_when_the_guard_allows(monkeypatch):
    out, writes, calls = await _run_update(monkeypatch, {"expires_at": "2028-01-01T00:00:00Z"}, guard_allows=True)
    assert out["error"] is None and calls == ["dev-role"] and len(writes) == 1


# ---- expired / inactive requester roles must not be honoured ----------------

@pytest.mark.anyio
async def test_expired_inactive_and_garbage_expiry_roles_do_not_count(monkeypatch):
    for asg in (
        [_assignment(6, "DEVELOPER", expires="2020-01-01T00:00:00Z")],      # expired
        [_assignment(6, "DEVELOPER", active=False)],                         # revoked
        [_assignment(6, "DEVELOPER", expires="not-a-date")],                 # unparseable -> expired
    ):
        _setup(monkeypatch, DEV, 0, assignments=asg)
        ok, _ = await guard.can_grant_role(REQ, "role-1", TGT)
        assert ok is False, asg


@pytest.mark.anyio
async def test_live_future_expiry_and_highest_level_wins(monkeypatch):
    _setup(monkeypatch, DEV, 0, assignments=[
        _assignment(3, "ADMIN"),
        _assignment(6, "DEVELOPER", expires="2099-01-01T00:00:00Z"),
        _assignment(6, "DEVELOPER", expires="2020-01-01T00:00:00Z"),
    ])
    ok, _ = await guard.can_grant_role(REQ, "role-1", TGT)
    assert ok is True


@pytest.mark.anyio
async def test_requester_with_no_roles_cannot_grant_anything(monkeypatch):
    _setup(monkeypatch, MANAGER, 0, assignments=[])
    assert (await guard.can_grant_role(REQ, "role-1", TGT))[0] is False


# ---- nobody extends or reactivates their own assignment ---------------------

@pytest.mark.anyio
async def test_cannot_extend_or_reactivate_own_assignment(monkeypatch):
    # target user_id in the stored assignment is "u1"; the requester is also "u1"
    import utils.db.roles_db as roles_db

    writes = []

    class T:
        def __init__(self, name): self.name = name
        def select(self, *a): return self
        def eq(self, *a): return self
        def single(self): return self
        def update(self, row): writes.append(row); return self
        def execute(self):
            class R: pass
            r = R()
            r.data = ({"user_id": REQ, "role_id": "dev-role", "expires_at": "2027-01-01T00:00:00+00:00"}
                      if self.name == "user_role_assignments" else {"company_id": "c1"})
            return r

    class DB:
        def table(self, name): return T(name)

    async def yes(*a, **k): return True
    async def allow(*a, **k): return True, None
    monkeypatch.setattr(roles_db, "get_service_supabase_client", lambda: DB())
    monkeypatch.setattr(roles_db, "check_user_permission", yes)
    monkeypatch.setattr(roles_db, "check_company_access", yes)
    monkeypatch.setattr("utils.db.role_grant_guard.can_grant_role", allow)   # guard would allow...

    for upd in ({"expires_at": "2028-01-01T00:00:00Z"}, {"expires_at": None}, {"is_active": True}):
        out = await roles_db.update_role_assignment(REQ, "assign-1", upd)    # ...but it is their own
        assert out["data"] is None and "your own" in out["error"], upd
    assert writes == []

    # shortening their own expiry is fine, and extending someone else's is allowed by the guard
    out = await roles_db.update_role_assignment(REQ, "assign-1", {"expires_at": "2026-06-01T00:00:00Z"})
    assert out["error"] is None
    out = await roles_db.update_role_assignment(TGT, "assign-1", {"expires_at": "2028-01-01T00:00:00Z"})
    assert out["error"] is None


# ---- nobody grants a role to themselves --------------------------------------

@pytest.mark.anyio
async def test_self_grant_is_denied_even_when_the_level_allows_it(monkeypatch):
    _setup(monkeypatch, ADMIN, 4)                      # a level-4 requester may grant ADMIN to others
    assert (await guard.can_grant_role(REQ, "role-1", TGT))[0] is True
    ok, err = await guard.can_grant_role(REQ, "role-1", REQ)
    assert ok is False and "yourself" in err


@pytest.mark.anyio
@pytest.mark.parametrize("variant", [
    "11111111-1111-4111-8111-111111111111".upper(),               # case
    "11111111111141118111111111111111",                           # no hyphens
    "{11111111-1111-4111-8111-111111111111}",                   # braces
    "urn:uuid:11111111-1111-4111-8111-111111111111",              # urn form
    "  11111111-1111-4111-8111-111111111111  ",                   # whitespace
])
async def test_self_grant_cannot_hide_behind_uuid_formatting(monkeypatch, variant):
    _setup(monkeypatch, ADMIN, 4)
    ok, err = await guard.can_grant_role(REQ, "role-1", variant)
    assert ok is False and "yourself" in err


@pytest.mark.anyio
@pytest.mark.parametrize("bad", ["", "nope", "u1", None, 123])
async def test_invalid_ids_fail_closed(monkeypatch, bad):
    _setup(monkeypatch, ADMIN, 4)
    assert (await guard.can_grant_role(REQ, "role-1", bad))[0] is False
    assert (await guard.can_grant_role(bad, "role-1", TGT))[0] is False


def test_same_or_invalid_user_helper():
    assert guard.same_or_invalid_user(REQ, TGT) is False
    assert guard.same_or_invalid_user(REQ, REQ.upper()) is True
    assert guard.same_or_invalid_user(REQ, "garbage") is True


def test_target_is_a_required_argument():
    import inspect
    assert inspect.signature(guard.can_grant_role).parameters["target_user_id"].default is inspect.Parameter.empty


@pytest.mark.anyio
async def test_assign_user_role_passes_the_target_to_the_guard_on_both_paths(monkeypatch):
    import utils.db.roles_db as roles_db
    import utils.db_operations as ops

    seen = []

    async def spy(requesting_user_id, role_id, target_user_id=None):
        seen.append((requesting_user_id, role_id, target_user_id))
        return False, "denied"

    async def yes(*a, **k): return True

    class T:
        def __init__(self, name): self.name = name
        def select(self, *a): return self
        def eq(self, *a): return self
        def single(self): return self
        def execute(self):
            class R: pass
            r = R(); r.data = {"company_id": "c1"}; return r

    class DB:
        def table(self, name): return T(name)

    monkeypatch.setattr("utils.db.role_grant_guard.can_grant_role", spy)
    for mod in (roles_db, ops):
        monkeypatch.setattr(mod, "check_user_permission", yes)
        monkeypatch.setattr(mod, "check_company_access", yes)
    monkeypatch.setattr(roles_db, "get_service_supabase_client", lambda: DB())
    monkeypatch.setattr(ops, "supabase", DB())

    r1 = await roles_db.assign_user_role("u1", "u1", {"role_id": "r", "scope_type": "COMPANY"})
    r2 = await ops.assign_user_role("u1", "u1", {"role_id": "r", "scope_type": "COMPANY"})
    assert r1["data"] is None and r2["data"] is None
    assert seen == [("u1", "r", "u1"), ("u1", "r", "u1")]
