# DESIGN.md — Italian Subtitler web app

Design context for anyone (human or AI) changing the UI in `web/`. Read this before touching a
component; read `docs/FRONTEND_GUIDE.md` for the general craft rules and the working loop, and
`docs/FRONTEND_POLISH_PLAN.md` for what is being changed next.
**Keep this file current:** when you add a token, a component pattern or a decision, record it here.

## 1. Product

- **What it does:** a friend uploads a short video (≤ 3 min) of themselves speaking Italian
  and/or English, waits ~1–2 min, fixes the auto captions (Italian + English, speakers, timing,
  optional learner corrections), and downloads the video with captions burned in for Reels,
  TikTok, Shorts or WhatsApp.
- **Users:** a handful of friends, mostly Italian learners. Not designers, not editors. Phone first
  (iPhone Safari), one-handed, often right after filming. Desktop is the occasional "tidy it up"
  session, with keyboard shortcuts.
- **The job in one line:** *get from raw clip to a shareable captioned video in a few minutes,
  with captions they're proud of.*
- **Register:** a tool, not a marketing site. No landing page, no hero copy. Moments with emotion:
  first upload, "your captions are ready", "your video is ready".

## 2. Personality and principles

Decided 2026-12-21:
- **No Italian-specific theming** (no flags, tricolore, Italian-heritage fonts or motifs). The
  identity comes from the craft and the product (video, captions, speakers), not from the language.
- **Type:** system UI font for all interface text (native on iPhone, zero bytes) + one display face
  used only for the wordmark (outlined to SVG) and the 3–4 big moment headings.
- **Celebration:** one subtle moment when a render is ready; nothing else celebrates.
- **Direction: Quiet Studio.** A calm professional tool (reference feel: Linear, Raycast,
  Final Cut). Cool slate neutrals tinted toward ink blue; the single accent is speaker 1's dark
  blue (the caption outline colour, so brand and output match); dark video stage in both themes;
  motion quick and precise. Display face: Schibsted Grotesk (wordmark + big headings only).

Principles, in priority order:
1. **The video is the hero.** Chrome recedes; the stage around the video is dark in both themes
   so the burned-in caption preview reads as it will on Instagram.
2. **What you see is what you burn.** The overlay matches the render (Poppins Bold, speaker
   outline). Never restyle the overlay for UI reasons.
3. **The playhead links everything.** Video, active caption, list position and timing controls
   must feel like one object: tapping any of them moves the others, immediately.
4. **One-thumb editing.** Primary actions within the bottom half on phones; ≥ 44 px targets.
5. **Fast beats fancy.** Press feedback at once, no animation on frequent actions, budgets hold.
6. **Forgiving.** Undo everywhere, autosave, nothing destructive without an undo window.

## 3. Tokens (source of truth: `web/src/app.css`)

Use the CSS custom properties; never hard-code colours, spacing, radii or durations in components.

| Group | Tokens | Notes |
|---|---|---|
| Spacing | `--space-1…7` (4, 8, 12, 16, 24, 32, 48 px) | 4 px base |
| Radii | `--radius-sm/md/lg/pill` (6, 10, 16, 999) | nested radii concentric |
| Targets | `--target-min` 24 px, `--target` 44 px | E2E checks 44 px on phone |
| Type | `--font-ui` (system-ui), `--font-display` (Schibsted Grotesk: `public/fonts/SchibstedGrotesk-650-latin.woff2`, one 650 instance, Latin cut, ~20 KB, preloaded; wordmark + h1 only), `--font-mono`; `--text-xs/sm/md/lg/xl/2xl` (12, 14, 16, 20, 28, 36 px); `--leading` 1.45, `--leading-tight` 1.15 | h1 = display face, `--text-xl`, 650, −0.02 em; h2 = `--text-lg`, 600. Inputs never < 16 px (iOS zoom). Timecodes use tabular nums |
| Surfaces | `--bg` < `--surface` (quiet fills) < `--surface-2` (hover/selected fill, tracks); `--surface-3` (sheets, dialogs, menus) | OKLCH, hue 265, chroma ≤ 0.015: neutrals tinted toward the ink-blue accent. Light: surface-3 is white + `--shadow-2`; dark: elevation by lightness (bg 0.195 → surface 0.23 → surface-3 0.25 → surface-2 0.27) |
| Text | `--text`, `--text-muted` (secondary, ≥ 4.5:1 on every surface), `--text-subtle` (tertiary, non-essential only, ≥ 4.5:1 on bg/surface/surface-3) | hierarchy by lightness steps, not borders |
| Borders | `--border-subtle` (hairlines inside a surface), `--border` (cards, dividers), `--border-strong` (form fields, ≥ 3:1 on every surface) | borders only where a boundary carries meaning |
| Accent | `--accent` (light = `--spk-1` #142d78 exactly; dark = `oklch(0.7 0.095 265)`, a lighter low-chroma ink blue), `--accent-hover`, `--accent-contrast`, `--accent-soft` (color-mix tint for the active/selected row), `--focus` | one accent, used sparingly: one filled primary per view |
| Status | `--ok --warn --danger` (≥ 4.5:1 as text on bg/surface/surface-2), `--on-status` (text/icons on solid ok/danger fills) | never next to captions as green/red UI; always with icon or text |
| States | `--hover`, `--pressed` (color-mix of `--text` into transparent, 5/9 % light, 6/10 % dark) | paint over any surface |
| Stage | `--stage` (blue-tinted near-black behind the video in both themes; a step darker than bg in dark), `--on-stage`, `--scrim` (dialog/sheet backdrop) | the video is the hero |
| Elevation | `--shadow-1` (contact: switch knobs, small chips), `--shadow-2` (menus, toasts, floating pills) | two layers (contact + ambient) tinted toward hue 265 in light; dark uses darker, fewer shadows |
| Other | `--on-speaker` (initials on speaker chips) | |
| Speakers | `--spk-1…6` | fixed: they match the burned caption outlines (`subtitler_core.py`). 1 = dark blue = Robin |
| Motion | `--ease-out` (default, = `--ease`), `--ease-in-out`, `--ease-drawer`; `--dur-press` 120, `--dur-fast` 120, `--dur-pop` 180, `--dur` 200, `--dur-sheet` 450 ms; `--press-scale` 0.97 (set 1 to opt out); `--motion` 1/0 | reduced motion: no press scale, `--motion: 0` (multiply travel by it), durations ≤ 150 ms; JS motion must check the media query |
| Layout | `--header-h` 52 px, `--content-max` 1400 px; breakpoints 768 / 1200 px | |

Contrast (computed from the OKLCH values in P0.2, both schemes): text 13.0–17.3:1,
text-muted ≥ 5.6:1, text-subtle ≥ 4.8:1, border-strong ≥ 3.26:1, focus ≥ 4.1:1 on every surface,
accent-contrast on accent 12.5:1 light / 7.0:1 dark, links (accent on bg) 12.2:1 / 6.8:1. Waveform
reads `--accent/--text/--text-muted` into canvas: keep them plain colour literals (no `var()` or
`color-mix()`). The build lowers `oklch()` to hex + `lab()`. `<meta name="theme-color">` per
scheme in `index.html` matches `--bg` (#fbfcfe / #13151a).

**Reserved colours.** Correction marks own green (added letters/words, the fix) and red (✗ on
wrong letters, struck words). Don't use the same green/red for generic UI success/error next to
caption text, or the marks lose meaning; UI status always carries an icon or text as well.

## 4. Components and patterns (current)

| Area | Files | Pattern |
|---|---|---|
| Shell | `App.svelte`, `Header.svelte` | sticky header, name menu (`<details>`) |
| Auth | `views/Login.svelte`, `views/Name.svelte` | single-field forms in `.page-narrow` |
| Library | `views/Videos.svelte`, `Uploader.svelte` | upload button + video cards (thumb, status pill, expiry) |
| Processing | `views/Processing.svelte` | stage list (done / current / pending / failed), retry |
| Editor | `views/Editor.svelte`, `VideoPane`, `CaptionOverlay`, `Transport`, `CaptionList`, `BlockEditor`, `Waveform`, `SpeakerPicker`, `SpeakersSheet`, `HistoryButtons`, `SaveStatus`, `UndoToast`, `ConflictDialog`, `ShortcutsDialog` | phone: sticky video + list; ≥ 768 px: two columns |
| Export | `ExportSheet.svelte`, `views/Export.svelte` | bottom sheet (`<dialog>`), then render progress → Download / Share |

Icons (P0.3): `components/Icon.svelte`, 22 inline SVGs (24 grid, 1.75 stroke, `currentColor`, `aria-hidden`); 18 px in compact buttons, 20 default, 22 transport. No Unicode glyphs as icons; the block range keeps a text "→" (E2E asserts it).

Interaction base (P0.4, `app.css`): every `button`/`summary`/`[role=button]`/`.btn` gets press scale, `touch-action: manipulation`, no text selection; hover only under `(hover: hover) and (pointer: fine)`.

Controls (P0.5, `app.css`): `.btn` = tonal secondary (`--fill-1`, no border); `.btn-primary`
(accent fill, **one per view**); `.btn-ghost` (toolbar/low emphasis); `.btn-danger` (confirmed
destructive only); modifiers `.btn-icon` (square, needs `aria-label`), `.btn-sm` (compact on fine
pointers only), `.btn-block`. `.segmented` (tonal track, selected = raised `--surface-3` pill; buttons
with `aria-pressed`/`aria-checked` or radio + label). `.chip` + `.chip-ok/-warn/-danger/-accent`
(status chips always carry an icon or text). `kbd` styled for shortcut hints. Borders are for inputs.
Status tints use `color-mix(in oklab, …)`: mixing in oklch interpolates hue and turns green/red blue.

Editor shell (P2.1/P2.2/P2.6): toolbar `.ebar` sticky under the header: back · title (`h1`, from
480 px) · save status · undo/redo · keyboard (desktop) · Speakers · Export (the only primary). Phone:
icon-only back/Speakers. Editor sets `--ebar-h` and `--sticky-h` (everything sticky below the
header; the html rule turns it into `scroll-padding-top`). Video stage hugs the picture: width =
`--maxh` × aspect, `--maxh` 45svh browsing / 30svh block open on phones, window-derived on desktop.
Desktop columns `minmax(18rem, auto) minmax(24rem, 1fr)`; the list scrolls with the page (follow
mode relies on window scroll). Tooltips: `data-tip` + `data-kbd` inside `.ebar`, 400 ms first delay
then instant, `<kbd>` chips, `aria-hidden` + `aria-keyshortcuts` on the control.

Editor list + transport (P2.3/P2.4): list rows are quiet text (no boxes, no dividers); active row =
`--accent-soft` tint + speaker-coloured chip ring, never a side stripe; hover on fine pointers only,
press via `--pressed`, `--press-scale: 1`. Speaker chip 30 px, `.two` class for two initials. Rows
animate only on structural edits (translate-only FLIP; `svelte/animate` flip scales rows whose
height changes). Scrubber = invisible native range (keyboard, screen readers, tests) + drawn track
with a pointer-capture wrapper (`data-scrubber`) for tap-to-seek on iOS. Floating pill: opaque
`--surface-3` + `--shadow-2` (light), `--surface-2` + inset top highlight (dark). Speaker colours as
UI accents in dark mode: `color-mix(in oklab, var(--spk) 55%, var(--text))`.

Sheets, dialogs, toast (P3): every modal uses `components/Sheet.svelte` (`<dialog>` +
`showModal()`): bottom sheet with grab handle and drag-to-dismiss on phones, centred dialog from
768 px; enter via `@starting-style` (`--dur-sheet`, `--ease-drawer`), exit keeps a `closing` state
then calls `close()`; `dismissible = false` for forced choices (ConflictDialog); primary action in
the pinned `footer` snippet. Segmented controls with a moving `.thumb` (labels stay transparent).
Switch rows: label left, switch right (iOS settings pattern), `input role=switch` visually hidden.
Speaker colours: preset swatch group + "Custom" (`<input type=color>`). Scroll-free clipping uses
`overflow: clip`, not `hidden` (a hidden box is a scroll container focus can scroll). Undo toast:
6 s, live region always in the DOM, hides early once anything else changes the undo stack.

Identity and shell (P1): `Logo.svelte` = ink-blue tile (`--spk-1` in both themes) with an Italian
bar over a dimmer English bar; same shape in `public/favicon.svg`, PNG icons and the manifest
(`start_url` `/#/videos`). Header 52 px, sticky, `--bg` 80 % + backdrop blur (solid fallback),
hairline only once scrolled; inner row aligns to `.page` padding; hidden on Sign in and first-run
Name. Account menu items are ghost rows. Titles: "Label · Italian Subtitler" via `docTitle()` in
the router. Auth: centred 22 rem column (rows 1fr:auto:2fr), Continue always enabled, checks on
submit, error under the field with `alert-circle` + `--danger` border (`aria-invalid`), busy label
only after 400 ms, autofocus on fine pointers only.

Block editor (P2.5): one raised card (`--surface-3`, `--shadow-1`; inset hairline in dark), no
stripe. IT/EN = one grouped field (labels inside each half, inset focus ring per half,
`field-sizing: content` + JS fallback). Timing rows: label · time · tonal Set · ghost −/+ on one
`--fill-1` track; side by side in a ≥ 36 rem container. Actions are ghost `.btn-sm`; More opens an
upward popover (scale 0.96 + fade from bottom-right, rows 48 px on touch so they stay ≥ 44 px while
scaling). Fine timing reveals with height + opacity (`--dur`). Waveform playhead uses `--text` (red
stays reserved); selected span `--accent-soft`; handles = accent line + grip. Speaker picker:
bottom sheet on phones / centred dialog from 768 px, 48 px option rows, selected = `--accent-soft`.

Library, processing, export (P4): video cards = one elevation, stage-coloured thumbnail frame,
status chip with icon, tabular meta; desktop grid + page-wide drop target; `Uploader` exposes
`start(file)` and an `inline` prop. Empty state = phone frame with a sample caption. Processing =
stepper (accent done, spinning current, `--border-strong` pending, danger failed). Export renders on
the same stage the result plays on; the one celebration: badge pop 360 ms, check draw 300 ms, ring
600 ms, once per render (sessionStorage), fade only under reduced motion. First-load views use CSS
transitions, not `svelte/motion` (1–2 KB); `Tween` only in lazy chunks.

Navigation (P5.1): route changes use view transitions (router): 200 ms (`--dur`) cross-fade with a
`--space-5` slide; direction follows My videos → Processing → Editor → Export (back reverses);
skipped within a view, on first load, under reduced motion and when the browser already animated
(iOS swipe back). Header keeps its place (`view-transition-name` during transitions). Login, Name,
Processing, Editor, Export are lazy chunks; App prefetches the likely next view, and Uploader
prefetches `lib/upload.ts`; a transition waits at most 300 ms for a chunk. Titles: "Editing
clip.mp4 · Italian Subtitler" via `docTitle()`.

Copy (P6.2): "Couldn’t …" not "Could not"; recovery as its own sentence ("Try again." / "Check
your connection, then try again."); no "Please" or "Sorry"; never show raw backend codes
(`translate_failed`) to users; curly ’ “ ”, …, en dash for ranges; non-breaking space in "500 MB".

Shared classes and helpers (`app.css`, `lib/`): `.tnum`, `.btn` (+ `-primary/-ghost/-danger/-icon/-sm/-block`),
`.segmented`, `.chip`, `.field`, `.field-error` (error line under a field with `alert-circle`; pair
with `aria-invalid` + `aria-describedby`, gives the input a `--danger` border), `.progress` +
`.progress-fill` (thin 6 px bar, fill scaled with `style:scale`; component owns its motion),
`.auth` + `.auth-col` (sign-in/name column), `.menu-trigger` (summary as ghost button, open state),
`.menu-panel` (`--surface-3`, `--shadow-2`), `.menu-item` (ghost row, concentric radius, no press
scale), `.muted`, `.visually-hidden`, `.page` (padding = `--page-pad`: 16/24/32 px, use it for
anything that must line up with the content edge), `.page-narrow`, `.split`, `.sticky`.
`lib/motion.ts` `ms(name, fallback)`: a duration token in ms for JS/Svelte transitions (follows
reduced motion). `npm run shots` waits for running animations and freezes endless ones, so two runs
of unchanged code match; steps include export rendering/ready and the desktop drop target.

## 5. Hard constraints

- **No UI or animation libraries** (plan §1: svelte, vite, typescript only). Use CSS, the Web
  Animations API and `svelte/transition`, `svelte/animate`, `svelte/motion`.
- **Budgets** (`npm run budgets`, CI): first-load JS ≤ 35 KB gz (≈ 30 now), editor chunk ≤ 40 KB
  (≈ 27), CSS ≤ 10 KB per entry (≈ 3–4). Lighthouse mobile ≥ 95. Fonts: self-hosted woff2, Latin
  subset; each new font must justify its bytes.
- **CSP** `style-src 'self'; script-src 'self'`: no inline `<style>`/`style="…"` strings, no CDN
  fonts or icons. Svelte `style:prop` directives are fine (CSSOM).
- **Tests depend on:** `data-testid`s, accessible names ("Close editor", "Back to videos",
  "Password", "Display name", "Continue"…), 44 px targets, axe (WCAG 2.2 AA, light + dark).
  If you rename something, update `web/e2e/`.
- **Overlay fidelity:** `CaptionOverlay` vs server preview ≤ 2 % pixel difference (E2E).

## 6. Audit snapshot (2026-12-21, from `npm run shots`)

What makes the UI feel unfinished today (fixes are in the polish plan):
- (Resolved P1) No identity: plain text header, blank favicon (`data:,`), no `theme-color`, no home-screen icon.
- Every control is the same bordered grey box; hierarchy comes only from size. Block editor is a
  grid of boxes; error notice uses a side-stripe border (an "AI tell").
- Phone editor: portrait video sits in a wide letterboxed frame (~40 % black bars); "Saved" and
  Undo/Redo take a whole row; transport buttons are heavy.
- Desktop editor: Speakers/Export float under the list; "Keyboard shortcuts" is cut off at the
  bottom; header padding doesn't line up with the content edge.
- (Resolved P1) Login/Name: form floats top-left with no context; Continue looks disabled until typing.
- (Resolved P4) Empty state is a generic dashed box.
- (Resolved P3) No motion: sheets and toasts appear instantly. (Reduced motion now reduces instead of zeroing: P0.4.)
- (Resolved P6.2) Straight quotes in copy ("Couldn't"); no `text-wrap: balance`.

## 7. Decision log

- 2026-12-21: front-end craft guide + screenshot loop (`npm run shots`) added; polish plan written.
- 2026-12-21: P0.3 icon set, P0.4 interaction base layer, P0.2 OKLCH tokens, P0.5 control variants.
- 2026-12-21: correction-mark layout in the overlay/burn stays as is (fix above the struck word, may wrap to its own line); don't restyle it for the UI.
- 2026-12-21: direction Quiet Studio; no Italian theming; system UI + Schibsted Grotesk display; one render-ready celebration.
- 2026-12-21: P0.2 tokens rebuilt in OKLCH (slate neutrals at hue 265, accent = spk-1 ink blue, dark mode raised by lightness, `--stage` dark in both themes); sheets/dialogs/menus moved to `--surface-3`; type scale + display-face token; theme-color metas.
- 2026-12-22: P3 shared Sheet; P1 identity (logomark, icons, manifest, display font loaded, header, auth); P2.5 block editor card; P4 library/processing/export + render-ready celebration; merge icon redrawn (two strands into one).
- 2026-12-22: P6.2 copy pass; shared patterns promoted; P5.1 route view transitions + lazy views (first-load JS 34.7 → 30.8 KB); inline warnings use `alert-circle`.
