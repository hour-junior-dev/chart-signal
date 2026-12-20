"""initial

Revision ID: 2f2952ab8494
Revises:
Create Date: 2026-12-16 09:37:16.861899

"""

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = "2f2952ab8494"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "signals",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("ticket", sa.String(length=64), nullable=False),
        sa.Column("symbol", sa.String(length=20), nullable=False),
        sa.Column("direction", sa.String(length=10), nullable=False),
        sa.Column("entry_price", sa.Float(), nullable=False),
        sa.Column("stop_loss", sa.Float(), nullable=False),
        sa.Column("take_profit_1", sa.Float(), nullable=False),
        sa.Column("take_profit_2", sa.Float(), nullable=True),
        sa.Column("lot_size", sa.Float(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("source", sa.String(length=30), nullable=False),
        sa.Column("confidence", sa.Integer(), nullable=False),
        sa.Column("timeframe", sa.String(length=10), nullable=False),
        sa.Column("ai_reasoning", sa.Text(), nullable=True),
        sa.Column("meta_data", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("grade", sa.String(length=10), nullable=True),
        sa.Column("grade_r", sa.Float(), nullable=True),
        sa.Column("max_favorable_r", sa.Float(), nullable=True),
        sa.Column("max_adverse_r", sa.Float(), nullable=True),
        sa.Column("graded_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("ticket"),
    )
    op.create_index("ix_signals_ticket", "signals", ["ticket"], unique=True)
    op.create_index("ix_signals_symbol", "signals", ["symbol"], unique=False)
    op.create_index("ix_signals_status", "signals", ["status"], unique=False)
    op.create_index("ix_signals_source", "signals", ["source"], unique=False)
    op.create_index("ix_signals_created_at", "signals", ["created_at"], unique=False)
    op.create_index("ix_signals_closed_at", "signals", ["closed_at"], unique=False)
    op.create_index("ix_signals_grade", "signals", ["grade"], unique=False)
    op.create_index("ix_signals_symbol_status_created", "signals", ["symbol", "status", "created_at"], unique=False)
    op.create_index("ix_signals_source_created", "signals", ["source", "created_at"], unique=False)

    op.create_table(
        "candles",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("symbol", sa.String(length=20), nullable=False),
        sa.Column("timeframe", sa.String(length=10), nullable=False),
        sa.Column("open_price", sa.Float(), nullable=False),
        sa.Column("high_price", sa.Float(), nullable=False),
        sa.Column("low_price", sa.Float(), nullable=False),
        sa.Column("close_price", sa.Float(), nullable=False),
        sa.Column("volume", sa.Float(), nullable=False),
        sa.Column("timestamp", sa.DateTime(), nullable=False),
        sa.Column("source", sa.String(length=30), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("symbol", "timeframe", "timestamp", name="uq_candle_symbol_tf_ts"),
    )
    op.create_index("ix_candles_symbol", "candles", ["symbol"], unique=False)
    op.create_index("ix_candles_timeframe", "candles", ["timeframe"], unique=False)
    op.create_index("ix_candles_timestamp", "candles", ["timestamp"], unique=False)
    op.create_index("ix_candles_symbol_tf_ts", "candles", ["symbol", "timeframe", "timestamp"], unique=False)

    op.create_table(
        "track_record_snapshots",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("period", sa.String(length=20), nullable=False),
        sa.Column("period_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("period_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("total_trades", sa.Integer(), nullable=False),
        sa.Column("wins", sa.Integer(), nullable=False),
        sa.Column("losses", sa.Integer(), nullable=False),
        sa.Column("win_rate", sa.Float(), nullable=False),
        sa.Column("profit_factor", sa.Float(), nullable=True),
        sa.Column("total_r", sa.Float(), nullable=False),
        sa.Column("avg_r", sa.Float(), nullable=False),
        sa.Column("max_drawdown_r", sa.Float(), nullable=False),
        sa.Column("expectancy", sa.Float(), nullable=False),
        sa.Column("breakdown_by_symbol", sa.JSON(), nullable=True),
        sa.Column("breakdown_by_source", sa.JSON(), nullable=True),
        sa.Column("breakdown_by_hour", sa.JSON(), nullable=True),
        sa.Column("breakdown_by_grade", sa.JSON(), nullable=True),
        sa.Column("equity_curve", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("period", "period_start", name="uq_track_record_period"),
    )
    op.create_index("ix_track_record_snapshots_period", "track_record_snapshots", ["period"], unique=False)
    op.create_index("ix_track_record_snapshots_period_start", "track_record_snapshots", ["period_start"], unique=False)

    op.create_table(
        "app_settings",
        sa.Column("key", sa.String(length=100), nullable=False),
        sa.Column("value", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("key"),
    )


def downgrade() -> None:
    op.drop_index("ix_track_record_snapshots_period_start", table_name="track_record_snapshots")
    op.drop_index("ix_track_record_snapshots_period", table_name="track_record_snapshots")
    op.drop_table("track_record_snapshots")
    op.drop_index("ix_candles_symbol_tf_ts", table_name="candles")
    op.drop_index("ix_candles_timestamp", table_name="candles")
    op.drop_index("ix_candles_timeframe", table_name="candles")
    op.drop_index("ix_candles_symbol", table_name="candles")
    op.drop_table("candles")
    op.drop_index("ix_signals_source_created", table_name="signals")
    op.drop_index("ix_signals_symbol_status_created", table_name="signals")
    op.drop_index("ix_signals_grade", table_name="signals")
    op.drop_index("ix_signals_closed_at", table_name="signals")
    op.drop_index("ix_signals_created_at", table_name="signals")
    op.drop_index("ix_signals_source", table_name="signals")
    op.drop_index("ix_signals_status", table_name="signals")
    op.drop_index("ix_signals_symbol", table_name="signals")
    op.drop_index("ix_signals_ticket", table_name="signals")
    op.drop_table("signals")
    op.drop_table("app_settings")
