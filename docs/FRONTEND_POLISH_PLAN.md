# Front-end polish plan

Goal: take the web app from "works, accessible, plain" to **feels like a polished native video
tool**: clear identity, calm hierarchy, the playhead tying video and captions together, motion that
explains, and no "default UI" feel. It must not break what already holds: budgets, strict CSP,
WCAG 2.2 AA, E2E, overlay fidelity.

Inputs: `web/DESIGN.md` (context, constraints, audit snapshot of 2026-12-21) and
`docs/FRONTEND_GUIDE.md` (rules, AI-look tells, platform support, Svelte recipes, sources).

## Status (2026-12-22)

Done and on main (CI green at 881a31c): P0.1–P0.5, P1.1–P1.3, P2.1–P2.6, P3, P4, P5.1 (shared
element thumbnail → editor video deferred), P6.1, P6.2, and the automated part of P6.3 (axe in
E2E, budgets: first-load JS 30.8 KB, Lighthouse ≥ 95, `test:e2e-real`). Open: real-device check
on iPhone + Android (safe areas, keyboard over the block editor, gestures, sticky hover, render
download with Range on iPhone Safari); optional shared-element transition; phone sticky area is
still tall with a block open and the "Not saved" notice (stress shot s8).

## How to run each step

Same as the website build (`docs/WEBSITE_PLAN.md` §9): **one small sub-agent per step**; the main
session reviews, verifies and commits. Each sub-agent prompt should include:
1. Read `web/DESIGN.md`, the guide sections named in the step, and the files listed.
2. Run `cd web && npm run shots` **before** coding and keep the "before" PNGs for comparison
   (copy `web/screenshots/` to the scratchpad).
3. Write a 3–6 line plan (goal, hierarchy, states, motion), check it against guide §3.
4. Build; re-shoot; critique against guide §2 (P0–P3); fix; repeat (2–3 rounds).
5. Gate: `npm run check && npm run test:unit && npm run build && npm run budgets && npm run test:e2e`.
6. Report: files changed, before/after screenshot paths, budget numbers, anything deferred.
7. Update `web/DESIGN.md` (tokens, patterns, decision log).

The main session opens the before/after shots itself (iPhone first) before committing.
A real-iPhone check closes each phase (gestures, safe areas, keyboard, sticky hover can't be
emulated).

## Phase 0: Direction and foundations

| # | Step | Main files | Acceptance |
|---|---|---|---|
| P0.1 | **Confirm direction** (open decisions below). Record the answers in `web/DESIGN.md` §2 and remove "proposed". | `web/DESIGN.md` | Decisions recorded |
| P0.2 | **Token rebuild in OKLCH.** Generate neutrals from one tinted hue (toward the ink-blue accent), surface levels (`--bg`, `--surface`, `--surface-2`, `--surface-3`), text levels (`--text`, `--text-muted`, `--text-subtle`), border levels (subtle/strong), state layers via `color-mix()` (`--hover`, `--pressed`, `--selected`), 2-layer tinted shadows (`--shadow-1`, `--shadow-2`; dark mode raises by lightness instead), type scale (12/13/15/17/20/28/36 px with line-heights and tracking), motion tokens (`--ease-out: cubic-bezier(0.23,1,0.32,1)`, `--ease-in-out: cubic-bezier(0.77,0,0.175,1)`, `--ease-drawer: cubic-bezier(0.32,0.72,0,1)`, `--dur-press: 120ms`, `--dur-pop: 180ms`, `--dur-sheet: 450ms`). Keep old token names as aliases until every component moves over, then remove them. Speaker colours unchanged. | `web/src/app.css` | axe clean light + dark; `npm run contrast` 0 failing pairs; CSS budget OK; shots show no regressions |
| P0.3 | **Icon set.** `Icon.svelte` with ~16 inline SVG paths (24 px grid, 1.75 px stroke, `currentColor`, `aria-hidden`): play, pause, chevron-up/down/left/right, close, more, undo, redo, split, merge, set-start, set-end, minus, plus, download, share, upload, check, alert, keyboard. Replace every Unicode glyph icon. | new `web/src/components/Icon.svelte`, all components | `grep -rE '[▾▸⋯⇤⇥×↓→]' web/src` finds no icon use; JS budget OK |
| P0.4 | **Interaction base layer** in `app.css`: `:active` press scale 0.97 (120 ms ease-out), hover rules only under `(hover:hover) and (pointer:fine)`, `-webkit-tap-highlight-color: transparent`, `touch-action: manipulation`, `user-select: none` on controls, `text-wrap: balance` on headings, `.tnum` utility, refined focus ring (2 px ring + 2 px offset, colour from `--focus`). Reduced motion: **reduce, not zero** (keep ≤ 200 ms opacity/colour, drop transforms). | `web/src/app.css` | Press state visible on every control in a WebKit trace; reduced-motion E2E still passes |
| P0.5 | **Button and control hierarchy.** `.btn` variants: primary (filled accent), secondary (tonal surface, no border), ghost (text only), danger-ghost, icon button (44 px hit, 20 px icon), segmented control, chip. Rule: at most one primary per view. Borders only on inputs. | `web/src/app.css`, components using `.btn` | Shots: each screen has one obvious primary action; no "box grid" in the block editor |

## Phase 1: Identity and shell

| # | Step | Main files | Acceptance |
|---|---|---|---|
| P1.1 | **Wordmark and app icon.** SVG wordmark (display face from P0.1, outlined to paths so no font load needed in the header), SVG favicon, 180 px `apple-touch-icon`, `manifest.webmanifest` (name, icons, `display: standalone`, theme colour), `<meta name="theme-color">` per scheme. | `web/index.html`, `web/public/`, `Header.svelte` | Lighthouse ≥ 95; icon shows on iOS "Add to Home Screen"; CSP clean |
| P1.2 | **Header and page grid.** Header content aligned to the page content edge at every breakpoint; translucent sticky header with a hairline that appears only after scrolling; per-route `<title>` ("Editing: clip name · Italian Subtitler"). | `App.svelte`, `Header.svelte`, `router.svelte.ts` | Shots: header and content left edges line up at 390 / 1440 px |
| P1.3 | **Login and Name.** Centred compact column (≤ 22 rem) at about 1/3 of the screen height: wordmark, one sentence of purpose, field, primary button. Continue enabled; validate on submit; error next to the field. Autofocus only on desktop. | `views/Login.svelte`, `views/Name.svelte` | E2E auth passes unchanged (labels/names kept); shots reviewed |

## Phase 2: Editor (biggest win)

| # | Step | Main files | Acceptance |
|---|---|---|---|
| P2.1 | **Video stage.** Pane takes the video's real aspect ratio (no letterbox frame around portrait video); phone max height ≈ 45 dvh while browsing the list, ≈ 30 dvh while a block is open; dark stage (`--stage`) in both themes; rounded only at the outer frame. | `VideoPane.svelte`, `Editor.svelte` | Overlay fidelity E2E passes; portrait clip fills the stage width-wise on phone |
| P2.2 | **Editor toolbar.** One compact bar: back · clip title (truncates) · save status (icon + short text, `aria-live` polite) · undo/redo icon buttons · **Export** (the one primary). Removes the separate Saved/Undo/Redo row on phone (~120 px gained) and the floating Speakers/Export buttons on desktop; Speakers moves into the toolbar overflow or the list header. | `Editor.svelte`, `HistoryButtons.svelte`, `SaveStatus.svelte`, `Header.svelte` | Shortcuts + autosave E2E pass; shots: no cut-off "Keyboard shortcuts" on desktop |
| P2.3 | **Transport.** Icon play/pause (no box), scrubber with a 44 px hit area and a small visual thumb that grows on press, tabular time, caption tick marks on the track (one per block start, speaker-coloured). | `Transport.svelte` | Tap/drag seek works on iPhone + Pixel; targets test passes |
| P2.4 | **Caption list.** Rows as quiet text (no dividers, spacing does the grouping); active row = tinted background + speaker chip ring, follows the playhead with smooth scroll (instant under reduced motion); time in tabular mono; "Jump to now" as a floating pill above the safe area; `animate:flip` on split/merge/delete/insert (200 ms); new rows fade in. | `CaptionList.svelte` | Follow-mode E2E passes; flip only animates on structural edits, never during playback |
| P2.5 | **Block editor.** One surface (no boxes in boxes): speaker chip + time range header with close icon; IT and EN as auto-growing textareas (`field-sizing: content` with JS fallback), language label inside the field; timing as two compact steppers (`[⇤ Set] 0:03.0 [− +]`) on one row on desktop; actions as a row of ghost icon+label buttons (Split, Merge ↓, More menu); Fine timing disclosure that animates open (grid-rows 0fr→1fr). Open/close of the block animates height with the drawer curve. | `BlockEditor.svelte`, `Waveform.svelte`, `SpeakerPicker.svelte` | Editing + waveform E2E pass; no element wraps at 390 px; targets ≥ 44 px |
| P2.6 | **Desktop layout.** Columns: video stage capped by its aspect (portrait video doesn't take 60 % width), list gets the rest; list column scrolls independently under the sticky toolbar; shortcut hints as `<kbd>` chips in tooltips (first tooltip delayed 400 ms, then instant). | `Editor.svelte`, `app.css` | Shots at 1440 and 1920 px; shortcuts E2E passes |

## Phase 3: Sheets, dialogs, toasts

| # | Step | Main files | Acceptance |
|---|---|---|---|
| P3.1 | **Shared `Sheet.svelte`.** `<dialog>`-based: bottom sheet on phones, centred dialog ≥ 768 px. Enter/exit via `@starting-style` + `allow-discrete` (450 ms `--ease-drawer` in, ~300 ms out), backdrop fade, grab handle, drag-to-dismiss with pointer capture + velocity threshold (`Spring` for the snap back), `overscroll-behavior: contain`, safe-area bottom padding, focus to the sheet title (not the close button), close icon button. | new `Sheet.svelte`; `ExportSheet`, `SpeakersSheet`, `ConflictDialog`, `ShortcutsDialog` | Existing dialog E2E pass; Escape/backdrop close; reduced motion = fade only |
| P3.2 | **Speakers sheet.** Rows: chip, name field, swatch row (custom colour as the last swatch, same size/shape), remove as a ghost icon with undo. | `SpeakersSheet.svelte` | Speakers E2E pass; swatches aligned in shots |
| P3.3 | **Export sheet.** Segmented control (Both / Italian / English) with a sliding selection; small live preview of the caption style for the chosen option; More options disclosure animates; Render = primary. | `ExportSheet.svelte` | Export E2E pass |
| P3.4 | **Toasts.** Undo toast: bottom, above the safe area, slide+fade 400 ms, swipe to dismiss, pauses its timer while touched; `aria-live` polite. | `UndoToast.svelte` | Undo E2E pass |

## Phase 4: Library, upload, processing, export moments

| # | Step | Main files | Acceptance |
|---|---|---|---|
| P4.1 | **Videos list.** Cards with the thumbnail at its real aspect, title, status chip with icon, "0:43 · expires in 23 h" (fixed spacing, tabular); actions menu icon. Upload progress inline on the new card. Desktop: grid of cards + a drop zone. | `views/Videos.svelte`, `Uploader.svelte` | Videos E2E pass |
| P4.2 | **Empty state that teaches.** A small phone-frame illustration showing a sample caption pair rendered in the real overlay style ("Ciao a tutti!" / "Hi everyone!"), one sentence, the Upload button. Domain-specific, not a dashed box. | `views/Videos.svelte` | Shots light + dark |
| P4.3 | **Processing.** Thumbnail + overall progress bar (`Tween`), stage list with an animated check on completion (the one authored moment), honest ETA; on ready, a view transition into the editor. Error: icon + message + Retry, no side-stripe card. | `views/Processing.svelte` | Processing E2E pass |
| P4.4 | **Export / done.** Render progress with a tweened percentage; when ready, the result plays muted in a loop with Download and Share as the primary actions; one small celebration (once per render, reduced-motion aware). | `views/Export.svelte` | Export E2E pass |

## Phase 5: Navigation motion

| # | Step | Main files | Acceptance |
|---|---|---|---|
| P5.1 | **Route transitions** with `document.startViewTransition` (feature-detected, skipped under reduced motion): 200 ms cross-fade with a slight slide for forward/back; shared element thumbnail → editor video. | `router.svelte.ts`, `App.svelte` | No CSP violations; Safari 18+ and Chrome; no transition on hash changes inside the editor |

## Phase 6: Hardening and QA

| # | Step | Main files | Acceptance |
|---|---|---|---|
| P6.1 | **State coverage.** Mock fixtures for: 60 captions, very long Italian lines, long file names, 6 speakers, offline, every error state. Add them to `npm run shots`. | `web/mock/`, `web/e2e-shots/` | Shots reviewed; nothing overflows or truncates without an ellipsis |
| P6.2 | **Copy pass.** Curly quotes and apostrophes, ellipsis character, en dashes, sentence case, specific verbs, errors that say how to recover. | all views | `grep "'"` in user-visible strings reviewed |
| P6.3 | **Full gate + real device.** axe, budgets, Lighthouse ≥ 95, `test:e2e-real`, iPhone + Android check (safe areas, keyboard over block editor, gestures, sticky hover). Optional: visual snapshots of 4 key screens (video masked) with `toHaveScreenshot`, run locally only (fonts differ across OSes). | — | All green; device checklist in `docs/DEPLOY.md` smoke test |
qu
## Decisions

Decided 2026-12-21: no Italian-specific theming; system UI font + one display face (wordmark and
3–4 big headings only); one subtle celebration when a render is ready.

**Direction: Quiet Studio** (chosen 2026-12-21). Options considered:

| Option | Feel | Palette | Display face | Risk |
|---|---|---|---|---|
| **1. Quiet Studio** (recommended) | Calm pro tool (Linear, Raycast, Final Cut) | Cool slate neutrals tinted toward ink blue; the single accent is speaker 1's dark blue (caption outline = brand); dark video stage in both themes | Schibsted Grotesk | Reserved; identity carried by craft |
| 2. Darkroom | Dark-first pro editor (CapCut, DaVinci) | Layered near-blacks, dense; one accent: subtitle yellow | Archivo + mono timecodes | Poor in sunlight; overrides light preference |
| 3. Blue Pencil | Proofreading (the corrections feature is a markup of the script) | Paper white, ink black, editor's blue-pencil accent | Newsreader (upright serif) | Editorial feel must still read as a tool |
| 4. Creator Pop | Bright, friendly (Captions app, TikTok tools) | Speaker colours as the palette, large radii | Poppins Bold (already shipped for the overlay: 0 extra KB) | Can feel juvenile; Poppins is common |
| 5. Swiss Utility | Strict grid, monochrome (Teenage Engineering, Things) | Black/white/greys + one signal colour, hairlines, no shadows | Host Grotesk | Cold; hairline contrast |
