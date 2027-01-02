"""Numbered, additive database migrations. Never drop or rewrite existing data.

Version 1 = Phase 2/3 tables (db.SCHEMA). Version 2 = Phase 4 learning engine.
To add a migration: append MIGRATIONS[n] = [statements...]; never edit an applied one.
"""


def _append_only(table):
    return [
        f"CREATE TRIGGER IF NOT EXISTS {table}_no_update BEFORE UPDATE ON {table} "
        f"BEGIN SELECT RAISE(ABORT, '{table} is append-only'); END",
        f"CREATE TRIGGER IF NOT EXISTS {table}_no_delete BEFORE DELETE ON {table} "
        f"BEGIN SELECT RAISE(ABORT, '{table} is append-only'); END",
    ]


def _no_delete(table):
    return [f"CREATE TRIGGER IF NOT EXISTS {table}_no_delete BEFORE DELETE ON {table} "
            f"BEGIN SELECT RAISE(ABORT, '{table} rows are never deleted; retire or supersede instead'); END"]


V2_LEARNING = [
    # ---- owner feedback (exact words preserved forever)
    """CREATE TABLE IF NOT EXISTS feedback (
        id INTEGER PRIMARY KEY, uid TEXT UNIQUE NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
        synthetic INTEGER NOT NULL DEFAULT 0,
        source TEXT NOT NULL CHECK (source IN ('owner','ai_review','qc','system')),
        recorded_by TEXT, brand TEXT, project TEXT, segment_index INTEGER, version_no INTEGER, content_sha256 TEXT,
        shot_ids TEXT NOT NULL DEFAULT '[]', timecodes TEXT NOT NULL DEFAULT '[]',
        original_text TEXT NOT NULL,
        feedback_type TEXT NOT NULL CHECK (feedback_type IN
            ('corrective','positive','instruction','preference','exception','question','unclear')),
        type_basis TEXT NOT NULL CHECK (type_basis IN ('stated_by_owner','inferred')),
        categories TEXT NOT NULL DEFAULT '[]',
        interpretation TEXT,
        interpretation_status TEXT NOT NULL CHECK (interpretation_status IN ('owner_confirmed','proposed','uncertain')),
        uncertainty TEXT, evidence TEXT NOT NULL DEFAULT '[]')""",
    "CREATE INDEX IF NOT EXISTS ix_feedback_project ON feedback(project, segment_index)",
    "CREATE TRIGGER IF NOT EXISTS feedback_text_immutable BEFORE UPDATE OF original_text ON feedback "
    "BEGIN SELECT RAISE(ABORT, 'original feedback text is immutable'); END",
    *_no_delete("feedback"),

    # ---- generation attempts (model/config context for learning; complements budget_transactions)
    """CREATE TABLE IF NOT EXISTS generation_records (
        id INTEGER PRIMARY KEY, uid TEXT UNIQUE NOT NULL, created_at TEXT NOT NULL, synthetic INTEGER NOT NULL DEFAULT 0,
        project TEXT NOT NULL, segment_index INTEGER, version_no INTEGER, content_sha256 TEXT,
        provider TEXT NOT NULL, model TEXT NOT NULL, model_version TEXT NOT NULL,
        settings_json TEXT NOT NULL DEFAULT '{}', prompt_ref TEXT, references_json TEXT NOT NULL DEFAULT '[]',
        transaction_id INTEGER, attempt_reason TEXT,
        outcome TEXT NOT NULL CHECK (outcome IN ('generated','failed','unknown')), notes TEXT)""",
    *_append_only("generation_records"),

    # ---- defects and repairs
    """CREATE TABLE IF NOT EXISTS defects (
        id INTEGER PRIMARY KEY, uid TEXT UNIQUE NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
        synthetic INTEGER NOT NULL DEFAULT 0,
        source TEXT NOT NULL CHECK (source IN ('owner','qc','ai_review','system')), feedback_uid TEXT,
        project TEXT NOT NULL, segment_index INTEGER, version_no INTEGER, content_sha256 TEXT,
        interval_json TEXT NOT NULL DEFAULT '{}', shot_ids TEXT NOT NULL DEFAULT '[]', line_ids TEXT NOT NULL DEFAULT '[]',
        category TEXT NOT NULL, severity TEXT NOT NULL CHECK (severity IN ('BLOCKER','MAJOR','MINOR')),
        intended TEXT NOT NULL, observed TEXT NOT NULL, generation_uid TEXT, cost_micro INTEGER,
        status TEXT NOT NULL CHECK (status IN ('open','repaired','accepted_by_owner','wont_fix','duplicate')))""",
    "CREATE INDEX IF NOT EXISTS ix_defects_category ON defects(category)",
    *_no_delete("defects"),
    """CREATE TABLE IF NOT EXISTS repairs (
        id INTEGER PRIMARY KEY, uid TEXT UNIQUE NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
        synthetic INTEGER NOT NULL DEFAULT 0, defect_uid TEXT NOT NULL,
        repair_level INTEGER NOT NULL CHECK (repair_level BETWEEN 1 AND 5), description TEXT NOT NULL,
        instructions_ref TEXT, result_version_no INTEGER,
        outcome TEXT NOT NULL CHECK (outcome IN ('pending','succeeded','failed','partial')),
        verified INTEGER NOT NULL DEFAULT 0, verification_evidence TEXT NOT NULL DEFAULT '[]',
        verified_by TEXT, verified_at TEXT)""",
    *_no_delete("repairs"),

    # ---- positive outcomes
    """CREATE TABLE IF NOT EXISTS successes (
        id INTEGER PRIMARY KEY, uid TEXT UNIQUE NOT NULL, created_at TEXT NOT NULL, synthetic INTEGER NOT NULL DEFAULT 0,
        kind TEXT NOT NULL CHECK (kind IN ('generation_prompt','reference_combination','scene_transition',
            'camera_movement','facial_expression','visual_pacing','character_consistency','product_shot',
            'repair_strategy','first_attempt_approval','other')),
        project TEXT NOT NULL, segment_index INTEGER, version_no INTEGER, content_sha256 TEXT,
        description TEXT NOT NULL, evidence TEXT NOT NULL DEFAULT '[]', feedback_uid TEXT, generation_uid TEXT)""",
    *_append_only("successes"),

    # ---- lessons (current state) + immutable version history
    """CREATE TABLE IF NOT EXISTS lessons (
        id INTEGER PRIMARY KEY, uid TEXT UNIQUE NOT NULL, version INTEGER NOT NULL,
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL, synthetic INTEGER NOT NULL DEFAULT 0,
        title TEXT NOT NULL, statement TEXT NOT NULL,
        scope TEXT NOT NULL CHECK (scope IN ('universal','everwell','project','generator','preference','performance')),
        scope_ref TEXT NOT NULL DEFAULT '{}',
        category TEXT NOT NULL, subject TEXT, polarity TEXT NOT NULL CHECK (polarity IN ('do','avoid','neutral')),
        tags TEXT NOT NULL DEFAULT '[]', stages TEXT NOT NULL DEFAULT '[]', characters TEXT NOT NULL DEFAULT '[]',
        criticality TEXT NOT NULL CHECK (criticality IN ('critical','important','advisory')),
        status TEXT NOT NULL CHECK (status IN
            ('proposed','under_evaluation','validated','approved','superseded','retired','rejected')),
        confidence TEXT NOT NULL CHECK (confidence IN ('low','medium','high')),
        basis TEXT NOT NULL CHECK (basis IN ('evidence','explicit_owner_statement','inferred')),
        intended TEXT, actual TEXT, original_instructions_ref TEXT, model_config_json TEXT NOT NULL DEFAULT '{}',
        defect_uid TEXT, owner_feedback_uid TEXT, owner_feedback_verbatim TEXT,
        root_cause TEXT, cause_status TEXT NOT NULL CHECK (cause_status IN ('confirmed','hypothesis','unknown')),
        proposed_correction TEXT, repair_uid TEXT, repair_result TEXT,
        correction_verified INTEGER NOT NULL DEFAULT 0, prevention_strategy TEXT,
        touches_protected INTEGER NOT NULL DEFAULT 0, fingerprint TEXT NOT NULL,
        superseded_by TEXT, retired_reason TEXT)""",
    "CREATE INDEX IF NOT EXISTS ix_lessons_scope ON lessons(scope, status)",
    "CREATE INDEX IF NOT EXISTS ix_lessons_fp ON lessons(fingerprint)",
    *_no_delete("lessons"),
    """CREATE TABLE IF NOT EXISTS lesson_versions (
        id INTEGER PRIMARY KEY, lesson_uid TEXT NOT NULL, version INTEGER NOT NULL, snapshot_json TEXT NOT NULL,
        change_note TEXT NOT NULL, actor TEXT NOT NULL, created_at TEXT NOT NULL, UNIQUE (lesson_uid, version))""",
    *_append_only("lesson_versions"),
    """CREATE TABLE IF NOT EXISTS lesson_evidence (
        id INTEGER PRIMARY KEY, uid TEXT UNIQUE NOT NULL, lesson_uid TEXT NOT NULL,
        kind TEXT NOT NULL CHECK (kind IN ('feedback','defect','repair_verified','repair_failed','qc_report','frame',
            'audio','transcript','metric','owner_observation','generation_record','recurrence_check','other')),
        ref TEXT NOT NULL, description TEXT NOT NULL,
        stance TEXT NOT NULL CHECK (stance IN ('supports','contradicts')), project TEXT, created_at TEXT NOT NULL)""",
    *_append_only("lesson_evidence"),
    """CREATE TABLE IF NOT EXISTS lesson_links (
        id INTEGER PRIMARY KEY, from_uid TEXT NOT NULL, to_uid TEXT NOT NULL,
        relation TEXT NOT NULL CHECK (relation IN ('conflicts_with','supersedes','exception_of','duplicate_of','related')),
        note TEXT, detected_by TEXT NOT NULL, created_at TEXT NOT NULL,
        resolved INTEGER NOT NULL DEFAULT 0, resolution TEXT, UNIQUE (from_uid, to_uid, relation))""",
    *_no_delete("lesson_links"),
    """CREATE TABLE IF NOT EXISTS lesson_owner_decisions (
        id INTEGER PRIMARY KEY, lesson_uid TEXT NOT NULL, lesson_version INTEGER NOT NULL,
        decision TEXT NOT NULL CHECK (decision IN ('approve','promote_scope','reject')),
        from_scope TEXT, to_scope TEXT, to_scope_ref TEXT, channel TEXT NOT NULL, operator TEXT,
        confirmation_nonce TEXT UNIQUE NOT NULL, created_at TEXT NOT NULL)""",
    *_append_only("lesson_owner_decisions"),

    # ---- real advertising performance (never creative approval)
    """CREATE TABLE IF NOT EXISTS performance_records (
        id INTEGER PRIMARY KEY, uid TEXT UNIQUE NOT NULL, created_at TEXT NOT NULL, synthetic INTEGER NOT NULL DEFAULT 0,
        project TEXT, platform TEXT NOT NULL, metric TEXT NOT NULL, value REAL NOT NULL, unit TEXT NOT NULL,
        period_start TEXT NOT NULL, period_end TEXT NOT NULL,
        source_ref TEXT NOT NULL CHECK (length(trim(source_ref)) > 0),
        authorized_by TEXT NOT NULL CHECK (length(trim(authorized_by)) > 0), notes TEXT)""",
    *_append_only("performance_records"),

    # ---- retrieval and application tracking
    """CREATE TABLE IF NOT EXISTS learning_tasks (
        id INTEGER PRIMARY KEY, uid TEXT UNIQUE NOT NULL, created_at TEXT NOT NULL, closed_at TEXT,
        synthetic INTEGER NOT NULL DEFAULT 0, project TEXT, brand TEXT, stage TEXT NOT NULL,
        context_json TEXT NOT NULL, status TEXT NOT NULL CHECK (status IN ('open','closed')))""",
    *_no_delete("learning_tasks"),
    """CREATE TABLE IF NOT EXISTS lesson_applications (
        id INTEGER PRIMARY KEY, task_uid TEXT NOT NULL, lesson_uid TEXT NOT NULL, lesson_version INTEGER NOT NULL,
        retrieved INTEGER NOT NULL, relevance TEXT NOT NULL, score REAL NOT NULL, critical INTEGER NOT NULL,
        decision TEXT NOT NULL CHECK (decision IN ('pending','applied','excluded')),
        influenced TEXT, exclusion_reason TEXT,
        recurred TEXT CHECK (recurred IS NULL OR recurred IN ('yes','no')), recurrence_ref TEXT,
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL, UNIQUE (task_uid, lesson_uid))""",
    *_no_delete("lesson_applications"),
    """CREATE TABLE IF NOT EXISTS retrieval_log (
        id INTEGER PRIMARY KEY, task_uid TEXT NOT NULL, created_at TEXT NOT NULL, context_json TEXT NOT NULL,
        returned_json TEXT NOT NULL, excluded_json TEXT NOT NULL)""",
    *_append_only("retrieval_log"),

    # ---- escalation of recurring mistakes into proposed deterministic checks (never auto-applied)
    """CREATE TABLE IF NOT EXISTS check_proposals (
        id INTEGER PRIMARY KEY, uid TEXT UNIQUE NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
        synthetic INTEGER NOT NULL DEFAULT 0, lesson_uid TEXT, category TEXT NOT NULL, reason TEXT NOT NULL,
        rule_sketch TEXT NOT NULL, evidence TEXT NOT NULL DEFAULT '[]',
        status TEXT NOT NULL CHECK (status IN ('proposed','accepted_by_owner','implemented','rejected')))""",
    *_no_delete("check_proposals"),

    # ---- generic modification history for every learning record
    """CREATE TABLE IF NOT EXISTS learning_audit (
        id INTEGER PRIMARY KEY, created_at TEXT NOT NULL, table_name TEXT NOT NULL, uid TEXT NOT NULL,
        action TEXT NOT NULL, changes_json TEXT NOT NULL, actor TEXT NOT NULL)""",
    *_append_only("learning_audit"),
]

V3_RESEARCH = [
    # ---- sources (deduplicated by normalized URL)
    """CREATE TABLE IF NOT EXISTS research_sources (
        id INTEGER PRIMARY KEY, uid TEXT UNIQUE NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
        synthetic INTEGER NOT NULL DEFAULT 0, url TEXT NOT NULL, url_key TEXT UNIQUE NOT NULL, title TEXT NOT NULL,
        publisher TEXT, source_type TEXT NOT NULL CHECK (source_type IN ('platform_guideline','ad_library','academic',
            'industry_research','platform_research','expert','educational','regulation','platform_policy','case_study',
            'press','proprietary','other')),
        publication_date TEXT, accessed_on TEXT NOT NULL,
        access_status TEXT NOT NULL CHECK (access_status IN ('full_text','partial','search_snippet_only',
            'login_required','blocked','not_accessed')),
        reliability TEXT NOT NULL CHECK (reliability IN ('high','medium','low','unknown')),
        reliability_note TEXT, status TEXT NOT NULL CHECK (status IN ('active','outdated','needs_revalidation','retired')),
        revalidate_after TEXT, notes TEXT)""",
    *_no_delete("research_sources"),

    # ---- individual advertisements studied (inspection level is explicit, never upgraded)
    """CREATE TABLE IF NOT EXISTS ad_records (
        id INTEGER PRIMARY KEY, uid TEXT UNIQUE NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
        synthetic INTEGER NOT NULL DEFAULT 0, source_uid TEXT NOT NULL, ad_key TEXT UNIQUE NOT NULL,
        ad_identifier TEXT, advertiser TEXT NOT NULL, industry TEXT, platform TEXT, audience TEXT, ad_format TEXT,
        duration_seconds REAL, creative_style TEXT,
        inspection_level TEXT NOT NULL CHECK (inspection_level IN ('full_frame_inspection','sampled_frames',
            'transcript_only','metadata_only','secondhand_description')),
        inspection_notes TEXT NOT NULL, success_basis TEXT, status TEXT NOT NULL DEFAULT 'active')""",
    *_no_delete("ad_records"),
    """CREATE TABLE IF NOT EXISTS ad_observations (
        id INTEGER PRIMARY KEY, uid TEXT UNIQUE NOT NULL, created_at TEXT NOT NULL, ad_uid TEXT NOT NULL,
        framework_section TEXT NOT NULL CHECK (framework_section IN ('opening','storytelling','cinematography',
            'editing','performance','audio','effectiveness','feasibility')),
        aspect TEXT NOT NULL, start_tc TEXT, end_tc TEXT, observation TEXT NOT NULL,
        inspection_method TEXT NOT NULL CHECK (inspection_method IN ('full_frame','sampled_frame','transcript',
            'metadata','secondhand')),
        metric_json TEXT)""",
    *_append_only("ad_observations"),

    # ---- findings: original analytic summaries with classified evidence
    """CREATE TABLE IF NOT EXISTS research_findings (
        id INTEGER PRIMARY KEY, uid TEXT UNIQUE NOT NULL, version INTEGER NOT NULL, created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL, synthetic INTEGER NOT NULL DEFAULT 0, source_uid TEXT NOT NULL, ad_uid TEXT,
        statement TEXT NOT NULL,
        evidence_type TEXT NOT NULL CHECK (evidence_type IN ('observed_creative','platform_reported_performance',
            'advertiser_reported_performance','engagement_proxy','expert_recommendation','academic_research',
            'industry_research','regulation_or_policy','creative_hypothesis','unverified_assumption')),
        excerpt TEXT, metric_json TEXT, topics TEXT NOT NULL DEFAULT '[]',
        confidence TEXT NOT NULL CHECK (confidence IN ('low','medium','high')), limitations TEXT,
        suspicious_instructions INTEGER NOT NULL DEFAULT 0, fingerprint TEXT NOT NULL,
        status TEXT NOT NULL CHECK (status IN ('active','contested','superseded','outdated','needs_revalidation',
            'retired')), superseded_by TEXT)""",
    "CREATE INDEX IF NOT EXISTS ix_findings_source ON research_findings(source_uid)",
    *_no_delete("research_findings"),

    # ---- actionable creative principles (the playbook is rendered from these)
    """CREATE TABLE IF NOT EXISTS creative_principles (
        id INTEGER PRIMARY KEY, uid TEXT UNIQUE NOT NULL, version INTEGER NOT NULL, created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL, synthetic INTEGER NOT NULL DEFAULT 0, playbook_area TEXT NOT NULL,
        title TEXT NOT NULL, technique TEXT NOT NULL, why_it_may_work TEXT NOT NULL, use_cases TEXT NOT NULL,
        avoid_when TEXT NOT NULL, implementation_guidance TEXT NOT NULL, mega_context_application TEXT NOT NULL,
        qc_application TEXT NOT NULL, stages TEXT NOT NULL, tags TEXT NOT NULL, emotional_effects TEXT NOT NULL,
        formats TEXT NOT NULL, scene_types TEXT NOT NULL,
        confidence TEXT NOT NULL CHECK (confidence IN ('low','medium','high')),
        everwell_applicability TEXT NOT NULL CHECK (everwell_applicability IN ('high','medium','low','unknown')),
        everwell_note TEXT NOT NULL, generation_limitations TEXT NOT NULL,
        basis TEXT NOT NULL CHECK (basis IN ('research','owner_preference','production_experience')),
        basis_ref TEXT, fingerprint TEXT NOT NULL,
        status TEXT NOT NULL CHECK (status IN ('active','contested','needs_revalidation','superseded','retired')),
        superseded_by TEXT)""",
    *_no_delete("creative_principles"),
    """CREATE TABLE IF NOT EXISTS principle_evidence (
        id INTEGER PRIMARY KEY, principle_uid TEXT NOT NULL, finding_uid TEXT NOT NULL,
        stance TEXT NOT NULL CHECK (stance IN ('supports','contradicts')), note TEXT, created_at TEXT NOT NULL,
        UNIQUE (principle_uid, finding_uid))""",
    *_append_only("principle_evidence"),
    """CREATE TABLE IF NOT EXISTS research_links (
        id INTEGER PRIMARY KEY, from_uid TEXT NOT NULL, to_uid TEXT NOT NULL,
        relation TEXT NOT NULL CHECK (relation IN ('contradicts','supersedes','duplicate_of','related')),
        note TEXT, created_at TEXT NOT NULL, UNIQUE (from_uid, to_uid, relation))""",
    *_no_delete("research_links"),
    """CREATE TABLE IF NOT EXISTS research_versions (
        id INTEGER PRIMARY KEY, record_uid TEXT NOT NULL, version INTEGER NOT NULL, snapshot_json TEXT NOT NULL,
        note TEXT NOT NULL, actor TEXT NOT NULL, created_at TEXT NOT NULL, UNIQUE (record_uid, version))""",
    *_append_only("research_versions"),
    """CREATE TABLE IF NOT EXISTS research_objectives (
        id INTEGER PRIMARY KEY, uid TEXT UNIQUE NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
        synthetic INTEGER NOT NULL DEFAULT 0, objective TEXT NOT NULL, questions TEXT NOT NULL DEFAULT '[]',
        status TEXT NOT NULL CHECK (status IN ('open','completed','abandoned')), summary TEXT,
        gaps TEXT NOT NULL DEFAULT '[]')""",
    *_no_delete("research_objectives"),

    # ---- proprietary analytics reuse Phase 4 performance_records (+ curve data and definitions)
    "ALTER TABLE performance_records ADD COLUMN series_json TEXT",
    "ALTER TABLE performance_records ADD COLUMN metric_definition TEXT",
    "ALTER TABLE performance_records ADD COLUMN ad_ref TEXT",
]

V4_PLANNING = [
    # ---- versioned creative plans (fingerprints of plan, rendered docs, script and assets)
    """CREATE TABLE IF NOT EXISTS plan_versions (
        id INTEGER PRIMARY KEY, project TEXT NOT NULL, version INTEGER NOT NULL, plan_sha256 TEXT NOT NULL,
        ledger_sha256 TEXT, assets_sha256 TEXT NOT NULL, rendered_sha256 TEXT, note TEXT NOT NULL,
        authored_by TEXT NOT NULL, synthetic INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL,
        UNIQUE (project, version))""",
    *_append_only("plan_versions"),
    """CREATE TABLE IF NOT EXISTS planning_stages (
        id INTEGER PRIMARY KEY, project TEXT NOT NULL, plan_version INTEGER NOT NULL, stage TEXT NOT NULL,
        status TEXT NOT NULL CHECK (status IN ('pending','in_progress','completed','blocked')), detail TEXT,
        updated_at TEXT NOT NULL, UNIQUE (project, plan_version, stage))""",
    *_no_delete("planning_stages"),
    """CREATE TABLE IF NOT EXISTS plan_reviews (
        id INTEGER PRIMARY KEY, uid TEXT UNIQUE NOT NULL, project TEXT NOT NULL, plan_version INTEGER NOT NULL,
        plan_sha256 TEXT NOT NULL, review_pass TEXT NOT NULL CHECK (review_pass IN ('A','B','C','D','E','F','G')),
        reviewer_type TEXT NOT NULL CHECK (reviewer_type IN ('deterministic','ai_independent','ai_self','human')),
        reviewer_id TEXT NOT NULL, result TEXT NOT NULL CHECK (result IN ('pass','issues','blocked')),
        findings_json TEXT NOT NULL, created_at TEXT NOT NULL)""",
    *_append_only("plan_reviews"),
    # ---- owner approval of the creative plan, bound to plan + asset fingerprints (Phase 7 enforces as a gate)
    """CREATE TABLE IF NOT EXISTS plan_approvals (
        id INTEGER PRIMARY KEY, project TEXT NOT NULL, plan_version INTEGER NOT NULL, plan_sha256 TEXT NOT NULL,
        assets_sha256 TEXT NOT NULL, decision TEXT NOT NULL CHECK (decision IN ('approved','changes_requested')),
        notes TEXT, channel TEXT NOT NULL, operator TEXT, confirmation_nonce TEXT UNIQUE NOT NULL,
        created_at TEXT NOT NULL)""",
    *_append_only("plan_approvals"),
    # ---- research collections and priority sources (e.g. Resilia benchmark)
    "ALTER TABLE research_sources ADD COLUMN priority INTEGER NOT NULL DEFAULT 0",
    "ALTER TABLE research_sources ADD COLUMN collection TEXT",
    "ALTER TABLE ad_records ADD COLUMN collection TEXT",
    "ALTER TABLE ad_records ADD COLUMN local_media_path TEXT",
    "ALTER TABLE ad_records ADD COLUMN local_media_sha256 TEXT",
]

V5_CONTINUITY = [
    # ---- owner approvals of individual assets (character sheet, references, product images), hash-bound (Phase 7)
    """CREATE TABLE IF NOT EXISTS asset_approvals (
        id INTEGER PRIMARY KEY, project TEXT NOT NULL, asset_id TEXT NOT NULL, asset_version TEXT,
        asset_sha256 TEXT NOT NULL, asset_type TEXT NOT NULL,
        decision TEXT NOT NULL CHECK (decision IN ('approved','rejected','withdrawn')), notes TEXT,
        channel TEXT NOT NULL, operator TEXT, confirmation_nonce TEXT UNIQUE NOT NULL, created_at TEXT NOT NULL)""",
    *_append_only("asset_approvals"),
    # plan approvals now also bind the script ledger, project settings and approved exceptions
    "ALTER TABLE plan_approvals ADD COLUMN ledger_sha256 TEXT",
    "ALTER TABLE plan_approvals ADD COLUMN settings_sha256 TEXT",
    # ---- observed footage states (opening + ending), evidence-backed; never edited, superseded by new records
    """CREATE TABLE IF NOT EXISTS continuity_observations (
        id INTEGER PRIMARY KEY, uid TEXT UNIQUE NOT NULL, project TEXT NOT NULL, segment_index INTEGER NOT NULL,
        version_no INTEGER NOT NULL, footage_sha256 TEXT NOT NULL, record_json TEXT NOT NULL,
        record_sha256 TEXT NOT NULL, methods TEXT NOT NULL, recorded_by TEXT NOT NULL,
        synthetic INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL)""",
    *_append_only("continuity_observations"),
    # ---- owner acceptance of an observation together with the exact plan adjustments it implies
    """CREATE TABLE IF NOT EXISTS observation_acceptances (
        id INTEGER PRIMARY KEY, observation_uid TEXT NOT NULL, record_sha256 TEXT NOT NULL,
        adjustments_sha256 TEXT NOT NULL, adjustments_json TEXT NOT NULL,
        decision TEXT NOT NULL CHECK (decision IN ('accepted','rejected')), notes TEXT, channel TEXT NOT NULL,
        operator TEXT, confirmation_nonce TEXT UNIQUE NOT NULL, created_at TEXT NOT NULL)""",
    *_append_only("observation_acceptances"),
    # ---- compiled generation briefs and the exact sources they were built from (staleness detection)
    """CREATE TABLE IF NOT EXISTS generation_briefs (
        id INTEGER PRIMARY KEY, uid TEXT UNIQUE NOT NULL, project TEXT NOT NULL, segment_index INTEGER NOT NULL,
        brief_sha256 TEXT NOT NULL, sources_sha256 TEXT NOT NULL, sources_json TEXT NOT NULL,
        status TEXT NOT NULL, learning_task TEXT, synthetic INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL)""",
    *_append_only("generation_briefs"),
    # ---- subjective continuity reviews (AI / human), kept apart from deterministic results
    """CREATE TABLE IF NOT EXISTS continuity_reviews (
        id INTEGER PRIMARY KEY, uid TEXT UNIQUE NOT NULL, project TEXT NOT NULL, subject TEXT NOT NULL,
        subject_sha256 TEXT, reviewer_type TEXT NOT NULL CHECK (reviewer_type IN ('ai_independent','ai_self','human')),
        reviewer_id TEXT NOT NULL, result TEXT NOT NULL CHECK (result IN ('pass','issues','blocked')),
        findings_json TEXT NOT NULL, synthetic INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL)""",
    *_append_only("continuity_reviews"),
    # ---- every run of the mandatory pre-generation gate (audit)
    """CREATE TABLE IF NOT EXISTS gate_runs (
        id INTEGER PRIMARY KEY, project TEXT NOT NULL, segment_index INTEGER, profile TEXT NOT NULL,
        passed INTEGER NOT NULL, report_json TEXT NOT NULL, created_at TEXT NOT NULL)""",
    *_append_only("gate_runs"),
]

V6_PROVIDER = [
    # ---- owner decisions on individual review findings (never for protected areas; see continuity/reviews.py)
    """CREATE TABLE IF NOT EXISTS review_resolutions (
        id INTEGER PRIMARY KEY, project TEXT NOT NULL, finding_key TEXT NOT NULL, plan_sha256 TEXT NOT NULL,
        decision TEXT NOT NULL CHECK (decision IN ('accepted_risk','not_applicable')), reason TEXT NOT NULL,
        channel TEXT NOT NULL, operator TEXT, confirmation_nonce TEXT UNIQUE NOT NULL, created_at TEXT NOT NULL)""",
    *_append_only("review_resolutions"),
    # ---- claim clearance: exact claim text + evidence files + authorization + script/plan version (owner-confirmed)
    """CREATE TABLE IF NOT EXISTS claim_clearances (
        id INTEGER PRIMARY KEY, project TEXT NOT NULL, claim_id TEXT NOT NULL, claim_sha256 TEXT NOT NULL,
        evidence_json TEXT NOT NULL, authorization_json TEXT NOT NULL, ledger_sha256 TEXT NOT NULL,
        plan_sha256 TEXT, decision TEXT NOT NULL CHECK (decision IN ('cleared','rejected','withdrawn')), notes TEXT,
        channel TEXT NOT NULL, operator TEXT, confirmation_nonce TEXT UNIQUE NOT NULL, created_at TEXT NOT NULL)""",
    *_append_only("claim_clearances"),
    # ---- provider tasks (state machine; every change also appended to provider_task_events)
    """CREATE TABLE IF NOT EXISTS provider_tasks (
        id INTEGER PRIMARY KEY, uid TEXT UNIQUE NOT NULL, project TEXT NOT NULL, segment_index INTEGER,
        target_version INTEGER, asset_id TEXT, category TEXT NOT NULL CHECK (category IN ('initial_segment',
        'character_asset','shot_repair','partial_repair','full_regeneration')), repair_scope_json TEXT NOT NULL DEFAULT '{}',
        provider TEXT NOT NULL, model TEXT NOT NULL, mode TEXT, request_json TEXT NOT NULL, prompt_sha256 TEXT,
        request_fingerprint TEXT NOT NULL, transaction_id INTEGER, brief_sha256 TEXT, plan_sha256 TEXT,
        state TEXT NOT NULL CHECK (state IN ('prepared','submitting','submitted','uncertain','queued','generating',
        'succeeded','downloaded','failed','rejected','timed_out','download_failed','not_submitted')),
        provider_task_id TEXT UNIQUE, provider_state TEXT, credits_estimated REAL, credits_consumed REAL,
        result_json TEXT, attempts_polled INTEGER NOT NULL DEFAULT 0, next_poll_at TEXT, error_code TEXT,
        error_message TEXT, output_path TEXT, output_sha256 TEXT, technical_json TEXT, synthetic INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL)""",
    *_no_delete("provider_tasks"),
    """CREATE TABLE IF NOT EXISTS provider_task_events (
        id INTEGER PRIMARY KEY, task_uid TEXT NOT NULL, from_state TEXT, to_state TEXT NOT NULL, detail TEXT,
        created_at TEXT NOT NULL)""",
    *_append_only("provider_task_events"),
    # ---- uploaded reference files (reused while valid; provider retention is short)
    """CREATE TABLE IF NOT EXISTS provider_uploads (
        id INTEGER PRIMARY KEY, uid TEXT UNIQUE NOT NULL, project TEXT NOT NULL, asset_ref TEXT NOT NULL,
        local_sha256 TEXT NOT NULL, file_type TEXT NOT NULL, file_size INTEGER NOT NULL, duration_seconds REAL,
        provider TEXT NOT NULL, provider_path TEXT, reference_url TEXT NOT NULL, uploaded_at TEXT NOT NULL,
        expires_at TEXT, status TEXT NOT NULL CHECK (status IN ('active','expired','invalid')),
        synthetic INTEGER NOT NULL DEFAULT 0)""",
    *_no_delete("provider_uploads"),
]

V7_SPENDING = [
    # ---- OD-011: informational cost notice before every paid request (not an approval checkpoint)
    """CREATE TABLE IF NOT EXISTS spending_notices (
        id INTEGER PRIMARY KEY, project TEXT NOT NULL, segment_index INTEGER, transaction_id INTEGER,
        notice_json TEXT NOT NULL, outcome TEXT NOT NULL, created_at TEXT NOT NULL)""",
    *_append_only("spending_notices"),
]

V8_INSPECTION = [
    # ---- Phase 9: cached analyses of exact media (fingerprint + analyzer + settings); the basis of resumable inspection
    """CREATE TABLE IF NOT EXISTS inspection_runs (
        id INTEGER PRIMARY KEY, uid TEXT UNIQUE NOT NULL, created_at TEXT NOT NULL, synthetic INTEGER NOT NULL DEFAULT 0,
        project TEXT, segment_index INTEGER, version_no INTEGER, media_ref TEXT NOT NULL, media_sha256 TEXT NOT NULL,
        analyzer TEXT NOT NULL, analyzer_version TEXT NOT NULL, params_sha256 TEXT NOT NULL, params_json TEXT NOT NULL,
        status TEXT NOT NULL CHECK (status IN ('completed','failed','unavailable')),
        result_json TEXT NOT NULL, coverage_json TEXT NOT NULL DEFAULT '{}', evidence_dir TEXT)""",
    "CREATE INDEX IF NOT EXISTS ix_inspection_cache ON inspection_runs(media_sha256, analyzer, analyzer_version, params_sha256)",
    *_append_only("inspection_runs"),
    # ---- structured QC defects (confirmed / suspected / hypothesis), richer than the Phase 4 learning defects
    """CREATE TABLE IF NOT EXISTS qc_defects (
        id INTEGER PRIMARY KEY, uid TEXT UNIQUE NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
        synthetic INTEGER NOT NULL DEFAULT 0, project TEXT NOT NULL, segment_index INTEGER, version_no INTEGER,
        content_sha256 TEXT, shot_ids TEXT NOT NULL DEFAULT '[]', line_ids TEXT NOT NULL DEFAULT '[]',
        start_s REAL, end_s REAL, category TEXT NOT NULL, check_id TEXT NOT NULL, description TEXT NOT NULL,
        expected TEXT NOT NULL, observed TEXT NOT NULL, evidence_json TEXT NOT NULL DEFAULT '[]',
        requirements_json TEXT NOT NULL DEFAULT '[]', lessons_json TEXT NOT NULL DEFAULT '[]',
        severity TEXT NOT NULL CHECK (severity IN ('critical','major','minor','acceptable_variation')),
        confidence TEXT NOT NULL CHECK (confidence IN ('high','medium','low')),
        verification TEXT NOT NULL CHECK (verification IN ('confirmed','suspected','hypothesis','rejected')),
        detection_method TEXT NOT NULL CHECK (detection_method IN ('deterministic','transcription','ai_judgment','human')),
        mandatory INTEGER NOT NULL DEFAULT 0, root_cause TEXT,
        root_cause_status TEXT NOT NULL DEFAULT 'unknown' CHECK (root_cause_status IN ('unknown','hypothesis','established')),
        recommended_correction TEXT,
        status TEXT NOT NULL CHECK (status IN ('open','repaired','accepted_variation','rejected','superseded','unresolved')),
        learning_defect_uid TEXT, inspection_run_uid TEXT, fingerprint TEXT NOT NULL)""",
    "CREATE INDEX IF NOT EXISTS ix_qc_defects_seg ON qc_defects(project, segment_index, version_no)",
    *_no_delete("qc_defects"),
    """CREATE TABLE IF NOT EXISTS qc_defect_events (
        id INTEGER PRIMARY KEY, defect_uid TEXT NOT NULL, created_at TEXT NOT NULL, actor TEXT NOT NULL,
        change_json TEXT NOT NULL)""",
    *_append_only("qc_defect_events"),
    # ---- independent reviews (AI or human) with the exact evidence each reviewer actually saw
    """CREATE TABLE IF NOT EXISTS qc_reviews (
        id INTEGER PRIMARY KEY, uid TEXT UNIQUE NOT NULL, created_at TEXT NOT NULL, synthetic INTEGER NOT NULL DEFAULT 0,
        project TEXT NOT NULL, segment_index INTEGER, version_no INTEGER, content_sha256 TEXT NOT NULL,
        reviewer TEXT NOT NULL, reviewer_kind TEXT NOT NULL CHECK (reviewer_kind IN ('ai','human')),
        category TEXT NOT NULL, method TEXT NOT NULL, verdict TEXT NOT NULL CHECK (verdict IN
            ('pass','fail','uncertain','requires_human')),
        coverage_json TEXT NOT NULL, findings_json TEXT NOT NULL DEFAULT '[]', notes TEXT NOT NULL)""",
    *_append_only("qc_reviews"),
    # ---- repair plans, attempts and local media edits (provenance of every new version)
    """CREATE TABLE IF NOT EXISTS repair_plans (
        id INTEGER PRIMARY KEY, uid TEXT UNIQUE NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
        synthetic INTEGER NOT NULL DEFAULT 0, project TEXT NOT NULL, segment_index INTEGER NOT NULL,
        source_version_no INTEGER NOT NULL, source_sha256 TEXT NOT NULL, defect_uids TEXT NOT NULL,
        level INTEGER NOT NULL CHECK (level BETWEEN 1 AND 6), strategy TEXT NOT NULL, strategy_fingerprint TEXT NOT NULL,
        plan_json TEXT NOT NULL, estimate_credits REAL,
        status TEXT NOT NULL CHECK (status IN ('proposed','needs_verification','blocked','applied','succeeded','failed',
            'unresolved','superseded')),
        result_version_no INTEGER)""",
    *_no_delete("repair_plans"),
    """CREATE TABLE IF NOT EXISTS repair_attempts (
        id INTEGER PRIMARY KEY, uid TEXT UNIQUE NOT NULL, created_at TEXT NOT NULL, plan_uid TEXT NOT NULL,
        attempt_no INTEGER NOT NULL, kind TEXT NOT NULL CHECK (kind IN ('local_edit','generation')),
        transaction_id INTEGER, result_version_no INTEGER, outcome TEXT NOT NULL, detail_json TEXT NOT NULL)""",
    *_append_only("repair_attempts"),
    """CREATE TABLE IF NOT EXISTS media_edits (
        id INTEGER PRIMARY KEY, uid TEXT UNIQUE NOT NULL, created_at TEXT NOT NULL, project TEXT,
        segment_index INTEGER, operation TEXT NOT NULL, source_ref TEXT NOT NULL, source_sha256 TEXT NOT NULL,
        inputs_json TEXT NOT NULL, output_ref TEXT NOT NULL, output_sha256 TEXT NOT NULL, args_json TEXT NOT NULL,
        report_json TEXT NOT NULL)""",
    *_append_only("media_edits"),
]

V9_MULTIMODEL = [
    # ---- Phase 10: model tasks (one per role invocation), their results, the controller's decisions
    """CREATE TABLE IF NOT EXISTS model_tasks (
        id INTEGER PRIMARY KEY, uid TEXT UNIQUE NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
        synthetic INTEGER NOT NULL DEFAULT 0, project TEXT, role TEXT NOT NULL, subject_ref TEXT NOT NULL,
        subject_sha256 TEXT NOT NULL, route_json TEXT NOT NULL, provider TEXT NOT NULL, model TEXT,
        template_version TEXT NOT NULL, bundle_ref TEXT, bundle_sha256 TEXT, data_categories TEXT NOT NULL,
        status TEXT NOT NULL CHECK (status IN ('created','exported','dispatched','completed','invalid','refused',
            'failed','uncertain','blocked','cancelled')),
        round_no INTEGER NOT NULL DEFAULT 1, parent_task_uid TEXT, fingerprint TEXT NOT NULL, detail TEXT)""",
    "CREATE INDEX IF NOT EXISTS ix_model_tasks_fp ON model_tasks(fingerprint)",
    *_no_delete("model_tasks"),
    """CREATE TABLE IF NOT EXISTS model_task_events (
        id INTEGER PRIMARY KEY, task_uid TEXT NOT NULL, created_at TEXT NOT NULL, from_status TEXT, to_status TEXT NOT NULL,
        detail TEXT)""",
    *_append_only("model_task_events"),
    """CREATE TABLE IF NOT EXISTS model_results (
        id INTEGER PRIMARY KEY, uid TEXT UNIQUE NOT NULL, created_at TEXT NOT NULL, task_uid TEXT NOT NULL,
        source TEXT NOT NULL CHECK (source IN ('api','manual_external','claude_local','simulated')),
        provider TEXT NOT NULL, model TEXT, model_snapshot TEXT, response_status TEXT NOT NULL,
        schema_valid INTEGER NOT NULL, validation_json TEXT NOT NULL, output_json TEXT, usage_json TEXT NOT NULL DEFAULT '{}',
        cost_micro INTEGER, synthetic INTEGER NOT NULL DEFAULT 0)""",
    *_append_only("model_results"),
    """CREATE TABLE IF NOT EXISTS model_decisions (
        id INTEGER PRIMARY KEY, uid TEXT UNIQUE NOT NULL, created_at TEXT NOT NULL, result_uid TEXT NOT NULL,
        item_ref TEXT, decision TEXT NOT NULL CHECK (decision IN ('accepted','rejected','partially_accepted','deferred',
            'needs_human')), reason TEXT NOT NULL, decided_by TEXT NOT NULL)""",
    *_append_only("model_decisions"),
    # ---- separate reasoning budget ledger (OpenAI charges are NOT video credits)
    """CREATE TABLE IF NOT EXISTS model_budget_transactions (
        id INTEGER PRIMARY KEY, created_at TEXT NOT NULL, updated_at TEXT NOT NULL, task_uid TEXT NOT NULL,
        project TEXT, provider TEXT NOT NULL, model TEXT NOT NULL, fingerprint TEXT NOT NULL,
        estimated_max_micro_usd INTEGER NOT NULL, actual_micro_usd INTEGER,
        status TEXT NOT NULL CHECK (status IN ('reserved','submitted','completed','failed','uncertain','cancelled')),
        usage_json TEXT NOT NULL DEFAULT '{}', pricing_json TEXT NOT NULL, error TEXT, synthetic INTEGER NOT NULL DEFAULT 0)""",
    *_no_delete("model_budget_transactions"),
    """CREATE TABLE IF NOT EXISTS model_budget_authorizations (
        id INTEGER PRIMARY KEY, created_at TEXT NOT NULL, config_sha256 TEXT NOT NULL, channel TEXT NOT NULL,
        operator TEXT, nonce TEXT)""",
    *_append_only("model_budget_authorizations"),
    """CREATE TABLE IF NOT EXISTS model_cost_notices (
        id INTEGER PRIMARY KEY, created_at TEXT NOT NULL, task_uid TEXT NOT NULL, notice_json TEXT NOT NULL,
        outcome TEXT NOT NULL)""",
    *_append_only("model_cost_notices"),
    # ---- default-deny data sharing: owner authorization per project x provider x content category
    """CREATE TABLE IF NOT EXISTS data_authorizations (
        id INTEGER PRIMARY KEY, uid TEXT UNIQUE NOT NULL, created_at TEXT NOT NULL, project TEXT NOT NULL,
        provider TEXT NOT NULL, category TEXT NOT NULL, action TEXT NOT NULL CHECK (action IN ('grant','revoke')),
        purpose TEXT NOT NULL, retention_note TEXT NOT NULL, channel TEXT NOT NULL, operator TEXT, nonce TEXT)""",
    *_append_only("data_authorizations"),
    # ---- arbitration between reviewers (Claude, GPT, deterministic)
    """CREATE TABLE IF NOT EXISTS arbitration_records (
        id INTEGER PRIMARY KEY, uid TEXT UNIQUE NOT NULL, created_at TEXT NOT NULL, synthetic INTEGER NOT NULL DEFAULT 0,
        project TEXT, subject_ref TEXT NOT NULL, subject_sha256 TEXT NOT NULL, result_uids TEXT NOT NULL,
        record_json TEXT NOT NULL, unresolved_major INTEGER NOT NULL)""",
    *_append_only("arbitration_records"),
]

V10_CONVERSATIONS = [
    # ---- Phase 10 (Sign in with ChatGPT): local conversation records per video/scope, dispatch settings
    """CREATE TABLE IF NOT EXISTS model_conversations (
        id INTEGER PRIMARY KEY, uid TEXT UNIQUE NOT NULL, created_at TEXT NOT NULL, synthetic INTEGER NOT NULL DEFAULT 0,
        project TEXT NOT NULL, scope TEXT NOT NULL, title TEXT NOT NULL, UNIQUE (project, scope))""",
    *_no_delete("model_conversations"),
    """CREATE TABLE IF NOT EXISTS model_conversation_tasks (
        id INTEGER PRIMARY KEY, conversation_uid TEXT NOT NULL, task_uid TEXT NOT NULL, created_at TEXT NOT NULL,
        UNIQUE (conversation_uid, task_uid))""",
    *_append_only("model_conversation_tasks"),
    """CREATE TABLE IF NOT EXISTS model_dispatches (
        id INTEGER PRIMARY KEY, task_uid TEXT NOT NULL, created_at TEXT NOT NULL, provider TEXT NOT NULL,
        model TEXT NOT NULL, reasoning_effort TEXT, settings_json TEXT NOT NULL, outcome TEXT NOT NULL, error TEXT,
        latency_seconds REAL)""",
    *_append_only("model_dispatches"),
]

V11_DASHBOARD = [
    # ---- Phase 11: durable work queue shared by the dashboard, the local worker and the Claude controller
    """CREATE TABLE IF NOT EXISTS dashboard_tasks (
        id INTEGER PRIMARY KEY, uid TEXT UNIQUE NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
        project TEXT, scope TEXT NOT NULL, kind TEXT NOT NULL, executor TEXT NOT NULL CHECK (executor IN
            ('worker','controller','owner')), payload_json TEXT NOT NULL,
        status TEXT NOT NULL CHECK (status IN ('queued','running','waiting_for_controller','waiting_for_owner',
            'blocked','completed','failed','uncertain','cancel_requested','cancelled')),
        requested_by TEXT NOT NULL, dedupe_key TEXT NOT NULL, result_json TEXT, error TEXT,
        attempts INTEGER NOT NULL DEFAULT 0, started_at TEXT, finished_at TEXT, synthetic INTEGER NOT NULL DEFAULT 0)""",
    "CREATE UNIQUE INDEX IF NOT EXISTS ux_dashboard_tasks_active ON dashboard_tasks(dedupe_key) WHERE status IN "
    "('queued','running','waiting_for_controller','waiting_for_owner','cancel_requested')",
    *_no_delete("dashboard_tasks"),
    """CREATE TABLE IF NOT EXISTS dashboard_task_events (
        id INTEGER PRIMARY KEY, task_uid TEXT NOT NULL, created_at TEXT NOT NULL, from_status TEXT, to_status TEXT NOT NULL,
        actor TEXT NOT NULL, detail TEXT)""",
    *_append_only("dashboard_task_events"),
    # ---- every browser mutation: idempotency key, who/what/which versions, outcome (append-only audit trail)
    """CREATE TABLE IF NOT EXISTS dashboard_actions (
        id INTEGER PRIMARY KEY, action_key TEXT UNIQUE NOT NULL, created_at TEXT NOT NULL, session_hash TEXT NOT NULL,
        channel TEXT NOT NULL, action TEXT NOT NULL, project TEXT, subject TEXT, request_json TEXT NOT NULL,
        outcome TEXT NOT NULL, result_json TEXT)""",
    *_append_only("dashboard_actions"),
]

V12_DELIVERY = [
    # ---- Phase 12: queue leases (two workers can never run or recover the same task)
    "ALTER TABLE dashboard_tasks ADD COLUMN lease_owner TEXT",
    "ALTER TABLE dashboard_tasks ADD COLUMN lease_expires_at TEXT",
    "ALTER TABLE dashboard_tasks ADD COLUMN heartbeat_at TEXT",
    # ---- final assembly lifecycle: one row per versioned assembly of a project
    """CREATE TABLE IF NOT EXISTS assemblies (
        id INTEGER PRIMARY KEY, uid TEXT UNIQUE NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
        project TEXT NOT NULL, assembly_no INTEGER NOT NULL, variant TEXT NOT NULL DEFAULT 'native_audio',
        state TEXT NOT NULL CHECK (state IN ('assembling','technical_qc','audiovisual_review','ready_for_owner_review',
            'approved','exported','failed','stale','blocked')),
        inputs_sha256 TEXT NOT NULL, timeline_json TEXT NOT NULL, manifest_json TEXT NOT NULL, profile_json TEXT NOT NULL,
        render_json TEXT, output_ref TEXT, output_sha256 TEXT, qc_json TEXT, error TEXT,
        synthetic INTEGER NOT NULL DEFAULT 0, UNIQUE(project, assembly_no))""",
    *_no_delete("assemblies"),
    """CREATE TABLE IF NOT EXISTS assembly_events (
        id INTEGER PRIMARY KEY, assembly_uid TEXT NOT NULL, created_at TEXT NOT NULL, from_state TEXT, to_state TEXT NOT NULL,
        actor TEXT NOT NULL, detail TEXT)""",
    *_append_only("assembly_events"),
    # ---- the owner's final decision, bound to the exact export bytes AND the exact inputs
    """CREATE TABLE IF NOT EXISTS final_decisions (
        id INTEGER PRIMARY KEY, created_at TEXT NOT NULL, assembly_uid TEXT NOT NULL, project TEXT NOT NULL,
        decision TEXT NOT NULL CHECK (decision IN ('approved','changes_requested')), output_sha256 TEXT NOT NULL,
        inputs_sha256 TEXT NOT NULL, channel TEXT NOT NULL, operator TEXT NOT NULL, nonce TEXT UNIQUE NOT NULL,
        notes TEXT)""",
    *_append_only("final_decisions"),
    """CREATE TABLE IF NOT EXISTS delivery_exports (
        id INTEGER PRIMARY KEY, uid TEXT UNIQUE NOT NULL, created_at TEXT NOT NULL, assembly_uid TEXT NOT NULL,
        project TEXT NOT NULL, file_ref TEXT NOT NULL, sha256 TEXT NOT NULL, report_ref TEXT NOT NULL,
        report_sha256 TEXT NOT NULL)""",
    *_append_only("delivery_exports"),
    # ---- dashboard production control (start / pause / stop / resume) per project
    """CREATE TABLE IF NOT EXISTS production_control (
        project TEXT PRIMARY KEY, state TEXT NOT NULL CHECK (state IN ('running','paused','stopped')),
        updated_at TEXT NOT NULL, updated_by TEXT NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS production_events (
        id INTEGER PRIMARY KEY, created_at TEXT NOT NULL, project TEXT NOT NULL, event TEXT NOT NULL, actor TEXT NOT NULL,
        detail TEXT)""",
    *_append_only("production_events"),
    # ---- controller executions (mock or, when separately authorized, the official Claude Code CLI)
    """CREATE TABLE IF NOT EXISTS controller_runs (
        id INTEGER PRIMARY KEY, uid TEXT UNIQUE NOT NULL, created_at TEXT NOT NULL, finished_at TEXT,
        task_uid TEXT NOT NULL, adapter TEXT NOT NULL, mode TEXT NOT NULL CHECK (mode IN ('mock','live','manual')),
        status TEXT NOT NULL, command_json TEXT, result_json TEXT, error TEXT, synthetic INTEGER NOT NULL DEFAULT 0)""",
    *_no_delete("controller_runs"),
]

V13_CHAT_FIRST = [
    # ---- chat-first workflow (OD-012/OD-013): what was shown to the owner for review, bound to exact versions
    """CREATE TABLE IF NOT EXISTS owner_presentations (
        id INTEGER PRIMARY KEY, uid TEXT UNIQUE NOT NULL, created_at TEXT NOT NULL, project TEXT NOT NULL,
        kind TEXT NOT NULL CHECK (kind IN ('character_sheet','segment')), item_ref TEXT NOT NULL, subject TEXT NOT NULL,
        covers_json TEXT NOT NULL, displayed_text TEXT NOT NULL, synthetic INTEGER NOT NULL DEFAULT 0)""",
    *_append_only("owner_presentations"),
    """CREATE TABLE IF NOT EXISTS owner_presentation_outcomes (
        id INTEGER PRIMARY KEY, created_at TEXT NOT NULL, presentation_uid TEXT NOT NULL, outcome TEXT NOT NULL CHECK
        (outcome IN ('approved','changes_requested','superseded')), chat_entry_id TEXT, detail TEXT)""",
    *_append_only("owner_presentation_outcomes"),
    # ---- each recorded owner chat message decides at most one thing
    """CREATE TABLE IF NOT EXISTS owner_chat_consumed (
        id INTEGER PRIMARY KEY, created_at TEXT NOT NULL, entry_id TEXT UNIQUE NOT NULL, used_for TEXT NOT NULL,
        subject TEXT NOT NULL)""",
    *_append_only("owner_chat_consumed"),
    # ---- the internal production-readiness decision that replaces the owner's plan approval (OD-012)
    """CREATE TABLE IF NOT EXISTS plan_readiness_decisions (
        id INTEGER PRIMARY KEY, created_at TEXT NOT NULL, project TEXT NOT NULL, plan_version INTEGER NOT NULL,
        plan_sha256 TEXT NOT NULL, assets_sha256 TEXT NOT NULL, ledger_sha256 TEXT NOT NULL,
        settings_sha256 TEXT NOT NULL, decided_by TEXT NOT NULL, basis_json TEXT NOT NULL)""",
    *_append_only("plan_readiness_decisions"),
    # ---- segment-only delivery for CapCut (OD-013)
    """CREATE TABLE IF NOT EXISTS segment_deliveries (
        id INTEGER PRIMARY KEY, uid TEXT UNIQUE NOT NULL, created_at TEXT NOT NULL, project TEXT NOT NULL,
        folder TEXT NOT NULL, files_json TEXT NOT NULL, manifest_ref TEXT NOT NULL)""",
    *_append_only("segment_deliveries"),
]

# OD-080: the video model is presented to the person too. SQLite cannot change a CHECK in place, so the table is copied row for
# row into one that allows the new kind (same transaction, after the automatic backup); no row is changed or lost.
V14_VIDEO_MODEL = [
    """CREATE TABLE owner_presentations_v14 (
        id INTEGER PRIMARY KEY, uid TEXT UNIQUE NOT NULL, created_at TEXT NOT NULL, project TEXT NOT NULL,
        kind TEXT NOT NULL CHECK (kind IN ('character_sheet','segment','video_model')), item_ref TEXT NOT NULL,
        subject TEXT NOT NULL, covers_json TEXT NOT NULL, displayed_text TEXT NOT NULL,
        synthetic INTEGER NOT NULL DEFAULT 0)""",
    """INSERT INTO owner_presentations_v14(id, uid, created_at, project, kind, item_ref, subject, covers_json,
        displayed_text, synthetic) SELECT id, uid, created_at, project, kind, item_ref, subject, covers_json,
        displayed_text, synthetic FROM owner_presentations""",
    "DROP TABLE owner_presentations",
    "ALTER TABLE owner_presentations_v14 RENAME TO owner_presentations",
    *_append_only("owner_presentations"),
]

MIGRATIONS = {2: V2_LEARNING, 3: V3_RESEARCH, 4: V4_PLANNING, 5: V5_CONTINUITY, 6: V6_PROVIDER, 7: V7_SPENDING, 8: V8_INSPECTION, 9: V9_MULTIMODEL, 10: V10_CONVERSATIONS, 11: V11_DASHBOARD, 12: V12_DELIVERY, 13: V13_CHAT_FIRST, 14: V14_VIDEO_MODEL}
