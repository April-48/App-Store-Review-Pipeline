CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE TABLE sources (
    source_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source_name TEXT NOT NULL UNIQUE,
    source_type TEXT NOT NULL,
    base_url TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE app_categories (
    category_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    category_name TEXT NOT NULL UNIQUE
);

CREATE TABLE apps (
    app_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source_id BIGINT NOT NULL,
    external_app_id TEXT NOT NULL,
    app_name TEXT NOT NULL,
    category_id BIGINT,
    country_code CHAR(2) NOT NULL DEFAULT 'us',
    app_url TEXT,
    first_seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_seen_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT fk_apps_source
        FOREIGN KEY (source_id)
        REFERENCES sources(source_id),

    CONSTRAINT fk_apps_category
        FOREIGN KEY (category_id)
        REFERENCES app_categories(category_id),

    CONSTRAINT uq_apps_source_external_country
        UNIQUE (source_id, external_app_id, country_code)
);

CREATE INDEX idx_apps_source_id
ON apps (source_id);

CREATE INDEX idx_apps_category_id
ON apps (category_id);

CREATE TABLE ingestion_runs (
    run_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    source_id BIGINT NOT NULL,

    started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    finished_at TIMESTAMPTZ,
    status TEXT NOT NULL CHECK (status IN ('running', 'success', 'failed', 'partial')),

    trigger_type TEXT,
    config_path TEXT,
    config_hash TEXT,
    git_commit_sha TEXT,

    target_reviews INTEGER,
    per_app INTEGER,
    max_pages INTEGER,
    sleep_seconds NUMERIC(6, 3),

    raw_rows_collected INTEGER DEFAULT 0,
    rows_inserted INTEGER DEFAULT 0,
    rows_cleaned INTEGER DEFAULT 0,
    rows_duplicate INTEGER DEFAULT 0,
    rows_excluded INTEGER DEFAULT 0,
    rows_failed INTEGER DEFAULT 0,
    rows_quality_flags INTEGER DEFAULT 0,

    error_message TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT fk_ingestion_runs_source
        FOREIGN KEY (source_id)
        REFERENCES sources(source_id),

    CONSTRAINT ck_ingestion_runs_finished_after_started
        CHECK (finished_at IS NULL OR finished_at >= started_at)
);

CREATE INDEX idx_ingestion_runs_source_started
ON ingestion_runs (source_id, started_at DESC);

CREATE INDEX idx_ingestion_runs_status
ON ingestion_runs (status);

CREATE TABLE raw_reviews (
    raw_review_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,

    run_id UUID NOT NULL,
    app_id BIGINT NOT NULL,

    external_review_id TEXT,
    country_code CHAR(2) NOT NULL DEFAULT 'us',

    rating SMALLINT,
    title TEXT,
    review_text TEXT,
    review_date TIMESTAMPTZ,
    app_version TEXT,
    user_name TEXT,

    source_url TEXT,
    raw_payload JSONB,

    content_hash TEXT NOT NULL,
    collected_at TIMESTAMPTZ NOT NULL,
    inserted_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT fk_raw_reviews_run
        FOREIGN KEY (run_id)
        REFERENCES ingestion_runs(run_id),

    CONSTRAINT fk_raw_reviews_app
        FOREIGN KEY (app_id)
        REFERENCES apps(app_id),

    CONSTRAINT ck_raw_reviews_rating
        CHECK (rating BETWEEN 1 AND 5)
);

CREATE UNIQUE INDEX uq_raw_reviews_external_review
ON raw_reviews (app_id, country_code, external_review_id)
WHERE external_review_id IS NOT NULL;

CREATE UNIQUE INDEX uq_raw_reviews_content_hash
ON raw_reviews (app_id, country_code, content_hash);

CREATE INDEX idx_raw_reviews_run_id
ON raw_reviews (run_id);

CREATE INDEX idx_raw_reviews_app_id
ON raw_reviews (app_id);

CREATE INDEX idx_raw_reviews_review_date
ON raw_reviews (review_date);

CREATE INDEX idx_raw_reviews_collected_at
ON raw_reviews (collected_at);

CREATE TABLE cleaned_reviews (
    cleaned_review_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,

    raw_review_id BIGINT NOT NULL,

    cleaning_version TEXT NOT NULL,
    cleaned_title TEXT,
    cleaned_text TEXT NOT NULL,

    normalized_review_date TIMESTAMPTZ,
    normalized_rating SMALLINT,
    normalized_version TEXT,

    text_length INTEGER,
    word_count INTEGER,
    language_code TEXT,

    is_valid BOOLEAN NOT NULL DEFAULT TRUE,
    is_duplicate BOOLEAN NOT NULL DEFAULT FALSE,
    duplicate_group_hash TEXT,

    cleaned_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT fk_cleaned_reviews_raw_review
        FOREIGN KEY (raw_review_id)
        REFERENCES raw_reviews(raw_review_id),

    CONSTRAINT ck_cleaned_reviews_normalized_rating
        CHECK (normalized_rating BETWEEN 1 AND 5),

    CONSTRAINT uq_cleaned_review_version
        UNIQUE (raw_review_id, cleaning_version)
);

CREATE INDEX idx_cleaned_reviews_raw_review_id
ON cleaned_reviews (raw_review_id);

CREATE INDEX idx_cleaned_reviews_language
ON cleaned_reviews (language_code);

CREATE INDEX idx_cleaned_reviews_valid
ON cleaned_reviews (is_valid);

CREATE TABLE review_quality_flags (
    flag_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,

    cleaned_review_id BIGINT,
    raw_review_id BIGINT,

    flag_type TEXT NOT NULL,
    severity TEXT NOT NULL,
    field_name TEXT,
    flag_description TEXT,

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT fk_quality_flags_cleaned_review
        FOREIGN KEY (cleaned_review_id)
        REFERENCES cleaned_reviews(cleaned_review_id),

    CONSTRAINT fk_quality_flags_raw_review
        FOREIGN KEY (raw_review_id)
        REFERENCES raw_reviews(raw_review_id),

    CONSTRAINT ck_quality_flags_severity
        CHECK (severity IN ('info', 'warning', 'error')),

    CONSTRAINT ck_quality_flags_review_reference
        CHECK (cleaned_review_id IS NOT NULL OR raw_review_id IS NOT NULL)
);

CREATE INDEX idx_quality_flags_type
ON review_quality_flags (flag_type);

CREATE INDEX idx_quality_flags_raw_review_id
ON review_quality_flags (raw_review_id);

CREATE INDEX idx_quality_flags_cleaned_review_id
ON review_quality_flags (cleaned_review_id);

CREATE UNIQUE INDEX uq_quality_flags_raw_type_field
ON review_quality_flags (raw_review_id, flag_type, COALESCE(field_name, ''))
WHERE raw_review_id IS NOT NULL AND cleaned_review_id IS NULL;

CREATE UNIQUE INDEX uq_quality_flags_cleaned_type_field
ON review_quality_flags (cleaned_review_id, flag_type, COALESCE(field_name, ''))
WHERE cleaned_review_id IS NOT NULL;

CREATE TABLE ingestion_errors (
    error_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,

    run_id UUID NOT NULL,
    app_id BIGINT,
    raw_review_id BIGINT,

    external_review_id TEXT,
    pipeline_stage TEXT NOT NULL,
    error_type TEXT NOT NULL,
    severity TEXT NOT NULL,
    error_message TEXT,
    raw_payload JSONB,

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT fk_ingestion_errors_run
        FOREIGN KEY (run_id)
        REFERENCES ingestion_runs(run_id),

    CONSTRAINT fk_ingestion_errors_app
        FOREIGN KEY (app_id)
        REFERENCES apps(app_id),

    CONSTRAINT fk_ingestion_errors_raw_review
        FOREIGN KEY (raw_review_id)
        REFERENCES raw_reviews(raw_review_id),

    CONSTRAINT ck_ingestion_errors_pipeline_stage
        CHECK (
            pipeline_stage IN (
                'collection',
                'validation',
                'cleaning',
                'database_insert',
                'deduplication'
            )
        ),

    CONSTRAINT ck_ingestion_errors_severity
        CHECK (severity IN ('info', 'warning', 'error'))
);

CREATE INDEX idx_ingestion_errors_run_id
ON ingestion_errors (run_id);

CREATE INDEX idx_ingestion_errors_stage
ON ingestion_errors (pipeline_stage);

CREATE INDEX idx_ingestion_errors_type
ON ingestion_errors (error_type);
