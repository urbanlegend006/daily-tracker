"""Create audit and request history tables in the operational database."""
from collections.abc import Sequence
import app.models  # noqa: F401
from alembic import op
from app.database import Base

revision: str = "c4e92b17a65d"
down_revision: str | None = "da3b6f281c04"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    Base.metadata.create_all(bind, tables=[
        Base.metadata.tables["audit_logs"],
        Base.metadata.tables["audit_events"],
        Base.metadata.tables["request_logs"],
        Base.metadata.tables["activity_retention"],
    ])


def downgrade() -> None:
    bind = op.get_bind()
    Base.metadata.drop_all(bind, tables=[
        Base.metadata.tables["activity_retention"],
        Base.metadata.tables["request_logs"],
        Base.metadata.tables["audit_events"],
        Base.metadata.tables["audit_logs"],
    ])
