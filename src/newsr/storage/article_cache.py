from __future__ import annotations

from collections.abc import Sequence
from threading import Lock
from typing import Protocol

from ..domain.articles import ArticleRecord, ArticleRef


class TranslatedArticleSource(Protocol):
    def list_translated_article_refs(self, provider_id: str | None = None) -> list[ArticleRef]:
        ...

    def get_articles(self, article_ids: Sequence[str]) -> list[ArticleRecord]:
        ...


class ArticleCache:
    """Translated articles in reader order, kept in memory between reads.

    Each read lists the article references, which carry no text, and loads only the articles that are new
    or whose `updated_at` changed since they were cached, so the result always matches the database.
    The cache holds the articles of the scope last read with `articles()` and those looked up with
    `records()` since then.
    """

    def __init__(self, source: TranslatedArticleSource) -> None:
        self._source = source
        self._lock = Lock()
        self._entries: dict[str, tuple[str, ArticleRecord]] = {}

    def refs(self, provider_id: str | None = None) -> list[ArticleRef]:
        """References to translated articles of one provider, or of all providers when `provider_id` is None."""
        return self._source.list_translated_article_refs(provider_id)

    def articles(self, provider_id: str | None = None) -> list[ArticleRecord]:
        """Translated articles of one provider, or of all providers when `provider_id` is None."""
        refs = self.refs(provider_id)
        records = self.records(refs)
        with self._lock:
            self._entries = {
                article_id: entry for article_id in records if (entry := self._entries.get(article_id)) is not None
            }
        return [records[ref.article_id] for ref in refs if ref.article_id in records]

    def records(self, refs: Sequence[ArticleRef]) -> dict[str, ArticleRecord]:
        """The translated articles the references point to, loading the ones missing or changed since cached."""
        with self._lock:
            stale = [ref.article_id for ref in refs if self._cached_version(ref.article_id) != ref.updated_at]
        loaded = {record.article_id: record for record in self._source.get_articles(stale)} if stale else {}
        records: dict[str, ArticleRecord] = {}
        with self._lock:
            for ref in refs:
                record = loaded.get(ref.article_id)
                if record is not None:
                    self._entries[ref.article_id] = (ref.updated_at, record)
                entry = self._entries.get(ref.article_id)
                if entry is not None and entry[0] == ref.updated_at and _is_translated(entry[1]):
                    records[ref.article_id] = entry[1]
        return records

    def _cached_version(self, article_id: str) -> str | None:
        entry = self._entries.get(article_id)
        return entry[0] if entry is not None else None


def _is_translated(article: ArticleRecord) -> bool:
    return article.translation_status == "done" and article.translated_body is not None
