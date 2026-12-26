"""Phase 16 — Universal catalog, resources, inventory, booking settings, and appointments."""

from alembic import op

revision = "0011"
down_revision = "0010"


def upgrade():
    op.execute("""
        CREATE TABLE ops_categories (
            workspace_id UUID NOT NULL,
            id UUID NOT NULL,
            name VARCHAR(120) NOT NULL,
            kind VARCHAR(24) NOT NULL DEFAULT 'general',
            description TEXT NOT NULL DEFAULT '',
            archived BOOLEAN NOT NULL DEFAULT false,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (workspace_id, id),
            UNIQUE (workspace_id, name, kind),
            FOREIGN KEY (workspace_id) REFERENCES workspaces(id) ON DELETE CASCADE,
            CHECK (kind IN ('product','service','package','general'))
        )
    """)

    op.execute("""
        CREATE TABLE ops_catalog_items (
            workspace_id UUID NOT NULL,
            id UUID NOT NULL,
            branch_id UUID,
            category_id UUID,
            kind VARCHAR(20) NOT NULL,
            sku VARCHAR(80),
            name VARCHAR(180) NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            pricing_mode VARCHAR(24) NOT NULL DEFAULT 'fixed',
            price_minor BIGINT CHECK (price_minor IS NULL OR price_minor >= 0),
            currency VARCHAR(3) NOT NULL DEFAULT 'INR',
            duration_minutes INTEGER CHECK (duration_minutes IS NULL OR duration_minutes >= 1),
            buffer_minutes INTEGER NOT NULL DEFAULT 0 CHECK (buffer_minutes >= 0),
            stock_managed BOOLEAN NOT NULL DEFAULT false,
            low_stock_threshold INTEGER NOT NULL DEFAULT 0 CHECK (low_stock_threshold >= 0),
            available BOOLEAN NOT NULL DEFAULT true,
            effective_from TIMESTAMPTZ,
            expires_at TIMESTAMPTZ,
            variants JSONB NOT NULL DEFAULT '[]'::jsonb,
            price_history JSONB NOT NULL DEFAULT '[]'::jsonb,
            custom JSONB NOT NULL DEFAULT '{}'::jsonb,
            archived BOOLEAN NOT NULL DEFAULT false,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (workspace_id, id),
            FOREIGN KEY (workspace_id, branch_id) REFERENCES branches(workspace_id, id) ON DELETE RESTRICT,
            FOREIGN KEY (workspace_id, category_id) REFERENCES ops_categories(workspace_id, id) ON DELETE RESTRICT,
            CHECK (kind IN ('product','service','package')),
            CHECK (pricing_mode IN ('fixed','starting','variable','quotation_required','unavailable'))
        )
    """)
    op.execute("CREATE INDEX ix_ops_catalog_ws ON ops_catalog_items(workspace_id, kind, archived)")

    op.execute("""
        CREATE TABLE ops_resources (
            workspace_id UUID NOT NULL,
            id UUID NOT NULL,
            branch_id UUID,
            resource_type VARCHAR(60) NOT NULL,
            name VARCHAR(180) NOT NULL,
            supported_service_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
            working_hours JSONB NOT NULL DEFAULT '{}'::jsonb,
            capacity INTEGER NOT NULL DEFAULT 1 CHECK (capacity >= 1),
            timezone VARCHAR(80) NOT NULL DEFAULT 'Asia/Kolkata',
            holidays JSONB NOT NULL DEFAULT '[]'::jsonb,
            leave_periods JSONB NOT NULL DEFAULT '[]'::jsonb,
            booking_rules JSONB NOT NULL DEFAULT '{}'::jsonb,
            attributes JSONB NOT NULL DEFAULT '{}'::jsonb,
            active BOOLEAN NOT NULL DEFAULT true,
            archived BOOLEAN NOT NULL DEFAULT false,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (workspace_id, id),
            FOREIGN KEY (workspace_id, branch_id) REFERENCES branches(workspace_id, id) ON DELETE RESTRICT
        )
    """)

    op.execute("""
        CREATE TABLE ops_inventory (
            workspace_id UUID NOT NULL,
            id UUID NOT NULL,
            branch_id UUID,
            item_id UUID NOT NULL,
            quantity_on_hand INTEGER NOT NULL DEFAULT 0 CHECK (quantity_on_hand >= 0),
            reserved_quantity INTEGER NOT NULL DEFAULT 0 CHECK (reserved_quantity >= 0),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (workspace_id, id),
            UNIQUE (workspace_id, item_id, branch_id),
            FOREIGN KEY (workspace_id, item_id) REFERENCES ops_catalog_items(workspace_id, id) ON DELETE CASCADE,
            FOREIGN KEY (workspace_id, branch_id) REFERENCES branches(workspace_id, id) ON DELETE RESTRICT
        )
    """)

    op.execute("""
        CREATE TABLE ops_inventory_movements (
            workspace_id UUID NOT NULL,
            id UUID NOT NULL,
            inventory_id UUID NOT NULL,
            delta INTEGER NOT NULL,
            movement_type VARCHAR(32) NOT NULL,
            reference VARCHAR(160) NOT NULL DEFAULT '',
            idempotency_key VARCHAR(160) NOT NULL,
            actor_id UUID,
            reason TEXT NOT NULL DEFAULT '',
            occurred_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (workspace_id, id),
            UNIQUE (workspace_id, idempotency_key),
            FOREIGN KEY (workspace_id, inventory_id) REFERENCES ops_inventory(workspace_id, id) ON DELETE CASCADE
        )
    """)

    op.execute("""
        CREATE TABLE ops_booking_settings (
            workspace_id UUID PRIMARY KEY REFERENCES workspaces(id) ON DELETE CASCADE,
            authority_mode VARCHAR(20) NOT NULL DEFAULT 'REQUEST_ONLY',
            default_timezone VARCHAR(80) NOT NULL DEFAULT 'Asia/Kolkata',
            min_notice_minutes INTEGER NOT NULL DEFAULT 30 CHECK (min_notice_minutes >= 0),
            max_advance_days INTEGER NOT NULL DEFAULT 90 CHECK (max_advance_days >= 1),
            hold_ttl_seconds INTEGER NOT NULL DEFAULT 300 CHECK (hold_ttl_seconds >= 30),
            working_hours JSONB NOT NULL DEFAULT '{"mon":["09:00","18:00"],"tue":["09:00","18:00"],"wed":["09:00","18:00"],"thu":["09:00","18:00"],"fri":["09:00","18:00"],"sat":["09:00","14:00"]}'::jsonb,
            holidays JSONB NOT NULL DEFAULT '[]'::jsonb,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CHECK (authority_mode IN ('INTERNAL','EXTERNAL','REQUEST_ONLY','DISABLED'))
        )
    """)

    op.execute("""
        CREATE TABLE ops_appointments (
            workspace_id UUID NOT NULL,
            id UUID NOT NULL,
            branch_id UUID,
            contact_id UUID,
            service_id UUID,
            resource_id UUID,
            employee_id UUID,
            booking_ref VARCHAR(40) NOT NULL,
            start_at TIMESTAMPTZ NOT NULL,
            end_at TIMESTAMPTZ NOT NULL,
            duration_minutes INTEGER NOT NULL CHECK (duration_minutes >= 1),
            timezone VARCHAR(80) NOT NULL DEFAULT 'Asia/Kolkata',
            status VARCHAR(24) NOT NULL DEFAULT 'HOLD',
            authority_mode VARCHAR(20) NOT NULL DEFAULT 'INTERNAL',
            source VARCHAR(40) NOT NULL DEFAULT 'panel',
            confirmation_digest VARCHAR(64),
            hold_expires_at TIMESTAMPTZ,
            idempotency_key VARCHAR(160) NOT NULL,
            notes TEXT NOT NULL DEFAULT '',
            cancel_reason TEXT,
            rescheduled_from UUID,
            created_by UUID,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (workspace_id, id),
            UNIQUE (workspace_id, booking_ref),
            UNIQUE (workspace_id, idempotency_key),
            FOREIGN KEY (workspace_id, branch_id) REFERENCES branches(workspace_id, id) ON DELETE RESTRICT,
            FOREIGN KEY (workspace_id, contact_id) REFERENCES crm_contacts(workspace_id, id) ON DELETE RESTRICT,
            FOREIGN KEY (workspace_id, service_id) REFERENCES ops_catalog_items(workspace_id, id) ON DELETE RESTRICT,
            FOREIGN KEY (workspace_id, resource_id) REFERENCES ops_resources(workspace_id, id) ON DELETE RESTRICT,
            CHECK (end_at > start_at),
            CHECK (status IN ('REQUESTED','VALIDATING','HOLD','AWAITING_CONFIRMATION','CONFIRMED','RESCHEDULED','CANCELLED','COMPLETED','NO_SHOW','EXPIRED','FAILED'))
        )
    """)
    op.execute("CREATE INDEX ix_ops_appointments_slot ON ops_appointments(workspace_id, resource_id, start_at, end_at)")
    op.execute("CREATE INDEX ix_ops_appointments_contact ON ops_appointments(workspace_id, contact_id)")

    op.execute("""
        CREATE TABLE ops_appointment_history (
            workspace_id UUID NOT NULL,
            id UUID NOT NULL,
            appointment_id UUID NOT NULL,
            from_status VARCHAR(24),
            to_status VARCHAR(24) NOT NULL,
            actor_id UUID,
            reason TEXT NOT NULL DEFAULT '',
            occurred_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (workspace_id, id),
            FOREIGN KEY (workspace_id, appointment_id) REFERENCES ops_appointments(workspace_id, id) ON DELETE CASCADE
        )
    """)

    tables = (
        "ops_categories", "ops_catalog_items", "ops_resources",
        "ops_inventory", "ops_inventory_movements", "ops_booking_settings",
        "ops_appointments", "ops_appointment_history",
    )
    for table in tables:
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

    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON ops_categories, ops_catalog_items, ops_resources, ops_inventory, ops_booking_settings, ops_appointments TO voice_runtime")
    op.execute("GRANT SELECT, INSERT ON ops_inventory_movements, ops_appointment_history TO voice_runtime")


def downgrade():
    for table in ("ops_appointment_history", "ops_appointments", "ops_booking_settings",
                  "ops_inventory_movements", "ops_inventory", "ops_resources",
                  "ops_catalog_items", "ops_categories"):
        op.drop_table(table)
