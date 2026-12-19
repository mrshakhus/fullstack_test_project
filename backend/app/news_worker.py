import argparse
import asyncio
import logging

from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError

from app.api.news.ingestion import CollectionResult, collect_news_once
from app.api.news.rss import create_rss_client
from app.config.base import load_news_worker_settings
from app.db.session import create_database

logger = logging.getLogger(__name__)


async def _collect() -> CollectionResult:
    database = create_database(load_news_worker_settings())
    try:
        async with create_rss_client() as client:
            return await collect_news_once(client, database.session_maker)
    finally:
        await database.engine.dispose()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Collect RSS news into PostgreSQL.")
    parser.add_argument(
        "--collect-only", action="store_true", required=True, help="Run RSS collection once."
    )
    parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        result = asyncio.run(_collect())
    except (ValidationError, SQLAlchemyError, OSError) as error:
        logger.error("News collection failed: reason=%s", type(error).__name__)
        return 1
    logger.info(
        "News collection finished: feeds_read=%d articles_added=%d unavailable_feeds=%s",
        result.feeds_read,
        result.articles_added,
        ",".join(result.unavailable_feeds) or "none",
    )
    return 0 if result.feeds_read else 1


if __name__ == "__main__":
    raise SystemExit(main())
