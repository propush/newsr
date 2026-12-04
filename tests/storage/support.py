from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime

from newsr.domain import ArticleContent


def store_article(
    storage,
    article_content: ArticleContent,
    number: int,
    *,
    provider_id: str = "bbc",
    translated: bool = True,
) -> str:
    """Store a numbered copy of `article_content`, translated unless asked otherwise, and return its id."""
    article = replace(
        article_content,
        article_id=f"{provider_id}:test-{number}",
        provider_id=provider_id,
        provider_article_id=f"test-{number}",
        published_at=datetime(2026, 3, 25, 12, number % 60, tzinfo=UTC),
    )
    storage.upsert_article_source(article)
    if translated:
        storage.update_translation(article.article_id, f"Title {number}", f"Text {number}", "done")
    return article.article_id
