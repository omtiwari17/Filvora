# Changelog & Versioning Policy

Filvora uses **Semantic Versioning (`MAJOR.MINOR.PATCH`)** with a **single source of truth**: the root [VERSION](VERSION) file.

Django reads `VERSION` in `config/settings.py` and injects `APP_VERSION`, `APP_VERSION_SHORT` (e.g. `v3.1`), `APP_VERSION_FULL` (e.g. `v3.1.0`), and `APP_RELEASE_TAG` (e.g. `v3.1.0-release`) into every template and `window.__appVersion`.

---

## When to Bump vs. When Not to Bump

| Change Type | Bump | Example |
| :--- | :--- | :--- |
| Breaking redesign, architecture overhaul, or incompatible DB/API change | **MAJOR** (`3.x.x` -> `4.0.0`) | Full UI overhaul, auth/model rewrite |
| New user-facing feature or meaningful capability upgrade | **MINOR** (`3.1.0` -> `3.2.0`) | Post-watch rating prompts, franchise diversity engine |
| Bug fix, security fix, UI tweak, performance tweak | **PATCH** (`3.1.0` -> `3.1.1`) | Card rating popover fix, fullscreen overlay fix |
| Docs-only (`README.md`, `CHANGELOG.md`), comments, test-only tweaks, minor refactors | **No app version bump** | Updating docs, fixing flaky test assertions |

### Static Asset Cache-Busting (Separate from App Version)
- Only bump `?v=` on `tailwind.css`, `main.css`, or `main.js` — and `CACHE_NAME` in `static/sw.js` — when those specific static files actually change (so users don't re-download unchanged CSS/JS).

### How to Release a New Version (3 Steps)
1. Edit [VERSION](VERSION) (single line, e.g. `3.1.1`).
2. Add a brief entry under the new heading in `CHANGELOG.md`.
3. Commit and push to `main` (optionally tag `git tag v3.1.1 && git push --tags`).

---

## [3.7.6] - 2027-01-01

### Fixed
- **Old red favicon on video player & stale mirror**:
  - Added full monochrome `?v=3` favicon/icon links (`favicon.svg`, `favicon.ico`, `favicon-16/32/48`, `apple-touch-icon`, `safari-pinned-tab`) and `theme-color` `#09090b` to standalone `templates/playback/watch.html` (and synced `tailwind.css?v=5.9` from `?v=5.3`).
  - Overwrote stale `static/favicon.ico` mirror (old red icon from Sept 2026) with monochrome `static/icons/favicon.ico`.
  - Bumped favicon `?v=2` to `?v=3` across `templates/base.html`, `templates/components/install_app_modal.html`, and `Phone Server Access.html`, updated `browserconfig.xml` tile color to `#09090b`, and bumped `static/sw.js` (`filvora-static-v48`).

---

## [3.7.5] - 2027-01-01

### Fixed
- **Broken/stuck John Wick image & poisoned collections cache** (`apps/tmdb/client.py`):
  - Transient TMDB connection resets during parallel loading caused John Wick (`404609`) to fall back to mock data (`2012 – 2018`, 3 movies) with stale hardcoded dead image paths—and then get locked inside the 6-hour assembled list cache.
  - Replaced John Wick's fallback paths with real TMDB artwork (`/gOa5QhSrMKB4HrBtNUSFz4OjuAT.jpg`, `/fSwYa5q2xRkBoOOjueLpkLf3N1m.jpg`), added a clean single retry in `get_collection()`, flagged mock fallbacks with `is_mock=True`, prevented caching any list containing mock entries, and bumped cache key to `filvora_curated_franchises_v3_*` to flush stale caches immediately.
- **Clipped category chips on `/collections/` desktop**: Moved category chips onto their own full-width row above Status/Sort/Search in `templates/catalog/collections_hub.html` so categories like *Indian Cinema* no longer truncate.

---

## [3.7.4] - 2027-01-01

### Fixed
- **Exclude unreleased & TBA titles from recommendations** (`apps/core/recommendations.py`): Added `_is_item_released()` guard across `_get_collection_parts_recs()` (also skipping sequels without posters like *Pushpa 3 - The Rampage* and *Krrish 4*), `_select_diverse_recs()`, `top_picks`, and `genre_rails`.
- **Accurate `WATCHED` vs `STREAMED` rail badge** (`apps/core/recommendations.py`, `templates/core/recommendations.html`): History-driven recommendation rails now show `WATCHED` when seeded from a manually marked title instead of always showing `STREAMED`.
- Added regression test `test_recommendations_exclude_unreleased_and_posterless_sequels` in `apps/core/tests.py`.

---

## [3.7.3] - 2027-01-01

### Changed
- **Recommendations rail headers & rating pill polish** (`templates/core/recommendations.html`): Prevented rating pills (`5 ★`) from wrapping vertically beside long titles (like *Because You Loved Game of Thrones*), aligned badges cleanly on the right edge (`whitespace-nowrap shrink-0`), replaced oversized section titles with calm uppercase overlines + hairline dividers, and tightened rail vertical padding (`py-3 px-0.5 -my-1`).

---

## [3.7.2] - 2027-01-01

### Added
- **1-Click Mark Saga Watched on `/collections/`** (`templates/catalog/collections_hub.html`): Added a compact eye/check toggle button right next to `Play Next` on every curated and live TMDB search card. Toggles released movies via `/progress/collection/mark-watched/`, updates the card progress bar, status label, `Play Next` visibility, and header counts live, shows a toast with skipped unreleased counts, and opens the saga rating prompt toast immediately.
- Shows subtle `(N released)` hint next to total movie counts when a saga has upcoming unreleased entries (e.g. *The Avengers Saga*, *Spider-Verse*).

---

## [3.7.1] - 2027-01-01

### Fixed
- **Recommendations mobile centering & right-side gap** (`templates/core/recommendations.html`, `static/css/main.css`): Added `.card-grid-fluid` so fixed-width rail cards (`w-36 sm:w-44 md:w-48`) fill CSS grid columns 100% evenly with zero dead right-side gap on mobile, tablet, and desktop. Added `overflow-x: clip` (`.rec-page`), `max-w-7xl mx-auto`, crisp ambient header card, dot-separated metadata, full-width centered 3-column mobile filter bar, and fixed white-on-white rail arrow hover state.
- Split `Streamed` vs `Marked` counts accurately in `apps/core/recommendations.py` stats. Bumped `main.css?v=4.7` and `static/sw.js` (`filvora-static-v47`).

---

## [3.7.0] - 2027-01-01

### Added
- **Separate `Streamed` vs `Marked Watched` Watch History** (`apps/watch/models.py`, `apps/watch/migrations/0007_watchprogress_source.py`, `apps/watch/views.py`, `templates/watch/history.html`):
  - Added `WatchProgress.source` (`'streamed'` | `'manual'`) with an automatic backfill migration tagging existing `7200/7200` completed rows as `'manual'`.
  - Split `/history/` into 3 clean tabs: **Streamed** (real player timeline), **Marked Watched** (clean cards with no fake `2:00:00 / 2:00:00` bar), and **Rated** — plus `?tab=` deep-link support.
  - Streaming a previously marked title cleanly upgrades it to `'streamed'`; batch-marking a saga preserves existing `'streamed'` rows instead of overwriting real timestamps.
  - Made **Clear History** scope-aware (`Clear Streamed` vs `Clear Marked`) so clearing playback history never wipes watched sagas.
  - Excluded `'manual'` rows from real watch-time totals on `/analytics/`.

### Fixed
- **Invisible white play triangle on `/history/`**: Changed `fill-white` inside `bg-white` play buttons to `fill-zinc-950` in `templates/watch/history.html`.

---

## [3.6.0] - 2027-01-01

### Added
- **Season & Series Milestone Rating Prompts** (`apps/core/views.py`, `templates/home/index.html`, `static/js/main.js`):
  - Movies currently in *Continue Watching* are excluded from **Rate What You Watched**.
  - TV series no longer prompt after a single episode (like *Breaking Bad* at S1:E2). They prompt only after finishing **Season 1** (or any full season) or completing the **entire series** (*Mark Series Watched* or all aired seasons finished).
  - Re-asks politely after finishing each newer season or the full series (`Update · Season 2 Complete` / `Series Complete`) with the previous star rating pre-lit (`Was 4/5`) so users can update their score if their mind changed.
  - Per-milestone dismiss keys (`tv:<id>:s1`, `tv:<id>:s2`, `tv:<id>:complete`) so dismissing Season 1 still allows Season 2 and Series Complete prompts later.
  - Bumped `main.js?v=4.5` and `static/sw.js` (`filvora-static-v46`).

---

## [3.5.4] - 2027-01-01

### Changed
- **Rate What You Watched rail redesign** (`templates/home/index.html`, `static/css/main.css`): Added subtle ambient poster glow, specular top-edge depth, larger `w-14 h-20` posters, top-right anchored dismiss button, count badge, and cleaner bare star row with right-aligned rating label (removed bulky nested oval cage).
- **Instant SVG star fill fix** (`static/css/main.css`): Set explicit `fill: #fcd34d !important` on hovered/preview/lit star SVGs and removed staggered transition delay so stars light up instantly in gold with the hover label. Bumped `main.css?v=4.6` and `static/sw.js` (`filvora-static-v45`).

---

## [3.5.3] - 2027-01-01

### Fixed
- **Skip unreleased movies in saga actions & rating prompts** (`apps/tmdb/client.py`, `apps/watch/views.py`, `apps/catalog/views.py`, `apps/core/views.py`, `templates/components/collection_actions_bar.html`, `static/js/main.js`):
  - `Mark Saga Watched` and `Rate Saga` now exclude unreleased/TBA upcoming movies (e.g. *Avengers: Doomsday*, *Avengers: Secret Wars*) using live TMDB `release_date` via `TMDBClient.is_release_date_released()`.
  - Unmarking a completed saga still clears any legacy unreleased rows that were previously marked watched.
  - Saga completion counts and buttons now track released installments clearly (e.g. `Mark 4 Released`, `Released Watched`) while `Add Saga to List` keeps upcoming titles so you can save them.
  - Home **Rate What You Watched** rail now filters out unreleased titles so previously marked upcoming movies never prompt for ratings.
  - Bumped `main.js?v=4.4` and `static/sw.js` (`filvora-static-v44`).

---

## [3.5.2] - 2027-01-01

### Fixed
- **Disappearing inline stars on scroll/click** (`static/js/main.js`, `static/css/main.css`, `templates/home/index.html`, `templates/components/rating_prompt_toast.html`, `templates/playback/watch.html`): `closeAllQuickRatePopovers()` was adding `hidden` to always-visible inline `.quick-rate-popover` star rows (`Rate What You Watched` rail, post-watch toast, and player end-rating modal) on any scroll or outside click. Marked inline widgets with `data-inline-stars="true"` and guarded `closeAllQuickRatePopovers()` so they stay permanently visible.
- **Easier inline rating UX**: Wrapped Home `Rate What You Watched` stars in a visible frosted pill track (`text-zinc-500` instead of `text-zinc-600`) with a live hover rating hint (`1/5 · Skip` to `5/5 · Favorite`). Bumped `main.css?v=4.5`, `main.js?v=4.3`, and `static/sw.js` (`filvora-static-v43`).

---

## [3.5.1] - 2027-01-01

### Changed
- **Collections Spotlight Hero redesign** (`templates/catalog/collections_hub.html`, `apps/catalog/views.py`): Removed blur and stacked metadata pills, brightened backdrop (`opacity-75`, crisp directional scrim), collapsed metadata into a single clean overline + dot-separated line with rating, added compact single-line `Play Next` / `View Saga` CTAs with an `Up next:` cue, and added a mini poster strip highlighting watched films and the next movie to stream.

---

## [3.5.0] - 2026-12-31

### Added
- **Expanded Collections Hub to 80 verified sagas** (`apps/tmdb/client.py`): Added 56 live-TMDB-verified collections across Hollywood blockbusters (*Avatar*, *X-Men*, *Wonder Woman*, *The Hobbit*, *Indiana Jones*, *James Bond*, *Bourne*, *Terminator*, *Mad Max*, *Back to the Future*, *Die Hard*, *Sherlock Holmes*, *Top Gun*, *Doctor Strange*, *Black Panther*, *Ant-Man*, *Venom*, *Wolverine*, *Blade Runner*, *Predator*, *MonsterVerse*, *Kingsman*, *The Equalizer*, *Bad Boys*, *Ocean's*, *Rocky*, *Creed*), **Animation** (*Spider-Verse*, *Kung Fu Panda*, *Toy Story*, *Shrek*, *How to Train Your Dragon*, *Incredibles*, *Frozen*, *Despicable Me*, *Cars*, *Ice Age*), **Horror** (*A Quiet Place*, *The Conjuring*, *Insidious*, *Scream*, *Saw*, *Final Destination*, *IT*), and **Indian Cinema** (*Baahubali*, *K.G.F*, *Pushpa*, *Dhoom*, *Drishyam*, *Hera Pheri*, *Golmaal*, *Singham*, *Krrish*, *Don*, *Munna Bhai*, *Stree*).
- **Live TMDB Collection Search** (`search_collections` in `apps/tmdb/client.py`, `collections_hub` in `apps/catalog/views.py`, `templates/catalog/collections_hub.html`): Searching on `/collections/` now surfaces a **More from TMDB** section hydrated in parallel beyond the curated library, with duplicate exclusion and a search clear button.
- **Category Count Badges & New Categories**: Added `Animation`, `Horror`, and `Indian Cinema` filter chips with live `tabular-nums` counts on every chip.

### Changed
- **Parallel Loading & List Caching**: Rewrote `get_curated_franchises()` to fetch collections in parallel (`ThreadPoolExecutor(max_workers=10)`) with a 6-hour L1/L2 assembled cache (`filvora_curated_franchises_v2_*`) and automatic fallback to first movie part artwork when a collection lacks its own backdrop/poster.
- **Collections Hub Polish**: Added `loading="lazy" decoding="async"` to card artwork, fixed `h-13` -> `h-14` thumbnails, and cleaned leftover neon glow shadows on progress bars to crisp monochrome white.

---

## [3.4.1] - 2026-12-31

### Fixed
- **Curated Collections TMDB ID mappings** (`apps/tmdb/client.py`): Fixed 6 mismatched franchise IDs (and fallback poster/backdrop paths) on `/collections/` — Mission: Impossible Series (`87359`), The Matrix Saga (`2344`), Iron Man Trilogy (`131292`), Captain America Saga (`131295`, renamed from Trilogy for 4 movies), The Hunger Games Saga (`131635`), and The Godfather Trilogy (`230`).
- Added regression test `test_curated_franchise_ids_unique_and_accurate` in `apps/catalog/tests.py`.

---

## [3.4.0] - 2026-12-31

### Changed
- **Complete site-wide monochrome UI sweep (43 templates)**:
  - Redesigned **Admin Dashboard** (`/admin/dashboard/`), **Django Admin header & index** (`admin/base_site.html`, `admin/index.html` — removed legacy indigo/purple gradients, red `#e50914` button, and emoji), **Watch History** (`/history/`), **Recommendations** (`/recommendations/`), **Analytics** (`/analytics/`), **My Library** (`/library/`), **Profiles** (`/accounts/profiles/`), **Phone Server Hub** (`/server-hub/`), **Playback Diagnostics** (`/watch/diagnostics/`), **Discover**, **Browse**, **Detail**, **Navbar**, **Modals**, and **403/404/500** pages to Filvora's disciplined `#09090b` / `zinc` / hairline `white/[0.08]` / white-pill CTA design system.
  - Updated `base.html` anti-FOUC inline background from `#030712` to `#09090b`.

---

## [3.3.0] - 2026-12-31

### Changed
- **Preserve individual ratings when rating a saga**: `rate_collection` now only fills **unrated** movies in the collection (keeping any existing `5★`/`3★` ratings untouched), displays the computed average score (e.g. `4.3/5 Avg`) when ratings are mixed, and syncs only newly rated cards live.
- **Franchise-deduplicated genre affinity**: `RecommendationEngine.get_user_affinity_genres()` now deduplicates by franchise inside each signal bucket (progress, library, ratings) so an 8-film saga counts once toward your top genres instead of taking 8 of 10 slots.

---

## [3.2.1] - 2026-12-31

### Fixed
- **Saga rating sync & cache invalidation**:
  - `rate_collection` and `remove_collection_rating` now immediately invalidate the `user_affinity_genres` cache and safely handle `application/json; charset=utf-8` / empty `collection_id` payloads.
  - Rating a saga from the floating toast now updates the `collection_actions_bar` pill (`X/5 Saga Rated`) and clears matching Home `Rate What You Watched` cards live.

---

## [3.2.0] - 2026-12-31

### Added
- **Split Trending Charts on Home**: Replaced the single movies-only `Trending Programme` rail with dedicated **`Trending Movies`** (`/trending/movie/day`) and **`Trending Series`** (`/trending/tv/day`, filtering out news/talk genres) rails, both styled with outlined `Instrument Serif` numerals.

---

## [3.1.0] - 2026-12-31

### Added
- **Single-source-of-truth versioning**: Added root `VERSION` file, `apps.core.context_processors.app_version_context`, `window.__appVersion`, and dynamic version checks in `apps/core/tests.py`.
- **Post-watch rating prompts**:
  - Home **`Rate What You Watched`** compact inline rail for unrated completed titles (with `×` dismiss memory).
  - Non-blocking floating **`#rating-prompt-toast`** on Mark as Watched and whole-saga completion (pauses on hover).
  - Fullscreen-safe **`#end-rating-modal`** in the video player for movies and final episodes (reveals 2 Watch Next picks after 4-5 stars).
  - Immediate `RecommendationEngine` affinity cache invalidation when saving or removing ratings.
- **Smarter recommendation diversity**:
  - Normalized franchise root detection (`_extract_title_root`) and per-rail franchise caps (max 1 sequel/franchise per rail).
  - Chronological next-only sequel prioritization (`max_parts=1`) instead of dumping whole collections ahead of recommendations.
  - Excluded 1-2 star disliked titles from `WatchProgress` recommendation seeds and penalized their franchises.
- **Star cascade hover animations**: Pure-CSS left-to-right amber cascade (`:has(~ .star-opt:hover)`), spring-pop bounce, and popover entrance animation.

### Fixed
- **Security**: Protected `/server-hub/`, `/server-hub/log/`, `/server-access/`, and `/phone-server/` with `staff_member_required`; HTML-escaped server log output.
- **Playback**:
  - Fixed overlay sticking in fullscreen (added F11/macOS native fullscreen detection, iframe `blur` auto-hide, and safety sweep).
  - Disabled `#embed-fullscreen-hotspot` so native embed Quality / Captions / Settings controls remain unobstructed.
  - Hardened `/progress/save/` beacon against missing/invalid `tmdb_id` payloads.
- **Card & detail UI**:
  - Redesigned movie/series card hover overlays, Official Franchise Saga rail, batch actions bar, and `detail_watch_button` to v3.0 monochrome styling.
  - Fixed card star rating popover clipping (`overflow-hidden` / `backdrop-blur`) and duplicate DOM ID targeting by portaling to `document.body`.
  - Made movie and series detail heroes fill `100svh` (up to `1080px`) in F11 fullscreen.
  - Fixed broken `openQuickPeekModal` call on `collection_detail.html` and cleaned legacy `amber-*`/`emerald-*`/`brand-*` accents.
  - Fixed Spotlight modal height clipping at `1280x800` and unconditional `Escape` dismissal.
  - Updated browse pagination pills to monochrome glass and displayed active genre names in browse headings.

---

## [3.0.0] - 2026-12-26
- Full theatrical monochrome UI redesign (`#09090b`, `Instrument Serif` Trending Programme, `100svh` Home hero, edge-to-edge detail heroes, minimal cinema video player, unified monochrome mobile dock, and monochrome favicon/PWA icon suite).
