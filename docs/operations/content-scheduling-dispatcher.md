# Scheduled content dispatch (v2)

The dispatcher is pull-driven. Construct `ContentScheduleDispatcher(database_path, adapters={...})` and pass it to `WorkerEngine(..., content_schedule_dispatcher=dispatcher)`. Each explicit `WorkerEngine.run_once()` call processes at most one normal task and at most one due content schedule. Application startup does not start a background publishing loop.

## Provider adapter contract

An adapter is registered by platform name (`telegram` or `instagram`) and implements `publish(draft, idempotency_key=...)`, returning `PublishReceipt(provider_post_id=...)` only after provider-confirmed success.

- Raise `TransientPublishError` only when the provider definitively rejected the request and confirms no post was created. The dispatcher retries at most three attempts. Its exponential backoff floor is 5 seconds after the first attempt and 10 seconds after the second (three total attempts); when the error carries a validated `retry_after_seconds`, the dispatcher waits at least that long (bounded to seven days).
- Raise `UnknownPublishOutcome` if the request may have reached the provider but confirmation was lost. The schedule is moved to `unknown_outcome` and is not automatically retried.
- Unexpected adapter errors are treated as ambiguous, not safe-to-retry.
- Without a registered adapter, the schedule is marked `failed` with `provider_not_configured`. No external publishing is attempted.

## Safety and recovery

The final provider-confirmation write is conditional on the schedule still being in `publishing`. If stale-worker recovery or another quarantine transition wins while a provider call is in flight, a late receipt cannot overwrite that state or emit a `content.schedule_published` success audit event; the dispatcher returns the durable state with `schedule_state_changed_before_confirmation_commit`.

Before calling an adapter, the dispatcher atomically claims one due schedule and rechecks that its owner-scoped draft remains approved and its version and content hash match the approved snapshot. A stale approval fails closed. A `publishing` record left behind for over five minutes is moved to `unknown_outcome` rather than replayed: a process may have stopped after the provider accepted the post.

The schedule's idempotency key is passed to the adapter, but it only prevents remote duplicates if the provider supports and honors that key. The dispatcher cannot promise exactly-once delivery for providers without idempotency support.

## Current integration boundary

The dispatcher is integrated into `WorkerEngine` through its optional content-schedule hook. When a worker is explicitly constructed, it loads only the provider adapters whose complete credentials are configured. It processes at most one due content schedule per explicit `run_once()` call; application startup does not start a background publishing loop. Without complete provider configuration, no adapter is registered and schedules fail closed with `provider_not_configured` when dispatched.

## Telegram publishing ownership — DANIK only

KHERADVAR must never call the Telegram Bot API directly, store a Telegram bot token, or register a direct Telegram publishing adapter. Telegram channel delivery is exclusively owned by DANIK.

KHERADVAR may research, draft, review, schedule, and prepare owner-approved content. The final Telegram handoff must use the authenticated DANIK publishing contract and preserve the original content identity. The server-to-server payload and status receipts use explicit `contract_version: 1`; incompatible versions fail closed. The JSON schema is maintained with the receiving DANIK contract. The receiving DANIK publisher is responsible for Telegram API interaction and the authoritative delivery receipt.

**Current implementation boundary:** a text-only DANIK queue adapter is available but disabled by default. It is registered only when `MRH_DANIK_PUBLISH_ENABLED`, the approved Worker base URL, and the dedicated shared secret are configured. Until then Telegram schedules fail closed with `provider_not_configured`. The adapter polls DANIK's status endpoint and returns success only for `sent` plus a Telegram message ID. It never retries a publication after an ambiguous outcome.

A Telegram publication is successful only when DANIK reports the terminal `sent` state and supplies the Telegram message ID. If delivery is ambiguous (including `delivery_unknown`), quarantine the result and reconcile it; never automatically replay the post.

## Instagram image adapter

An Instagram Graph API adapter is available and is constructed by the same explicit adapter factory when all of `MRH_INSTAGRAM_ACCESS_TOKEN`, `MRH_INSTAGRAM_USER_ID`, and `MRH_INSTAGRAM_GRAPH_API_VERSION` are configured. It supports approved JPEG/PNG image posts and Reels. The dispatcher creates a short-lived signed HTTPS media URL using `MRH_PUBLIC_MEDIA_BASE_URL` and `MRH_PUBLIC_MEDIA_SIGNING_KEY`; a local path or loopback URL is never passed to the Graph API. Reels additionally require a processed owner-owned MP4 asset with the `video_render_cut_v1` profile and a confirmed container `FINISHED` state before publication.

The public-media origin must route to the application's signed public-media endpoint and be reachable by Meta's servers. This opt-in path is not a guarantee of account eligibility or public-host reachability. Perform the controlled professional-account test in `instagram-publishing.md` before enabling real schedules. The two-step Graph API flow has no general exactly-once guarantee; ambiguous outcomes are quarantined and must be reconciled before retry. Instagram rate limits currently use the dispatcher's generic bounded backoff; provider-specific `Retry-After` parsing is not implemented for Instagram.


## Telegram media handoff boundary

Telegram drafts may retain owner-owned media references for a future DANIK handoff. KHERADVAR may validate media ownership, type, size, and processing state before preparing that handoff. It must not upload media to Telegram or call `sendPhoto`/`sendVideo` itself. The current DANIK handoff is text-only. Telegram media schedules remain unavailable and fail closed until a separate provider-neutral media contract is implemented and accepted.
