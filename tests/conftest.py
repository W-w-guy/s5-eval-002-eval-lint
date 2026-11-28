# -*- coding: utf-8 -*-
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIX = os.path.join(HERE, "data", "fixtures")
VALID = os.path.join(FIX, "valid", "suite-demo")
INVALID = os.path.join(FIX, "invalid")

# 六类错误 -> (夹具目录, 期望错误码) 硬编码，不靠遍历目录推断
SIX = [
    ("json_broken", "E001_JSON"),
    ("missing_field", "E002_FIELD"),
    ("points_too_few", "E003_POINTS"),
    ("duplicate_key", "E004_DUPKEY"),
    ("tag_not_whitelisted", "E005_TAG"),
    ("context_file_missing", "E006_CTXFILE"),
]


@pytest.fixture(scope="session")
def six():
    return SIX


@pytest.fixture(scope="session")
def valid_dir():
    return VALID


@pytest.fixture(scope="session")
def invalid_dir():
    return INVALID
