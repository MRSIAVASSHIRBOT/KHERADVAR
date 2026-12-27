"""Text-only Telegram publishing through DANIK's authenticated queue."""
from __future__ import annotations

import time
from urllib.parse import urlsplit
from uuid import NAMESPACE_URL, uuid5

import httpx

from mrhub.content.dispatcher import (
    PermanentPublishError,
    PublishReceipt,
    UnknownPublishOutcome,
)

DANIK_WORKER_HOST = "mr-siavash-el-ir-bot.mrsiavashirbot.workers.dev"
PUBLISH_PATH = "/external/kheradvar/publish-queue"
PUBLISH_CONTRACT_VERSION = 1


class DanikPublishQueueAdapter:
    """Submit one text post to DANIK and wait for its authoritative Telegram receipt.

    KHERADVAR never calls Telegram Bot API. The stable request UUID is derived from
    the schedule idempotency key, and status polling never resubmits a publication.
    """

    def __init__(
        self,
        publish_secret: str,
        base_url: str,
        *,
        timeout_seconds: float = 10.0,
        poll_interval_seconds: float = 2.0,
        wait_timeout_seconds: float = 75.0,
        client: httpx.Client | None = None,
    ) -> None:
        if not isinstance(publish_secret, str) or len(publish_secret) < 32:
            raise ValueError(
                "A dedicated DANIK publishing secret of at least 32 characters "
                "is required"
            )
        try:
            parsed = urlsplit(base_url)
            port = parsed.port
        except (TypeError, ValueError) as exc:
            raise ValueError("DANIK base URL is invalid") from exc
        if (
            parsed.scheme != "https"
            or parsed.hostname != DANIK_WORKER_HOST
            or port not in (None, 443)
            or parsed.username is not None
            or parsed.password is not None
            or parsed.path not in ("", "/")
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError(
                "DANIK base URL must use the approved HTTPS Worker host"
            )
        if not 1.0 <= timeout_seconds <= 30.0:
            raise ValueError("DANIK request timeout must be between 1 and 30 seconds")
        if not 0.1 <= poll_interval_seconds <= 10.0:
            raise ValueError(
                "DANIK polling interval must be between 0.1 and 10 seconds"
            )
        if not 5.0 <= wait_timeout_seconds <= 120.0:
            raise ValueError(
                "DANIK wait timeout must be between 5 and 120 seconds"
            )

        self._base_url = f"https://{DANIK_WORKER_HOST}"
        self._headers = {"X-KHERADVAR-PUBLISH-KEY": publish_secret}
        self._poll_interval = poll_interval_seconds
        self._wait_timeout = wait_timeout_seconds
        self._client = client or httpx.Client(
            timeout=timeout_seconds,
            follow_redirects=False,
            trust_env=False,
        )
        self._owns_client = client is None

    @staticmethod
    def _request_id(idempotency_key: str) -> str:
        if not isinstance(idempotency_key, str) or not idempotency_key.strip():
            raise PermanentPublishError("A stable schedule idempotency key is required")
        return str(uuid5(NAMESPACE_URL, f"kheradvar-danik-publish:{idempotency_key}"))

    @staticmethod
    def _post_text(draft: dict[str, object]) -> str:
        if any(
            draft.get(key) is not None
            for key in (
                "media_asset_id", "media_asset", "media_url", "video_url", "image_url"
            )
        ):
            raise PermanentPublishError(
                "DANIK handoff currently accepts text-only posts; "
                "media handoff is not enabled"
            )
        title = draft.get("title")
        body = draft.get("body")
        title_text = title.strip() if isinstance(title, str) else ""
        body_text = body.strip() if isinstance(body, str) else ""
        parts: list[str] = []
        if title_text and not body_text.startswith(title_text):
            parts.append(title_text)
        if body_text:
            parts.append(body_text)
        hashtags = draft.get("hashtags")
        if isinstance(hashtags, list):
            tag_text = " ".join(
                tag.strip() for tag in hashtags if isinstance(tag, str) and tag.strip()
            )
            if tag_text:
                parts.append(tag_text)
        text = "\n\n".join(parts).strip()
        if not text or len(text) > 3800 or "\x00" in text:
            raise PermanentPublishError(
                "DANIK text must contain 1 to 3800 valid characters"
            )
        return text

    @staticmethod
    def _receipt_or_terminal(payload: object, request_id: str) -> PublishReceipt | None:
        if (
            not isinstance(payload, dict)
            or type(payload.get("contract_version")) is not int
            or payload.get("contract_version") != PUBLISH_CONTRACT_VERSION
            or payload.get("request_id") != request_id
        ):
            raise UnknownPublishOutcome(
                "DANIK returned an uncorrelated publication status"
            )
        status = payload.get("status")
        if status == "sent":
            raw_message_id = payload.get("telegram_message_id")
            try:
                message_id = int(raw_message_id)
            except (TypeError, ValueError):
                message_id = 0
            if message_id <= 0:
                raise UnknownPublishOutcome(
                    "DANIK sent state did not include a valid Telegram message ID"
                )
            return PublishReceipt(provider_post_id=str(message_id))
        if status in {"failed", "expired"}:
            raise PermanentPublishError(
                "DANIK definitively rejected or expired the publication"
            )
        if status == "delivery_unknown":
            raise UnknownPublishOutcome("DANIK could not confirm Telegram delivery")
        if status in {"pending", "processing"}:
            return None
        raise UnknownPublishOutcome("DANIK returned an unsupported publication state")

    def _get_status(self, request_id: str) -> dict[str, object]:
        try:
            response = self._client.get(
                f"{self._base_url}{PUBLISH_PATH}/{request_id}",
                headers=self._headers,
            )
        except httpx.HTTPError as exc:
            raise UnknownPublishOutcome(
                "DANIK status lookup failed; publication will not be resubmitted"
            ) from exc
        if response.status_code != 200:
            raise UnknownPublishOutcome(
                "DANIK status could not be verified; publication will not "
                "be resubmitted"
            )
        try:
            payload = response.json()
        except ValueError as exc:
            raise UnknownPublishOutcome(
                "DANIK returned an unreadable status; publication will not "
                "be resubmitted"
            ) from exc
        if not isinstance(payload, dict) or payload.get("ok") is not True:
            raise UnknownPublishOutcome(
                "DANIK returned an invalid status; publication will not be resubmitted"
            )
        return payload

    def _wait_for_receipt(self, request_id: str) -> PublishReceipt:
        deadline = time.monotonic() + self._wait_timeout
        while True:
            payload = self._get_status(request_id)
            receipt = self._receipt_or_terminal(payload, request_id)
            if receipt is not None:
                return receipt
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise UnknownPublishOutcome(
                    "DANIK publication remains pending; request is quarantined "
                    "and will not be resubmitted"
                )
            time.sleep(min(self._poll_interval, remaining))

    def publish(
        self, draft: dict[str, object], *, idempotency_key: str
    ) -> PublishReceipt:
        if draft.get("platform") != "telegram":
            raise PermanentPublishError("DANIK adapter received a non-Telegram draft")
        request_id = self._request_id(idempotency_key)
        text = self._post_text(draft)
        try:
            response = self._client.post(
                f"{self._base_url}{PUBLISH_PATH}",
                headers=self._headers,
                json={
                    "contract_version": PUBLISH_CONTRACT_VERSION,
                    "request_id": request_id,
                    "text": text,
                },
            )
        except httpx.HTTPError:
            # The request may have reached DANIK. Query its idempotent status only;
            # never replay the POST after an ambiguous transport failure.
            return self._wait_for_receipt(request_id)

        if response.status_code in {400, 401, 403, 409}:
            raise PermanentPublishError("DANIK rejected the publication request")
        if response.status_code not in {200, 202}:
            return self._wait_for_receipt(request_id)
        try:
            payload = response.json()
        except ValueError:
            return self._wait_for_receipt(request_id)
        receipt = self._receipt_or_terminal(payload, request_id)
        if receipt is not None:
            return receipt
        return self._wait_for_receipt(request_id)

    def close(self) -> None:
        if self._owns_client:
            self._client.close()
