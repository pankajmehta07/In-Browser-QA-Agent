-- Provider-independent application accounting. Never stores prompts or API keys.
CREATE TABLE IF NOT EXISTS ai_daily_usage (
    scope TEXT NOT NULL CHECK (length(scope) BETWEEN 1 AND 80),
    usage_day DATE NOT NULL,
    budget_tokens BIGINT NOT NULL CHECK (budget_tokens >= 0),
    PRIMARY KEY (scope, usage_day)
);

CREATE TABLE IF NOT EXISTS ai_requests (
    id UUID PRIMARY KEY,
    scope TEXT NOT NULL,
    usage_day DATE NOT NULL,
    task TEXT NOT NULL CHECK (length(task) BETWEEN 1 AND 32),
    model TEXT NOT NULL CHECK (length(model) BETWEEN 1 AND 120),
    status TEXT NOT NULL CHECK (status IN ('reserved', 'succeeded', 'failed', 'cancelled')),
    reserved_tokens BIGINT NOT NULL CHECK (reserved_tokens > 0),
    charged_tokens BIGINT NOT NULL CHECK (charged_tokens >= 0),
    input_tokens BIGINT NOT NULL DEFAULT 0 CHECK (input_tokens >= 0),
    output_tokens BIGINT NOT NULL DEFAULT 0 CHECK (output_tokens >= 0),
    tokens_estimated BOOLEAN NOT NULL DEFAULT TRUE,
    error_code TEXT CHECK (length(error_code) <= 64),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    finished_at TIMESTAMPTZ,
    FOREIGN KEY (scope, usage_day) REFERENCES ai_daily_usage(scope, usage_day)
);
CREATE INDEX IF NOT EXISTS ai_requests_usage ON ai_requests(scope, usage_day, task, model);

CREATE TABLE IF NOT EXISTS ai_response_cache (
    scope TEXT NOT NULL CHECK (length(scope) BETWEEN 1 AND 80),
    cache_key TEXT NOT NULL CHECK (cache_key ~ '^[0-9a-f]{64}$'),
    value JSONB NOT NULL CHECK (jsonb_typeof(value) = 'object'),
    metadata JSONB NOT NULL CHECK (jsonb_typeof(metadata) = 'object'),
    expires_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (scope, cache_key)
);
CREATE INDEX IF NOT EXISTS ai_cache_expiry ON ai_response_cache(scope, expires_at);
