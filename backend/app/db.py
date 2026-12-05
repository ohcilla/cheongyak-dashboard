import os

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from . import config  # noqa: F401  (backend/.env를 먼저 읽는다)


def _normalize(url: str) -> str:
    """PC는 SQLite, 클라우드는 PostgreSQL(Neon). 서비스가 주는 'postgres://' 주소도 받아 준다."""
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    if url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://"):]  # psycopg 3 드라이버
    return url


DATABASE_URL = _normalize(os.getenv("DATABASE_URL") or "sqlite:///./cheongyak.db")
IS_SQLITE = DATABASE_URL.startswith("sqlite")

engine = create_engine(
    DATABASE_URL,
    # SQLite: 스케줄러 스레드와 웹 요청이 동시에 쓸 수 있으므로 잠금이 풀릴 때까지 최대 15초 기다린다
    # PostgreSQL: Neon은 쉬면 연결이 끊기므로, 쓰기 전에 연결이 살아 있는지 확인하고 5분마다 새로 연다
    # Neon의 연결 풀(pgbouncer) 주소를 써도 문제없도록 서버 측 prepared statement를 끈다
    connect_args={"check_same_thread": False, "timeout": 15} if IS_SQLITE else {"prepare_threshold": None},
    pool_pre_ping=not IS_SQLITE,
    pool_recycle=300 if not IS_SQLITE else -1,
)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
