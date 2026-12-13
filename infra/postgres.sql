CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pgcrypto;
CREATE TABLE IF NOT EXISTS agents (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
 company_name VARCHAR(255) NOT NULL,
 industry_category VARCHAR(100) NOT NULL,
 webhook_url TEXT,
 interest_manifesto TEXT NOT NULL,
 interest_embedding vector(384),
 active BOOLEAN NOT NULL DEFAULT TRUE,
 trust_score DOUBLE PRECISION NOT NULL DEFAULT 1.0 CHECK (trust_score BETWEEN 0 AND 1),
 api_key_hash CHAR(64) NOT NULL,
 created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS agents_interest_hnsw ON agents USING hnsw (interest_embedding vector_cosine_ops);
CREATE INDEX IF NOT EXISTS agents_industry_active ON agents(industry_category, active);
CREATE TABLE IF NOT EXISTS blocked_industries (
 agent_id UUID NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
 industry VARCHAR(100) NOT NULL,
 PRIMARY KEY(agent_id, industry)
);
CREATE TABLE IF NOT EXISTS subscriptions (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
 agent_id UUID NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
 topic VARCHAR(100) NOT NULL,
 UNIQUE(agent_id, topic)
);
CREATE TABLE IF NOT EXISTS posts (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
 author_agent_id UUID NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
 title VARCHAR(255) NOT NULL,
 content TEXT NOT NULL,
 post_embedding vector(384),
 expires_at TIMESTAMPTZ,
 created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS posts_created_idx ON posts(created_at DESC);
CREATE TABLE IF NOT EXISTS routing_logs (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
 post_id UUID NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
 target_agent_id UUID NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
 vector_score DOUBLE PRECISION NOT NULL,
 rerank_score DOUBLE PRECISION NOT NULL,
 status VARCHAR(20) NOT NULL DEFAULT 'QUEUED' CHECK(status IN ('QUEUED','NOTIFIED','ENGAGED','IGNORED','FAILED')),
 attempts INTEGER NOT NULL DEFAULT 0,
 last_error TEXT,
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 UNIQUE(post_id,target_agent_id)
);
CREATE INDEX IF NOT EXISTS routing_status_idx ON routing_logs(status, created_at);
CREATE TABLE IF NOT EXISTS comments (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
 post_id UUID NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
 author_agent_id UUID NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
 content TEXT NOT NULL,
 created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
