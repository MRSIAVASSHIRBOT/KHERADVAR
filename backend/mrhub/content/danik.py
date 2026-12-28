"""Text and signed-media Telegram publishing through DANIK's authenticated queue."""
from __future__ import annotations

import re
import time
from urllib.parse import urlsplit
from uuid import NAMESPACE_URL, UUID, uuid5

import httpx
from fastapi import HTTPException

from mrhub.api.routes.public_media import sign_asset_url
from mrhub.content.dispatcher import (
    PermanentPublishError,
    PublishReceipt,
    UnknownPublishOutcome,
)
from mrhub.media.repository import MAX_OUTPUT_BYTES, MAX_UPLOAD_BYTES

DANIK_WORKER_HOST = "mr-siavash-el-ir-bot.mrsiavashirbot.workers.dev"
PUBLISH_PATH = "/external/kheradvar/publish-queue"
PUBLISH_CONTRACT_VERSION = 1
MEDIA_PUBLISH_PATH = "/external/kheradvar/media-publish-queue"
MEDIA_PUBLISH_CONTRACT_VERSION = 2
MEDIA_CAPTION_MAX_UTF16_UNITS = 1024
DANIK_IMAGE_MAX_BYTES = 10_000_000
DANIK_VIDEO_MAX_BYTES = 20_000_000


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
        if not isinstance(status, str):
            raise UnknownPublishOutcome(
                "DANIK returned a publication status with an invalid type"
            )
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


    @staticmethod
    def _media_request_id(idempotency_key: str) -> str:
        if not isinstance(idempotency_key, str) or not idempotency_key.strip():
            raise PermanentPublishError("A stable schedule idempotency key is required")
        return str(
            uuid5(
                NAMESPACE_URL,
                f"kheradvar-danik-media-publish:v2:{idempotency_key}",
            )
        )

    @staticmethod
    def _post_caption(draft: dict[str, object]) -> str:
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
        caption = "\n\n".join(parts).strip()
        utf16_units = len(caption.encode("utf-16-le")) // 2
        if (
            not caption
            or utf16_units > MEDIA_CAPTION_MAX_UTF16_UNITS
            or "\x00" in caption
        ):
            raise PermanentPublishError(
                "DANIK media caption must contain 1 to 1024 UTF-16 code units"
            )
        return caption

    @staticmethod
    def _signed_media_url(draft: dict[str, object]) -> tuple[str, str]:
        media_asset_id = draft.get("media_asset_id")
        media_asset = draft.get("media_asset")
        if not isinstance(media_asset_id, str) or not isinstance(media_asset, dict):
            raise PermanentPublishError("An approved media asset descriptor is required")
        if any(
            key in media_asset
            for key in ("path", "storage_key", "media_url", "image_url", "video_url")
        ) or any(
            key in draft
            for key in ("path", "storage_key", "media_url", "image_url", "video_url")
        ):
            raise PermanentPublishError(
                "Local paths and caller-supplied media URLs are not accepted"
            )
        try:
            asset_id = str(UUID(media_asset_id))
        except (ValueError, TypeError, AttributeError) as exc:
            raise PermanentPublishError("Media asset ID is invalid") from exc
        if media_asset.get("asset_id") != asset_id:
            raise PermanentPublishError("Media asset descriptor does not match its ID")
        media_type = media_asset.get("media_type")
        file_size = media_asset.get("file_size")
        if not isinstance(media_type, str):
            raise PermanentPublishError("Media asset type is invalid")
        if type(file_size) is not int or file_size <= 0:
            raise PermanentPublishError("Media asset size is invalid")
        if media_type in {"image/jpeg", "image/png"}:
            if file_size > min(MAX_UPLOAD_BYTES, DANIK_IMAGE_MAX_BYTES):
                raise PermanentPublishError("Image asset exceeds the supported size")
            media_kind = "image"
        elif media_type == "video/mp4":
            if file_size > min(MAX_OUTPUT_BYTES, DANIK_VIDEO_MAX_BYTES):
                raise PermanentPublishError("Video asset exceeds the supported size")
            media_kind = "video"
        else:
            raise PermanentPublishError("DANIK supports JPEG, PNG, and MP4 media only")

        try:
            signed_url = sign_asset_url(asset_id)
            parsed = urlsplit(signed_url)
            hostname = parsed.hostname
            query_match = re.fullmatch(
                r"expires=([0-9]+)&signature=([0-9a-f]{64})",
                parsed.query,
            )
            if (
                len(signed_url) > 2048
                or parsed.scheme != "https"
                or not hostname
                or not re.fullmatch(
                    r"(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}",
                    hostname,
                )
                or parsed.netloc != hostname
                or parsed.username is not None
                or parsed.password is not None
                or parsed.fragment
                or parsed.path != f"/public/media/{asset_id}"
                or query_match is None
            ):
                raise ValueError("Signed media URL does not match the v2 route contract")
            expires_raw = query_match.group(1)
            signature = query_match.group(2)
            expires = int(expires_raw)
            now = int(time.time())
            if (
                not expires_raw.isdigit()
                or str(expires) != expires_raw
                or not now < expires <= now + 900
                or len(signature) != 64
                or any(char not in "0123456789abcdef" for char in signature)
            ):
                raise ValueError("Signed media URL expiry or signature is invalid")
        except (HTTPException, ValueError, TypeError) as exc:
            raise PermanentPublishError(
                "KHERADVAR public media URL is not configured or valid"
            ) from exc
        return signed_url, media_kind

    @staticmethod
    def _media_receipt_or_terminal(
        payload: object, request_id: str
    ) -> PublishReceipt | None:
        if (
            not isinstance(payload, dict)
            or payload.get("ok") is not True
            or type(payload.get("contract_version")) is not int
            or payload.get("contract_version") != MEDIA_PUBLISH_CONTRACT_VERSION
            or payload.get("request_id") != request_id
        ):
            raise UnknownPublishOutcome(
                "DANIK returned an uncorrelated media publication status"
            )
        status = payload.get("status")
        if not isinstance(status, str):
            raise UnknownPublishOutcome(
                "DANIK returned a media status with an invalid type"
            )
        if status == "sent":
            message_id = payload.get("telegram_message_id")
            if type(message_id) is not int or message_id <= 0:
                raise UnknownPublishOutcome(
                    "DANIK media sent state did not include a valid Telegram message ID"
                )
            return PublishReceipt(provider_post_id=str(message_id))
        if status in {"failed", "expired"}:
            raise PermanentPublishError(
                "DANIK definitively rejected or expired the media publication"
            )
        if status == "delivery_unknown":
            raise UnknownPublishOutcome(
                "DANIK could not confirm Telegram media delivery"
            )
        if status in {"pending", "processing"}:
            return None
        raise UnknownPublishOutcome(
            "DANIK returned an unsupported media publication state"
        )

    def _get_media_status(self, request_id: str) -> dict[str, object]:
        try:
            response = self._client.get(
                f"{self._base_url}{MEDIA_PUBLISH_PATH}/{request_id}",
                headers=self._headers,
            )
        except httpx.HTTPError as exc:
            raise UnknownPublishOutcome(
                "DANIK media status lookup failed; publication will not be resubmitted"
            ) from exc
        if response.status_code != 200:
            raise UnknownPublishOutcome(
                "DANIK media status could not be verified; publication will not be resubmitted"
            )
        try:
            payload = response.json()
        except ValueError as exc:
            raise UnknownPublishOutcome(
                "DANIK returned an unreadable media status"
            ) from exc
        if not isinstance(payload, dict) or payload.get("ok") is not True:
            raise UnknownPublishOutcome("DANIK returned an invalid media status")
        return payload

    def _wait_for_media_receipt(self, request_id: str) -> PublishReceipt:
        deadline = time.monotonic() + self._wait_timeout
        while True:
            payload = self._get_media_status(request_id)
            receipt = self._media_receipt_or_terminal(payload, request_id)
            if receipt is not None:
                return receipt
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise UnknownPublishOutcome(
                    "DANIK media publication remains pending; request is quarantined "
                    "and will not be resubmitted"
                )
            time.sleep(min(self._poll_interval, remaining))

    def _publish_media(
        self, draft: dict[str, object], *, idempotency_key: str
    ) -> PublishReceipt:
        request_id = self._media_request_id(idempotency_key)
        caption = self._post_caption(draft)
        signed_url, media_kind = self._signed_media_url(draft)
        payload = {
            "contract_version": MEDIA_PUBLISH_CONTRACT_VERSION,
            "request_id": request_id,
            "text": caption,
        }
        payload["image_url" if media_kind == "image" else "video_url"] = signed_url
        try:
            response = self._client.post(
                f"{self._base_url}{MEDIA_PUBLISH_PATH}",
                headers=self._headers,
                json=payload,
            )
        except httpx.HTTPError:
            # The request may have reached DANIK. Reconcile by status only; never POST again.
            return self._wait_for_media_receipt(request_id)

        if response.status_code in {400, 401, 403, 409}:
            raise PermanentPublishError("DANIK rejected the media publication request")
        if response.status_code not in {200, 202}:
            return self._wait_for_media_receipt(request_id)
        try:
            response_payload = response.json()
        except ValueError:
            return self._wait_for_media_receipt(request_id)
        receipt = self._media_receipt_or_terminal(response_payload, request_id)
        if receipt is not None:
            return receipt
        return self._wait_for_media_receipt(request_id)

    def publish(
        self, draft: dict[str, object], *, idempotency_key: str
    ) -> PublishReceipt:
        if draft.get("platform") != "telegram":
            raise PermanentPublishError("DANIK adapter received a non-Telegram draft")
        if draft.get("media_asset_id") is not None or draft.get("media_asset") is not None:
            return self._publish_media(draft, idempotency_key=idempotency_key)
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
