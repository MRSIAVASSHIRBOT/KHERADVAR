# Four-Product Integration Audit — 2026-12-22

**Audit type:** Read-only source and contract review, followed by this evidence report.
**Products:** FARASOO, SIA, DANIK, MR_SIAVASH_HUB_AI.
**Hub repository:** `MRSIAVASSHIRBOT/KHERADVAR` (current repository path; product identity remains MR_SIAVASH_HUB_AI).
**Scope:** ownership, integration topology, contract lifecycle, consumer/provider implementation evidence, and known acceptance gaps.
**Not performed:** runtime deployment inspection, credential use, physical-device testing, live Telegram exchange, migrations, or automated test execution.

## 1. Exact source revisions inspected

| Product | Repository | `main` SHA |
|---|---|---|
| FARASOO | `MRSIAVASSHIRBOT/FARASOO` | `e7b391b0a7a1bc56c2e9411d1ec972869e3935d8` |
| SIA | `MRSIAVASSHIRBOT/SIA` | `c3af84cc800f2ad6dc7d8161987e22e543171d68` |
| DANIK | `MRSIAVASSHIRBOT/DANIK` | `e769f5069a459e08ee151b23ab0191b86852aab3` |
| HUB | `MRSIAVASSHIRBOT/KHERADVAR` | `40f6371ef430447f0d94fc4c77423a77cc370367` |

These are the branch heads observed during this audit. They are not deployment attestations.

## 2. Canonical ownership model

| Product | Authoritative ownership | Explicit non-ownership |
|---|---|---|
| HUB | Owner identity and private state, canonical memory, tasks/jobs, policy, approvals, audit, integration grants and central orchestration | Telegram transport, public website sessions, device-local OS execution |
| DANIK | Telegram update intake, Telegram actor/chat identity, commands, conversation/delivery state and Telegram-facing workflows | HUB database, HUB policy authority, direct device execution |
| SIA | Device identity, local task state, OS capability enforcement, local execution and owner confirmation | Central private memory, global policy, Telegram transport |
| FARASOO | Public website, learning/editorial content, browser-local workspace and public support surface | HUB private credentials/memory, device control, shared identity or private owner relay |

**Required invariant:** no product reads another product's database directly. Cross-product access must use a versioned, authenticated, least-privilege API or a documented public-only interface.

## 3. Observed integration topology

### 3.1 HUB ↔ DANIK

**Source evidence**
- HUB exposes the dedicated `/integrations/telegram` API and paired-client authentication in `backend/mrhub/api/routes/telegram_integration.py` and `backend/mrhub/api/telegram_auth.py`.
- The canonical contract manifest is `contracts/hybrid/v1/manifest.json`, version `1.3.0`.
- DANIK has a dedicated client in `src/el_ai/integrations/hub.py` and consumer-boundary documentation in `docs/architecture/hybrid-contract-v1-consumer.md`.
- The client has an explicit scope allowlist, bounded request/response handling, sanitized errors, and route-template logging.
- Pairing defaults to `status:read`; private operations require explicit grants. The Hub remains authoritative for ownership and scope enforcement.

**Lifecycle inconsistency — HIGH**
- The canonical JSON manifest currently declares `"status": "proposed"`.
- The companion Hub document `docs/integrations/hybrid-integration-contract-v1.md` calls the same v1 contract an **Approved baseline**.
- DANIK consumer documentation treats the manifest as canonical and operationally consumable.

These three statements are not a coherent governance state. Do not silently change the manifest to approved or treat it as approved until the owner confirms the intended lifecycle and the exact current contract regression checks pass.

**Acceptance still required**
- Verify exact method/path/scope/request/response parity between manifest, HUB FastAPI/OpenAPI and DANIK client.
- Exercise a test-bot pairing, refresh, revocation, scope replacement, one representative read, one idempotent task request, and failure/recovery cases.
- Verify the deployed Worker/webhook configuration separately from source.

### 3.2 HUB ↔ SIA

**Windows source evidence**
- `src/el_agent/hub.py` implements owner-initiated pairing, refresh and heartbeat.
- Initial advertised/granted capability is heartbeat-only.
- The client rejects non-HTTPS remote Hub URLs, refuses redirects, bounds response size and validates credential fields/scopes.
- Windows credentials are stored through the Windows Credential Manager adapter; the non-Windows development adapter has a separate file-backed path.
- `src/el_agent/remote_tasks.py` implements a pull-driven consumer with a narrow action allowlist: `app.launch` and `screen.capture`.
- Screenshot capture requires an explicit task-level owner confirmation. The consumer validates device identity, lease, expiry, timeout and exact action scope. Ambiguous late outcomes are not blindly replayed.

**Android source/documentation evidence**
- Android has a separate constrained consumer with foreground/manual task review and owner confirmation.
- The documented supported remote action set is narrower than Windows; it must not be represented as feature parity.
- Physical Android acceptance and live staging pairing remain separate gates.

**Contract boundary**
- This device protocol is distinct from the Telegram client contract in `contracts/hybrid/v1/manifest.json`. Device credentials and `X-Device-ID` must not be conflated with Telegram paired credentials and `X-Telegram-User-Id`.
- DANIK must not become a direct SIA control client. The authorized path remains DANIK → HUB policy/task API → paired SIA device consumer.

**Acceptance still required**
- Live HUB staging pairing and heartbeat.
- Explicit grant, revoke, expiry and refresh tests for each device capability.
- Windows physical-device acceptance and Android foreground acceptance.
- Lease expiry, duplicate delivery, worker restart and unknown-outcome reconciliation.

### 3.3 FARASOO ↔ public website surface

**Source evidence**
- FARASOO hosts the imported public MR_SIAVASH_AI sub-application under `public/mr-siavash-ai/`.
- `app/lib/subapp-integration.test.ts` checks the hosted pages, canonical URLs, scoped service worker, return links, private-page noindex markers and unified sitemap.
- The imported application is a hosted sub-application, not proof of a private HUB integration.

**Security boundary**
- The HUB integration documentation identifies the website Gateway as public-only: it must not call private HUB routes or receive HUB credentials.
- No production private website-to-HUB relay is established by the reviewed source. The proposed relay documentation is not an implemented authorization path.
- Browser-local Workspace state remains separate from HUB memory and SIA local task state.

**Acceptance still required**
- Test the hosted sub-application at its actual origin and confirm all required assets and service-worker paths.
- Verify public Gateway responses contain only public-safe data.
- Keep any future private relay blocked until a separate owner-approved design, consent/privacy review, server-side credential boundary and end-to-end tests exist.

### 3.4 DANIK Telegram Business boundary

The canonical DANIK Business event manifest at `contracts/telegram-business/v1/manifest.json` currently declares:
- parser and local connection registry implemented;
- business event processor tested and wired to local polling;
- reply execution **not implemented**;
- Telegram Business subscription disabled in allowed updates;
- edge webhook delivery not implemented;
- production activation not authorized.

This is a material boundary. Business event parsing, connection-rights validation and reply authorization must not be described as a live automatic reply service. The README and operator-facing status must preserve this distinction until the execution and live acceptance path exists.

## 4. Contract and trust-boundary findings

| ID | Severity | Finding | Required resolution |
|---|---|---|---|
| INT-01 | High | HUB v1.3.0 manifest says `proposed`, while its contract guide says approved baseline. | Owner decides lifecycle state; update canonical manifest and companion docs together after contract checks. |
| INT-02 | High | The HUB↔SIA device protocol and HUB↔DANIK Telegram protocol are distinct but are easy to conflate in high-level diagrams. | Maintain separate credential, identity, scope and endpoint namespaces in all diagrams and tests. |
| INT-03 | High | DANIK Business contract explicitly says reply execution and edge webhook delivery are not implemented, with production activation unauthorized. | Keep automatic replies disabled; update any broad product wording that could imply live reply execution. |
| INT-04 | Medium | The existing HUB integration matrix `FOUR_PRODUCT_INTEGRATION_MATRIX_G4.md` is a dated 2026-11-29 snapshot using former product names and an older source baseline. | Retain it as historical evidence; publish a current matrix rather than rewriting historical audit claims. |
| INT-05 | Medium | FARASOO hosts the former public application, but hosting/sub-app tests do not establish private HUB connectivity. | Keep public Gateway isolated; do not add private credentials or private data to browser paths. |
| INT-06 | Medium | Source presence and passing unit tests do not prove deployment, paired-account operation, physical-device behavior or production acceptance. | Use dated release evidence and explicit end-to-end acceptance records for every live integration. |

## 5. Target interaction map

```mermaid
flowchart TD
    F[FARASOO<br/>Public Web + Learning] -->|Public-safe content only| U[Public Gateway]
    D[DANIK<br/>Telegram Transport] -->|Paired, scoped API| H[HUB<br/>Private Control Plane]
    H -->|Owner-authorized device tasks| S[SIA<br/>Local Device Runtime]
    S -->|Heartbeat + bounded outcomes| H
    H -->|Task state + policy + audit| D
    U -.->|No private HUB credentials or routes| H
```

The dotted relationship is intentionally prohibited for the current public Gateway. It is not an implemented integration.

## 6. Recommended remediation order

1. **Resolve INT-01:** decide whether Hybrid Contract v1.3.0 is proposed or approved. The canonical manifest is authoritative; update status and companion documentation atomically.
2. **Add contract parity automation:** compare manifest endpoints/scopes with HUB OpenAPI and DANIK's declared client route/scope surface. Fail CI on drift.
3. **Keep device contract separate:** add or maintain a versioned HUB↔SIA device-contract artifact and test its request/response shapes, credential identity, action allowlist, leases and outcome states.
4. **Clarify DANIK Business status:** keep reply execution and webhook delivery marked not implemented until the code path and acceptance evidence exist.
5. **Refresh the integration matrix:** create a current four-product matrix referencing these exact source SHAs, while retaining the older G4 document as historical.
6. **Run staged acceptance:** test in non-production with test identities and explicit scopes before any production activation.

## 7. Verification limits

This audit inspected repository source and documentation at the SHAs listed above. It did not execute CI, invoke production APIs, inspect live Cloudflare/Telegram account settings, use credentials, run a physical Windows/Android device, or change deployment state. Therefore the report classifies source implementation separately from live acceptance and deployment.

## 8. Decision log

No contract status, permissions, credentials, deployment configuration, database schema or runtime code was changed as part of this audit. The only change associated with this audit is this report.
