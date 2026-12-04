from __future__ import annotations

from collections.abc import Sequence

from newsr.domain import ArticleRecord
from newsr.storage.article_cache import ArticleCache

from tests.storage.support import store_article


class CountingSource:
    """Forwards to the storage and records which article ids had their text loaded."""

    def __init__(self, storage) -> None:
        self.storage = storage
        self.loaded: list[list[str]] = []

    def list_translated_article_refs(self, provider_id: str | None = None):
        return self.storage.list_translated_article_refs(provider_id)

    def get_articles(self, article_ids: Sequence[str]) -> list[ArticleRecord]:
        self.loaded.append(list(article_ids))
        return self.storage.get_articles(article_ids)


def test_article_cache_loads_text_only_for_new_and_changed_articles(storage, article_content) -> None:
    first = store_article(storage, article_content, 1)
    second = store_article(storage, article_content, 2)
    source = CountingSource(storage)
    cache = ArticleCache(source)

    assert [article.article_id for article in cache.articles()] == [first, second]
    assert source.loaded == [[first, second]]

    cache.articles()
    assert source.loaded == [[first, second]]

    storage.update_summary(second, "Fresh summary", "done")
    third = store_article(storage, article_content, 3)
    articles = cache.articles()

    assert [article.article_id for article in articles] == [first, second, third]
    assert articles[1].summary == "Fresh summary"
    assert source.loaded[1:] == [[second, third]]


def test_article_cache_drops_deleted_and_untranslated_articles(storage, article_content) -> None:
    first = store_article(storage, article_content, 1)
    second = store_article(storage, article_content, 2)
    cache = ArticleCache(storage)
    cache.articles()

    storage.discard_article_permanently(first, "translation", "gone")
    storage.reset_translation(second)

    assert cache.articles() == []
    assert cache.records(storage.list_translated_article_refs()) == {}


def test_article_cache_keeps_only_the_scope_it_read_last(storage, article_content) -> None:
    bbc = store_article(storage, article_content, 1)
    techcrunch = store_article(storage, article_content, 2, provider_id="techcrunch")
    source = CountingSource(storage)
    cache = ArticleCache(source)
    cache.articles()

    assert [article.article_id for article in cache.articles("techcrunch")] == [techcrunch]
    assert [article.article_id for article in cache.articles()] == [bbc, techcrunch]
    assert source.loaded == [[bbc, techcrunch], [bbc]]


def test_article_cache_records_ignore_entries_older_than_the_reference(storage, article_content) -> None:
    article_id = store_article(storage, article_content, 1)
    cache = ArticleCache(storage)
    cache.articles()
    storage.update_more_info(article_id, "Background")

    records = cache.records(storage.list_translated_article_refs())

    assert records[article_id].more_info == "Background"
