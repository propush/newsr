from __future__ import annotations

from tests.storage.support import store_article


def test_translated_article_refs_skip_untranslated_articles_and_keep_storage_order(storage, article_content) -> None:
    first = store_article(storage, article_content, 1)
    store_article(storage, article_content, 2, translated=False)
    third = store_article(storage, article_content, 3, provider_id="techcrunch")
    storage.update_translation(first, "Title 1", "Text 1 again", "done")

    refs = storage.list_translated_article_refs()

    assert [(ref.article_id, ref.provider_id) for ref in refs] == [(first, "bbc"), (third, "techcrunch")]
    assert all(ref.updated_at for ref in refs)


def test_translated_article_refs_filter_by_provider(storage, article_content) -> None:
    store_article(storage, article_content, 1)
    techcrunch = store_article(storage, article_content, 2, provider_id="techcrunch")

    assert [ref.article_id for ref in storage.list_translated_article_refs("techcrunch")] == [techcrunch]
    assert storage.list_translated_article_refs("missing") == []


def test_translated_article_ref_version_changes_with_every_article_write(storage, article_content) -> None:
    article_id = store_article(storage, article_content, 1)
    versions = [storage.list_translated_article_refs()[0].updated_at]

    storage.update_summary(article_id, "Summary", "done")
    versions.append(storage.list_translated_article_refs()[0].updated_at)
    storage.update_more_info(article_id, "More info")
    versions.append(storage.list_translated_article_refs()[0].updated_at)
    storage.replace_categories(article_id, ["technology"])
    versions.append(storage.list_translated_article_refs()[0].updated_at)

    assert len(set(versions)) == len(versions)


def test_get_articles_loads_every_batch_and_skips_unknown_ids(storage, article_content) -> None:
    article_ids = [store_article(storage, article_content, number) for number in range(1, 121)]

    records = storage.get_articles([*article_ids, "bbc:missing"])

    assert sorted(record.article_id for record in records) == sorted(article_ids)
    assert {record.translated_body for record in records} == {f"Text {number}" for number in range(1, 121)}
    assert storage.get_articles([]) == []
