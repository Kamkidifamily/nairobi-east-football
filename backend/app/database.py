
import os
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, DeclarativeBase

raw_database_url = os.getenv(
    "DATABASE_URL",
    "sqlite:///./nairobi_east.db"
)

# Convert Render's PostgreSQL URL to the psycopg driver format
if raw_database_url.startswith("postgres://"):
    DATABASE_URL = raw_database_url.replace(
        "postgres://",
        "postgresql+psycopg://",
        1
    )
elif raw_database_url.startswith("postgresql://"):
    DATABASE_URL = raw_database_url.replace(
        "postgresql://",
        "postgresql+psycopg://",
        1
    )
else:
    DATABASE_URL = raw_database_url

connect_args = (
    {"check_same_thread": False}
    if DATABASE_URL.startswith("sqlite")
    else {}
)

engine = create_engine(
    DATABASE_URL,
    connect_args=connect_args,
    pool_pre_ping=True
)

SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine
)


class Base(DeclarativeBase):
    pass


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
