# QWELL design system: how to use it

Plain CSS, no build step, no framework. Three files:

- `tokens.css`: every color, type, space and motion token, plus the `.q-*` components.
- `sample.html`: every component on one page. Open it in a browser to see them before you build.
- `DESIGN.md`: the full reference (token table, component table, accessibility and wording rules). Its links to `brand/BRAND.md` and `GUARDRAILS.md` point at the QWELL starter pack repo.

## Set up a page in 30 seconds

```html
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <link rel="stylesheet" href="design-system/tokens.css">
</head>
<body class="q-app q-site">   <!-- or just "q-app" -->
  <header class="q-header">
    <span class="q-wordmark">QWELL</span>
    <span class="q-fictional">Fictional data</span>
  </header>
  <main class="q-main q-stack">
    ...
  </main>
</body>
</html>
```

Adjust the `href` to wherever your page sits relative to this folder (for a page in `app/`, use `../design-system/tokens.css`).

**Pick a look with the body class:**

- `class="q-app q-site"`: the loud qwell.lgbt look (Anton display type, hot pink, yellow primary buttons, hard shadows, rainbow band). Best for the demo.
- `class="q-app"`: the calmer GREATER app look (rounded, soft, ink and pink on warm paper). Use it for screens that should feel like the app.

If you serve pages from Python (Flask, FastAPI, the mock API), serve this folder as static files, or paste `tokens.css` into a `<style>` tag.

## Logo

Two official QWELL logo files from the starter pack's `brand/` folder, approved for prototypes built at this event:

- `logo/qwell-mark.png`: the rainbow diamond mark on its own (615 × 605). Use it in the header beside the wordmark.
- `logo/qwell-logo-stacked.png`: the diamond over "QWELL Community Foundation" (1772 × 1242). Use it on a title screen, a hero or an export.

Header with the mark (replaces the dot):

```html
<span class="q-wordmark">
  <img class="q-wordmark__logo" src="design-system/logo/qwell-mark.png" alt="">QWELL
</span>
```

Full logo on a title screen:

```html
<img class="q-logo" src="design-system/logo/qwell-logo-stacked.png" alt="QWELL Community Foundation" style="width: 240px">
```

Keep the logo on a white or light background with some space around it. Don't recolor, stretch or crop it. Use `alt=""` when the word QWELL is already next to it.

## Track 1 (Modern Organization Operations): what to reach for

| You're building | Use |
|---|---|
| Volunteer signup / record checked against its source | `.q-verify` with fields on one side and `.q-source` (the pasted text, fields marked with `<mark data-for="...">`) on the other |
| A list of signups, onboarding steps or activation status | `.q-table-wrap` > `.q-table`; flag rows with `.q-flag--ok` / `--warn` / `--stop`; `.is-duplicate` for a repeat entry, `.is-blocked` for opted out |
| Anything Claude did vs. a person decided | `.q-flag--claude` (✦) next to Claude's steps, `.q-flag--person` (●) next to human decisions |
| An outgoing email or text (welcome, next step, nudge) | `.q-draft` with `__meta` (To, purpose, channel to match `POST /outbox`), `__body`, `__optout`, `__foot` with an Approve button. Use `data-state="blocked"` and say why when the preference is paused |
| The weekly digest for the coordinator | `.q-digest` with a `.q-decide` "You decide" list first, then "Handled" |
| Counts (signed up, onboarded, active) | `.q-tiles` > `.q-tile` with `__num`, `__of`, `.q-bar`, `__def`; numbers in `.q-num` |
| A crisis message or something a person must handle | `.q-handoff` (`role="alert"`) with the crisis resources from the starter pack's GUARDRAILS.md |
| Confirming an action | `.q-toast.is-on`: "Draft approved and recorded in the outbox" |
| Buttons | `.q-btn` plus `--primary` (one per view), `--dark`, `--quiet` or `--danger`. Sentence case verbs: "Approve draft" |

Layout helpers: `.q-main` (page width), `.q-stack` (vertical spacing), `.q-row`, `.q-grid-2`, `.q-section-head`.

## Rules worth keeping

- Write **QWELL** in capitals, **GREATER** for the app, **LGBTQIA+** for the community.
- Status is never color alone: every flag has a glyph and a word.
- Every draft says it's from QWELL and how to opt out.
- Label pack data as fictional (`.q-fictional` in the header).

## Using it with Claude Code

Tell Claude: "Style every page with `design-system/tokens.css` and the `.q-*` classes in `design-system/DESIGN.md`. Don't add other CSS frameworks." Then point it at `sample.html` for examples.
