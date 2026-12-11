import os
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

def make_session_factory(url=None):
    engine = create_engine(url or os.getenv("MEDTRACK_DB", "sqlite:///medtrack.db"),
                           connect_args={"timeout": 15})
    @event.listens_for(engine, "connect")
    def enable_foreign_keys(conn, _):
        conn.execute("PRAGMA foreign_keys=ON")
    from database.models import Base
    Base.metadata.create_all(engine)
    return sessionmaker(engine, expire_on_commit=False)
