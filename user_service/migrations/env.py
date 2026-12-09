from alembic import context

from user_service.database import DATABASE_URL, engine
from user_service.models import User

# Import User so the declarative metadata contains its table.
target_metadata = User.metadata


if context.is_offline_mode():
    context.configure(
        url=DATABASE_URL, target_metadata=target_metadata, literal_binds=True
    )
    with context.begin_transaction():
        context.run_migrations()
else:
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()
