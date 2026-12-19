import argparse
import asyncio
import logging

from pydantic import SecretStr, ValidationError
from sqlalchemy.exc import SQLAlchemyError

from app.api.news.cloudflare import CloudflareNewsTopicError, create_cloudflare_client
from app.api.news.ingestion import (
    CollectionResult,
    NewsTopicAssignmentResult,
    assign_pending_news_topics,
    collect_news_once,
)
from app.api.news.rss import create_rss_client
from app.config.base import NewsWorkerSettings, load_news_worker_settings
from app.config.color_logging import ColorFormatter
from app.db.session import create_database

logger = logging.getLogger(__name__)


class _MissingCloudflareSettingsError(Exception):
    """Режимы с разметкой требуют account ID и токен Cloudflare."""


def _require_cloudflare_settings(settings: NewsWorkerSettings) -> tuple[str, SecretStr]:
    """Возвращает обязательные настройки Cloudflare или безопасно завершает разметку."""
    account_id = settings.cloudflare_account_id
    api_token = settings.cloudflare_api_token
    if account_id is None or api_token is None:
        raise _MissingCloudflareSettingsError
    return account_id, api_token


def _positive_int(value: str) -> int:
    """Разбирает положительное целое для --max-batches."""
    try:
        parsed = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError("must be a positive integer") from None
    if parsed < 1:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return parsed


async def _collect() -> CollectionResult:
    database = create_database(load_news_worker_settings())
    try:
        async with create_rss_client() as client:
            return await collect_news_once(client, database.session_maker)
    finally:
        await database.engine.dispose()


async def _run_once(
    max_batches: int | None,
) -> tuple[CollectionResult, NewsTopicAssignmentResult]:
    settings = load_news_worker_settings()
    account_id, api_token = _require_cloudflare_settings(settings)
    database = create_database(settings)
    try:
        async with (
            create_rss_client() as rss_client,
            create_cloudflare_client() as cloudflare_client,
        ):
            collection = await collect_news_once(rss_client, database.session_maker)
            topics = await assign_pending_news_topics(
                cloudflare_client,
                database.session_maker,
                account_id=account_id,
                api_token=api_token,
                max_batches=max_batches,
            )
            return collection, topics
    finally:
        await database.engine.dispose()


async def _run_process_only(max_batches: int | None) -> NewsTopicAssignmentResult:
    settings = load_news_worker_settings()
    account_id, api_token = _require_cloudflare_settings(settings)
    database = create_database(settings)
    try:
        async with create_cloudflare_client() as cloudflare_client:
            return await assign_pending_news_topics(
                cloudflare_client,
                database.session_maker,
                account_id=account_id,
                api_token=api_token,
                max_batches=max_batches,
            )
    finally:
        await database.engine.dispose()


def _configure_logging() -> None:
    """Настраивает консольный вывод воркера с цветом по уровню."""
    handler = logging.StreamHandler()
    handler.setFormatter(ColorFormatter("%(levelname)s %(message)s"))
    logging.basicConfig(level=logging.INFO, handlers=[handler])


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    """Разбирает режим запуска и ограничение пачек из аргументов командной строки."""
    parser = argparse.ArgumentParser(description="Collect and label RSS news in PostgreSQL.")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--collect-only", action="store_true", help="Run RSS collection once.")
    mode.add_argument(
        "--collect-and-process",
        action="store_true",
        help="Collect RSS and assign pending news topics once.",
    )
    mode.add_argument(
        "--process-only",
        action="store_true",
        help="Assign pending news topics without collecting RSS.",
    )
    parser.add_argument(
        "--max-batches",
        type=_positive_int,
        default=None,
        help=(
            "Maximum topic batches with --collect-and-process or --process-only "
            "(default: all pending)."
        ),
    )
    args = parser.parse_args(argv)
    if args.collect_only and args.max_batches is not None:
        parser.error("--max-batches requires --collect-and-process or --process-only")
    return args


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    _configure_logging()

    if args.collect_only:
        try:
            collection = asyncio.run(_collect())
        except (ValidationError, SQLAlchemyError, OSError) as error:
            logger.error("News collection failed: reason=%s", type(error).__name__)
            return 1
        logger.info(
            "News collection finished: feeds_read=%d articles_added=%d unavailable_feeds=%s",
            collection.feeds_read,
            collection.articles_added,
            ",".join(collection.unavailable_feeds) or "none",
        )
        return 0 if collection.feeds_read else 1

    max_batches = args.max_batches
    if args.process_only:
        try:
            topics = asyncio.run(_run_process_only(max_batches))
        except _MissingCloudflareSettingsError:
            logger.error("News worker failed: reason=MissingCloudflareSettings")
            return 1
        except (
            ValidationError,
            SQLAlchemyError,
            OSError,
            CloudflareNewsTopicError,
        ) as error:
            logger.error("News worker failed: reason=%s", type(error).__name__)
            return 1
        logger.info(
            "News topics assigned: batches_processed=%d articles_updated=%d",
            topics.batches_processed,
            topics.articles_updated,
        )
        return 0

    try:
        collection, topics = asyncio.run(_run_once(max_batches))
    except _MissingCloudflareSettingsError:
        logger.error("News worker failed: reason=MissingCloudflareSettings")
        return 1
    except (
        ValidationError,
        SQLAlchemyError,
        OSError,
        CloudflareNewsTopicError,
    ) as error:
        logger.error("News worker failed: reason=%s", type(error).__name__)
        return 1
    logger.info(
        "News collection finished: feeds_read=%d articles_added=%d unavailable_feeds=%s",
        collection.feeds_read,
        collection.articles_added,
        ",".join(collection.unavailable_feeds) or "none",
    )
    logger.info(
        "News topics assigned: batches_processed=%d articles_updated=%d",
        topics.batches_processed,
        topics.articles_updated,
    )
    return 0 if collection.feeds_read else 1


if __name__ == "__main__":
    raise SystemExit(main())
