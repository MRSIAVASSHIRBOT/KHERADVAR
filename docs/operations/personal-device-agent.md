# MR_SIAVASH_EL_AGENT — Device Companion Operations

## Audit identity

- **Reviewed:** 2026-12-16
- **HUB main at review:** `ff8364e6f1a59c30ae3523553bd02ae1a7ae19ee` (includes PR #738 dependency update; post-merge workflows were still running at the time of this documentation refresh).
- **EL_AGENT main at review:** `e23e2b4ed815caa5268928787737dcb3477dcf2d`.
- **Evidence rule:** source and CI prove implementation and automated validation only. They do not prove a deployed Hub, live pairing, or physical-device acceptance.

## Product boundary

`MR_SIAVASH_EL_AGENT` is the independent device-side companion. `MR_SIAVASH_HUB_AI` remains authoritative for owner identity, pairing, grants, task policy, scheduling, leases, revocation, and audit. EL_AGENT owns device-local identity, credential storage, local scheduling, platform permissions, and local execution. HUB is an optional integration; Windows and Android local operation must remain useful without HUB or network access.

No shared database or direct cross-project SQLite/D1 access is allowed. All cross-product state exchange uses authenticated, versioned, least-privilege APIs.

## Current implementation and release state

| Component | Source state on reviewed main | Remaining acceptance |
|---|---|---|
| HUB pairing, scoped credentials, heartbeat, registry and revocation | Merged to HUB main | Deploy an isolated HUB Staging environment and verify the live lifecycle |
| HUB task claim/complete API | Merged to HUB main | Live claim, lease expiry, completion, cancellation, revocation and audit round-trip |
| HUB owner-scoped device registry and allow-listed app-launch tools | Merged to HUB main | Verify exact owner grants and paired-device scopes against Staging |
| Windows Hub pairing and heartbeat client | Merged to EL_AGENT main | Physical Windows 11 credential-vault and restart acceptance |
| Windows bounded Hub task consumer | EL_AGENT PR [#49](https://github.com/MRSIAVASSHIRBOT/MR_SIAVASH_EL_AGENT/pull/49), merged 2026-12-07 | Live Staging grant/revocation/expiry and physical Windows acceptance |
| Android pairing, refresh, heartbeat and foreground task consumer | EL_AGENT PR [#25](https://github.com/MRSIAVASSHIRBOT/MR_SIAVASH_EL_AGENT/pull/25), merged 2026-11-23 | Live Staging round-trip and physical Android acceptance |
| Windows runtime supervision and recovery | EL_AGENT PR #55, merged | Physical restart/offline and recovery acceptance |
| Signed Agent update lifecycle | Not implemented (D/L16) | Signed metadata/artifacts, verification, staged rollout, rollback and health checks |
| Cross-device coordination | Not implemented (D/L17) | Device selection, capability matching, shared task ownership and conflict handling |
| Shared Hub memory | Not implemented | A separately versioned Hub API and owner-approved data-sharing contract |
| Browser extension | Not implemented | Separate permission and threat-model review |

## Device identity and credentials

1. The owner authenticates to HUB and creates a short-lived pairing challenge for one device identity and platform.
2. The companion exchanges the single-use challenge and receives credentials scoped to that paired device.
3. HUB stores credential hashes. Windows uses Windows Credential Manager for Hub device credentials; Android uses Keystore-backed encrypted storage.
4. Pairing starts with the `device.heartbeat` scope only. Executable capabilities require a separate owner grant and a matching device scope.
5. The owner can inspect and revoke paired devices. Revocation invalidates credentials and fences outstanding claimed tasks.
6. Heartbeats contain bounded runtime metadata. They are liveness hints, not proof that an action ran or completed.

Windows rejects authenticated redirects. Android uses HTTPS-only requests and disables HTTP redirects. Local companion API credentials are distinct from Hub device credentials; neither may be exposed through the public website or a network tunnel.

## HUB task contract

HUB exposes owner-authenticated task submission, listing, inspection and queued-task cancellation, plus device-authenticated claim and completion endpoints:

- Owner: `POST /devices/{device_id}/tasks`, `GET /devices/{device_id}/tasks`, `GET /devices/{device_id}/tasks/{task_id}`, and `DELETE /devices/{device_id}/tasks/{task_id}`.
- Paired device: `POST /devices/tasks/claim` and `POST /devices/tasks/{task_id}/complete`.

Each task is bound to an owner, paired device, exact required scope, bounded action schema, idempotency key, schedule, expiry, timeout and audit record. A device receives one short-lived lease; HUB persists only its hash. Completion is recorded as `reported_succeeded` or `reported_failed` with `outcome_verified=false`: a device report is not independent proof. Expired claims and revoked-device claims become `unknown_outcome` and are never replayed automatically.

## Supported action boundary

- **Windows:** bounded `app.launch` for fixed application aliases and explicitly owner-confirmed local `screen.capture`. The Windows consumer validates device/task identity, exact action scope, lease, timeout and response size. Ambiguous outcomes are not replayed.
- **Android:** foreground-only `app.launch` for the supported ChatGPT/browser aliases, with a separate on-device approve/reject step. Android does not implement screenshot capture or background task dispatch.
- **HUB Agent tools:** owner-scoped device registry reads and allow-listed app-launch submission only. They require the relevant expiring owner grants and the target device's exact `app.launch` scope. Screenshot capture is not exposed as a model tool.
- **Not supported:** arbitrary shell commands, scripts, executable paths, caller-provided URLs, unrestricted file access, keystroke capture, hidden monitoring, and model-authored executable payloads.

A queued task, successful HTTP response, or device-reported outcome must never be described as independently verified completion. Late or ambiguous actions are not reported as success and are not retried.

## Security and reliability invariants

- Owner grants and device scopes are independent; neither implies the other.
- Fail closed on malformed identity, credential, scope, task, lease, timeout or response data.
- Recheck authorization at task creation and enforce lease/fencing state at completion.
- Do not persist bearer credentials or raw captured content in HUB task records.
- Queue size, action parameters, task lifetime, timeout and execution scope are bounded.
- Revocation cancels queued tasks and fences claimed tasks as unknown outcome.
- No automatic replay after lease expiry, process interruption or ambiguous external effect.
- Local Windows and Android operation must remain independent of HUB availability.
- Telegram and public Website clients must not receive HUB device credentials or call devices directly. Privileged device actions must pass through HUB owner identity, policy, grants and audit.

## Staging and deployment boundary

No live HUB Staging pairing or end-to-end device round-trip is claimed by this audit. GitHub source and CI do not establish that the owner's local HUB runtime or a deployed service is updated. No device credentials were paired, no task was sent to a physical device, and no screenshot or application launch was executed during this audit.

Staging must be isolated and owner-controlled, with least-privilege credentials and a separate rollback plan. Do not reuse Website Gateway Preview, unrelated Cloudflare resources, or production routes as a shortcut. No production Worker deployment, live pairing, device task or production mutation is implied by merged source or green CI.

## Acceptance sequence

1. Provision and verify an isolated HUB Staging environment under owner-controlled scope and credentials.
2. Run authenticated contract tests for pairing, exact scopes, task claim/complete, lease expiry, cancellation, revocation and audit.
3. Perform physical Windows 11 acceptance for clean installation, Credential Manager, heartbeat, scoped task polling, app launch, screenshot confirmation, restart/offline behavior and recovery.
4. Perform supported Android physical acceptance for pairing, foreground approval, app launch, permission denial, credential expiry/revocation and process-death recovery.
5. Verify that local Windows and Android workflows continue safely when HUB or network access is unavailable.
6. Keep signed updates (L16), cross-device coordination (L17), shared memory and browser-extension work as separate reviewed milestones.
7. Treat production deployment as a separate owner-approved release with fresh infrastructure inventory, secrets review, backup and rollback evidence.

No production deployment, live credential setup, actual device action, screenshot capture or external publishing is claimed by this document.
