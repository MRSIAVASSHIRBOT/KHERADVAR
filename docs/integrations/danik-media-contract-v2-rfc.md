# DANIK Media Publishing Contract v2 — Design RFC

**Status:** Implementation is in Draft PRs #354 (DANIK) and #753 (KHERADVAR); not merged or deployed  
**Scope:** KHERADVAR → DANIK → Telegram image/video delivery  
**Compatibility:** Contract v1 remains text-only and unchanged  
**Production state:** No secrets, Worker variables, queue rows, or live publishing settings are changed by this RFC.

## 1. Context and verified constraints

The current KHERADVAR adapter submits text only to `POST /external/kheradvar/publish-queue` with `contract_version: 1`. Its status polling requires a matching request UUID and a terminal `sent` receipt containing a Telegram message ID. Ambiguous outcomes are not replayed.

DANIK's queue schema already carries `image_url` and `video_url`, and its processor already supports one media URL plus a caption. Existing DANIK media download limits are 10,000,000 bytes for images and 20,000,000 bytes for videos. It rejects redirects, bounds streamed downloads, validates file signatures, and only reports success after Telegram returns a valid message ID.

KHERADVAR already exposes signed public media URLs at `/public/media/{asset_id}`. The URL is HTTPS, bound to a UUID asset ID, signed with HMAC-SHA256, and expires within 900 seconds. The route currently serves only JPEG, PNG, and MP4, checks the signature and expiry, verifies stored file size and file signature, and never accepts a local filesystem path.

The gap is explicit: DANIK's current external KHERADVAR handler accepts only v1 keys (`contract_version`, `request_id`, `text`) and its URL validator currently permits ZSky hosts, not KHERADVAR's media host. KHERADVAR's adapter intentionally rejects media fields today.

## 2. Design principles

1. Preserve v1 behavior and payload validation without widening its accepted key set.
2. Keep DANIK as the only Telegram publisher. KHERADVAR must never call Telegram Bot API.
3. Never transmit local filesystem paths, storage keys, cookies, signing keys, or Telegram credentials.
4. Use only a signed, short-lived KHERADVAR public media URL.
5. Fail closed on host, path, query, signature/expiry, redirect, MIME, byte-size, or file-signature violations.
6. Maintain idempotency and never automatically replay an ambiguous publication.
7. A successful receipt requires `status: "sent"` and a positive Telegram `message_id`.
8. Keep media publication disabled until both repositories are deployed and configuration is verified.

## 3. Proposed v2 endpoint and payload

Add a separate endpoint so v1 remains stable:

- `POST /external/kheradvar/media-publish-queue`
- `GET /external/kheradvar/media-publish-queue/{request_id}`

Request example (image):

```json
{
  "contract_version": 2,
  "request_id": "UUID",
  "text": "Caption text",
  "image_url": "https://<configured-public-media-host>/public/media/<asset-uuid>?expires=<unix>&signature=<64-hex>"
}
```

For video, use `video_url` instead of `image_url`. Exactly one media URL is required. Reject unknown keys, both media URLs, missing media, invalid UUIDs, empty captions, NUL characters, and captions beyond DANIK's existing media-caption limit.

The v2 request UUID must use a distinct deterministic namespace, e.g. UUIDv5 over `kheradvar-danik-media-publish:v2:{idempotency_key}`, so a v1 text request and v2 media request cannot collide for the same upstream idempotency key.

## 4. Media URL validation and retrieval

DANIK must validate the URL before queue insertion and again immediately before download:

- HTTPS only; no username/password, fragment, non-default port, or URL over 2048 characters.
- Exact hostname match against a dedicated configured KHERADVAR public-media hostname. Do not accept suffix matches, arbitrary subdomains, IP literals, or user-supplied hosts.
- Exact path shape `/public/media/{canonical-uuid}`; reject encoded separators, extra path segments, dot segments, and alternate routes.
- Require exactly the expected `expires` and `signature` query parameters; expiry must be an integer within the allowed short lifetime and signature exactly 64 lowercase hex characters.
- Enforce `expires > now` and `expires <= now + 900` at download time, not merely a generic “short lifetime”; reject duplicate query keys and non-canonical UUID encodings.
- Do not attempt to validate the HMAC using a copied signing key. The KHERADVAR origin is the signature authority and validates the signature when DANIK fetches the URL.
- Fetch with `redirect: "manual"`; reject every 3xx response. Never follow a redirect to another host.
- Bound both declared Content-Length and streamed bytes. Enforce the stricter of the source-side configured maximum and DANIK's existing 10 MB image / 20 MB video limits.
- Require exact allowed content types and inspect file signatures: JPEG/PNG for image; MP4 `ftyp` for video. Reject MIME/signature mismatches and payloads too short to contain the required file header.
- Apply request timeout and cancel the stream immediately when the byte cap is exceeded.

The origin's URL expiry must be checked again when DANIK downloads. The KHERADVAR dispatcher should mint the URL immediately before enqueueing, not when a draft is first created or scheduled.

The current KHERADVAR signed-media route supports JPEG, PNG, and MP4: its route validates MP4 `ftyp` signatures and applies the processed-video size ceiling. DANIK's existing video queue is capped at 20,000,000 bytes and its image queue at 10,000,000 bytes. Keep these limits independent and enforce the lower applicable source/receiver ceiling. The route's older operator documentation describes only JPEG/PNG and should be corrected alongside implementation so documentation does not contradict the deployed code.

## 5. Queue persistence and receipt correlation

The repository migrations currently define `video_url` (0017) and `image_url` (0018), but do **not** define a persisted `contract_version` or immutable payload fingerprint. The deployment script verifies the media columns, not a contract-version column. Therefore implementation must add a new additive migration (0019) before any v2 handler can enqueue:

- `contract_version INTEGER NOT NULL DEFAULT 1 CHECK (contract_version IN (1, 2))`; existing rows remain v1.
- `payload_hash TEXT`; legacy and v1 rows may remain NULL so the v1 contract and existing idempotency behavior remain unchanged. Every v2 request must persist a SHA-256 fingerprint of its canonical immutable request fields. v2 requests must never enqueue without it.

The fingerprint is essential for v2: terminal processing clears caption and media URLs, so the queue cannot compare the original payload after delivery unless a non-reversible digest remains. Calculate it over a canonical representation of version, mode, caption, media kind, and exact signed URL. On every v2 duplicate request ID (including terminal rows), compare the stored fingerprint; return the existing state only for an exact match, otherwise return conflict. Keep the fingerprint after terminal cleanup; never log the URL or digest. Do not infer the contract version from whether a media URL is null.

The current queue processor branches on the presence of `video_url`/`image_url`, and its media URL validators allow ZSky hosts only. Implementation must branch first on the persisted integer `contract_version`: v1 retains the existing ZSky validation and behavior; v2 uses the dedicated exact KHERADVAR-host validator and its own strict payload rules. A v2 row with missing, invalid, or conflicting media metadata must fail closed rather than fall through to v1 processing.

For v2 duplicate request IDs, compare the persisted fingerprint of contract version, mode, caption, media kind, and exact signed URL—even after terminal payload cleanup. If any immutable field differs, return conflict. A matching request returns the existing queue state and must not create another send. Preserve v1's current idempotency behavior.

Status responses must echo the persisted contract version and exact request ID. The KHERADVAR adapter must quarantine mismatched versions, mismatched IDs, malformed receipts, unknown statuses, and status lookup failures.

The existing terminal semantics remain:

- `sent`: valid only with a positive Telegram message ID.
- `failed` / `expired`: definitive terminal failure.
- `delivery_unknown`: quarantine; no resend.
- `pending` / `processing`: poll status only.

Media URLs and captions must be cleared from the queue row after terminal processing, following the current queue's payload-clearing behavior. Do not log signed URLs or query strings.

## 6. KHERADVAR adapter and dispatcher changes

Introduce a separate media adapter or a carefully isolated extension of the existing adapter. Keep the v1 text serializer unchanged.

The current dispatcher resolves an approved asset and adds a `media_asset` object containing a local filesystem `path` for non-Instagram platforms; it also retains `media_asset_id` in the draft. For Telegram, the dispatcher must provide a path-free descriptor containing only the approved asset UUID, media type, filename, and file size. The adapter signs that UUID immediately before enqueueing and constructs a new allowlisted payload from safe fields only. It must not pass the existing local `path`, storage key, or any caller-provided URL to the HTTP client. Local paths may remain in provider-specific descriptors only where a provider genuinely needs them.

The media adapter should:
- Accept only `platform == "telegram"`.
- Accept one approved media asset reference, not an arbitrary URL supplied by a draft.
- Resolve the asset through KHERADVAR's media repository and create a fresh signed URL using the existing signer.
- Confirm the asset's media type is one of JPEG, PNG, or MP4.
- Build a caption using the existing title/body/hashtag rules and the existing media-caption limit.
- Never serialize `path`, `storage_key`, local URLs, or arbitrary `media_url` values.
- Use the distinct v2 request UUID and poll only the v2 status endpoint.
- Return a normal `PublishReceipt` only after a correlated `sent` receipt.

If media metadata is missing, invalid, expired, or inaccessible, fail before network submission. If the POST outcome is ambiguous, perform status lookup only; do not POST again.

## 7. Security and test matrix

### DANIK Worker tests
- v1 remains text-only; v1 rejects media keys and remains byte-for-byte compatible.
- v2 accepts exactly one image or video URL and rejects both/neither.
- Exact hostname and exact path required; reject suffix tricks, ports, credentials, fragments, IP literals, encoded path tricks, and unknown query keys.
- Reject expired/future-out-of-policy URLs, malformed UUIDs, malformed signatures, and oversized URLs.
- Reject redirects, non-200 responses, unsupported MIME types, MIME/signature mismatches, too-short header payloads, and oversized declared or streamed bodies.
- Verify 10 MB image and 20 MB video limits.
- Verify idempotent duplicate request behavior and conflict on payload mismatch.
- Verify only one queue claim can process an item.
- Verify Telegram failure/ambiguous delivery never causes an automatic second send.
- Verify receipt includes version 2, matching request UUID, `sent`, and positive Telegram message ID.
- Verify signed URL and caption are cleared on terminal queue completion and are not written to logs.

### KHERADVAR tests
- Asset resolution accepts only an existing approved asset and never trusts a caller-supplied path or URL.
- Signer output has exact approved host/path, UUID, expiry <= 900 seconds, and valid HMAC format.
- URL is minted at dispatch time.
- v1 text behavior and tests remain unchanged.
- v2 request ID namespace is distinct and stable.
- Polling validates exact integer version 2 and matching UUID.
- Ambiguous POST/status outcomes never resubmit.
- Local paths, storage keys, unsupported media types, and non-Telegram drafts are rejected before network access.

### Integration tests
Use mocked KHERADVAR origin, DANIK queue, media download, and Telegram API. No real Telegram send or production secret is needed for CI. A separately authorized controlled production test is required only after deployment and configuration checks.

## 8. Rollout sequence

1. Merge this RFC only after review.
2. Implement and test DANIK v2 endpoint, queue version persistence, URL allowlist, downloader, and receipt behavior on a feature branch.
3. Implement and test KHERADVAR v2 adapter and dispatcher on a separate feature branch.
4. Run both repositories' full CI and cross-repository contract tests.
5. Deploy DANIK Worker with v2 disabled unless all required non-secret configuration is present; do not alter production secrets in code review.
6. Configure the dedicated KHERADVAR media host in DANIK through an approved production configuration change.
7. Configure the existing signing key and public base URL in KHERADVAR through the authorized secret/configuration workflow.
8. Verify configuration presence without revealing secret values.
9. Enable media publishing only after explicit production activation approval.
10. Run one controlled test with a non-sensitive test asset and confirm the actual Telegram receipt; no automatic retries if the outcome is uncertain.

## 9. Explicit non-goals

- No Telegram publishing from KHERADVAR.
- No arbitrary third-party media hosts.
- No public unauthenticated queue submission.
- No direct local file transfer to DANIK.
- No URL redirects.
- No secret sharing or copying the KHERADVAR HMAC key into DANIK.
- No automatic retries after ambiguous outcomes.
- No production configuration, secrets, database, or live-send changes as part of this RFC.
