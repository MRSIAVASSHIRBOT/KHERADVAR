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
    assert 'name="source_notes"' in html
    assert 'name="constraints"' in html
    assert "تولید پیش‌نویس با مدل محلی" in html
    assert 'api("/content/drafts/generate"' in script
    assert ".split(/\\r?\\n/)" in script
    assert "loadContentDrafts()" in script
