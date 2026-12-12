# Security and Production Readiness

## Implemented safeguards

### Authentication and authorization
- Server-side permission checks on every mutating endpoint and every read that
  exposes people data.
- Short-lived HMAC-signed sessions with issuer, subject, issued-at, expiry,
  unique token id, browser fingerprint and persisted epoch claims. Arbitrary
  role headers are never trusted.
- Tampered, expired, wrong-issuer, unknown-role, revoked and stale-epoch tokens
  are rejected. `POST /session/logout` revokes one token; `POST /session/rotate`
  invalidates all tokens.
- Demo sessions are restricted to loopback clients and are disabled in the
  shipped Docker stack; demo impersonation is never a production identity.
  Minting fails closed when no remote address is reported and requires a
  known employee actor (or `demo-admin`). **Never enable demo mode behind a
  reverse proxy**: the TCP peer would be the proxy, so every proxied client
  looks loopback and could impersonate any role (audit H3).
- Service-account API keys (`X-API-Key`) authenticate integrations with the
  same role catalogue as user sessions. Only SHA-256 hashes are stored; the
  plaintext is shown once at creation/rotation. Keys can expire and be
  revoked/rotated, usage is counted, and an invalid key fails closed rather
  than falling through to bearer auth. Keys are ignored in pure `proxy` mode.
- Proxy mode accepts only short HMAC-signed assertions from configured trusted
  proxy networks. Assertions must carry a known subject, fresh `iat`/`exp` within
  the configured skew and a replay nonce; roles are derived from a server-side
  group map. A `role` or `groups` field supplied by a browser is never trusted,
  and demo impersonation controls are hidden in proxy mode. Replay nonces are
  persisted in the database (v0.6.0), so protection survives restarts and
  multiple processes sharing one database. Trusted-proxy CIDRs are validated
  at startup; explicit `LMS_SESSION_SECRET`/`LMS_PROXY_SECRET` values must be
  at least 32 characters.
- Learner completion is bound to the signed employee identity; privileged
  completion requires a server-validated role. Learners cannot self-report
  scores or skip required lessons.
- Manager access is additionally checked against the recursive reporting
  subtree, not just the role name, including unfiltered assignment lists.
- Course discussions require enrollment for readers as well as posters;
  unauthorized course identifiers do not expose threads or replies.

### Data integrity
- Completed evidence cannot be silently overwritten; a second completion is a
  conflict.
- Scores are validated from 0 to 100 and compared with the course passing score.
- Exemptions require a reason and are audited.
- Assignment cycles preserve history across recertification.
- Parameterized SQL, foreign keys enabled, and rollback on any error.
- Transactional import application with checksum idempotency and anomaly
  blocking; authoritative full extracts replace stale derived roles.
- No destructive change when a dry run has blockers.
- Assignment due dates are bounded and draft curricula cannot be bypassed by
  self-completion.
- Audit events for employees, courses, policies, assignments, starts,
  completions, failures, exemptions, extensions, imports, suspensions, cohorts,
  paths, badges, awards, discussions and media uploads.
- Gradebook grades derive from assignment scores and quiz attempts; failed quiz
  attempts do not reveal explanations.
- Badge criteria are validated against known courses and paths; verification
  codes are unguessable and resolve to a signed award record without exposing
  the recipient's work email.
- Discussion posting requires course access (exempted assignments no longer
  grant it); authors or staff with `manage_content` may edit/delete posts and
  threads.
- Lesson progress and quiz attempts require an enrolment (or a privileged
  recorder); evidence is scoped to the current assignment cycle in the
  gradebook. Prerequisite courses are enforced at self-enrolment.
- Quiz attempts snapshot the questions as answered and accept client IDs;
  the sync ledger applies each client event at most once (retries return the
  stored result, cross-employee event-ID reuse is rejected). Course packages
  are HMAC-signed over a canonical manifest, verify before import, land as
  drafts, and never overwrite an existing course.
- The audit log is SHA-256 hash-chained (`prev_hash`/`entry_hash`); tampering
  with any stored entry breaks `/audit/verify`. Unscored completions on
  courses with a passing score are flagged `score_override` in the audit event.
- Durable jobs are claimed atomically, retry with backoff and retain terminal
  failures with event history. Jobs left `running` by a crashed worker are
  reclaimed when their lease expires, and completion/failure are fenced to
  the claiming worker. Notification delivery is atomically claimed
  (`queued → sending`, stale claims reclaimed); attempts are recorded
  separately; after the retry budget the notification is dead-lettered but the
  in-app record is preserved. Permanent transport failures dead-letter on the
  first attempt.

### Transport and browser
- Strict Content Security Policy: `default-src 'self'`, `script-src 'self'`,
  `style-src 'self'`, `media-src 'self'`, narrow YouTube frame origins,
  `object-src 'none'`, `base-uri 'none'`, `frame-ancestors 'none'`.
- No inline event handlers or inline `style` attributes in the client. External
  video URLs are rejected; uploaded videos play from this origin only.
- `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, no-referrer,
  restrictive permissions policy, cross-origin isolation headers.
- HSTS when TLS is terminated upstream (`X-Forwarded-Proto: https`).
- JSON body size limit plus streaming uploads validated by declared MIME type
  and magic bytes; unvalidated container formats such as MKV are rejected.
- Signed upload links expire after five minutes; lesson stream URLs are signed
  for the declared lesson duration (at least fifteen minutes) and refreshed by
  the client before expiry. Byte ranges are validated, and unsatisfiable ranges
  return 416 rather than leaking partial content.
- Media signatures use a dedicated signing key (`LMS_MEDIA_SIGNING_SECRET`,
  falling back to the session secret) and bind the issuing actor: presenting
  another user's session with someone else's link is rejected. Anonymous
  loads (plain `<img>`/`<video>`) cannot present a session, so a leaked
  unexpired link remains a bearer capability — keep TTLs short for sensitive
  media.
- Per-client/identity sliding-window rate limiting, including proxy identities;
  static-path traversal protection; request ids and structured JSON access logs
  (certificate verification codes redacted). Upload authorization runs before
  the body is spooled to disk, and sockets time out after 60 seconds.
- `/api/v1/meta` exposes the active identity and transport mode so the client can
  avoid presenting demo-only controls in federated deployments (`demo_mode`
  plus `auth_mode`).
- `X-Forwarded-Proto` is honoured only from configured trusted proxies (HSTS);
  response `Server` headers do not disclose the Python version.
- Publishing a course runs the accessibility gate (transcript/alternative
  text for media lessons, alt text for thumbnails).
- The service worker caches only the static app shell (`/`, CSS, JS);
  `/api/` and `/media/` traffic is never served from cache. Offline-queued
  learning events carry client-generated IDs and are applied exactly once by
  the sync ledger; xAPI statements are actor-scoped (learners can only read
  their own, write their own).
- SCIM user provisioning requires `manage_people` (session or API key).
  Deprovisioning suspends the account and strips non-learner roles.
  Embedded package media is checksum-verified before being re-stored
  through the validated upload path; a mismatch aborts the import.
  Update-mode package imports require a strictly newer course version,
  land as drafts, and replace curriculum (lesson progress follows the
  replaced lessons; assignments are retained).
- HTML escaping before displaying returned values; CSV exports neutralise
  formula-injection prefixes.
- Session switches cancel in-flight view and import work so stale identities
  cannot repopulate the interface; raw media/export requests re-authenticate on
  401 like JSON requests.
- Bearer tokens are not ambient credentials, which removes classic CSRF for the
  current client. Moving to cookies requires CSRF tokens.

## Required before production

### Identity
- Replace the signed-header pilot with a full OIDC/SAML relying party: provider
  discovery, key rotation, logout, MFA and trusted server-side scope claims.
- If cookies replace bearer tokens: secure, HttpOnly, SameSite cookies plus CSRF
  tokens and origin checks.
- Privileged-access review, MFA, break-glass procedures and IdP-driven session
  lifecycle (the built-in revocation and epoch rotation are pilot primitives).

### Platform
- HTTPS-only operation with a managed certificate and strict transport policy.
- Move rate limiting to a shared store or the edge gateway.
- Move job coordination to a shared queue with lease fencing; keep SQLite as a
  single-writer local store only.
- Move secrets (`LMS_SESSION_SECRET`, `LMS_PROXY_SECRET`, SMTP credentials) into a
  managed secrets platform; never ship fixed secrets.
- Use TLS to the SMTP relay; STARTTLS is configurable but must be verified for the
  chosen provider.
- Encrypt databases, backups, employee extracts and object storage.
- Malware scanning and sandboxing before accepting uploaded learning packages.
- Immutable, centralized logging with retention and alerting.
- Dependency, container, static analysis, dynamic analysis and penetration
  testing.

### Privacy and governance
- Scoped tenant and organization authorization tests for every endpoint.
- Privacy retention, data-subject requests, export controls and non-production
  masking.
- Documented incident response, backup restoration and disaster recovery.
- Accessibility conformance evidence (WCAG 2.2 AA) and an accessibility
  statement.

## HRIS considerations

Employee extracts contain personal information. Production SFTP accounts must
use key authentication and least privilege. Inbound files should use controlled
directories, checksums, encryption or signatures where required, malware
scanning, retention limits and restricted operator access.

The pipeline validates required fields, controlled values, dates and manager
references, but it is not a substitute for source-system controls. Treat the
HRIS as authoritative and reconcile rather than overwrite blindly. The browser
client stores the reviewed dry-run snapshot and disables **Apply** if the file
or options change before confirmation.

## Responsible use

The sample employee records are fictional. Do not replace them with real
employee data in an uncontrolled environment. The pilot should not be exposed
directly to the public internet.
