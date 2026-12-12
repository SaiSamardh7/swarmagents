# Requirements: Lumen Landing Page (FT1)

Deliverable: `index.html` (CSS inline or `styles.css`; JS optional). No frameworks, no build step, no external libraries/CDN dependencies.

## User stories
- US1: As a visitor, I learn what Lumen is within seconds (name, tagline) and can click a clear call to action.
- US2: As a visitor, I can scan exactly three key features.
- US3: As a prospective buyer, I can compare Free, Pro and Team tiers.
- US4: As a skeptical visitor, I can read answers to common questions.
- US5: As a mobile or assistive-technology user, I get a usable, readable, navigable page.

## A. Files and constraints
1. A file named `index.html` exists at the deliverable root and opens correctly via file:// with no server.
2. Any stylesheet is either inline `<style>` or a local `styles.css` linked via relative path; JS, if present, is inline or local.
3. No framework, CDN, package manager, or build artifacts are referenced or required (no `<script src>`/`<link>` to external hosts).
4. Document starts with `<!DOCTYPE html>` and is well-formed (no unclosed or mis-nested tags).
5. `<title>` is non-empty and mentions "Lumen".

## B. Section structure and order
6. The `<body>` contains, in DOM order: hero, features, pricing, FAQ, footer. No other top-level content section appears between them (a nav/header before hero is permitted but not required).
7. Each of hero, features, pricing, FAQ is a `<section>` (or `<header>` for hero) with a distinct `id` (`hero`, `features`, `pricing`, `faq`); footer is a `<footer>` element.
8. Each of features, pricing, FAQ has a visible heading (h2) naming it.

## C. Hero
9. Hero contains the name "Lumen" visibly, as the page's single h1.
10. Hero contains a tagline (non-empty text, visibly distinct from the h1, e.g. a `<p>`).
11. Hero contains a call-to-action that is an `<a>` with a non-empty `href` (e.g. `#pricing`) and descriptive visible text (e.g. "Get started"). It is styled as a prominent button/link.
12. If the CTA href is an in-page anchor, the target id exists.

## D. Features (exactly 3)
13. The features section contains exactly 3 feature items (e.g. 3 `<article>`/`<li>`), no more or fewer.
14. Each feature has a heading (h3) and a short description (at least one sentence), all relevant to a note-taking app.

## E. Pricing (exactly 3 tiers)
15. The pricing section contains exactly 3 tier cards.
16. The tiers appear in order and are named exactly: Free, Pro, Team.
17. Each tier shows a name (h3), a price (Free shows $0 or "Free"; Pro and Team show a price with period), and a list of at least 2 included items.
18. Each tier has a link or button to act on (e.g. "Choose Pro"); any `<a>` has non-empty href.

## F. FAQ (at least 3)
19. The FAQ section contains at least 3 question/answer pairs.
20. Each question is visible text and is paired with a non-empty answer. Native `<details><summary>` or dl/dt/dd is recommended; if JS-driven accordions are used, they must work by keyboard and expose `aria-expanded`.
21. Answers are accessible without JS (content is in the DOM and not removed if JS fails).

## G. Footer
22. Footer is the last content element in the body and contains at least a copyright line mentioning Lumen and the year; it may contain links (each with non-empty href).

## H. Responsiveness
23. `<meta name="viewport" content="width=device-width, initial-scale=1">` is present in `<head>`.
24. CSS contains at least one `@media` query (e.g. `max-width: 768px` or `min-width`) that changes layout.
25. At 375px width: no horizontal scrollbar (document scrollWidth <= viewport width), features and pricing stack in a single column, text is at least 16px for body copy, and tap targets (CTA, links, buttons) are at least 44px tall.
26. At 768px and 1280px widths: no horizontal overflow; at 1280px, features and pricing display as 3 columns side by side, with content constrained to a readable max width (e.g. at most about 1200px).
27. Images, if any, have `max-width: 100%`.

## I. Accessibility
28. `<html>` has a `lang` attribute (`lang="en"`).
29. Exactly one `<h1>` in the document.
30. Heading levels never skip (h1, then h2 per section, then h3 within), and are used for structure, not styling.
31. Every `<img>` has an `alt` attribute (descriptive; `alt=""` only if purely decorative). If there are no images, this passes vacuously. Decorative inline SVG uses `aria-hidden="true"`.
32. Landmarks: content is in `<main>` (containing hero through FAQ), plus `<footer>`; a `<header>`/`<nav>` is optional.
33. Text/background color contrast meets WCAG AA (4.5:1 body, 3:1 large text), including button text.
34. All interactive elements are keyboard reachable in logical order and show a visible focus indicator (do not use `outline: none` without a replacement).
35. Link/button text is meaningful (no "click here"); no empty links or buttons.
36. If animations are used, they are disabled under `prefers-reduced-motion: reduce`.
37. Page is usable with zoom to 200% without loss of content.

## J. Quality and validation
38. No console errors on load.
39. HTML passes validation (e.g. W3C validator) with no errors; ids are unique.
40. Copy is plausible and consistent: product name is spelled "Lumen" everywhere; no lorem ipsum or placeholder text.

## K. Machine-checkable summary (for QA)
- `count(h1) == 1`; `html[lang]` present; `meta[name=viewport]` present; `@media` count >= 1.
- `img:not([alt])` count == 0.
- Features item count == 3; pricing tier count == 3 with names [Free, Pro, Team]; FAQ items >= 3.
- Section order: hero < features < pricing < faq < footer by DOM position.
