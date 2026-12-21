# Front-end craft guide (for AI sessions editing `web/`)

Research summary, December 2026. It condenses what the most polished web apps (Linear, Vercel,
Raycast, Stripe, Sonner/Vaul) and the current agent design skills (Anthropic `frontend-design`,
Vercel Web Interface Guidelines, Emil Kowalski's skills, Impeccable, Google's DESIGN.md) agree on.

- **Project-specific design context** (who it's for, tokens, the direction, constraints): `web/DESIGN.md`.
  Read that first; this file is the general rulebook.
- **The current polish roadmap:** `docs/FRONTEND_POLISH_PLAN.md`.

---

## 1. Working loop (do this for every UI change)

Every source agrees on one thing: models produce generic UI when they code blind and write no
plan. Polished results come from a tight **plan → build → look → critique → fix** loop.

1. **Read the context.** `web/DESIGN.md`, then the component and `web/src/app.css` (tokens).
   Use only existing tokens. If a value is missing, add a token instead of hard-coding it.
2. **Plan in words before coding** (Anthropic skill, Impeccable `shape`). Write 3–6 lines: what
   the user is trying to do on this screen, the hierarchy (what's first, second, third), the states
   (empty, loading, error, dense, long text), and the motion (if any, and why). Check the plan
   against the "AI tells" list in §3 and revise anything generic.
3. **Build** in small steps, one component or screen at a time ("perfect one item at a time").
4. **Look at it.** Run `cd web && npm run shots` (≈ 15 s) and Read the PNGs in `web/screenshots/`
   (`iphone-*` = WebKit 390 px, `desktop-*` = 1440 px; light + dark). Filter with
   `npm run shots -- --grep dark` or `--project iphone`. For interactive checks use the mock
   dev server (`npm run dev:mock`) with the browser tools.
5. **Critique like a design lead.** Go through §2 for the screen. Rank problems P0 (broken/unusable)
   → P3 (nit). Ask: does the eye land on the most important thing first? Is anything there that
   encodes no information? (Anthropic: "remove one accessory" before finishing.)
6. **Fix and re-shoot.** Expect 2–3 rounds; fonts, spacing and alignment always need refinement.
7. **Gate.** After colour changes run `npm run contrast` (0 failing pairs). Then `npm run check && npm run test:unit && npm run build && npm run budgets && npm run test:e2e`
   (axe runs in E2E). Update `web/DESIGN.md` if you added a token or a component pattern.

Rules for the loop: change one thing per round so you can see what helped; compare light and
dark; always look at the phone shot first (this is a phone-first app).

---

## 2. Craft rules (checklist)

### Interaction and touch
- Press feedback on every tappable control: `:active { transform: scale(0.97) }`, 100–160 ms
  ease-out. Fire on press (`:active`/`pointerdown`), not after the click.
- Gate hover styles: `@media (hover: hover) and (pointer: fine) { … }` (touch leaves sticky hover).
- `-webkit-tap-highlight-color: transparent` on `html` (then you **must** provide `:active` states).
- `touch-action: manipulation` on buttons/links (no double-tap-zoom delay). `pan-y` on
  horizontal drag surfaces, `none` only on true drag surfaces (waveform handles).
- Hit targets ≥ 44 px on touch for primary controls, ≥ 24 px minimum; expand small visuals with
  padding or a pseudo-element, not a bigger visual.
- `user-select: none` + `-webkit-touch-callout: none` on buttons, tabs, chips (never on `body`).
- Inputs: `font-size` ≥ 16 px on mobile (iOS zooms otherwise). Never disable zoom.
- Every drag has a tap and keyboard alternative. Pointer capture once a drag starts; ignore extra
  touches; rubber-band (damped) past limits instead of hard stops.
- Optimistic UI: update at once, reconcile later, roll back or offer Undo on failure.
- Destructive actions: Undo toast within a safe window beats a confirm dialog.
- Loading indicators: delay showing by ~150–300 ms and keep visible ≥ ~300–500 ms (no flashes).
  Loading buttons keep their label and add a spinner.
- No dead zones: if it looks interactive, it is. Navigation uses `<a>`, actions use `<button>`.
- Overscroll: `overscroll-behavior: contain` on sheets, dialogs and inner scrollers.
- Frequency decides motion: things used 100× a day (list navigation, keyboard shortcuts) get
  **no** animation; occasional things (sheets, toasts) get standard motion; rare moments
  (first upload finished, export done) may get delight.

### Motion
- Purpose first: spatial continuity, state change, feedback, or explaining cause and effect.
  "Looks cool" is not a reason. One well-made moment beats many scattered effects.
- Easing: enter/exit **ease-out**; moving on screen **ease-in-out**; colour/hover **ease**;
  never ease-in for UI. Built-in keywords are weak; use custom curves:
  - strong ease-out `cubic-bezier(0.23, 1, 0.32, 1)`
  - strong ease-in-out `cubic-bezier(0.77, 0, 0.175, 1)`
  - iOS-like sheet/drawer `cubic-bezier(0.32, 0.72, 0, 1)`
- Durations: press 100–160 ms · tooltip/small popover 125–200 ms · dropdown 150–250 ms ·
  sheets/modals 200–500 ms (sheets ~ 400–500 ms with the drawer curve) · toasts ~ 400 ms ·
  everything else < 300 ms. Exits ~ 20–30 % faster than entries.
- Never animate from `scale(0)`: start at 0.93–0.97 + opacity 0. Popovers grow from their trigger
  (`transform-origin` at the anchor); modals from centre; sheets slide from the bottom edge.
- Animate only `transform` and `opacity` (also `clip-path`, `filter: blur()` < 20 px when needed).
  Never `top/left/width/height/margin`. Never `transition: all`; list the properties.
- Use CSS transitions for UI that can be re-triggered (they retarget mid-flight; keyframes restart).
  Prefer CSS > Web Animations API > JS. Springs (Svelte `Spring`) only for drag/momentum/gestures.
- Stagger lists 30–80 ms per item, max ~ 6 items, never blocking interaction.
- `prefers-reduced-motion`: reduce, don't zero. Keep opacity/colour fades (≤ 200 ms), remove
  movement and scaling. (This app's `app.css` currently zeroes everything; see the plan.)
- Use `@starting-style` + `transition-behavior: allow-discrete` for `<dialog>`/popover enter/exit
  without JS.

### Layout and spacing
- One spacing scale (4 px base, the `--space-*` tokens). Tight inside groups, generous between
  groups; more space above a heading than below it.
- Align everything to a grid line, an edge, or an optical centre; nudge ±1 px where geometry
  looks wrong (icons in buttons, play triangles).
- Nested radii are concentric: inner radius = outer radius − padding.
- Density matches the job: the editor is a tool (compact, scannable); the upload and export
  moments can breathe.
- Content measure 45–75 ch for prose. Use `min-width: 0` on flex/grid children that truncate.
- App shells use `100dvh`; never `100vh` for bottom-pinned UI. `viewport-fit=cover` plus
  `env(safe-area-inset-*)` on fixed headers, bottom bars, toasts and sheets.
- Check: 390 px phone, 768 px tablet, 1440 px laptop, and ultra-wide (zoom out to 50 %).
- No unwanted scrollbars (test macOS with "Show scroll bars: Always").

### Typography
- Few sizes, clear jumps. A modular scale (ratio ~1.2–1.25 for a tool UI), ≤ 5–6 sizes in use.
- Weights do hierarchy: regular body, medium/semibold labels, bold only for the few headings.
- Tighten display text slightly (`letter-spacing: -0.01em … -0.02em`); never below −0.04 em.
- `font-variant-numeric: tabular-nums` on every time code, counter, duration and percentage.
- `text-wrap: balance` on headings, `text-wrap: pretty` on short paragraphs.
- Real typography: curly quotes “ ”, ellipsis …, en dash for ranges (1–2 min), non-breaking
  spaces in `10 MB`, `0:12.3 s`, `⌘ K`.
- Fonts: self-host woff2, subset to Latin, `font-display: swap` for UI text (`block` is fine for
  the caption overlay), preload only the critical one. Count every font against the budgets.

### Colour, depth and surfaces
- Define colour in **OKLCH** (perceptually even: the same L looks equally light across hues, which
  is why Linear moved its theme engine to LCH and reduced each theme to base + accent + contrast).
  Derive surfaces as steps of lightness from one tinted neutral; tint neutrals slightly toward the
  brand hue instead of pure grey.
- Dominant neutral + one sharp accent beats an evenly spread palette. Reserve semantic colours for
  meaning (in this app green/red belong to correction marks; see `web/DESIGN.md`).
- Contrast: body text ≥ 4.5:1, large text and UI boundaries ≥ 3:1 (axe enforces this in E2E).
  Hover/active/focus states have **more** contrast than rest.
- Depth: pick one elevation language per level. Either a border or a shadow, not a heavy border
  and a wide shadow together. Real shadows have ≥ 2 layers (tight contact + soft ambient), tinted
  toward the background hue. In dark mode raise surfaces by lightening them instead of adding
  shadows.
- Dark mode is its own design, not an inversion: lower-chroma accents, slightly lighter surfaces
  for elevation, no pure black under text, `color-scheme` and `<meta name="theme-color">` per scheme.

### Content and copy
- Sentence case, active voice, specific verbs ("Render video", "Download", not "Submit/Continue"
  when a better verb exists). Errors say what happened **and** how to fix it.
- Every screen has a next step; empty states teach the first action; never a dead end.
- Design for short, average and very long text (long Italian sentences, long file names).
- Status is never colour alone (icon or text too). Icon-only buttons have `aria-label`.

### Forms
- Every control has a visible label; clicking the label focuses the control.
- Don't pre-disable submit; validate on submit and focus the first error; error text sits next to
  its field. Enter submits single-field forms; in textareas Ctrl/⌘+Enter submits.
- Correct `type`, `inputmode`, `autocomplete`; `spellcheck=false` for codes and names.

### Performance (feels fast = feels polished)
- Respond in < 100 ms to every input (press state at once, even if work continues).
- No layout shift: reserve space for images/video (`aspect-ratio`), skeletons match final layout.
- Lazy-load below-the-fold images; preload only critical assets.
- Long lists: `content-visibility: auto` before reaching for virtualisation.
- Test with CPU throttling and on a real phone (iOS Low Power Mode exposes jank).

---

## 3. "AI-generated look" tells to avoid

Models drift to the statistical centre: Inter/system font, purple-to-blue gradients on white,
identical rounded cards, soft shadows everywhere. Impeccable's detector lists 69 tells; the ones
most relevant here:

- Gradient text, purple/blue gradient buttons or backgrounds, glassmorphism for its own sake.
- Identical card grids; cards inside cards; every element in a bordered box.
- 1 px border **plus** a large soft shadow on the same element; thick coloured stripe down one side.
- Eyebrow/kicker label above every heading; ALL-CAPS micro-labels everywhere; one accented word
  in a headline.
- Emoji or Unicode glyphs used as icons (▾ ▸ ⋯ → as icons count; use one consistent SVG set).
- Hero metric layout (big number + small label + gradient), numbered 01/02/03 markers for things
  that aren't a sequence.
- Fade-and-slide-up on every section; hover lift on every card; bounce/elastic easing; pulsing dots.
- Grey text on coloured backgrounds; tiny low-contrast body text; justified text.
- Generic filler copy ("Seamlessly…", "Unlock…", "Effortlessly…"), em-dash overuse.
- Default palette tells listed by Anthropic's skill: warm cream + terracotta, near-black + acid
  green, tinted near-black `#111`. Don't swap one default for another (e.g. Space Grotesk).

The test (Impeccable): if this design could be put on any other product without anyone noticing,
it isn't finished.

---

## 4. Platform support notes (check MDN / caniuse before relying on anything marked ⚠)

Target browsers: iOS Safari (main), Chrome Android, desktop Chrome/Safari/Firefox.

| Feature | Use here? | Notes |
|---|---|---|
| `dvh/svh`, `env(safe-area-inset-*)`, `:focus-visible`, `:has()` | yes | Baseline |
| OKLCH, `color-mix()`, `light-dark()` | yes | Baseline (Safari 15.4+/16.2+/17.5+) |
| `@starting-style`, `transition-behavior: allow-discrete` | yes | Safari 17.5+, Baseline 2024 |
| `<dialog>`, Popover API | yes | Popover Baseline Jan 2025 |
| `linear()` easing (CSS springs) | yes | Baseline 2023 |
| `text-wrap: balance` | yes | Safari 17.5+; `pretty` ⚠ progressive enhancement |
| Same-document View Transitions (`document.startViewTransition`) | yes, with fallback | Baseline 2025 (Safari 18+). Feature-detect; skip under reduced motion |
| Anchor positioning | ⚠ enhancement only | Safari 26+, Firefox 147+ |
| `interpolate-size: allow-keywords` / `calc-size()` (animate to `height: auto`) | ⚠ enhancement only | Chromium only; elsewhere it just snaps |
| `field-sizing: content` (auto-grow textarea) | ⚠ | Not in all Safari versions; keep a JS fallback |
| Element-scoped view transitions, `sibling-index()`, scroll-triggered animations, `dialog closedby` | ⚠ no | Chromium-first (2026) |
| Web haptics | no | `navigator.vibrate` is not on iOS; the `<input switch>` haptic trick was closed in iOS 26.5 |

CSP in this app is strict (`style-src 'self'`, `script-src 'self'`): no `<style>` injection, no
`style="…"` strings in HTML, no CDN fonts. Svelte `style:prop={…}` directives and the Web
Animations API (used by Svelte 5 transitions) are fine. E2E `watchErrors()` catches violations.

---

## 5. Svelte 5 recipes (no animation library: it would break the JS budget)

- **Enter/exit:** `transition:fly|fade` from `svelte/transition` with custom `easing`
  (`cubicOut` or a custom function) and durations from the tokens. Choose parameters from
  `prefersReducedMotion.current` (`svelte/motion`): reduced → `fade`, 150 ms.
- **Lists that reorder/insert/delete** (caption blocks on split/merge/delete):
  `animate:flip={{ duration: 200, easing: cubicOut }}` on keyed `{#each}` items.
- **Gesture-driven values** (sheet drag-to-dismiss, waveform handle momentum):
  `new Spring(0, { stiffness: 0.15, damping: 0.8 })`, set `.target`; `.current` follows.
- **Smooth numbers** (progress %, render ETA): `Tween` with ~ 300 ms ease-out.
- **CSS-only first:** press scale, hover, focus ring, sheet slide via `@starting-style` and
  `dialog[open]` / `::backdrop` transitions need no JS at all.
- **View transitions between routes:** wrap the router's state change in
  `document.startViewTransition?.(() => flushSync(() => …))` behind a feature + reduced-motion check;
  name only one or two shared elements (e.g. the video thumbnail → editor video).

---

## 6. Resources (summaries; open the link when you need the detail)

**Agent design guidance**
- Anthropic, *Improving frontend design through skills* —
  https://claude.com/blog/improving-frontend-design-through-skills · skill text:
  https://github.com/anthropics/skills/blob/main/skills/frontend-design/SKILL.md ·
  Claude Code plugin: `/plugin install frontend-design@claude-code-plugins`.
  Names the "distributional convergence" problem; asks for a design plan (palette, type, layout
  principles) reviewed against the brief before code; distinctive type with big contrast in
  weight/size; dominant colour + sharp accent; motion that answers user actions; lists tells to
  avoid; self-critique with screenshots; "remove one accessory".
- Vercel, *Web Interface Guidelines* — https://vercel.com/design/guidelines · agent version:
  https://github.com/vercel-labs/web-interface-guidelines (AGENTS.md) · review skill:
  `npx skills add https://github.com/vercel-labs/agent-skills --skill web-design-guidelines`.
  The densest checklist of interaction details (focus, targets, loading delays, optimistic UI,
  forms, typography details, layered shadows, APCA contrast). Most of §2 comes from here.
- Vercel, *Teaching agents product design* (June 2026) —
  https://vercel.com/blog/teaching-agents-product-design-at-vercel. Repo-level AGENTS.md says
  when to load design guidance; request modes (shape, implement, review, copy, harden); P0–P3
  review output with file/line and smallest fix. Agents skipped an available skill 56 % of the
  time, so put the pointer in always-loaded rules (here: `.claude/rules/frontend.md`).
- Emil Kowalski — https://emilkowal.ski/ui/great-animations ·
  https://emilkowal.ski/ui/7-practical-animation-tips · skills: https://github.com/emilkowalski/skills
  (`review-animations` STANDARDS.md, `mobile-native`). Source of the easing curves, durations,
  "don't animate frequent actions", springs for gestures, and the mobile-native checklist.
  Author of Sonner (toasts) and Vaul (drawers): good reference behaviour for sheets and toasts.
- Impeccable (Paul Bakaus) — https://impeccable.style · https://impeccable.style/slop ·
  https://github.com/pbakaus/impeccable. 69 AI-design tells with a detector (`npx impeccable
  detect src/`); craft floor (contrast, measure, one elevation language, required states);
  commands such as `critique`, `audit`, `polish`, `harden`; keeps PRODUCT.md + DESIGN.md as
  project context.
- Google Labs, *DESIGN.md* spec — https://github.com/google-labs-code/design.md. Open format
  (Apr 2026): YAML tokens + prose rationale in one file that agents read. `web/DESIGN.md` follows
  its spirit (tokens stay in `app.css`, which is the source of truth here).

**Craft writing**
- Rauno Freiberg, *Invisible details of interaction design* —
  https://rauno.me/craft/interaction-design. Why gestures should keep momentum, be interruptible,
  and map to physical metaphors; small details users never notice but feel.
- Linear, *How we redesigned the Linear UI* (https://linear.app/now/how-we-redesigned-the-linear-ui)
  and *Behind the latest design refresh* (Mar 2026,
  https://linear.app/now/behind-the-latest-design-refresh). LCH-based theme generation from three
  inputs (base, accent, contrast); calmer, denser interface; iterate in code with preview builds
  rather than in static mocks.
- Chrome, *What's new in web UI* (I/O 2026) — https://developer.chrome.com/blog/new-in-web-ui-io26.
  Inventory of new CSS (view transitions, `@starting-style`, `linear()`, `sibling-index()`,
  scroll-state queries); most are Chromium-first, see §4.
- web.dev *Learn PWA: app design* — https://web.dev/learn/pwa/app-design. Making a web app feel
  installed: theme colour, safe areas, overscroll, system fonts vs brand fonts.
- Svelte motion docs — https://svelte.dev/docs/svelte/svelte-motion (`Spring`, `Tween`,
  `prefersReducedMotion`).

**Domain patterns (caption editors)**
- Descript: transcript is the editing surface (desktop). CapCut and Captions: phone-first, tap a
  caption cue to edit, timeline under the video, live preview of the burned style. This app's
  list-of-blocks + sticky video is the right model; the polish is in making the active block,
  the playhead and the preview feel tightly linked.
