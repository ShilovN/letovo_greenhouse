import asyncio
from alembic import context
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy import text
from common.config import settings
from common.models import Base

def run(connection):
    context.configure(connection=connection, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()

async def main():
    engine = create_async_engine(settings.database_url)
    async with engine.connect() as connection:
        await connection.execute(text('SELECT pg_advisory_lock(78234912)'))
        try:
            await connection.run_sync(run)
            await connection.commit()
        finally:
            await connection.execute(text('SELECT pg_advisory_unlock(78234912)'))
    await engine.dispose()

asyncio.run(main())
