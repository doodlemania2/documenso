# Our Documenso build

Upstream Documenso at a pinned release, plus the patches in `patches/`, built
with upstream's own Dockerfile. It exists for one reason today: **signing with
the SSL.com AATL certificate, whose key is a non-exportable RSA-HSM key in
Azure Key Vault** (issue #2). Upstream ships `local`, `gcloud-hsm` and `csc`
signing transports and none of them can use that key.

It is a patch series rather than a full copy of the monorepo on purpose. The
patches are the whole of our change, they stay reviewable, and moving to a new
upstream release is "re-apply and fix what no longer applies" rather than a
merge across thousands of files.

## Licence

Documenso is **AGPL-3.0**, and so is everything here. The root `LICENSE` is
upstream's, unmodified; `CHANGES.md` records what we changed. Serving this
image as `sign.tdpdf.com` obliges us to offer users the corresponding source:
upstream at the commit in `pins.env` plus `patches/` in this repository **is**
that source, so the repository must be reachable by anyone using the instance
once the patched image is live. Keep upstream copyright headers intact.

Nothing here is linked into TDPdf (GPLv3). TDPdf talks to this service over its
HTTP API only.

## Layout

```
fork/
  pins.env        upstream repo, tag, commit; the image tag we produce
  patches/        our changes, as `git apply` patches against that commit
    SHA256SUMS    checked by build.sh before anything is applied
  build.sh        clone, verify, patch, docker build — on the target host
  upstream/       (gitignored) a working clone for editing and testing patches
```

## The patches

### 0000 — upstream 2.23 features switched off

Applied before everything else. Reverts the seven upstream commits for external recipient 2FA codes (#3428),
the admin overhaul (#3447, #3636, #3637, #3640), grouped fields (#3581) and the typography and woff2 webfonts
change (#3103), so v2.23.1 behaves like v2.22.0 for those, and adopts the rest of 2.23. Regenerate it by
cloning the tag, `git revert` the commits newest first (resolve the two conflicts by dropping upstream's
embed `version-mismatch` guard and its test), then `git diff --binary v2.23.1 HEAD`. Patches 0001-0015 are
generated on top of the result.

### 0001 — Azure Key Vault signing transport (`azure-kv`)

- `packages/signing/transports/azure-key-vault.ts`: a `Signer` for
  `@libpdf/core` that hashes locally and sends only the digest to Key Vault's
  `sign` (`RS256`/`RS384`/`RS512`, i.e. RSASSA-PKCS1-v1_5). Credentials via
  `EnvironmentCredential`. Refuses to start if the certificate's public key is
  not the vault key's public key, and refuses an unversioned key id.
- `packages/signing/index.ts`: registers the `azure-kv` transport.
- `packages/lib/server-only/cert/cert-status.ts`: `/api/certificate-status`
  and `/api/health` understand `azure-kv`. They check the certificate's
  validity period from local configuration only, so health probes never call
  Key Vault.
- `packages/signing/transports/azure-key-vault.test.ts`: 6 tests. The signer
  runs against a stand-in vault that performs Key Vault's exact operation
  (PKCS#1 v1.5 over a precomputed digest); signatures are verified for each
  digest, a key/certificate mismatch is refused, and a real PDF sealed through
  `pdf.sign()` has its CMS verified over the `/ByteRange`. Keys and
  certificates are minted per run — nothing secret is committed. Each check
  was confirmed to fail when the code under it is broken.
- Docs, `.env.example`, `ARCHITECTURE.md`, env typings, and the
  `@azure/identity` / `@azure/keyvault-keys` dependencies (exact versions).

Written to be offered upstream as-is.

**Verified against the real key, 2026-10-10.** The production `AzureKeyVaultSigner`, given the
real chain and the versioned id of `tdpdf-sign/documenso-signing`, passed its own key/certificate
match against the HSM key and sealed a PDF through `pdf.sign()` with the SSL.com TSA. (Only the
credential differed: an Azure CLI token instead of `EnvironmentCredential`, because the signer
service principal did not exist yet.) Poppler `pdfsig`: *Signature is Valid*, signer
`CN=The Doodle Project LLC`, SHA-256, `ETSI.CAdES.detached`. The signature carries an RFC 3161
timestamp, and the document timestamp is SSL.com's (policy `1.3.6.1.4.1.38064.1.3.6.1`), which
`openssl ts -verify` confirms covers the document bytes. Adobe's green check was not yet confirmed.

### 0002 — seal field values inside the page's visible box

Upstream bug, found by TDPdf's integration work. When a v2 envelope is sealed
(`seal-document.handler.ts`, the `internalVersion === 2` branch) — and when a
PENDING envelope is served partially signed (`generate-partial-signed-pdf.ts`,
an identical copy of that code) — the Konva field overlay was sized from
`page.width`/`page.height` and drawn at `(0, 0)` plus a rotation-only
translation. Fields are positioned against what react-pdf (pdf.js) displays,
which is the CropBox clipped to the MediaBox, wherever it sits in user space.
So on any page whose visible box does not start at `(0, 0)` the signer saw the
field in one place and the sealed PDF had it somewhere else:

- the box's lower-left corner was never added, shifting values left/down by it;
- `@libpdf/core` 0.4.2's `getMediaBox()`/`getCropBox()` return the upper-right
  corner as `width`/`height`, so an offset box was also mis-scaled (a CropBox
  `[36 72 576 720]` reads as 576×720 instead of 540×648);
- `/MediaBox` and `/Rotate` inherited from the page tree were ignored (an A4
  page with its MediaBox on `/Pages` sealed as US Letter).

The patch:

- `packages/lib/server-only/pdf/page-overlay-placement.ts` (new):
  `getPageOverlayPlacement` reads the boxes and rotation itself (inherited,
  normalised, CropBox ∩ MediaBox — pdf.js's `Page.view`) and returns the
  overlay's displayed size plus the `drawPage` origin, rotation-aware and
  including the box's own origin. `drawPageOverlay` embeds and draws it.
- Both call sites use it (since v2.22.0 through upstream's shared `insertPageOverlays`, which the patch changes); nothing else changes. On an ordinary page (box at
  the origin, rotation on the page itself) the drawn operators are identical
  to upstream's.
- `page-overlay-placement.test.ts`: 10 tests. Each builds a page (offset
  CropBox at 0/90/180/270/-90, offset MediaBox, CropBox overhanging the
  MediaBox, MediaBox and `/Rotate` inherited), seals an overlay with a field at
  a known percentage, reads the `cm` operators back out of the saved content
  stream, and maps them through a port of pdf.js's `PageViewport`: the overlay
  must cover exactly the displayed page and the field must land at the same
  percentages. Upstream's geometry fails 9 of the 10; dropping only the origin
  fails 8.

Not changed, same class of defect: the v1/legacy pdf-lib inserters
(`insert-field-in-pdf-v1.ts`, `legacy-insert-field-in-pdf.ts`, used only by
`internalVersion === 1` documents, not the v2 envelope API TDPdf uses), the
CSC/TSP stamp overlay (`packages/ee/.../csc/`), and the centred rejection
stamp. Written to be offered upstream as-is.

### 0003 — rebrand to TDPdf Signing

Presentation only; no behaviour changes. One module, `packages/lib/constants/brand.ts`, holds the
name, company, support address and source URL, so a rename is a one-file edit plus
`npm run translate`. The mark is a vector trace of TDPdf's own (`Resources/splash-logo.png`), used
by `BrandingLogo`/`BrandingLogoIcon`; `packages/assets`, `apps/remix/public` and
`packages/email/static` carry the matching PNG/ICO/OG images. The palette moves from lime to TDP
olive (`theme.css`, `tailwind-config`, and the hex mirror `lib/constants/theme.ts`, which must stay
in step). `SiteFooter` (copyright, GitHub, "Based on Documenso (AGPL-3.0)") is on the sign-in pages,
the in-app pages and the mobile menu; the account menu has a "Source code" entry.

Deliberately left alone: `packages/ee`, the admin licence banners (they really are about the
Documenso licence), the Cloud-only upsell cards (never shown self-hosted), webhook/email
`X-Documenso-*` headers, and the `recipient.N@documenso.com` placeholders TDPdf relies on. Other
locales fall back to English for the strings that changed, until they are re-translated.

Not verified in a browser: the app screens (they need Postgres). Typecheck and `lingui extract`
pass, and the email templates were rendered through the preview app.

### 0004 — browser sign-in for TDPdf (`/connect/tdpdf`)

Replaces "create a token in Settings and paste it" for the TDPdf desktop app with the standard
native-app flow (authorization code + PKCE S256, loopback redirect, RFC 8252).

Contract, for the TDPdf client:

1. Generate a random `code_verifier` (43-128 chars of `A-Za-z0-9._~-`), `code_challenge =
   base64url(SHA-256(verifier))`, a random `state`, and listen on `http://127.0.0.1:{port}/cb`.
2. Open `{base}/connect/tdpdf?code_challenge=…&state=…&redirect_uri=http://127.0.0.1:{port}/cb` in the
   browser. The user signs in if needed, picks a team (one they can manage) and clicks Allow.
3. The browser lands on `redirect_uri?code=…&state=…` (or `?error=access_denied&state=…`). Check `state`.
4. `POST {base}/api/connect/token` with JSON `{"code": "…", "code_verifier": "…"}`. Success is
   `200 {"token": "api_…"}`; every failure is `400 {"error": "invalid_grant"}`. The token is an ordinary
   one-year API token named `TDPdf (date)`, listed and revocable under the team's API tokens.

`redirect_uri` must be loopback (`127.0.0.1`, `localhost`, `[::1]`) with an explicit port and no
credentials, otherwise the page says the link is not valid. The code is a signed JWT bound to the
user, team, challenge and redirect; it lives 2 minutes and is single use (tracked in memory, so
sound for one server process). `packages/lib/server-only/connect/tdpdf-connect.test.ts` covers
redirect validation, a wrong or replayed verifier, tampered and foreign-signed codes.

Not done: the token is **not scoped**. Documenso API tokens are all-powerful and scoping means
changing token auth throughout the API, which is a separate and larger patch.

### 0005 — a personal team on first connect

`/connect/tdpdf` used to dead-end with "No team to connect" for a user who could not manage any
team. Signup normally gives every user a "Personal Team" they administer, but creating it is best
effort upstream (`createPersonalOrganisation` logs and swallows a failure), and a user may delete it.
Now clicking Allow runs `ensureConnectableTeam` (`packages/lib/server-only/connect/tdpdf-connect-team.ts`):

- the user has a manageable team: nothing is created;
- they own a personal organisation with no team: the team is added there;
- otherwise: a personal organisation and team are created for them;
- a user in an SSO organisation that forbids personal organisations is left alone and told to ask
  their administrator.

It is deliberately never one shared team for everyone: with open signup, strangers in one team can
see each other's documents. Creation is deduplicated per user within the process (a double click
makes one team); with more than one server process that guard would not hold. The GET of the page
never creates anything.

### 0006 — Zoho SalesIQ chat widget

`apps/remix/app/root.tsx`: the Zoho SalesIQ snippet (inline `$zoho` stub plus the deferred
`#zsiqscript` loader) in the `<head>` of the root layout, rendered on the signed-in app only (`routes/_authenticated+`), never on signing pages, embeds or
public pages. Both tags carry the
per-request CSP nonce; `script-src` is `'nonce-…' 'strict-dynamic'`, so a bare tag would be blocked.
The widget's own scripts are then trusted via `strict-dynamic`. Third-party styles are not: see
`style-src-elem` in `apps/remix/server/security-headers.ts` if the widget renders unstyled.

### 0015 — deleted documents are erased after 120 days

- `erase-deleted-documents.ts` runs daily at 04:30 UTC as a normal background job. It selects on `deletedAt` only: a document nobody
  deleted is never picked, and it checks again under the envelope lock. One transaction per document removes the envelope (recipients, fields,
  signatures, items and share links cascade), its PDFs, audit entries, `DocumentMeta`, images and webhook copies.
- `NEXT_PRIVATE_ERASE_DELETED_DOCUMENTS` in `deploy/docker-compose.yml`: `dry-run` lists, `on` erases, `off` stops. Anything but the exact
  word `on` never erases. At most 50 documents per run, oldest deletion first. Log lines start with `[erase-deleted]` and hold ids, dates and counts.
- The numbers 120 and 90 are in `packages/lib/constants/retention.ts`; the dialogs and the retention text read them from there.
- **Held documents.** The sender's deletion counts for every recipient. But when a recipient with an account (or a team address) still has the
  document and the audit log shows no completion mail to that address, it waits until they delete it too. That happens when mail was off for the document or the
  organisation, the document was signed by link only, rejected or cancelled, the sender's account was disabled, a CC mail hit the quota, or
  sending failed. A bounce after the mail server took the mail is **not** detected.
- Migration `20261226000000_tdpdf_erase_deleted_documents` (safe to run twice): the table `TdpdfReplacedDocumentData` remembers a signed PDF that a re-seal
  replaced, so it goes with its document; `DocumentAuditLog.tdpdfDocumentDeletedAt` records when the document of an entry was deleted. Entries
  from before the migration count from the day it ran. Neither is in `schema.prisma`, so do not run `prisma migrate dev` against it.
- `documenso.erase.last_success` feeds the alert "Deleted documents are not being erased". It moves only when a run left nothing undone:
  not when a document failed, not with `off`, and not with `dry-run` once something is due. A failure does not fail the job, because
  the runner would repeat it at once with the next 50 documents.
- Managers of a team can now hide a document that was sent to the team's own address. Before, nobody could, and it would be held forever.
- **Rollback.** tdp.3 runs on the migrated database without errors; it only stops erasing. Leave the migration in place. What was erased comes back
  only from a dump.
- Not covered: the settings (`DocumentMeta`) and webhook copies of drafts and pending documents deleted outright, and email addresses in old background jobs (TDP-1646).

### 0014 — a PDF goes with its document

- One migration (`20261225000000_tdpdf_delete_unused_document_data`): two triggers on `EnvelopeItem` delete the `DocumentData` row
  when its item is deleted (cascades included) or gets a new PDF. Upstream leaves both kinds behind. Keep the folder name on an upgrade.
- When the envelope is already COMPLETED or REJECTED, a replaced PDF is **kept**: it is the signed original, and upstream can seal a
  document twice (a duplicate job, or an admin re-seal).
- `delete-envelope-item.ts` and `replace-envelope-item-pdf.ts` used `documentData.delete`, which throws when the row is already gone;
  now `deleteMany`.
- **Rollback.** Do not restore the dump for this migration: that would lose everything signed since. An image older than tdp.3 starts and
  signs normally, but replacing or removing a file (embedded editor included) does it and then fails with an error. If the rollback lasts, run both:
  `DROP FUNCTION "tdpdf_delete_unused_document_data" CASCADE;` and
  `DELETE FROM "_prisma_migrations" WHERE migration_name = '20261225000000_tdpdf_delete_unused_document_data';`
  The second makes the next deploy of tdp.3 or later put the triggers back. The same DELETE clears a migration that failed half way.
- Still left behind: PDFs of completed, rejected and cancelled documents (deleting one only hides it) and the sent or finished documents
  of a deleted user, team or organisation (they move to the deleted-account service user), both by upstream's design; uploads that never became
  a document; a custom PDF uploaded for a template (it is copied); PDFs from a failed seal or send. The migration does not clean up
  rows from before it (production had none on 2026-12-25). S3 and Azure Blob files are not removed (we use neither).
- `delete-unused-document-data.test.ts` needs the same throwaway Postgres as `signing-races.test.ts`; its header says how to start it.

### 0013 — key measures

- `docker/otel/register.mjs` publishes `globalThis.__tdpdfKeyMeasures`; `packages/lib/utils/key-measures.ts` is the app's side and does
  nothing without it. Names are the fleet contract: do not rename them. Counters start at 0; gauges are read once per export (60 s).
- Counted at: `send-document.ts` (leaves DRAFT), `seal-document.handler.ts` (completed, not rejected or re-sealed), and around
  every mail transport. `server-only/telemetry/key-measures.ts` holds the two gauges.

### 0012 — security pass

- `docker/otel/redact.mjs` + test: a new route that carries a secret in its path belongs in the `AFTER` list. Anything long that is
  not plain lower-case words is hidden anyway.
- `lock-envelope.ts` and `lock-field-for-signing.ts` are upstream v2.23.1 verbatim. `lock-envelope-for-authoring.ts` is ours: call
  it first in every transaction where the sender changes recipients or fields. Drop ours when patch 0000 goes.
- `assert-recipient-has-access.ts` is ours (upstream checks access only when the page loads), and so is the
  recipient-owns-the-authenticator check in `is-recipient-authorized.ts`.
- `send-webhook-request.ts` is ours and replaces `fetch` for webhooks; `read-webhook-response-body.ts` is upstream's.
- `get-ip-address.ts` trusts `CF-Connecting-IP`. That is only safe while Cloudflare is the sole way in.
- `signing-races.test.ts` needs a throwaway migrated Postgres: `RUN_DATABASE_TESTS=1 NEXT_PRIVATE_DATABASE_URL=… npx vitest run
  envelope/signing-races --root packages/lib`. Without it the file is skipped, which proves nothing.
- Known gap: the AES/QES branch of `completeDocumentWithToken` still skips the 2FA code. It is unreachable here, because the
  signing transport is `azure-kv` and that branch needs a CSC provider.

### 0011 — wordmark and share images read "TDPdf Sign"

- `branding-logo.tsx` (inline SVG lockup: app header, signing pages, HTML certificate), `apps/remix/public/static/logo.png`
  (skia certificate in sealed PDFs, mail templates), `apps/remix/public/opengraph-image.jpg` (site-wide `og:image`),
  `apps/remix/public/static/og-share-frame2.png` (frame for the share-link image; the signature card keeps its geometry),
  and the copies in `packages/assets` and `packages/email/static`. Wordmark outlined from Newsreader 600, name "TDPdf Sign"
  (was "TDPdf Signing"), flat colours, no gradients. Images are rendered from HTML with the same fonts; the PNG keeps its
  aspect-ratio-driven placement, so no code change there.
- `template-branding-logo.tsx` and `account-disabled.tsx`: `height={24}` on the default mail logo, product name in the alt text.

### 0010 — fleet brand retheme

- `packages/ui/styles/theme.css`, `packages/tailwind-config/index.cjs`: the twelve tokens and the recoloured shadcn variables and
  `documenso` palette (now the brand green); `apps/remix/app/app.css`: system font stack, Newsreader Italic `@font-face`.
- Gradients removed from `card.tsx`, both logos, the layout masks and the three upsell sheens.
- Typed signatures: `fonts/newsreader-italic.woff2` (UI) and `.ttf` (PDF sealing, OG image, skia; a WOFF embeds as an invalid PDF font) replace Caveat in
  `pdf.ts`, `helpers.ts`, both `insert-field-in-pdf*.ts` and the share OG route. Non-ASCII typed signatures still fall back to
  the Noto path in the PDF and to the system CJK font on screen.
- `TDPdf Signing` is now `TDPdf Sign` in source and the .po files; `site-footer.tsx` carries the brand footer and credit line.
- `docker/brand-rewrite.mjs` + test, run by the Dockerfile after `turbo run build`.
- Local proof on m4: the patch set applied to upstream, `npm ci`, `turbo run build --filter=@documenso/remix...`, the rewrite, the
  server started against a scratch Postgres, `/signin`, `/signup` and `/forgot-password` fetched, then
  `node scripts/check-brand.mjs --app <build/client + those pages>`: 3 pages, 2 CSS, 0 findings (exit 0).

### 0009 — OpenTelemetry sidecar

- `docker/otel/{package.json,package-lock.json,register.mjs}`: `@opentelemetry/sdk-node` with OTLP HTTP/protobuf
  exporters for traces, metrics and logs, an ESM hook for `node:http`, and a console-to-logs bridge. Pinned versions;
  `npm ci --omit=dev` in the runner stage installs it under `/app/otel`.
- `docker/Dockerfile`: copies and installs the sidecar. `docker/start.sh`: runs `node --import /app/otel/register.mjs`
  only when `OTEL_EXPORTER_OTLP_ENDPOINT` is set.
- Configured entirely by the standard `OTEL_*` variables; the bearer header lives in the host `.env`, not in git.
- Tested on m4 with a local OTLP receiver: one request produced `/v1/traces`, `/v1/metrics` and `/v1/logs` posts with the
  bearer header, and the app starts unchanged without the endpoint. A failed import or SDK start is caught and logged, never fatal. The image build runs in CI.

### 0008 — TDPdf favicon set

- `apps/remix/public/`: the TDPdf mark as `favicon.svg`, `favicon.ico`, 16/32 px PNGs, opaque `apple-touch-icon.png`
  (180), `android-chrome-192x192.png`, `android-chrome-512x512.png` and `icon-maskable-512.png`;
  `site.webmanifest` lists the maskable icon and uses the TDPdf navy as theme colour.
- `apps/remix/app/root.tsx`: an SVG `<link rel="icon">` ahead of the PNG ones.
- Binary patch: regenerate with `git diff --binary`. The mark is the TDPdf outlined mark from tdpdf-site `brand/` (`tdpdf-mark-16.svg` for
  `favicon.svg`; PNG and ICO tiles are the mark in gold on the TDPdf navy tile).

### 0007 — the connect page names the app that asks

`getConnectClient(redirectUri)` in `tdpdf-connect.ts` maps an allowed web callback to its app name
(Foliolum, `app.foliolum.app`); any loopback redirect is TDPdf. The consent page shows it, and
`redeemConnectCode` names the API token `<App> (YYYY-MM-DD)` from the redirect URI held in the signed code.
Add a web app to both `ALLOWED_WEB_REDIRECT_URIS` and `WEB_CLIENT_NAMES`.

## Working on the patches

```bash
source ~/.nvm/nvm.sh && nvm use 24          # upstream requires Node >= 24
git clone --depth 1 --branch v2.23.1 https://github.com/documenso/documenso.git fork/upstream
cd fork/upstream
git apply ../patches/*.patch
npm ci
cd packages/signing && npx vitest run && npx tsc --noEmit -p tsconfig.json
cd ../lib && npx vitest run
cd ../.. && npx biome check packages/signing packages/lib/server-only/cert packages/lib/server-only/pdf
```

(`packages/lib` needs `npx prisma generate --schema packages/prisma/schema.prisma`
first, or its type-check drowns in errors from the missing Prisma client.)

After changing code, regenerate the patch you changed — **from its own files
only**, since the working tree carries every patch at once — and the checksums:

```bash
cd fork/upstream && git add -N . && git diff --binary -- <that patch's files> > ../patches/000N-<name>.patch
cd ../patches && shasum -a 256 *.patch > SHA256SUMS
```

Then prove the series still applies in order to a fresh clone of the tag.

and bump the `-tdp.N` suffix of `IMAGE_TAG` in `pins.env`.

## Building

Build on `doodlemanage` (linux/amd64, 12 cores, otherwise idle), **never on
`doodlessd`**. `doodlessd` serves the live sites, and this build takes about 30
minutes of CPU. `doodlemanage` pushes the image to the Forgejo registry
(`git.cluster.thedoodleproject.net`). `doodlessd` then pulls it and gives it
the local tag that compose uses.

**BuildKit is required.** Upstream's Dockerfile creates `WORKDIR /app` after
`USER nodejs`; BuildKit makes that directory owned by `nodejs`, the legacy
builder makes it owned by root, and the runner stage's `npm ci` then fails with
`EACCES` on `/app/node_modules` — after the whole monorepo has built.
`build.sh` refuses to start without buildx. doodlemanage has buildx and the
registry login. One-time check there: `docker buildx version` and
`docker login git.cluster.thedoodleproject.net` as `derek`.

The build host has no git checkout of this repo, so copy the three build inputs
over, build, and push:

```bash
ssh derek@doodlemanage 'rm -rf ~/documenso-build && mkdir ~/documenso-build'
scp -r fork/build.sh fork/pins.env fork/patches derek@doodlemanage:documenso-build/
ssh derek@doodlemanage 'cd ~/documenso-build && \
  BUILDKIT_PROGRESS=plain PUSH=1 BUILD_EXTRA_ARGS="--load" ./build.sh'
```

Then pull it on `doodlessd` and give it the tag that compose uses. Substitute
the tag that `build.sh` prints:

```bash
ssh derek@doodlessd 'docker pull git.cluster.thedoodleproject.net/fleet/documenso:v2.18.0-tdp.N && \
  docker tag git.cluster.thedoodleproject.net/fleet/documenso:v2.18.0-tdp.N tdp/documenso:v2.18.0-tdp.N'
```

An image ID is the same on both hosts, so the ID that you record below stays valid.

`build.sh` refuses to build if the upstream tag no longer resolves to the
pinned commit or a patch does not match `SHA256SUMS`. It prints the image ID;
record it in `deploy/docker-compose.azure-kv.yml`.

## Switching doodlessd to Key Vault signing

All on `doodlessd`, in `/home/derek/documenso-stack` unless noted.

1. **Signer identity** (Paperclip TDP-182): service principal `documenso-signer`
   in tenant `42d6a804-2370-4a3c-95b4-b785a62c6759`, holding **Key Vault Crypto
   User** scoped to the key
   `/subscriptions/96a6c91d-551b-4792-8916-4f9688842b4e/resourceGroups/personal/providers/Microsoft.KeyVault/vaults/tdpdf-sign/keys/documenso-signing`.
2. **Files** in `secrets/`, owned by uid 1001:
   - `signing-chain.pem` — the certificate (`CN=The Doodle Project LLC`,
     SHA-1 `D9E675DF42B0E379ACEBBBA4AF148EF54DF1FCCC`) followed by
     `SSL.com Client Certificate Intermediate CA RSA R2`. Mode 444.
   - `azure-signer.pem` — the service principal's certificate and private key.
     Mode 400.
3. **`.env`**: `AZURE_TENANT_ID` and `AZURE_CLIENT_ID` (see `.env.example`).
4. **Image**: `fork/build.sh`, then check the ID matches the recorded one.
5. **Backup first** (Prisma migrations run at boot; the image is the same
   release, but the rule is the rule): `backup/doodlessd-backup.sh`.
6. **Cut over**:
   `docker compose -f docker-compose.yml -f docker-compose.azure-kv.yml up -d`
7. **Verify**: `/api/certificate-status` reports `isAvailable: true`; sign one
   test document; `pdfsig` (poppler) shows the signature valid, signed by
   `The Doodle Project LLC`, with a timestamp; Adobe Acrobat shows a green
   check.

**Rollback**: `docker compose -f docker-compose.yml up -d` — back to the stock
image and the self-signed `.p12`, which the overlay never removes.

## Upgrading upstream

**Adopting an upstream release is a decision Derek makes each time.** Do not sync or deploy a new
release unprompted: report what changed and wait for a yes.

1. Update `UPSTREAM_TAG` and `UPSTREAM_COMMIT` in `pins.env` (verify the commit
   against the GitHub release, not just the tag), reset `-tdp.N` to `-tdp.1`.
2. Clone the new tag into `fork/upstream/`, `git apply --3way` each patch, fix
   what no longer applies, run the tests above, regenerate the patches and
   `SHA256SUMS`.
3. Read upstream's release notes for schema migrations and v2 API changes
   before building — TDPdf depends on the v2 API.
