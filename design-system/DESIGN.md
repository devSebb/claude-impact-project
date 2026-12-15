# QWELL Impact Lab design system

A drop-in look for any prototype built in this pack, in any of the four tracks. It follows [`brand/BRAND.md`](../brand/BRAND.md) and [`GUARDRAILS.md`](../GUARDRAILS.md). Everything here is plain CSS: no build step, no framework.

- `tokens.css`: tokens (CSS custom properties) and the `.q-*` components.
- `sample.html`: every component on one page, with working Approve, duplicate and live-update states. Open it in a browser.

**Use it:** copy this folder next to your page, add `<link rel="stylesheet" href="design-system/tokens.css">`, put `class="q-app"` on `<body>`, and build from the classes below. Without network the font falls back to the system sans; the layout holds.

**Sources.** BRAND.md (from the GREATER app's design system), the guardrails, the UI asks in `tracks/*/README.md`, `BRIEF.md` and `CLAUDE.md`, and the qwell.lgbt home page, opened once read-only in a browser as `docs/public-links.md` allows (no crawling, no forms).

## Two layers

- **Base (`class="q-app"`)**: the calm GREATER app look from BRAND.md. Plus Jakarta Sans, rounded corners, soft shadows, ink and pink on warm paper.
- **Site layer (`class="q-app q-site"`)**: the loud qwell.lgbt look. Anton uppercase display over Inter body, hot pink `#FF2DA1`, yellow `#FFD400`, near-black `#111`, off-white `#F7F7F5`, square corners, 2 px ink borders and hard offset shadows (5 px, 10 px on heroes) that collapse when a button is pressed. The rainbow (`#FF2DA1`, `#D8410E`, `#FFD400`, `#00C853`, `#0066FF`, `#5300C7`) appears as the header band, the wordmark diamond and tile shadows. `sample.html` uses this layer. Use it for demos that should feel like QWELL; use the base for screens that should feel like the GREATER app.

Site-layer contrast rules: black text on hot pink (5.5:1) and on yellow (13:1); white on hot pink only at 24 px and up (3.2:1); pink as text uses `#C4007A` (5.4:1). Primary action is yellow with black text. A `.q-hero` poster block (pink, or `.q-hero--ink` black with a pink shadow) can open a page, with one `.q-hl` yellow phrase in the headline.

## The idea: a ledger you can trust, with a warm edge

QWELL's work in these prototypes is mostly checking things: a gift against its notice, a number against its definition, a draft against someone's opt-out. So the look is a warm paper ledger, not a glossy dashboard.

1. **Quiet paper, white sheets.** The page is the quiet surface `#F5F1EC`. Things you act on are white cards.
2. **The glow is a signature, not a background.** GREATER's peach, butter and lilac glow runs as a 6 px band along the top edge only. It never sits behind text.
3. **Pink means "your move".** Accent pink marks the primary action, progress and what's selected. It's rare on purpose.
4. **Show the receipt.** Source text sits beside the record in a mono "as pasted" panel, with each extracted field underlined in blush and labelled.
5. **Say who decided.** Lavender ✦ flags mean Claude did it; peach ● flags mean a person decides. Judges ask this; the UI answers it.
6. **Hidden is a state, not a blank.** Withheld numbers get a hatched "Hidden to protect people" token, never `0`, `—` or an empty cell.

## Tokens

| Group | Token | Value | Use |
|---|---|---|---|
| Color | `--q-ink` | `#24212B` | Text, headings, dark buttons, table rules |
| | `--q-ink-muted` | `#5F5B66` | Secondary text (ink at ~72%); 5.9:1 on quiet |
| | `--q-pink` | `#E44B7E` | Progress bars, dots, selected marks. **Not for text or small labels** (3.7:1 with white) |
| | `--q-pink-deep` | `#B3245A` | Primary buttons (white text 6.3:1), pink text |
| | `--q-pink-wash` | `#FCE4EC` | Selected row, "you decide" item |
| | `--q-white` / `--q-quiet` / `--q-track` | `#FFF` / `#F5F1EC` / `#E6E0D9` | Cards / page and inputs / hairlines and bar track |
| | tints | lavender `#D1C4EB`, rose `#E7C2D8`, blush `#FABFC5`, peach `#FFD6B6` | Who-decided flags, source marks, updated-number flash |
| | `--q-glow-band` | peach → butter → peach → lilac | Top edge band only |
| Status | `--q-ok` / `-bg` | `#1E6B45` on `#E3F2EA` (5.6:1) | Approved, verified, fulfilled |
| | `--q-warn` / `-bg` | `#8A5300` on `#FFF1D6` (5.7:1) | Duplicate, needs review, below goal, stale, pending label |
| | `--q-stop` / `-bg` | `#A8231C` on `#FBE6E4` (6.0:1) | Blocked, do-not-contact, paused, hand-off |
| Type | `--q-font` | Plus Jakarta Sans 400 to 800 | Everything |
| | `--q-mono` | system mono | Source excerpts and refs only |
| | `--q-display` | 32/40, 800 | One page headline |
| | `--q-hero-num` | 40 to 56 px, 800 | Stat tile numbers |
| | `--q-title` | 20/28, 800 | Section and card titles |
| | `--q-label` | 16/20, 700 | Buttons, names |
| | `--q-body` | 16/24, 500 | Prose, inputs |
| | `--q-small` | 14/20, 600 | Tags, meta, table body |
| | `--q-micro` | 13 px, 700, caps | Eyebrows, table heads (the size floor) |
| Space | `--q-s1`…`--q-s12` | 4, 8, 12, 16, 20, 24, 32, 48 | BRAND.md steps plus 48 for section breaks |
| Radius | `--q-r1`…`--q-r4`, `--q-pill` | 8, 12, 16, 24, pill | Inputs 8, cards 16, buttons and chips pill |
| Motion | `--q-fast` / `--q-base` / `--q-slow` | 140 / 200 / 320 ms, ease-out | Hover / toast / bar and number update. All go to 0 under `prefers-reduced-motion` |

Numbers always use `font-variant-numeric: tabular-nums` (`.q-num`).

## Components

| Component | Classes | When |
|---|---|---|
| Header with wordmark | `.q-header`, `.q-wordmark`, `.q-header__role`; logo mark via `.q-wordmark__logo` (`logo/qwell-mark.png`), full logo via `.q-logo` (`logo/qwell-logo-stacked.png`) | Every screen. Sticky, with the glow band. Wordmark outweighs everything else in it |
| Fictional data label | `.q-fictional` | **Every screen that shows pack data**, in the header. Required by track 3; good practice everywhere |
| Buttons | `.q-btn` + `--primary` (one per view: Approve, Export), `--dark`, `--quiet`, `--danger` | 44 px min height. Sentence case verbs: "Approve draft", not "Submit" |
| Record beside source | `.q-verify` > fields + `.q-source` with `<mark data-for="amount">` | Track 1 gift notice, track 2 evidence quotes ("show the exact words"), track 4 case inputs. Stacks on mobile |
| Editable fields | `.q-fields`, `.q-input`, `.q-input--num`, `aria-invalid` | Any record a volunteer can correct before approving |
| Status flags | `.q-flag--ok`, `--warn`, `--stop`, `--draft` | Each has a glyph and a word, never color alone |
| Who-decided flags | `.q-flag--claude` (✦ lavender), `.q-flag--person` (● peach) | Next to every Claude step and every human decision |
| Records table | `.q-table-wrap` > `.q-table`; rows `.is-duplicate`, `.is-blocked`, `[aria-selected]`; `tfoot` for totals | Duplicates stay visible, flagged, and excluded from the total |
| Draft card | `.q-draft` with `__meta`, `__body`, `__optout`, `__foot`; `data-state="draft\|approved\|blocked"` | Every outgoing message. Shows To, purpose and channel (matching `POST /outbox`), the opt-out line, and Approve. A blocked draft says why and offers the allowed purpose |
| Stat tile | `.q-tiles` > `.q-tile` with `__num`, `__of`, `.q-bar`, `__def`, `__stamp`; `--exception` | Track 3. A number is never alone: it carries denominator, definition and date. Add `.is-updated` to flash a changed number |
| Hidden value | `.q-hidden` | Withheld counts (1 to 4 for partners, n<10 survey cells, cells under `min_cell`) |
| Digest | `.q-digest`, `.q-decide` | Clayton's Monday read: "You decide" first, then "Handled" |
| Hand-off banner | `.q-handoff` (`role="alert"`) | Crisis, own-data request, large gift, press, unsure. Shows the crisis resources from GUARDRAILS.md |
| Toast | `.q-toast.is-on` (`role="status"`) | Confirms a state change ("Draft approved and recorded in the outbox") |
| Layout | `.q-main`, `.q-stack`, `.q-row`, `.q-grid-2`, `.q-section-head` | 72 rem max width; 48 px between sections |

## Patterns by track

- **Track 1, operations.** Paste box → `.q-verify` record → Approve → `.q-table` with `.is-duplicate` second paste and a `tfoot` total that stays $250 → one `.q-draft` thank-you. Digest in `.q-digest`.
- **Track 2, revenue.** Prospect cards with the supporting quote in `.q-source` marks; recommendation flagged `.q-flag--claude`; Juniper Co-op reply in `.q-draft` with next action, owner and follow-up date in `__meta`. Opt-outs and do-not-contact render as `data-state="blocked"` before anything reaches the outbox.
- **Track 3, dashboards.** `.q-tiles` for the sponsor view (15 of 20 → 18 of 25), `.q-tile__stamp` for period and freshness ("as of this morning"), "No requests" as text for zero periods, `.q-hidden` for withheld cells and for any total that would reveal one. One `--exception` tile per leadership view.
- **Track 4, privacy.** Allowed and blocked fields as a `.q-table` with `--ok` / `--stop` flags; the event record in `.q-source`; withheld weeks and the all-weeks total both `.q-hidden`.

## Accessibility rules

- Normal text reaches 4.5:1 everywhere; the pairs above were checked. Never put white or pink text under 18 px bold on `#E44B7E`.
- Status is never color alone: every flag has a glyph and a word; duplicates also get a left rule.
- Focus is a visible 2 px ink ring with a white gap (`--q-focus`).
- Charts: label values directly or use patterns, per BRAND.md.
- Touch targets 44 px; text floor 13 px; prose capped at 65 characters.
- `prefers-reduced-motion` zeroes every duration.

## Words

- **QWELL** in capitals, **GREATER** for the app, **LGBTQIA+** for the community.
- Talk to one person, short sentences, say what happens next. "Draft approved and recorded in the outbox", not "Success!".
- Every draft says it's from QWELL and how to opt out (`.q-draft__optout`).
- Hidden numbers say why: "Hidden to protect people".
- Never hint you know who someone is or where they've been. No names, emails or `member_ref` on impact views; no sponsor contact details on impact views.
- Label figures as fictional.
