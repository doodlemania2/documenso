# Changes to Documenso

This repository builds a modified version of [Documenso](https://github.com/documenso/documenso),
which is licensed under the GNU Affero General Public License v3.0 (`LICENSE`, upstream's,
unmodified). As section 5(a) requires, this file records what we changed and when. The modified
source is upstream at the commit in `fork/pins.env` with the patches in `fork/patches/` applied.

## 2026-10-09 — against v2.18.0 (`389390c884949fe27c240488a3259da3cdba93e0`)

- **Azure Key Vault signing transport** (`fork/patches/0001-signing-azure-key-vault-transport.patch`).
  A new `azure-kv` value for `NEXT_PRIVATE_SIGNING_TRANSPORT` that signs with a non-exportable
  key held in Azure Key Vault, plus tests, documentation and the two Azure SDK dependencies it
  needs. No existing transport's behaviour changes.

## 2026-10-10 — against v2.18.0 (`389390c884949fe27c240488a3259da3cdba93e0`)

- **Seal field values inside the page's visible box** (`fork/patches/0002-seal-respect-visible-box-origin.patch`).
  Fixes an upstream bug: sealing a v2 envelope (and serving a partially signed one) drew field
  values without the page's visible-box origin, mis-scaled them on offset boxes, and ignored an
  inherited `/MediaBox` or `/Rotate`, so on such pages the signed PDF did not match what the signer
  saw. A new `page-overlay-placement.ts` helper computes the placement the way pdf.js displays the
  page; both overlay call sites use it. Adds tests. Ordinary pages are unaffected.

## 2026-10-16 — against v2.18.0 (`389390c884949fe27c240488a3259da3cdba93e0`)

- **Rebrand to TDPdf Signing** (`fork/patches/0003-rebrand-tdpdf-signing.patch`). The product name,
  logo, favicons, social images, web manifest and colour palette are now TDPdf's; user-facing text
  and the emails say "TDPdf Signing"; the support page points at our contact address instead of
  Documenso Inc.'s channels; the Documenso-Cloud promotional links ("View plans", "Check out
  Documenso") are gone. A footer shows our copyright, a GitHub link and "Based on Documenso
  (AGPL-3.0)" so the source offer required by section 13 is visible to every user. Nothing under
  `packages/ee` is touched (it is under Documenso's commercial licence), and identifiers other
  software depends on are unchanged: webhook and email `X-Documenso-*` headers and the
  `recipient.N@documenso.com` stand-in addresses.

- **Browser sign-in for the TDPdf desktop app** (`fork/patches/0004-tdpdf-browser-sign-in.patch`).
  A new `/connect/tdpdf` page and `POST /api/connect/token` endpoint implement the OAuth
  authorization-code flow with PKCE (S256) and a loopback redirect, so TDPdf can obtain an API token
  without the user pasting one. Adds tests. No existing behaviour changes.

## 2026-10-16 — against v2.18.0 (`389390c884949fe27c240488a3259da3cdba93e0`)

- **A personal team on first connect** (`fork/patches/0005-tdpdf-connect-personal-team.patch`).
  Connecting TDPdf needs a team the user can manage. A user who has none (signup creates the
  personal team best effort; upstream swallows a failure there, and a user can delete it) is now
  given a personal organisation and team of their own when they click Allow on `/connect/tdpdf`,
  instead of being shown "No team to connect". Never a shared team: with open signup, strangers in
  one team would see each other's documents. Adds tests.


## 2026-10-23 — rebased onto v2.21.1 (`8707e33c124e4b1a68dde92d5e05178c9aabd0be`)

- All five patches re-applied to v2.21.1 (from v2.18.0). `0003` (rebrand) needed hand resolution in
  the two layouts, four email templates and `send-reset-password.ts`, where upstream moved to
  `getEmailAssetUrl` and added legal links and a subject line; the "View plans" button upstream
  re-added to the self-signed email stays removed. `package-lock.json` was regenerated for the two
  Azure SDK dependencies. No behaviour of ours changed.

## 2026-10-26 — against v2.21.1

- **Zoho SalesIQ chat widget in the signed-in app** (`fork/patches/0006-tdpdf-zoho-salesiq-widget.patch`).
  The widget snippet is added to the `<head>` in `apps/remix/app/root.tsx` for `_authenticated` routes only (not signing
  pages, embeds or public pages), nonced for the CSP.

## 2026-11-14 — rebased onto v2.22.0 (`d32d049165db230820465b4f566061ba8fa27012`)

- All six patches re-applied to v2.22.0 (from v2.21.1). `0001` only needed its `package-lock.json`
  hunk regenerated. `0002` was reworked: upstream's content fields (#3395) moved the overlay loop
  into `insertPageOverlays` (`insert-page-overlay.ts`), so the visible-box placement now lives
  there and `seal-document.handler.ts` and `generate-partial-signed-pdf.ts` are no longer touched
  by the patch (they pick it up through `insertPageOverlays`). Behaviour is unchanged; its 10 tests
  pass. `0003`–`0006` applied unchanged.
- Upstream adds three migrations, run at boot: `add_envelope_contents`, and two that lowercase
  existing user and recipient emails (`lowercase_user_emails`, `lowercase_recipient_emails`).
  Check for case-duplicate emails before deploying.

## 2026-11-27 — against v2.22.0

- **Wordmark and share images say "TDPdf Sign"** (`fork/patches/0011-brand-wordmark.patch`, TDP-952). After the retheme went live,
  the app header, the sealed-PDF certificate and the link previews still showed the old lockup "TDPdf Signing" with a gradient
  tile: the words are outlined paths in `branding-logo.tsx` and pixels in PNG/JPEG files, which neither the text scan nor
  `check-brand` can read. Regenerated as `TDPdf Sign` outlined in Newsreader 600 (the display face) beside the flat mark:
  `branding-logo.tsx`, `static/logo.png` (certificate and mail), `opengraph-image.jpg` (site-wide link preview),
  `static/og-share-frame2.png` (share-link preview frame, same card geometry) and the unused copies under `packages/`.
  The default logo in mail now also carries a `height` attribute, and the account-disabled mail no longer says "Documenso Logo".
- **Fleet brand retheme** (`fork/patches/0010-brand-retheme.patch`, TDP-952; Derek: full retheme, light and dark kept).
  The twelve brand tokens (`--ink` … `--focus`, STANDARD 8.4) in `:root`, `@media (prefers-color-scheme: dark)`, `:root.light`
  and `:root.dark`, with Documenso's shadcn variables recomputed from them (`--muted`/`--accent` renamed `--ui-muted`/`--ui-accent`
  because the token names collide). Light `--brand` `#2c7d56`, dark `#75b683`, paper `#fbf8f2`/`#1a1a1a`. Gradients removed (card
  border, logo tile, mask sheens). Fonts: the system UI stack; Caveat (banned) is replaced by Newsreader Italic (OFL, woff2 for the UI,
  ttf for the PDF, OG-image and skia code; pdf-lib embeds a WOFF as an invalid font, so the server paths need the ttf) for typed signatures, and Inter/Noto are no longer loaded by the interface.
  The name is `TDPdf Sign` everywhere; the footer reads `TDPdf Sign is a project of The Doodle Project.`, the © line, Privacy /
  Changelog / Contact / Source links and `Based on Documenso.`. `docker/brand-rewrite.mjs` (Dockerfile, after the build) renames the
  remaining upstream strings and compiled translations to `TDPdf Sign` (keeping the credit line), puts colours behind tokens, and
  deletes the Caveat files from the output, and leaves header names such as `X-Documenso-Secret` alone (a space in a header name breaks webhooks and mail). `scripts/check-brand.mjs` is re-vendored at fleet-presence 62d6a9147b14.
  `presence/brand.json`: light and dark palettes, fonts, no dark-only exception.
- **OpenTelemetry for the signing server** (`fork/patches/0009-otel-sidecar.patch`, TDP-938). A sidecar in
  `docker/otel/` (its own `package.json` and lockfile, so upstream's lockfile is untouched) is loaded with
  `node --import` by `docker/start.sh` only when `OTEL_EXPORTER_OTLP_ENDPOINT` is set; with it unset the server starts as before.
  Traces (HTTP server spans, `/api/health` skipped), metrics and logs (console output) go over OTLP HTTP/protobuf with
  `service.name=documenso`, `deployment.environment=production`. `deploy/docker-compose.yml` sets the endpoint
  (`https://otlp.thedoodleproject.net`); the bearer header is `OTEL_EXPORTER_OTLP_HEADERS` in the host `.env`.
  SigNoz rules for the app (`TDPdf App - Server error rate above 5%`, `Slow requests (p95 above 5 s)`) are in `scripts/signoz/`.
- **TDPdf favicon set** (`fork/patches/0008-tdpdf-favicon-set.patch`). Replaces Documenso's icons with the TDPdf
  mark (the interlocked d and p, outlined paths): `favicon.svg`, `favicon.ico`, 16/32 px PNGs, an opaque
  180 px `apple-touch-icon.png`, 192/512 manifest icons and a maskable 512, plus an SVG `<link rel="icon">` and the
  manifest theme colour and the manifest name `TDPdf Sign` (fleet brand rule 8.1). Image tag `v2.22.0-tdp.4`.
  `scripts/check-brand.mjs` (fleet-presence kit, pinned in `scripts/check-brand.sha`) and `presence/brand.json` are added;
  the check is not wired into CI because the app does not pass it yet (dark-only palette, footer, fonts and page titles are not done).
- **The connect page names the app that asks** (`fork/patches/0007-tdpdf-connect-names-the-app.patch`).
  For the Foliolum web callback, `/connect/tdpdf` says "Foliolum (app.foliolum.app) is asking…" and the API token it
  creates is named "Foliolum (date)"; the loopback desktop flow is unchanged ("TDPdf on your computer", "TDPdf (date)").
  Keyed on the exact redirect URI, from the signed code on redemption.

## 2026-12-20 — against v2.23.1 (`24f5841736c0687df0be7932a356e727812e734a`)

- **Upstream moved from v2.22.0 to v2.23.1** at Derek's request (TDP-1337). Image tag `v2.23.1-tdp.1`. All of
  patches 0001-0011 were re-applied; patch 0010 needed one hand merge in `packages/lib/constants/pdf.ts` because
  upstream deleted the Caveat font helper that 0010 replaces.
- **Four upstream 2.23 changes are switched off** (`fork/patches/0000-revert-upstream-2.23-features.patch`, applied
  first). It reverts, in a scratch clone and exported as one patch: external 2FA codes for recipients (#3428), the
  admin overhaul (experimental rules #3447, layout #3636, user filtering #3637, tag management #3640), grouped
  fields (#3581) and the typography and woff2 webfonts change (#3103). Upstream's migrations for these are not
  shipped, so the database schema stays as in v2.22.0 plus 2.23's fixes. Everything else in 2.23 is adopted
  (team-deletion and field-meta validation fixes, the API v1 recipients fix, pagination tie-breaker, cancelled
  documents hidden from the inbox, dependency upgrades). Reverting grouped fields (#3581) also drops hardening that
  upstream bundled into it: `lockEnvelope` and in-transaction re-validation when creating or updating envelope
  fields, `assertFieldIdsUnique`, and the embed-edit recipient id pass-through. (Patch 0012 puts the locks and the
  checks made under them back.)
- **CI trust guard** (`.forgejo/workflows/ci.yml`, TDP-1066): the five required checks each gain a sandbox twin on
  `tdp-sandbox` for fork and AGit pull requests; `notify-failure` stays trusted-only.

## 2026-12-23 — security pass over the fork (TDP-1394)

- **Security fixes** (`fork/patches/0012-security-pass.patch`). Image tag `v2.23.1-tdp.2`. No database migration.
  - *Telemetry*: signing, reset, invite and file links carry their secret in the URL. The OpenTelemetry sidecar now replaces it
    with `:redacted` in every span and console log before export (`docker/otel/redact.mjs`).
  - *Pending documents*: the sender could drop a recipient who had already signed, or their fields, by leaving them out of an
    update. That is refused again, and signing, rejecting, completing and editing take one lock per envelope, so a document
    cannot be both rejected and completed and a field cannot move after its signer has signed, and re-sending cannot set
    a completed document back to pending. Upstream has these; patch 0000
    had removed them.
  - *Who may sign*: a passkey, authenticator or password must belong to the recipient, not just to whoever is signed in. A
    document that needs an account to open now needs it to fill in, complete or reject as well. Being signed in no longer
    replaces a required 2FA code, and codes are limited to 5 tries per recipient in 15 minutes.
  - *Webhooks*: the address that is checked is the address that is used (DNS rebinding), a failed or slow DNS answer refuses the
    call, tailnet addresses count as private, and at most 64 KB of an answer is read, for at most 10 s.
  - *Client address*: taken from `CF-Connecting-IP`. The first `X-Forwarded-For` entry, used before, is whatever the client typed;
    it fed the rate limits and the audit trail.
- **Key measures** (`fork/patches/0013-key-measures.patch`): `documenso.documents.sent`, `.signed`, `.stuck`, `documenso.mail.sent`
  and `documenso.cert.not_after`, sent through the sidecar. Counts and times only.
- **Backup**: the telemetry key no longer appears in the process list while `backup/lib-otlp.sh` runs `curl`.

## 2026-12-25 — against v2.23.1 (`24f5841736c0687df0be7932a356e727812e734a`)

- **A PDF is deleted with its document** (`fork/patches/0014-delete-pdf-with-document.patch`). Image tag `v2.23.1-tdp.3`. One database
  migration. Deleting a draft, pending document, template, team or user now also deletes the stored PDFs, and storing a new version
  of a PDF (sending, sealing, replacing) deletes the earlier one. Completed documents keep their PDF, as before,
  and re-sealing one keeps the earlier signed PDF.
- The source link points at the repository's new address, `github.com/The-Doodle-Project/documenso` (patch 0003).

## 2026-12-26 — against v2.23.1 (`24f5841736c0687df0be7932a356e727812e734a`)

- **Deleted documents are erased after 120 days** (`fork/patches/0015-erase-deleted-documents.patch`). Image tag `v2.23.1-tdp.4`. One database
  migration. A daily job erases a finished document 120 days after its sender deleted it, with its PDFs, recipients, fields and audit
  entries; a document nobody deleted is never touched. It waits while a recipient with an account was never emailed the PDF. Audit entries of
  drafts and pending documents go 120 days after the deletion. The delete dialogs and the signature disclosure say so. It starts as a dry run.
