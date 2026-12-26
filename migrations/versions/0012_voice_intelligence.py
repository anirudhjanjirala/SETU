"""Phase 17 — Voice Studio, Voice Registry, Pronunciation, Customer Memory, Latency & Scenarios."""

from alembic import op

revision = "0012"
down_revision = "0011"


def upgrade():
    op.execute("""
        CREATE TABLE voice_registry (
            id UUID PRIMARY KEY,
            provider VARCHAR(40) NOT NULL,
            voice_id VARCHAR(100) NOT NULL,
            display_name VARCHAR(120) NOT NULL,
            primary_language VARCHAR(16) NOT NULL,
            supported_locales JSONB NOT NULL DEFAULT '[]'::jsonb,
            description TEXT NOT NULL DEFAULT '',
            capabilities JSONB NOT NULL DEFAULT '{}'::jsonb,
            streaming_supported BOOLEAN NOT NULL DEFAULT true,
            availability VARCHAR(24) NOT NULL DEFAULT 'requires_provider',
            is_default BOOLEAN NOT NULL DEFAULT false,
            last_verified_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            UNIQUE (provider, voice_id),
            CHECK (availability IN ('verified','preview_unavailable','requires_provider','deprecated'))
        )
    """)
    # Seed ONLY the actually verified default voice in this repository (do not fabricate unverified voices)
    op.get_bind().exec_driver_sql("""
        INSERT INTO voice_registry(
            id, provider, voice_id, display_name, primary_language, supported_locales,
            description, capabilities, streaming_supported, availability, is_default, last_verified_at
        ) VALUES (
            '11111111-1111-4111-8111-111111111101',
            'gemini_live', 'te-in-csagent-5', 'Telugu Customer Service (Default)',
            'te', '["te-IN","en-IN"]'::jsonb,
            'Existing verified default Gemini Live prebuilt voice. Native Telugu/Tenglish specialist; Hindi/Tamil synthesis uses model cross-lingual adaptation (not natively certified).',
            '{"streaming":true,"barge_in":"provider_native","vad":"provider_native","ssml_pronunciation":"unsupported","pace_control":"client_playback_rate","warmth":"prompt_guided"}'::jsonb,
            true, 'verified', true, now()
        )
    """)

    op.execute("""
        CREATE TABLE voice_favourites (
            workspace_id UUID NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
            voice_registry_id UUID NOT NULL REFERENCES voice_registry(id) ON DELETE CASCADE,
            created_by UUID REFERENCES users(id),
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (workspace_id, voice_registry_id)
        )
    """)

    op.execute("""
        CREATE TABLE employee_voice_profiles (
            workspace_id UUID NOT NULL,
            id UUID NOT NULL,
            employee_id UUID NOT NULL,
            draft_settings JSONB NOT NULL DEFAULT '{}'::jsonb,
            published_settings JSONB,
            version INTEGER NOT NULL DEFAULT 1,
            updated_by UUID REFERENCES users(id),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (workspace_id, id),
            UNIQUE (workspace_id, employee_id),
            FOREIGN KEY (workspace_id, employee_id) REFERENCES ai_employees(workspace_id, id) ON DELETE CASCADE
        )
    """)

    op.execute("""
        CREATE TABLE pronunciation_entries (
            workspace_id UUID NOT NULL,
            id UUID NOT NULL,
            employee_id UUID,
            original_term VARCHAR(150) NOT NULL,
            spoken_term VARCHAR(200) NOT NULL,
            language VARCHAR(16) NOT NULL DEFAULT 'te',
            category VARCHAR(40) NOT NULL DEFAULT 'general',
            notes TEXT NOT NULL DEFAULT '',
            active BOOLEAN NOT NULL DEFAULT true,
            version INTEGER NOT NULL DEFAULT 1,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (workspace_id, id),
            FOREIGN KEY (workspace_id) REFERENCES workspaces(id) ON DELETE CASCADE,
            FOREIGN KEY (workspace_id, employee_id) REFERENCES ai_employees(workspace_id, id) ON DELETE CASCADE
        )
    """)
    op.execute("CREATE INDEX ix_pronunciation_ws ON pronunciation_entries(workspace_id, active, language)")

    op.execute("""
        CREATE TABLE customer_memory_entries (
            workspace_id UUID NOT NULL,
            id UUID NOT NULL,
            branch_id UUID,
            contact_id UUID NOT NULL,
            scope VARCHAR(20) NOT NULL DEFAULT 'persistent',
            memory_key VARCHAR(80) NOT NULL,
            memory_value TEXT NOT NULL,
            verified BOOLEAN NOT NULL DEFAULT false,
            consent_source VARCHAR(120) NOT NULL DEFAULT '',
            retention_expires_at TIMESTAMPTZ,
            archived BOOLEAN NOT NULL DEFAULT false,
            created_by UUID REFERENCES users(id),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (workspace_id, id),
            FOREIGN KEY (workspace_id, branch_id) REFERENCES branches(workspace_id, id) ON DELETE RESTRICT,
            FOREIGN KEY (workspace_id, contact_id) REFERENCES crm_contacts(workspace_id, id) ON DELETE CASCADE,
            CHECK (scope IN ('utterance','call','persistent'))
        )
    """)
    op.execute("CREATE INDEX ix_customer_memory_contact ON customer_memory_entries(workspace_id, contact_id, archived)")

    op.execute("""
        CREATE TABLE voice_latency_metrics (
            workspace_id UUID NOT NULL,
            id UUID NOT NULL,
            employee_id UUID,
            call_id VARCHAR(128) NOT NULL,
            turn_id INTEGER NOT NULL DEFAULT 0,
            generation_id INTEGER NOT NULL DEFAULT 0,
            provider VARCHAR(40) NOT NULL DEFAULT 'gemini_live',
            voice_id VARCHAR(100) NOT NULL DEFAULT 'te-in-csagent-5',
            language VARCHAR(16) NOT NULL DEFAULT 'te',
            is_simulation BOOLEAN NOT NULL DEFAULT true,
            source_kind VARCHAR(20) NOT NULL DEFAULT 'measured',
            ttfa_ms NUMERIC(10,2),
            provider_ms NUMERIC(10,2),
            app_overhead_ms NUMERIC(10,2),
            barge_in_stop_ms NUMERIC(10,2),
            tool_latency_ms NUMERIC(10,2),
            premature_response BOOLEAN NOT NULL DEFAULT false,
            interrupted BOOLEAN NOT NULL DEFAULT false,
            language_leakage BOOLEAN NOT NULL DEFAULT false,
            recorded_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (workspace_id, id),
            FOREIGN KEY (workspace_id) REFERENCES workspaces(id) ON DELETE CASCADE,
            CHECK (source_kind IN ('measured','estimated','unavailable'))
        )
    """)
    op.execute("CREATE INDEX ix_voice_latency_ws ON voice_latency_metrics(workspace_id, recorded_at DESC)")

    op.execute("""
        CREATE TABLE voice_test_scenarios (
            workspace_id UUID NOT NULL,
            id UUID NOT NULL,
            employee_id UUID,
            name VARCHAR(150) NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            language VARCHAR(16) NOT NULL DEFAULT 'te',
            turns JSONB NOT NULL DEFAULT '[]'::jsonb,
            expected_assertions JSONB NOT NULL DEFAULT '{}'::jsonb,
            last_result JSONB,
            created_by UUID REFERENCES users(id),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (workspace_id, id),
            FOREIGN KEY (workspace_id) REFERENCES workspaces(id) ON DELETE CASCADE,
            FOREIGN KEY (workspace_id, employee_id) REFERENCES ai_employees(workspace_id, id) ON DELETE SET NULL
        )
    """)

    tenant_tables = (
        "voice_favourites", "employee_voice_profiles", "pronunciation_entries",
        "customer_memory_entries", "voice_latency_metrics", "voice_test_scenarios",
    )
    for table in tenant_tables:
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

    op.execute("GRANT SELECT ON voice_registry TO voice_runtime")
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON voice_favourites, employee_voice_profiles, pronunciation_entries, customer_memory_entries, voice_test_scenarios TO voice_runtime")
    op.execute("GRANT SELECT, INSERT ON voice_latency_metrics TO voice_runtime")


def downgrade():
    for table in ("voice_test_scenarios", "voice_latency_metrics", "customer_memory_entries",
                  "pronunciation_entries", "employee_voice_profiles", "voice_favourites", "voice_registry"):
        op.drop_table(table)
