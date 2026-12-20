from datetime import datetime
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, Text, Uuid, func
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


class NewsRating(Base):
    """Хранит отметку профиля об отношении к статье."""

    __tablename__ = "news_ratings"
    __table_args__ = (
        CheckConstraint(
            "value IN ('interesting', 'not_interesting')",
            name="ck_news_ratings_value",
        ),
    )

    # Отметка принадлежит профилю и удаляется вместе с ним.
    profile_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("profiles.id", ondelete="CASCADE"),
        primary_key=True,
    )

    # Оценённая статья; отметка удаляется вместе со статьёй.
    article_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("news_articles.id", ondelete="CASCADE"),
        primary_key=True,
    )

    # Отметка пользователя: interesting или not_interesting.
    value: Mapped[str] = mapped_column(Text, nullable=False)

    # Момент последнего изменения отметки; при создании задаёт PostgreSQL.
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class NewsTopicWeight(Base):
    """Хранит ненулевой вес темы в адаптации новостей профиля."""

    __tablename__ = "news_topic_weights"
    __table_args__ = (
        CheckConstraint(
            "weight BETWEEN -2 AND 2",
            name="ck_news_topic_weights_weight",
        ),
    )

    # Вес принадлежит профилю и удаляется вместе с ним.
    profile_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("profiles.id", ondelete="CASCADE"),
        primary_key=True,
    )

    # Код темы NewsTopic; допустимые значения проверяет приложение.
    topic: Mapped[str] = mapped_column(Text, primary_key=True)

    # Вклад темы в балл статьи в пределах от -2 до 2; нулевые веса не хранятся.
    weight: Mapped[int] = mapped_column(Integer, nullable=False)
