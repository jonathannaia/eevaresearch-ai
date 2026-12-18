"""scripts/repair_hide_image_only_stories.py: which stored stories it
hides (2026-12-18)."""
from __future__ import annotations

from scripts import repair_hide_image_only_stories as repair

_GALLERY = '<figure class="wp-block-gallery"><figure><img alt="" src="https://img.global.news.samsung.com/a.jpg"/></figure></figure>'


def _story(story_id, headline, status="Published", version=2):
    return {"id": story_id, "company_name": "Samsung Electronics", "headline": headline,
            "status": status, "version": version}


def _source(story_id, body, url="https://news.samsung.com/global/x"):
    return {"story_id": story_id, "url": url, "excerpt_original": body}


def test_only_stories_whose_bodies_hold_no_words_are_hidden():
    stories = [
        _story("campus", "Samsung Nano City – Giheung"),
        _story("release", "From Smart City to Race Circuit: Samsung’s The Wall in Control Rooms"),
        _story("title-only", "Samsung Announces Q4 Results"),
        _story("already", "Samsung Nano City – Onyang", status="Suppressed"),
        _story("no-source", "Samsung Smart City – Gumi"),
    ]
    sources = [
        _source("campus", _GALLERY),
        _source("release", _GALLERY + "<p>On the front lines of crisis management.</p>"),
        _source("title-only", None),
        _source("already", _GALLERY),
    ]
    (hide,) = repair.plan(stories, sources)
    assert hide.story_id == "campus"
    assert hide.status == "Published" and hide.version == 2


def test_a_story_with_one_body_that_has_text_is_kept():
    stories = [_story("mixed", "Samsung Nano City – Giheung")]
    sources = [_source("mixed", _GALLERY), _source("mixed", "<p>Giheung campus opens a new line.</p>")]
    assert repair.plan(stories, sources) == []
