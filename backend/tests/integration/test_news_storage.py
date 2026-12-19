import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from uuid import uuid4
from xml.sax.saxutils import escape

import httpx
import pytest
import pytest_asyncio
from pydantic import SecretStr
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.news.cloudflare import MAX_TITLE_BATCH_SIZE, CloudflareNewsTopicError
from app.api.news.feeds import (
    FEEDS,
    NASA_TECHNOLOGY_FEED,
    SCIENCEDAILY_ENVIRONMENT_FEED,
    SCIENCEDAILY_HEALTH_FEED,
    SCIENCEDAILY_SCIENCE_FEED,
    SCIENCEDAILY_SOCIETY_FEED,
    SCIENCEDAILY_TECHNOLOGY_FEED,
)
from app.api.news.ingestion import (
    CollectionResult,
    NewsTopicAssignmentResult,
    assign_pending_news_topics,
    collect_news_once,
)
from app.api.news.schemas import FeedStatus
from app.db.models import NewsArticle, NewsArticleFeed, NewsFeedStatus

_NASA_FEED_URL = NASA_TECHNOLOGY_FEED.url
_DAILY_FEEDS = tuple(feed for feed in FEEDS if feed != NASA_TECHNOLOGY_FEED)
_SCIENCE_FEED_URL = "https://www.sciencedaily.com/rss/top/science.xml"
_HEALTH_FEED_URL = "https://www.sciencedaily.com/rss/top/health.xml"
_CLOUDFLARE_ACCOUNT_ID = "synthetic-account-id"
_CLOUDFLARE_TOKEN = SecretStr("synthetic-cloudflare-token")


@pytest_asyncio.fixture
async def article_urls(
    session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[set[str]]:
    """Удаляет только зарегистрированные URL, даже если проверка упала после commit."""
    urls: set[str] = set()
    try:
        yield urls
    finally:
        async with session_factory.begin() as session:
            await session.execute(delete(NewsArticle).where(NewsArticle.url.in_(urls)))


@pytest_asyncio.fixture
async def clean_feed_statuses(
    session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[None]:
    """Удаляет статусы лент после теста, даже если проверка упала после commit."""
    try:
        yield
    finally:
        async with session_factory.begin() as session:
            await session.execute(delete(NewsFeedStatus))


def _rss(*items: str) -> httpx.Response:
    return httpx.Response(200, content=("<rss><channel>" + "".join(items) + "</channel></rss>"))


def _item(url: str, *, title: str = "Sample", guid: str = "", hour: int = 8) -> str:
    return (
        f"<item><title>{escape(title)}</title><link>{escape(url)}</link><guid>{escape(guid)}</guid>"
        f"<pubDate>Sat, 12 Dec 2026 {hour:02d}:00:00 +0000</pubDate></item>"
    )


def _rss_client(
    responses: dict[str, httpx.Response], *, requested_urls: list[str] | None = None
) -> httpx.AsyncClient:
    def respond(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if requested_urls is not None:
            requested_urls.append(url)
        response = responses[url]
        return httpx.Response(response.status_code, content=response.content)

    return httpx.AsyncClient(transport=httpx.MockTransport(respond))


def _cloudflare_client(
    topics_by_title: dict[str, list[str]], requested_titles: list[str]
) -> httpx.AsyncClient:
    def respond(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        user_items = json.loads(body["messages"][1]["content"])["items"]
        items: list[dict[str, object]] = []
        for item in user_items:
            title = item["title"]
            requested_titles.append(title)
            items.append({"id": item["id"], "topics": topics_by_title[title]})
        content = json.dumps({"items": items})
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    return httpx.AsyncClient(transport=httpx.MockTransport(respond))


def _article(
    url: str, *, title: str, news_topics: list[str] | None = None, hour: int = 8
) -> NewsArticle:
    return NewsArticle(
        url=url,
        source="NASA",
        title=title,
        published_at=datetime(2026, 12, 12, hour, tzinfo=UTC),
        news_topics=news_topics,
    )


async def _saved_articles(
    sessions: async_sessionmaker[AsyncSession], urls: set[str]
) -> dict[str, NewsArticle]:
    async with sessions() as reader:
        saved = await reader.scalars(select(NewsArticle).where(NewsArticle.url.in_(urls)))
        return {article.url: article for article in saved}


async def _saved_links(
    sessions: async_sessionmaker[AsyncSession], urls: set[str]
) -> dict[str, set[str]]:
    async with sessions() as reader:
        rows = (
            await reader.execute(
                select(NewsArticle.url, NewsArticleFeed.feed_id)
                .join(NewsArticleFeed, NewsArticleFeed.article_id == NewsArticle.id)
                .where(NewsArticle.url.in_(urls))
            )
        ).all()
    links: dict[str, set[str]] = {}
    for url, feed_id in rows:
        links.setdefault(url, set()).add(feed_id)
    return links


def _expected_feed_statuses(
    *,
    science: FeedStatus = FeedStatus.OK,
    health: FeedStatus = FeedStatus.OK,
    technology: FeedStatus = FeedStatus.OK,
    environment: FeedStatus = FeedStatus.OK,
    society: FeedStatus = FeedStatus.OK,
    nasa: FeedStatus = FeedStatus.OK,
) -> dict[str, str]:
    return {
        SCIENCEDAILY_SCIENCE_FEED.id: science.value,
        SCIENCEDAILY_HEALTH_FEED.id: health.value,
        SCIENCEDAILY_TECHNOLOGY_FEED.id: technology.value,
        SCIENCEDAILY_ENVIRONMENT_FEED.id: environment.value,
        SCIENCEDAILY_SOCIETY_FEED.id: society.value,
        NASA_TECHNOLOGY_FEED.id: nasa.value,
    }


async def _saved_feed_statuses(
    sessions: async_sessionmaker[AsyncSession],
) -> dict[str, str]:
    async with sessions() as reader:
        statuses = await reader.scalars(select(NewsFeedStatus))
        return {status.feed_id: status.status for status in statuses}


async def _saved_feed_checked_at(
    sessions: async_sessionmaker[AsyncSession],
) -> dict[str, datetime]:
    async with sessions() as reader:
        statuses = await reader.scalars(select(NewsFeedStatus))
        return {status.feed_id: status.checked_at for status in statuses}


async def test_collects_six_nasa_pages_and_all_sciencedaily_items(
    session_factory: async_sessionmaker[AsyncSession],
    article_urls: set[str],
    clean_feed_statuses: None,
) -> None:
    """Сбор сохраняет все статьи из шести страниц NASA и пяти выпусков Top без пагинации."""
    run_id = uuid4().hex
    nasa_pages = {
        (_NASA_FEED_URL if page == 1 else f"{_NASA_FEED_URL}?paged={page}"): [
            f"https://www.nasa.gov/{run_id}/{page}-{index}/" for index in range(10)
        ]
        for page in range(1, 7)
    }
    daily_editions = {
        feed.url: [
            f"https://www.sciencedaily.com/releases/{run_id}-{feed.id}-{i}.htm" for i in range(60)
        ]
        for feed in _DAILY_FEEDS
    }
    feed_articles = nasa_pages | daily_editions
    expected_urls = {url for urls in feed_articles.values() for url in urls}
    article_urls.update(expected_urls)
    responses = {
        feed_url: _rss(*(_item(url) for url in urls)) for feed_url, urls in feed_articles.items()
    }
    requested_urls: list[str] = []

    async with _rss_client(responses, requested_urls=requested_urls) as client:
        result = await collect_news_once(client, session_factory)

    assert result == CollectionResult(6, len(expected_urls), ())
    assert [url for url in requested_urls if url in nasa_pages] == list(nasa_pages)
    assert sorted(url for url in requested_urls if url in daily_editions) == sorted(daily_editions)
    saved = await _saved_articles(session_factory, article_urls)
    assert saved.keys() == expected_urls
    assert all(article.news_topics is None for article in saved.values())
    assert saved[nasa_pages[_NASA_FEED_URL][0]].source == "NASA"
    expected_links = {
        **{url: {feed.id} for feed in _DAILY_FEEDS for url in daily_editions[feed.url]},
        **{url: {NASA_TECHNOLOGY_FEED.id} for urls in nasa_pages.values() for url in urls},
    }
    assert await _saved_links(session_factory, article_urls) == expected_links
    statuses = await _saved_feed_statuses(session_factory)
    assert statuses == _expected_feed_statuses()
    checked_at = await _saved_feed_checked_at(session_factory)
    assert checked_at.keys() == statuses.keys()
    assert all(value.tzinfo is not None for value in checked_at.values())


async def test_repeated_collection_preserves_deduplicated_article_and_news_topics(
    session_factory: async_sessionmaker[AsyncSession],
    article_urls: set[str],
    clean_feed_statuses: None,
) -> None:
    """Свежая копия побеждает при вставке; повторный сбор не меняет заголовок и метки.

    Две отдельные статьи с одинаковым GUID должны сохраниться независимо: ключом служит URL.
    """
    releases = f"https://www.sciencedaily.com/releases/{uuid4().hex}"
    shared_url = f"{releases}-shared.htm"
    first_url = f"{releases}-first.htm"
    second_url = f"{releases}-second.htm"
    article_urls.update({shared_url, first_url, second_url})
    first_responses = {feed.url: _rss() for feed in FEEDS} | {
        _SCIENCE_FEED_URL: _rss(_item(shared_url, title="Older"), _item(first_url, guid="same")),
        _HEALTH_FEED_URL: _rss(
            _item(shared_url, title="Newer", hour=9), _item(second_url, guid="same")
        ),
    }
    repeat_responses = first_responses | {
        _HEALTH_FEED_URL: _rss(
            _item(shared_url, title="Updated", guid="changed", hour=10),
            _item(second_url, guid="same"),
        ),
    }
    expected_links = {
        shared_url: {SCIENCEDAILY_SCIENCE_FEED.id, SCIENCEDAILY_HEALTH_FEED.id},
        first_url: {SCIENCEDAILY_SCIENCE_FEED.id},
        second_url: {SCIENCEDAILY_HEALTH_FEED.id},
    }

    async with _rss_client(first_responses) as client:
        assert await collect_news_once(client, session_factory) == CollectionResult(6, 3, ())

    saved = await _saved_articles(session_factory, article_urls)
    assert saved.keys() == {shared_url, first_url, second_url}
    assert saved[shared_url].title == "Newer"
    assert saved[shared_url].rss_guid is None
    assert saved[first_url].rss_guid == saved[second_url].rss_guid == "same"
    assert await _saved_links(session_factory, article_urls) == expected_links

    async with session_factory.begin() as session:
        await session.execute(
            update(NewsArticle).where(NewsArticle.url == shared_url).values(news_topics=[])
        )

    async with _rss_client(repeat_responses) as client:
        assert await collect_news_once(client, session_factory) == CollectionResult(6, 0, ())

    saved = await _saved_articles(session_factory, article_urls)
    assert saved.keys() == {shared_url, first_url, second_url}
    assert saved[shared_url].title == "Newer"
    assert saved[shared_url].published_at == datetime(2026, 12, 12, 9, tzinfo=UTC)
    assert saved[shared_url].source == "Science Daily"
    assert saved[shared_url].rss_guid is None
    assert saved[shared_url].news_topics == []
    assert await _saved_links(session_factory, article_urls) == expected_links


async def test_nasa_page_failure_discards_prefix_and_next_run_retries_it(
    session_factory: async_sessionmaker[AsyncSession],
    article_urls: set[str],
    clean_feed_statuses: None,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Сбой третьей страницы не оставляет частичную пачку NASA в БД.

    ScienceDaily сохраняется сразу, а повторный проход NASA читает страницы с первой
    и сохраняет всю пачку при штатной остановке на пустой странице.
    """
    run_id = uuid4().hex
    nasa_urls = [f"https://www.nasa.gov/{run_id}/{page}/" for page in range(1, 4)]
    daily_url = f"https://www.sciencedaily.com/releases/{run_id}.htm"
    article_urls.update([*nasa_urls, daily_url])
    second_page = f"{_NASA_FEED_URL}?paged=2"
    third_page = f"{_NASA_FEED_URL}?paged=3"
    empty_page = f"{_NASA_FEED_URL}?paged=4"
    failure_responses = {feed.url: _rss() for feed in _DAILY_FEEDS} | {
        _SCIENCE_FEED_URL: _rss(_item(daily_url)),
        _NASA_FEED_URL: _rss(_item(nasa_urls[0])),
        second_page: _rss(_item(nasa_urls[1])),
        third_page: httpx.Response(503),
    }
    recovery_responses = failure_responses | {
        third_page: _rss(_item(nasa_urls[2])),
        empty_page: _rss(),
    }

    failure_requests: list[str] = []
    async with _rss_client(failure_responses, requested_urls=failure_requests) as client:
        assert await collect_news_once(client, session_factory) == CollectionResult(
            5, 1, (NASA_TECHNOLOGY_FEED.id,)
        )

    assert [url for url in failure_requests if url.startswith(_NASA_FEED_URL)] == [
        _NASA_FEED_URL,
        second_page,
        third_page,
    ]
    assert f"News feed unavailable: feed={NASA_TECHNOLOGY_FEED.id} page=3" in caplog.text
    assert set(await _saved_articles(session_factory, article_urls)) == {daily_url}
    assert await _saved_links(session_factory, article_urls) == {
        daily_url: {SCIENCEDAILY_SCIENCE_FEED.id}
    }
    assert await _saved_feed_statuses(session_factory) == _expected_feed_statuses(
        nasa=FeedStatus.UNAVAILABLE
    )

    recovery_requests: list[str] = []
    async with _rss_client(recovery_responses, requested_urls=recovery_requests) as client:
        assert await collect_news_once(client, session_factory) == CollectionResult(6, 3, ())

    assert [url for url in recovery_requests if url.startswith(_NASA_FEED_URL)] == [
        _NASA_FEED_URL,
        second_page,
        third_page,
        empty_page,
    ]
    assert set(await _saved_articles(session_factory, article_urls)) == article_urls
    assert await _saved_links(session_factory, article_urls) == {
        daily_url: {SCIENCEDAILY_SCIENCE_FEED.id},
        **{url: {NASA_TECHNOLOGY_FEED.id} for url in nasa_urls},
    }
    assert await _saved_feed_statuses(session_factory) == _expected_feed_statuses()


async def test_nasa_saves_new_items_from_page_with_known_url_and_stops(
    session_factory: async_sessionmaker[AsyncSession],
    article_urls: set[str],
    clean_feed_statuses: None,
) -> None:
    """Известная ссылка завершает обход NASA, но новые статьи с той же страницы сохраняются."""
    run_id = uuid4().hex
    known_url = f"https://www.nasa.gov/{run_id}/known/"
    new_url = f"https://www.nasa.gov/{run_id}/new/"
    article_urls.update({known_url, new_url})
    responses = {feed.url: _rss() for feed in _DAILY_FEEDS} | {
        _NASA_FEED_URL: _rss(_item(known_url), _item(new_url))
    }

    async with session_factory.begin() as session:
        session.add(
            NewsArticle(
                url=known_url,
                source="NASA",
                title="Already saved",
                published_at=datetime(2026, 12, 12, tzinfo=UTC),
            )
        )
    async with _rss_client(responses) as client:
        assert await collect_news_once(client, session_factory) == CollectionResult(6, 1, ())

    saved = await _saved_articles(session_factory, article_urls)
    assert saved[known_url].title == "Already saved"
    assert saved[new_url].title == "Sample"
    assert await _saved_links(session_factory, article_urls) == {
        known_url: {NASA_TECHNOLOGY_FEED.id},
        new_url: {NASA_TECHNOLOGY_FEED.id},
    }


async def test_unavailable_sciencedaily_feed_updates_only_own_status_and_links(
    session_factory: async_sessionmaker[AsyncSession],
    article_urls: set[str],
    clean_feed_statuses: None,
) -> None:
    """Сбой одной ленты ScienceDaily сохраняет остальные статьи и статусы ok без её связей."""
    run_id = uuid4().hex
    health_url = f"https://www.sciencedaily.com/releases/{run_id}.htm"
    article_urls.add(health_url)
    responses = {feed.url: _rss() for feed in FEEDS} | {
        _SCIENCE_FEED_URL: httpx.Response(503),
        _HEALTH_FEED_URL: _rss(_item(health_url)),
    }

    async with _rss_client(responses) as client:
        result = await collect_news_once(client, session_factory)

    assert result == CollectionResult(5, 1, (SCIENCEDAILY_SCIENCE_FEED.id,))
    assert set(await _saved_articles(session_factory, article_urls)) == {health_url}
    assert await _saved_links(session_factory, article_urls) == {
        health_url: {SCIENCEDAILY_HEALTH_FEED.id}
    }
    assert await _saved_feed_statuses(session_factory) == _expected_feed_statuses(
        science=FeedStatus.UNAVAILABLE
    )


async def test_all_feeds_unavailable_still_updates_all_statuses(
    session_factory: async_sessionmaker[AsyncSession],
    clean_feed_statuses: None,
) -> None:
    """Полный отказ лент не мешает сохранить статусы unavailable для всех шести."""
    responses = {feed.url: httpx.Response(503) for feed in FEEDS}

    async with _rss_client(responses) as client:
        result = await collect_news_once(client, session_factory)

    assert result == CollectionResult(0, 0, tuple(feed.id for feed in FEEDS))
    assert await _saved_feed_statuses(session_factory) == _expected_feed_statuses(
        science=FeedStatus.UNAVAILABLE,
        health=FeedStatus.UNAVAILABLE,
        technology=FeedStatus.UNAVAILABLE,
        environment=FeedStatus.UNAVAILABLE,
        society=FeedStatus.UNAVAILABLE,
        nasa=FeedStatus.UNAVAILABLE,
    )
    checked_at = await _saved_feed_checked_at(session_factory)
    assert all(value.tzinfo is not None for value in checked_at.values())


async def test_assigns_pending_news_topics_and_preserves_existing(
    session_factory: async_sessionmaker[AsyncSession], article_urls: set[str]
) -> None:
    """Размечаются только статьи с NULL, существующие темы не перезаписываются."""
    run_id = uuid4().hex
    battery_url = f"https://www.nasa.gov/{run_id}/battery/"
    match_url = f"https://www.nasa.gov/{run_id}/match/"
    existing_url = f"https://www.nasa.gov/{run_id}/existing/"
    article_urls.update({battery_url, match_url, existing_url})
    async with session_factory.begin() as session:
        session.add_all(
            [
                _article(battery_url, title="Solar battery breakthrough", hour=8),
                _article(match_url, title="Local football match", hour=9),
                _article(existing_url, title="Existing headline", news_topics=["energy"], hour=10),
            ]
        )
    requested_titles: list[str] = []
    topics_by_title = {
        "Solar battery breakthrough": ["energy", "engineering_and_technology"],
        "Local football match": [],
    }

    async with _cloudflare_client(topics_by_title, requested_titles) as client:
        result = await assign_pending_news_topics(
            client,
            session_factory,
            account_id=_CLOUDFLARE_ACCOUNT_ID,
            api_token=_CLOUDFLARE_TOKEN,
            max_batches=1,
        )

    assert result == NewsTopicAssignmentResult(batches_processed=1, articles_updated=2)
    assert sorted(requested_titles) == sorted(topics_by_title)
    saved = await _saved_articles(session_factory, article_urls)
    assert saved[battery_url].news_topics == ["energy", "engineering_and_technology"]
    assert saved[match_url].news_topics == []
    assert saved[existing_url].news_topics == ["energy"]


async def test_assigned_empty_news_topics_are_not_selected_again(
    session_factory: async_sessionmaker[AsyncSession], article_urls: set[str]
) -> None:
    """Сохранённый пустой список тем не выбирается и не отправляется повторно."""
    run_id = uuid4().hex
    url = f"https://www.nasa.gov/{run_id}/empty/"
    article_urls.add(url)
    async with session_factory.begin() as session:
        session.add(_article(url, title="Local football match"))
    requested_titles: list[str] = []

    async with _cloudflare_client({"Local football match": []}, requested_titles) as client:
        first = await assign_pending_news_topics(
            client,
            session_factory,
            account_id=_CLOUDFLARE_ACCOUNT_ID,
            api_token=_CLOUDFLARE_TOKEN,
            max_batches=1,
        )
    assert first == NewsTopicAssignmentResult(batches_processed=1, articles_updated=1)

    def reject_request(request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"Unexpected Cloudflare request: {request.url}")

    async with httpx.AsyncClient(transport=httpx.MockTransport(reject_request)) as client:
        second = await assign_pending_news_topics(
            client,
            session_factory,
            account_id=_CLOUDFLARE_ACCOUNT_ID,
            api_token=_CLOUDFLARE_TOKEN,
            max_batches=1,
        )

    assert second == NewsTopicAssignmentResult(batches_processed=0, articles_updated=0)
    assert (await _saved_articles(session_factory, article_urls))[url].news_topics == []


async def test_cloudflare_failure_keeps_news_topics_null_and_retry_succeeds(
    session_factory: async_sessionmaker[AsyncSession],
    article_urls: set[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """После сбоя Cloudflare статья остаётся NULL, а повторный проход её размечает."""
    caplog.set_level("INFO", logger="app.api.news.ingestion")
    run_id = uuid4().hex
    url = f"https://www.nasa.gov/{run_id}/retry/"
    article_urls.add(url)
    async with session_factory.begin() as session:
        session.add(_article(url, title="Solar battery breakthrough"))

    def fail_request(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text="unavailable")

    async with httpx.AsyncClient(transport=httpx.MockTransport(fail_request)) as client:
        with pytest.raises(CloudflareNewsTopicError, match="rejected"):
            await assign_pending_news_topics(
                client,
                session_factory,
                account_id=_CLOUDFLARE_ACCOUNT_ID,
                api_token=_CLOUDFLARE_TOKEN,
                max_batches=1,
            )
    assert (await _saved_articles(session_factory, article_urls))[url].news_topics is None
    ingestion_logs = [
        record.getMessage() for record in caplog.records if record.name == "app.api.news.ingestion"
    ]
    assert ingestion_logs == [
        "News topic batch failed: batch=1 reason=CloudflareNewsTopicError "
        "detail=Cloudflare request was rejected"
    ]
    assert _CLOUDFLARE_TOKEN.get_secret_value() not in caplog.text
    assert "Solar battery breakthrough" not in caplog.text

    requested_titles: list[str] = []
    async with _cloudflare_client(
        {"Solar battery breakthrough": ["energy"]}, requested_titles
    ) as client:
        retry = await assign_pending_news_topics(
            client,
            session_factory,
            account_id=_CLOUDFLARE_ACCOUNT_ID,
            api_token=_CLOUDFLARE_TOKEN,
            max_batches=1,
        )

    assert retry == NewsTopicAssignmentResult(batches_processed=1, articles_updated=1)
    assert requested_titles == ["Solar battery breakthrough"]
    assert (await _saved_articles(session_factory, article_urls))[url].news_topics == ["energy"]
    assert "News topic batch assigned: batch=1 articles_updated=1" in caplog.text


async def test_assign_news_topics_respects_max_batches(
    session_factory: async_sessionmaker[AsyncSession], article_urls: set[str]
) -> None:
    """
    За один вызов обрабатывается не больше указанного числа пачек по MAX_TITLE_BATCH_SIZE статей.
    """
    run_id = uuid4().hex
    urls = [f"https://www.nasa.gov/{run_id}/{index}/" for index in range(MAX_TITLE_BATCH_SIZE + 1)]
    article_urls.update(urls)
    async with session_factory.begin() as session:
        session.add_all(
            [
                _article(url, title=f"Headline {index}", hour=index % 24)
                for index, url in enumerate(urls)
            ]
        )
    topics_by_title: dict[str, list[str]] = {
        f"Headline {index}": [] for index in range(MAX_TITLE_BATCH_SIZE + 1)
    }

    requested_titles: list[str] = []
    async with _cloudflare_client(topics_by_title, requested_titles) as client:
        first = await assign_pending_news_topics(
            client,
            session_factory,
            account_id=_CLOUDFLARE_ACCOUNT_ID,
            api_token=_CLOUDFLARE_TOKEN,
            max_batches=1,
        )

    assert first == NewsTopicAssignmentResult(
        batches_processed=1, articles_updated=MAX_TITLE_BATCH_SIZE
    )
    saved = await _saved_articles(session_factory, article_urls)
    assert sum(article.news_topics == [] for article in saved.values()) == MAX_TITLE_BATCH_SIZE
    assert sum(article.news_topics is None for article in saved.values()) == 1

    requested_titles.clear()
    async with _cloudflare_client(topics_by_title, requested_titles) as client:
        second = await assign_pending_news_topics(
            client,
            session_factory,
            account_id=_CLOUDFLARE_ACCOUNT_ID,
            api_token=_CLOUDFLARE_TOKEN,
            max_batches=1,
        )

    assert second == NewsTopicAssignmentResult(batches_processed=1, articles_updated=1)
    saved = await _saved_articles(session_factory, article_urls)
    assert all(article.news_topics == [] for article in saved.values())


async def test_assign_news_topics_processes_all_pending_without_batch_limit(
    session_factory: async_sessionmaker[AsyncSession],
    article_urls: set[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Без max_batches размечаются все ожидающие статьи в нескольких пачках подряд."""
    caplog.set_level("INFO", logger="app.api.news.ingestion")
    run_id = uuid4().hex
    urls = [f"https://www.nasa.gov/{run_id}/{index}/" for index in range(MAX_TITLE_BATCH_SIZE + 1)]
    article_urls.update(urls)
    async with session_factory.begin() as session:
        session.add_all(
            [
                _article(url, title=f"Headline {index}", hour=index % 24)
                for index, url in enumerate(urls)
            ]
        )
    topics_by_title: dict[str, list[str]] = {
        f"Headline {index}": [] for index in range(MAX_TITLE_BATCH_SIZE + 1)
    }
    requested_titles: list[str] = []

    async with _cloudflare_client(topics_by_title, requested_titles) as client:
        result = await assign_pending_news_topics(
            client,
            session_factory,
            account_id=_CLOUDFLARE_ACCOUNT_ID,
            api_token=_CLOUDFLARE_TOKEN,
        )

    assert result == NewsTopicAssignmentResult(
        batches_processed=2, articles_updated=MAX_TITLE_BATCH_SIZE + 1
    )
    assert sorted(requested_titles) == sorted(topics_by_title)
    saved = await _saved_articles(session_factory, article_urls)
    assert all(article.news_topics == [] for article in saved.values())
    assert [record.getMessage() for record in caplog.records] == [
        f"News topic batch assigned: batch=1 articles_updated={MAX_TITLE_BATCH_SIZE}",
        "News topic batch assigned: batch=2 articles_updated=1",
    ]
