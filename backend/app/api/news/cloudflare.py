import asyncio
import json
import logging
import time
from collections.abc import Sequence
from urllib.parse import quote

import httpx
from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError

from app.news_topics import NewsTopic

logger = logging.getLogger(__name__)

CLOUDFLARE_TIMEOUT_SECONDS = 60.0
CLOUDFLARE_MAX_ATTEMPTS = 2
CLOUDFLARE_RETRY_DELAY_SECONDS = 2.0
MAX_TITLE_BATCH_SIZE = 20
_MAX_RESPONSE_BYTES = 256 * 1024
_MODEL = "@cf/zai-org/glm-4.7-flash"
_SYSTEM_PROMPT = """
You classify public news headlines into topics.
Choose every topic that is explicitly central to the headline.
Do not infer topics from the source, publisher, or incidental mentions.

Use only these exact topic values:
- space_and_astronomy
- engineering_and_technology
- earth_and_environment
- physics_and_chemistry
- biology_and_evolution
- energy
- health_medicine_and_nutrition
- psychology_and_behavior
- history_and_archaeology
- education
- business_and_industry
- ai_and_computing

Return only a JSON object with this exact shape:
{"items":[{"id":1,"topics":["energy"]}]}

Include every input id exactly once and no other keys.
Use an empty topics array when no topic applies.
"""


class CloudflareNewsTopicError(Exception):
    """Ошибка разметки без заголовков, токена и деталей ответа Workers AI."""


class _CloudflareMessage(BaseModel):
    content: str


class _CloudflareChoice(BaseModel):
    message: _CloudflareMessage


class _CloudflareResponse(BaseModel):
    choices: list[_CloudflareChoice] = Field(min_length=1)


class _NewsTopicItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    id: int
    topics: list[NewsTopic]


class _NewsTopicResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    items: list[_NewsTopicItem]


def create_cloudflare_client() -> httpx.AsyncClient:
    """Создаёт клиент Workers AI с ограничением времени и без редиректов.

    Вызывающий код закрывает клиент через `async with`. Клиент проверяет TLS,
    не следует редиректам и не берёт настройки прокси из окружения.
    """
    return httpx.AsyncClient(
        timeout=CLOUDFLARE_TIMEOUT_SECONDS,
        limits=httpx.Limits(max_connections=1),
        verify=True,
        follow_redirects=False,
        trust_env=False,
    )


async def get_news_topics_for_titles(
    client: httpx.AsyncClient,
    titles: Sequence[str],
    *,
    account_id: str,
    api_token: SecretStr,
) -> list[tuple[NewsTopic, ...]]:
    """Размечает заголовки одной пачкой через Workers AI.

    В Cloudflare отправляются только временные числовые ID и публичные заголовки.
    Порядок результата совпадает с порядком `titles`; пустой кортеж тем допустим.

    Args:
        client: Открытый HTTP-клиент; функция не закрывает его.
        titles: Публичные заголовки, не больше `MAX_TITLE_BATCH_SIZE`.
        account_id: Идентификатор аккаунта Cloudflare.
        api_token: Токен Workers AI; никогда не попадает в ошибки и логи.

    Returns:
        Для каждого заголовка — кортеж допустимых тем без повторов.

    Raises:
        ValueError: Пустой или слишком длинный список, пустой заголовок или
            отсутствующий account_id.
        CloudflareNewsTopicError: Ошибка HTTP, сети, формата ответа или проверки тем.
    """
    if not account_id.strip():
        raise ValueError("Cloudflare account ID is required")
    if len(titles) > MAX_TITLE_BATCH_SIZE:
        raise ValueError(f"At most {MAX_TITLE_BATCH_SIZE} titles are allowed per batch")
    if not titles:
        return []
    if any(not title.strip() for title in titles):
        raise ValueError("Titles must be non-empty")

    url = (
        f"https://api.cloudflare.com/client/v4/accounts/{quote(account_id, safe='')}"
        "/ai/v1/chat/completions"
    )
    headers = {
        "Authorization": f"Bearer {api_token.get_secret_value()}",
        "Accept-Encoding": "identity",
    }
    body = await _request_body(client, url, headers=headers, payload=_build_payload(titles))
    return _parse_response(body, len(titles))


def _build_payload(titles: Sequence[str]) -> dict[str, object]:
    """Собирает сообщения Workers AI только из временных ID и заголовков."""
    user_items = [{"id": index, "title": title} for index, title in enumerate(titles, start=1)]
    return {
        "model": _MODEL,
        "messages": [
            {"role": "system", "content": _SYSTEM_PROMPT},
            {
                "role": "user",
                "content": json.dumps({"items": user_items}, ensure_ascii=False),
            },
        ],
        "response_format": {"type": "json_object"},
        "temperature": 0,
    }


async def _request_body(
    client: httpx.AsyncClient,
    url: str,
    *,
    headers: dict[str, str],
    payload: dict[str, object],
) -> bytearray:
    """Отправляет запрос и читает тело ответа, повторяя тайм-аут и сетевые сбои."""
    attempt = 0
    while True:
        attempt += 1
        body = bytearray()
        started = time.monotonic()
        try:
            async with (
                asyncio.timeout(CLOUDFLARE_TIMEOUT_SECONDS),
                client.stream("POST", url, headers=headers, json=payload) as response,
            ):
                if not response.is_success:
                    raise CloudflareNewsTopicError("Cloudflare request was rejected")
                async for chunk in response.aiter_bytes():
                    if len(body) + len(chunk) > _MAX_RESPONSE_BYTES:
                        raise CloudflareNewsTopicError("Cloudflare response is too large")
                    body.extend(chunk)
        except CloudflareNewsTopicError:
            raise
        except (httpx.HTTPError, TimeoutError) as error:
            logger.warning(
                "Cloudflare AI request failed: attempt=%d/%d elapsed_s=%.1f reason=%s",
                attempt,
                CLOUDFLARE_MAX_ATTEMPTS,
                time.monotonic() - started,
                type(error).__name__,
            )
            if attempt >= CLOUDFLARE_MAX_ATTEMPTS:
                raise CloudflareNewsTopicError(
                    f"Cloudflare request failed after {attempt} attempts: {type(error).__name__}"
                ) from None
            await asyncio.sleep(CLOUDFLARE_RETRY_DELAY_SECONDS)
        else:
            logger.info(
                "Cloudflare AI response: attempt=%d elapsed_s=%.1f",
                attempt,
                time.monotonic() - started,
            )
            return body


def _parse_response(body: bytearray, expected_count: int) -> list[tuple[NewsTopic, ...]]:
    """Разбирает ответ Workers AI и проверяет темы статьи."""
    try:
        response = _CloudflareResponse.model_validate_json(body)
    except ValidationError:
        raise CloudflareNewsTopicError("Cloudflare returned invalid response") from None

    try:
        news_topics_response = _NewsTopicResponse.model_validate_json(
            response.choices[0].message.content
        )
    except ValidationError:
        raise CloudflareNewsTopicError("Cloudflare returned invalid content") from None
    if len(news_topics_response.items) != expected_count:
        raise CloudflareNewsTopicError("Cloudflare content has invalid items")

    by_id: dict[int, tuple[NewsTopic, ...]] = {}
    for item in news_topics_response.items:
        if item.id in by_id:
            raise CloudflareNewsTopicError("Cloudflare item has duplicate id")
        if len(set(item.topics)) != len(item.topics):
            raise CloudflareNewsTopicError("Cloudflare item has duplicate topic")
        by_id[item.id] = tuple(item.topics)

    expected_ids = set(range(1, expected_count + 1))
    if set(by_id) != expected_ids:
        raise CloudflareNewsTopicError("Cloudflare content has unexpected ids")
    return [by_id[index] for index in range(1, expected_count + 1)]
