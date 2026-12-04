from __future__ import annotations

from pathlib import Path

from newsr.domain import ProviderTarget, SectionCandidate
from newsr.providers.hyperallergic import (
    BASE_TARGET_OPTIONS,
    DEFAULT_TARGET_SLUGS,
    HYPERALLERGIC_ROOT,
    HyperallergicProvider,
    article_id_from_url,
    is_article_url,
    normalize_target_path,
    normalize_url,
    parse_article_html,
    parse_section_html,
)
from newsr.providers.registry import build_provider_registry

ARTICLE_ID = "mona-chalabi-named-first-artist-in-residence-at-nyc-mayors-office"
ARTICLE_URL = f"https://hyperallergic.com/{ARTICLE_ID}/"


def _article_candidate() -> SectionCandidate:
    return SectionCandidate(
        article_id=ARTICLE_ID,
        provider_id="hyperallergic",
        provider_article_id=ARTICLE_ID,
        url=ARTICLE_URL,
        category="News",
    )


def test_parse_section_html_extracts_unique_candidates_and_rejects_non_articles() -> None:
    html = Path("tests/fixtures/hyperallergic_listing_news.html").read_text(encoding="utf-8")

    candidates = parse_section_html(html, "News")

    assert [candidate.article_id for candidate in candidates] == [
        "sarah-suzuki-named-director-of-mca-chicago",
        "mona-chalabi-named-first-artist-in-residence-at-nyc-mayors-office",
        "major-met-exhibition-to-set-sail-across-ancient-greece",
    ]


def test_parse_section_html_ignores_header_trending_cards() -> None:
    html = Path("tests/fixtures/hyperallergic_listing_news.html").read_text(encoding="utf-8")

    candidates = parse_section_html(html, "Opinion")

    assert "why-did-the-us-stop-tracking-its-trillion-dollar-creative-economy" not in {
        candidate.article_id for candidate in candidates
    }


def test_parse_section_html_keeps_opportunities_posts_only_for_their_target() -> None:
    html = Path("tests/fixtures/hyperallergic_listing_news.html").read_text(encoding="utf-8")

    opportunities = parse_section_html(html, "Opportunities")

    assert "calls-for-artists-across-the-united-states" in {
        candidate.article_id for candidate in opportunities
    }
    assert "fully-funded-graduate-programs-in-the-arts" not in {
        candidate.article_id for candidate in opportunities
    }


def test_parse_article_html_extracts_body_metadata() -> None:
    html = Path("tests/fixtures/hyperallergic_article.html").read_text(encoding="utf-8")

    article = parse_article_html(html, _article_candidate())

    assert article.url == ARTICLE_URL
    assert article.title == "Mona Chalabi Named First Artist-in-Residence at NYC Mayor's Office"
    assert article.author == "Rhea Nayyar"
    assert article.published_at is not None
    assert article.published_at.isoformat() == "2026-12-03T21:05:33+00:00"
    assert "getting its first resident artist" in article.body
    assert "affordability crisis" in article.body
    assert "photo courtesy the artist" not in article.body
    assert "Subscribe to our newsletter" not in article.body
    assert "Keep reading with your email" not in article.body
    assert "staff reporter at Hyperallergic" not in article.body
    assert "Tagged" not in article.body


def test_parse_article_html_reads_author_from_meta_without_byline() -> None:
    html = Path("tests/fixtures/hyperallergic_article.html").read_text(encoding="utf-8")
    start = html.index('<div class="post-info')
    end = html.index('<div class="post-content')

    article = parse_article_html(html[:start] + html[end:], _article_candidate())

    assert article.author == "Rhea Nayyar"


def test_default_targets_match_curated_hyperallergic_catalog() -> None:
    targets = HyperallergicProvider().default_targets()

    assert [option.slug for option in BASE_TARGET_OPTIONS][:4] == [
        "news",
        "reviews",
        "opinion",
        "film",
    ]
    assert [target.payload for target in targets][:4] == [
        {"path": "/tag/news/"},
        {"path": "/tag/review/"},
        {"path": "/tag/opinion/"},
        {"path": "/tag/film/"},
    ]
    assert {target.target_key for target in targets if target.selected} == DEFAULT_TARGET_SLUGS


def test_fetch_candidates_returns_provider_scoped_candidates_for_selected_target() -> None:
    html = Path("tests/fixtures/hyperallergic_listing_news.html").read_text(encoding="utf-8")

    class StubProvider(HyperallergicProvider):
        @staticmethod
        def _read_url(url: str, cancellation=None) -> str:  # type: ignore[no-untyped-def]
            return html

    target = ProviderTarget(
        provider_id="hyperallergic",
        target_key="news",
        target_kind="category",
        label="News",
        payload={"path": "/tag/news/"},
        selected=True,
    )

    candidates = StubProvider().fetch_candidates(target, limit=5)

    assert [(candidate.article_id, candidate.provider_article_id, candidate.category) for candidate in candidates] == [
        (
            "hyperallergic:sarah-suzuki-named-director-of-mca-chicago",
            "sarah-suzuki-named-director-of-mca-chicago",
            "News",
        ),
        (
            "hyperallergic:mona-chalabi-named-first-artist-in-residence-at-nyc-mayors-office",
            "mona-chalabi-named-first-artist-in-residence-at-nyc-mayors-office",
            "News",
        ),
        (
            "hyperallergic:major-met-exhibition-to-set-sail-across-ancient-greece",
            "major-met-exhibition-to-set-sail-across-ancient-greece",
            "News",
        ),
    ]


def test_fetch_article_returns_provider_scoped_content() -> None:
    html = Path("tests/fixtures/hyperallergic_article.html").read_text(encoding="utf-8")

    class StubProvider(HyperallergicProvider):
        @staticmethod
        def _read_url(url: str, cancellation=None) -> str:  # type: ignore[no-untyped-def]
            return html

    candidate = SectionCandidate(
        article_id=f"hyperallergic:{ARTICLE_ID}",
        provider_id="hyperallergic",
        provider_article_id=ARTICLE_ID,
        url=ARTICLE_URL,
        category="News",
    )

    article = StubProvider().fetch_article(candidate)

    assert article.article_id == f"hyperallergic:{ARTICLE_ID}"
    assert article.provider_id == "hyperallergic"
    assert article.provider_article_id == ARTICLE_ID
    assert article.title == "Mona Chalabi Named First Artist-in-Residence at NYC Mayor's Office"
    assert article.author == "Rhea Nayyar"


def test_url_helpers_normalize_and_derive_stable_article_ids() -> None:
    url = normalize_url(
        "http://hyperallergic.com/times-person-of-the-year-swaps-construction-workers-for-tech-billionaires/?utm_source=test#top"
    )

    assert (
        url
        == "https://hyperallergic.com/times-person-of-the-year-swaps-construction-workers-for-tech-billionaires/"
    )
    assert normalize_target_path("tag/news") == "/tag/news/"
    assert is_article_url(url) is True
    assert is_article_url("https://hyperallergic.com/tag/news/") is False
    assert is_article_url("https://hyperallergic.com/author/rhea-nayyar/") is False
    assert is_article_url("https://hyperallergic.com/newsletters/") is False
    assert is_article_url("https://hyperallergic.com/about/") is False
    assert is_article_url("https://example.com/times-person-of-the-year/") is False
    assert (
        article_id_from_url(url)
        == "times-person-of-the-year-swaps-construction-workers-for-tech-billionaires"
    )


def test_registry_includes_hyperallergic_provider() -> None:
    registry = build_provider_registry()

    assert "hyperallergic" in registry
    assert registry["hyperallergic"].display_name == "Hyperallergic"
    assert HYPERALLERGIC_ROOT == "https://hyperallergic.com"
