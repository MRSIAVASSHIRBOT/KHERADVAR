# KHERADVAR — Content and social-growth workflow

**Status:** Core drafting, approval, scheduling and media-processing foundations exist. The text-only DANIK publishing adapter is implemented in PR #746 but remains disabled until its dedicated secret and production acceptance gates are complete. External Instagram publishing and all live account metrics remain unverified unless separately evidenced.

## Product responsibilities

- **KHERADVAR:** research, content planning, article/caption/script drafting, owner-scoped media assets, approvals, campaign scheduling, analytics aggregation and orchestration.
- **DANIK:** the only Telegram transport and publisher. KHERADVAR must never call Telegram Bot API directly or store a Telegram bot token.
- **FARASOO:** public website and canonical destination for long-form articles and learning resources.
- **SIA:** local/device execution. It is not a substitute for KHERADVAR's content workflow or DANIK's Telegram transport.

## Supported workflow

The authenticated content editor now supports local-model text-draft generation for posts, captions, scripts, video briefs and long-form post text. Output length is bounded (up to 4,096 tokens), generated drafts remain private/unapproved, and sources are always marked unverified pending human fact-checking. This is text generation only; it does not create images or source video.

1. Research a topic and record its sources, date, factual claims and confidence.
2. Draft the long-form article or learning resource for FARASOO.
3. Prepare companion social copy: caption, headline, call to action, hashtags and a short-form video script/storyboard.
4. Prepare visual assets from owner-provided media or an explicitly configured provider. A prompt, storyboard or render job is not proof that an AI image/video provider is connected.
5. Store media as owner-scoped assets. Validate media type, size, processing state and content hash before use.
6. Create platform drafts and require explicit owner approval. Any edit to an approved draft invalidates its previous approval.
7. Schedule and dispatch only through configured provider adapters. Preserve provider IDs and the original draft/schedule identity.
8. Reconcile ambiguous outcomes manually. Never replay a post when delivery may already have occurred.
9. Measure only metrics actually returned by connected providers; label unavailable metrics as unavailable.

## Telegram — DANIK only

- Telegram delivery is exclusively owned by DANIK.
- KHERADVAR's text-only queue adapter submits an authenticated `contract_version: 1` request to DANIK and validates the versioned read-only status receipt.
- The adapter is disabled by default and requires `MRH_DANIK_PUBLISH_ENABLED`, the approved Worker URL and a dedicated shared secret. DANIK must separately receive the matching `KHERADVAR_PUBLISH_SECRET`.
- KHERADVAR reports success only when DANIK returns terminal `sent` plus a valid Telegram message ID.
- A pending, expired, failed, unavailable or ambiguous status is not reported as success. An ambiguous request is quarantined; the adapter never automatically resubmits it.
- The current handoff accepts text only (maximum 3,800 characters). Image/video handoff is intentionally unavailable until a separate, reviewed media contract exists.
- No production Worker deployment, secret provisioning, D1 mutation or live Telegram send is part of PR #746.

## Instagram

- An opt-in Instagram Graph API adapter exists for approved image and Reel drafts.
- It requires a professional account, explicit Graph API version and credentials, plus a publicly reachable signed HTTPS media origin.
- Reels are published only after the media container reaches the confirmed `FINISHED` state.
- Repository tests and FFmpeg integration tests do not prove that an external Meta account, scopes, credentials or public media origin are configured.
- Complete one controlled real-account acceptance test before enabling live schedules. Ambiguous outcomes must be reconciled before any retry.

## Image and video production boundary

- Content planning, article writing, captions, prompts, storyboards, media validation and timeline/render-job management are distinct from generative model inference.
- The video-generation provider registry is empty by default and has no configured provider in the current repository baseline. Prompt-to-video generation must not be described as operational until a provider is configured and tested.
- The local FFmpeg renderer can process existing source footage and produce a rendered output. It does not create new source footage or replace a generative video model.
- Image generation likewise requires a separately configured provider. Drafting an image prompt or creating a media record is not image generation.
- Use provider adapters rather than training a large image/video model inside KHERADVAR. Provider choice, cost limits, content rights and availability must be explicit.

## Automation and compliance boundaries

- No PostZen integration or third-party comment-triggered DM workflow is part of the active publishing path.
- Resource-reply settings and previews are configuration-only; they do not send comments or private messages.
- Do not scrape private account data, automate follow/unfollow, gate a resource behind following/sharing, send unsolicited bulk DMs, or fabricate engagement metrics.
- Use official platform APIs, respect permissions and rate limits, and require explicit approval for new external integrations.

## Analytics and acceptance criteria

- Store real provider post IDs, campaign IDs, timestamps and delivery states.
- Track reach, views, engagement, link clicks and Telegram member changes only where the provider exposes those metrics.
- Separate repository CI evidence from real-account acceptance evidence.
- A successful Telegram publication requires DANIK's `sent` state and message ID.
- A successful Instagram publication requires the Graph API's confirmed post ID.
- Never claim a video/image was generated merely because a job was queued or a prompt was produced.
- Never claim production readiness while required secrets, provider scopes, public media hosting or live acceptance remain unverified.
