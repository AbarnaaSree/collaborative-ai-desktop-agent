
from math import ceil

from sqlalchemy import create_engine, event
from sqlalchemy.engine import make_url
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.core.config import settings


def _set_sqlite_foreign_keys(dbapi_connection, _connection_record) -> None:
    """Enable FK checks before a new SQLite connection starts a transaction."""

    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("PRAGMA foreign_keys=ON")
    finally:
        cursor.close()


def configure_sqlite_foreign_keys(sqlalchemy_engine) -> None:
    """Install per-connection FK enforcement on SQLite engines only."""

    if sqlalchemy_engine.dialect.name == "sqlite":
        event.listen(sqlalchemy_engine, "connect", _set_sqlite_foreign_keys)


# Database connection configuration
database_url = make_url(settings.DATABASE_URL)
connect_timeout = ceil(settings.HEALTH_CHECK_TIMEOUT_SECONDS)
connect_args = {}

if database_url.get_backend_name() == "sqlite":
    connect_args = {
        "check_same_thread": False,
        "timeout": settings.HEALTH_CHECK_TIMEOUT_SECONDS,
    }
elif database_url.drivername in {
    "postgresql",
    "postgresql+psycopg",
    "postgresql+psycopg2",
    "mysql",
    "mysql+mysqldb",
    "mysql+pymysql",
    "mariadb+mariadbconnector",
}:
    connect_args = {"connect_timeout": connect_timeout}


# Create database engine
engine_options = {
    "connect_args": connect_args,
    "pool_pre_ping": True,
}
if not (
    database_url.get_backend_name() == "sqlite"
    and database_url.database in (None, "", ":memory:")
):
    engine_options["pool_timeout"] = settings.HEALTH_CHECK_TIMEOUT_SECONDS

engine = create_engine(settings.DATABASE_URL, **engine_options)
configure_sqlite_foreign_keys(engine)


# Create database session factory
SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    autocommit=False,
    expire_on_commit=False,
)


# Base class for all database models
class Base(DeclarativeBase):
    pass


def get_db():
    """Provide a database session and close it after use."""

    db = SessionLocal()

    try:
        yield db
    finally:
        db.close()
