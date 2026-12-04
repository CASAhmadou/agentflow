"""Stockage SQLite (SQLAlchemy) des workflows et des exécutions."""
from __future__ import annotations

import os
from datetime import datetime, timezone

from sqlalchemy import JSON, DateTime, ForeignKey, String, Text, create_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

from app.securite import BASE_DIR

URL = os.getenv("AGENTFLOW_DB", f"sqlite:///{BASE_DIR / 'agentflow.db'}")
engine = create_engine(URL, connect_args={"check_same_thread": False})
Session = sessionmaker(engine, expire_on_commit=False)


def maintenant() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class WorkflowDB(Base):
    __tablename__ = "workflows"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    name: Mapped[str] = mapped_column(String)
    contenu: Mapped[dict] = mapped_column(JSON)
    cree_le: Mapped[datetime] = mapped_column(DateTime, default=maintenant)
    modifie_le: Mapped[datetime] = mapped_column(DateTime, default=maintenant, onupdate=maintenant)


class RunDB(Base):
    __tablename__ = "runs"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    workflow_id: Mapped[str] = mapped_column(ForeignKey("workflows.id"))
    thread_id: Mapped[str] = mapped_column(String)
    message: Mapped[str] = mapped_column(Text)
    statut: Mapped[str] = mapped_column(String, default="en_cours")
    evenements: Mapped[list] = mapped_column(JSON, default=list)
    cree_le: Mapped[datetime] = mapped_column(DateTime, default=maintenant)
    termine_le: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


def init_db() -> None:
    Base.metadata.create_all(engine)
