"""Phase 15 — Advanced knowledge engine: versions, structure-aware chunks, FTS index, aliases, logs."""

from alembic import op

revision = "0010"
down_revision = "0009"


def upgrade():
    # Extend existing ai_knowledge_sources without losing any existing rows
    op.execute("ALTER TABLE ai_knowledge_sources ADD COLUMN checksum VARCHAR(64)")
    op.execute("ALTER TABLE ai_knowledge_sources ADD COLUMN language VARCHAR(16) NOT NULL DEFAULT 'en'")
    op.execute("ALTER TABLE ai_knowledge_sources ADD COLUMN filename VARCHAR(255) NOT NULL DEFAULT ''")
    op.execute("ALTER TABLE ai_knowledge_sources ADD COLUMN description TEXT NOT NULL DEFAULT ''")
    op.execute("ALTER TABLE ai_knowledge_sources ADD COLUMN status VARCHAR(24) NOT NULL DEFAULT 'READY'")
    op.execute("ALTER TABLE ai_knowledge_sources ADD COLUMN error_detail TEXT NOT NULL DEFAULT ''")
    op.execute("ALTER TABLE ai_knowledge_sources ADD COLUMN metadata JSONB NOT NULL DEFAULT '{}'::jsonb")
    op.execute("ALTER TABLE ai_knowledge_sources ADD COLUMN expires_at TIMESTAMPTZ")
    op.execute("ALTER TABLE ai_knowledge_sources ADD COLUMN archived BOOLEAN NOT NULL DEFAULT false")
    op.execute("ALTER TABLE ai_knowledge_sources ADD COLUMN published_version INTEGER")
    op.execute("ALTER TABLE ai_knowledge_sources ADD COLUMN owner_id UUID")
    op.execute("ALTER TABLE ai_knowledge_sources ADD COLUMN file_size_bytes BIGINT NOT NULL DEFAULT 0")
    op.execute("""
        DO $$
        DECLARE cname text;
        BEGIN
            FOR cname IN
                SELECT conname FROM pg_constraint
                WHERE conrelid = 'ai_knowledge_sources'::regclass
                  AND contype = 'c'
                  AND pg_get_constraintdef(oid) LIKE '%source_type%'
            LOOP
                EXECUTE format('ALTER TABLE ai_knowledge_sources DROP CONSTRAINT %I', cname);
            END LOOP;
        END $$;
    """)
    op.execute("""
        ALTER TABLE ai_knowledge_sources ADD CONSTRAINT ck_knowledge_source_type CHECK (
            source_type IN ('text','faq','markdown','csv','json','pdf','docx','xlsx',
                            'website','catalogue','price_list','policy','hours','procedure')
        )
    """)
    op.execute("""
        ALTER TABLE ai_knowledge_sources ADD CONSTRAINT ck_knowledge_status CHECK (
            status IN ('UPLOADED','VALIDATING','EXTRACTING','PROCESSING','INDEXING',
                       'READY','PARTIALLY_PROCESSED','FAILED','DISABLED','ARCHIVED')
        )
    """)
    op.execute("""
        UPDATE ai_knowledge_sources
        SET status = CASE
                WHEN NOT enabled AND processing_state = 'ready' THEN 'DISABLED'
                WHEN processing_state = 'ready' THEN 'READY'
                ELSE 'FAILED'
            END,
            published_version = CASE WHEN processing_state = 'ready' THEN version ELSE NULL END,
            checksum = encode(sha256(convert_to(content, 'UTF8')), 'hex'),
            file_size_bytes = octet_length(content)
    """)
    op.execute("CREATE INDEX ix_knowledge_sources_checksum ON ai_knowledge_sources(workspace_id, checksum)")

    op.execute("""
        CREATE TABLE ai_knowledge_versions (
            workspace_id UUID NOT NULL,
            id UUID NOT NULL,
            source_id UUID NOT NULL,
            version INTEGER NOT NULL,
            status VARCHAR(20) NOT NULL DEFAULT 'published',
            content TEXT NOT NULL,
            checksum VARCHAR(64) NOT NULL,
            metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
            created_by UUID NOT NULL,
            published_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (workspace_id, id),
            UNIQUE (workspace_id, source_id, version),
            FOREIGN KEY (workspace_id, source_id) REFERENCES ai_knowledge_sources(workspace_id, id) ON DELETE CASCADE,
            FOREIGN KEY (workspace_id, created_by) REFERENCES memberships(workspace_id, user_id) ON DELETE RESTRICT,
            CHECK (status IN ('draft','published','archived'))
        )
    """)

    op.execute("""
        CREATE TABLE ai_knowledge_chunks (
            workspace_id UUID NOT NULL,
            id UUID NOT NULL,
            source_id UUID NOT NULL,
            version INTEGER NOT NULL,
            chunk_index INTEGER NOT NULL,
            filename VARCHAR(255) NOT NULL DEFAULT '',
            page_number INTEGER,
            section_heading VARCHAR(300) NOT NULL DEFAULT '',
            sheet_name VARCHAR(150) NOT NULL DEFAULT '',
            language VARCHAR(16) NOT NULL DEFAULT 'en',
            text TEXT NOT NULL,
            checksum VARCHAR(64) NOT NULL,
            status VARCHAR(24) NOT NULL DEFAULT 'READY',
            tsv tsvector GENERATED ALWAYS AS (to_tsvector('simple', coalesce(section_heading, '') || ' ' || coalesce(sheet_name, '') || ' ' || coalesce(text, ''))) STORED,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (workspace_id, id),
            UNIQUE (workspace_id, source_id, version, chunk_index),
            FOREIGN KEY (workspace_id, source_id) REFERENCES ai_knowledge_sources(workspace_id, id) ON DELETE CASCADE
        )
    """)
    op.execute("CREATE INDEX ix_knowledge_chunks_tsv ON ai_knowledge_chunks USING GIN (tsv)")
    op.execute("CREATE INDEX ix_knowledge_chunks_source ON ai_knowledge_chunks(workspace_id, source_id, version)")

    op.execute("""
        CREATE TABLE ai_knowledge_aliases (
            workspace_id UUID NOT NULL,
            id UUID NOT NULL,
            canonical_term VARCHAR(150) NOT NULL,
            alias_term VARCHAR(150) NOT NULL,
            language VARCHAR(16) NOT NULL DEFAULT 'en',
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (workspace_id, id),
            UNIQUE (workspace_id, canonical_term, alias_term),
            FOREIGN KEY (workspace_id) REFERENCES workspaces(id) ON DELETE CASCADE
        )
    """)

    op.execute("""
        CREATE TABLE ai_knowledge_processing_log (
            workspace_id UUID NOT NULL,
            id UUID NOT NULL,
            source_id UUID NOT NULL,
            version INTEGER NOT NULL,
            stage VARCHAR(32) NOT NULL,
            status VARCHAR(24) NOT NULL,
            message TEXT NOT NULL DEFAULT '',
            actor_id UUID,
            occurred_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (workspace_id, id),
            FOREIGN KEY (workspace_id, source_id) REFERENCES ai_knowledge_sources(workspace_id, id) ON DELETE CASCADE
        )
    """)
    op.execute("CREATE INDEX ix_knowledge_proc_log ON ai_knowledge_processing_log(workspace_id, source_id, occurred_at DESC)")

    for table in ("ai_knowledge_versions", "ai_knowledge_chunks", "ai_knowledge_aliases", "ai_knowledge_processing_log"):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(f"""
            CREATE POLICY tenant_scope ON {table}
            USING (workspace_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
            WITH CHECK (workspace_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
        """)
        op.execute(f"""
            CREATE POLICY platform_read ON {table} FOR SELECT
            USING (current_setting('app.platform_mode', true) = 'true')
        """)
    op.execute("""
        CREATE POLICY platform_read ON ai_knowledge_sources FOR SELECT
        USING (current_setting('app.platform_mode', true) = 'true')
    """)

    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON ai_knowledge_versions, ai_knowledge_chunks, ai_knowledge_aliases TO voice_runtime")
    op.execute("GRANT SELECT, INSERT ON ai_knowledge_processing_log TO voice_runtime")


def downgrade():
    op.execute("DROP POLICY IF EXISTS platform_read ON ai_knowledge_sources")
    for table in ("ai_knowledge_processing_log", "ai_knowledge_aliases", "ai_knowledge_chunks", "ai_knowledge_versions"):
        op.drop_table(table)
    op.execute("DROP INDEX IF EXISTS ix_knowledge_sources_checksum")
    op.execute("ALTER TABLE ai_knowledge_sources DROP CONSTRAINT IF EXISTS ck_knowledge_status")
    op.execute("ALTER TABLE ai_knowledge_sources DROP CONSTRAINT IF EXISTS ck_knowledge_source_type")
    op.execute("ALTER TABLE ai_knowledge_sources ADD CONSTRAINT ai_knowledge_sources_source_type_check CHECK (source_type IN ('text','faq','csv','json','pdf'))")
    for col in ("file_size_bytes", "owner_id", "published_version", "archived", "expires_at",
                "metadata", "error_detail", "status", "description", "filename", "language", "checksum"):
        op.execute(f"ALTER TABLE ai_knowledge_sources DROP COLUMN IF EXISTS {col}")
