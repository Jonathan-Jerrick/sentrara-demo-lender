"""The lender's tables.

Revision ID: 0001_initial
"""

from __future__ import annotations

from alembic import op

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE borrowers (
            id VARCHAR(40) PRIMARY KEY,
            profile VARCHAR(24) NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            last_seen_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            consent_training BOOLEAN NOT NULL DEFAULT false
        )
    """)
    op.execute("""
        CREATE TABLE conversations (
            id UUID PRIMARY KEY,
            borrower_id VARCHAR(40) NOT NULL REFERENCES borrowers (id) ON DELETE CASCADE,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    op.execute("CREATE INDEX ix_conversations_borrower_id ON conversations (borrower_id)")
    op.execute("""
        CREATE TABLE messages (
            id UUID PRIMARY KEY,
            conversation_id UUID NOT NULL REFERENCES conversations (id) ON DELETE CASCADE,
            borrower_id VARCHAR(40) NOT NULL REFERENCES borrowers (id) ON DELETE CASCADE,
            role VARCHAR(16) NOT NULL,
            ciphertext TEXT NOT NULL,
            nonce VARCHAR(32) NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            call_id VARCHAR(64),
            outcome VARCHAR(24),
            redacted_types VARCHAR(200) NOT NULL DEFAULT '',
            sources JSON NOT NULL DEFAULT '[]',
            refusal_code VARCHAR(48),
            refusal_message TEXT,
            finish_reason VARCHAR(32),
            retry_at TIMESTAMPTZ,
            resets_on VARCHAR(32),
            idempotency_key VARCHAR(80)
        )
    """)
    op.execute("CREATE INDEX ix_messages_conversation_id ON messages (conversation_id)")
    op.execute("CREATE INDEX ix_messages_borrower_id ON messages (borrower_id)")
    op.execute("""
        CREATE TABLE disputes (
            id VARCHAR(64) PRIMARY KEY,
            message_id UUID NOT NULL UNIQUE REFERENCES messages (id) ON DELETE CASCADE,
            borrower_id VARCHAR(40) NOT NULL REFERENCES borrowers (id) ON DELETE CASCADE,
            call_id VARCHAR(64) NOT NULL,
            reason VARCHAR(32) NOT NULL,
            status VARCHAR(16) NOT NULL,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    op.execute("CREATE INDEX ix_disputes_borrower_id ON disputes (borrower_id)")
    op.execute("""
        CREATE TABLE data_requests (
            id VARCHAR(64) PRIMARY KEY,
            borrower_id VARCHAR(40) NOT NULL REFERENCES borrowers (id) ON DELETE CASCADE,
            type VARCHAR(24) NOT NULL,
            status VARCHAR(24) NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            report_ciphertext TEXT,
            report_nonce VARCHAR(32)
        )
    """)
    op.execute("CREATE INDEX ix_data_requests_borrower_id ON data_requests (borrower_id)")
    op.execute("""
        CREATE TABLE counters (
            key VARCHAR(120) PRIMARY KEY,
            count INTEGER NOT NULL DEFAULT 0,
            expires_at TIMESTAMPTZ NOT NULL
        )
    """)


def downgrade() -> None:
    op.execute("DROP TABLE counters")
    op.execute("DROP TABLE data_requests")
    op.execute("DROP TABLE disputes")
    op.execute("DROP TABLE messages")
    op.execute("DROP TABLE conversations")
    op.execute("DROP TABLE borrowers")
