-- =============================================================================
-- Phase 3a of the auth redesign: one-time passwords and a forced first change.
--
-- users.must_change_password       true while the user still holds a server-issued one-time password.
--                                  While true (and AUTH_ONE_TIME_PASSWORD=true on the backend) every API call except
--                                  the change-password endpoint is answered 403 PASSWORD_CHANGE_REQUIRED.
-- users.temp_password_expires_at   when the one-time password stops being usable (72 h by default). After that the
--                                  user gets 403 PASSWORD_EXPIRED until an administrator resends a new one.
--
-- Additive and nullable/defaulted: nothing in the current backend reads these columns, and existing users are
-- NOT flagged (false / null), so applying this changes no behaviour by itself.
-- Apply to lucid-dev first; production is the owner's step.
-- =============================================================================

alter table public.users
    add column if not exists must_change_password boolean not null default false,
    add column if not exists temp_password_expires_at timestamptz;

comment on column public.users.must_change_password is
    'True while the user holds a server-issued one-time password and must set their own before using the API.';
comment on column public.users.temp_password_expires_at is
    'Expiry of the one-time password; null when none is outstanding.';
