# -*- coding: utf-8 -*-
"""数据库接入：优先 DATABASE_URL（客户自有 PostgreSQL），否则起内嵌 PG。

EVAL-001 的表由上游工单负责；本单只声明其既有形态并在真实 PG 上建出来，
以便 eval-sync 有落点可测。真实集成时这部分换成上游的 Alembic 迁移即可。
"""
from __future__ import annotations
import os
import uuid
from datetime import datetime, timezone

from sqlalchemy import (Column, DateTime, Integer, String, Text, UniqueConstraint,
                        create_engine, text)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import declarative_base, sessionmaker

Base = declarative_base()


def utcnow():
    return datetime.now(timezone.utc)


class EvalSuiteRow(Base):
    __tablename__ = "eval_suite"
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    org_id = Column(UUID(as_uuid=True), nullable=False)
    site_id = Column(UUID(as_uuid=True), nullable=True)
    suite_key = Column(String(120), nullable=False)
    tool = Column(String(120), nullable=False)
    version = Column(Integer, nullable=False)
    description = Column(Text, nullable=False)
    pass_threshold = Column(Integer, nullable=False)   # 万分之一，避免浮点
    scorer = Column(String(24), nullable=False)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    created_by = Column(UUID(as_uuid=True), nullable=True)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    deleted_at = Column(DateTime(timezone=True), nullable=True)
    __table_args__ = (UniqueConstraint("org_id", "suite_key", "version",
                                       name="uq_eval_suite_org_key_version"),)


class EvalCaseRow(Base):
    __tablename__ = "eval_case"
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    org_id = Column(UUID(as_uuid=True), nullable=False)
    site_id = Column(UUID(as_uuid=True), nullable=True)
    suite_id = Column(UUID(as_uuid=True), nullable=False)
    case_key = Column(String(120), nullable=False)
    input = Column(JSONB, nullable=False)
    context = Column(JSONB, nullable=False)
    expected_points = Column(JSONB, nullable=False)
    forbidden_points = Column(JSONB, nullable=False, default=list)
    reference_output = Column(JSONB, nullable=True)
    tags = Column(JSONB, nullable=False, default=list)
    difficulty = Column(String(16), nullable=False)
    weight = Column(Integer, nullable=False)
    content_hash = Column(String(64), nullable=False)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    created_by = Column(UUID(as_uuid=True), nullable=True)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    deleted_at = Column(DateTime(timezone=True), nullable=True)
    # 幂等的物理保证：同一套件版本下 case_key 唯一
    __table_args__ = (UniqueConstraint("suite_id", "case_key",
                                       name="uq_eval_case_suite_key"),)


_engine = None
_Session = None


def get_engine():
    global _engine, _Session
    if _engine is None:
        url = os.environ.get("DATABASE_URL")
        if not url:
            import pgserver
            d = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                             ".pgdata")
            srv = pgserver.get_server(os.path.abspath(d))
            url = srv.get_uri()
            os.environ["DATABASE_URL"] = url
        if url.startswith("postgresql://"):
            url = "postgresql+psycopg2://" + url[len("postgresql://"):]
        _engine = create_engine(url, pool_pre_ping=True, future=True)
        _Session = sessionmaker(bind=_engine, expire_on_commit=False, future=True)
    return _engine


def SessionLocal():
    get_engine()
    return _Session()


def server_version():
    with get_engine().connect() as c:
        return c.execute(text("SHOW server_version")).scalar()
