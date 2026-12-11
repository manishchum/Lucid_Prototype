-- =============================================================================
-- Phase 2 of the auth redesign: a place for platform staff to live.
--
-- Adds companies.is_platform. At most ONE company may carry it (partial unique index). It is the hidden home
-- tenant of Lucid developers; their cross-company power never comes from this row, it comes from the DEVELOPER
-- role plus an audited act-as session (utils/act_as.py).
--
-- This migration changes NO data: it creates no company and moves no user. Creating the "Lucid Platform" company,
-- moving developer accounts into it, and hiding it from customer-facing company lists are separate, deliberate
-- steps (they change real data and every company listing), to be done once act-as is live:
--     insert into public.companies (name, is_platform, ...) values ('Lucid Platform', true, ...);
--     update public.users set company_id = <platform company id> where user_id in (<developer ids>);
-- =============================================================================

alter table public.companies
    add column if not exists is_platform boolean not null default false;

create unique index if not exists companies_single_platform_company
    on public.companies ((true))
    where is_platform;

comment on column public.companies.is_platform is
    'True for the single hidden Lucid Platform company that hosts developer accounts. Grants no access by itself.';
