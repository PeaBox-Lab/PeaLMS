# Product Roadmap

This roadmap is a living plan. Each release is cumulative: existing behaviour is
preserved, schema changes ship with migrations, and every release updates the
changelog, release notes, security guidance and this document.

## How to read this roadmap

- **Shipped** means the capability exists in the tagged release.
- **Next** is the committed scope for the following release.
- **Candidate** is directionally agreed but may move.
- Priorities are ordered by *risk reduction first, learner value second, scale
  third*. A capability that protects people data or makes compliance evidence
  trustworthy outranks a feature that only looks good in a demo.

## Current state — v0.9.0

- Enterprise controls from v0.2.0: migrations, manager scoping, assignment
  lifecycle, certification cycles, notifications, reporting and HRIS import.
- Learning delivery from v0.3.0: modules, lessons, uploaded video, YouTube,
  links, quizzes, attempts and automatic completion.
- Engagement from v0.4.0: cohorts, learning paths, gradebook, verifiable badges
  and certificates, course discussions and role-native views.
- Pilot foundation from v0.5.0: signed proxy identity, durable job ledger and
  worker, SMTP outbox delivery with dead-letter evidence and an operations view.
- Skills and mastery from v0.6.0 (see `docs/AUDIT.md`): skills taxonomy with
  evidence-derived proficiency, gap analysis with recommendations, team gap
  aggregation, spaced-retrieval review schedules, an author-time accessibility
  publish gate, and a hash-chained audit log with verification/export.
- Audit-fix pass in v0.6.0: cohort negative policy operators, stale-job
  reclaim with lease fencing, atomic notification claiming, persisted proxy
  replay nonces, secret-length and CIDR validation, enrolment guards on
  progress/quiz evidence, draft-course assignment guard, next-cycle policy
  application, HRIS privileged-role preservation, bounded due-date extension.
- Offline prerequisites from v0.7.0: dedicated media signing key with
  actor-bound media URLs, signed declarative course packages with idempotent
  import, idempotent sync ledger (client event IDs), quiz attempt snapshots
  with client IDs, and a hash-chained gradebook evidence export.
- Integrations and browser offline from v0.8.0: service-account API keys
  (hashed, expiring, rotatable), an xAPI-lite statement store with automatic
  emission on completions/quiz attempts, an app-shell service worker, and a
  persistent browser sync queue replaying through the v0.7.0 ledger.
- Provisioning and package maturity from v0.9.0: SCIM 2.0 user provisioning,
  checksum-verified embedded media in course packages, update-mode package
  imports for newer course versions, and Background Sync wake-ups for the
  offline queue. No new schema (still v9).
- Session revocation, fingerprint binding, loopback-only demo sessions,
  streaming media validation and RFC-correct media ranges.
- Strict CSP with no inline handlers or styles and no third-party runtime
  dependencies.
- 220 automated tests.

## Market study — what we copy and what we refuse

Reviewed against Moodle, Canvas, TalentLMS, Docebo, Coursera, Blackboard and
Udemy using 2026 sources.

### Copy

- Canvas: explicit module requirements and a SpeedGrader-style evidence view.
- TalentLMS/Docebo: rule-based enrolment with cohort/attribute policies.
- Coursera: stackable, verifiable credentials tied to real completion evidence.
- Blackboard: one "+" authoring entry point instead of scattered tools.
- Udemy: a role-native next-best-action dashboard instead of a generic admin grid.

### Refuse

- Moodle settings sprawl and plugin marketplaces as the default extension model.
- Canvas-style arbitrary HTML/WYSIWYG and third-party CDN scripts under CSP.
- Tier gating that hides basic learning from smaller organisations.
- Passive-video-only completion with no retrieval practice or evidence.
- Surveillance-style productivity scoring.

## Ten differentiators for a better Moodle

1. **Strict CSP by construction.** No inline handlers, inline styles or CDN code.
2. **One SQLite/file codebase.** Self-hostable without a service mesh.
3. **Git-friendly course packages.** Modules and lessons are structured data,
   ready to export as declarative packs.
4. **Replayable gradebook.** Grades derive from assignments and attempts with an
   audit trail, not self-reported scores.
5. **Mastery paths and spaced retrieval.** Shipped in v0.6.0: quiz attempts
   schedule reviews on a 3/7/21/60/120-day ladder; proficiency derives from
   course evidence, never self-report.
6. **Author-time accessibility gate.** Shipped in v0.6.0: publishing is blocked
   until media lessons carry a transcript/alternative text and thumbnails
   carry alt text.
7. **Role-native home.** Learner, instructor, manager, admin and auditor see
   different, purposeful views.
8. **Privacy-first zero outbound network.** YouTube is opt-in and framed from a
   privacy-enhanced origin; everything else stays local.
9. **Offline static course packs with signed sync.** Planned for low-connectivity
   learners.
10. **Simple roles, tenant isolation planned, CSS-only branding.** One tenant
    today (manager-subtree scoping); tenant context is sequenced below before
    delegated administration. No plugin architecture required to customise the
    experience.

## v0.5.0 — Enterprise identity and scale (shipped pilot slice)

Goal: make v0.4.0 safe to pilot with real people data and multiple teams.

### Shipped in v0.5.0

- **Signed proxy identity pilot.** An authenticating reverse proxy can assert a
  short HMAC-signed identity. PeaLMS verifies trusted source networks, freshness,
  replay nonces and a server-side group-to-role map. No endpoint accepts a
  client-supplied role; demo impersonation controls are hidden in proxy mode.
- **Scheduled worker.** Durable job ledger with atomic claims, bounded retries,
  backoff, event history and manual retry of failed jobs. `python -m lms.worker`
  supports cron or a long-running process.
- **SMTP outbox delivery.** Optional SMTP mirror with per-attempt evidence and
  dead-lettering after the retry budget. The in-app inbox remains authoritative.
- **Operations evidence.** Admins and auditors can inspect jobs, retries, job
  events and delivery attempts from one view.

### Carried forward to later increments

- **Full OIDC/SAML relying party.** Provider discovery, key rotation, logout and
  MFA remain the identity provider's responsibility in this signed-header pilot.
- **Cookie/session hardening** if browser sessions replace bearer tokens:
  secure, HttpOnly, SameSite cookies, CSRF tokens, origin checks and refresh
  rotation.
- **PostgreSQL repository abstraction.** Connection pooling, read replicas and
  point-in-time recovery while keeping SQLite for local development.
- **Tenant and legal-entity context.** Tenant id on every entity, query, cache
  key, export and audit event; cross-tenant access tests.
- **Delegated administration.** Scoped admin roles per business unit, department
  or manager subtree with an explicit grant/revoke audit trail.
- **Shared rate limiting and quotas** for multi-replica deployments.
- **Accessibility regression pass.** Automated checks plus a manual keyboard and
  screen-reader checklist for every view.

## v0.6.0 — Skills, mastery and trustworthy evidence (shipped)

Goal: connect learning to capability, with evidence an auditor can replay.

### Shipped in v0.6.0

- Skills taxonomy, proficiency levels (0–5) and course-to-skill mapping with
  target levels. Completing a mapped course raises proficiency to the target;
  manual/instructor assessments record provenance and are never downgraded by
  course completion.
- Gap analysis per learner (targets from assigned courses) with explainable
  recommended next courses, plus team gap aggregation for manager coaching
  conversations. No productivity scoring.
- Spaced retrieval: quiz attempts schedule reviews (3/7/21/60/120-day ladder,
  failures reset to 1 day) with a due-reviews queue.
- Author-time accessibility gate on the publish transition: media lessons need
  a transcript or alternative text; thumbnails need alt text. Advisory report
  endpoint and course-view surfacing. (Automated contrast checking deferred —
  there is no colour-token model to check against yet.)
- Hash-chained audit log (SHA-256 `prev_hash`/`entry_hash`, genesis backfill in
  migration 7) with `/audit/verify` and `/audit/export`.
- The audit-fix pass documented in `docs/AUDIT.md` (17 findings).

### Carried forward

- **Offline course packs** moved to v0.7.0: they need per-user media access
  control (signed URLs are unbound capability links today), a dedicated
  signing key, declarative course packages, and an idempotent sync protocol.
- **Question/attempt snapshots** for fully replayable grade evidence (v0.6.0
  cycle-scopes evidence; editing a question after attempts still rewrites
  stored answer meaning).
- **Role/job-family skill requirements** (`job_family`/`job_code` targets) —
  gap targets currently derive from assigned courses only.

## v0.7.0 — Packages, offline sync and replayable evidence (shipped slice)

Goal: support learners without reliable network access, on server
prerequisites that are safe to build on.

### Shipped in v0.7.0

- Dedicated media signing key (`LMS_MEDIA_SIGNING_SECRET`, session-secret
  fallback) and actor-bound media URLs (cross-user presentation rejected
  when a session is present).
- Declarative, versioned course packages: signed JSON manifests with
  content hashes; export/verify/import APIs and catalog/course UI. Imports
  land as drafts, never overwrite, and are idempotent by content hash.
  Media is referenced by checksum (binaries are not embedded).
- Idempotent sync ledger: `client_event_id` on progress/quiz events applied
  at most once (single + batch APIs); quiz attempts accept client IDs.
- Question/attempt snapshots: attempts store the questions as answered.
- Hash-chained gradebook evidence export with audit verification verdict.

### Carried forward to v0.8.0

- Browser-side offline experience: service worker, local queue, pack
  downloads for learners (server primitives shipped; client is not).
- Media binary embedding/inline transfer in packages (checksum re-link only
  today), and package *update* semantics for existing courses.
- Full per-user media enforcement for anonymous loads (requires cookie
  sessions or a media proxy; see v0.5 carried-forward hardening).

## v0.8.0 — Integrations and browser offline (shipped)

### Shipped in v0.8.0

- Service-account API keys with hashed storage, expiry, rotation, revocation
  and usage accounting; authenticated over HTTP via `X-API-Key`.
- xAPI-lite statement store (idempotent by UUID, actor-scoped reads/writes)
  with automatic emission for assignment completions and quiz attempts.
- Browser offline layer: app-shell service worker, persistent sync queue for
  progress/quiz actions (header badge, replay on boot/reconnect through the
  v0.7.0 sync ledger), client attempt IDs on direct submissions.

### Carried forward to v0.9.0

- Full LRS conformance (attachments, forwarding, agent profiles), SCORM
  launch/tracking in a sandboxed origin, LTI 1.3, SCIM/HRIS connectors,
  package update semantics + embedded media transfer, background-sync
  guarantees while the tab is closed.

## v0.9.0 — Provisioning and package maturity (shipped)

### Shipped in v0.9.0

- SCIM 2.0 user provisioning subset: list/filter/pagination, get, create,
  PUT replace, JSON Patch subset, `.search`, deprovisioning — with standard
  schemas/errors, authenticated by session or API key.
- Package media embedding: files within budget travel base64-encoded and
  are checksum-verified + re-stored via validated uploads on import.
- Package update-import: strictly-newer course versions replace curriculum
  transactionally and land as drafts; identical pack files deduplicate.
- Background Sync: service worker `pealms-sync` tag wakes open pages to
  flush the offline queue (registration on enqueue).

### Carried forward to v1.0.0

- Full LRS conformance (attachments, forwarding, agent profiles), Groups and
  discovery for SCIM, SCORM sandboxed launch, LTI 1.3.
- SCORM 1.2/2004 launch and attempt tracking in a sandboxed origin.
- xAPI statements and an LRS bridge.
- LTI 1.3 tool launch and deep linking.
- HRIS connectors beyond CSV/SCIM: Workday, SuccessFactors.
- Virtual classroom connectors with attendance sync.
- Report builder and governed BI datasets.
- Service accounts and API keys with scoped permissions and rotation.
- Localization with externalized strings and right-to-left layout.

## v1.0.0 — Production enterprise release

Goal: certifiable, supportable and resilient.

- High availability, disaster recovery and published service objectives.
- WCAG 2.2 AA conformance evidence and an accessibility statement.
- Security and privacy certification readiness (ISO 27001 / SOC 2 evidence).
- Global localization and data-residency options.
- Audited upgrade, backup, restore and support processes.
- Documented deprecation policy and long-term support window.

## Beyond 1.0 — Governed AI

AI is optional, human-reviewed and gated on data governance.

- Course and assessment drafting with reviewer approval and provenance.
- Grounded conversational discovery over approved content only.
- Administrator assistance for exception triage and safe draft generation.
- Skills inference and risk analytics only after privacy review, bias testing
  and explicit opt-in.

## Sequencing and dependencies

1. Identity and transport hardening (v0.5.0 pilot slice, then the full federated
   relying party) must precede real employee data.
2. Tenant context must land before delegated administration and cross-entity
   reporting.
3. Content packages, per-user media access controls and a dedicated signing
   key precede offline sync and SCORM (server prerequisites shipped in
   v0.7.0; browser offline client and SCORM follow in v0.8.0).
4. Search, events and analytics depend on a stable domain model and audit
   contract.
5. Formal conformance evidence comes after the accessibility and operational
   gates are enforced in CI.

## Explicit non-goals

- Building a general-purpose video conferencing or authoring suite.
- Replacing the HRIS as the system of record for employment attributes.
- Surveillance-style productivity scoring of learners.
- Shipping AI features that cannot explain their sources or be turned off.
