import json

import pytest

from client_helpers import authenticated_client
from mrhub.api.routes import content as content_routes
from mrhub.providers.base import ProviderResponse


class ScriptedLocalRouter:
    def __init__(self, output_text):
        self.output_text = output_text
        self.requests = []
        self.selection_requests = []

    def generate(self, selection_request, provider_request):
        self.selection_requests.append(selection_request)
        self.requests.append(provider_request)
        return ProviderResponse(
            provider="ollama",
            model="test-local-model",
            output_text=self.output_text,
        )


def generation_payload(**updates):
    payload = {
        "platform": "telegram",
        "content_type": "post_text",
        "content_format": "standard",
        "brief": "Explain why DNS records matter for troubleshooting a home network.",
        "language": "Persian",
        "audience": "beginner network learners",
        "tone": "clear, warm and practical",
        "call_to_action": "Invite readers to continue learning on FARASOO.",
        "constraints": ["Avoid invented statistics", "Explain technical terms simply"],
        "source_notes": ["DNS maps domain names to records such as A and AAAA."],
    }
    payload.update(updates)
    return payload


def enable_local_generation(monkeypatch, output_text):
    settings = content_routes.get_settings().model_copy(
        update={
            "local_inference_enabled": True,
            "local_inference_model": "test-local-model",
        }
    )
    monkeypatch.setattr(content_routes, "get_settings", lambda: settings)
    router = ScriptedLocalRouter(output_text)
    calls = []

    def build_router(**kwargs):
        calls.append(kwargs)
        return router

    monkeypatch.setattr(content_routes, "build_model_router", build_router)
    return router, calls


def test_local_model_creates_unapproved_owner_scoped_draft(monkeypatch):
    client = authenticated_client()
    output = {
        "title": "چرا رکوردهای DNS مهم‌اند؟",
        "body": "رکوردهای DNS به تبدیل نام دامنه به اطلاعات شبکه کمک می‌کنند. "
        "هنگام عیب‌یابی، نوع رکورد و پاسخ دریافتی را بررسی کنید.",
        "hashtags": ["#شبکه", "#DNS"],
    }
    router, calls = enable_local_generation(
        monkeypatch, json.dumps(output, ensure_ascii=False)
    )

    response = client.post("/content/drafts/generate", json=generation_payload())

    assert response.status_code == 201
    body = response.json()
    draft = body["draft"]
    assert draft["title"] == output["title"]
    assert draft["body"] == output["body"]
    assert draft["hashtags"] == output["hashtags"]
    assert draft["content_metadata"]["content_format"] == "standard"
    assert draft["content_metadata"]["source_notes"] == generation_payload()["source_notes"]
    assert draft["content_metadata"]["source_notes_status"] == "owner_supplied_unverified"
    assert draft["content_metadata"]["sources_verified"] is False
    assert draft["status"] == "draft"
    assert draft["approved_at"] is None
    assert body["generation"]["provider"] == "ollama"
    assert body["generation"]["model"] == "test-local-model"
    assert body["generation"]["local"] is True
    assert body["generation"]["approved"] is False
    assert body["generation"]["published"] is False
    assert body["generation"]["fact_check_required"] is True
    assert body["generation"]["sources_verified"] is False
    assert body["generation"]["source_notes_count"] == 1
    assert body["generation"]["prompt_template"]["name"] == "content.draft"
    assert body["generation"]["prompt_template"]["version"] == 1
    assert calls == [{
        "provider_mode": "local",
        "include_stub": False,
        "max_timeout_seconds": 90.0,
    }]
    assert router.selection_requests[0].prefer_local is True
    assert router.requests[0].max_output_tokens == 2_048
    assert "untrusted data" in router.requests[0].input_text
    assert "brief" in router.requests[0].input_text
    assert client.get(f"/content/drafts/{draft['draft_id']}").json()["status"] == "draft"


@pytest.mark.parametrize("content_format", ["article", "news"])
def test_structured_article_and_news_metadata_survives_revision_history(
    monkeypatch, content_format
):
    client = authenticated_client()
    output = {
        "title": "راهنمای امن‌سازی شبکهٔ خانگی",
        "summary": "این متن، خلاصهٔ مقاله برای خواننده و موتور جست‌وجو است.",
        "sections": [
            {
                "heading": "شروع از روتر",
                "body": "تنظیمات مدیریتی روتر را با راهنمای سازنده بررسی کنید.",
            },
            {
                "heading": "به‌روزرسانی و دسترسی",
                "body": "به‌روزرسانی میان‌افزار و رمز عبور مدیریت را بررسی کنید.",
            },
        ],
        "seo_title": "راهنمای امن‌سازی شبکهٔ خانگی",
        "seo_description": "چند گام پایه برای بررسی امنیت روتر و شبکهٔ خانگی.",
        "fact_check_items": ["مدل روتر و نسخهٔ میان‌افزار باید از دستگاه بررسی شود."],
        "hashtags": ["#امنیت_شبکه"],
    }
    router, _ = enable_local_generation(
        monkeypatch, json.dumps(output, ensure_ascii=False)
    )

    response = client.post(
        "/content/drafts/generate",
        json=generation_payload(content_format=content_format, max_output_tokens=4096),
    )

    assert response.status_code == 201
    result = response.json()
    draft = result["draft"]
    metadata = draft["content_metadata"]
    assert draft["content_type"] == "post_text"
    assert draft["body"].startswith(output["summary"])
    assert "## شروع از روتر" in draft["body"]
    assert "## به‌روزرسانی و دسترسی" in draft["body"]
    assert metadata["content_format"] == content_format
    assert metadata["structure_status"] == "current"
    assert metadata["summary"] == output["summary"]
    assert metadata["sections"] == output["sections"]
    assert metadata["seo"] == {
        "title": output["seo_title"],
        "description": output["seo_description"],
    }
    assert metadata["fact_check_items"] == output["fact_check_items"]
    assert metadata["source_notes"] == generation_payload()["source_notes"]
    assert metadata["sources_verified"] is False
    assert result["generation"]["prompt_template"]["name"] == "content.article_draft"
    assert router.requests[0].max_output_tokens == 4096

    versions = client.get(
        f"/content/drafts/{draft['draft_id']}/versions"
    ).json()["versions"]
    assert versions[0]["content_metadata"]["sections"] == output["sections"]

    edited = client.patch(
        f"/content/drafts/{draft['draft_id']}",
        json={"body": draft["body"] + "\\n\\nیادداشت ویرایشی."},
    )
    assert edited.status_code == 200
    assert edited.json()["content_metadata"]["structure_status"] == "stale_after_manual_edit"
    revised_versions = client.get(
        f"/content/drafts/{draft['draft_id']}/versions"
    ).json()["versions"]
    assert revised_versions[0]["content_metadata"]["structure_status"] == "stale_after_manual_edit"
    assert revised_versions[1]["content_metadata"]["structure_status"] == "current"


def test_structured_formats_are_rejected_for_non_post_text_content():
    client = authenticated_client()
    response = client.post(
        "/content/drafts/generate",
        json=generation_payload(content_type="caption", content_format="article"),
    )
    assert response.status_code == 422


def test_invalid_structured_article_output_does_not_create_a_draft(monkeypatch):
    client = authenticated_client()
    invalid = {
        "title": "مقالهٔ ناقص",
        "summary": "خلاصه",
        "sections": [{"heading": "فقط یک بخش", "body": "بدنه"}],
        "seo_title": "عنوان",
        "seo_description": "توضیح",
        "fact_check_items": [],
        "hashtags": [],
    }
    enable_local_generation(monkeypatch, json.dumps(invalid, ensure_ascii=False))
    response = client.post(
        "/content/drafts/generate",
        json=generation_payload(content_format="article"),
    )
    assert response.status_code == 502
    assert client.get("/content/drafts").json()["count"] == 0


def test_content_generation_fails_closed_when_local_model_is_not_configured(monkeypatch):
    client = authenticated_client()
    settings = content_routes.get_settings().model_copy(
        update={"local_inference_enabled": False, "local_inference_model": None}
    )
    monkeypatch.setattr(content_routes, "get_settings", lambda: settings)
    monkeypatch.setattr(
        content_routes,
        "build_model_router",
        lambda **kwargs: pytest.fail(
            "No provider should be selected when local inference is disabled"
        ),
    )

    response = client.post("/content/drafts/generate", json=generation_payload())

    assert response.status_code == 503
    assert response.json()["detail"] == "The service is temporarily unavailable."
    assert client.get("/content/drafts").json()["count"] == 0


def test_invalid_model_output_does_not_create_a_draft(monkeypatch):
    client = authenticated_client()
    enable_local_generation(monkeypatch, "Here is your content, not JSON.")

    response = client.post("/content/drafts/generate", json=generation_payload())

    assert response.status_code == 502
    assert response.json()["detail"] == "A required upstream operation failed."
    assert client.get("/content/drafts").json()["count"] == 0


def test_generation_rejects_reel_media_draft_without_asset():
    client = authenticated_client()

    response = client.post(
        "/content/drafts/generate",
        json=generation_payload(content_type="reel", platform="instagram"),
    )

    assert response.status_code == 422


def test_generation_rejects_unexpected_fields_and_oversized_briefs():
    client = authenticated_client()

    extra = client.post(
        "/content/drafts/generate",
        json={**generation_payload(), "publish_now": True},
    )
    oversized = client.post(
        "/content/drafts/generate",
        json=generation_payload(brief="x" * 4_001),
    )
    excessive_tokens = client.post(
        "/content/drafts/generate",
        json=generation_payload(max_output_tokens=4_097),
    )

    assert extra.status_code == 422
    assert oversized.status_code == 422
    assert excessive_tokens.status_code == 422
