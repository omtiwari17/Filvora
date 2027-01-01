/**
 * Filvora v3.0 - Core Application JavaScript
 */

document.addEventListener("DOMContentLoaded", () => {
    initCsrfSync();
    initNavbar();
    initKeyboardShortcuts();
    initHorizontalRails();
    initHeroSpotlight();
    initPosterFadeIn();
    initCatalogView();
    initHtmxFeedback();
    initNetworkMonitor();
    initGuestMigrationNotice();
    initGuestWatchlist();
    syncGuestStorageIfAuthenticated();
});

function initPosterFadeIn(root = document) {
    root.querySelectorAll('img.poster-fade').forEach(img => {
        if (img.complete) {
            img.classList.add('is-loaded');
        } else {
            img.addEventListener('load', () => img.classList.add('is-loaded'), { once: true });
            img.addEventListener('error', () => img.classList.add('is-loaded'), { once: true });
        }
    });
}
document.addEventListener('htmx:afterSwap', (e) => {
    if (e.target) initPosterFadeIn(e.target);
    initCatalogView();
    const targetId = (e.detail && e.detail.target && e.detail.target.id) || (e.target && e.target.id);
    if (targetId === 'spotlight-results') {
        const items = Array.from(document.querySelectorAll('#spotlight-results .spotlight-item'));
        if (items.length > 0) {
            __spotlightSelectedIndex = 0;
            updateSpotlightSelection(items, 0, false);
            const statusText = document.getElementById('spotlight-status-text');
            if (statusText) statusText.textContent = `${items.length} titles found`;
        } else {
            __spotlightSelectedIndex = -1;
            resetSpotlightPreview();
        }
    }
});

// --- Navbar & Navigation ---
function initNavbar() {
    const navbar = document.querySelector('nav');
    if (navbar) {
        const handleScroll = () => {
            if (window.scrollY > 36) {
                navbar.classList.add('bg-zinc-950/90', 'backdrop-blur-xl', 'border-b', 'border-white/[0.08]', 'shadow-2xl');
                navbar.classList.remove('bg-gradient-to-b', 'from-black/90', 'via-black/50', 'to-transparent');
            } else {
                navbar.classList.remove('bg-zinc-950/90', 'backdrop-blur-xl', 'border-b', 'border-white/[0.08]', 'shadow-2xl');
                navbar.classList.add('bg-gradient-to-b', 'from-black/90', 'via-black/50', 'to-transparent');
            }
        };
        window.addEventListener('scroll', handleScroll, { passive: true });
        handleScroll();
    }

    // Dismiss search dropdown when clicking outside
    document.addEventListener('click', (e) => {
        const searchContainer = document.getElementById('navbar-search-container');
        const dropdown = document.getElementById('search-results-dropdown');
        if (searchContainer && dropdown && !searchContainer.contains(e.target)) {
            dropdown.classList.add('hidden');
        }
    });

    // Highlight active nav links based on current path
    const currentPath = window.location.pathname;
    document.querySelectorAll('.nav-link').forEach(link => {
        const href = link.getAttribute('href');
        if (href === currentPath || (href !== '/' && currentPath.startsWith(href))) {
            link.classList.add('text-white', 'font-semibold', 'bg-white/10', 'border-white/15');
            link.classList.remove('text-gray-300', 'border-transparent');
        }
    });
}

// --- Mobile Haptic Touch Feedback (Web Vibration API) ---
function triggerHaptic(duration = 10) {
    if (typeof window !== 'undefined' && typeof navigator !== 'undefined' && 'vibrate' in navigator) {
        try {
            navigator.vibrate(duration);
        } catch (e) {}
    }
}
window.triggerHaptic = triggerHaptic;

// --- Phase 2: Command-K Spotlight Omnibar Engine ---
let __spotlightSelectedIndex = -1;
let __spotlightDefaultViewHtml = null;

function getRecentSearchesStorageKey() {
    const pid = window.__activeProfileId || 'guest';
    return pid === 'guest'
        ? 'filvora_recent_searches_guest'
        : `filvora_recent_searches_profile_${pid}`;
}

function getRecentSearches() {
    const key = getRecentSearchesStorageKey();
    try {
        let raw = localStorage.getItem(key);
        if (raw === null) {
            const legacy = localStorage.getItem('filvora_recent_searches');
            if (legacy) {
                localStorage.setItem(key, legacy);
                localStorage.removeItem('filvora_recent_searches');
                raw = legacy;
            }
        }
        return JSON.parse(raw || '[]');
    } catch (e) {
        return [];
    }
}

function saveRecentSearch(term) {
    if (!term || typeof term !== 'string') return;
    const clean = term.trim();
    if (clean.length < 2) return;
    try {
        let recents = getRecentSearches().filter(t => t.toLowerCase() !== clean.toLowerCase());
        recents.unshift(clean);
        if (recents.length > 8) recents = recents.slice(0, 8);
        localStorage.setItem(getRecentSearchesStorageKey(), JSON.stringify(recents));
    } catch (e) {}
}

function removeRecentSearch(term, event) {
    if (event) event.stopPropagation();
    try {
        let recents = getRecentSearches().filter(t => t.toLowerCase() !== term.toLowerCase());
        localStorage.setItem(getRecentSearchesStorageKey(), JSON.stringify(recents));
        renderRecentSearches();
    } catch (e) {}
}

function clearAllRecentSearches(event) {
    if (event) event.stopPropagation();
    try {
        localStorage.removeItem(getRecentSearchesStorageKey());
        renderRecentSearches();
    } catch (e) {}
}

function selectRecentSearch(term) {
    const input = document.getElementById('spotlight-input');
    if (!input) return;
    input.value = term;
    const clearBtn = document.getElementById('spotlight-clear-btn');
    if (clearBtn) clearBtn.classList.remove('hidden');
    
    // Trigger HTMX search
    if (window.htmx) {
        window.htmx.ajax('GET', '/search/suggest/?q=' + encodeURIComponent(term), {
            target: '#spotlight-results',
            swap: 'innerHTML'
        });
    }
}

function renderRecentSearches() {
    const container = document.getElementById('spotlight-recents-container');
    const list = document.getElementById('spotlight-recents-list');
    if (!container || !list) return;
    const recents = getRecentSearches();
    if (!recents || recents.length === 0) {
        container.classList.add('hidden');
        list.innerHTML = '';
        return;
    }
    container.classList.remove('hidden');
    list.innerHTML = recents.map(term => `
        <div class="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-zinc-900 border border-white/10 text-xs text-zinc-300 hover:text-white hover:border-white/20 transition cursor-pointer group" onclick="selectRecentSearch('${term.replace(/'/g, "\\'")}')">
            <span>${term}</span>
            <button type="button" onclick="removeRecentSearch('${term.replace(/'/g, "\\'")}', event)" class="text-zinc-500 hover:text-white font-bold ml-0.5" title="Remove">&times;</button>
        </div>
    `).join('');
}

function resetSpotlightPreview() {
    const pane = document.getElementById('spotlight-preview-content');
    if (!pane) return;
    pane.innerHTML = `
        <div class="h-full flex flex-col justify-between p-3 text-center rounded-xl bg-zinc-900/40 border border-white/[0.04]">
            <div class="space-y-3 pt-6">
                <div class="w-12 h-12 rounded-2xl bg-white/[0.06] border border-white/[0.1] flex items-center justify-center mx-auto text-zinc-200">
                    <svg class="w-6 h-6" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                        <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M21 21l-6-6m2-5a7 7 0 11-14 0 7 7 0 0114 0z"/>
                    </svg>
                </div>
                <h3 class="text-sm font-bold text-zinc-100">Filvora Omni-Search</h3>
                <p class="text-xs text-zinc-400 leading-relaxed max-w-xs mx-auto">
                    Search thousands of blockbusters, TV series, actors, and directors with live instant keyboard preview.
                </p>
            </div>
            <div class="space-y-1.5 pb-2 pt-6 border-t border-white/[0.04]">
                <div class="text-[10px] font-mono text-zinc-500 uppercase tracking-wider">Keyboard Pro Tip</div>
                <p class="text-[11px] text-zinc-400">
                    Press <kbd class="px-1.5 py-0.5 rounded bg-zinc-800 border border-white/10 text-zinc-300 font-mono text-[10px]">⇧ ↵</kbd> on any title to start streaming immediately.
                </p>
            </div>
        </div>
    `;
    const statusText = document.getElementById('spotlight-status-text');
    if (statusText) statusText.textContent = 'Filvora Spotlight';
}

const __spotlightMetaCache = new Map();
let __spotlightMetaTimer = null;
let __spotlightMetaSeq = 0;

function escapeHtmlAttr(str) {
    return String(str || '')
        .replace(/&/g, '&amp;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#39;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;');
}

function isGuestLibrarySaved(tmdbId, normType) {
    try {
        const list = JSON.parse(localStorage.getItem('filvora_guest_watchlist') || '[]');
        return list.some(x => String(x.tmdb_id) === String(tmdbId) && (x.media_type || 'movie') === normType);
    } catch (e) {
        return false;
    }
}

function renderSpotlightLibraryBtnState(btn, inLibrary) {
    if (!btn) return;
    btn.dataset.inLibrary = inLibrary ? '1' : '0';
    if (inLibrary) {
        btn.className = 'flex items-center justify-center gap-1.5 py-2 px-2.5 rounded-xl bg-emerald-500/15 hover:bg-emerald-500/25 text-emerald-300 border border-emerald-500/40 text-[11px] font-semibold transition active:scale-[0.98] cursor-pointer';
        btn.innerHTML = `
            <svg class="w-3.5 h-3.5 shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="2.5"><path stroke-linecap="round" stroke-linejoin="round" d="M5 13l4 4L19 7"/></svg>
            <span class="truncate">In List</span>
        `;
    } else {
        btn.className = 'flex items-center justify-center gap-1.5 py-2 px-2.5 rounded-xl bg-zinc-800/80 hover:bg-zinc-700 text-zinc-200 hover:text-white border border-white/10 text-[11px] font-semibold transition active:scale-[0.98] cursor-pointer';
        btn.innerHTML = `
            <svg class="w-3.5 h-3.5 shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="2"><path stroke-linecap="round" stroke-linejoin="round" d="M12 4v16m8-8H4"/></svg>
            <span class="truncate">My List</span>
        `;
    }
}

function renderSpotlightWatchedBtnState(btn, isWatched) {
    if (!btn) return;
    btn.dataset.isWatched = isWatched ? '1' : '0';
    if (isWatched) {
        btn.className = 'flex items-center justify-center gap-1.5 py-2 px-2.5 rounded-xl bg-emerald-500/15 hover:bg-emerald-500/25 text-emerald-300 border border-emerald-500/40 text-[11px] font-semibold transition active:scale-[0.98] cursor-pointer';
        btn.innerHTML = `
            <svg class="w-3.5 h-3.5 shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="2.5"><path stroke-linecap="round" stroke-linejoin="round" d="M5 13l4 4L19 7"/></svg>
            <span class="truncate">Seen</span>
        `;
    } else {
        btn.className = 'flex items-center justify-center gap-1.5 py-2 px-2.5 rounded-xl bg-zinc-800/80 hover:bg-zinc-700 text-zinc-200 hover:text-white border border-white/10 text-[11px] font-semibold transition active:scale-[0.98] cursor-pointer';
        btn.innerHTML = `
            <svg class="w-3.5 h-3.5 shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="2"><path stroke-linecap="round" stroke-linejoin="round" d="M15 12a3 3 0 11-6 0 3 3 0 016 0z"/><path stroke-linecap="round" stroke-linejoin="round" d="M2.458 12C3.732 7.943 7.523 5 12 5c4.478 0 8.268 2.943 9.542 7-1.274 4.057-5.064 7-9.542 7-4.477 0-8.268-2.943-9.542-7z"/></svg>
            <span class="truncate">Mark Seen</span>
        `;
    }
}

async function toggleSpotlightLibrary(btn) {
    if (!btn) return;
    const tmdbId = btn.dataset.tmdbId;
    const normType = btn.dataset.mediaType || 'movie';
    const title = btn.dataset.title || '';
    if (!tmdbId) return;

    triggerHaptic(10);

    if (!window.__isUserAuthenticated) {
        if (typeof toggleGuestWatchlist === 'function') {
            toggleGuestWatchlist(btn, tmdbId, normType, title);
        }
        const savedNow = isGuestLibrarySaved(tmdbId, normType);
        renderSpotlightLibraryBtnState(btn, savedNow);
        return;
    }

    const csrfToken = typeof getCookie === 'function' ? getCookie('csrftoken') : '';
    const formData = new URLSearchParams();
    formData.append('tmdb_id', tmdbId);
    formData.append('media_type', normType);
    formData.append('variant', 'json');

    try {
        const res = await fetch('/library/toggle/', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/x-www-form-urlencoded',
                'Accept': 'application/json',
                'X-CSRFToken': csrfToken || ''
            },
            body: formData.toString()
        });
        if (!res.ok) throw new Error('Failed');
        const data = await res.json();
        const saved = !!data.in_library;
        renderSpotlightLibraryBtnState(btn, saved);

        const cacheKey = `${normType}:${tmdbId}`;
        if (__spotlightMetaCache.has(cacheKey)) {
            __spotlightMetaCache.get(cacheKey).in_library = saved;
        }
        if (typeof showToast === 'function') {
            showToast(saved ? `Added "${title}" to My List` : `Removed "${title}" from My List`, saved ? 'success' : 'info');
        }
    } catch (err) {
        if (typeof showToast === 'function') {
            showToast('Could not update library. Please try again.', 'error');
        }
    }
}
window.toggleSpotlightLibrary = toggleSpotlightLibrary;

async function toggleSpotlightWatched(btn) {
    if (!btn) return;
    const tmdbId = btn.dataset.tmdbId;
    const normType = btn.dataset.mediaType || 'movie';
    const title = btn.dataset.title || '';
    if (!tmdbId) return;

    triggerHaptic(10);

    if (!window.__isUserAuthenticated) {
        if (typeof promptAuthModal === 'function') {
            closeSpotlightModal();
            promptAuthModal('Mark as Watched', `Sign in to mark "${title}" as watched and sync your history.`);
        }
        return;
    }

    const csrfToken = typeof getCookie === 'function' ? getCookie('csrftoken') : '';
    try {
        const res = await fetch('/progress/toggle-watched/', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                'Accept': 'application/json',
                'X-CSRFToken': csrfToken || ''
            },
            body: JSON.stringify({ tmdb_id: parseInt(tmdbId, 10), media_type: normType, variant: 'json' })
        });
        if (!res.ok) throw new Error('Failed');
        const data = await res.json();
        const watched = !!data.is_watched;
        renderSpotlightWatchedBtnState(btn, watched);

        const cacheKey = `${normType}:${tmdbId}`;
        if (__spotlightMetaCache.has(cacheKey)) {
            __spotlightMetaCache.get(cacheKey).is_watched = watched;
        }
        if (typeof showToast === 'function') {
            showToast(watched ? `Marked "${title}" as watched` : `Unmarked "${title}" as watched`, watched ? 'success' : 'info');
        }
    } catch (err) {
        if (typeof showToast === 'function') {
            showToast('Could not update watch status.', 'error');
        }
    }
}
window.toggleSpotlightWatched = toggleSpotlightWatched;

function openSpotlightTrailer(normType, tmdbId, title) {
    closeSpotlightModal();
    if (typeof openTrailerFor === 'function') {
        openTrailerFor(normType, tmdbId, title);
    }
}
window.openSpotlightTrailer = openSpotlightTrailer;

function applySpotlightMetaToPane(meta, tmdbId, normType) {
    const castContainer = document.getElementById('spotlight-cast-list');
    const runtimeBadge = document.getElementById('spotlight-runtime-badge');
    const genresRow = document.getElementById('spotlight-genres-row');
    const libBtn = document.getElementById('spotlight-library-btn');
    const watchBtn = document.getElementById('spotlight-watched-btn');

    if (runtimeBadge && meta.runtime_label) {
        runtimeBadge.textContent = meta.runtime_label;
        runtimeBadge.classList.remove('hidden');
    }

    if (genresRow && Array.isArray(meta.genres) && meta.genres.length) {
        genresRow.innerHTML = meta.genres.map(g =>
            `<span class="px-1.5 py-0.5 rounded bg-zinc-800/70 border border-white/[0.06] text-[10px] font-mono text-zinc-400">${escapeHtmlAttr(g)}</span>`
        ).join('');
        genresRow.classList.remove('hidden');
    }

    if (libBtn) {
        const saved = window.__isUserAuthenticated ? !!meta.in_library : isGuestLibrarySaved(tmdbId, normType);
        renderSpotlightLibraryBtnState(libBtn, saved);
    }

    if (watchBtn) {
        renderSpotlightWatchedBtnState(watchBtn, !!meta.is_watched);
    }

    if (castContainer) {
        const cast = Array.isArray(meta.top_cast) ? meta.top_cast : [];
        if (!cast.length) {
            castContainer.innerHTML = `<span class="text-[11px] text-zinc-500 font-mono">Cast info unavailable</span>`;
        } else {
            castContainer.innerHTML = cast.map(actor => {
                const avatar = actor.profile_path
                    ? `<img src="https://image.tmdb.org/t/p/w185${escapeHtmlAttr(actor.profile_path)}" alt="${escapeHtmlAttr(actor.name)}" class="w-5 h-5 rounded-full object-cover shrink-0 ring-1 ring-white/15">`
                    : `<span class="w-5 h-5 rounded-full bg-zinc-800 flex items-center justify-center text-[9px] font-bold text-zinc-400 shrink-0">${escapeHtmlAttr((actor.name || '?')[0])}</span>`;
                const roleTitle = actor.character ? `${actor.name} as ${actor.character}` : actor.name;
                return `
                    <a href="/person/${actor.id}/"
                       onclick="closeSpotlightModal();"
                       title="${escapeHtmlAttr(roleTitle)}"
                       class="inline-flex items-center gap-1.5 pl-1 pr-2 py-1 rounded-full bg-zinc-800/80 hover:bg-zinc-700 border border-white/[0.08] hover:border-white/20 text-[11px] text-zinc-200 hover:text-white transition max-w-[140px]">
                        ${avatar}
                        <span class="truncate font-medium">${escapeHtmlAttr(actor.name)}</span>
                    </a>
                `;
            }).join('');
        }
    }
}

function fetchSpotlightMeta(tmdbId, normType) {
    if (!tmdbId) return;
    const cacheKey = `${normType}:${tmdbId}`;
    if (__spotlightMetaCache.has(cacheKey)) {
        applySpotlightMetaToPane(__spotlightMetaCache.get(cacheKey), tmdbId, normType);
        return;
    }

    if (__spotlightMetaTimer) clearTimeout(__spotlightMetaTimer);
    const seq = ++__spotlightMetaSeq;
    __spotlightMetaTimer = setTimeout(async () => {
        try {
            const res = await fetch(`/spotlight/meta/${normType}/${tmdbId}/`, {
                headers: { 'Accept': 'application/json' }
            });
            if (!res.ok) return;
            const meta = await res.json();
            __spotlightMetaCache.set(cacheKey, meta);
            if (seq === __spotlightMetaSeq) {
                applySpotlightMetaToPane(meta, tmdbId, normType);
            }
        } catch (e) {
            const castContainer = document.getElementById('spotlight-cast-list');
            if (castContainer && seq === __spotlightMetaSeq) {
                castContainer.innerHTML = '';
            }
        }
    }, 120);
}

function updateSpotlightPreview(itemEl) {
    const pane = document.getElementById('spotlight-preview-content');
    if (!pane || !itemEl || !itemEl.dataset) return;

    const id = itemEl.dataset.id || '';
    const title = itemEl.dataset.title || '';
    const type = itemEl.dataset.type || '';
    const normType = type === 'series' ? 'tv' : 'movie';
    const year = itemEl.dataset.year || '';
    const rating = itemEl.dataset.rating || '';
    const cert = itemEl.dataset.cert || '';
    const poster = itemEl.dataset.poster || '';
    const backdrop = itemEl.dataset.backdrop || '';
    const overview = itemEl.dataset.overview || '';
    const url = itemEl.dataset.url || '#';
    const watchUrl = itemEl.dataset.watchUrl || '';
    const knownFor = itemEl.dataset.knownFor || '';

    if (type === 'person') {
        pane.innerHTML = `
            <div class="h-full flex flex-col justify-between space-y-4">
                <div class="space-y-4 text-center pt-4">
                    <div class="w-24 h-24 rounded-full overflow-hidden bg-zinc-900 ring-2 ring-white/10 mx-auto shadow-xl">
                        ${poster ? `<img src="${escapeHtmlAttr(poster)}" alt="${escapeHtmlAttr(title)}" class="w-full h-full object-cover">` : `<div class="w-full h-full flex items-center justify-center text-zinc-600 bg-zinc-900"><svg class="w-8 h-8" fill="none" viewBox="0 0 24 24" stroke="currentColor"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M16 7a4 4 0 11-8 0 4 4 0 018 0zM12 14a7 7 0 00-7 7h14a7 7 0 00-7-7z"/></svg></div>`}
                    </div>
                    <div>
                        <span class="inline-block px-2 py-0.5 rounded-full bg-emerald-500/10 text-emerald-400 border border-emerald-500/20 text-[10px] font-mono uppercase tracking-wider mb-1.5">Cast &amp; Crew</span>
                        <h3 class="text-base font-bold text-white">${escapeHtmlAttr(title)}</h3>
                        ${knownFor ? `<p class="text-xs text-zinc-400 font-mono mt-1">${escapeHtmlAttr(knownFor)}</p>` : ''}
                    </div>
                </div>
                <div class="pt-4 border-t border-white/[0.06] space-y-2">
                    <a href="${escapeHtmlAttr(url)}" onclick="closeSpotlightModal()" class="w-full flex items-center justify-center gap-2 py-2.5 px-4 rounded-xl bg-zinc-800 hover:bg-zinc-700 text-xs font-semibold text-white border border-white/10 transition shadow-sm">
                        <span>View Filmography &amp; Credits</span>
                        <svg class="w-3.5 h-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="2"><path stroke-linecap="round" stroke-linejoin="round" d="M14 5l7 7m0 0l-7 7m7-7H3"/></svg>
                    </a>
                </div>
            </div>
        `;
        return;
    }

    // Movies and Series
    const heroBg = backdrop || poster;
    const guestSaved = !window.__isUserAuthenticated && isGuestLibrarySaved(id, normType);

    pane.innerHTML = `
        <div class="h-full flex flex-col justify-between space-y-3">
            <div class="space-y-2.5">
                <!-- Hero Artwork Header -->
                <div class="relative w-full h-28 rounded-xl overflow-hidden bg-zinc-900 ring-1 ring-white/10 shadow-lg">
                    ${heroBg ? `<img src="${escapeHtmlAttr(heroBg)}" alt="${escapeHtmlAttr(title)}" class="w-full h-full object-cover scale-105 filter blur-[0.5px] opacity-80">` : `<div class="w-full h-full bg-gradient-to-t from-zinc-900 to-zinc-800"></div>`}
                    <div class="absolute inset-0 bg-gradient-to-t from-zinc-950 via-zinc-950/60 to-transparent"></div>
                    <div class="absolute bottom-2 left-3 right-3 flex items-end gap-2.5">
                        ${poster ? `
                            <div class="w-10 h-14 rounded-md overflow-hidden bg-zinc-900 ring-1 ring-white/20 shadow-md shrink-0">
                                <img src="${escapeHtmlAttr(poster)}" alt="${escapeHtmlAttr(title)}" class="w-full h-full object-cover">
                            </div>
                        ` : ''}
                        <div class="min-w-0 flex-1">
                            <span class="inline-block px-1.5 py-0.2 rounded bg-black/60 border border-white/20 text-[9px] font-mono uppercase tracking-wider text-zinc-300 mb-0.5">
                                ${type === 'series' ? 'TV Series' : 'Movie'}
                            </span>
                            <h3 class="text-sm font-bold text-white truncate leading-tight">${escapeHtmlAttr(title)}</h3>
                        </div>
                    </div>
                </div>

                <!-- Meta Badges -->
                <div class="flex items-center gap-1.5 flex-wrap text-xs">
                    ${year ? `<span class="px-2 py-0.5 rounded-md bg-zinc-800/80 border border-white/10 text-zinc-300 font-mono text-[11px]">${escapeHtmlAttr(year)}</span>` : ''}
                    ${rating ? `
                        <span class="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-amber-500/10 border border-amber-500/20 text-amber-300 font-mono font-bold text-[11px]">
                            <svg class="w-3 h-3 fill-amber-400 text-amber-400 shrink-0" viewBox="0 0 24 24"><path d="M12 17.27L18.18 21l-1.64-7.03L22 9.24l-7.19-.61L12 2 9.19 8.63 2 9.24l5.46 4.73L5.82 21z"/></svg>
                            <span>${escapeHtmlAttr(rating)}</span>
                        </span>
                    ` : ''}
                    ${cert ? `<span class="px-1.5 py-0.5 rounded-md bg-zinc-800/80 border border-white/10 text-zinc-300 font-mono text-[11px]">${escapeHtmlAttr(cert)}</span>` : ''}
                    <span id="spotlight-runtime-badge" class="hidden px-1.5 py-0.5 rounded-md bg-zinc-800/80 border border-white/10 text-zinc-300 font-mono text-[11px]"></span>
                </div>

                <!-- Dynamic Genres Row -->
                <div id="spotlight-genres-row" class="hidden flex items-center gap-1 flex-wrap"></div>

                <!-- Storyline Synopsis -->
                ${overview ? `
                    <div class="space-y-1">
                        <span class="text-[10px] font-mono uppercase tracking-wider text-zinc-500 font-semibold">Storyline</span>
                        <p class="text-xs text-zinc-300/90 leading-relaxed line-clamp-3 font-normal">${escapeHtmlAttr(overview)}</p>
                    </div>
                ` : ''}

                <!-- Top Cast / Actors Quick Access -->
                <div class="space-y-1.5 pt-0.5">
                    <span class="text-[10px] font-mono uppercase tracking-wider text-zinc-500 font-semibold">Top Cast</span>
                    <div id="spotlight-cast-list" class="flex flex-wrap gap-1.5 min-h-[26px]">
                        <span class="h-6 w-24 rounded-full skeleton-shimmer inline-block"></span>
                        <span class="h-6 w-20 rounded-full skeleton-shimmer inline-block"></span>
                        <span class="h-6 w-24 rounded-full skeleton-shimmer inline-block"></span>
                    </div>
                </div>
            </div>

            <!-- Primary & Quick-Access Actions -->
            <div class="pt-2.5 border-t border-white/[0.06] space-y-2">
                ${watchUrl ? `
                    <a href="${escapeHtmlAttr(watchUrl)}" onclick="closeSpotlightModal()" class="w-full flex items-center justify-center gap-2 py-2.5 px-4 rounded-full bg-white hover:bg-zinc-200 text-zinc-950 font-semibold text-xs shadow-lg shadow-black/40 transition active:scale-[0.98]">
                        <svg class="w-3.5 h-3.5 fill-zinc-950" viewBox="0 0 24 24"><path d="M8 5v14l11-7z"/></svg>
                        <span>Stream Now</span>
                        <kbd class="text-[9px] bg-black/10 text-zinc-950 px-1 py-0.2 rounded font-sans ml-1">↵</kbd>
                    </a>
                ` : ''}

                <!-- Quick Access Row: My List + Mark Seen + Trailer -->
                <div class="grid grid-cols-3 gap-1.5">
                    <button type="button"
                            id="spotlight-library-btn"
                            data-tmdb-id="${escapeHtmlAttr(id)}"
                            data-media-type="${normType}"
                            data-title="${escapeHtmlAttr(title)}"
                            onclick="toggleSpotlightLibrary(this);"
                            class="flex items-center justify-center gap-1.5 py-2 px-2.5 rounded-xl bg-zinc-800/80 hover:bg-zinc-700 text-zinc-200 hover:text-white border border-white/10 text-[11px] font-semibold transition active:scale-[0.98] cursor-pointer">
                        <svg class="w-3.5 h-3.5 shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="2"><path stroke-linecap="round" stroke-linejoin="round" d="M12 4v16m8-8H4"/></svg>
                        <span class="truncate">My List</span>
                    </button>

                    <button type="button"
                            id="spotlight-watched-btn"
                            data-tmdb-id="${escapeHtmlAttr(id)}"
                            data-media-type="${normType}"
                            data-title="${escapeHtmlAttr(title)}"
                            onclick="toggleSpotlightWatched(this);"
                            class="flex items-center justify-center gap-1.5 py-2 px-2.5 rounded-xl bg-zinc-800/80 hover:bg-zinc-700 text-zinc-200 hover:text-white border border-white/10 text-[11px] font-semibold transition active:scale-[0.98] cursor-pointer">
                        <svg class="w-3.5 h-3.5 shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="2"><path stroke-linecap="round" stroke-linejoin="round" d="M15 12a3 3 0 11-6 0 3 3 0 016 0z"/><path stroke-linecap="round" stroke-linejoin="round" d="M2.458 12C3.732 7.943 7.523 5 12 5c4.478 0 8.268 2.943 9.542 7-1.274 4.057-5.064 7-9.542 7-4.477 0-8.268-2.943-9.542-7z"/></svg>
                        <span class="truncate">Mark Seen</span>
                    </button>

                    <button type="button"
                            id="spotlight-trailer-btn"
                            onclick="openSpotlightTrailer('${normType}', '${escapeHtmlAttr(id)}', '${escapeHtmlAttr(title).replace(/'/g, "\\'")}');"
                            class="flex items-center justify-center gap-1.5 py-2 px-2.5 rounded-xl bg-zinc-800/80 hover:bg-zinc-700 text-zinc-200 hover:text-white border border-white/10 text-[11px] font-semibold transition active:scale-[0.98] cursor-pointer">
                        <svg class="w-3.5 h-3.5 text-zinc-200 shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="2"><path stroke-linecap="round" stroke-linejoin="round" d="M14.752 11.168l-3.197-2.132A1 1 0 0010 9.87v4.263a1 1 0 001.555.832l3.197-2.132a1 1 0 000-1.664z"/><path stroke-linecap="round" stroke-linejoin="round" d="M21 12a9 9 0 11-18 0 9 9 0 0118 0z"/></svg>
                        <span class="truncate">Trailer</span>
                    </button>
                </div>

                <a href="${escapeHtmlAttr(url)}" onclick="closeSpotlightModal()" class="w-full flex items-center justify-center gap-1.5 py-2 px-3 rounded-xl bg-zinc-900/80 hover:bg-zinc-800 text-xs text-zinc-300 hover:text-white border border-white/10 transition">
                    <span>View Full Details</span>
                    <svg class="w-3 h-3 text-zinc-400" fill="none" viewBox="0 0 24 24" stroke="currentColor"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M9 5l7 7-7 7"/></svg>
                </a>
            </div>
        </div>
    `;

    if (guestSaved) {
        renderSpotlightLibraryBtnState(document.getElementById('spotlight-library-btn'), true);
    }

    fetchSpotlightMeta(id, normType);
}

function updateSpotlightSelection(items, newIndex, shouldScroll = false) {
    items.forEach((item, idx) => {
        if (idx === newIndex) {
            item.classList.add('spotlight-active');
            if (shouldScroll) {
                item.scrollIntoView({ block: 'nearest' });
            }
            updateSpotlightPreview(item);
        } else {
            item.classList.remove('spotlight-active');
        }
    });
    const statusText = document.getElementById('spotlight-status-text');
    if (statusText && newIndex >= 0 && items[newIndex]) {
        statusText.textContent = `Result ${newIndex + 1} of ${items.length}`;
    }
}

function onSpotlightItemHover(itemEl) {
    const items = Array.from(document.querySelectorAll('#spotlight-results .spotlight-item'));
    const idx = items.indexOf(itemEl);
    if (idx !== -1 && idx !== __spotlightSelectedIndex) {
        __spotlightSelectedIndex = idx;
        updateSpotlightSelection(items, idx, false);
    }
}

function openSpotlightModal() {
    triggerHaptic(10);
    const modal = document.getElementById('spotlight-modal');
    const input = document.getElementById('spotlight-input');
    const defaultView = document.getElementById('spotlight-default-view');
    if (!modal) return;
    modal.classList.remove('hidden');
    document.body.classList.add('overflow-hidden');
    __spotlightSelectedIndex = -1;
    if (defaultView && !__spotlightDefaultViewHtml) {
        __spotlightDefaultViewHtml = defaultView.outerHTML;
    }
    renderRecentSearches();
    resetSpotlightPreview();
    if (input) {
        setTimeout(() => {
            input.focus();
            input.select();
        }, 50);
    }
}

function closeSpotlightModal() {
    triggerHaptic(8);
    const modal = document.getElementById('spotlight-modal');
    if (!modal) return;
    modal.classList.add('hidden');
    document.body.classList.remove('overflow-hidden');
    __spotlightSelectedIndex = -1;
}

function clearSpotlightInput() {
    const input = document.getElementById('spotlight-input');
    const clearBtn = document.getElementById('spotlight-clear-btn');
    const results = document.getElementById('spotlight-results');
    if (input) {
        input.value = '';
        input.focus();
    }
    if (clearBtn) clearBtn.classList.add('hidden');
    if (results && __spotlightDefaultViewHtml) {
        results.innerHTML = __spotlightDefaultViewHtml;
        renderRecentSearches();
    }
    resetSpotlightPreview();
    __spotlightSelectedIndex = -1;
}

window.openSpotlightModal = openSpotlightModal;
window.closeSpotlightModal = closeSpotlightModal;
window.clearSpotlightInput = clearSpotlightInput;
window.saveRecentSearch = saveRecentSearch;
window.removeRecentSearch = removeRecentSearch;
window.clearAllRecentSearches = clearAllRecentSearches;
window.selectRecentSearch = selectRecentSearch;
window.onSpotlightItemHover = onSpotlightItemHover;


// --- Mobile Dedicated Search ---
function openMobileSearch() {
    openSpotlightModal();
}

function closeMobileSearch() {
    closeSpotlightModal();
}

function clearMobileSearch() {
    clearSpotlightInput();
}

// --- Keyboard Shortcuts ---
function initKeyboardShortcuts() {
    document.addEventListener('keydown', (e) => {
        const active = document.activeElement;
        const isInput = active && (active.tagName === 'INPUT' || active.tagName === 'TEXTAREA' || active.isContentEditable);
        const spotlightModal = document.getElementById('spotlight-modal');
        const isSpotlightOpen = spotlightModal && !spotlightModal.classList.contains('hidden');
        const quickPeekModal = document.getElementById('quick-peek-modal');
        const isQuickPeekOpen = quickPeekModal && !quickPeekModal.classList.contains('hidden');

        // When Quick Peek Modal is open: handle Space/Esc to close, Enter to stream
        if (isQuickPeekOpen) {
            if (e.key === 'Escape' || e.key === ' ' || e.code === 'Space') {
                e.preventDefault();
                closeQuickPeekModal();
                return;
            } else if (e.key === 'Enter') {
                e.preventDefault();
                const watchBtn = document.getElementById('quick-peek-watch-btn');
                if (watchBtn && watchBtn.href && watchBtn.href !== '#') {
                    window.location.href = watchBtn.href;
                }
                return;
            }
        }

        // Ctrl+K or Cmd+K to open/close Spotlight modal
        if ((e.key === 'k' || e.key === 'K') && (e.ctrlKey || e.metaKey)) {
            e.preventDefault();
            if (isSpotlightOpen) {
                closeSpotlightModal();
            } else {
                openSpotlightModal();
            }
            return;
        }

        // Press '/' to search
        if (e.key === '/' && !isInput) {
            e.preventDefault();
            openSpotlightModal();
            return;
        }

        // When Spotlight Modal is open: handle ArrowUp, ArrowDown, Enter, Shift+Enter, Escape
        if (isSpotlightOpen) {
            const items = Array.from(document.querySelectorAll('#spotlight-results .spotlight-item'));
            if (e.key === 'ArrowDown') {
                e.preventDefault();
                if (items.length > 0) {
                    __spotlightSelectedIndex = (__spotlightSelectedIndex + 1) % items.length;
                    updateSpotlightSelection(items, __spotlightSelectedIndex, true);
                }
                return;
            } else if (e.key === 'ArrowUp') {
                e.preventDefault();
                if (items.length > 0) {
                    __spotlightSelectedIndex = (__spotlightSelectedIndex - 1 + items.length) % items.length;
                    updateSpotlightSelection(items, __spotlightSelectedIndex, true);
                }
                return;
            } else if (e.key === 'Enter') {
                e.preventDefault();
                const input = document.getElementById('spotlight-input');
                const query = input ? input.value.trim() : '';
                if (__spotlightSelectedIndex >= 0 && items[__spotlightSelectedIndex]) {
                    const selItem = items[__spotlightSelectedIndex];
                    if (query) saveRecentSearch(query);
                    if (e.shiftKey && selItem.dataset.watchUrl) {
                        window.location.href = selItem.dataset.watchUrl;
                    } else {
                        window.location.href = selItem.dataset.url || selItem.href;
                    }
                } else if (query) {
                    saveRecentSearch(query);
                    window.location.href = '/search/?q=' + encodeURIComponent(query);
                }
                return;
            } else if (e.key === 'Escape') {
                e.preventDefault();
                closeSpotlightModal();
                return;
            }
        }

        // Press Space on hovered or focused card to open Quick Peek (unless on /watch/)
        if ((e.key === ' ' || e.code === 'Space') && !isInput && !window.location.pathname.startsWith('/watch/')) {
            const candidateCard = window.__lastHoveredCard || (active && active.closest && active.closest('[data-tmdb-id]'));
            if (candidateCard) {
                e.preventDefault();
                openQuickPeek(candidateCard);
                return;
            }
        }

        // Press 'Escape' to dismiss search dropdown, navbar dropdowns, mobile overlay, or modal
        if (e.key === 'Escape') {
            closeSpotlightModal();
            closeAllQuickRatePopovers();
            closeAllNavbarDropdowns();
            closeMobileSearch();
            closeCardQuickSheet();
            closeQuickPeekModal();
            const shortcutsModal = document.getElementById('shortcuts-modal');
            if (shortcutsModal) shortcutsModal.classList.add('hidden');
        }

        // Press '?' to toggle shortcuts modal
        if (e.key === '?' && !isInput) {
            e.preventDefault();
            toggleShortcutsModal();
        }
    });

    // Toggle clear button on spotlight input typing
    const spotlightInput = document.getElementById('spotlight-input');
    if (spotlightInput) {
        spotlightInput.addEventListener('input', (e) => {
            const clearBtn = document.getElementById('spotlight-clear-btn');
            if (clearBtn) {
                if (e.target.value.trim().length > 0) {
                    clearBtn.classList.remove('hidden');
                } else {
                    clearBtn.classList.add('hidden');
                    clearSpotlightInput();
                }
            }
        });
    }
}

function toggleShortcutsModal() {
    let modal = document.getElementById('shortcuts-modal');
    if (!modal) {
        modal = document.createElement('div');
        modal.id = 'shortcuts-modal';
        modal.className = 'fixed inset-0 z-[9999] flex items-center justify-center p-4 bg-black/80 backdrop-blur-md transition-opacity';
        modal.innerHTML = `
            <div class="bg-[#0e0e11]/95 backdrop-blur-2xl border border-white/[0.1] rounded-3xl p-6 max-w-lg w-full shadow-2xl shadow-black/85 space-y-5">
                <div class="flex items-center justify-between border-b border-white/[0.06] pb-3.5">
                    <div class="flex items-center gap-2.5">
                        <h3 class="text-base font-semibold text-white tracking-tight">Keyboard Shortcuts</h3>
                        <span class="text-[10px] font-mono text-white/45 px-1.5 py-0.5 rounded bg-white/[0.05] border border-white/[0.08]">${window.__appVersion || 'v3.1'}</span>
                    </div>
                    <button onclick="document.getElementById('shortcuts-modal').classList.add('hidden');" class="w-7 h-7 rounded-full hover:bg-white/[0.08] text-white/50 hover:text-white flex items-center justify-center transition">&times;</button>
                </div>
                <div class="grid grid-cols-1 sm:grid-cols-2 gap-2.5 text-xs">
                    <div class="flex items-center justify-between gap-2 px-3 py-2.5 rounded-xl bg-white/[0.04]">
                        <span class="text-white/75">Spotlight Search</span>
                        <kbd class="px-2 py-0.5 bg-white/[0.08] rounded-md text-[11px] text-white font-mono whitespace-nowrap shrink-0">Ctrl+K / /</kbd>
                    </div>
                    <div class="flex items-center justify-between gap-2 px-3 py-2.5 rounded-xl bg-white/[0.04]">
                        <span class="text-white/75">Quick Peek</span>
                        <kbd class="px-2 py-0.5 bg-white/[0.08] rounded-md text-[11px] text-white font-mono whitespace-nowrap shrink-0">Space</kbd>
                    </div>
                    <div class="flex items-center justify-between gap-2 px-3 py-2.5 rounded-xl bg-white/[0.04]">
                        <span class="text-white/75">Close Dialogs</span>
                        <kbd class="px-2 py-0.5 bg-white/[0.08] rounded-md text-[11px] text-white/85 font-mono whitespace-nowrap shrink-0">Esc</kbd>
                    </div>
                    <div class="flex items-center justify-between gap-2 px-3 py-2.5 rounded-xl bg-white/[0.04]">
                        <span class="text-white/75">Play / Pause</span>
                        <kbd class="px-2 py-0.5 bg-white/[0.08] rounded-md text-[11px] text-white/85 font-mono whitespace-nowrap shrink-0">Space / K</kbd>
                    </div>
                    <div class="flex items-center justify-between gap-2 px-3 py-2.5 rounded-xl bg-white/[0.04]">
                        <span class="text-white/75">Fullscreen</span>
                        <kbd class="px-2 py-0.5 bg-white/[0.08] rounded-md text-[11px] text-white/85 font-mono whitespace-nowrap shrink-0">F</kbd>
                    </div>
                    <div class="flex items-center justify-between gap-2 px-3 py-2.5 rounded-xl bg-white/[0.04]">
                        <span class="text-white/75">Mute Audio</span>
                        <kbd class="px-2 py-0.5 bg-white/[0.08] rounded-md text-[11px] text-white/85 font-mono whitespace-nowrap shrink-0">M</kbd>
                    </div>
                    <div class="flex items-center justify-between gap-2 px-3 py-2.5 rounded-xl bg-white/[0.04]">
                        <span class="text-white/75">Seek 10s</span>
                        <kbd class="px-2 py-0.5 bg-white/[0.08] rounded-md text-[11px] text-white/85 font-mono whitespace-nowrap shrink-0">&larr; / &rarr;</kbd>
                    </div>
                    <div class="flex items-center justify-between gap-2 px-3 py-2.5 rounded-xl bg-white/[0.04]">
                        <span class="text-white/75">Bookmark Scene</span>
                        <kbd class="px-2 py-0.5 bg-white/[0.08] rounded-md text-[11px] text-white/85 font-mono whitespace-nowrap shrink-0">B</kbd>
                    </div>
                    <div class="flex items-center justify-between gap-2 px-3 py-2.5 rounded-xl bg-white/[0.04]">
                        <span class="text-white/75">Sleep Timer</span>
                        <kbd class="px-2 py-0.5 bg-white/[0.08] rounded-md text-[11px] text-white/85 font-mono whitespace-nowrap shrink-0">Z</kbd>
                    </div>
                    <div class="flex items-center justify-between gap-2 px-3 py-2.5 rounded-xl bg-white/[0.04]">
                        <span class="text-white/75">Theater Mode</span>
                        <kbd class="px-2 py-0.5 bg-white/[0.08] rounded-md text-[11px] text-white/85 font-mono whitespace-nowrap shrink-0">T</kbd>
                    </div>
                    <div class="flex items-center justify-between gap-2 px-3 py-2.5 rounded-xl bg-white/[0.04]">
                        <span class="text-white/75">Picture-in-Pic</span>
                        <kbd class="px-2 py-0.5 bg-white/[0.08] rounded-md text-[11px] text-white/85 font-mono whitespace-nowrap shrink-0">P</kbd>
                    </div>
                    <div class="flex items-center justify-between gap-2 px-3 py-2.5 rounded-xl bg-white/[0.04]">
                        <span class="text-white/75">Next Server</span>
                        <kbd class="px-2 py-0.5 bg-white/[0.08] rounded-md text-[11px] text-white/85 font-mono whitespace-nowrap shrink-0">Alt + S</kbd>
                    </div>
                </div>
                <div class="text-center pt-1">
                    <p class="text-[11px] font-mono text-white/35">Filvora ${window.__appVersion || 'v3.1'}</p>
                </div>
            </div>
        `;
        document.body.appendChild(modal);
        modal.addEventListener('click', (e) => {
            if (e.target === modal) modal.classList.add('hidden');
        });
    } else {
        modal.classList.toggle('hidden');
    }
}

// --- Toast Notification System ---
function showToast(message, type = 'success') {
    let container = document.getElementById('toast-container');
    if (!container) {
        container = document.createElement('div');
        container.id = 'toast-container';
        document.body.appendChild(container);
    }

    const toast = document.createElement('div');
    const isSuccess = type === 'success';
    
    toast.className = `toast-item flex items-center gap-3 px-4 py-3 rounded-xl shadow-2xl backdrop-blur-xl border ${
        isSuccess 
            ? 'bg-[#0e0e11]/95 border-emerald-500/35 text-white' 
            : 'bg-[#0e0e11]/95 border-white/[0.12] text-white'
    }`;
    
    toast.innerHTML = `
        <div class="w-2 h-2 rounded-full ${isSuccess ? 'bg-emerald-400' : 'bg-brand-500'} animate-ping"></div>
        <span class="text-xs sm:text-sm font-semibold">${message}</span>
    `;

    container.appendChild(toast);

    setTimeout(() => {
        toast.style.opacity = '0';
        toast.style.transform = 'translateX(100%) scale(0.9)';
        setTimeout(() => toast.remove(), 300);
    }, 3000);
}

// --- Universal Resilient Clipboard Copy Engine (HTTP & HTTPS LAN Compatible) ---
window.copyToClipboard = function(text, message = 'Copied to clipboard!') {
    if (!text) return;
    
    // 1. Try modern Async Clipboard API if available in a secure context (HTTPS or localhost)
    if (navigator.clipboard && window.isSecureContext) {
        navigator.clipboard.writeText(text).then(() => {
            showToast(message, 'success');
        }).catch(() => {
            fallbackCopyToClipboard(text, message);
        });
    } else {
        // 2. Guaranteed fallback for plain HTTP, LAN IPs (192.168.x.x), and older mobile browsers
        fallbackCopyToClipboard(text, message);
    }
};

function fallbackCopyToClipboard(text, message) {
    try {
        const textArea = document.createElement("textarea");
        textArea.value = text;
        textArea.setAttribute('readonly', '');
        textArea.style.position = 'fixed';
        textArea.style.left = '-9999px';
        textArea.style.top = '0';
        textArea.style.opacity = '0';
        document.body.appendChild(textArea);
        textArea.focus();
        textArea.select();
        textArea.setSelectionRange(0, 99999);

        const successful = document.execCommand('copy');
        document.body.removeChild(textArea);

        if (successful) {
            showToast(message, 'success');
        } else {
            prompt('Copy manually:', text);
        }
    } catch (err) {
        console.warn('Fallback copy failed:', err);
        prompt('Copy manually:', text);
    }
}

// --- HTMX Interactive Feedback & Haptic Confirmation ---
function initHtmxFeedback() {
    document.body.addEventListener('htmx:beforeRequest', (event) => {
        const el = event.detail.elt;
        if (el && (el.matches('button, a, .star-opt, [hx-post], .quick-rate-btn'))) {
            triggerHaptic(10);
        }
    });

    document.body.addEventListener('htmx:afterSwap', (event) => {
        triggerHaptic(14);
        if (event.detail.target && event.detail.target.matches('button[hx-post*="/library/toggle/"]')) {
            const titleAttr = event.detail.target.getAttribute('title') || '';
            if (titleAttr.includes('Saved') || titleAttr.includes('Remove')) {
                showToast('✓ Updated your Watchlist', 'success');
            } else {
                showToast('Removed from Watchlist', 'info');
            }
        }
        if (event.detail.target && event.detail.target.classList.contains('continue-watching-card')) {
            showToast('Removed from Continue Watching', 'info');
        }
        if (event.detail.target && event.detail.target.classList.contains('history-item-card')) {
            showToast('Removed from watch history', 'info');
        }
    });
}

// --- Horizontal Rails (Navigation, Smooth Momentum & Left/Right-Click Grab-to-Scroll) ---
function initHorizontalRails() {
    const rails = document.querySelectorAll('.rail-container');

    rails.forEach((container) => {
        const track = container.querySelector('.rail-track');
        const prevBtn = container.querySelector('.rail-prev-btn');
        const nextBtn = container.querySelector('.rail-next-btn');

        if (!track) return;

        let momentumRaf = null;
        let dragRaf = null;

        const cancelMomentum = () => {
            if (momentumRaf !== null) {
                cancelAnimationFrame(momentumRaf);
                momentumRaf = null;
            }
        };

        const updateArrows = () => {
            const tolerance = 20;
            const maxScroll = Math.max(0, track.scrollWidth - track.clientWidth);

            const isAtStart = track.scrollLeft <= tolerance;
            const isAtEnd = track.scrollLeft >= maxScroll - tolerance || maxScroll <= 0;

            if (prevBtn) {
                if (isAtStart) {
                    prevBtn.classList.add('is-hidden', '!hidden', 'opacity-0', 'pointer-events-none');
                } else {
                    prevBtn.classList.remove('is-hidden', '!hidden', 'opacity-0', 'pointer-events-none');
                }
            }

            if (nextBtn) {
                if (isAtEnd) {
                    nextBtn.classList.add('is-hidden', '!hidden', 'opacity-0', 'pointer-events-none');
                } else {
                    nextBtn.classList.remove('is-hidden', '!hidden', 'opacity-0', 'pointer-events-none');
                }
            }
        };

        const getScrollStep = () => Math.max(track.clientWidth * 0.75, 280);

        if (prevBtn) {
            prevBtn.addEventListener('click', (e) => {
                e.preventDefault();
                e.stopPropagation();
                cancelMomentum();
                if (track.scrollLeft <= 20) {
                    updateArrows();
                    return;
                }
                track.scrollBy({ left: -getScrollStep(), behavior: 'smooth' });
                setTimeout(updateArrows, 100);
                setTimeout(updateArrows, 300);
                setTimeout(updateArrows, 600);
            });
        }

        if (nextBtn) {
            nextBtn.addEventListener('click', (e) => {
                e.preventDefault();
                e.stopPropagation();
                cancelMomentum();
                const maxScroll = Math.max(0, track.scrollWidth - track.clientWidth);
                if (track.scrollLeft >= maxScroll - 20) {
                    updateArrows();
                    return;
                }
                track.scrollBy({ left: getScrollStep(), behavior: 'smooth' });
                setTimeout(updateArrows, 100);
                setTimeout(updateArrows, 300);
                setTimeout(updateArrows, 600);
            });
        }

        track.addEventListener('scroll', updateArrows, { passive: true });
        track.addEventListener('scrollend', updateArrows, { passive: true });
        window.addEventListener('resize', updateArrows, { passive: true });

        // Shift + mouse wheel scrolls horizontally smoothly without hijacking normal page scroll
        track.addEventListener('wheel', (e) => {
            if (e.shiftKey && e.deltaY !== 0) {
                e.preventDefault();
                cancelMomentum();
                track.scrollLeft += e.deltaY;
            }
        }, { passive: false });

        // Cancel momentum coasting immediately on touch contact
        track.addEventListener('touchstart', cancelMomentum, { passive: true });

        // Disable native browser ghost-image dragging on posters and links inside the rail
        track.addEventListener('dragstart', (e) => {
            e.preventDefault();
        });

        updateArrows();
        setTimeout(updateArrows, 100);
        setTimeout(updateArrows, 300);
        setTimeout(updateArrows, 1000);

        // --- Smooth Mouse Drag-To-Scroll (Supports Left-Click & Right-Click Hold-and-Drag) ---
        let isDown = false;
        let dragButton = -1;
        let startX = 0;
        let scrollStart = 0;
        let targetScrollLeft = 0;
        let isDragging = false;
        let maxDragDistance = 0;
        let lastClientX = 0;
        let lastMoveTime = 0;
        let velocityPxPerFrame = 0;
        let suppressClickUntil = 0;
        let suppressContextMenuUntil = 0;

        const applyPendingDragScroll = () => {
            dragRaf = null;
            track.scrollLeft = targetScrollLeft;
        };

        const startMomentum = (initialVelocity) => {
            cancelMomentum();
            let v = Math.max(-45, Math.min(45, initialVelocity));
            if (Math.abs(v) < 1.2) return;

            const step = () => {
                const prev = track.scrollLeft;
                track.scrollLeft = prev + v;
                v *= 0.92;
                // Stop when velocity settles or scroll hits boundary
                if (Math.abs(v) < 0.35 || track.scrollLeft === prev) {
                    momentumRaf = null;
                    updateArrows();
                    return;
                }
                momentumRaf = requestAnimationFrame(step);
            };
            momentumRaf = requestAnimationFrame(step);
        };

        const onWindowMouseMove = (e) => {
            if (!isDown) return;

            const now = performance.now();
            const rawDelta = e.clientX - startX;
            const absDelta = Math.abs(rawDelta);
            if (absDelta > maxDragDistance) maxDragDistance = absDelta;

            if (!isDragging && maxDragDistance > 5) {
                isDragging = true;
                track.classList.add('is-dragging');
            }

            if (isDragging) {
                e.preventDefault();
                const dt = Math.max(1, now - lastMoveTime);
                const dx = e.clientX - lastClientX;
                const instantVelocity = (-dx * 1.15) * (16.67 / dt);
                velocityPxPerFrame = (velocityPxPerFrame * 0.4) + (instantVelocity * 0.6);

                targetScrollLeft = scrollStart - rawDelta * 1.15;
                if (dragRaf === null) {
                    dragRaf = requestAnimationFrame(applyPendingDragScroll);
                }
            }

            lastClientX = e.clientX;
            lastMoveTime = now;
        };

        const stopDrag = () => {
            if (!isDown) return;
            isDown = false;
            window.removeEventListener('mousemove', onWindowMouseMove);
            window.removeEventListener('mouseup', stopDrag);
            window.removeEventListener('blur', stopDrag);

            if (dragRaf !== null) {
                cancelAnimationFrame(dragRaf);
                dragRaf = null;
                if (isDragging) {
                    track.scrollLeft = targetScrollLeft;
                }
            }

            const wasDragging = isDragging || maxDragDistance > 5;
            const releasedButton = dragButton;
            isDragging = false;
            dragButton = -1;
            track.classList.remove('is-dragging');

            if (wasDragging) {
                suppressClickUntil = performance.now() + 200;
                if (releasedButton === 2) {
                    suppressContextMenuUntil = performance.now() + 400;
                }
                const staleMs = performance.now() - lastMoveTime;
                if (staleMs < 80 && Math.abs(velocityPxPerFrame) > 1.2) {
                    startMomentum(velocityPxPerFrame);
                }
            }
            velocityPxPerFrame = 0;
        };

        track.addEventListener('mousedown', (e) => {
            // Allow Left-Click (0) and Right-Click (2) drag; ignore middle-click (1) used for new-tab shortcuts
            if (e.button !== 0 && e.button !== 2) return;
            // For left-click, do not hijack clicks on interactive buttons/inputs inside cards
            if (e.button === 0 && e.target.closest('button, input, select, textarea, .quick-rate-popover, .quick-rate-wrapper')) {
                return;
            }
            cancelMomentum();
            isDown = true;
            dragButton = e.button;
            isDragging = false;
            maxDragDistance = 0;
            startX = e.clientX;
            lastClientX = e.clientX;
            lastMoveTime = performance.now();
            velocityPxPerFrame = 0;
            scrollStart = track.scrollLeft;
            targetScrollLeft = scrollStart;

            window.addEventListener('mousemove', onWindowMouseMove);
            window.addEventListener('mouseup', stopDrag);
            window.addEventListener('blur', stopDrag);
        });

        // Suppress accidental click navigation right after a drag gesture
        track.addEventListener('click', (e) => {
            if (isDragging || maxDragDistance > 5 || performance.now() < suppressClickUntil) {
                e.preventDefault();
                e.stopPropagation();
            }
        }, true);

        // Suppress context menu ONLY if user dragged with right-click; normal right-clicks stay enabled
        track.addEventListener('contextmenu', (e) => {
            if (isDragging || performance.now() < suppressContextMenuUntil) {
                e.preventDefault();
                e.stopPropagation();
            }
        }, true);
    });
}

// --- Dynamic Star Rating Hover Animation ---
function initStarRatingHover() {
    document.addEventListener('mouseover', (e) => {
        const btn = e.target.closest('.star-btn');
        if (!btn) return;
        const container = btn.closest('.star-rating-container');
        if (!container) return;
        const hoverVal = parseInt(btn.dataset.star || '0', 10);
        const stars = container.querySelectorAll('.star-btn');
        stars.forEach(s => {
            const val = parseInt(s.dataset.star || '0', 10);
            const svg = s.querySelector('svg');
            if (val <= hoverVal) {
                s.classList.add('text-yellow-400', 'scale-125');
                s.classList.remove('text-gray-600');
                if (svg) svg.classList.add('text-yellow-400');
            } else {
                s.classList.remove('text-yellow-400', 'scale-125');
                s.classList.add('text-gray-600');
                if (svg) svg.classList.remove('text-yellow-400');
            }
        });
    });

    document.addEventListener('mouseout', (e) => {
        const container = e.target.closest('.star-rating-container');
        if (!container) return;
        // Check if cursor actually left the container
        if (e.relatedTarget && container.contains(e.relatedTarget)) return;
        const currentScore = parseInt(container.dataset.score || '0', 10);
        const stars = container.querySelectorAll('.star-btn');
        stars.forEach(s => {
            const val = parseInt(s.dataset.star || '0', 10);
            const svg = s.querySelector('svg');
            s.classList.remove('scale-125');
            if (val <= currentScore) {
                s.classList.add('text-yellow-400');
                s.classList.remove('text-gray-600');
                if (svg) svg.classList.add('text-yellow-400');
            } else {
                s.classList.remove('text-yellow-400');
                s.classList.add('text-gray-600');
                if (svg) svg.classList.remove('text-yellow-400');
            }
        });
    });
}
initStarRatingHover();

// --- Responsive & Touch-Aware Dropdown Handlers (Vibe, Profile & Search) ---
function isDropdownVisible(el) {
    if (!el) return false;
    const style = window.getComputedStyle(el);
    return style.opacity === '1' && style.visibility !== 'hidden' && style.pointerEvents !== 'none';
}

function closeAllNavbarDropdowns() {
    closeVibeDropdown();
    closeProfileDropdown();
    const sDropdown = document.getElementById('search-results-dropdown');
    if (sDropdown) sDropdown.classList.add('hidden');
    const backdrop = document.getElementById('navbar-dropdown-backdrop');
    if (backdrop) backdrop.classList.add('hidden');
}

function toggleVibeDropdown(e) {
    if (e) {
        e.preventDefault();
        e.stopPropagation();
    }
    const wrapper = document.getElementById('vibe-dropdown-wrapper');
    const menu = document.getElementById('vibe-dropdown-menu');
    const btn = document.getElementById('vibe-dropdown-btn');
    const backdrop = document.getElementById('navbar-dropdown-backdrop');
    if (!wrapper || !menu) return;

    closeProfileDropdown();

    const currentlyVisible = wrapper.classList.contains('vibe-open') || 
                             (!wrapper.classList.contains('vibe-closed') && isDropdownVisible(menu));

    if (currentlyVisible) {
        wrapper.classList.remove('vibe-open');
        wrapper.classList.add('vibe-closed');
        if (backdrop) backdrop.classList.add('hidden');
        if (btn) btn.blur();
    } else {
        wrapper.classList.remove('vibe-closed');
        wrapper.classList.add('vibe-open');
        if (backdrop) backdrop.classList.remove('hidden');
    }
}

function closeVibeDropdown() {
    const wrapper = document.getElementById('vibe-dropdown-wrapper');
    const btn = document.getElementById('vibe-dropdown-btn');
    if (!wrapper) return;
    wrapper.classList.remove('vibe-open');
    wrapper.classList.add('vibe-closed');
    if (btn) btn.blur();
    const pWrap = document.getElementById('profile-dropdown-wrapper');
    const backdrop = document.getElementById('navbar-dropdown-backdrop');
    if (backdrop && (!pWrap || !pWrap.classList.contains('profile-open'))) {
        backdrop.classList.add('hidden');
    }
}

function toggleProfileDropdown(e) {
    if (e) {
        e.preventDefault();
        e.stopPropagation();
    }
    const wrapper = document.getElementById('profile-dropdown-wrapper');
    const menu = document.getElementById('profile-dropdown-menu');
    const btn = document.getElementById('profile-dropdown-btn');
    const backdrop = document.getElementById('navbar-dropdown-backdrop');
    if (!wrapper || !menu) return;

    closeVibeDropdown();

    const currentlyVisible = wrapper.classList.contains('profile-open') || 
                             (!wrapper.classList.contains('profile-closed') && isDropdownVisible(menu));

    if (currentlyVisible) {
        wrapper.classList.remove('profile-open');
        wrapper.classList.add('profile-closed');
        if (backdrop) backdrop.classList.add('hidden');
        if (btn) btn.blur();
    } else {
        wrapper.classList.remove('profile-closed');
        wrapper.classList.add('profile-open');
        if (backdrop) backdrop.classList.remove('hidden');
    }
}

function closeProfileDropdown() {
    const wrapper = document.getElementById('profile-dropdown-wrapper');
    const btn = document.getElementById('profile-dropdown-btn');
    if (!wrapper) return;
    wrapper.classList.remove('profile-open');
    wrapper.classList.add('profile-closed');
    if (btn) btn.blur();
    const vWrap = document.getElementById('vibe-dropdown-wrapper');
    const backdrop = document.getElementById('navbar-dropdown-backdrop');
    if (backdrop && (!vWrap || !vWrap.classList.contains('vibe-open'))) {
        backdrop.classList.add('hidden');
    }
}

// Reset hover state when cursor leaves the element on desktop (without closing click-opened state)
const vibeWrapperEl = document.getElementById('vibe-dropdown-wrapper');
if (vibeWrapperEl) {
    vibeWrapperEl.addEventListener('mouseleave', () => {
        if (!vibeWrapperEl.classList.contains('vibe-open')) {
            vibeWrapperEl.classList.remove('vibe-closed');
        }
    });
}

const profileWrapperEl = document.getElementById('profile-dropdown-wrapper');
if (profileWrapperEl) {
    profileWrapperEl.addEventListener('mouseleave', () => {
        if (!profileWrapperEl.classList.contains('profile-open')) {
            profileWrapperEl.classList.remove('profile-closed');
        }
    });
}

// Universal capture-phase outside-interaction listener to dismiss dropdowns immediately
// Pointerdown fires on mouse, touch, and pen before any element can swallow or stop bubbling
function handleOutsideNavbarDismiss(e) {
    const vWrap = document.getElementById('vibe-dropdown-wrapper');
    const pWrap = document.getElementById('profile-dropdown-wrapper');
    const sContainer = document.getElementById('navbar-search-container');
    const sDropdown = document.getElementById('search-results-dropdown');

    if (vWrap && !vWrap.contains(e.target)) {
        closeVibeDropdown();
    }
    if (pWrap && !pWrap.contains(e.target)) {
        closeProfileDropdown();
    }
    if (sContainer && sDropdown && !sContainer.contains(e.target)) {
        sDropdown.classList.add('hidden');
    }
}

document.addEventListener('pointerdown', handleOutsideNavbarDismiss, true);
document.addEventListener('click', handleOutsideNavbarDismiss, true);

// Dismiss dropdowns if user clicks an iframe (e.g. trailer player embed)
window.addEventListener('blur', () => {
    closeAllNavbarDropdowns();
});

// Ensure bfcache (back-forward cache) always restores fresh authenticated state when navigating back from video
window.addEventListener('pageshow', (event) => {
    if (event.persisted) {
        window.location.reload();
    }
});

// --- Global CSRF Auto-Sync Engine ---
function getCookie(name) {
    let cookieValue = null;
    if (document.cookie && document.cookie !== '') {
        const cookies = document.cookie.split(';');
        for (let i = 0; i < cookies.length; i++) {
            const cookie = cookies[i].trim();
            if (cookie.substring(0, name.length + 1) === (name + '=')) {
                cookieValue = decodeURIComponent(cookie.substring(name.length + 1));
                break;
            }
        }
    }
    return cookieValue;
}

function syncFormCsrfTokens() {
    const liveToken = getCookie('csrftoken');
    if (!liveToken) return;
    document.querySelectorAll('input[name="csrfmiddlewaretoken"]').forEach(input => {
        if (input.value !== liveToken) {
            input.value = liveToken;
        }
    });
}

function initCsrfSync() {
    // 1. Synchronize all CSRF inputs on initial load
    syncFormCsrfTokens();

    // 2. Intercept standard HTML form submissions on capture phase before any handler
    document.addEventListener('submit', (e) => {
        const form = e.target;
        if (!form || form.tagName !== 'FORM') return;

        const method = (form.getAttribute('method') || form.method || 'GET').toUpperCase();
        if (method !== 'POST') return;

        // Skip cross-origin submissions
        const action = form.getAttribute('action') || '';
        if (action.startsWith('http://') || action.startsWith('https://')) {
            if (!action.startsWith(window.location.origin)) return;
        }

        const liveToken = getCookie('csrftoken');
        if (liveToken) {
            let csrfInput = form.querySelector('input[name="csrfmiddlewaretoken"]');
            if (csrfInput) {
                csrfInput.value = liveToken;
            } else {
                csrfInput = document.createElement('input');
                csrfInput.type = 'hidden';
                csrfInput.name = 'csrfmiddlewaretoken';
                csrfInput.value = liveToken;
                form.appendChild(csrfInput);
            }
        }
    }, true);

    // 3. Re-sync on page visibility change or pageshow
    document.addEventListener('visibilitychange', () => {
        if (document.visibilityState === 'visible') {
            syncFormCsrfTokens();
        }
    });
    window.addEventListener('pageshow', () => {
        syncFormCsrfTokens();
    });
}

// --- Ambient Network Connection Monitor ---
function initNetworkMonitor() {
    const indicator = document.getElementById('network-status-indicator');
    const badge = document.getElementById('network-status-badge');
    const dot = document.getElementById('network-status-dot');
    const text = document.getElementById('network-status-text');
    if (!indicator || !badge || !dot || !text) return;

    let hideTimeout = null;

    const showStatus = (isOnline) => {
        clearTimeout(hideTimeout);
        indicator.classList.remove('hidden');

        if (isOnline) {
            badge.className = 'px-3.5 py-1.5 rounded-full text-xs font-bold shadow-2xl backdrop-blur-xl border flex items-center gap-2 bg-emerald-950/90 border-emerald-500/40 text-emerald-300';
            dot.className = 'w-2 h-2 rounded-full bg-emerald-400';
            text.textContent = 'Connection Restored';
            // Auto hide after 3.5 seconds
            hideTimeout = setTimeout(() => {
                indicator.classList.add('hidden');
            }, 3500);
        } else {
            badge.className = 'px-3.5 py-1.5 rounded-full text-xs font-bold shadow-2xl backdrop-blur-xl border flex items-center gap-2 bg-red-950/95 border-red-500/50 text-red-300';
            dot.className = 'w-2 h-2 rounded-full bg-red-500 animate-ping';
            text.textContent = 'You are offline - Running in local mode';
        }
    };

    window.addEventListener('online', () => {
        showStatus(true);
        // If viewing an offline empty state, automatically reload to re-sync
        if (document.getElementById('offline-hero-billboard')) {
            setTimeout(() => {
                window.location.reload();
            }, 1200);
        }
    });

    window.addEventListener('offline', () => {
        showStatus(false);
    });

    // Check initial connectivity status
    if (typeof navigator.onLine !== 'undefined' && !navigator.onLine) {
        showStatus(false);
    }
}

// --- In-Card Quick Rating Popover & Star Hover Engine ---
function closeAllQuickRatePopovers(exceptPopover = null) {
    document.querySelectorAll('.quick-rate-popover:not(.hidden)').forEach(p => {
        if (p === exceptPopover) return;
        // Never hide always-visible inline star rating widgets (Home rail, toast, end modal)
        if (p.hasAttribute('data-inline-stars') || p.closest('.rate-watched-card, #rating-prompt-toast, #end-rating-modal')) {
            return;
        }
        p.classList.add('hidden');
        if (p.__isPortaled && p.__originWrapper && p.__originWrapper.isConnected) {
            p.style.position = '';
            p.style.top = '';
            p.style.left = '';
            p.style.right = '';
            p.style.bottom = '';
            p.style.zIndex = '';
            p.__isPortaled = false;
            p.__originWrapper.appendChild(p);
        } else if (p.__isPortaled) {
            p.remove();
        }
    });
}

function toggleCardRate(wrapperId, triggerEl) {
    const wrapper = (triggerEl && triggerEl.closest && triggerEl.closest('.quick-rate-wrapper')) || document.getElementById(wrapperId);
    if (!wrapper) return;

    // Look for popover either inside wrapper or currently portaled for this wrapper
    let popover = wrapper.querySelector('.quick-rate-popover');
    if (!popover) {
        popover = Array.from(document.querySelectorAll('.quick-rate-popover')).find(p => p.__originWrapper === wrapper);
    }
    if (!popover) return;

    const isHidden = popover.classList.contains('hidden');
    closeAllQuickRatePopovers(isHidden ? null : popover);

    if (!isHidden) {
        closeAllQuickRatePopovers();
        return;
    }

    // For card rating popovers inside overflow-hidden / backdrop-blur containers, portal to body and clamp to viewport
    const isCardPopover = !!(wrapper.closest('[data-tmdb-id]') || wrapper.closest('[data-card-url]'));
    if (isCardPopover) {
        const anchorBtn = triggerEl || wrapper.querySelector('button');
        const rect = anchorBtn ? anchorBtn.getBoundingClientRect() : wrapper.getBoundingClientRect();
        popover.__originWrapper = wrapper;
        popover.__isPortaled = true;
        popover.style.position = 'fixed';
        popover.style.bottom = 'auto';
        popover.style.right = 'auto';
        popover.style.zIndex = '2147483640';
        document.body.appendChild(popover);
        popover.classList.remove('hidden');

        // Measure and clamp cleanly above the clicked star button
        const popRect = popover.getBoundingClientRect();
        const pad = 8;
        let left = rect.left + (rect.width / 2) - (popRect.width / 2);
        left = Math.max(pad, Math.min(window.innerWidth - popRect.width - pad, left));
        let top = rect.top - popRect.height - 10;
        if (top < pad) {
            top = rect.bottom + 10;
        }
        popover.style.left = `${Math.round(left)}px`;
        popover.style.top = `${Math.round(top)}px`;
    } else {
        popover.classList.remove('hidden');
    }
}

function handleCardRateAction(btn, event) {
    if (event) {
        event.stopPropagation();
    }
    const popover = btn.closest('.quick-rate-popover');
    if (popover && popover.__isPortaled && popover.__originWrapper) {
        if (event) event.preventDefault();
        const targetWrapper = popover.__originWrapper;
        const postUrl = btn.getAttribute('hx-post');
        let vals = {};
        try {
            vals = JSON.parse(btn.getAttribute('hx-vals') || '{}');
        } catch (e) {}
        const targetId = targetWrapper.id;
        closeAllQuickRatePopovers();

        if (window.htmx && postUrl) {
            const req = window.htmx.ajax('POST', postUrl, {
                target: targetWrapper,
                swap: 'outerHTML',
                values: vals,
            });
            if (req && typeof req.then === 'function') {
                req.then(() => {
                    if (targetId && vals.score !== undefined) {
                        const score = parseInt(vals.score, 10) || 0;
                        document.querySelectorAll(`[id="${targetId}"] .quick-rate-popover`).forEach(p => {
                            p.setAttribute('data-score', String(score));
                            resetCardStars(p);
                        });
                    }
                });
            }
        }
        return false;
    }
    return true;
}
window.handleCardRateAction = handleCardRateAction;

const _FILVORA_STAR_LABELS = {
    1: 'Skip',
    2: 'Fair',
    3: 'Good',
    4: 'Great',
    5: 'Love it',
};

function previewCardStars(starBtn, score) {
    const popover = starBtn.closest('.quick-rate-popover');
    if (!popover) return;
    const starBtns = popover.querySelectorAll('.star-opt');
    starBtns.forEach((btn, idx) => {
        if (idx < score) {
            btn.classList.add('is-preview-lit', 'text-amber-300');
            btn.classList.remove('text-zinc-500', 'text-zinc-600', 'text-gray-500');
        } else {
            btn.classList.remove('is-preview-lit', 'text-amber-300', 'text-yellow-400');
            btn.classList.add('text-zinc-500');
        }
    });
    const row = popover.parentElement;
    const hint = row ? row.querySelector('[data-rate-hint]') : null;
    if (hint) {
        hint.textContent = _FILVORA_STAR_LABELS[score] || `${score}/5`;
        hint.classList.add('text-amber-300');
        hint.classList.remove('text-zinc-500');
    }
}

function resetCardStars(popover) {
    if (!popover) return;
    const currentScore = parseInt(popover.getAttribute('data-score') || '0', 10);
    const starBtns = popover.querySelectorAll('.star-opt');
    starBtns.forEach((btn, idx) => {
        btn.classList.remove('is-preview-lit');
        if (idx < currentScore) {
            btn.classList.add('is-lit', 'text-amber-300');
            btn.classList.remove('text-zinc-500', 'text-zinc-600', 'text-gray-500');
        } else {
            btn.classList.remove('is-lit', 'text-amber-300', 'text-yellow-400');
            btn.classList.add('text-zinc-500');
        }
    });
    const row = popover.parentElement;
    const hint = row ? row.querySelector('[data-rate-hint]') : null;
    if (hint) {
        if (currentScore > 0) {
            hint.textContent = _FILVORA_STAR_LABELS[currentScore] || `${currentScore}/5`;
            hint.classList.add('text-amber-300');
            hint.classList.remove('text-zinc-500');
        } else {
            hint.textContent = hint.getAttribute('data-default-label') || 'Tap to rate';
            hint.classList.remove('text-amber-300');
            hint.classList.add('text-zinc-500');
        }
    }
}

// Global outside click / tap / scroll listener to close quick rating popovers
document.addEventListener('pointerdown', (e) => {
    if (!e.target.closest('.quick-rate-wrapper') && !e.target.closest('.quick-rate-popover')) {
        closeAllQuickRatePopovers();
    }
}, true);
window.addEventListener('scroll', () => closeAllQuickRatePopovers(), { passive: true, capture: true });
window.addEventListener('resize', () => closeAllQuickRatePopovers());

// --- Card Watch & Rating State Synchronization Engine ---
function setCardWatchButtonState(btn, isWatched) {
    if (!btn) return;
    if (isWatched) {
        btn.setAttribute('title', 'Watched (Click to unmark)');
        btn.className = 'w-7 h-7 sm:w-8 sm:h-8 rounded-full bg-emerald-600 hover:bg-emerald-500 text-white flex items-center justify-center shadow-lg shadow-emerald-600/30 ring-1 ring-emerald-400/50 transition-all duration-200 transform hover:scale-110 active:scale-95 shrink-0';
        btn.innerHTML = '<svg class="w-3.5 h-3.5 sm:w-4 sm:h-4 fill-current" viewBox="0 0 24 24"><path d="M12 4.5C7 4.5 2.73 7.61 1 12c1.73 4.39 6 7.5 11 7.5s9.27-3.11 11-7.5c-1.73-4.39-6-7.5-11-7.5zm0 12.5c-2.76 0-5-2.24-5-5s2.24-5 5-5 5 2.24 5 5-2.24 5-5 5zm0-8c-1.66 0-3 1.34-3 3s1.34 3 3 3 3-1.34 3-3-1.34-3-3-3z"/></svg>';
    } else {
        btn.setAttribute('title', 'Mark as Watched');
        btn.className = 'w-7 h-7 sm:w-8 sm:h-8 rounded-full bg-gray-900/90 hover:bg-emerald-950/40 hover:border-emerald-500/60 text-gray-400 hover:text-emerald-400 border border-gray-700/80 flex items-center justify-center shadow-lg transition-all duration-200 transform hover:scale-110 active:scale-95 shrink-0';
        btn.innerHTML = '<svg class="w-3.5 h-3.5 sm:w-4 sm:h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M15 12a3 3 0 11-6 0 3 3 0 016 0z"/><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M2.458 12C3.732 7.943 7.523 5 12 5c4.478 0 8.268 2.943 9.542 7-1.274 4.057-5.064 7-9.542 7-4.477 0-8.268-2.943-9.542-7z"/></svg>';
    }
}

function setCardWatchedState(id, mediaType, isWatched) {
    // 1. Mobile seen badges
    document.querySelectorAll(`.card-seen-mob-${id}, .saga-seen-mob-${id}`).forEach(el => {
        if (isWatched) el.classList.remove('hidden');
        else el.classList.add('hidden');
    });

    // 2. Desktop seen badges (uses !hidden to cleanly toggle visibility without breaking sm:block responsive hierarchy)
    document.querySelectorAll(`.card-seen-desk-${id}, .saga-seen-desk-${id}`).forEach(el => {
        if (isWatched) {
            el.classList.remove('!hidden', 'sm:hidden');
        } else {
            el.classList.add('!hidden');
        }
    });

    // 3. Card watch buttons
    document.querySelectorAll(`#card-watch-btn-${mediaType}-${id}, #card-watch-btn-movie-${id}, #card-watch-btn-tv-${id}`).forEach(btn => {
        setCardWatchButtonState(btn, isWatched);
    });

    // 4. Detail page watch button
    const detailBtn = document.getElementById(`detail-watch-btn-${id}`);
    if (detailBtn) {
        if (isWatched) {
            detailBtn.className = 'bg-white text-zinc-950 hover:bg-zinc-200 border border-white px-5 py-2.5 rounded-full font-medium text-sm flex items-center justify-center gap-2 transition backdrop-blur-md active:scale-[0.98]';
            detailBtn.innerHTML = '<svg class="h-4 w-4 shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="2.2"><path stroke-linecap="round" stroke-linejoin="round" d="M5 13l4 4L19 7"/></svg><span>Watched</span>';
        } else {
            detailBtn.className = 'bg-white/[0.08] hover:bg-white/[0.15] text-white border border-white/[0.14] px-5 py-2.5 rounded-full font-medium text-sm flex items-center justify-center gap-2 transition backdrop-blur-md active:scale-[0.98]';
            detailBtn.innerHTML = '<svg class="h-4 w-4 shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.75"><path stroke-linecap="round" stroke-linejoin="round" d="M15 12a3 3 0 11-6 0 3 3 0 016 0z"/><path stroke-linecap="round" stroke-linejoin="round" d="M2.458 12C3.732 7.943 7.523 5 12 5c4.478 0 8.268 2.943 9.542 7-1.274 4.057-5.064 7-9.542 7-4.477 0-8.268-2.943-9.542-7z"/></svg><span>Mark as Watched</span>';
        }
    }

    // 5. Narrative timeline segments in saga header (Monochrome Cinema)
    document.querySelectorAll(`.saga-timeline-${id}`).forEach(seg => {
        const isCurrent = seg.getAttribute('data-is-current') === 'true';
        seg.classList.remove('bg-gray-600', 'bg-gray-800', 'bg-brand-500', 'bg-emerald-500', 'shadow-sm', 'shadow-emerald-500/50', 'shadow-brand-500/50', 'bg-zinc-300/80', 'bg-white', 'bg-white/25', 'bg-white/10');
        if (isCurrent) {
            seg.classList.add('bg-white');
        } else if (isWatched) {
            seg.classList.add('bg-zinc-300/80');
        } else {
            seg.classList.add('bg-white/10');
        }
    });
}

function setCardRatingState(rateContainer, score) {
    if (!rateContainer) return;
    const popover = rateContainer.querySelector('.quick-rate-popover');
    if (popover) {
        popover.setAttribute('data-score', score);
        resetCardStars(popover);
    }
    const triggerBtn = rateContainer.querySelector('button[onclick*="toggleCardRate"]');
    if (triggerBtn) {
        if (score > 0) {
            triggerBtn.className = 'w-7 h-7 sm:w-8 sm:h-8 rounded-full bg-white/15 hover:bg-white/25 text-amber-300 flex items-center justify-center gap-0.5 transition active:scale-95';
            triggerBtn.title = `Your rating: ${score}/5 (Click to change)`;
            triggerBtn.innerHTML = `<svg class="w-3 h-3 fill-current" viewBox="0 0 20 20"><path d="M9.049 2.927c.3-.921 1.603-.921 1.902 0l1.07 3.292a1 1 0 00.95.69h3.462c.969 0 1.371 1.24.588 1.81l-2.8 2.034a1 1 0 00-.364 1.118l1.07 3.292c.3.921-.755 1.688-1.54 1.118l-2.8-2.034a1 1 0 00-1.175 0l-2.8 2.034c-.784.57-1.838-.197-1.539-1.118l1.07-3.292a1 1 0 00-.364-1.118L2.98 8.72c-.783-.57-.38-1.81.588-1.81h3.461a1 1 0 00.951-.69l1.07-3.292z"/></svg><span class="text-[9px] font-mono font-semibold text-zinc-100 leading-none">${score}</span>`;
        } else {
            triggerBtn.className = 'w-7 h-7 sm:w-8 sm:h-8 rounded-full text-zinc-300 hover:text-white hover:bg-white/10 flex items-center justify-center transition active:scale-95';
            triggerBtn.title = 'Rate with stars';
            triggerBtn.innerHTML = `<svg class="w-3.5 h-3.5 fill-current" viewBox="0 0 20 20"><path d="M9.049 2.927c.3-.921 1.603-.921 1.902 0l1.07 3.292a1 1 0 00.95.69h3.462c.969 0 1.371 1.24.588 1.81l-2.8 2.034a1 1 0 00-.364 1.118l1.07 3.292c.3.921-.755 1.688-1.54 1.118l-2.8-2.034a1 1 0 00-1.175 0l-2.8 2.034c-.784.57-1.838-.197-1.539-1.118l1.07-3.292a1 1 0 00-.364-1.118L2.98 8.72c-.783-.57-.38-1.81.588-1.81h3.461a1 1 0 00.951-.69l1.07-3.292z"/></svg>`;
        }
    }
}

// --- Post-Watch Rating Prompt & Dismissed Memory Engine ---
const RATING_DISMISSED_KEY = 'filvora_rating_dismissed';
let __ratingToastTimer = null;
let __ratingToastState = null;

function getDismissedRatingKeys() {
    try {
        const raw = localStorage.getItem(RATING_DISMISSED_KEY);
        const parsed = raw ? JSON.parse(raw) : [];
        return Array.isArray(parsed) ? parsed : [];
    } catch (e) {
        return [];
    }
}

function isRatingPromptDismissed(key) {
    return getDismissedRatingKeys().includes(key);
}
window.isRatingPromptDismissed = isRatingPromptDismissed;

function addDismissedRatingKey(key) {
    try {
        const keys = getDismissedRatingKeys();
        if (!keys.includes(key)) {
            keys.push(key);
            localStorage.setItem(RATING_DISMISSED_KEY, JSON.stringify(keys.slice(-200)));
        }
    } catch (e) {}
}
window.addDismissedRatingKey = addDismissedRatingKey;

function removeRateWatchedCard(cardEl) {
    if (!cardEl) return;
    cardEl.style.opacity = '0';
    cardEl.style.transform = 'scale(0.95)';
    setTimeout(() => {
        cardEl.remove();
        const section = document.getElementById('rate-watched-section');
        const track = document.getElementById('rate-watched-track');
        if (section && track && track.querySelectorAll('.rate-watched-card').length === 0) {
            section.style.opacity = '0';
            setTimeout(() => section.remove(), 260);
        }
    }, 240);
}

function dismissRatePromptCard(btn, mediaType, tmdbId) {
    const card = btn.closest('.rate-watched-card');
    const key = (card && card.getAttribute('data-rate-card-key')) || `${mediaType}:${tmdbId}`;
    addDismissedRatingKey(key);
    removeRateWatchedCard(card);
}
window.dismissRatePromptCard = dismissRatePromptCard;

function applyDismissedRateWatchedCards() {
    const section = document.getElementById('rate-watched-section');
    const track = document.getElementById('rate-watched-track');
    if (!section || !track) return;
    const dismissed = new Set(getDismissedRatingKeys());
    track.querySelectorAll('.rate-watched-card').forEach(card => {
        if (dismissed.has(card.getAttribute('data-rate-card-key'))) {
            card.remove();
        }
    });
    if (track.querySelectorAll('.rate-watched-card').length === 0) {
        section.remove();
    }
}
document.addEventListener('DOMContentLoaded', applyDismissedRateWatchedCards);

function _getCsrfToken() {
    const match = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
    return match ? decodeURIComponent(match[1]) : '';
}

function submitInlineRating(btn, mediaType, tmdbId, score, title) {
    const card = btn.closest('.rate-watched-card');
    const starsWrap = btn.closest('.quick-rate-popover');
    if (starsWrap) {
        starsWrap.setAttribute('data-score', String(score));
        resetCardStars(starsWrap);
        starsWrap.style.pointerEvents = 'none';
    }
    fetch('/progress/rate/', {
        method: 'POST',
        headers: {
            'Content-Type': 'application/json',
            'X-CSRFToken': _getCsrfToken(),
        },
        body: JSON.stringify({ tmdb_id: parseInt(tmdbId, 10), media_type: mediaType, score: parseInt(score, 10) }),
    })
        .then(res => res.ok ? res.json() : Promise.reject(res))
        .then(() => {
            if (card) {
                const body = card.querySelector('.min-w-0.flex-1');
                const row = starsWrap ? starsWrap.parentElement : null;
                if (body) {
                    const note = document.createElement('p');
                    note.className = 'text-[11px] font-medium text-amber-300';
                    note.textContent = `Saved ${score}/5 — Suggestions updated`;
                    if (row && row.hasAttribute('data-rate-row')) {
                        row.replaceWith(note);
                    } else if (starsWrap) {
                        starsWrap.replaceWith(note);
                    }
                }
                setTimeout(() => removeRateWatchedCard(card), 1200);
            }
            document.querySelectorAll(`#card-rate-${mediaType}-${tmdbId}`).forEach(c => setCardRatingState(c, score));
            if (typeof showToast === 'function') {
                showToast(`Rated ${title} ${score}/5`, 'success');
            }
        })
        .catch(() => {
            if (starsWrap) starsWrap.style.pointerEvents = '';
            if (typeof showToast === 'function') showToast('Could not save rating. Please try again.', 'error');
        });
}
window.submitInlineRating = submitInlineRating;

function _findTitleMetaForPrompt(tmdbId, mediaType) {
    const card = document.querySelector(`[data-tmdb-id="${tmdbId}"][data-media-type="${mediaType}"], [data-tmdb-id="${tmdbId}"]`);
    if (card) {
        return {
            title: card.getAttribute('data-title') || (mediaType === 'tv' ? 'this series' : 'this movie'),
            poster: card.getAttribute('data-poster') || '',
        };
    }
    const h1 = document.querySelector('h1');
    const detailPoster = document.querySelector('section img[src*="image.tmdb.org/t/p/w500"]');
    return {
        title: h1 ? h1.textContent.trim() : (mediaType === 'tv' ? 'this series' : 'this movie'),
        poster: detailPoster ? detailPoster.getAttribute('src') : '',
    };
}

function showRatingPromptToast(opts) {
    const toast = document.getElementById('rating-prompt-toast');
    if (!toast || !opts) return;
    const key = opts.isSaga ? `saga:${opts.collectionId}` : `${opts.mediaType}:${opts.tmdbId}`;
    if (isRatingPromptDismissed(key)) return;

    __ratingToastState = { ...opts, key };
    const labelEl = document.getElementById('rating-toast-label');
    const titleEl = document.getElementById('rating-toast-title');
    const posterWrap = document.getElementById('rating-toast-poster-wrap');
    const posterEl = document.getElementById('rating-toast-poster');
    const starsEl = document.getElementById('rating-toast-stars');
    const confirmEl = document.getElementById('rating-toast-confirm');
    const progressEl = document.getElementById('rating-toast-progress');

    if (labelEl) labelEl.textContent = opts.label || 'Marked as watched';
    if (titleEl) titleEl.textContent = opts.title ? `Rate ${opts.title}` : 'How was it?';
    if (posterWrap && posterEl) {
        if (opts.poster) {
            posterEl.src = opts.poster;
            posterEl.alt = opts.title || '';
            posterWrap.classList.remove('hidden');
        } else {
            posterWrap.classList.add('hidden');
        }
    }
    if (starsEl) {
        starsEl.classList.remove('hidden');
        starsEl.style.pointerEvents = '';
        starsEl.setAttribute('data-score', '0');
        resetCardStars(starsEl);
    }
    if (confirmEl) {
        confirmEl.classList.add('hidden');
        confirmEl.textContent = '';
    }

    toast.classList.remove('hidden');
    requestAnimationFrame(() => {
        toast.classList.remove('translate-y-4', 'opacity-0');
        toast.classList.add('translate-y-0', 'opacity-100');
    });

    if (progressEl) {
        progressEl.style.transition = 'none';
        progressEl.style.width = '100%';
        requestAnimationFrame(() => {
            progressEl.style.transition = 'width 8000ms linear';
            progressEl.style.width = '0%';
        });
    }
    clearTimeout(__ratingToastTimer);
    __ratingToastTimer = setTimeout(() => hideRatingPromptToast(), 8000);
}
window.showRatingPromptToast = showRatingPromptToast;

function pauseRatingPromptToast() {
    clearTimeout(__ratingToastTimer);
    const progressEl = document.getElementById('rating-toast-progress');
    if (progressEl) {
        const currentWidth = getComputedStyle(progressEl).width;
        progressEl.style.transition = 'none';
        progressEl.style.width = currentWidth;
    }
}
window.pauseRatingPromptToast = pauseRatingPromptToast;

function resumeRatingPromptToast() {
    const toast = document.getElementById('rating-prompt-toast');
    if (!toast || toast.classList.contains('hidden')) return;
    const confirmEl = document.getElementById('rating-toast-confirm');
    if (confirmEl && !confirmEl.classList.contains('hidden')) return;
    const progressEl = document.getElementById('rating-toast-progress');
    if (progressEl) {
        progressEl.style.transition = 'width 3500ms linear';
        progressEl.style.width = '0%';
    }
    clearTimeout(__ratingToastTimer);
    __ratingToastTimer = setTimeout(() => hideRatingPromptToast(), 3500);
}
window.resumeRatingPromptToast = resumeRatingPromptToast;

function hideRatingPromptToast() {
    clearTimeout(__ratingToastTimer);
    const toast = document.getElementById('rating-prompt-toast');
    if (!toast) return;
    toast.classList.remove('translate-y-0', 'opacity-100');
    toast.classList.add('translate-y-4', 'opacity-0');
    setTimeout(() => toast.classList.add('hidden'), 280);
}
window.hideRatingPromptToast = hideRatingPromptToast;

function dismissRatingPromptToast() {
    if (__ratingToastState && __ratingToastState.key) {
        addDismissedRatingKey(__ratingToastState.key);
    }
    hideRatingPromptToast();
}
window.dismissRatingPromptToast = dismissRatingPromptToast;

function submitRatingPromptToast(score) {
    if (!__ratingToastState) return;
    const state = __ratingToastState;
    const starsEl = document.getElementById('rating-toast-stars');
    const confirmEl = document.getElementById('rating-toast-confirm');
    if (starsEl) {
        starsEl.setAttribute('data-score', String(score));
        resetCardStars(starsEl);
        starsEl.style.pointerEvents = 'none';
    }
    const url = state.isSaga ? '/progress/collection/rate/' : '/progress/rate/';
    const body = state.isSaga
        ? { collection_id: state.collectionId, movie_ids: state.movieIds, score: parseInt(score, 10) }
        : { tmdb_id: parseInt(state.tmdbId, 10), media_type: state.mediaType || 'movie', score: parseInt(score, 10) };

    fetch(url, {
        method: 'POST',
        headers: {
            'Content-Type': 'application/json',
            'X-CSRFToken': _getCsrfToken(),
        },
        body: JSON.stringify(body),
    })
        .then(res => res.ok ? res.json() : Promise.reject(res))
        .then((resData) => {
            const ratedIds = (state.isSaga && resData && Array.isArray(resData.rated_movie_ids))
                ? resData.rated_movie_ids
                : (state.movieIds || []);
            const skipped = (resData && resData.skipped_count) || 0;
            const avgDisplay = (resData && resData.avg_display) || String(score);
            const isMixed = !!(resData && resData.is_mixed);

            if (starsEl) starsEl.classList.add('hidden');
            if (confirmEl) {
                if (state.isSaga) {
                    if (ratedIds.length === 0 && skipped > 0) {
                        confirmEl.textContent = `Kept ${skipped} existing individual ratings`;
                    } else if (skipped > 0) {
                        confirmEl.textContent = `Rated ${ratedIds.length} unrated (kept ${skipped} existing)`;
                    } else {
                        confirmEl.textContent = `Rated saga ${score}/5 — Suggestions updated`;
                    }
                } else {
                    confirmEl.textContent = `Saved ${score}/5 — Suggestions updated`;
                }
                confirmEl.classList.remove('hidden');
            }
            if (state.isSaga && Array.isArray(ratedIds)) {
                ratedIds.forEach(id => {
                    document.querySelectorAll(`#card-rate-movie-${id}`).forEach(c => setCardRatingState(c, score));
                    const homeCard = document.querySelector(`.rate-watched-card[data-rate-card-key="movie:${id}"]`);
                    if (homeCard) removeRateWatchedCard(homeCard);
                });
                const rateWrap = document.getElementById(`collection-rate-${state.collectionId}`);
                if (rateWrap) {
                    const triggerBtn = rateWrap.querySelector('button[onclick*="toggleCardRate"]');
                    if (triggerBtn) {
                        const labelText = isMixed ? 'Avg' : 'Saga Rated';
                        triggerBtn.innerHTML = `<svg class="w-3.5 h-3.5 fill-amber-300/90 shrink-0" viewBox="0 0 20 20"><path d="M9.049 2.927c.3-.921 1.603-.921 1.902 0l1.07 3.292a1 1 0 00.95.69h3.462c.969 0 1.371 1.24.588 1.81l-2.8 2.034a1 1 0 00-.364 1.118l1.07 3.292c.3.921-.755 1.688-1.54 1.118l-2.8-2.034a1 1 0 00-1.175 0l-2.8 2.034c-.784.57-1.838-.197-1.539-1.118l1.07-3.292a1 1 0 00-.364-1.118L2.98 8.72c-.783-.57-.38-1.81.588-1.81h3.461a1 1 0 00.951-.69l1.07-3.292z"/></svg><span class="font-mono tabular-nums">${avgDisplay}/5</span><span class="hidden sm:inline text-zinc-400">${labelText}</span>`;
                    }
                }
            } else {
                document.querySelectorAll(`#card-rate-${state.mediaType || 'movie'}-${state.tmdbId}`).forEach(c => setCardRatingState(c, score));
                const homeCard = document.querySelector(`.rate-watched-card[data-rate-card-key="${state.mediaType || 'movie'}:${state.tmdbId}"]`);
                if (homeCard) removeRateWatchedCard(homeCard);
            }
            clearTimeout(__ratingToastTimer);
            __ratingToastTimer = setTimeout(() => hideRatingPromptToast(), 1900);
        })
        .catch(() => {
            if (starsEl) starsEl.style.pointerEvents = '';
            if (typeof showToast === 'function') showToast('Could not save rating. Please try again.', 'error');
        });
}
window.submitRatingPromptToast = submitRatingPromptToast;

// Global HTMX Event Listeners for Live Watch & Rating Synchronization
document.body.addEventListener('watchChanged', (e) => {
    const data = e.detail;
    if (!data || !data.tmdb_id) return;
    const mtype = data.media_type || 'movie';
    setCardWatchedState(data.tmdb_id, mtype, !!data.is_watched);
    if (data.is_watched && !data.has_rating && window.__isUserAuthenticated) {
        const meta = _findTitleMetaForPrompt(data.tmdb_id, mtype);
        showRatingPromptToast({
            tmdbId: data.tmdb_id,
            mediaType: mtype,
            title: meta.title,
            poster: meta.poster,
            label: 'Marked as watched',
        });
    }
});

document.body.addEventListener('ratingChanged', (e) => {
    const data = e.detail;
    if (!data || !data.tmdb_id) return;
    const mtype = data.media_type || 'movie';
    const score = parseInt(data.score || 0, 10);
    const rateContainers = document.querySelectorAll(`#card-rate-${mtype}-${data.tmdb_id}`);
    rateContainers.forEach(container => {
        setCardRatingState(container, score);
    });
    if (score > 0) {
        document.querySelectorAll(`.rate-watched-card[data-rate-card-key^="${mtype}:${data.tmdb_id}"]`).forEach(c => removeRateWatchedCard(c));
    }
});

document.body.addEventListener('sagaWatchedChanged', (e) => {
    const data = e.detail;
    if (!data || !data.movie_ids) return;
    const isWatched = !!data.is_all_watched;
    data.movie_ids.forEach(id => {
        setCardWatchedState(id, 'movie', isWatched);
    });
    const skipped = parseInt(data.skipped_unreleased || 0, 10);
    if (isWatched && skipped > 0 && typeof showToast === 'function') {
        showToast(`Marked ${data.movie_ids.length} released watched (skipped ${skipped} unreleased)`, 'info');
    }
    if (isWatched && !data.has_rating && window.__isUserAuthenticated) {
        showRatingPromptToast({
            isSaga: true,
            collectionId: data.collection_id,
            movieIds: data.movie_ids,
            title: skipped > 0 ? 'the released saga' : 'this entire saga',
            label: 'Saga marked as watched',
        });
    }
});

document.body.addEventListener('sagaRatingChanged', (e) => {
    const data = e.detail;
    if (!data || !data.movie_ids) return;
    const score = parseInt(data.score || 0, 10);
    data.movie_ids.forEach(id => {
        const rateContainers = document.querySelectorAll(`#card-rate-movie-${id}`);
        rateContainers.forEach(container => {
            setCardRatingState(container, score);
        });
    });
});

// --- Universal Card Click-to-Details Navigation ---
function navigateToCard(event, url) {
    if (!url || !event) return;
    // Disregard clicks inside buttons, links, inputs, or rating popover elements or rail navigation buttons
    if (event.target.closest('button, a, input, select, textarea, .quick-rate-popover, .quick-rate-wrapper, .rail-next-btn, .rail-prev-btn, .rail-arrow, [class*="rail-btn"]')) {
        return;
    }
    // Prevent navigation if the user was actively selecting text
    const selection = window.getSelection();
    if (selection && selection.toString().trim().length > 0) {
        return;
    }
    // Middle click or modifier keys (Ctrl/Cmd) open details in new tab
    if (event.ctrlKey || event.metaKey || event.button === 1) {
        window.open(url, '_blank');
    } else {
        window.location.href = url;
    }
}
window.navigateToCard = navigateToCard;

// --- Phase 3: Mobile & Tablet Card Quick-Action Bottom Sheet ---
let __activeSheetCard = null;
let __activeSheetTrigger = null;

function renderMobileSheetState(isSaved, isWatched, score) {
    const wlBtn = document.getElementById('sheet-watchlist-btn');
    const wlLabel = document.getElementById('sheet-watchlist-label');
    const wlBadge = document.getElementById('sheet-watchlist-badge');
    const wlIcon = document.getElementById('sheet-watchlist-icon');
    if (wlBtn && wlLabel && wlBadge && wlIcon) {
        if (isSaved) {
            wlBtn.className = 'w-full min-h-[46px] px-4 py-2.5 rounded-2xl bg-brand-500/15 hover:bg-brand-500/25 border border-brand-500/40 text-white font-semibold text-sm flex items-center justify-between active:scale-[0.98] transition';
            wlLabel.textContent = 'In My List';
            wlBadge.textContent = 'Saved';
            wlBadge.className = 'text-[11px] font-mono uppercase tracking-wider text-brand-400';
            wlIcon.innerHTML = '<path stroke-linecap="round" stroke-linejoin="round" stroke-width="2.5" d="M5 13l4 4L19 7"/>';
        } else {
            wlBtn.className = 'w-full min-h-[46px] px-4 py-2.5 rounded-2xl bg-zinc-900 hover:bg-zinc-800 border border-white/[0.08] text-gray-100 font-semibold text-sm flex items-center justify-between active:scale-[0.98] transition';
            wlLabel.textContent = 'Add to My List';
            wlBadge.textContent = '';
            wlIcon.innerHTML = '<path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M12 4v16m8-8H4"/>';
        }
    }

    const wBtn = document.getElementById('sheet-watched-btn');
    const wLabel = document.getElementById('sheet-watched-label');
    const wBadge = document.getElementById('sheet-watched-badge');
    const wIcon = document.getElementById('sheet-watched-icon');
    if (wBtn && wLabel && wBadge && wIcon) {
        if (isWatched) {
            wBtn.className = 'w-full min-h-[46px] px-4 py-2.5 rounded-2xl bg-emerald-500/15 hover:bg-emerald-500/25 border border-emerald-500/40 text-white font-semibold text-sm flex items-center justify-between active:scale-[0.98] transition';
            wLabel.textContent = 'Watched';
            wBadge.textContent = 'Seen';
            wBadge.className = 'text-[11px] font-mono uppercase tracking-wider text-emerald-400';
            wIcon.setAttribute('fill', 'currentColor');
        } else {
            wBtn.className = 'w-full min-h-[46px] px-4 py-2.5 rounded-2xl bg-zinc-900 hover:bg-zinc-800 border border-white/[0.08] text-gray-100 font-semibold text-sm flex items-center justify-between active:scale-[0.98] transition';
            wLabel.textContent = 'Mark as Watched';
            wBadge.textContent = '';
            wIcon.setAttribute('fill', 'none');
        }
    }

    const numericScore = parseInt(score || 0, 10);
    document.querySelectorAll('#sheet-stars-row .sheet-star-btn').forEach(btn => {
        const starVal = parseInt(btn.getAttribute('data-star') || 0, 10);
        if (starVal <= numericScore) {
            btn.classList.remove('text-gray-500', 'border-white/[0.06]');
            btn.classList.add('text-yellow-400', 'bg-yellow-500/15', 'border-yellow-500/40');
        } else {
            btn.classList.add('text-gray-500', 'border-white/[0.06]');
            btn.classList.remove('text-yellow-400', 'bg-yellow-500/15', 'border-yellow-500/40');
        }
    });
    const clearBtn = document.getElementById('sheet-clear-rating-btn');
    if (clearBtn) {
        clearBtn.classList.toggle('hidden', numericScore <= 0);
    }
}

function openCardQuickSheet(triggerEl) {
    triggerHaptic(12);
    const sheet = document.getElementById('mobile-card-sheet');
    const backdrop = document.getElementById('mobile-card-sheet-backdrop');
    if (!sheet || !backdrop || !triggerEl) return;

    __activeSheetTrigger = triggerEl;
    __activeSheetCard = triggerEl.closest('.group\\/card');

    const tmdbId = triggerEl.getAttribute('data-tmdb-id');
    const mediaType = triggerEl.getAttribute('data-media-type') || 'movie';
    const title = triggerEl.getAttribute('data-title') || '';
    const year = triggerEl.getAttribute('data-year') || '';
    const poster = triggerEl.getAttribute('data-poster') || '';
    const watchUrl = triggerEl.getAttribute('data-watch-url') || '#';
    const detailUrl = triggerEl.getAttribute('data-detail-url') || '#';

    sheet.setAttribute('data-tmdb-id', tmdbId);
    sheet.setAttribute('data-media-type', mediaType);

    document.getElementById('sheet-title').textContent = title;
    const typeLabel = mediaType === 'tv' ? 'TV Series' : 'Movie';
    document.getElementById('sheet-meta').textContent = year ? `${year} • ${typeLabel}` : typeLabel;
    document.getElementById('sheet-watch-link').href = watchUrl;
    document.getElementById('sheet-detail-link').href = detailUrl;

    const posterImg = document.getElementById('sheet-poster');
    const posterFallback = document.getElementById('sheet-poster-fallback');
    if (poster) {
        posterImg.src = poster;
        posterImg.alt = title;
        posterImg.classList.remove('hidden');
        posterFallback.classList.add('hidden');
    } else {
        posterImg.classList.add('hidden');
        posterFallback.textContent = title;
        posterFallback.classList.remove('hidden');
    }

    // Read current live state from the underlying card DOM
    let isSaved = false;
    let isWatched = false;
    let score = 0;
    if (__activeSheetCard) {
        const wlCardBtn = __activeSheetCard.querySelector('button[hx-post="/library/toggle/"]');
        if (wlCardBtn) {
            const t = (wlCardBtn.getAttribute('title') || '').toLowerCase();
            isSaved = t.includes('saved') || t.includes('in my list');
        }
        const watchBtn = __activeSheetCard.querySelector(`#card-watch-btn-${mediaType}-${tmdbId}`);
        if (watchBtn) {
            isWatched = (watchBtn.getAttribute('title') || '').toLowerCase().includes('unmark');
        }
        const pop = __activeSheetCard.querySelector('.quick-rate-popover');
        if (pop) {
            score = parseInt(pop.getAttribute('data-score') || 0, 10);
        }
    }

    sheet.setAttribute('data-saved', isSaved ? '1' : '0');
    sheet.setAttribute('data-watched', isWatched ? '1' : '0');
    sheet.setAttribute('data-score', String(score));
    renderMobileSheetState(isSaved, isWatched, score);

    backdrop.classList.remove('hidden');
    sheet.classList.remove('hidden');
    requestAnimationFrame(() => {
        backdrop.classList.remove('opacity-0');
        sheet.classList.remove('translate-y-full');
    });
    document.body.style.overflow = 'hidden';
}
window.openCardQuickSheet = openCardQuickSheet;

function closeCardQuickSheet() {
    triggerHaptic(8);
    const sheet = document.getElementById('mobile-card-sheet');
    const backdrop = document.getElementById('mobile-card-sheet-backdrop');
    if (!sheet || !backdrop || sheet.classList.contains('hidden')) return;

    backdrop.classList.add('opacity-0');
    sheet.classList.add('translate-y-full');
    setTimeout(() => {
        backdrop.classList.add('hidden');
        sheet.classList.add('hidden');
    }, 200);
    document.body.style.overflow = '';
}
window.closeCardQuickSheet = closeCardQuickSheet;

function toggleSheetWatchlist() {
    if (window.__isUserAuthenticated === false) {
        closeCardQuickSheet();
        if (typeof promptAuthModal === 'function') {
            promptAuthModal('Add to My List', 'Sign in to save this title to your watchlist.');
        } else {
            window.location.href = '/accounts/login/?next=' + encodeURIComponent(window.location.pathname + window.location.search);
        }
        return;
    }
    const sheet = document.getElementById('mobile-card-sheet');
    if (!sheet) return;
    const tmdbId = sheet.getAttribute('data-tmdb-id');
    const mediaType = sheet.getAttribute('data-media-type') || 'movie';
    const token = getCookie('csrftoken');

    const body = new URLSearchParams({ tmdb_id: tmdbId, media_type: mediaType, variant: 'card' });
    fetch('/library/toggle/', {
        method: 'POST',
        headers: { 'X-CSRFToken': token || '' },
        body
    }).then(async (res) => {
        if (res.redirected && res.url.includes('/accounts/login/')) {
            if (typeof promptAuthModal === 'function') {
                promptAuthModal('Add to My List', 'Sign in to save this title to your watchlist.');
            } else {
                window.location.href = res.url;
            }
            return;
        }
        if (!res.ok) return;
        const html = await res.text();
        const isSaved = html.includes('In My List') || html.includes('Saved in My List') || html.includes('M5 13l4 4L19 7');
        sheet.setAttribute('data-saved', isSaved ? '1' : '0');
        renderMobileSheetState(isSaved, sheet.getAttribute('data-watched') === '1', sheet.getAttribute('data-score'));

        // Sync matching card buttons on the page
        document.querySelectorAll('button[hx-post="/library/toggle/"]').forEach(btn => {
            const vals = btn.getAttribute('hx-vals') || '';
            if (vals.includes(`"${tmdbId}"`) && vals.includes(`"${mediaType}"`) && vals.includes('"card"')) {
                const tpl = document.createElement('template');
                tpl.innerHTML = html.trim();
                const newBtn = tpl.content.firstChild;
                if (newBtn && btn.parentNode) {
                    btn.parentNode.replaceChild(newBtn, btn);
                    if (window.htmx) htmx.process(newBtn);
                }
            }
        });
        if (typeof showToast === 'function') {
            showToast(isSaved ? 'Added to My List' : 'Removed from My List', isSaved ? 'success' : 'info');
        }
    });
}
window.toggleSheetWatchlist = toggleSheetWatchlist;

function toggleSheetWatched() {
    if (window.__isUserAuthenticated === false) {
        closeCardQuickSheet();
        if (typeof promptAuthModal === 'function') {
            promptAuthModal('Mark as Watched', 'Sign in to track what you have watched.');
        } else {
            window.location.href = '/accounts/login/?next=' + encodeURIComponent(window.location.pathname + window.location.search);
        }
        return;
    }
    const sheet = document.getElementById('mobile-card-sheet');
    if (!sheet) return;
    const tmdbId = sheet.getAttribute('data-tmdb-id');
    const mediaType = sheet.getAttribute('data-media-type') || 'movie';
    const token = getCookie('csrftoken');

    const body = new URLSearchParams({ tmdb_id: tmdbId, media_type: mediaType });
    fetch('/progress/mark-watched/', {
        method: 'POST',
        headers: { 'X-CSRFToken': token || '' },
        body
    }).then(async (res) => {
        if (res.redirected && res.url.includes('/accounts/login/')) {
            if (typeof promptAuthModal === 'function') {
                promptAuthModal('Mark as Watched', 'Sign in to track what you have watched.');
            } else {
                window.location.href = res.url;
            }
            return;
        }
        if (!res.ok) return;
        const data = await res.json();
        const isWatched = !!data.is_watched;
        sheet.setAttribute('data-watched', isWatched ? '1' : '0');
        renderMobileSheetState(sheet.getAttribute('data-saved') === '1', isWatched, sheet.getAttribute('data-score'));
        setCardWatchedState(tmdbId, mediaType, isWatched);
        if (typeof showToast === 'function') {
            showToast(isWatched ? 'Marked as Watched' : 'Removed watched status', isWatched ? 'success' : 'info');
        }
    });
}
window.toggleSheetWatched = toggleSheetWatched;

function submitSheetRating(score) {
    if (window.__isUserAuthenticated === false) {
        closeCardQuickSheet();
        if (typeof promptAuthModal === 'function') {
            promptAuthModal('Rate Titles', 'Sign in to rate titles with stars.');
        } else {
            window.location.href = '/accounts/login/?next=' + encodeURIComponent(window.location.pathname + window.location.search);
        }
        return;
    }
    const sheet = document.getElementById('mobile-card-sheet');
    if (!sheet) return;
    const tmdbId = sheet.getAttribute('data-tmdb-id');
    const mediaType = sheet.getAttribute('data-media-type') || 'movie';
    const token = getCookie('csrftoken');
    const isRemoval = !score || score <= 0;
    const url = isRemoval ? '/progress/rate/remove/' : '/progress/rate/';
    const body = isRemoval
        ? new URLSearchParams({ tmdb_id: tmdbId, media_type: mediaType })
        : new URLSearchParams({ tmdb_id: tmdbId, media_type: mediaType, score: String(score) });

    fetch(url, {
        method: 'POST',
        headers: { 'X-CSRFToken': token || '' },
        body
    }).then(async (res) => {
        if (res.redirected && res.url.includes('/accounts/login/')) {
            if (typeof promptAuthModal === 'function') {
                promptAuthModal('Rate Titles', 'Sign in to rate titles with stars.');
            } else {
                window.location.href = res.url;
            }
            return;
        }
        if (!res.ok) return;
        const finalScore = isRemoval ? 0 : score;
        sheet.setAttribute('data-score', String(finalScore));
        renderMobileSheetState(sheet.getAttribute('data-saved') === '1', sheet.getAttribute('data-watched') === '1', finalScore);
        document.querySelectorAll(`#card-rate-${mediaType}-${tmdbId}`).forEach(container => {
            setCardRatingState(container, finalScore);
        });
        if (typeof showToast === 'function') {
            showToast(finalScore > 0 ? `Rated ${finalScore}/5 stars` : 'Rating removed', finalScore > 0 ? 'success' : 'info');
        }
    });
}
window.submitSheetRating = submitSheetRating;

// --- Phase 4: Multi-Spotlight Hero Carousel ---
let __heroIndex = 0;
let __heroTimer = null;

function heroGoToSlide(index) {
    const root = document.getElementById('hero-spotlight');
    if (!root) return;
    const slides = root.querySelectorAll('.hero-slide');
    const dots = root.querySelectorAll('.hero-dot');
    if (!slides.length) return;

    __heroIndex = ((index % slides.length) + slides.length) % slides.length;
    slides.forEach((slide, i) => {
        const active = i === __heroIndex;
        slide.classList.toggle('relative', active);
        slide.classList.toggle('absolute', !active);
        slide.classList.toggle('inset-0', !active);
        slide.classList.toggle('opacity-100', active);
        slide.classList.toggle('z-10', active);
        slide.classList.toggle('pointer-events-auto', active);
        slide.classList.toggle('is-active', active);
        slide.classList.toggle('opacity-0', !active);
        slide.classList.toggle('z-0', !active);
        slide.classList.toggle('pointer-events-none', !active);
        slide.style.opacity = active ? '1' : '0';
        slide.style.zIndex = active ? '10' : '0';
        slide.style.pointerEvents = active ? 'auto' : 'none';
        slide.setAttribute('aria-hidden', active ? 'false' : 'true');
    });

    dots.forEach((dot, i) => {
        const active = i === __heroIndex;
        dot.classList.toggle('w-6', active);
        dot.classList.toggle('bg-white', active);
        dot.classList.toggle('w-2', !active);
        dot.classList.toggle('bg-white/30', !active);
        dot.style.width = active ? '1.5rem' : '0.5rem';
    });
}
window.heroGoToSlide = heroGoToSlide;

function heroStepSlide(delta) {
    heroGoToSlide(__heroIndex + (delta || 1));
    restartHeroAutoplay();
}
window.heroStepSlide = heroStepSlide;

function restartHeroAutoplay() {
    if (__heroTimer) {
        clearInterval(__heroTimer);
        __heroTimer = null;
    }
    const root = document.getElementById('hero-spotlight');
    if (!root) return;
    const slides = root.querySelectorAll('.hero-slide');
    if (slides.length <= 1) return;
    if (window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;

    __heroTimer = setInterval(() => {
        heroGoToSlide(__heroIndex + 1);
    }, 7000);
}

function initHeroSpotlight() {
    const root = document.getElementById('hero-spotlight');
    if (!root) return;
    const slides = root.querySelectorAll('.hero-slide');
    if (slides.length <= 1) return;

    heroGoToSlide(0);
    restartHeroAutoplay();

    root.addEventListener('mouseenter', () => {
        if (__heroTimer) { clearInterval(__heroTimer); __heroTimer = null; }
    });
    root.addEventListener('mouseleave', restartHeroAutoplay);
    root.addEventListener('focusin', () => {
        if (__heroTimer) { clearInterval(__heroTimer); __heroTimer = null; }
    });
    root.addEventListener('focusout', restartHeroAutoplay);

    // Touch swipe support on hero banner
    let touchStartX = 0;
    root.addEventListener('touchstart', (e) => {
        if (e.touches && e.touches.length === 1) touchStartX = e.touches[0].clientX;
    }, { passive: true });
    root.addEventListener('touchend', (e) => {
        if (!touchStartX || !e.changedTouches || !e.changedTouches.length) return;
        const dx = e.changedTouches[0].clientX - touchStartX;
        touchStartX = 0;
        if (Math.abs(dx) > 50) {
            heroStepSlide(dx < 0 ? 1 : -1);
        }
    }, { passive: true });
}

// --- Spacebar Quick Peek & Catalog Grid/List Switcher Engine (Phase 4) ---
window.__lastHoveredCard = null;

document.addEventListener('mouseover', (e) => {
    const card = e.target.closest('[data-tmdb-id]');
    if (card) window.__lastHoveredCard = card;
}, { passive: true });

document.addEventListener('focusin', (e) => {
    const card = e.target.closest('[data-tmdb-id]');
    if (card) window.__lastHoveredCard = card;
}, { passive: true });

function setCatalogView(mode) {
    const grid = document.getElementById('catalog-grid');
    const gridBtn = document.getElementById('catalog-view-grid-btn');
    const listBtn = document.getElementById('catalog-view-list-btn');
    if (!grid) return;

    const isList = mode === 'list';
    grid.classList.toggle('is-list-view', isList);
    if (gridBtn && listBtn) {
        gridBtn.className = isList
            ? 'p-1.5 rounded-lg text-zinc-400 hover:text-white transition'
            : 'p-1.5 rounded-lg text-zinc-950 bg-white transition shadow-sm';
        listBtn.className = isList
            ? 'p-1.5 rounded-lg text-zinc-950 bg-white transition shadow-sm'
            : 'p-1.5 rounded-lg text-zinc-400 hover:text-white transition';
    }
    try {
        localStorage.setItem('filvora_catalog_view', mode);
    } catch (e) {}
}
window.setCatalogView = setCatalogView;

function initCatalogView() {
    try {
        const savedMode = localStorage.getItem('filvora_catalog_view');
        if (savedMode === 'list') {
            setCatalogView('list');
        }
    } catch (e) {}
}
window.initCatalogView = initCatalogView;

let __activePeekCard = null;

function openQuickPeek(cardEl) {
    if (!cardEl) return;
    const modal = document.getElementById('quick-peek-modal');
    const backdrop = document.getElementById('quick-peek-backdrop');
    if (!modal || !backdrop) return;

    __activePeekCard = cardEl;

    const tmdbId = cardEl.getAttribute('data-tmdb-id') || '';
    const mediaType = cardEl.getAttribute('data-media-type') || 'movie';
    const title = cardEl.getAttribute('data-title') || '';
    const year = cardEl.getAttribute('data-year') || '';
    const rating = cardEl.getAttribute('data-rating') || '';
    const ageRating = cardEl.getAttribute('data-age-rating') || (mediaType === 'tv' ? 'TV-MA' : 'PG-13');
    const overview = cardEl.getAttribute('data-overview') || 'No storyline summary available.';
    const poster = cardEl.getAttribute('data-poster') || '';
    const backdropImg = cardEl.getAttribute('data-backdrop') || '';
    const watchUrl = cardEl.getAttribute('data-watch-url') || (mediaType === 'tv' ? `/watch/tv/${tmdbId}/1/1/` : `/watch/movie/${tmdbId}/`);
    const detailUrl = cardEl.getAttribute('data-detail-url') || (mediaType === 'tv' ? `/series/${tmdbId}/` : `/movies/${tmdbId}/`);

    modal.setAttribute('data-tmdb-id', tmdbId);
    modal.setAttribute('data-media-type', mediaType);

    const titleEl = document.getElementById('quick-peek-title');
    if (titleEl) titleEl.textContent = title;

    const mediaBadge = document.getElementById('quick-peek-media-type');
    if (mediaBadge) mediaBadge.textContent = mediaType === 'tv' ? 'TV Series' : 'Movie';

    const yearEl = document.getElementById('quick-peek-year');
    if (yearEl) yearEl.textContent = year;

    const ageEl = document.getElementById('quick-peek-age-rating');
    if (ageEl) ageEl.textContent = ageRating;

    const ratingEl = document.getElementById('quick-peek-rating');
    if (ratingEl) ratingEl.textContent = rating ? `★ ${rating}` : '★ --';

    const overviewEl = document.getElementById('quick-peek-overview');
    if (overviewEl) overviewEl.textContent = overview;

    const posterEl = document.getElementById('quick-peek-poster');
    const posterFallback = document.getElementById('quick-peek-poster-fallback');
    if (posterEl) {
        if (poster) {
            posterEl.src = poster;
            posterEl.alt = title;
            posterEl.classList.remove('hidden');
            if (posterFallback) posterFallback.classList.add('hidden');
        } else {
            posterEl.classList.add('hidden');
            if (posterFallback) {
                posterFallback.textContent = title;
                posterFallback.classList.remove('hidden');
            }
        }
    }

    const backdropEl = document.getElementById('quick-peek-backdrop-img');
    if (backdropEl) {
        if (backdropImg) {
            backdropEl.src = backdropImg;
            backdropEl.classList.remove('hidden');
        } else if (poster) {
            backdropEl.src = poster;
            backdropEl.classList.remove('hidden');
        } else {
            backdropEl.classList.add('hidden');
        }
    }

    const watchBtn = document.getElementById('quick-peek-watch-btn');
    if (watchBtn) watchBtn.href = watchUrl;

    const detailBtn = document.getElementById('quick-peek-detail-btn');
    if (detailBtn) detailBtn.href = detailUrl;

    const trailerBtn = document.getElementById('quick-peek-trailer-btn');
    if (trailerBtn) {
        trailerBtn.onclick = function() {
            closeQuickPeekModal();
            if (typeof openTrailerFor === 'function') {
                openTrailerFor(mediaType, tmdbId, title);
            }
        };
    }

    // Lock background page scroll while Quick Peek is open
    document.documentElement.style.overflow = 'hidden';
    document.body.style.overflow = 'hidden';

    // Show modal dialog
    backdrop.classList.remove('hidden');
    modal.classList.remove('hidden');
    requestAnimationFrame(() => {
        backdrop.classList.remove('opacity-0');
        modal.classList.remove('opacity-0', 'scale-95', 'pointer-events-none');
        modal.classList.add('opacity-100', 'scale-100');
    });

    if (watchBtn) watchBtn.focus();
    triggerHaptic(10);
}
window.openQuickPeek = openQuickPeek;

function closeQuickPeekModal() {
    const modal = document.getElementById('quick-peek-modal');
    const backdrop = document.getElementById('quick-peek-backdrop');
    if (!modal || !backdrop || modal.classList.contains('hidden')) return;

    backdrop.classList.add('opacity-0');
    modal.classList.add('opacity-0', 'scale-95', 'pointer-events-none');
    modal.classList.remove('opacity-100', 'scale-100');

    // Restore background page scroll
    document.documentElement.style.overflow = '';
    document.body.style.overflow = '';

    setTimeout(() => {
        backdrop.classList.add('hidden');
        modal.classList.add('hidden');
    }, 200);

    triggerHaptic(8);
}
window.closeQuickPeekModal = closeQuickPeekModal;

// --- Password Visibility Toggle Engine ---
function togglePasswordVisibility(inputId, btnEl) {
    const input = document.getElementById(inputId);
    if (!input) return;
    const isPassword = input.type === 'password';
    input.type = isPassword ? 'text' : 'password';
    if (btnEl) {
        btnEl.setAttribute('aria-label', isPassword ? 'Hide password' : 'Show password');
        btnEl.setAttribute('title', isPassword ? 'Hide password' : 'Show password');
        const eyeIcon = btnEl.querySelector('.pwd-eye-icon');
        const eyeOffIcon = btnEl.querySelector('.pwd-eye-off-icon');
        if (eyeIcon && eyeOffIcon) {
            eyeIcon.classList.toggle('hidden', isPassword);
            eyeOffIcon.classList.toggle('hidden', !isPassword);
        }
    }
}
window.togglePasswordVisibility = togglePasswordVisibility;

// --- Guest-to-Account Watch History & Library Bridge ---

function initGuestMigrationNotice() {
    if (window.__guestMigrationNotice && typeof showToast === 'function') {
        showToast(window.__guestMigrationNotice, 'success');
        window.__guestMigrationNotice = null;
    }
}
window.initGuestMigrationNotice = initGuestMigrationNotice;

function initGuestWatchlist() {
    let guestList = [];
    try {
        guestList = JSON.parse(localStorage.getItem('filvora_guest_watchlist') || '[]');
    } catch (e) {
        guestList = [];
    }
    const savedIds = new Set(guestList.map(item => String(item.tmdb_id)));

    document.querySelectorAll('[data-guest-watchlist-id]').forEach(btn => {
        const id = btn.getAttribute('data-guest-watchlist-id');
        const icon = btn.querySelector('.guest-wl-icon');
        const label = btn.querySelector('.guest-wl-label');
        if (savedIds.has(String(id))) {
            btn.classList.add('bg-white', 'text-zinc-950', 'border-white');
            btn.classList.remove('bg-gray-900/90', 'border-gray-700', 'text-white');
            if (icon) {
                icon.innerHTML = '<path stroke-linecap="round" stroke-linejoin="round" stroke-width="2.5" d="M5 13l4 4L19 7" />';
            }
            if (label) label.textContent = 'Saved In List';
        } else {
            btn.classList.remove('bg-white', 'text-zinc-950', 'border-white', 'bg-brand-500', 'border-transparent', 'shadow-brand-500/20');
            btn.classList.add('bg-gray-900/90', 'border-gray-700', 'text-white');
            if (icon) {
                icon.innerHTML = '<path stroke-linecap="round" stroke-linejoin="round" stroke-width="2.5" d="M12 4v16m8-8H4" />';
            }
            if (label) label.textContent = 'Add to My List';
        }
    });
}
window.initGuestWatchlist = initGuestWatchlist;

function toggleGuestWatchlist(btnEl, tmdbId, mediaType = 'movie', title = '') {
    if (!tmdbId) return;
    let guestList = [];
    try {
        guestList = JSON.parse(localStorage.getItem('filvora_guest_watchlist') || '[]');
    } catch (e) {
        guestList = [];
    }

    const strId = String(tmdbId);
    const existingIndex = guestList.findIndex(item => String(item.tmdb_id) === strId && (item.media_type || 'movie') === mediaType);

    if (existingIndex >= 0) {
        guestList.splice(existingIndex, 1);
        if (typeof showToast === 'function') {
            showToast(`Removed from temporary list`, 'info');
        }
    } else {
        guestList.push({
            tmdb_id: parseInt(tmdbId, 10),
            media_type: mediaType,
            title: title || '',
            added_at: Date.now()
        });
        if (typeof showToast === 'function') {
            showToast(`Saved to guest list. Sign in to sync across devices.`, 'success');
        }
    }

    try {
        localStorage.setItem('filvora_guest_watchlist', JSON.stringify(guestList));
    } catch (e) {}

    initGuestWatchlist();
    triggerHaptic(10);
}
window.toggleGuestWatchlist = toggleGuestWatchlist;

function syncGuestStorageIfAuthenticated() {
    if (!window.__isUserAuthenticated) return;

    let streams = [];
    let watchlist = [];

    try {
        const lastStreamRaw = localStorage.getItem('filvora_last_stream');
        if (lastStreamRaw) {
            const parsed = JSON.parse(lastStreamRaw);
            if (parsed && parsed.tmdb_id) {
                streams.push(parsed);
            }
        }
    } catch (e) {}

    try {
        const guestWlRaw = localStorage.getItem('filvora_guest_watchlist');
        if (guestWlRaw) {
            const parsed = JSON.parse(guestWlRaw);
            if (Array.isArray(parsed) && parsed.length > 0) {
                watchlist.push(...parsed);
            }
        }
    } catch (e) {}

    if (streams.length === 0 && watchlist.length === 0) return;

    const csrfToken = getCookie('csrftoken');
    fetch('/progress/claim-guest/', {
        method: 'POST',
        headers: {
            'Content-Type': 'application/json',
            'X-CSRFToken': csrfToken || '',
        },
        body: JSON.stringify({
            streams: streams,
            watchlist: watchlist,
        })
    })
    .then(res => res.json())
    .then(data => {
        if (data && data.status === 'ok') {
            try {
                localStorage.removeItem('filvora_last_stream');
                localStorage.removeItem('filvora_guest_watchlist');
            } catch (e) {}

            const total = (data.migrated_streams || 0) + (data.migrated_watchlist || 0);
            if (total > 0 && typeof showToast === 'function') {
                showToast(`Restored ${total} guest item${total > 1 ? 's' : ''} to your account`, 'success');
                window.dispatchEvent(new CustomEvent('filvora:guestClaimed', { detail: data }));
            }
        }
    })
    .catch(err => {
        console.warn('Guest data sync error:', err);
    });
}
window.syncGuestStorageIfAuthenticated = syncGuestStorageIfAuthenticated;

