-- Repeatable check for migration 20261229_03_content_retention.sql.
-- Run as ONE statement on a database where the migration is applied. Always ends with an exception (rollback);
-- success reads:  RETENTION_TEST_RESULT: ALL PASS
-- Needs: one user and one module. Seeds old sessions (2020) and a recent one; real data is never touched
-- because everything rolls back (and 2020 is before tracking began).
DO $t$
DECLARE
  u1 uuid; u2 uuid; c1 uuid; m1 uuid; fails text := ''; r record; n int; keep_before int;
BEGIN
  SELECT user_id, company_id INTO u1, c1 FROM public.users WHERE company_id IS NOT NULL LIMIT 1;
  SELECT user_id INTO u2 FROM public.users WHERE user_id <> u1 AND company_id IS NOT NULL LIMIT 1;
  SELECT processed_module_id INTO m1 FROM public.processed_modules LIMIT 1;
  IF u1 IS NULL OR u2 IS NULL OR m1 IS NULL THEN RAISE EXCEPTION 'SETUP: need two users and a module'; END IF;

  SELECT count(*) INTO keep_before FROM public.content_consumption_events WHERE started_at >= now() - interval '13 months';

  INSERT INTO public.content_consumption_events (session_id,user_id,company_id,processed_module_id,module_title,content_type,surface,language,started_at,watched_seconds,content_duration_seconds,max_position_seconds,progress_pct,completed) VALUES
   ('rtn-a-000001',u1,c1,m1,'Old title','podcast','web','en','2020-03-10 05:00+00',100,600,100,16.67,false),
   ('rtn-b-000002',u1,c1,m1,'Old title','podcast','web','en','2020-03-10 09:00+00',200,600,200,33.33,true),
   ('rtn-c-000003',u2,c1,m1,'Old title','podcast','web','en','2020-03-10 23:00+00',50,600,50,8.33,false),
   ('rtn-d-000004',u1,NULL,m1,NULL,'video','mobile','hinglish','2020-03-11 01:00+00',30,300,30,10,false),
   ('rtn-e-000005',u1,c1,m1,'Recent','podcast','web','en', now() - interval '2 days',77,600,77,12.8,false);

  SELECT * INTO r FROM public.insights_rollup_and_purge(13);
  IF r.rolled_rows < 2 OR r.purged_rows < 4 THEN fails := fails || format(' R1.counts=%s/%s;', r.rolled_rows, r.purged_rows); END IF;

  -- the three sessions on 2020-03-10 became one daily row: 3 sessions, 2 learners, 350 s, 1 completed
  SELECT * INTO r FROM public.content_consumption_daily d WHERE d.day='2020-03-10' AND d.processed_module_id=m1 AND d.company_id=c1 AND d.content_type='podcast';
  IF NOT (r.sessions=3 AND r.learners=2 AND r.watched_seconds=350 AND r.completed_sessions=1 AND r.module_title='Old title')
    THEN fails := fails || format(' R2.row=%s;', row_to_json(r)); END IF;
  -- a session without a company is kept under the nil uuid
  SELECT count(*) INTO n FROM public.content_consumption_daily d WHERE d.day='2020-03-11' AND d.company_id='00000000-0000-0000-0000-000000000000' AND d.content_type='video' AND d.surface='mobile' AND d.language='hinglish' AND d.sessions=1;
  IF n <> 1 THEN fails := fails || ' R3.nil_company;'; END IF;

  -- old raw rows are gone, the recent one is untouched, nothing else recent was deleted
  SELECT count(*) INTO n FROM public.content_consumption_events WHERE session_id IN ('rtn-a-000001','rtn-b-000002','rtn-c-000003','rtn-d-000004');
  IF n <> 0 THEN fails := fails || format(' R4.raw_left=%s;', n); END IF;
  SELECT count(*) INTO n FROM public.content_consumption_events WHERE session_id = 'rtn-e-000005';
  IF n <> 1 THEN fails := fails || ' R5.recent_deleted;'; END IF;
  SELECT count(*) INTO n FROM public.content_consumption_events WHERE started_at >= now() - interval '13 months';
  IF n <> keep_before + 1 THEN fails := fails || format(' R5b.recent_count=%s_vs_%s;', n, keep_before + 1); END IF;

  -- idempotent: a second run purges nothing and leaves the summary unchanged
  SELECT * INTO r FROM public.insights_rollup_and_purge(13);
  IF r.purged_rows <> 0 THEN fails := fails || format(' R6.second_purge=%s;', r.purged_rows); END IF;
  SELECT sessions INTO n FROM public.content_consumption_daily d WHERE d.day='2020-03-10' AND d.processed_module_id=m1 AND d.company_id=c1;
  IF n <> 3 THEN fails := fails || ' R6.summary_changed;'; END IF;

  -- no foreign keys: the summary survives deleting a user, module or company
  SELECT count(*) INTO n FROM pg_constraint WHERE conrelid='public.content_consumption_daily'::regclass AND contype='f';
  IF n <> 0 THEN fails := fails || ' R7.has_fk;'; END IF;

  -- bad argument
  BEGIN
    PERFORM * FROM public.insights_rollup_and_purge(0);
    fails := fails || ' R8.no_error;';
  EXCEPTION WHEN OTHERS THEN NULL;
  END;

  -- locked down: only the service role may run it or read the table
  IF has_function_privilege('anon', 'public.insights_rollup_and_purge(integer)', 'EXECUTE')
     OR has_function_privilege('authenticated', 'public.insights_rollup_and_purge(integer)', 'EXECUTE')
     OR NOT has_function_privilege('service_role', 'public.insights_rollup_and_purge(integer)', 'EXECUTE')
    THEN fails := fails || ' R9.fn_priv;'; END IF;
  IF has_table_privilege('anon', 'public.content_consumption_daily', 'SELECT') OR has_table_privilege('authenticated', 'public.content_consumption_daily', 'SELECT')
    THEN fails := fails || ' R9.table_priv;'; END IF;
  IF NOT (SELECT relrowsecurity FROM pg_class WHERE oid='public.content_consumption_daily'::regclass) THEN fails := fails || ' R9.rls;'; END IF;

  -- purged podcast seconds are kept per learner and module: u1 had 100 + 200 = 300 s, u2 had 50 s (video is not counted)
  SELECT podcast_seconds INTO n FROM public.content_listen_baseline WHERE user_id = u1 AND processed_module_id = m1;
  IF n IS DISTINCT FROM 300 THEN fails := fails || format(' R11.baseline_u1=%s;', n); END IF;
  SELECT podcast_seconds INTO n FROM public.content_listen_baseline WHERE user_id = u2 AND processed_module_id = m1;
  IF n IS DISTINCT FROM 50 THEN fails := fails || format(' R11.baseline_u2=%s;', n); END IF;
  -- the second run did not double-count
  SELECT podcast_seconds INTO n FROM public.content_listen_baseline WHERE user_id = u1 AND processed_module_id = m1;
  IF n IS DISTINCT FROM 300 THEN fails := fails || ' R11.double_counted;'; END IF;
  IF has_table_privilege('anon', 'public.content_listen_baseline', 'SELECT') OR has_table_privilege('authenticated', 'public.content_listen_baseline', 'SELECT')
    THEN fails := fails || ' R11.priv;'; END IF;

  -- a later purge ADDS to the baseline (never replaces it): another 40 s of old listening -> 340
  INSERT INTO public.content_consumption_events (session_id,user_id,company_id,processed_module_id,content_type,surface,language,started_at,watched_seconds,content_duration_seconds,max_position_seconds,progress_pct,completed) VALUES
   ('rtn-f-000006',u1,c1,m1,'podcast','web','en','2020-03-12 05:00+00',40,600,40,6.67,false);
  PERFORM * FROM public.insights_rollup_and_purge(13);
  SELECT podcast_seconds INTO n FROM public.content_listen_baseline WHERE user_id = u1 AND processed_module_id = m1;
  IF n IS DISTINCT FROM 340 THEN fails := fails || format(' R12.additive=%s;', n); END IF;

  -- the weekly job exists
  IF EXISTS (SELECT 1 FROM pg_extension WHERE extname='pg_cron') THEN
    SELECT count(*) INTO n FROM cron.job WHERE jobname='insights-rollup-purge' AND schedule='30 21 * * 0' AND command LIKE '%insights_rollup_and_purge(13)%';
    IF n <> 1 THEN fails := fails || format(' R10.cron=%s;', n); END IF;
  END IF;

  RAISE EXCEPTION 'RETENTION_TEST_RESULT: %', CASE WHEN fails = '' THEN 'ALL PASS' ELSE 'FAILURES:' || fails END;
END
$t$;
