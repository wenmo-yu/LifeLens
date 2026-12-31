"""Track the records created by the one-click sample workspace per owner."""

from datetime import datetime

from sqlalchemy import JSON, DateTime, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class PersonalSampleWorkspace(Base):
    """Manifest of sample entities so clearing removes only what was seeded."""

    __tablename__ = "personal_sample_workspaces"

    user_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    manifest: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
