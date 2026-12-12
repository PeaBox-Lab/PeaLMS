# PeaLMS v0.9.0

A dependency-free corporate learning management system that is deliberately
Moodle-like in capability and stricter than Moodle by construction: one SQLite
file, no runtime packages, no inline scripts or styles, no outbound network, and
a single auditable codebase.

v0.2.0 established enterprise controls. v0.3.0 added real learning content.
v0.4.0 added the engagement layer: cohorts, learning paths, gradebook,
verifiable credentials and discussions. v0.5.0 adds the enterprise pilot
foundation: signed proxy identity, a durable job worker, SMTP delivery with a
dead-letter trail, and an operations view. v0.6.0 adds skills and mastery
(taxonomy, evidence-derived proficiency, gap analysis, spaced retrieval), an
author-time accessibility publish gate, a hash-chained audit log, and a full
audit-fix pass detailed in `docs/AUDIT.md`. v0.7.0 adds the offline
prerequisites: a dedicated media signing key with actor-bound media URLs,
signed declarative course packages with idempotent import, an idempotent
sync ledger for offline clients, quiz-attempt snapshots, and a
hash-chained gradebook evidence export. v0.8.0 adds service-account API
keys, an xAPI-lite statement store, and the browser offline layer: an
app-shell service worker plus a persistent sync queue that replays
progress/quiz actions through the idempotent sync endpoint. v0.9.0 adds
SCIM 2.0 user provisioning, embedded media in course packages with
checksum-verified restore, update-mode package import for newer course
versions, and Background Sync from the service worker to the queue.

## What works

### People and organization
- Employee directory with organizational attributes and derived roles.
- Recursive manager hierarchy with team-scoped dashboards and assignments.
- Attribute-based assignment policies with seven match operators, including
  cohort membership.
- Search, filter and pagination for people, assignments and audit events.

### Learning content (v0.3.0)
- Course catalog with modules, ordered lessons, publishing state, duration,
  mandatory flag, passing score, recertification period and version.
- Lesson types: `text`, `video`, `youtube`, `link` and `quiz`.
- Uploaded videos and images are stored outside the static tree and served
  through short-lived signed URLs with byte-range support.
- YouTube lessons use privacy-enhanced `youtube-nocookie.com` embeds; external
  video URLs are rejected by the strict content security policy.
- Question banks, attempts, per-question explanations revealed only after a
  pass, and automatic course completion when all required lessons are done.
- Learners cannot self-report scores or skip required lessons.

### Engagement (v0.4.0)
- Cohorts with members, targeted assignments and policy matching.
- Learning paths that unlock the next course when the current one is complete.
- Gradebook combining assignment scores with quiz evidence and letter grades.
- Badges and completion certificates with verification codes and a public
  verification endpoint.
- Course discussions with threaded replies, pinning, closing and moderation.
- Role-native home views: learner, instructor, manager, admin and auditor.

### Skills and mastery (v0.6.0)
- Skills taxonomy with course-to-skill mapping and target proficiency levels.
- Proficiency derives from evidence: completing a mapped course raises the
  level (never lowers an assessed level); manual assessments record provenance.
- Explainable gap analysis per learner with recommended next courses, and
  team-level gap aggregation for manager coaching conversations.
- Spaced retrieval: quiz attempts schedule reviews on a 3/7/21/60/120-day
  ladder with a due-reviews queue.
- Author-time accessibility gate: publishing a course is blocked until media
  lessons carry a transcript/alternative text and thumbnails carry alt text.

### Course packages and offline sync (v0.7.0)
- Signed, declarative course packages (JSON manifest + content hash + HMAC):
  export any course, import it as a draft elsewhere. Media up to a size
  budget is embedded (base64, checksum-verified on import). Create-mode
  imports never overwrite; update-mode imports require a newer course
  version and replace the curriculum as a draft; re-importing the identical
  package file is a no-op.
- Idempotent sync ledger: offline clients replay queued progress/quiz events
  with client-generated IDs; each event applies at most once and retries
  return the stored result. Quiz attempts carry client IDs and question
  snapshots, so evidence stays replayable after later question edits.
- Dedicated media signing key (`LMS_MEDIA_SIGNING_SECRET`, falls back to the
  session secret) and actor-bound media URLs: a signed link minted for one
  user is rejected when presented with another user's session.
- Browser offline layer: a service worker caches the app shell, and
  progress/quiz actions made while offline queue locally and replay through
  the sync endpoint on reconnect (with a queued-count badge in the header).

### Integrations (v0.8.0)
- Service-account API keys (`X-API-Key` header): hashed at rest, shown once,
  scoped to one application role, expirable/revocable/rotatable from the
  Operations view. Keys are ignored in pure proxy auth mode.
- xAPI-lite statement store: statements are stored idempotently by UUID,
  queryable by actor/verb/object; assignment completions and quiz attempts
  emit statements automatically.
- SCIM 2.0 user provisioning (`/scim/v2/Users`): list with filtering and
  pagination, get/create/replace/patch/deprovision — for IdP/HRIS
  connectors authenticating with user sessions or API keys.

### Notifications
- Durable outbox with templates for assignment, due-soon, overdue,
  completion (learner and manager), recertification and exemption.
- In-app inbox with read state and an accurate unread badge.
- Sweep job for due-soon, overdue and recertification messages, with
  deduplication per assignment cycle.

### Reporting and audit
- Organization, team and personal dashboards.
- Compliance by department and CSV export scoped to the caller's permissions;
  formula-like cell values are neutralised.
- SHA-256 hash-chained audit history for every material action (`prev_hash` /
  `entry_hash`, verifiable via `/audit/verify`, exportable via `/audit/export`),
  with cycle context and request ids.

### HRIS integration
- CSV dry run and guarded application; the reviewed snapshot is invalidated if
  the file or options change before **Apply**.
- Required-field, controlled-value, date and manager-reference validation.
- Duplicate detection, active-population anomaly threshold, checksum
  idempotency, create/update/suspend/rehire handling, role derivation and
  policy reassessment.

### Platform
- Versioned schema migrations through v9, including adoption of v0.1.0
  databases.
- HMAC session tokens bound to browser fingerprint, with revocation and
  server-side epoch rotation.
- Demo sessions restricted to loopback clients; shipped Docker stack does not
  enable demo impersonation.
- Versioned API (`/api/v1`) with a deprecated `/api` compatibility alias.
- Strict CSP with `media-src 'self'` and narrow YouTube frame origins.
- Streaming, magic-byte-validated media uploads with size limits.
- Rate limiting scoped to client and identity, security headers, request-size
  limits and structured JSON access logs.
- Responsive, keyboard-operable interface with no inline handlers or styles.
- Zero third-party runtime dependencies.

### Enterprise pilot foundation (v0.5.0)
- Signed reverse-proxy identity assertions with trusted-proxy allowlists,
  clock-skew checks, replay nonces and server-side group-to-role mapping. No
  endpoint accepts a client-supplied role.
- Durable job ledger with atomic claims, bounded retries, backoff, job events and
  manual retry of failed jobs.
- Optional SMTP transport for the notification outbox; delivery attempts are
  recorded and failures dead-letter after a bounded retry budget.
- Operations view for job and delivery evidence, plus a worker CLI for cron or a
  long-running process.

## Quick start

```bash
LMS_DEMO_MODE=true python -m lms.server
```

On PowerShell:

```powershell
$env:LMS_DEMO_MODE = "true"; python -m lms.server
```

Open `http://127.0.0.1:8080`.

The application initializes `~/.corporate-lms/lms.db` and adds representative
sample employees, courses, modules, lessons, cohorts, paths, badges and
discussions on first run. Override the location with `LMS_DB_PATH`.

Install as a package:

```bash
python -m pip install .
LMS_DEMO_MODE=true corporate-lms
```

### Useful commands

```bash
python -m lms.server --migrate-only          # apply migrations and exit
python -m lms.server --sweep-notifications   # run sweeps immediately (legacy)
python -m lms.server --no-seed               # start without sample data
python -m lms.worker --once                  # drain one batch of durable jobs
python -m lms.worker --poll-seconds 30       # long-running worker
```

## Configuration

| Variable | Default | Purpose |
|---|---|---|
| `LMS_HOST` | `127.0.0.1` | Bind address |
| `LMS_PORT` | `8080` | Bind port |
| `LMS_DB_PATH` | `~/.corporate-lms/lms.db` | SQLite database file |
| `LMS_DATA_DIR` | `~/.corporate-lms` | Default data directory |
| `LMS_MEDIA_DIR` | `~/.corporate-lms/media` | Uploaded media directory |
| `LMS_DEMO_MODE` | `false` | Enable signed demo sessions |
| `LMS_ALLOW_REMOTE_DEMO` | `false` | Allow demo mode on a non-loopback bind |
| `LMS_SESSION_SECRET` | random per process | HMAC secret for sessions and media links |
| `LMS_SESSION_TTL_SECONDS` | `3600` | Session lifetime |
| `LMS_MAX_BODY_BYTES` | `5000000` | JSON request body limit |
| `LMS_MAX_UPLOAD_BYTES` | `200000000` | Media upload limit |
| `LMS_RATE_LIMIT_PER_MINUTE` | `240` | Per client/identity limit; `0` disables |
| `LMS_AUTH_MODE` | `demo` | `demo`, `proxy` or `hybrid` identity mode |
| `LMS_PROXY_SECRET` | empty | Shared HMAC secret for signed proxy assertions |
| `LMS_PROXY_IDENTITY_HEADER` | `X-LMS-Identity` | Header carrying the signed assertion |
| `LMS_TRUSTED_PROXIES` | loopback CIDRs | Comma-separated proxy networks allowed to assert identity |
| `LMS_PROXY_ROLE_GROUPS` | empty | `group=role,...` server-side group map |
| `LMS_PROXY_DEFAULT_ROLE` | `learner` | Role when no group maps to a role |
| `LMS_PROXY_CLOCK_SKEW_SECONDS` | `300` | Allowed assertion clock skew |
| `LMS_PROXY_NONCE_TTL_SECONDS` | `300` | Replay cache lifetime |
| `LMS_MEDIA_SIGNING_SECRET` | session secret | Dedicated media/pack signing key (≥32 chars when set) |
| `LMS_SMTP_HOST` | empty | SMTP host; enables email delivery with `LMS_SMTP_FROM` |
| `LMS_SMTP_PORT` | `25` | SMTP port |
| `LMS_SMTP_STARTTLS` | `false` | Issue STARTTLS before authentication |
| `LMS_SMTP_USERNAME` / `LMS_SMTP_PASSWORD` | empty | SMTP credentials |
| `LMS_SMTP_FROM` | empty | From address for notifications |
| `LMS_SMTP_TIMEOUT_SECONDS` | `10` | SMTP connection timeout |
| `LMS_SMTP_MAX_ATTEMPTS` | `3` | Delivery attempts before dead-letter |
| `LMS_LOG_LEVEL` | `INFO` | Log level |
| `LMS_SEED_ON_START` | `true` | Seed sample data on an empty database |

## Demo authorization

The interface has a **View as** selector. In demo mode the server issues
short-lived HMAC-signed sessions for the selected identity and binds them to the
browser's user agent. Direct role headers are not trusted. Production must set
`LMS_DEMO_MODE=false`, integrate an OIDC/SAML identity provider, and derive
authorization from trusted server-side claims.

For a pilot, set `LMS_AUTH_MODE=proxy` and let an authenticating reverse proxy
sign `X-LMS-Identity` assertions. The assertion carries `sub`, `groups`, `iat`,
`exp` and a unique `nonce`; PeaLMS verifies the HMAC, freshness, replay state and
source network, then maps groups to roles with `LMS_PROXY_ROLE_GROUPS`. A role
field in the assertion is ignored. Example group map:

```text
LMS_PROXY_ROLE_GROUPS=admins=learning_admin,trainers=instructor,managers=manager
```

`LMS_SESSION_SECRET` and `LMS_PROXY_SECRET`, when set, must be at least 32
characters. **Never enable `LMS_DEMO_MODE=true` behind a reverse proxy**: demo
minting trusts the TCP peer as loopback, so every proxied client would be able
to impersonate any role. See `docs/AUDIT.md` (H3) and `docs/SECURITY.md`.

| Role | User | What to look at |
|---|---|---|
| Platform admin | `demo-admin` | Dashboards, people, HRIS, audit, cohorts, paths |
| Manager | `E1002` | Team dashboard, team assignments, gradebook |
| Learner | `E1003` | My learning, lessons, quizzes, credentials, discussions |
| Instructor | `E1004` | Course authoring, quiz management, discussions |
| Auditor | `demo-admin` | Audit and compliance export |

## API

Canonical endpoints are under `/api/v1`. The old `/api/...` paths still work and
return a `Deprecation: true` header.

```text
GET    /api/v1/health
GET    /api/v1/meta
POST   /api/v1/session                     (demo mode only)
POST   /api/v1/session/logout
POST   /api/v1/session/rotate              (manage_learning)
GET    /api/v1/me
GET    /api/v1/dashboard
GET    /api/v1/learners
GET    /api/v1/employees?q=&department=&status=&role=&limit=&offset=
POST   /api/v1/employees
GET    /api/v1/employees/{id}
GET    /api/v1/courses?active_only=
POST   /api/v1/courses
GET    /api/v1/courses/{code}
POST   /api/v1/courses/{code}/modules
POST   /api/v1/modules/{id}/lessons
GET    /api/v1/lessons/{id}/quiz
POST   /api/v1/lessons/{id}/quiz/attempt
POST   /api/v1/media                       (raw binary upload)
GET    /api/v1/learning-paths
POST   /api/v1/learning-paths
POST   /api/v1/learning-paths/{id}/enroll
GET    /api/v1/gradebook?employee_id=
GET    /api/v1/cohorts
GET    /api/v1/badges
POST   /api/v1/badges/{id}/award
GET    /api/v1/credentials/verify/{code}
GET    /api/v1/courses/{code}/discussions
POST   /api/v1/discussions/{id}/posts
GET    /api/v1/policies
POST   /api/v1/policies/apply
GET    /api/v1/assignments?employee_id=&status=&overdue=&limit=&offset=
POST   /api/v1/assignments/start
POST   /api/v1/assignments/complete
POST   /api/v1/assignments/exempt
POST   /api/v1/assignments/extend
POST   /api/v1/assignments/reassign
GET    /api/v1/team
GET    /api/v1/notifications?unread_only=
POST   /api/v1/notifications/{id}/read
POST   /api/v1/notifications/sweep
GET    /api/v1/jobs
POST   /api/v1/jobs
GET    /api/v1/jobs/{id}
POST   /api/v1/jobs/{id}/retry
GET    /api/v1/outbox
GET    /api/v1/skills
POST   /api/v1/skills
GET    /api/v1/courses/{code}/skills
POST   /api/v1/courses/{code}/skills
GET    /api/v1/employees/{id}/skills
POST   /api/v1/employees/{id}/skills
GET    /api/v1/skills/gaps?employee_id=
GET    /api/v1/skills/team-gaps
GET    /api/v1/review-queue?employee_id=
GET    /api/v1/courses/{code}/accessibility
GET    /api/v1/audit/verify
GET    /api/v1/audit/export
GET    /api/v1/courses/{code}/package
POST   /api/v1/packages/import
POST   /api/v1/packages/verify
POST   /api/v1/sync/events
POST   /api/v1/sync/batch
GET    /api/v1/reports/gradebook-export
GET    /api/v1/api-keys
POST   /api/v1/api-keys
POST   /api/v1/api-keys/{id}/revoke
POST   /api/v1/api-keys/{id}/rotate
POST   /api/v1/xapi/statements
GET    /api/v1/xapi/statements
GET    /api/v1/scim/v2/Users
POST   /api/v1/scim/v2/Users
POST   /api/v1/scim/v2/Users/.search
GET    /api/v1/scim/v2/Users/{id}
PUT    /api/v1/scim/v2/Users/{id}
PATCH  /api/v1/scim/v2/Users/{id}
DELETE /api/v1/scim/v2/Users/{id}
GET    /api/v1/reports/compliance.csv
GET    /api/v1/audit?event_type=&actor=&limit=&offset=
POST   /api/v1/hris/analyze
POST   /api/v1/hris/apply
```

## Use the HRIS import

1. Open **HRIS import**.
2. Select `samples/hris_employee_extract.csv`.
3. Choose **Full extract** and analyze it.
4. Review creates, updates, suspensions, rejected rows, warnings and blockers.
5. Apply only when the dry run reports **Ready to apply**. Changing the file or
   options disables Apply until you analyze again.

A full extract treats active employees missing from the file as suspension
candidates. Population-change safeguards prevent a small or corrupt file from
causing a mass suspension.

## Run tests

```bash
python -m unittest discover -s tests -v
```

The 220 tests cover migrations, organization scoping, the assignment lifecycle,
content and quizzes, cohorts, paths, gradebook, credentials, discussions,
notifications, reporting, API permissions, session revocation, media validation,
the HTTP transport, proxy identity, durable jobs and outbox delivery, skills
and gap analysis, spaced retrieval, the accessibility gate, the hash-chained
audit log, the v0.6.0 audit-fix regressions, course packages, the sync ledger,
attempt snapshots, actor-bound media signing, the gradebook export,
service-account API keys (including over HTTP), xAPI statements, SCIM user
provisioning, embedded package media and update-imports.
See `docs/AUDIT.md`.

## Project layout

- `lms/config.py` — validated configuration and version.
- `lms/db.py` — connection handling and database entry points.
- `lms/migrations.py` — versioned, forward-only schema migrations.
- `lms/auth.py` — signed, fingerprint-bound, revocable session tokens.
- `lms/permissions.py` — role/permission catalogue.
- `lms/api.py` — versioned route table and permission checks.
- `lms/server.py` — HTTP transport, media streaming, rate limiting and headers.
- `lms/services.py` — domain rules and read models.
- `lms/content.py` — courses, modules, lessons, quizzes and progress.
- `lms/engagement.py` — cohorts, paths, gradebook, credentials and discussions.
- `lms/media.py` — streaming uploads, validation and signed URLs.
- `lms/notifications.py` — templates, outbox, inbox and delivery.
- `lms/identity.py` — signed proxy identity and server-side role mapping.
- `lms/skills.py` — skills taxonomy, proficiency evidence, gap analysis.
- `lms/packages.py` — signed declarative course package export/import/verify.
- `lms/syncing.py` — idempotent offline-sync event ledger.
- `lms/apikeys.py` — service-account API keys (hashed at rest, shown once).
- `lms/xapi.py` — xAPI-lite statement store with auto-emission.
- `lms/scim.py` — SCIM 2.0 user provisioning subset.
- `lms/jobs.py` — durable job ledger, claims, retries and worker dispatch.
- `lms/worker.py` — CLI entry point for scheduled job processing.
- `lms/email.py` — optional SMTP transport for the notification outbox.
- `lms/reports.py` — compliance export.
- `lms/hris.py` — HRIS validation, diff and guarded application.
- `lms/security.py` — rate limiter, headers and structured logging.
- `lms/static/` — CSP-safe browser interface.
- `tests/` — automated unit, integration and HTTP tests.
- `docs/` — architecture, security and operational documentation.

## Production evolution

See `ROADMAP.md` for the sequenced plan and `docs/ARCHITECTURE.md` for the
migration path to PostgreSQL, OIDC/SAML, object storage, workflow orchestration,
event streaming, search, analytics, Kubernetes, SCIM and enterprise
observability.

## License

Apache License 2.0. See `LICENSE`.
