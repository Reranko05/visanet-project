# app/db.py
import os
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, declarative_base
from dotenv import load_dotenv

load_dotenv()

# default to sqlite for quick local dev if DATABASE_URL not set
DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./dev.db")

# engine & session factory
engine = create_engine(DATABASE_URL, future=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)

# single declarative Base for the whole app
Base = declarative_base()

def init_db():
    # Lazy import models so they subclass the same Base defined here
    # Importing inside function avoids circular import timing issues
    import app.models as _models  # noqa: F401
    Base.metadata.create_all(bind=engine)
