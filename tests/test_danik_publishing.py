import json
from uuid import NAMESPACE_URL, uuid5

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
