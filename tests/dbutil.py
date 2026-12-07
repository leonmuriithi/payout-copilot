"""Shared helpers for tests that need a real database (SQLite by default, PostgreSQL in CI)."""
import os
from decimal import Decimal

from app.db import Base, make_engine, make_session_factory
from app.models import ExchangeRate, User, utcnow
from app.security import hash_password


def fresh_session_factory():
    engine = make_engine(os.getenv("TEST_DATABASE_URL", "sqlite://"))
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    factory = make_session_factory(engine)
    with factory() as session:
        for code, rate in {"KES": "0.0077", "EUR": "1.08"}.items():
            session.add(ExchangeRate(currency=code, usd_per_unit=Decimal(rate), as_of=utcnow()))
        session.commit()
    return factory


def add_user(factory, username, role, password="pw"):
    with factory() as session:
        session.add(User(username=username, role=role,
                         password_hash=hash_password(password, iterations=1000)))
        session.commit()
