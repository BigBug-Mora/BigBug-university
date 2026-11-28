"""SQLAlchemy transactions; no connections are retained across prefork workers."""
from contextlib import contextmanager
from functools import lru_cache
from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool


@lru_cache(maxsize=8)
def engine(url):
    if url.startswith("postgresql://"):
        url = url.replace("postgresql://", "postgresql+psycopg://", 1)
    return create_engine(url, poolclass=NullPool, hide_parameters=True,
                         connect_args={"connect_timeout": 3, "options": "-c statement_timeout=5000"})


@contextmanager
def transaction(settings):
    with engine(settings.database_url).begin() as connection:
        yield connection


def one(db, statement, params=()):
    return db.exec_driver_sql(statement, params).mappings().first()


def rows(db, statement, params=()):
    return db.exec_driver_sql(statement, params).mappings().all()
