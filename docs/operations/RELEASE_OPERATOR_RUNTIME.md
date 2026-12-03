# Protected release-operator adapter

## 2026-12-03 External AI Item intake / source 0113

Context/admission 1.38 admits the same four-wheel closure at `20261203_0113`.
The only new live upgrade callback accepts the exact `20261130_0112` head;
an already-0113 replay and the verify callback are read-only. Installed components
must agree on the pinned migration and the Catalog runtime's single new sequence grant.
Historical contexts and callbacks retain their earlier meanings. Use a compatible
package rollback without dropping registered Item provenance or restarting INDEX/GPU.

## 2026-11-30 Kakao retained manual window / source 0112

Context/admission 1.37 selects the same four-wheel closure at `20261130_0112`.
The protected upgrade accepts the recorded 0105 predecessor through 0106–0112;
at 0112 an upgrade replay is read-only. Older callbacks and contexts retain
their exact pins. DDL/role reconciliation and matching Catalog, API and Web packages
precede activation of `EOM_KAKAO_MANUAL_WINDOW_RETENTION=ENABLED`. This switch does not
enable whole-channel collection. Keep existing INDEX/QUERY and worker packages pinned.
Once retained-window history exists, 0112 refuses downgrade; deactivate new window
creation and use schema-compatible recovery, without removing historical leases or windows.

## 2026-11-29 Kakao periodic inspection and recovery successor / source 0111

Context/admission 1.36 extends the existing four-wheel closure. Its sole upgrade
is `MIGRATION_UPGRADE_0111_FROM_0105` (`20261126_0105` → `20261129_0111`) through
the reviewed 0106–0111 chain. `MIGRATION_VERIFY_0111` and an already-0111 replay
are read-only. Intermediate, earlier and unknown heads are refused. Older contexts,
receipts and callbacks remain byte-for-byte compatible.

The design boundary below applies unchanged: the reviewed commit/tree/archive and
wheel member hashes are canonical; the small immutable context and fixed callback
key only select a previously admitted release. No new runtime dependency, queue,
pointer store, migration framework, privilege target or scheduler activation is
introduced. Alembic and the existing role reconcilers still own the transaction and
grants. A timeout remains unknown until exact read-only verification. Recovery
keeps history on 0111 with compatible packages and the existing collection mode;
do not drop the new tables or substitute an arbitrary predecessor.

Keep deployment and provider activation separate. The initial compatible release
must preserve the existing one-room mode and all existing report/PDF and numerical
runtime pins. Do not supply periodic approval pins or activate a provider adapter
until the real administrator's scopes and end conditions have been verified.
This source revision is not evidence of a production upgrade or provider access.

## 2026-11-26 Kakao roster and student archive successor / source 0105

Context/admission 1.35 pins `20261126_0105` to the existing four-wheel closure.
The only new upgrade is `MIGRATION_UPGRADE_0105_FROM_0099`, an exact
`20261123_0099` → `20261126_0105` transition through committed migrations 0100–0105.
`MIGRATION_VERIFY_0105` and an already-0105 upgrade replay are read-only. Intermediate,
older and unknown heads are not admissible upgrade origins. Older context schemas and
callbacks remain immutable.

The eleven-point boundary below applies: reviewed Git/archive/runtime and wheel hashes
are the canonical identities and pointers, closed callback selection is O(1), and
existing bounded admission owns validation. The existing Alembic owner and Catalog
runtime role reconciler own DDL and role grants, independently of Web and workers. No
new service, queue, access policy or privileged interpreter path is introduced. Report
and archive activation remains separate; schema changes do not grant real users `Q&A`,
switch on collection, publish a preset, or restart numerical jobs. Unknown state is
observed before retry. Recovery retains private history at 0105 with compatible
packages and feature switches; it does not drop the new tables or rerun failed jobs.
Direct Alembic from a mutable checkout would bypass the existing source and wheel pins.

## 2026-11-16 Kakao durable content successor / source 0087

Context/admission 1.27 pins 0087 and the existing four-wheel closure. The closed
0084→0087 callback applies question/packet/export migrations through the existing
transactional Alembic owner; already-0087 replay is read-only. Other predecessors
are rejected. Historical 1.26/0084 schema and callbacks retain their exact meaning.

This extends the same eleven-point boundary below: immutable Git/wheel/context
identity, verified source pointers, constant-time callback lookup and existing
role owners; no new privileged service, queue, dependency or migration mechanism.
Catalog gains only the new owner tables and mutable head/attempt columns. Runtime
rollback retains new private history and requires a schema-0087-compatible release.
Source/disposable tests are not actual deployment, renderer activation, remote login
or Kakao collection evidence. Actual release and user-path results belong in the
Kakao implementation checkpoint. Existing numerical pins remain unchanged.

## 2026-11-16 Kakao partial deployment / source 0084

The user requested deployment before completing collection/question/export integration.
Context/admission 1.26 pins source schema 0084 and the same four-wheel closure as 1.25.
Exact closed upgrade callbacks accept 0079 or 0083, never an arbitrary head; verify/replay
at 0084 is read-only. Historical 1.25/0083 bytes and meaning remain unchanged.

This is the existing eleven-point boundary: operator responsibility and canonical
Git/archive/wheel sources, immutable identities and verified pointers are unchanged.
Access is fixed enum/key lookup, O(1) callback selection plus existing bounded tree
admission, with no table/queue/cache/dependency added. Alembic retains its transaction;
the existing Catalog role owner grants SELECT/INSERT on the three source tables and
column-only UPDATE on source head/command, never revisions. Dependency direction and
owner interfaces stay unchanged. Timeout/unknown state requires observation, not retry.
Direct mutable-checkout Alembic would be shorter but bypasses this installed boundary.

This release must keep manual runtime, remote transport and collection disabled.
Prepared browser/PDF prefixes are not installed/activated by the partial API/Web release.
New private history must not be removed by rollback; restore a schema-0084-compatible
release set or keep the feature disabled. Existing numerical runs/pins are preserved.

The first actual startup exposed an IAM composition conflict: Kakao's column-only
session liveness SELECT was granted correctly, but the older search-fence inspection
forbade every session column. Identity now owns one five-column metadata allowlist,
reused by Catalog grants and the read-only inspector. Full-table SELECT, other
session columns, credentials/tokens and all IAM writes remain forbidden. The fixed
SQL function/body/ACL and actual operator/source policy are unchanged. This is not
permission to disable inspection or substitute an actor. QUERY and Catalog must
both select the compatible successor; the numerical workers/bundles stay pinned.

## 2026-11-09 Excel content-planning successor

Context/admission 1.22 pins `20261109_0076`, including the additive 0075 tables.
`MIGRATION_UPGRADE_0076_FROM_0074` accepts the exact live predecessor 0074;
`MIGRATION_UPGRADE_0076` supports an already applied 0075. Both use the existing
transactional Alembic owner, and `MIGRATION_VERIFY_0076` is read-only. Already-0076
replay does not reapply DDL. Old schema/callback bytes retain their meaning.
The eleven boundary decisions below are unchanged; no new release service or
privileged command surface is introduced. Migration rollback is forbidden once
new content/scope history exists; roll back compatible wheels while retaining DDL.
API gets read-only content membership tables. Catalog owns writes and only mutable
edition/product heads get UPDATE; snapshots/receipts/print facts remain insert-only.
Installed acceptance and production activation are separate evidence.
The 91a14bb6 API/platform set and 8677b4ef Web were deployed using this operator
on 2026-11-09. Exact DDL 0074→0076, role reconciliation and installed records
passed; INDEX kept its running process/configuration. The b900-based schema76
fallback 6b3c77d7 was prepared for a pre-exposure failure only. It is not a safe
way to hide new Excel history after users start writing it. See the
[Excel checkpoint](EXCEL_CONTENT_PLACEMENT_IMPLEMENTATION_2026-11-09.md)
for actual user-path acceptance, separately from service readiness.

## 2026-11-06 material-learning successor

`release-operator-context/1.21` and its admission receipt pin migration
`20261105_0074`. The two new closed callbacks are `MIGRATION_VERIFY_0074` and
`MIGRATION_UPGRADE_0074`; only the exact predecessor `20261105_0073` may upgrade,
and an already applied 0074 is an idempotent read-only replay. A predecessor
context/callback cannot be relabeled as 0074. Released schema bytes are unchanged.

This reuses the eleven-point boundary below: canonical Git/archive/wheel hashes,
immutable context/receipt, fixed enum lookup, existing Alembic transaction and
existing role bootstrap owners. It adds no registry, queue, runtime service or
dependency. Lookup and three-wheel validation costs are unchanged. Unknown heads,
changed files and unsuccessful migrations fail before receipt acceptance; no
automatic downgrade, direct row repair or worker privilege expansion is allowed.
Calling Alembic directly from a mutable checkout would be shorter but bypass the
already installed protected operator boundary. The production release manifest
must distinguish source admission, DDL application and actual feature activation.
After material records or new capacity policies exist, a wheel rollback is not
permission to drop their 0074 schema; preserve that additive history.

Status as of 2026-10-10 16:12 UTC: source and synthetic/source validation completed;
the protected operator adapter and compatible shared release were exercised for
`ad3ed8caf43f3a4ece5abce25b9b59801451803e`. Exact migration 0051, all seven closed
callbacks, API readiness and restoration of eight services passed. This is not
authenticated corpus, embedding, pair-comparison or human-quality acceptance.
This removable adapter covers the exact `20261010_0051` release migration, existing
runtime-role reconciliation and fixed API isolation verification. It is not a worker runtime, a new migration engine, or a
permission grant. Build-only release behavior remains unchanged.

## Required design (eleven points)

1. **Responsibility/boundary.** A reviewed, root-owned shell launcher verifies the
   interpreter before its first instruction. A small Python adapter then invokes only
   the existing Alembic and role-bootstrap callbacks. Neither the API service nor a
   worker gains database/NAS privileges through this adapter.
2. **Canonical source.** Independently reviewed Git commit/tree/archive bytes, the three
   release wheels, and their root-private source/package staging are authoritative.
   A developer checkout, ambient Python, a version string, and `PYTHONPATH` are not.
3. **Identity/revision.** The frozen local context keeps source commit, Git tree,
   archive hash, filesystem tree hashes and wheel hashes separate. This operation
   admits only migration `20261010_0051`, not an implicit future `head`.
4. **Pointers/checks.** Context, launcher, helper, interpreter and staged paths are
   exact absolute references. Check root-owned non-writable ancestors, regular
   single-link files, no escaping links, hashes, bounded JSON and file identities.
   Root-only admission creates a small receipt; its reuse is not an ACL token.
5. **Access patterns.** One sequential tree admission, keyed fixed callback lookup,
   three keyed wheel lookups and exact identity checks. No queue or registry exists.
6. **Structures/indexes.** Frozen dataclasses and a closed callback enum represent
   the local invocation. A sorted tree digest and sets protect deterministic ordering
   and duplicate rejection. No new database table/index is needed.
7. **Complexity/scale.** Initial admission is O(B+N), hashing immutable runtime/source
   bytes once. Subsequent callbacks perform O(N) ownership/mode/link checks plus
   bounded context/receipt and installed RECORD checks, not seven O(B) runtime hashes.
   This avoids repeating the measured approximately 79-second runtime fingerprint.
   GNU `find` checks UID/type/mode/link-count in one native traversal; regular
   members do not fork multiple `stat` processes. Only the much smaller symlink
   set needs individual containment resolution. The obvious process-count
   improvement is O(1+L) metadata processes instead of O(N) subprocesses, without
   a new cache or a weaker file predicate.
8. **Transaction/concurrency.** Alembic retains its existing PostgreSQL transaction.
   A release window must first classify/drain real jobs, commands and leases through
   supported owner projections. This adapter does not stop services or override BUSY.
   Role bootstrap retains its existing transaction/idempotency and secret ownership.
9. **Dependency/ownership.** `deploy_release.sh`/`migrate_release.sh` call the operator
   adapter. It calls unchanged public Alembic and reviewed bootstrap scripts. The
   protected interpreter is an explicit operator choice, not a mandatory embedding
   dependency. API/contract/platform wheel payloads are staged, not installed into
   the CPU prefix. Catalog/HWPX bootstrap source roots derive from their own script
   locations so an exact private copy cannot reopen `/home/eom/EOM` imports.
10. **Failures/retry.** Wrong UID, missing context/admission, changed identities,
    symlink/hash/schema drift or an unsupported callback fails closed before a
    privileged callback. No automatic retry/downgrade, secret copying, permission
    expansion or arbitrary command is supported. A failed migration is not a
    successful receipt. Historical records survive rollback.
11. **Simpler alternative.** The old root wrapper executes a developer-owned API
    interpreter and source `PYTHONPATH`, even for verification. Merely checking Git
    clean status or chowning old inodes does not close that execution boundary.
    Reusing an already admitted protected snapshot and exact private release stage
    is smaller than a new service/framework or a broad API-runtime ownership change.

## Closed invocation surface

Callbacks are `MIGRATION_VERIFY`, `MIGRATION_UPGRADE_0051`, `API_ROLE_BOOTSTRAP`,
`CATALOG_ROLE_RECONCILE`, `HWPX_ROLE_RECONCILE`, `PDF_RUNTIME_VERIFY`, and
`API_ISOLATION_VERIFY`.
Only `ADMIT` may hash/publish the operator receipt. No callback accepts a command,
actor, database URL, secret filename, migration revision or arbitrary source root.

The root operator first copies the reviewed launcher/helper into a protected
libexec directory, verifies their independently reviewed SHA values, stages the
exact release source and extracted wheels in a root-private directory, and admits
the protected interpreter/context once. The runtime snapshot must have been copied
onto fresh root-controlled inodes; changing ownership of developer-held inodes is
not snapshot publication. The adapter neither creates that runtime nor changes
global account/runtime ownership.

Install and standalone verify require explicit `EOM_RELEASE_OPERATOR_*` settings
for the protected launcher, interpreter prefix, context and their reviewed hashes.
Build-only does not inspect these settings. Credentials remain in the existing
fixed protected PostgreSQL/API/Catalog/HWPX configuration files; they are not put
in context, receipt, arguments, stdout, or the release record.

The exact local layout is:

```text
protected-libexec/
  release_operator_runtime.sh
  release_operator_runtime.py
  release_operator_context.schema.json
root-private-stage/
  operator-context.json
  operator-admission.json       # created once by ADMIT, O_EXCL, mode 0600
  source.tar                   # exact reviewed Git archive
  source/                      # exact extracted Git archive, no links
  dist/                        # exact platform / API-contracts / API wheels
  site-packages/               # raw extracted wheel bytes, including unchanged RECORD
```

Do not use `pip --target` for the small private wheel payload: its RECORD rewrite
and generated files would fail exact wheel/source closure. Wheels remain separate
from the protected interpreter. Admission compares source files to the exact tar
and package files to the exact wheel bytes; an independently hashed but different
extraction is not sufficient. Zero-byte Python/package files are valid data.

The explicit presentation options are `EOM_RELEASE_OPERATOR_LAUNCHER`,
`EOM_RELEASE_OPERATOR_RUNTIME_PREFIX`, `EOM_RELEASE_OPERATOR_RUNTIME_SHA256`,
`EOM_RELEASE_OPERATOR_CONTEXT`, `EOM_RELEASE_OPERATOR_CONTEXT_SHA256`,
`EOM_RELEASE_OPERATOR_LAUNCHER_SHA256`, and `EOM_RELEASE_OPERATOR_HELPER_SHA256`.
The context is `release-operator-context/1.0` and its reviewed JSON Schema is hash
bound into the helper. The body contains source commit/tree/archive/source-tree
hashes, interpreter prefix/tree hash and the three wheel filename/hash pins, never
secrets. The receipt contains exact context/interpreter file identities and hashes.

The reviewed, protected shell has the closed local invocation:

```text
/usr/bin/env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin TZ=UTC LANG=C.UTF-8
  /usr/bin/bash <protected-launcher> ADMIT <prefix> <runtime-sha> <context>
  <context-sha> <launcher-sha> <helper-sha> ADMIT <commit>
/usr/bin/env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin TZ=UTC LANG=C.UTF-8
  /usr/bin/bash <protected-launcher> EXECUTE <prefix> <runtime-sha> <context>
  <context-sha> <launcher-sha> <helper-sha> <fixed-callback> <commit>
```

Before invoking it as root, independently check the launcher bytes, ownership and
ancestors: its self-check alone cannot protect code already executed by Bash.
The normal unprivileged release library checks this before noninteractive sudo.
Use a clean environment before starting Bash; clearing `BASH_ENV` inside an
already executing script is too late to protect its first instruction.
The standalone migration wrapper rejects root before Git or sourced code. Run
that presentation preflight unprivileged; it makes one noninteractive sudo call
to the checked protected launcher. A root operator calls the protected launcher
directly. Copying only the wrapper would not protect its mutable checkout Git
configuration or sourced library. PostgreSQL file metadata and database owner
checks run only inside the protected root callback. Legacy Git preflight is not
an immutable source admission.

`PDF_RUNTIME_VERIFY` imports PyMuPDF only from the admitted protected interpreter.
It compares its `pymupdf` and native `_extra` member bytes to the existing fixed API
files using bounded nofollow FDs, root:root/single-link checks, name and parent
epoch checks. Text files remain exactly 0644. Only the fixed CPython 3.12 member
`lib/python3.12/site-packages/pymupdf/_extra.so` may be 0644 or the distribution's
standard non-writable 0755; other executable names, writable modes, aliases and
links remain rejected. The identical API/CPU native bytes are still checked; this
does not execute the API file or change installed ownership/modes. Existing
developer-owned API parents are not changed. This is a
data-only equivalence check, not privileged execution or ownership admission of
the legacy API interpreter.

`API_ISOLATION_VERIFY` closes the existing default deploy's last root invocation
of the developer-owned API Python entry point. It calls the already public
`eom_api.runtime_isolation_verifier.verify_runtime_isolation()` from the admitted
interpreter and exact staged API wheel. The unchanged verifier owns its pidfd,
fixed service/namespace identity, probe inventory and result validation. Its fixed
child enters the pinned mount namespace and drops UID, GID and capabilities with
`setpriv` before executing the API interpreter. The callback accepts no service,
PID, child command or probe override, does not read PostgreSQL configuration, and
does not treat the protected parent's UID as the service's access permission.
Any verifier exception or invalid return becomes a bounded fail-closed code.
This adds one closed callback, not a new verifier or supervisor. Installing the
legacy standalone shell remains compatible, but default deployment no longer
executes that shell's mutable interpreter as root.

Callbacks have a 180-second process limit (TERM, ten seconds before KILL). Fixed
libpq limits apply to every callback connection: connect 15 seconds, DDL lock five
seconds and statement 120 seconds. The unchanged native Alembic environment opens
its own connection, so `PGOPTIONS` propagates these nonpersistent settings rather
than pretending an unused Config connection attribute changes that environment.
A timeout prints `RELEASE_OPERATOR_TIMEOUT_STATE_UNKNOWN`: inspect the actual
supported state before any retry. Only bounded allowlisted operator error codes
are printed; native exception text, uncontrolled callback output and tracebacks
are not. The API bootstrap child uses clean environment and protected source cwd,
safe path/no user site/no bytecode, and a 150-second child limit. The existing
bootstrap replaces Bash with its DB Python using `exec`, preserving the PID;
there is no nested timeout process group. Its final status print moves unchanged
into Python. The outer timeout and child remain in the same process group, so a
long preflight cannot let a separate inner group outlive the outer deadline.
Timeout cannot be misreported as a normal rejection or silently retried.

## Deployment and rollback limits

The existing default deploy does not drain jobs before its in-place shared-package
replacement. Its preserve-runner option requires an already stopped runner and
installs a persistent hold; it is not automatic stop authorization. An operator
must preserve active job/lease evidence and establish the release window first.

Migration 0051 extends only the existing Workflow stage CHECK. It retains old
values/history, but PostgreSQL DDL needs an exclusive table lock and old installed
packages can fail exact-head readiness after the upgrade. Pin the compatible
release set and bound the transition window. Do not blindly downgrade once an
`INFERENCE_TRANSFER` history exists. Existing rollback policy retains the new
compatible schema/platform and withdraws the entry point when necessary.

No source test, admission receipt or migration PASS is evidence of live model
quality, human transfer quality, authenticated API activation or a complete release.

This patch does not assert that every historical privileged shell/metadata helper
in the release script has been redesigned. The root-private launcher is the new
boundary for these seven callbacks only; existing release checks and service
installation still need their established reviewed operator execution context.

### Web offline closure handoff (source implementation, not activation evidence)

The current Web installer must run from the protected exact source snapshot above.
Copying `install_release.sh` alone is insufficient: preserve the original relative
locations of `scripts/web_gui/install_release.sh`, `scripts/web_gui/wheel_closure.py`
and `infra/conda/eom-web.requirements.lock`. Use fresh root-controlled inodes, not
ownership changes on files still held by the developer. Independently verify the
installer SHA and its protected ancestors **before** starting Bash in a clean environment.
Its helper and pin-lock are verified again before helper execution.

The clean unprivileged Web build prints the commit, Web wheel SHA, whole closure SHA,
installer SHA, helper SHA and pin-lock SHA. Retain those independent reviewed values
with the existing compatible-release record. The command now takes six arguments:

```text
/usr/bin/bash <protected-source>/scripts/web_gui/install_release.sh \
  <web-wheel> <web-sha256> <commit> <closure-sha256> <helper-sha256> <pins-sha256>
```

`web-wheel` remains within the fixed `/tmp/eom-web-gui-build/.../dist/` build directory.
The installer copies every hash-pinned wheel and standard pip requirements lock into
a fresh root-private directory, resolves and imports them in an empty offline venv,
then installs the identical closure into Web with no network or `--no-deps` bypass.
No service restart is implicit. Use the existing approved release window, installed
record and compatible rollback procedure. Preserve prior package/wheel evidence;
do not retry a failed in-place install without first observing its actual state.

## Recorded operational application

The 2026-10-10 release completed at 16:07:55 UTC for commit
`ad3ed8caf43f3a4ece5abce25b9b59801451803e`, Git tree
`a974e0754aaa8125cf8d481eda7d3c5cdc29b794`. Fresh admission used
`/var/lib/eom-release-operator-stage.ad3ed8ca-CJ7YAJ`, context SHA-256
`3cb2b8e14aa0d6b0e5074ffa77de68a5c8469193bc9e37870f812f9df3ee833d`, and source
snapshot SHA-256 `d805c8330f4ff368c6f47b44452d14d5359a49901abc782197c418bec100b4b7`.
The protected runtime retained its admitted byte-tree SHA-256
`d0dcd26e841ef583ead382b19269f559a3263a35ce809d34c6308bfe0399ed73`; no mutable API
interpreter was executed as root for these callbacks.

The normal deploy rebuilt the same source commit in a separate `BrDlZ9` build.
Its raw wheel SHA values therefore differ from the initially admitted `CJ7YAJ`
stage. Do not replace the admission context with installed-wheel hashes or claim
the two raw ZIP revisions are identical. The canonical installed set is recorded
in `/var/lib/eom-api/deployments/ad3ed8caf43f3a4ece5abce25b9b59801451803e.json`.
Full hashes, preserved prior admission/failure evidence and remaining gates are in
the [live acceptance record](../architecture/ITEM_INFERENCE_TRANSFER_LIVE_ACCEPTANCE.md).

The final observation at approximately 16:10–16:11 UTC had eight related services
active, enabled and with positive PIDs, plus the general-chat nonsecret runtime pin aligned to `ad3ed8ca`
and its dedicated slot READY. No actual `guiadmin` authentication/corpus read,
CPU forward, selected-pair submission or explicit comparison-control PREPARE/RELEASE
had yet been performed at this observation. These remain separate opt-in gates.
