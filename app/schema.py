# -*- coding: utf-8 -*-
"""Schema 的唯一入口：重置 public schema 后按 alembic 迁移链建表。

不在 app 启动时 create_all：那会和 alembic 迁移打架（谁先跑谁赢，后跑的
DuplicateTable）。本单验收要求迁移可执行，所以建表权归迁移。
"""
from __future__ import annotations
import os
from alembic import command
from alembic.config import Config
from sqlalchemy import text


def _cfg():
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    c = Config(os.path.join(here, "alembic.ini"))
    c.set_main_option("script_location", os.path.join(here, "alembic"))
    return c


def reset_schema(engine=None):
    from app.db import get_engine
    eng = engine or get_engine()
    with eng.begin() as c:
        c.execute(text("DROP SCHEMA IF EXISTS public CASCADE"))
        c.execute(text("CREATE SCHEMA public"))
    return eng


def reset_and_migrate(engine=None):
    eng = reset_schema(engine)
    command.upgrade(_cfg(), "head")
    return eng
