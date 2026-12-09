from alembic import context

from expense_service.database import DATABASE_URL, engine
from expense_service.models import Category

# Import models to populate declarative metadata.
target_metadata = Category.metadata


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
