-- Repeatable check for the insights_v2_* functions (migration 20261229_01_insights_v2.sql).
--
-- HOW TO RUN: execute this whole file as ONE statement against a database where the migration is applied
-- (Supabase SQL editor / MCP execute_sql). It seeds rows dated in the year 2090 so real data is never touched,
-- and it ALWAYS ends with an exception, which rolls everything back. A run is good when the error message reads
--     V2_TEST_RESULT: ALL PASS
-- Anything else lists the failed assertions. Needs: one @workfloww.ai user, one other user, 3 processed modules.
--
-- Scenario (IST = UTC+5:30):
--   ext learner, module m1 podcast: two sittings (200 s + 380 s of a 600 s file) => one learner, completed by total time
--   ext learner, module m1 video: skipped ahead (60 s watched, furthest point 90%)
--   internal user, module m1 podcast: full listen (excluded when exclude_internal)
--   ext learner, module m2 hinglish podcast on mobile: 100 s of 200 s
--   quiz on m1 taken BEFORE any play (must not be attributed); quiz on m2 AFTER the play (attributed)
--   module m3: opened (module_progress) but never played ("neither"; only counted after tracking began)
DO $t$
DECLARE
  u_ext uuid; u_int uuid; c_ext uuid; c_int uuid; m1 uuid; m2 uuid; m3 uuid; a1 uuid; a2 uuid;
  fails text := ''; r record; n int; j jsonb; dom text[] := ARRAY['workfloww.ai'];
  f timestamptz := '2090-01-01+00'; t timestamptz := '2090-02-01+00'; ist text := 'Asia/Kolkata';
  exp_dow int;
BEGIN
  SELECT user_id, company_id INTO u_int, c_int FROM public.users WHERE lower(email) LIKE '%@workfloww.ai' AND company_id IS NOT NULL LIMIT 1;
  SELECT user_id, company_id INTO u_ext, c_ext FROM public.users WHERE lower(email) NOT LIKE '%@workfloww.ai' AND company_id IS NOT NULL LIMIT 1;
  SELECT (array_agg(processed_module_id))[1], (array_agg(processed_module_id))[2], (array_agg(processed_module_id))[3] INTO m1, m2, m3 FROM (SELECT processed_module_id FROM public.processed_modules ORDER BY processed_module_id LIMIT 3) x;
  IF u_int IS NULL OR u_ext IS NULL OR m3 IS NULL THEN RAISE EXCEPTION 'SETUP: need an internal user, an external user and 3 modules'; END IF;

  INSERT INTO public.content_consumption_events (session_id,user_id,company_id,processed_module_id,content_type,surface,language,started_at,watched_seconds,content_duration_seconds,max_position_seconds,progress_pct,completed) VALUES
   ('tst-s1a-0001',u_ext,c_ext,m1,'podcast','web','en','2090-01-05 20:00+00',200,600,200,33.33,false),
   ('tst-s1b-0002',u_ext,c_ext,m1,'podcast','web','en','2090-01-05 21:00+00',380,600,380,63.33,false),
   ('tst-s2-00003',u_ext,c_ext,m1,'video','mobile','en','2090-01-06 10:00+00',60,600,540,90,false),
   ('tst-s3-00004',u_int,c_int,m1,'podcast','web','en','2090-01-06 11:00+00',600,600,600,100,true),
   ('tst-s4-00005',u_ext,c_ext,m2,'podcast','mobile','hinglish','2090-01-06 12:00+00',100,200,100,50,false);

  -- A1 consumption, internal excluded
  SELECT count(*) INTO n FROM public.insights_v2_consumption(NULL,f,t,NULL,NULL,true,dom);
  IF n <> 3 THEN fails := fails || format(' A1.rows=%s;', n); END IF;
  SELECT * INTO r FROM public.insights_v2_consumption(NULL,f,t,NULL,NULL,true,dom) c WHERE c.processed_module_id=m1 AND c.content_type='podcast';
  IF NOT (r.learners=1 AND r.sessions=2 AND r.total_seconds=580 AND r.avg_seconds=290.0 AND r.avg_seconds_per_learner=580.0 AND r.avg_progress_pct=63.3 AND r.avg_watched_pct=96.7 AND r.completion_pct=100.0 AND r.completed_learners=1 AND r.avg_content_seconds=600.0)
    THEN fails := fails || format(' A1.m1pod=%s;', row_to_json(r)); END IF;
  SELECT * INTO r FROM public.insights_v2_consumption(NULL,f,t,NULL,NULL,true,dom) c WHERE c.processed_module_id=m1 AND c.content_type='video';
  IF NOT (r.learners=1 AND r.total_seconds=60 AND r.avg_watched_pct=10.0 AND r.avg_progress_pct=90.0 AND r.completion_pct=0.0 AND r.completed_learners=0)
    THEN fails := fails || format(' A1.m1vid=%s;', row_to_json(r)); END IF;
  SELECT * INTO r FROM public.insights_v2_consumption(NULL,f,t,NULL,NULL,true,dom) c WHERE c.processed_module_id=m2;
  IF NOT (r.avg_watched_pct=50.0 AND r.completion_pct=0.0) THEN fails := fails || format(' A1.m2=%s;', row_to_json(r)); END IF;

  -- A2 internal included; a NULL domain list never excludes anyone
  SELECT * INTO r FROM public.insights_v2_consumption(NULL,f,t,NULL,NULL,false,dom) c WHERE c.processed_module_id=m1 AND c.content_type='podcast';
  IF NOT (r.learners=2 AND r.sessions=3 AND r.total_seconds=1180) THEN fails := fails || format(' A2=%s;', row_to_json(r)); END IF;
  SELECT * INTO r FROM public.insights_v2_consumption(NULL,f,t,NULL,NULL,true,NULL) c WHERE c.processed_module_id=m1 AND c.content_type='podcast';
  IF r.learners <> 2 THEN fails := fails || ' A2b;'; END IF;
  -- A3 language / A4 platform / company / empty range
  SELECT count(*) INTO n FROM public.insights_v2_consumption(NULL,f,t,NULL,'hinglish',true,dom);
  IF n <> 1 THEN fails := fails || format(' A3=%s;', n); END IF;
  SELECT count(*) INTO n FROM public.insights_v2_consumption(NULL,f,t,'mobile',NULL,true,dom);
  IF n <> 2 THEN fails := fails || format(' A4=%s;', n); END IF;
  SELECT count(*) INTO n FROM public.insights_v2_consumption(gen_random_uuid(),f,t,NULL,NULL,true,dom);
  IF n <> 0 THEN fails := fails || format(' A4b=%s;', n); END IF;
  SELECT count(*) INTO n FROM public.insights_v2_consumption(NULL,'2095-01-01+00','2095-02-01+00',NULL,NULL,true,dom);
  IF n <> 0 THEN fails := fails || ' A4c;'; END IF;

  -- A5 summary (learner-level units: m1 podcast 96.7%, m1 video 10%, m2 podcast 50%)
  SELECT * INTO r FROM public.insights_v2_summary(NULL,f,t,NULL,NULL,true,dom) s WHERE s.content_type='all';
  IF NOT (r.sessions=4 AND r.learners=1 AND r.total_seconds=740 AND r.avg_watched_pct=52.2 AND r.avg_progress_pct=67.8 AND r.completion_pct=33.3)
    THEN fails := fails || format(' A5.all=%s;', row_to_json(r)); END IF;
  SELECT * INTO r FROM public.insights_v2_summary(NULL,f,t,NULL,NULL,true,dom) s WHERE s.content_type='podcast';
  IF NOT (r.sessions=3 AND r.learners=1 AND r.avg_watched_pct=73.3) THEN fails := fails || format(' A5.pod=%s;', row_to_json(r)); END IF;

  -- A6 peak times: 2090-01-05 20:00 UTC is 2090-01-06 01:30 IST
  exp_dow := extract(isodow FROM timestamp '2090-01-06 01:30')::int;
  SELECT * INTO r FROM public.insights_v2_peak_times(NULL,f,t,NULL,NULL,true,dom,ist) p WHERE p.hour=1 AND p.content_type='podcast';
  IF NOT (r.dow=exp_dow AND r.sessions=1 AND r.watched_seconds=200) THEN fails := fails || format(' A6.ist=%s;', row_to_json(r)); END IF;
  SELECT * INTO r FROM public.insights_v2_peak_times(NULL,f,t,NULL,NULL,true,dom,'UTC') p WHERE p.hour=20 AND p.content_type='podcast';
  IF NOT (r.dow=extract(isodow FROM timestamp '2090-01-05 20:00')::int AND r.sessions=1) THEN fails := fails || format(' A6.utc=%s;', row_to_json(r)); END IF;
  SELECT count(*) INTO n FROM public.insights_v2_peak_times(NULL,f,t,NULL,NULL,true,dom,'America/New_York');
  IF n <> 4 THEN fails := fails || format(' A6.ny=%s;', n); END IF;

  -- A7 daily follows the timezone
  SELECT count(*) INTO n FROM public.insights_v2_daily(NULL,f,t,NULL,NULL,true,dom,ist) d WHERE d.day='2090-01-06' AND d.content_type='podcast' AND d.sessions=3;
  IF n <> 1 THEN fails := fails || ' A7.ist;'; END IF;
  SELECT count(*) INTO n FROM public.insights_v2_daily(NULL,f,t,NULL,NULL,true,dom,'UTC') d WHERE d.day='2090-01-05' AND d.content_type='podcast' AND d.sessions=2;
  IF n <> 1 THEN fails := fails || ' A7.utc;'; END IF;

  -- A9 languages
  SELECT * INTO r FROM public.insights_v2_languages(NULL,f,t,NULL,NULL,true,dom) l WHERE l.language='en' AND l.content_type='podcast';
  IF NOT (r.learners=1 AND r.sessions=2 AND r.total_seconds=580 AND r.avg_watched_pct=96.7) THEN fails := fails || format(' A9.en=%s;', row_to_json(r)); END IF;
  SELECT count(*) INTO n FROM public.insights_v2_languages(NULL,f,t,NULL,NULL,true,dom);
  IF n <> 3 THEN fails := fails || format(' A9.rows=%s;', n); END IF;

  -- A10 unconsumed: played modules are never listed; a language with no media returns nothing
  SELECT count(*) INTO n FROM public.insights_v2_unconsumed(NULL,f,t,NULL,NULL,true,dom) u WHERE u.processed_module_id IN (m1,m2);
  IF n <> 0 THEN fails := fails || ' A10.played;'; END IF;
  SELECT count(*) INTO n FROM public.insights_v2_unconsumed(NULL,f,t,NULL,'zz',true,dom);
  IF n <> 0 THEN fails := fails || ' A10.zz;'; END IF;

  -- A8 outcomes: quiz on m1 BEFORE any play -> not attributed; quiz on m2 AFTER the play -> podcast_only, quizzed
  INSERT INTO public.assessments (assessment_id, processed_module_id, type) VALUES (gen_random_uuid(), m1, 'module') RETURNING assessment_id INTO a1;
  INSERT INTO public.assessments (assessment_id, processed_module_id, type) VALUES (gen_random_uuid(), m2, 'module') RETURNING assessment_id INTO a2;
  INSERT INTO public.employee_assessments (user_id, assessment_id, score, max_score, completed_at) VALUES
    (u_ext, a1, 9, 10, '2090-01-03 00:00'), (u_ext, a2, 8, 10, '2090-01-07 00:00');
  INSERT INTO public.module_progress (user_id, processed_module_id, viewed_at) VALUES (u_ext, m3, '2090-01-08+00');

  SELECT count(*) INTO n FROM public.insights_v2_outcomes(NULL,f,t,NULL,NULL,true,dom,'2090-01-01+00') o WHERE o.processed_module_id=m1;
  IF n <> 0 THEN fails := fails || format(' A8.m1_after_quiz=%s;', n); END IF;
  SELECT * INTO r FROM public.insights_v2_outcomes(NULL,f,t,NULL,NULL,true,dom,'2090-01-01+00') o WHERE o.processed_module_id=m2 AND o.format_group='podcast_only';
  IF NOT (r.learners=1 AND r.quizzed=1 AND r.avg_score_pct=80.0) THEN fails := fails || format(' A8.m2=%s;', row_to_json(r)); END IF;
  SELECT count(*) INTO n FROM public.insights_v2_outcomes(NULL,f,t,NULL,NULL,true,dom,'2090-01-01+00') o WHERE o.processed_module_id=m3 AND o.format_group='neither';
  IF n <> 1 THEN fails := fails || format(' A8.neither_counted=%s;', n); END IF;
  SELECT count(*) INTO n FROM public.insights_v2_outcomes(NULL,f,t,NULL,NULL,true,dom,'2095-01-01+00') o WHERE o.processed_module_id=m3;
  IF n <> 0 THEN fails := fails || format(' A8.neither_pretracking=%s;', n); END IF;
  SELECT count(*) INTO n FROM public.insights_v2_outcomes(NULL,f,t,NULL,NULL,false,dom,'2090-01-01+00') o WHERE o.processed_module_id=m1 AND o.format_group IN ('podcast_only','both','video_only');
  IF n < 1 THEN fails := fails || ' A8.internal_included;'; END IF;

  -- A11 health
  j := public.insights_v2_health(NULL,NULL,true,dom,ist,'2090-01-10+00');
  IF jsonb_array_length(j->'per_day') <> 14 THEN fails := fails || ' A11.days;'; END IF;
  IF (SELECT sum((x->>'sessions')::int) FROM jsonb_array_elements(j->'per_day') x) <> 4 THEN fails := fails || ' A11.sum;'; END IF;
  IF j->>'last_received_at' IS NULL THEN fails := fails || ' A11.last;'; END IF;
  IF jsonb_array_length(j->'by_surface') <> 2 THEN fails := fails || ' A11.surf;'; END IF;

  -- A12 module detail
  j := public.insights_v2_module_detail(m1,NULL,f,t,NULL,NULL,true,dom,ist);
  IF jsonb_array_length(j->'by_format') <> 2 OR jsonb_array_length(j->'languages') <> 2 OR jsonb_array_length(j->'surfaces') <> 2 THEN fails := fails || format(' A12=%s;', j::text); END IF;
  IF NOT EXISTS (SELECT 1 FROM jsonb_array_elements(j->'hours') h WHERE (h->>'hour')::int = 1) THEN fails := fails || ' A12.hours;'; END IF;
  j := public.insights_v2_module_detail(gen_random_uuid(),NULL,f,t,NULL,NULL,true,dom,ist);
  IF jsonb_array_length(j->'by_format') <> 0 THEN fails := fails || ' A12.empty;'; END IF;

  -- A13 lookups
  IF NOT ('hinglish' = ANY (public.insights_v2_language_options())) THEN fails := fails || ' A13.lang;'; END IF;
  IF public.insights_v2_tracking_started() > '2090-01-05+00' THEN fails := fails || ' A13.track;'; END IF;

  -- A14 privileges: only the service role may call any v2 function
  SELECT count(*) INTO n FROM pg_proc p JOIN pg_namespace ns ON ns.oid=p.pronamespace
   WHERE ns.nspname='public' AND p.proname LIKE 'insights\_v2\_%'
     AND (has_function_privilege('anon', p.oid, 'EXECUTE') OR has_function_privilege('authenticated', p.oid, 'EXECUTE') OR NOT has_function_privilege('service_role', p.oid, 'EXECUTE'));
  IF n <> 0 THEN fails := fails || format(' A14.priv=%s;', n); END IF;

  RAISE EXCEPTION 'V2_TEST_RESULT: %', CASE WHEN fails = '' THEN 'ALL PASS' ELSE 'FAILURES:' || fails END;
END
$t$;
