# Changelog

All notable product changes are documented here.

## 0.9.0 — 2026-12-12

### Added

- SCIM 2.0 user provisioning (`/scim/v2/Users`): list with filter grammar
  and pagination, get, create, replace (PUT), JSON Patch subset, `.search`,
  and deprovisioning (suspend + strip non-learner roles). Standard SCIM
  schemas and error payloads; authenticated by `manage_people` sessions or
  API keys.
- Course package media embedding: files within budget travel as base64 in
  the manifest, checksum-verified and re-stored through validated uploads
  on import; larger files remain checksum references.
- Package update-import (`mode: "update"`): requires a strictly newer
  course version, replaces curriculum transactionally, lands as draft;
  identical pack files remain deduplicated in both modes.
- Background Sync: the service worker listens for the `pealms-sync` tag and
  messages open pages to flush the offline queue; enqueueing registers the
  sync tag where supported.
- Catalog import mode selector (create vs update).

### Tests

- 220 automated tests, including 12 v0.9.0 SCIM/package/background-sync tests.

## 0.8.0 — 2026-12-12

### Added

- Service-account API keys: create/list/revoke/rotate with hashed storage,
  plaintext shown once, per-key role + optional expiry, `X-API-Key` auth
  (fails closed on invalid keys, ignored in pure proxy mode), Operations UI.
- xAPI-lite statement store: idempotent-by-UUID statements
  (`POST`/`GET /xapi/statements`, batch supported, actor-scoped), with
  automatic emission on assignment completion and quiz attempts.
- Browser offline layer: app-shell service worker (`worker-src 'self'` CSP),
  persistent localStorage sync queue for progress/quiz actions taken offline,
  replay via `/sync/batch` on boot/reconnect, queued-count header badge, and
  client attempt IDs on direct quiz submissions.
- Schema migration 9: `api_keys`, `xapi_statements`.

### Tests

- 208 automated tests, including 13 v0.8.0 API-key (incl. over HTTP) and
  xAPI tests.

## 0.7.0 — 2026-12-12

### Added

- Signed declarative course packages: export any course as a JSON manifest
  with content hash + HMAC signature (`GET /courses/{code}/package`), verify
  (`POST /packages/verify`), and import as a new draft course
  (`POST /packages/import`, catalog UI). Imports never overwrite existing
  courses; re-importing the same manifest is idempotent. Media binaries are
  referenced by checksum and re-linked when present locally.
- Idempotent offline-sync ledger (`POST /sync/events`, `POST /sync/batch`):
  client-generated event IDs apply at most once; retries return the stored
  result; invalid events are not stored. Quiz attempts accept
  `client_attempt_id` with the same semantics.
- Quiz attempt snapshots: every attempt stores the questions exactly as
  answered (prompt, options, correct index, explanation, pass score), so
  later question edits cannot rewrite historical evidence.
- Hash-chained gradebook evidence export (`GET /reports/gradebook-export`):
  per-employee grades with the audit chain head and verification verdict,
  scoped like the compliance CSV.
- Dedicated media signing key (`LMS_MEDIA_SIGNING_SECRET`, ≥32 chars when
  set, falls back to the session secret) and actor-bound media URLs: a link
  minted for one user is rejected when presented with another user's session.
- Schema migration 8: `course_packages`, `sync_events`, attempt
  `client_attempt_id` (unique where present) and `question_snapshot_json`.

### Tests

- 195 automated tests, including 22 v0.7.0 package/sync/snapshot/media-key
  and gradebook-export tests.

## 0.6.0 — 2026-12-12

Full review in `docs/AUDIT.md`.

### Added

- Skills taxonomy with course-to-skill mapping and target proficiency levels;
  completing a mapped course awards evidence-derived proficiency; manual
  assessments record provenance.
- Explainable per-learner gap analysis with recommended courses and
  team-level gap aggregation for coaching conversations.
- Spaced-retrieval review schedules (3/7/21/60/120-day ladder) driven by quiz
  attempts, with a due-reviews queue API and UI.
- Author-time accessibility publish gate: media lessons require a transcript
  or alternative text, thumbnails require alt text; report endpoint and
  course-view surfacing; transcripts render in the lesson player.
- SHA-256 hash-chained audit log (`prev_hash`/`entry_hash`) with migration
  backfill, `/audit/verify` and `/audit/export`.
- Schema migration 7: skills tables, review schedules, lesson alt/transcript,
  course thumbnail alt text, audit hash columns, persisted proxy nonces,
  notification claim timestamps.

### Fixed (audit pass)

- Cohort negative policy operators matched every employee (`operator[3:]` →
  `[4:]`); the v0.4.0 changelog claim is corrected.
- Crashed workers stranded jobs in `running`: stale-lease reclaim plus
  worker lease fencing on complete/fail.
- Notification delivery is now atomically claimed (`queued → sending` with
  stale-claim reclaim); permanent SMTP failures dead-letter immediately.
- Proxy replay nonces persist in the database (survive restarts/replicas).
- Demo session minting fails closed without a loopback remote and requires a
  known employee actor; startup warning against demo mode behind a proxy.
- Explicit HMAC secrets must be ≥32 characters; trusted-proxy CIDRs validated
  at startup.
- Media uploads are authorized before spooling to disk; socket timeout;
  certificate codes redacted from access logs; HSTS forwarded-proto only from
  trusted proxies.
- Lesson progress/quiz evidence requires enrolment (privileged recorders and
  retrieval-review retakes excepted); gradebook evidence is cycle-scoped.
- Only published, active courses can be assigned (manual/policy/path);
  `apply_policies` now starts recertification cycles correctly.
- HRIS preserves non-HRIS privileged role grants while re-deriving
  manager/instructor roles.
- External video URLs rejected at authoring (previously accepted, then
  CSP-blocked); due-date extension bounded; prerequisites validated and
  enforced at self-enrolment; path creation de-duplicates courses; exempted
  assignments no longer grant discussion access; CSV formula check covers
  leading-whitespace formulae; create-course URL validation matches update.
- Frontend: demo controls honour `demo_mode` (hybrid fix), focus moves to the
  new view, WCAG contrast fixes (muted text, focus ring, quiz tag, borders),
  malformed hash escapes no longer throw, verification results are a live
  region, scrollable tables are keyboard-focusable, reduced-motion support,
  CSP narrowed to `youtube-nocookie.com` only.

### Tests

- 173 automated tests, including 35 v0.6.0 skills/mastery/gate/hash-chain and
  audit-regression tests.

## 0.5.0 — 2026-11-26

### Added

- Signed reverse-proxy identity mode with trusted-proxy CIDRs, freshness and
  replay checks, and server-side group-to-role mapping. Client-supplied roles
  are never accepted.
- Schema migration 6: durable jobs, job events and notification delivery
  attempts, with retry metadata on the outbox.
- Durable job ledger with atomic claims, bounded retries, backoff and manual
  retry of failed jobs.
- `python -m lms.worker` entry point for cron or a long-running worker.
- Optional SMTP transport with a structured log fallback and a dead-letter trail
  for delivery failures.
- Operations view and API endpoints for job and delivery evidence.
- `auth_mode`, `demo_mode` and `smtp_enabled` in `/api/v1/meta` so the browser
  hides demo impersonation controls under federated identity.

### Changed

- Notification sweeps queue a durable job instead of running inline from the UI.
- Outbox delivery records every attempt and stops after a bounded retry budget;
  the in-app inbox remains the source of truth.
- The static version marker now matches the released version.
- The roadmap splits identity scale work into a following pilot increment.

### Tests

- 138 automated tests, including 26 v0.5 identity, worker, outbox and operations
  tests.

## 0.4.0 — 2026-11-26

### Added

- Cohorts with members, management screens and cohort-based assignment policies.
- Learning paths with ordered courses, required steps, progress and enrolment.
- Gradebook combining assignment scores with quiz attempts and letter grades.
- Verifiable badges and completion certificates with public verification codes.
- Course discussions with threaded replies, pinning, closing and moderation.
- Role-native navigation and views for the new engagement surfaces.
- Schema migration 5: session revocations and a persisted session epoch.
- Session logout, epoch rotation, browser-fingerprint binding and loopback-only
  demo sessions.
- Streaming media uploads with magic-byte validation and short-lived signed URLs.
- HTTP 416 handling for unsatisfiable media byte ranges.

### Changed

- Demo mode is disabled in the shipped Docker stack.
- Rate limiting is scoped by client address and authenticated identity.
- Uploaded videos must be local files; external video URLs are blocked by CSP.
- Badge criteria are validated against known courses and paths.
- Learner options now follow the same visibility rules as API reads.
- Verify/apply HRIS snapshots are invalidated when the file or options change.
- Stale asynchronous renders and quiz loads are discarded with generation tokens,
  and session switches now cancel in-flight view loads and HRIS snapshots.
- Lesson stream URLs are signed for the lesson duration and refreshed before
  expiry so long videos can finish without a stale capability.
- Notification badge counts come from the authoritative unread count.
- Dialogs have accessible labels, scroll containment and column headers.
- Discussions and learning-path actions follow the same role rules as the API.

### Fixed

- Quiz result counts were double-incrementing correct answers.
- Gradebook queries used tuple indexing against dict rows.
- Cohort policy matching now handles negative operators across memberships.
- Failed quiz attempts no longer reveal explanations.
- Managers can start team assignments while learners cannot self-report scores.
- CSV formula-injection values are neutralised on export.
- Unsatisfiable and malformed media ranges return 416 instead of a partial 206.
- MKV uploads are rejected instead of being accepted but unvalidated.
- Manager assignment lists without an explicit filter are scoped to the
  reporting subtree instead of the whole organization.
- A supplied `status` filter can no longer expose draft courses to learners.
- Discussion listing and detail reads require course access, not just `read`.
- HRIS full extracts revoke stale derived roles and reject malformed field types.
- Assignment due dates are bounded; draft courses cannot be self-completed.
- Editing a learning path now replaces its course sequence as displayed.
- Public credential verification no longer exposes the recipient's work email.
- Failed media inserts do not leave orphaned files; 405 responses close the
  connection instead of corrupting the next keep-alive request.

### Tests

- 112 automated tests, including 37 v0.4 engagement, security and regression
  tests.

## 0.3.0 — 2026-11-25

### Added

- Course modules, ordered lessons and a lesson player.
- Lesson types for text, uploaded video, YouTube, links and quizzes.
- Question banks, attempts, pass scores and delayed explanations.
- Automatic course completion when all required lessons are complete.
- Media upload, signed URLs and byte-range streaming.
- Strict CSP extensions for same-origin media and privacy-enhanced YouTube embeds.

### Changed

- Course detail responses include modules, lessons and progress.
- The browser client became a multi-view application with authoring dialogs.

## 0.2.0 — 2026-11-24

### Added

- Versioned schema migrations with `schema_migrations`, legacy v0.1.0 database
  adoption, and a `--migrate-only` command.
- Central validated configuration module with environment parsing, defaults and
  binding safety checks.
- Versioned API under `/api/v1`; `/api` remains as a deprecated alias.
- Recursive manager hierarchy, team-scoped dashboards and team assignment views.
- Assignment lifecycle: start, complete, fail, exempt and extend, with audit
  events for each transition.
- Certification cycles with recertification due dates and reassignment.
- Course passing scores, recertification periods and content URLs.
- Durable notification outbox, in-app inbox, templates, delivery transport and
  due/overdue/recertification sweeps with deduplication.
- Pagination and filtering for people, assignments and audit.
- Scoped compliance CSV export.
- Strict Content Security Policy, security headers, request-size limits,
  per-address rate limiting, request IDs and structured JSON access logs.
- `--sweep-notifications` operational command.
- Expanded test suite (56 tests) including HTTP transport and permission tests.

### Changed

- The browser client no longer uses inline event handlers or inline styles.
- Manager dashboards and assignment reads are scoped to the reporting subtree.
- Demo session tokens now include issuer, issued-at and unique token id claims.
- Course seeds include certification periods and passing scores.
- HRIS analysis validates dates and manager references and reports warnings.
- Manager role derivation now considers the existing active population, not
  only rows present in the current file.

### Fixed

- Personal dashboard binding count mismatch introduced by the new metrics.
- Assignment audit entity identifiers remain stable across cycles; cycle is
  recorded in event details.
- Static file 404 responses now report the correct status.

## 0.1.0 — 2026-11-16

### Added

- Employee, role and organization data model.
- Course, assignment policy and enrollment data model.
- Learner, people, course, policy, HRIS and audit interfaces.
- Dashboard metrics and basic visual summaries.
- HRIS CSV validation, normalization, dry run, checksums, create/update/suspend,
  role derivation and policy assignment.
- Import job reconciliation and audit events.
- Sample employee, course, policy and assignment data.
- Automated unit/integration tests.
- Architecture, security, release and roadmap documentation.
- Container and local run support.
