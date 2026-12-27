# Local Content Draft Lifecycle

The content vertical stores private drafts and revisions. It can generate text drafts with an explicitly enabled local model, but it does not approve or publish them automatically.

## Endpoints

All routes require the authenticated owner.

- `POST /content/drafts` — create a draft for `instagram`, `telegram`, or `generic`, with a content type, title, body, and hashtags.
- `POST /content/drafts/generate` — generate one structured text draft from an owner brief using the configured local model only. It returns an unapproved draft and safe prompt/provider metadata; it never publishes. The response always marks fact-checking as required and sources as unverified, including when owner-provided source notes are present. Output length is bounded by `max_output_tokens` (256–4,096; default 2,048); the operator UI offers short, standard, and long-form presets. Larger outputs require more local inference time and memory.
- Long-form articles and news are currently stored under the existing `post_text` content type; specify the desired format and include source notes in the brief. A separate typed article/news schema is not yet implemented.
- `GET /content/drafts?limit=50&status=draft` — list owned drafts. Status can be `draft`, `approved`, or `archived`.
- `GET /content/drafts/{draft_id}` — read an owned draft.
- `PATCH /content/drafts/{draft_id}` — edit content. Each successful edit increments the revision and automatically resets approval to `draft`.
- `GET /content/drafts/{draft_id}/versions` — read owner-scoped revision history.
- `POST /content/drafts/{draft_id}/approve` — explicitly approve the current revision.
- `POST /content/drafts/{draft_id}/revoke-approval` — revoke a prior approval.
- `POST /content/drafts/{draft_id}/archive` and `POST /content/drafts/{draft_id}/restore` — archive or restore a draft.
- `DELETE /content/drafts/{draft_id}` — permanently delete the draft and its revisions.

## Deduplication and approval

- A SHA-256 content fingerprint is computed from platform, content type, normalized body, and normalized hashtags. The same owner cannot create or update a draft to duplicate an existing draft with the same fingerprint.
- A duplicate create/update returns HTTP 409. No content is overwritten silently.
- Approval is an explicit state transition tied to the authenticated owner. Any content edit revokes approval and creates a new revision.
- Audit records contain operation identifiers and reason codes, not draft text.
- `approved` means the owner approved a stored draft. It does not authorize or trigger external publishing.

## Current limits

Draft management is separate from publishing. Scheduled publishing uses an explicit pull-driven dispatcher, approval/version/hash revalidation, bounded retry for known transient failures, and an `unknown_outcome` state for ambiguous provider results. Telegram delivery is DANIK-only; the current KHERADVAR handoff is text-only and disabled by default pending its production gates. The local text-generation endpoint uses `provider_mode=local` with no stub or remote fallback, so it fails closed when Ollama/local inference is not explicitly configured. Draft storage does not guarantee erasure of old database backup copies.


## Media attachments

A Telegram draft may reference an owner-owned JPEG, PNG, or MP4 asset via `media_asset_id`. An Instagram image draft may reference an owner-owned JPEG or PNG asset. An Instagram draft with `content_type=reel` must reference a processed owner-owned MP4 render output; source uploads and unprocessed video assets are rejected for Reels. The asset ID is included in the content hash and each version snapshot. Attaching, replacing, or detaching media creates a new draft version and revokes approval. Deleting an asset that is referenced by a current or historical draft version is rejected; delete the draft/history first if the media should be removed permanently. Telegram drafts may retain media references, but the current DANIK handoff rejects media-bearing drafts; attachments are not evidence of Telegram media-publishing support.

Instagram schedules require the opt-in signed public-media route because Meta must fetch a public HTTPS image URL. That route is disabled until `MRH_PUBLIC_MEDIA_BASE_URL` and `MRH_PUBLIC_MEDIA_SIGNING_KEY` are configured. External reachability, edge rate limiting, Graph API credentials/scopes, and a controlled real-account acceptance test remain deployment requirements.
