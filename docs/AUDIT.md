# PeaLMS Review and Audit — v0.5.0 baseline, v0.6.0 remediation

Date: 2026-12-12. Scope: full backend (`lms/*.py`), frontend
(`lms/static/`), migrations, tests and docs. Method: code inspection of every
module, runtime confirmation of suspected bugs against a seeded database, and
the full automated suite (138 tests green at baseline). Findings below were
each verified in code; speculative items are marked as residual risk, not
confirmed defects.

## Verdict

No critical flaw in the default/shipped configuration. The authorization model
(server-side permissions on every route, HMAC sessions with revocation, strict
CSP, parameterized SQL) is sound. The serious problems found were correctness
and durability bugs in newer layers — policy matching, the job ledger,
delivery claiming — plus several places where documentation claimed more than
the code did. All confirmed high/medium items are fixed in v0.6.0 (schema v7,
173 tests). Remaining items are explicit production prerequisites, listed at
the end rather than discovered later.

## Confirmed findings and remediation

### High

| # | Finding | Evidence | v0.6.0 fix |
|---|---|---|---|
| H1 | Crashed workers stranded jobs in `running` forever; stale-lease code was dead (claim only selected `queued`), and `complete`/`fail` had no lease fencing | `jobs.py` claim/complete/fail | Stale-lease reclaim in `claim()` (requeue or terminal-fail), `reclaim_stale()`, optional `worker_id` fencing on complete/fail, status-guarded updates |
| H2 | Cohort **negative** policy operators (`not_equals`, `not_contains`, `not_in`) matched *every* employee: `operator[3:]` produced `_equals`, which matched nothing, so `all(not False)` was always true. Directly falsified the v0.4.0 changelog claim | `services.py:326-328` | `operator[4:]` + regression tests for all three negative operators (member and non-member) |
| H3 | Demo session minting trusted the TCP peer as "loopback" and an absent remote (`""`/`"-"`) passed as loopback. Behind a same-host reverse proxy every client appears loopback, so `LMS_DEMO_MODE=true` + proxy = impersonation of any role | `api.py create_session`, `server.py` peer address | Fail-closed remote check, demo actor must be a known employee (or `demo-admin`), startup warning, documented prohibition on demo mode behind any proxy |

### Medium

| # | Finding | Evidence | v0.6.0 fix |
|---|---|---|---|
| M1 | Proxy replay nonces were process-local memory; restart or a second replica reset replay protection | `identity.py` nonce dict | Persisted `proxy_nonces` table (DB-backed consume across processes/restarts, in-memory fallback only pre-migration) |
| M2 | Notification delivery had no atomic claim: concurrent deliverers duplicated sends and overwrote attempt counts; permanent SMTP failures burned the retry budget | `notifications.py deliver()` | `queued → sending` atomic claim under `BEGIN IMMEDIATE`, stale-claim reclaim, permanent failures dead-letter immediately |
| M3 | Media uploads were spooled to disk (up to 200 MB) *before* the `manage_content` check; no socket timeout | `server.py` dispatch | Authorization before spooling, `Connection: close` on early rejections, 60 s socket timeout |
| M4 | HMAC secrets accepted at any length; a captured token is an offline brute-force oracle for a short secret | `config.py` | Minimum 32 characters for `LMS_SESSION_SECRET` and `LMS_PROXY_SECRET` when set |
| M5 | `apply_policies` could never start a recertification cycle (hardcoded `cycle=1`, any-cycle existence check) | `services.py apply_policies` | Next-cycle creation with progress reset, audit records the real cycle |
| M6 | Draft/archived/inactive courses assignable via manual, policy and path assignment (only self-enrol checked status) | `services.assign_course` | Single guard in `assign_course` + policy loop skip; publish transitions only |
| M7 | Any learner could record lesson progress / submit quizzes for any course, including drafts, with no enrolment — polluting gradebook evidence | `content.record_lesson_progress/submit_quiz` | Enrolment + publication guard (privileged recorders bypass; completed-course retakes only as retrieval reviews) |
| M8 | HRIS apply stripped *all* non-learner roles including privileged seed/manual grants (`learning_admin` on seeded instructor) | `hris.py apply` | HRIS revokes/re-derives derived roles (manager/instructor, incl. seed ones); non-HRIS privileged grants preserved |
| M9 | Audit log was not tamper-evident despite "hash-chained-style" claims — a random correlation UUID only | `audit.py`, `migrations.py` | Real SHA-256 hash chain (`prev_hash`/`entry_hash`), migration backfill, `verify_chain`, `/audit/verify` + `/audit/export` |
| M10 | External video URLs were accepted at authoring, then silently broken by CSP `media-src 'self'` — docs claimed rejection | `content._prepare_lesson` | Rejected at authoring with a clear error; docs now match |
| M11 | Gradebook/`_maybe_complete` used all-time quiz attempts across assignment cycles | `engagement.get_course_grade`, `content._maybe_complete` | Cycle-scoped evidence (attempts on/after the cycle's assignment date) |

### Low (fixed in passing)

- `extend_due_date` accepted `9999-01-01` — now bounded like other due-date paths.
- `fail()`/`retry()` read-then-write TOCTOU — status-guarded UPDATEs.
- `prerequisite_codes` stored but never validated/enforced — validated on
  create/update, enforced at self-enrolment (admin/policy assignment remains an
  explicit override, documented).
- `create_path` did not de-duplicate courses (bare 409) — aligned with update.
- Discussion access included exempted assignments — exempted no longer grants access.
- CSV formula neutralisation missed leading-whitespace formulae — judged on
  first significant character.
- `thumbnail_url`/`content_url` unvalidated on course *create* — validated like update.
- `update_course` status was case-sensitive while create lower-cased — normalised.
- Unscored completion (`score=None`) on a course with a passing score was a
  silent override — now flagged `score_override` in the audit event (text-only
  courses legitimately complete unscored; privileged legacy credit stays possible).
- Certificate verification codes were written to access logs — redacted.
- `X-Forwarded-Proto` trusted from any client for HSTS — honoured only from
  configured trusted proxies. `Server` header leaked the Python version — suppressed.
- CSP `frame-src` allowed `youtube.com` though the UI only embeds
  `youtube-nocookie.com` — narrowed.
- Frontend (v0.6.0 pass): demo controls shown in `hybrid` mode when
  `demo_mode=false` (now keyed off `demo_mode`); view changes did not move
  focus (now focuses main); focus outline and muted/quiz-tag text failed WCAG
  contrast (darkened; dual-tone focus ring); malformed `%` escapes in the URL
  hash threw `URIError` (caught); verification result had no live region;
  bell accessible name mismatched visible text; error toasts announced twice;
  scrollable tables not keyboard-focusable; no `prefers-reduced-motion`;
  decorative badge glyphs not `aria-hidden`.

## Checked and OK

- Session tokens: fixed HMAC-SHA256, signature-before-parse, expiry/issuer/
  role allow-list, DB epoch + revocation. No alg confusion.
- Proxy identity core (signature, freshness/skew/lifetime, trusted networks,
  server-side group→role, unknown subjects rejected, fails closed in `proxy`).
- Authorization coverage: every route except health/meta/session-mint/
  certificate-verify requires a permission; manager scoping is subtree-checked
  in services, not just role names.
- SQL: fully parameterized; interpolated fragments are fixed literals with
  bound values. Path traversal contained by resolve-and-check on static/media.
- Uploads: MIME allow-list + magic-byte verification, staged `.part` writes,
  atomic replace, size enforced at transport and in the store.
- Frontend XSS discipline: consistent `esc()` on user data, `textContent` for
  toasts/headings, delegated listeners, no inline handlers/styles/`eval`.
  (Latent fragility, not exploitable today: the `table()` helper inserts raw
  cells by design and several numeric IDs interpolate unescaped — both are
  currently fed only escaped strings / DB integers. Noted for future editors.)
- CSP/headers, media range handling (416), HRIS fail-closed pipeline,
  notification inbox as source of truth, transactional audit+notification writes.

## Documentation drift found and corrected

- README API list had non-existent routes (`POST /modules`, `POST /lessons`)
  and omitted ~40 real ones — corrected/extended in v0.6.0.
- CHANGELOG's cohort-negative-operator claim was false (H2) — corrected.
- README/SECURITY/ARCHITECTURE claimed external video URLs are rejected —
  now true (M10). README "hash-chained-style" audit claim — now literally true (M9).
- ROADMAP listed tenant isolation as a present differentiator — reworded to planned.
- SECURITY "moderators alone may delete threads" — actual rule is author or
  `manage_content` staff; reworded. "Due dates are bounded" — now true (M3-low).
- ARCHITECTURE "sweeps enqueue a job instead of running inline" overbroad —
  CLI `--sweep-notifications` legacy path noted; worker/human paths run the
  sweep job. RELEASE_NOTES "policy reassessment is a job" — only via the
  generic jobs API/worker; HRIS/UI apply remain synchronous. Both reworded.

## Residual risk / production prerequisites (unchanged, now explicit)

1. **Full OIDC/SAML relying party** — v0.5's signed-header pilot delegates
   federation to the proxy; it is not a substitute for provider discovery,
   JWKS rotation, logout and MFA.
2. **Demo mode behind a proxy is unsafe** (H3) — loopback-only local use only.
3. **Multi-process/shared deployments** need a shared rate limiter and a
   shared secret; SQLite stays single-writer. Job claiming is safe for
   multiple workers on one database, but lease fencing is advisory
   (no heartbeat) — a job running longer than the stale window can be
   reclaimed and run twice (bounded, idempotent job bodies mitigate).
4. **Signed media URLs are capability links** — anyone holding the link can
   fetch the media until expiry; no per-user binding or revocation.
5. **Learner-reported lesson completion** for non-quiz lessons is client
   attestation (no minimum watch evidence); quiz lessons are server-scored.
   Courses with zero required lessons can be self-completed via the
   privileged direct-complete path — treat completion as attestation there.
6. **Single tenant** — no `tenant_id` anywhere; manager-subtree scoping only.
   Multi-tenancy (v0.7+) must land before delegated admin or cross-entity reporting.
7. **Accessibility conformance is not certified** — v0.6.0 fixes measured
   contrast/focus issues and adds the author-time publish gate, but there is
   still no independent screen-reader audit or WCAG 2.2 AA evidence.
8. **No malware scanning** on uploads; **no question/attempt snapshots** —
   editing a question after attempts changes the meaning of stored answer
   indices (gradebook derives from live questions). Snapshot columns are a
   prerequisite for fully replayable grade evidence; cycle-scoping (M11)
   bounds the worst of it meanwhile.

## What v0.6.0 built from this audit

Skills taxonomy with course mapping and evidence-derived proficiency, gap
analysis with recommended courses, team gap aggregation for coaching,
spaced-retrieval review scheduling on quiz attempts, the author-time
accessibility publish gate (transcript/alt-text/thumbnail-alt), the
hash-chained audit log with verification/export, and the fixes above.
Schema v7, 173 tests. Offline course packs were deliberately **deferred**:
signed media URLs are unbound capability links (residual risk 4), so offline
sync must wait for per-user media access control and a dedicated signing key
— see ROADMAP sequencing.
