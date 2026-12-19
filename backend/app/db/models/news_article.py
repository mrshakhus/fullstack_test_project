from datetime import datetime
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Text, Uuid, func
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, UUIDMixin


class NewsArticle(UUIDMixin, Base):
    """Хранит статью из RSS и результат разметки её заголовка."""

    __tablename__ = "news_articles"

    # Идентификатор записи в RSS, если он есть; не используется для дедупликации.
    rss_guid: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Ссылка на статью; одна ссылка может встретиться в нескольких лентах.
    url: Mapped[str] = mapped_column(Text, nullable=False, unique=True)

    # Название издателя для отображения рядом с заголовком.
    source: Mapped[str] = mapped_column(Text, nullable=False)

    # Публичный заголовок статьи из RSS.
    title: Mapped[str] = mapped_column(Text, nullable=False)

    # Время публикации для сортировки по свежести.
    published_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )

    # Время первого сохранения статьи в БД, независимо от даты публикации.
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    # NULL — разметки ещё нет; пустой массив — разметка не нашла подходящих тем.
    news_topics: Mapped[list[str] | None] = mapped_column(ARRAY(Text), nullable=True)


class NewsArticleFeed(Base):
    """Связывает статью с RSS-лентой, из которой она была прочитана."""

    __tablename__ = "news_article_feeds"

    # Связь удаляется вместе со статьёй силами PostgreSQL.
    article_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("news_articles.id", ondelete="CASCADE"),
        primary_key=True,
    )

    # Строковый ID ленты из реестра FEEDS; отдельной таблицы лент нет.
    feed_id: Mapped[str] = mapped_column(Text, primary_key=True, index=True)


class NewsFeedStatus(Base):
    """Хранит последний результат опроса RSS-ленты."""

    __tablename__ = "news_feed_statuses"
    __table_args__ = (
        CheckConstraint(
            "status IN ('ok', 'unavailable')",
            name="ck_news_feed_statuses_status",
        ),
    )

    # Строковый ID ленты из реестра FEEDS.
    feed_id: Mapped[str] = mapped_column(Text, primary_key=True)

    # Итог последнего опроса ленты: ok или unavailable.
    status: Mapped[str] = mapped_column(Text, nullable=False)

    # Момент завершения последнего опроса ленты.
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
