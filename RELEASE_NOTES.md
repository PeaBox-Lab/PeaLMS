# PeaLMS v0.9.0 Release Notes

## Release theme

Provisioning and package maturity: IdPs can create and deprovision learners
over SCIM, course packages now carry their media with them and can update a
course to a newer version, and offline work syncs even from a backgrounded
tab.

## v0.9.0 highlights

- **SCIM 2.0 users.** List/filter/paginate, create, replace, patch and
  deprovision over `/scim/v2/Users` with standard schemas and errors —
  authenticate with a `manage_people` session or a service API key.
- **Packages carry media.** Small files embed as checksum-verified base64
  and are re-stored through the validated upload path on import; corrupt
  embedded media fails the import instead of silently detaching lessons.
- **Update imports.** A package whose course version is strictly newer
  replaces the curriculum (landing as draft for the accessibility gate);
  assignments survive, lesson progress follows replaced lessons.
- **Background Sync.** Enqueueing offline work registers a service-worker
  sync tag; on reconnect the worker wakes open pages to flush the queue.
- **No schema change.** v0.9.0 reuses schema v9. 220 tests.

## v0.8.0 highlights

- **Service-account API keys.** Integrations send `X-API-Key`; keys are
  hashed at rest, shown once, scoped to a single role, and can expire,
  rotate, or be revoked from Operations. Invalid keys fail closed, and keys
  are ignored in pure proxy (IdP) mode.
- **xAPI-lite LRS.** Statements store idempotently by UUID and are queryable
  by actor/verb/object. Completions and quiz attempts emit statements
  automatically, in the same transaction as the learning event.
- **Browser offline.** A service worker caches the app shell; progress and
  quiz actions taken offline queue in the browser (header badge shows the
  count) and replay through the idempotent sync endpoint on reconnect —
  exactly-once, because every event carries a client-generated ID.
- **Schema v9.** `api_keys`, `xapi_statements`. 208 tests.

## v0.7.0 highlights

- **Signed course packages.** Export any course as a declarative JSON package
  (manifest + content hash + HMAC). Import lands as a draft, never overwrites
  an existing course, and re-importing the same package is a no-op. Media is
  referenced by checksum and re-linked when the file already exists.
- **Offline sync ledger.** Clients queue progress/quiz events with generated
  IDs and replay them on reconnect; each event applies exactly once and
  retries return the stored result instead of double-recording attempts.
- **Replayable evidence.** Every quiz attempt snapshots the questions as
  answered, and the gradebook export pairs per-learner grades with the
  audit chain head + verification verdict.
- **Bound media links.** A dedicated `LMS_MEDIA_SIGNING_SECRET` (with
  session-secret fallback) signs media URLs bound to the issuing user;
  presenting another user's session is rejected. Anonymous `<img>`/`<video>`
  loads still rely on the short-lived signature — leaked links remain
  bearer capabilities until expiry (documented residual risk).
- **Schema v8.** `course_packages`, `sync_events`, attempt client IDs and
  snapshots. 195 tests.

## Earlier releases

### v0.6.0

Skills/mastery, accessibility gate, hash-chained audit, audit-fix pass
(`docs/AUDIT.md`).

## v0.6.0 highlights

- **Skills evidence.** Courses map to skills with target levels; completing a
  course awards that level (never downgrading a human assessment). Gap
  analysis shows current → target with the recommended next course, and teams
  get aggregated gaps for coaching — no productivity scoring anywhere.
- **Spaced retrieval.** Every quiz attempt schedules the next review
  (3/7/21/60/120-day ladder; failures reset to tomorrow). Due reviews appear
  in the Skills view.
- **Accessibility gate.** A course cannot transition to published while a
  video/YouTube lesson lacks a transcript or alternative text, or a thumbnail
  lacks alt text. Transcripts render inside the lesson player.
- **Tamper-evident audit.** Every audit entry now carries SHA-256
  `prev_hash`/`entry_hash`; `/audit/verify` recomputes the chain and
  `/audit/export` produces signed-off evidence. Existing rows were backfilled
  by migration 7.
- **Audit fixes.** Cohort negative operators, stale-job reclaim with lease
  fencing, atomic notification claiming with permanent-failure dead-lettering,
  persisted proxy nonces, ≥32-character secret enforcement, fail-closed demo
  minting (and a hard warning: never run demo mode behind a proxy), enrolment
  guards on progress/quiz evidence, draft-course assignment guard, next-cycle
  policy application, HRIS privileged-role preservation, bounded extensions,
  external-video rejection, and a frontend focus/contrast/routing pass.
- **Schema v7.** Skills/review tables, lesson `alt_text`/`transcript`, course
  `thumbnail_alt_text`, audit hash columns, `proxy_nonces`, notification
  `claimed_at`. 173 tests.

## v0.4.0 highlights

- **Learning content.** Courses now contain modules and ordered lessons of type
  text, uploaded video, YouTube, link and quiz. The player tracks progress and
  completes the assignment when required lessons are done.
- **Assessment integrity.** Learners cannot self-report scores or skip required
  lessons. Explanations appear only after a passing attempt.
- **Cohorts.** Group people for targeted assignments and policies, including
  `cohort` and `cohort_name` rule attributes.
- **Learning paths.** Ordered courses with required steps, progress, and a safe
  "start next course" action. Completion of one course can advance the path.
- **Gradebook.** Assignment scores and quiz evidence are combined into a final
  grade with a letter and an explicit source.
- **Verifiable credentials.** Badges and completion certificates carry
  verification codes that can be checked from the Credentials view.
- **Discussions.** Course threads with replies, pinning, closing and moderator
  controls, available only to people who can access the course.
- **Role-native home.** Dashboards and navigation adapt to learner, instructor,
  manager, admin and auditor roles.
- **Security hardening.** Sessions are fingerprint-bound and revocable, demo
  sessions are loopback-only, Docker demo impersonation is off, uploads stream to
  disk with magic-byte checks, and media ranges are RFC-correct.
- **Strict CSP preserved.** No inline handlers, no inline styles, same-origin
  media, narrow YouTube frame origins, and zero outbound requests.

## v0.5.0 highlights

- **Trusted identity.** A reverse proxy that already performed OIDC/SAML
  authentication signs a short assertion. PeaLMS verifies its HMAC, freshness,
  replay nonce and source network, then derives the role from a server-side
  group map. No request field can supply a role.
- **Durable work.** Notification sweeps, policy reassessment and outbox
  delivery are jobs in a SQLite ledger. Claims are atomic; failures retry with
  backoff and terminal failures are retained for inspection.
- **Worker CLI.** `python -m lms.worker --once` suits cron;
  `--poll-seconds` runs a persistent worker. Multiple workers can share the
  database safely.
- **SMTP mirror.** When SMTP is configured, queued notifications are delivered
  by email after the outbox record exists. The in-app inbox remains authoritative.
- **Operations evidence.** Admins and auditors can inspect jobs, retries, job
  events and delivery attempts from the browser.
- **Pilot-safe UI.** Demo impersonation controls are hidden when the server runs
  in proxy identity mode.

## Market study applied

The roadmap was informed by Canvas module requirements and SpeedGrader-style
grading, TalentLMS/Docebo rule-based enrolment, Coursera stackable verified
credentials, Blackboard's single "+" authoring pattern, and Udemy's
next-best-action dashboards. We deliberately avoided Moodle settings sprawl,
Canvas XSS/CDN exposure, plugin marketplaces, arbitrary WYSIWYG HTML, tier
gating and passive-video-only learning.

## Upgrade notes

1. Back up the SQLite database.
2. Run `python -m lms.server --migrate-only`.
3. Start the application normally.

Migrations 4–9 add engagement tables, session controls, the job/delivery
ledger, skills/mastery/audit-chain storage, packages/sync/snapshot storage,
and service keys/xAPI storage respectively. All are
forward-only. Roll back by restoring the backup. Migration 7 backfills audit
hashes in place; verify with `GET /api/v1/audit/verify` after upgrading.

If you used a demo database from an older release, delete it and let v0.6.0
reseed it to see the current sample data. Production data is migrated in place.

## Known limitations

- Proxy identity is a signed-header pilot, not a full OIDC relying party with
  discovery, JWKS rotation or SAML POST binding. The reverse proxy must perform
  the real federation and be the only network source allowed to assert identity.
- Browser sessions remain bearer tokens; cookies with CSRF and origin checks are
  deferred with the multi-tenant scale increment.
- Media links are short-lived capabilities, not per-user access tokens. Do not
  put highly sensitive media behind them without an identity-aware proxy.
- Multi-process deployments need a shared secret and a shared rate limiter; the
  SQLite database must remain single-writer.
- PostgreSQL, tenant context, delegated administration and shared quota storage
  are not yet implemented.
- The xAPI store is a lite subset (no attachments, forwarding, or full
  conformance suite). SCORM and LTI remain future work.
- SCIM is a user-resource subset (no Groups, no ServiceProviderConfig
  discovery, filter grammar is the documented `eq/ne/co/sw/ew/pr` + `and`).
- Offline queue persists in localStorage (per browser profile, not synced
  across devices). Background Sync wakes *open* pages; a fully closed
  browser still replays the queue on next launch.
- Package import does not embed media binaries: video lessons whose media is
  not already present (by checksum) import unattached for the author to
  re-upload. Imported courses always land as drafts.
- Signed media links presented *without* any session remain bearer
  capabilities until expiry (required for plain `<img>`/`<video>` loads);
  actor binding is enforced whenever a session is presented.
- `LMS_DEMO_MODE=true` must never be placed behind a reverse proxy (audit H3).
- The browser UI has had measured contrast/focus fixes and manual checks, but
  no independent screen-reader audit or formal WCAG 2.2 AA conformance testing.

## Upgrade policy

Future releases are cumulative: preserve working capabilities, supply database
migrations, document breaking changes, and update the changelog, release notes,
security guidance and roadmap.
