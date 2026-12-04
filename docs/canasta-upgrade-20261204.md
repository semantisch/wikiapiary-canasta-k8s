# WikiApiary Canasta upgrade assessment, 4 December 2026

Status: migration authorized for exactly **5.0.0-rc.2**. Production remains on
3.5.34 during the isolated restore and compatibility rehearsal. The RC image is
running in staging. Production promotion depends on the validation below.

Preparation completed on 4 December:

- Allocated a separate 300 GiB retained persistent volume for the full database
  restore, without consuming the production host's remaining 44 GiB.
- Captured production Kubernetes configuration in encrypted off-server snapshot
  `78159dadd498cf1ffe3cc431ab2ea0610bbeadaa06d3b728bf251b4b5b1b56d6`.
- Backed up the shared files off-server in snapshot
  `980be2ca2e2733e910db72606ecca753504d5202704720b024f0e07682eff496`.
- Started a hot physical backup of the approximately 171 GiB database directory.
  The restore rehearsal reads back the independently stored encrypted backup,
  compares the complete archive checksum and prepares MariaDB's redo before boot.
- Blocked staging egress to production and external SMTP. Connection probes
  confirmed that both destinations are unreachable.
- Parameterized PHP configuration mounts for 8.4 and preserved request time limits
  and the disabled session upload-progress setting.
- Fixed the custom skin's removed global `Linker` class reference. The namespaced
  API remains supported by both the previous and candidate MediaWiki versions.
- Pinned REL1_47 revisions of Translate, CSS and SemanticRating. Translate's
  separate runtime dependencies are locked and its Composer audit has no findings.
- Identified that the bundled CirrusSearch requires OpenSearch. Added a private
  OpenSearch 3.10.1 service with independent persistent storage. The existing
  Elasticsearch service and index are retained for rollback.

## Rehearsal findings and migration safeguards

The full physical backup was restored and prepared independently on the new
400 GiB production volume. A subsequent incremental backup was also uploaded,
read back with a complete SHA-256 comparison, and applied successfully to the
unopened candidate. The original database remains the live source until the
final checkpoint. Migration logs and exit receipts are durable files, and
completion requires a successful Kubernetes Job. An interrupted exec connection
is not completion evidence.

The default search engine is `SearchMySQL`. Preserve all 1,131,113 search records
in the restored baseline. CirrusSearch has a separate, smaller index containing
15,648 documents. Its native OpenSearch schema creation, complete document
readback and unchanged replay have passed. Do not select CirrusSearch as the
default while its coverage is smaller. Take a separate final export after
publication stops, preserving the original rehearsal snapshot.

The native MediaWiki search migration drops `si_page` and then widens `si_title`
and creates its primary key in separate statements. This rebuilds the large
MyISAM table repeatedly and leaves an interruption point without either index.
`prepare-search-migration.php` combines those equivalent operations only inside
the disposable migration container. It verifies the exact RC2 SQL file hash,
runtime and private database destination before changing that file. Native
column definitions, final indexes and updater completion markers are retained.
It also recognizes a previously completed index drop. The production web image
is unchanged. During the rehearsal, interrupting the original DROP retained
the original table and all records, and MariaDB's integrity check passed.

The inventory comparison covers page and revision counts, search records,
187,651 Website category memberships, 200 semantic identity samples and 200
search-content hashes. The category exports support both the old `cl_to`
column and MediaWiki 1.47's normalized `linktarget` schema. Native SMTP capture
has verified UTF-8 mail delivery without contacting an external recipient.

Production migration uses a private database service and separate extension,
cache and work-queue paths. The old runtime can serve read-only pages against
the original database during migration. Database write protection, stopped
publishers and disabled embedded job runners fence the final checkpoint.
Existing login sessions have a dedicated before/after continuity check.

## Verified versions

| Component | Live WikiApiary | Canasta 5.0.0-rc.2 |
| --- | --- | --- |
| Canasta | 3.5.34 | 5.0.0-rc.2 |
| MediaWiki | 1.43.11 | 1.47.0 |
| Debian | 12 | 13.8 runtime, Dockerfile base tag 13.7 |
| Apache | 2.4.68-1~deb12u1 | 2.4.71-1~deb13u1 |
| PHP CLI and FPM | 8.2.35-1~deb12u1 | 8.4.28-1~deb13u1 |
| Semantic MediaWiki | 6.0.0 | 7.4.1, pinned extension source |
| Semantic Result Formats | 5.0.0 | 6.0.1, pinned extension source |
| OpenSSL | 3.0.22-1~deb12u2 | 3.5.9-1~deb13u1 |

Live web, dedicated jobrunner and semantic outbox use:

```text
ghcr.io/canastawiki/canasta:3.5.34@sha256:4f80bcc051a55cd58a28a53406494bb0ada0907292444d10394d453b89b75a0a
```

The exact candidate supplied in the screenshot exists for amd64 and arm64:

```text
ghcr.io/canastawiki/canasta:5.0.0-rc.2@sha256:c3bea245ced65b2c4fb290c2b82ea8792dc2e1594879a203d66124a253958ca7
amd64 manifest: sha256:180d85ad58228c8809cd3604321bd423efb026e2691ca053f6b1121f35b2014b
source commit: 7cdb6441c9b7dc36cea2a74ad0340d1c7d6845be
image created: 2026-12-02T00:59:33Z
```

The migration is pinned to the exact full `canasta:5.0.0-rc.2` image requested
by the operator. `canasta-base` omits the extension bundle on which this wiki
depends. No later tag or stable-branch release is substituted automatically.

Sources: [stable history](https://github.com/CanastaWiki/Canasta/blob/74616786851a55b923ac2a28c32f23f055d68b16/RELEASE_NOTES.md),
[RC Dockerfile](https://github.com/CanastaWiki/Canasta/blob/7cdb6441c9b7dc36cea2a74ad0340d1c7d6845be/Dockerfile),
[RC extension pins](https://github.com/CanastaWiki/RecommendedRevisions/blob/ea1a2bf847e1daef90f05c8861846e8642ca6aab/1.47.yaml).
Local package evidence is at
`../artifacts/canasta-5-rc2-packages.json` relative to the repository root.

## Security findings

Debian explicitly lists our Apache package as vulnerable and provides
2.4.71-1~deb12u1 as the Bookworm fix. This is a package-level finding, not an
inference based solely on the banner. The RC includes the corresponding Trixie
security version, 2.4.71-1~deb13u1.

Apache's November release fixes CVE-2026-119618, a critical HTTP/2 memory
corruption issue, and CVE-2026-106023 in mod_md. Neither `http2_module` nor
`md_module` is loaded in the inspected live web pod. `vhost_alias_module` is
also absent. These observations limit those specific attack paths, but do not
make an outdated package safe or replace a complete vulnerability assessment.
The October Apache fixes also need inclusion. No exploit requests were sent.

PHP 8.2.35 is behind the November security release. The RC's PHP 8.4.28 includes
that update, including the FPM request-handling fix CVE-2026-129289. The live
configuration already disables session upload progress in CLI and FPM. Preserve
that setting during migration. PHP 8.2 upstream security support ends on
31 December 2026, making the PHP 8.4 transition useful beyond this patch cycle.

MediaWiki 1.43.12 contains security fixes absent from live 1.43.11, including
search-snippet denial of service, upload metadata denial of service and access
control fixes. The 1.43.13 stable path includes those fixes. Do not copy the old
`legacy/core-overrides/includes/search/RevisionSearchResultTrait.php` into a
new image without reviewing it against the fixed upstream implementation.
The old `image/legacy-foreground/Containerfile` targets 3.5.2 and is not the
currently deployed image recipe.

References: [Debian Apache advisory](https://security-tracker.debian.org/tracker/DLA-4902-1),
[Apache advisories](https://httpd.apache.org/security/vulnerabilities_24.html),
[Debian PHP 8.4](https://security-tracker.debian.org/tracker/source-package/php8.4),
[PHP support dates](https://www.php.net/supported-versions.php),
[MediaWiki release notes](https://github.com/wikimedia/mediawiki/blob/1.43.13/RELEASE-NOTES-1.43).

## Deployment-specific migration work

1. Parameterize PHP paths. Web mounts currently target `/etc/php/8.2/fpm`,
   `/etc/php/8.2/cli` and `/etc/php/8.2/apache2`. The dedicated jobrunner also
   mounts an 8.2 session configuration. The RC uses 8.4. Mounting old paths
   would silently omit our FPM time limits, session configuration and security
   mitigation. Verify effective CLI and FPM settings, rather than only files.
2. Start the 1.47 staging trial with `$wgUseParsoidParser = false` and
   `$wgUseParsoidLinksUpdate = false`. MediaWiki 1.47 defaults to Parsoid.
   Validate the existing semantic templates and derived data using the legacy
   parser first, then evaluate Parsoid as a separate change. The bundled SMW
   7.4.1 compatibility document lists testing through MW 1.46, despite including
   specific fixes for 1.47. Bundling is not proof of WikiApiary compatibility.
3. Inventory and test every enabled extension, especially the mounted CSS
   3.5.0, SemanticRating 4.0.1 and Translate manifest dated 2022-07-28. Verify
   and pin compatible revisions rather than assuming bundled updates replace
   these persistent overrides. Inspect Composer requirements and autoloading.
4. Preserve native Foreground 2.4.1-wikiapiary.1 overrides under
   `user-skins/foreground`. Verify the generated symlink and all base assets.
   Audit removed MediaWiki APIs, hook signatures and PHP 8.4 behavior. Verify
   the skin with and without JavaScript, including mobile navigation.
5. Test SMW 6.0 to 7.4.1 migration, SRF, custom semantic cache invalidation,
   importer journals and semantic outbox behavior. Rebuild derived semantic
   data when required, with measured batches and bounded job concurrency.
   Do not launch an uncontrolled full rebuild on the live database.
6. Inventory all writers. Live web pods have embedded Canasta job processes
   as well as a separate jobrunner Deployment. Stopping only that Deployment
   is insufficient. Coordinate the web job processes, semantic outbox,
   WikiBees publication, registry/technology timers and other import jobs.
7. Keep the existing Helm/Argo control plane. Upstream CLI Kubernetes support
   is deprecated. The project explicitly distinguishes this from running
   Canasta images on Kubernetes and mentions WikiApiary as that use case.
   Do not regenerate this customized deployment using `canasta upgrade`.
8. Check CirrusSearch/Elastica compatibility with the deployed Elasticsearch
   7.10.2. Treat any search-engine replacement as its own tested migration.
   Caddy 2.10.2, Varnish 7.0.2, Redis, MariaDB and the cache worker are separate
   images. Updating Canasta does not update or certify those components.

References: [MediaWiki 1.47 upgrade notes](https://github.com/wikimedia/mediawiki/blob/1.47.0/RELEASE-NOTES-1.47),
[SMW pinned compatibility matrix](https://github.com/SemanticMediaWiki/SemanticMediaWiki/blob/bcc3cbf4884f0474232a68d3eff060f93a506379/docs/COMPATIBILITY.md),
[SMW 7.4.1 changes and upgrade instructions](https://github.com/SemanticMediaWiki/SemanticMediaWiki/blob/bcc3cbf4884f0474232a68d3eff060f93a506379/docs/releasenotes/RELEASE-NOTES-7.4.1.md),
[CLI Kubernetes retirement](https://github.com/CanastaWiki/Canasta-CLI/issues/2510).

## Execution plan and release gates

1. Capture live images, Git revision, enabled extensions, table/schema versions,
   semantic counts, representative queries, queue depth and request latency.
   Measure database and shared-file usage. The DB PVC requests 220 GiB, which
   is not a measurement of current usage. Size staging and backup storage from
   usage plus migration headroom. Run `workspace-run --check` before builds.
2. Produce an independently stored, consistent backup of MediaWiki databases
   and persistent images, extensions, skins, configuration and public assets.
   Restore it into an isolated namespace with separate PVCs, database, Redis
   and search index. No production mounts, mail recipients, crawler publishers
   or QLever writes may be reachable from the test installation. WikiBees'
   SQLite backup is not a substitute for this MediaWiki restore.
3. Use the pinned RC image above for the first reproduction. Record its full
   package and dependency scan with a current advisory database. Adapt the
   chart and extensions in a branch. Keep startup updates disabled and run a
   single explicit MediaWiki updater against the staging database, as the
   correct non-root user and wiki ID. Inspect SMW's migration requirements and
   run necessary maintenance once. Record durations and recovery checkpoints.
4. Run chart/policy checks and the existing production, firewall, cache and
   browser checks against staging. Add real staged edits and unchanged retries,
   revision comparison, login/session continuity, captured email, uploads,
   search, SMW #ask/Browse/statistics, feed exports, RDF/QLever publication to a
   test destination, and importer interruption/recovery tests. Compare semantic
   counts and sampled values against the restored baseline. Exercise one pod
   restart and cold-cache recovery under bounded load.
5. Promote the exact pinned 5.0.0-rc.2 image requested by the operator once the
   rehearsal passes. Do not substitute a different Canasta release. Resolve and
   document compatibility failures before production deployment.
6. For production, put the wiki in controlled read-only maintenance, drain and
   stop every writer, and take the final coordinated recovery checkpoint.
   A WikiBees fleet pause stops collection but leaves publication running, so
   explicitly stop or hold the manager's publication and related timers too.
   Do not discard queued observations or write journals. Pause cache warming
   during migration. Prevent Argo reconciliation from re-enabling old workers.
7. Run the updater once, then deploy web, jobrunner and semantic outbox on the
   same tested digest. Clear or isolate incompatible application/parser caches
   and restart FPM/APCu. Warm essential pages before admitting normal traffic.
   Keep Redis session state separate from disposable caches. Verify public
   HTML, skin assets, API and search through the real gateway before reopening
   writes and gradually resuming publication and collection.
8. Observe migration errors, HTTP failures, PHP memory, database waits, job
   backlog, semantic counts and publication receipts. Roll back on data loss,
   broken rendering or auth, persistent API failures, or unexplained count
   changes. Restore the coordinated database/files checkpoint when needed.
   An image rollback alone is not a valid general rollback of schema changes.

MediaWiki explicitly supports a direct 1.43 to 1.47 upgrade, but warns that
rolling back to 1.43 requires clearing parser-cache entries produced by 1.47.
It suggests 1.45.6 as an intermediate version when retaining parser-cache
rollback compatibility matters. For this deployment, rehearse a coordinated
restore plus targeted cache invalidation. Do not promise zero downtime or a
simple tag reversal for the SMW major upgrade.

Validation is in progress. Do not read this assessment as a production deployment
receipt. The final report records completed tests, migration timestamps and the
live image digest.

## Candidate image vulnerability scan

Trivy 0.77.0 scanned the pinned image on 4 December. The Composer inventory had
no reported advisories. Debian packages had 776 unique advisories across 3,297
package findings, so this is not a vulnerability-free image. Repeated findings
for libraries from the same source package are not separate defects.

The two critical-rated advisories are CVE-2026-135736 (FFmpeg's runtime deband
filter command) and CVE-2026-6653 (libxml2 denial of service). Debian has no fixed
Trixie package for either at inspection time. Debian classifies the libxml2 issue
as minor and deferred the FFmpeg fix. Neither classification means the package
is fixed. WikiApiary does not load TimedMediaHandler or expose an FFmpeg filter
command endpoint. Keep XML/upload handling and bounded FPM execution in scope.

The fixed high-rated OpenSSL advisories CVE-2026-107494 and CVE-2026-124709 affect
OpenSSL QUIC. The Canasta web service listens on internal HTTP and does not run
an OpenSSL QUIC endpoint. TLS termination is outside this container. The image
still contains OpenSSL 3.5.9, with 3.5.10 available, and must not be represented
as fully patched.

Sources: [Debian libxml2](https://security-tracker.debian.org/tracker/CVE-2026-6653),
[Debian FFmpeg](https://security-tracker.debian.org/tracker/CVE-2026-135736),
[OpenSSL timeline](https://openssl-library.org/news/timeline/),
[OpenSearch 3.10.1](https://github.com/opensearch-project/OpenSearch/releases/tag/3.10.1).


## Rehearsal evidence, in progress

The physical backup completed at 18:44 UTC on 4 December. The encrypted
snapshot is `8a5094b2b01aa259d98b15f1cb3b9e6dfe649d41daaeac092f4815083ad83e18`.
The 46,646,037,080-byte archive has SHA-256
`c6e1c6146ea2163590331b454523063dcaca961a09a3f9e67a1570258c95eaeb`.
The isolated restore prepared successfully and started MariaDB 11.4.13.
Its complete archive checksum matches the independently committed backup.
A second restore reads that backup directly into a new 400 GiB retained
production volume. The live database remains on its original volume.

The restored pre-upgrade baseline contains 1,152,299 pages and 10,595,701
revisions. Two hundred semantic identity samples were captured before starting
the native updater. MariaDB temporary files use the attached volume.

The public baseline at 19:09 UTC reports 135,393 active sites and 943 sites
with SMW collection enabled. These homepage values are separate from physical
page counts and will be checked against the coordinated cutover checkpoint.

Validation completed so far: 320 crawler regression tests, four Canasta 5
runtime/storage/search wiring tests, existing Helm, GitOps, hostname, firewall,
cache and proxy recovery checks. Browser and native import validation follow the
schema migration. Production promotion has not occurred at this checkpoint.
