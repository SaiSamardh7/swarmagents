# Requirements: Lumen Landing Page (FT1)

Source: brief.md. Deliverable: `index.html` (+ optional `styles.css`, optional `script.js`). No frameworks, no build step.

## 1. User stories
- US1: As a visitor, I see what Lumen is (name + tagline) and a clear CTA immediately.
- US2: As a visitor, I can scan exactly 3 features to understand the value.
- US3: As a visitor, I can compare the Free, Pro and Team tiers.
- US4: As a visitor, I can read answers to common questions (FAQ).
- US5: As a mobile or keyboard or screen-reader user, I get a usable, readable, navigable page.

## 2. Structure and order (HTML builder)
Document order of top-level landmarks inside `<body>`: hero, features, pricing, faq, footer. No other `<section>` between them.

| Component | Element | id | Class |
|---|---|---|---|
| Hero | `<header>` or `<section>` | `hero` | `hero` |
| Features | `<section>` | `features` | `features` |
| Pricing | `<section>` | `pricing` | `pricing` |
| FAQ | `<section>` | `faq` | `faq` |
| Footer | `<footer>` | `footer` | `site-footer` |

Inner classes (HTML must use; CSS must style; JS must hook only these):
- Hero: `hero__title` (the h1), `hero__tagline` (p), `hero__cta` (the `<a>`; also `btn btn--primary`).
- Features: `section__title` (h2), `feature-list` (container), `feature-card` (each item), `feature-card__title` (h3), `feature-card__text` (p).
- Pricing: `section__title` (h2), `pricing-grid` (container), `pricing-card` (each tier), `pricing-card__name` (h3), `pricing-card__price` (p), `pricing-card__features` (ul), `pricing-card__cta` (a, also `btn`). Highlighted tier (Pro) additionally has `pricing-card--featured`.
- FAQ: `section__title` (h2), `faq-list` (container), `faq-item` (each; `<details>`), `faq-item__question` (`<summary>`), `faq-item__answer` (div/p).
- Footer: `site-footer__text` (p), optional `site-footer__links` (ul/nav).
- Shared: `container` (max-width wrapper used inside each section), `btn`, `btn--primary`.

## 3. Acceptance criteria

### Content and order
1. AC1: Page contains one hero with the name "Lumen" and a non-empty tagline (`.hero__tagline`).
2. AC2: Hero contains exactly one `a.hero__cta` with non-empty text and an `href` (e.g. `#pricing`) that resolves to an existing id.
3. AC3: Sections appear in DOM order: `#hero`, `#features`, `#pricing`, `#faq`, `footer`.
4. AC4: `#features` contains exactly 3 `.feature-card`, each with a title and description.
5. AC5: `#pricing` contains exactly 3 `.pricing-card`, in order named Free, Pro, Team (`.pricing-card__name` text exact). Each has a price (Free = $0), 2+ list items, and a CTA link. Exactly one has `pricing-card--featured` (Pro).
6. AC6: `#faq` contains at least 3 `.faq-item` (target 4), each with a non-empty question and answer. Implemented with native `<details>/<summary>`; works without JS.
7. AC7: `footer` is last in body content, includes copyright text containing "Lumen" and the year.
8. AC8: All internal `href="#..."` targets exist. No placeholder text (lorem ipsum, TODO).

### Accessibility
9. AC9: `<html lang="en">`.
10. AC10: Exactly one `<h1>` (in the hero, `.hero__title`). Section headings are h2; card headings h3; no skipped levels.
11. AC11: Every `<img>` has an `alt` attribute (descriptive, or `alt=""` if decorative). Using zero images is acceptable; decorative SVG gets `aria-hidden="true"`.
12. AC12: Sections have accessible names (`aria-labelledby` pointing to their h2, or the h1 for hero). `<main>` wraps hero through FAQ; `<footer>` is outside `<main>`.
13. AC13: Text contrast at least 4.5:1 (3:1 for large text); links and buttons have visible `:focus-visible` styles; no `outline: none` without replacement.
14. AC14: All functionality is keyboard operable; interactive targets at least 44x44 CSS px on mobile.
15. AC15: `<title>` is non-empty and mentions Lumen; `<meta name="description">` present.

### Responsiveness
16. AC16: `<meta name="viewport" content="width=device-width, initial-scale=1">` in head.
17. AC17: At least one `@media` query; a mobile-first layout with a breakpoint at `min-width: 768px` (features and pricing grids go from 1 column to 3 columns at or above it).
18. AC18: No horizontal scrolling at 320px, 375px, 768px, 1280px widths. Font sizes use relative units for body text; images (if any) `max-width: 100%`.

### Technical
19. AC19: No external frameworks, CDNs, fonts or build step; page works offline from `file://`. If CSS is external it is `styles.css` linked via `<link rel="stylesheet" href="styles.css">`; if JS is used it is `script.js` loaded with `defer`, and the page remains fully functional without it.
20. AC20: Valid HTML (no unclosed tags, unique ids, no duplicate attributes); no console errors.
21. AC21: CSS uses custom properties on `:root` (`--color-bg`, `--color-text`, `--color-accent`, `--space-*`) shared by all components; `prefers-reduced-motion` respected if any animation/smooth scroll exists.

## 4. Builder ownership
- HTML builder: structure, class names, copy, landmarks, ARIA (AC1-15, 16, 19-20).
- CSS builder: styling and responsive rules using only the class names in section 2 (AC13, 17, 18, 21).
- JS builder (optional, progressive enhancement only): e.g. set current year in `.site-footer__text` via `<span class="js-year">`; no other behaviour is required. HTML provides the fallback year text.
