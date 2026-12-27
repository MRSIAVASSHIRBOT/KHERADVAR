from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_local_content_generation_form_calls_only_the_draft_generation_endpoint():
    html = (ROOT / "backend" / "mrhub" / "web" / "index.html").read_text(
        encoding="utf-8"
    )
    script = (ROOT / "backend" / "mrhub" / "web" / "app.js").read_text(
        encoding="utf-8"
    )

    assert 'id="content-generation-form"' in html
    assert 'name="brief"' in html
    assert 'name="content_format"' in html
    assert 'value="article">مقالهٔ ساختاریافته' in html
    assert 'value="news">خبر ساختاریافته' in html
    assert 'name="source_notes"' in html
    assert 'name="constraints"' in html
    assert 'name="max_output_tokens"' in html
    assert 'value="4096">مقالهٔ بلند' in html
    assert 'content_format: form.get("content_type") === "post_text"' in script
    assert 'max_output_tokens: Number(form.get("max_output_tokens") || 2048)' in script
    assert 'structure_status === "stale_after_manual_edit"' in script
    assert 'contentMetadata.fact_check_items' in script
    assert 'contentMetadata.source_notes' in script
    assert 'Array.isArray(contentMetadata.sections)' in script
    assert 'structuredMetadataIsCurrent = contentMetadata.structure_status === "current"' in script
    assert 'structuredMetadataIsCurrent && typeof contentMetadata.summary === "string"' in script
    assert "تولید پیش‌نویس با مدل محلی" in html
    assert 'api("/content/drafts/generate"' in script
    assert ".split(/\\r?\\n/)" in script
    assert "loadContentDrafts()" in script
