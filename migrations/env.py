import os
from alembic import context
from server.database import make_engine
from server.crm_models import Base

engine = make_engine(os.getenv("MIGRATION_DATABASE_URL", ""))
try:
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=Base.metadata)
        with context.begin_transaction():
            context.run_migrations()
finally:
    engine.dispose()

