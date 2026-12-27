import json
from uuid import NAMESPACE_URL, UUID, uuid5

import httpx
import pytest

import mrhub.content.danik as danik_module
from mrhub.content.danik import DanikPublishQueueAdapter
from mrhub.content.dispatcher import PermanentPublishError, UnknownPublishOutcome

BASE_URL = "https://mr-siavash-el-ir-bot.mrsiavashirbot.workers.dev"
SECRET = "dedicated-test-publishing-secret-long-enough"
IDEMPOTENCY_KEY = "f" * 64


def make_adapter(handler, *, wait_timeout_seconds=5.0, poll_interval_seconds=0.1):
    client = httpx.Client(transport=httpx.MockTransport(handler))
    adapter = DanikPublishQueueAdapter(
        SECRET,
        BASE_URL,
        client=client,
        wait_timeout_seconds=wait_timeout_seconds,
        poll_interval_seconds=poll_interval_seconds,
    )
    return adapter, client


def draft(**updates):
    value = {
        "platform": "telegram",
        "title": "عنوان",
        "body": "متن اصلی",
        "hashtags": ["#هوش_مصنوعی", "#فناوری"],
    }
    value.update(updates)
    return value


def test_publish_waits_for_danik_sent_receipt_and_uses_stable_request_id():
    posts = []
    status_reads = []

    def handler(request):
        if request.method == "POST":
            payload = json.loads(request.content)
            posts.append(payload)
            return httpx.Response(
                202,
                json={
                    "ok": True,
                    "contract_version": 1,
                    "request_id": payload["request_id"],
                    "status": "pending",
                },
            )
        status_reads.append(request.url.path)
        request_id = posts[0]["request_id"]
        return httpx.Response(
            200,
            json={
                "ok": True,
                "contract_version": 1,
                "request_id": request_id,
                "status": "sent",
                "telegram_message_id": 4321,
            },
        )

    adapter, client = make_adapter(handler)
    try:
        receipt = adapter.publish(draft(), idempotency_key=IDEMPOTENCY_KEY)
    finally:
        adapter.close()
        client.close()

    expected_id = str(
        uuid5(NAMESPACE_URL, f"kheradvar-danik-publish:{IDEMPOTENCY_KEY}")
    )
    assert receipt.provider_post_id == "4321"
    assert len(posts) == 1
    assert posts[0] == {
        "contract_version": 1,
        "request_id": expected_id,
        "text": "عنوان\n\nمتن اصلی\n\n#هوش_مصنوعی #فناوری",
    }
    assert len(status_reads) == 1


def test_delivery_unknown_is_quarantined_without_reposting():
    posts = []

    def handler(request):
        if request.method == "POST":
            payload = json.loads(request.content)
            posts.append(payload)
            return httpx.Response(
                202,
                json={
                    "ok": True,
                    "contract_version": 1,
                    "request_id": payload["request_id"],
                    "status": "pending",
                },
            )
        return httpx.Response(
            200,
            json={
                "ok": True,
                "contract_version": 1,
                "request_id": posts[0]["request_id"],
                "status": "delivery_unknown",
            },
        )

    adapter, client = make_adapter(handler)
    try:
        with pytest.raises(UnknownPublishOutcome):
            adapter.publish(draft(), idempotency_key=IDEMPOTENCY_KEY)
    finally:
        adapter.close()
        client.close()

    assert len(posts) == 1


def test_pending_timeout_checks_status_only_and_never_reposts(monkeypatch):
    posts = []
    reads = []

    class FakeClock:
        current = 0.0

        @classmethod
        def monotonic(cls):
            return cls.current

        @classmethod
        def sleep(cls, seconds):
            cls.current += seconds

    monkeypatch.setattr(danik_module, "time", FakeClock)

    def handler(request):
        if request.method == "POST":
            payload = json.loads(request.content)
            posts.append(payload)
            return httpx.Response(
                202,
                json={
                    "ok": True,
                    "contract_version": 1,
                    "request_id": payload["request_id"],
                    "status": "pending",
                },
            )
        reads.append(request.url.path)
        return httpx.Response(
            200,
            json={
                "ok": True,
                "contract_version": 1,
                "request_id": posts[0]["request_id"],
                "status": "pending",
            },
        )

    adapter, client = make_adapter(
        handler,
        wait_timeout_seconds=5.0,
        poll_interval_seconds=2.0,
    )
    try:
        with pytest.raises(UnknownPublishOutcome):
            adapter.publish(draft(), idempotency_key=IDEMPOTENCY_KEY)
    finally:
        adapter.close()
        client.close()

    assert len(posts) == 1
    assert len(reads) >= 2


def test_ambiguous_post_transport_failure_uses_status_lookup_without_retry():
    posts = []

    def handler(request):
        if request.method == "POST":
            posts.append(request)
            raise httpx.ReadTimeout("simulated response loss")
        return httpx.Response(404, json={"error": "request_not_found"})

    adapter, client = make_adapter(handler)
    try:
        with pytest.raises(UnknownPublishOutcome):
            adapter.publish(draft(), idempotency_key=IDEMPOTENCY_KEY)
    finally:
        adapter.close()
        client.close()

    assert len(posts) == 1


def test_local_media_asset_is_rejected_before_network_access():
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(500)

    adapter, client = make_adapter(handler)
    try:
        with pytest.raises(PermanentPublishError):
            adapter.publish(
                draft(media_asset={"path": "/private/video.mp4"}),
                idempotency_key=IDEMPOTENCY_KEY,
            )
    finally:
        adapter.close()
        client.close()

    assert requests == []




def media_draft(media_type="image/png", *, asset_id="123e4567-e89b-42d3-a456-426614174000", **updates):
    value = draft(
        media_asset_id=asset_id,
        media_asset={
            "asset_id": asset_id,
            "media_type": media_type,
            "filename": "approved-media",
            "file_size": 4096,
        },
    )
    value.update(updates)
    return value


@pytest.mark.parametrize(
    ("media_type", "field"),
    [("image/jpeg", "image_url"), ("image/png", "image_url"), ("video/mp4", "video_url")],
)
def test_media_publish_uses_separate_v2_contract_and_correlated_receipt(
    monkeypatch, media_type, field
):
    now = int(danik_module.time.time())
    asset_id = "123e4567-e89b-42d3-a456-426614174000"
    signed_url = (
        "https://media.example.com/public/media/"
        + asset_id
        + "?expires="
        + str(now + 600)
        + "&signature="
        + "a" * 64
    )
    monkeypatch.setattr(danik_module, "sign_asset_url", lambda value: signed_url)
    posts = []
    status_reads = []

    def handler(request):
        if request.method == "POST":
            payload = json.loads(request.content)
            posts.append(payload)
            assert request.url.path == danik_module.MEDIA_PUBLISH_PATH
            return httpx.Response(
                202,
                json={
                    "ok": True,
                    "contract_version": 2,
                    "request_id": payload["request_id"],
                    "status": "pending",
                },
            )
        status_reads.append(request.url.path)
        return httpx.Response(
            200,
            json={
                "ok": True,
                "contract_version": 2,
                "request_id": posts[0]["request_id"],
                "status": "sent",
                "telegram_message_id": 4322,
            },
        )

    adapter, client = make_adapter(handler)
    try:
        receipt = adapter.publish(
            media_draft(media_type),
            idempotency_key=IDEMPOTENCY_KEY,
        )
    finally:
        adapter.close()
        client.close()

    expected_id = str(
        uuid5(
            NAMESPACE_URL,
            f"kheradvar-danik-media-publish:v2:{IDEMPOTENCY_KEY}",
        )
    )
    assert receipt.provider_post_id == "4322"
    assert posts == [
        {
            "contract_version": 2,
            "request_id": expected_id,
            "text": "عنوان\n\nمتن اصلی\n\n#هوش_مصنوعی #فناوری",
            field: signed_url,
        }
    ]
    assert len(status_reads) == 1
    assert "path" not in str(posts[0])
    assert "storage_key" not in str(posts[0])


def test_media_publish_rejects_local_paths_and_arbitrary_urls_before_network(monkeypatch):
    requests = []
    monkeypatch.setattr(
        danik_module,
        "sign_asset_url",
        lambda _asset_id: "https://media.example.com/public/media/123e4567-e89b-42d3-a456-426614174000?expires=1800000600&signature=" + "a" * 64,
    )

    def handler(request):
        requests.append(request)
        return httpx.Response(500)

    adapter, client = make_adapter(handler)
    try:
        unsafe = media_draft()
        unsafe["media_asset"]["path"] = "/private/file.png"
        with pytest.raises(PermanentPublishError):
            adapter.publish(
                unsafe,
                idempotency_key=IDEMPOTENCY_KEY,
            )
        unsafe_top_level = media_draft()
        unsafe_top_level["image_url"] = "https://attacker.example/file.png"
        with pytest.raises(PermanentPublishError):
            adapter.publish(
                unsafe_top_level,
                idempotency_key=IDEMPOTENCY_KEY,
            )
        with pytest.raises(PermanentPublishError):
            adapter.publish(
                draft(image_url="https://attacker.example/file.png"),
                idempotency_key=IDEMPOTENCY_KEY,
            )
        with pytest.raises(PermanentPublishError):
            adapter.publish(
                media_draft("image/webp"),
                idempotency_key=IDEMPOTENCY_KEY,
            )
    finally:
        adapter.close()
        client.close()

    assert requests == []


def test_media_publish_rejects_expired_or_malformed_signed_urls_before_network(monkeypatch):
    asset_id = "123e4567-e89b-42d3-a456-426614174000"
    expired_url = (
        "https://media.example.com/public/media/"
        + asset_id
        + "?expires=1&signature="
        + "a" * 64
    )
    monkeypatch.setattr(danik_module, "sign_asset_url", lambda _asset_id: expired_url)
    requests = []
    adapter, client = make_adapter(lambda request: requests.append(request) or httpx.Response(500))
    try:
        with pytest.raises(PermanentPublishError):
            adapter.publish(media_draft(), idempotency_key=IDEMPOTENCY_KEY)
    finally:
        adapter.close()
        client.close()
    assert requests == []




def test_media_publish_enforces_the_stricter_danik_receiver_size_limits(monkeypatch):
    now = int(danik_module.time.time())
    asset_id = "123e4567-e89b-42d3-a456-426614174000"
    signed_url = (
        "https://media.example.com/public/media/"
        + asset_id
        + "?expires="
        + str(now + 600)
        + "&signature="
        + "a" * 64
    )
    monkeypatch.setattr(danik_module, "sign_asset_url", lambda _asset_id: signed_url)
    requests = []
    adapter, client = make_adapter(lambda request: requests.append(request) or httpx.Response(500))
    try:
        oversized_image = media_draft("image/png")
        oversized_image["media_asset"]["file_size"] = danik_module.DANIK_IMAGE_MAX_BYTES + 1
        with pytest.raises(PermanentPublishError):
            adapter.publish(oversized_image, idempotency_key=IDEMPOTENCY_KEY)

        oversized_video = media_draft("video/mp4")
        oversized_video["media_asset"]["file_size"] = danik_module.DANIK_VIDEO_MAX_BYTES + 1
        with pytest.raises(PermanentPublishError):
            adapter.publish(oversized_video, idempotency_key=IDEMPOTENCY_KEY)
    finally:
        adapter.close()
        client.close()
    assert requests == []


def test_ambiguous_media_post_uses_status_only_and_never_reposts(monkeypatch):
    now = int(danik_module.time.time())
    asset_id = "123e4567-e89b-42d3-a456-426614174000"
    signed_url = (
        "https://media.example.com/public/media/"
        + asset_id
        + "?expires="
        + str(now + 600)
        + "&signature="
        + "b" * 64
    )
    monkeypatch.setattr(danik_module, "sign_asset_url", lambda _asset_id: signed_url)
    posts = []
    reads = []

    def handler(request):
        if request.method == "POST":
            posts.append(request)
            raise httpx.ReadTimeout("simulated lost response")
        reads.append(request.url.path)
        return httpx.Response(404, json={"error": "request_not_found"})

    adapter, client = make_adapter(handler)
    try:
        with pytest.raises(UnknownPublishOutcome):
            adapter.publish(media_draft(), idempotency_key=IDEMPOTENCY_KEY)
    finally:
        adapter.close()
        client.close()

    assert len(posts) == 1
    assert len(reads) == 1


def test_media_receipt_requires_exact_version_request_id_and_integer_message_id():
    request_id = str(uuid5(NAMESPACE_URL, f"kheradvar-danik-media-publish:v2:{IDEMPOTENCY_KEY}"))
    good = {
        "ok": True,
        "contract_version": 2,
        "request_id": request_id,
        "status": "sent",
        "telegram_message_id": 4322,
    }
    receipt = DanikPublishQueueAdapter._media_receipt_or_terminal(good, request_id)
    assert receipt is not None
    assert receipt.provider_post_id == "4322"

    for changed in (
        {**good, "contract_version": True},
        {**good, "contract_version": 2.0},
        {**good, "request_id": str(UUID("123e4567-e89b-42d3-a456-426614174000"))},
        {**good, "telegram_message_id": True},
        {**good, "telegram_message_id": "4322"},
        {**good, "status": []},
    ):
        with pytest.raises(UnknownPublishOutcome):
            DanikPublishQueueAdapter._media_receipt_or_terminal(changed, request_id)


def test_non_telegram_draft_is_rejected():
    adapter, client = make_adapter(lambda request: httpx.Response(500))
    try:
        with pytest.raises(PermanentPublishError):
            adapter.publish(
                draft(platform="instagram"),
                idempotency_key=IDEMPOTENCY_KEY,
            )
    finally:
        adapter.close()
        client.close()


def test_rejected_request_is_not_polled_or_retried():
    posts = []

    def handler(request):
        posts.append(request)
        return httpx.Response(400, json={"error": "invalid_publish_payload"})

    adapter, client = make_adapter(handler)
    try:
        with pytest.raises(PermanentPublishError):
            adapter.publish(draft(), idempotency_key=IDEMPOTENCY_KEY)
    finally:
        adapter.close()
        client.close()

    assert len(posts) == 1


def test_adapter_rejects_unapproved_or_insecure_worker_urls():
    with pytest.raises(ValueError):
        DanikPublishQueueAdapter(SECRET, "http://" + BASE_URL.removeprefix("https://"))
    with pytest.raises(ValueError):
        DanikPublishQueueAdapter(SECRET, "https://other.example")


def test_adapter_quarantines_unsupported_contract_version():
    def handler(request):
        if request.method == "POST":
            payload = json.loads(request.content)
            return httpx.Response(
                202,
                json={
                    "ok": True,
                    "contract_version": 2,
                    "request_id": payload["request_id"],
                    "status": "pending",
                },
            )
        return httpx.Response(404, json={"error": "request_not_found"})

    adapter, client = make_adapter(handler)
    try:
        with pytest.raises(UnknownPublishOutcome):
            adapter.publish(draft(), idempotency_key=IDEMPOTENCY_KEY)
    finally:
        adapter.close()
        client.close()


@pytest.mark.parametrize("invalid_version", [True, False, 1.0, "1", None])
def test_adapter_quarantines_non_integer_contract_versions(invalid_version):
    def handler(request):
        payload = json.loads(request.content)
        return httpx.Response(
            202,
            json={
                "ok": True,
                "contract_version": invalid_version,
                "request_id": payload["request_id"],
                "status": "sent",
                "telegram_message_id": 4321,
            },
        )

    adapter, client = make_adapter(handler)
    try:
        with pytest.raises(UnknownPublishOutcome):
            adapter.publish(draft(), idempotency_key=IDEMPOTENCY_KEY)
    finally:
        adapter.close()
        client.close()
