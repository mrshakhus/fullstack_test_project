import asyncio
import json

import httpx
import pytest
from pydantic import SecretStr

from app.api.news import cloudflare
from app.api.news.cloudflare import (
    CLOUDFLARE_TIMEOUT_SECONDS,
    MAX_TITLE_BATCH_SIZE,
    CloudflareNewsTopicError,
    create_cloudflare_client,
    get_news_topics_for_titles,
)
from app.news_topics import NewsTopic

_ACCOUNT_ID = "account-123"
_API_TOKEN = SecretStr("secret-token-value")
_URL = f"https://api.cloudflare.com/client/v4/accounts/{_ACCOUNT_ID}/ai/v1/chat/completions"


def _provider_response(content: str) -> bytes:
    return json.dumps({"choices": [{"message": {"content": content}}]}).encode()


async def test_get_news_topics_for_titles_sends_only_temporary_ids_and_headlines() -> None:
    """Запрос содержит только ID и заголовки, а ответ возвращается в порядке входа."""
    titles = ['Battery "breakthrough"', "Учёные изучили сон"]

    def respond(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert str(request.url) == _URL
        assert request.headers["authorization"] == f"Bearer {_API_TOKEN.get_secret_value()}"
        assert request.headers["accept-encoding"] == "identity"
        body = json.loads(request.content)
        assert set(body) == {"model", "messages", "response_format", "temperature"}
        assert body["model"] == "@cf/zai-org/glm-4.7-flash"
        assert body["response_format"] == {"type": "json_object"}
        assert body["temperature"] == 0
        system_message, user_message = body["messages"]
        assert system_message["role"] == "system"
        for topic in NewsTopic:
            assert topic.value in system_message["content"]
        assert user_message["role"] == "user"
        user_content = json.loads(user_message["content"])
        assert user_content == {
            "items": [
                {"id": 1, "title": 'Battery "breakthrough"'},
                {"id": 2, "title": "Учёные изучили сон"},
            ]
        }
        assert all(set(item) == {"id", "title"} for item in user_content["items"])
        content = json.dumps(
            {
                "items": [
                    {"id": 2, "topics": []},
                    {"id": 1, "topics": ["energy", "engineering_and_technology"]},
                ]
            }
        )
        return httpx.Response(200, content=_provider_response(content))

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        result = await get_news_topics_for_titles(
            client, titles, account_id=_ACCOUNT_ID, api_token=_API_TOKEN
        )

    assert result == [(NewsTopic.ENERGY, NewsTopic.ENGINEERING_AND_TECHNOLOGY), ()]


async def test_get_news_topics_for_titles_returns_empty_list_without_request() -> None:
    """Пустой список заголовков не требует запроса к Workers AI."""

    def reject_request(request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"Unexpected request: {request.url}")

    async with httpx.AsyncClient(transport=httpx.MockTransport(reject_request)) as client:
        assert (
            await get_news_topics_for_titles(
                client, [], account_id=_ACCOUNT_ID, api_token=_API_TOKEN
            )
            == []
        )


@pytest.mark.parametrize(
    ("account_id", "titles", "message"),
    [
        pytest.param("", ["Valid headline"], "account ID is required", id="empty-account-id"),
        pytest.param("   ", ["Valid headline"], "account ID is required", id="blank-account-id"),
        pytest.param(
            _ACCOUNT_ID,
            [f"Headline {index}" for index in range(MAX_TITLE_BATCH_SIZE + 1)],
            "At most 20 titles are allowed per batch",
            id="too-many-titles",
        ),
        pytest.param(
            _ACCOUNT_ID, ["Valid headline", "   "], "Titles must be non-empty", id="blank-title"
        ),
    ],
)
async def test_get_news_topics_for_titles_rejects_invalid_input_without_request(
    account_id: str, titles: list[str], message: str
) -> None:
    """Неверный вход отклоняется до отправки запроса в Cloudflare."""

    def reject_request(request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"Unexpected request: {request.url}")

    async with httpx.AsyncClient(transport=httpx.MockTransport(reject_request)) as client:
        with pytest.raises(ValueError, match=message):
            await get_news_topics_for_titles(
                client, titles, account_id=account_id, api_token=_API_TOKEN
            )


async def test_get_news_topics_for_titles_accepts_maximum_batch_size() -> None:
    """Пачка ровно из 20 заголовков допустима и размечается целиком."""
    titles = [f"Headline {index}" for index in range(1, MAX_TITLE_BATCH_SIZE + 1)]
    content = json.dumps(
        {"items": [{"id": index, "topics": []} for index in range(1, len(titles) + 1)]}
    )

    def respond(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=_provider_response(content))

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        result = await get_news_topics_for_titles(
            client, titles, account_id=_ACCOUNT_ID, api_token=_API_TOKEN
        )

    assert result == [()] * MAX_TITLE_BATCH_SIZE


async def test_get_news_topics_for_titles_rejects_http_error_without_leaking_details() -> None:
    """HTTP-ошибка Cloudflare не раскрывает токен, заголовок и тело ответа."""
    title = "Sensitive public headline"

    def respond(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, text="provider-body-marker")

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        with pytest.raises(CloudflareNewsTopicError, match="rejected") as error:
            await get_news_topics_for_titles(
                client, [title], account_id=_ACCOUNT_ID, api_token=_API_TOKEN
            )

    message = str(error.value)
    assert _API_TOKEN.get_secret_value() not in message
    assert title not in message
    assert "provider-body-marker" not in message


async def test_get_news_topics_for_titles_rejects_oversized_response() -> None:
    """Ответ больше лимита отклоняется до разбора JSON."""
    body = b"x" * (257 * 1024)

    def respond(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=body)

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        with pytest.raises(CloudflareNewsTopicError, match="too large"):
            await get_news_topics_for_titles(
                client, ["Headline"], account_id=_ACCOUNT_ID, api_token=_API_TOKEN
            )


async def test_get_news_topics_for_titles_wraps_transport_errors_without_leaking_details() -> None:
    """Сетевая ошибка превращается в безопасное сообщение без деталей запроса."""
    title = "Sensitive public headline"

    def fail_request(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connect diagnostic with secret-token-value", request=request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(fail_request)) as client:
        with pytest.raises(CloudflareNewsTopicError, match="request failed: ConnectError") as error:
            await get_news_topics_for_titles(
                client, [title], account_id=_ACCOUNT_ID, api_token=_API_TOKEN
            )

    message = str(error.value)
    assert _API_TOKEN.get_secret_value() not in message
    assert title not in message
    assert "connect diagnostic" not in message


async def test_get_news_topics_for_titles_times_out(monkeypatch: pytest.MonkeyPatch) -> None:
    """Превышение общего времени запроса даёт безопасную ошибку."""
    monkeypatch.setattr(cloudflare, "CLOUDFLARE_TIMEOUT_SECONDS", 0.01)

    async def slow_response(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(0.1)
        return httpx.Response(200)

    async with httpx.AsyncClient(transport=httpx.MockTransport(slow_response)) as client:
        with pytest.raises(CloudflareNewsTopicError, match="request failed: TimeoutError"):
            await get_news_topics_for_titles(
                client, ["Headline"], account_id=_ACCOUNT_ID, api_token=_API_TOKEN
            )


@pytest.mark.parametrize(
    "body",
    [
        pytest.param(b"not-json", id="invalid-json"),
        pytest.param(b"[]", id="not-object"),
        pytest.param(b'{"choices":[]}', id="empty-choices"),
        pytest.param(b'{"choices":[{"message":{}}]}', id="missing-content"),
    ],
)
async def test_get_news_topics_for_titles_rejects_invalid_outer_response(body: bytes) -> None:
    """Некорректная оболочка ответа Workers AI отклоняет всю пачку."""

    def respond(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=body)

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        with pytest.raises(CloudflareNewsTopicError, match="invalid response"):
            await get_news_topics_for_titles(
                client, ["Headline"], account_id=_ACCOUNT_ID, api_token=_API_TOKEN
            )


@pytest.mark.parametrize(
    ("headline_count", "content", "message"),
    [
        pytest.param(1, "not-json", "invalid content", id="invalid-content-json"),
        pytest.param(
            1,
            '{"items":[],"extra":1}',
            "invalid content",
            id="extra-top-level-field",
        ),
        pytest.param(
            1,
            '{"items":[{"id":1,"topics":[],"extra":1}]}',
            "invalid content",
            id="extra-item-field",
        ),
        pytest.param(
            1,
            '{"items":[{"id":true,"topics":[]}]}',
            "invalid content",
            id="boolean-id",
        ),
        pytest.param(
            1,
            '{"items":[{"id":1,"topics":["ENERGY"]}]}',
            "invalid content",
            id="unknown-topic",
        ),
        pytest.param(
            1,
            '{"items":[]}',
            "invalid items",
            id="wrong-item-count",
        ),
        pytest.param(
            2,
            '{"items":[{"id":1,"topics":[]},{"id":1,"topics":[]}]}',
            "duplicate id",
            id="duplicate-id",
        ),
        pytest.param(
            1,
            '{"items":[{"id":1,"topics":["energy","energy"]}]}',
            "duplicate topic",
            id="duplicate-topic",
        ),
        pytest.param(
            1,
            '{"items":[{"id":2,"topics":[]}]}',
            "unexpected ids",
            id="unexpected-id",
        ),
    ],
)
async def test_get_news_topics_for_titles_rejects_invalid_topic_content(
    headline_count: int, content: str, message: str
) -> None:
    """Невалидное содержимое ответа модели отклоняет всю пачку."""
    titles = [f"Headline {index}" for index in range(1, headline_count + 1)]

    def respond(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=_provider_response(content))

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        with pytest.raises(CloudflareNewsTopicError, match=message):
            await get_news_topics_for_titles(
                client, titles, account_id=_ACCOUNT_ID, api_token=_API_TOKEN
            )


async def test_create_cloudflare_client_configures_safe_transport() -> None:
    """Клиент Workers AI не следует редиректам и не читает прокси из окружения."""
    async with create_cloudflare_client() as client:
        assert client.follow_redirects is False
        assert client.trust_env is False
        assert client.timeout.connect == CLOUDFLARE_TIMEOUT_SECONDS
        assert client.timeout.read == CLOUDFLARE_TIMEOUT_SECONDS
