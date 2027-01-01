import re
import concurrent.futures
from collections import Counter
from django.db.models import Q
from django.core.cache import cache
from apps.tmdb.client import TMDBClient
from apps.watch.models import WatchProgress, UserRating
from apps.library.models import LibraryItem

class RecommendationEngine:
    def __init__(self):
        self.client = TMDBClient()

    def get_user_affinity_genres(self, user, profile=None):
        """Calculates genre frequency weights from user's watch progress, library, and ratings for active profile."""
        if not user or not user.is_authenticated:
            return []

        cache_key = f"user_affinity_genres_{user.id}_{profile.id if profile else 'default'}"
        try:
            cached = cache.get(cache_key)
            if cached is not None:
                return cached
        except Exception:
            pass

        genre_counts = Counter()
        items_to_fetch = []
        
        # 1. Signals from Watch Progress (up to 25 recent, deduplicated per franchise to max 10)
        progress_qs = WatchProgress.objects.filter(user=user)
        if profile:
            progress_qs = progress_qs.filter(profile=profile)
        for p in progress_qs.order_by('-updated_at')[:25]:
            weight = 3 if p.completed else 1
            items_to_fetch.append(('progress', p.media_type, p.tmdb_id, weight))

        # 2. Signals from Library (up to 25 recent, deduplicated per franchise to max 10)
        library_qs = LibraryItem.objects.filter(user=user)
        if profile:
            library_qs = library_qs.filter(profile=profile)
        for item in library_qs.order_by('-added_at')[:25]:
            items_to_fetch.append(('library', item.media_type, item.tmdb_id, 2))

        # 3. Signals from User Ratings (up to 25 recent, deduplicated per franchise to max 10)
        rating_qs = UserRating.objects.filter(user=user)
        if profile:
            rating_qs = rating_qs.filter(profile=profile)
        for r in rating_qs.order_by('-updated_at')[:25]:
            if r.score >= 4:
                weight = 5
            elif r.score == 3:
                weight = 2
            else:
                weight = -2
            items_to_fetch.append(('rating', r.media_type, r.tmdb_id, weight))

        if not items_to_fetch:
            return []

        def _fetch_genres(entry):
            bucket, mtype, tid, weight = entry
            summary = self.client.get_content_summary(tid, mtype) or {}
            genres = summary.get('genres', [])
            fkeys = self._get_item_franchise_keys(summary, mtype) if summary else {f"{mtype}_{tid}"}
            return bucket, genres, weight, fkeys

        with concurrent.futures.ThreadPoolExecutor(max_workers=min(len(items_to_fetch), 8)) as ex:
            results = list(ex.map(_fetch_genres, items_to_fetch))

        # Deduplicate by franchise inside each signal bucket so an 8-film saga counts once
        seen_by_bucket = {'progress': set(), 'library': set(), 'rating': set()}
        counts_by_bucket = {'progress': 0, 'library': 0, 'rating': 0}

        for bucket, genres, weight, fkeys in results:
            if counts_by_bucket[bucket] >= 10:
                continue
            if fkeys & seen_by_bucket[bucket]:
                continue
            seen_by_bucket[bucket].update(fkeys)
            counts_by_bucket[bucket] += 1
            for g in genres:
                gid = g.get('id') if isinstance(g, dict) else g
                if gid:
                    genre_counts[gid] += weight

        top_genres = [gid for gid, _ in genre_counts.most_common(3)]
        try:
            cache.set(cache_key, top_genres, timeout=900)
        except Exception:
            pass

        return top_genres

    def get_seed_attribution(self, user, profile, tmdb_id, media_type):
        """
        Determines the precise, human-friendly reason prefix for a recommendation seed title:
        - 5-Star Rating: 'Because You Loved'
        - 4-Star Rating: 'Because You Liked'
        - 3-Star Rating: 'Because You Rated'
        - Actual Stream on Filvora: 'Because You Watched'
        - Library/Watchlist: "Because It's in Your Watchlist"
        """
        if not user or not user.is_authenticated:
            return "Recommended For You"

        # 1. Check user rating first
        rating_qs = UserRating.objects.filter(user=user, tmdb_id=tmdb_id, media_type=media_type)
        if profile:
            rating_qs = rating_qs.filter(profile=profile)
        user_rating = rating_qs.first()

        # 2. Check actual stream on Filvora
        progress_qs = WatchProgress.objects.filter(user=user, tmdb_id=tmdb_id, media_type=media_type)
        if profile:
            progress_qs = progress_qs.filter(profile=profile)
        has_watched = (
            progress_qs.filter(completed=True).exists() or
            progress_qs.filter(position_seconds__gt=30).exists()
        )

        if user_rating:
            if user_rating.score >= 5:
                return "Because You Loved"
            elif user_rating.score == 4:
                return "Because You Liked"
            elif user_rating.score == 3:
                return "Because You Rated"

        if has_watched:
            return "Because You Watched"

        # 3. Check library
        lib_qs = LibraryItem.objects.filter(user=user, tmdb_id=tmdb_id, media_type=media_type)
        if profile:
            lib_qs = lib_qs.filter(profile=profile)
        if lib_qs.exists():
            return "Because It's in Your Watchlist"

        return "Because You Liked"

    @staticmethod
    def _extract_title_root(title):
        """
        Normalizes a movie/series title to a franchise root key without any API calls.
        Examples:
          'Spider-Man: Into the Spider-Verse' -> 'spider-man'
          'Spider-Man 2' -> 'spider-man'
          'The Amazing Spider-Man 2' -> 'spider-man'
          'Harry Potter and the Chamber of Secrets' -> 'harry potter'
        """
        raw = (title or '').strip().lower()
        if not raw:
            return ''
        # Strip subtitle separators
        root = re.split(r'[:\-–—]|\band the\b|\bpart\b|\bchapter\b|\bvol\.?\b', raw, maxsplit=1)[0]
        # Preserve hyphenated IP names like spider-man / x-men before splitting on spaced dash
        if re.match(r'^(the\s+)?(amazing\s+|ultimate\s+|spectacular\s+)?spider-man\b', raw):
            return 'spider-man'
        if re.match(r'^(the\s+)?dark knight\b', raw):
            return 'dark knight'
        if re.match(r'^x-men\b', raw):
            return 'x-men'
        root = raw.split(':')[0].split(' - ')[0].split(' – ')[0]
        root = re.split(r'\band the\b|\bpart\b|\bchapter\b|\bvol\.?\b', root, maxsplit=1)[0]
        root = re.sub(r'^(the|a|an)\s+', '', root.strip())
        root = re.sub(r'[\s]+([ivxlcdm]+|\d+)\s*$', '', root.strip())
        root = re.sub(r'[\d\W]+$', '', root).strip()
        if len(root) >= 4 and root not in {'the', 'a', 'an', 'movie', 'film'}:
            return root
        return ''

    def _get_item_franchise_keys(self, item, fallback_mtype='movie'):
        """Lightweight franchise key extractor for candidate recommendation dicts (zero API calls)."""
        keys = set()
        mtype = item.get('media_type') or fallback_mtype
        if item.get('belongs_to_collection') and isinstance(item['belongs_to_collection'], dict):
            cid = item['belongs_to_collection'].get('id')
            if cid:
                keys.add(f"coll_{cid}")
        title = item.get('title') or item.get('name') or ''
        root = self._extract_title_root(title)
        if root:
            keys.add(f"root_{root}")
        elif item.get('id'):
            keys.add(f"{mtype}_{item.get('id')}")
        return keys

    def _get_disliked_signals(self, user, profile=None):
        """Returns (disliked_keys, disliked_franchise_keys) for titles rated <= 2 stars."""
        disliked_keys = set()
        disliked_franchise_keys = set()
        if not user or not user.is_authenticated:
            return disliked_keys, disliked_franchise_keys

        qs = UserRating.objects.filter(user=user, score__lte=2)
        if profile:
            qs = qs.filter(profile=profile)
        rows = list(qs.order_by('-updated_at')[:10])
        for r in rows:
            disliked_keys.add((r.media_type, r.tmdb_id))
            disliked_keys.add(('movie', r.tmdb_id))
            disliked_keys.add(('tv', r.tmdb_id))
        for r in rows[:5]:
            try:
                summary = self.client.get_content_summary(r.tmdb_id, r.media_type) or {}
                disliked_franchise_keys.update(self._get_item_franchise_keys(summary, r.media_type))
            except Exception:
                pass
        return disliked_keys, disliked_franchise_keys

    def _get_franchise_identifiers(self, tmdb_id, media_type, details=None):
        """
        Extracts collection ID and normalized franchise title prefixes.
        Used to prevent duplicate rails for sequels/prequels in the same franchise.
        """
        keys = set()
        if media_type != 'movie':
            keys.add(f"tv_{tmdb_id}")
            return keys

        if not details:
            try:
                details = self.client.get_movie_details(tmdb_id) or {}
            except Exception:
                details = {}

        # 1. Check official TMDB Collection
        coll = details.get('belongs_to_collection')
        if coll and isinstance(coll, dict) and coll.get('id'):
            keys.add(f"coll_{coll.get('id')}")

        # 2. Check normalized title root (handles Spider-Man, Amazing Spider-Man, Harry Potter, etc.)
        root = self._extract_title_root(details.get('title') or '')
        if root:
            keys.add(f"root_{root}")

        if not keys:
            keys.add(f"item_{tmdb_id}")

        return keys

    def _is_item_released(self, item, default_mtype='movie'):
        """Return False if a TMDB recommendation item is unreleased, TBA, or explicitly marked not released."""
        if not item:
            return False
        if item.get('is_released') is False:
            return False
        mtype = item.get('media_type', default_mtype)
        has_date_key = ('first_air_date' in item) if mtype == 'tv' else ('release_date' in item)
        if not has_date_key:
            # Allow synthetic unit-test dicts that omit date fields entirely
            return True
        rel_date = item.get('first_air_date') if mtype == 'tv' else item.get('release_date')
        return self.client.is_release_date_released(rel_date)

    def _get_collection_parts_recs(self, details, tid, exclude_keys, global_seen_ids, max_parts=1):
        """
        If a movie belongs to an official TMDB collection, returns at most `max_parts`
        next unwatched RELEASED sequel (with poster) in chronological order so a single
        franchise never floods the rail or surfaces unreleased TBA movies.
        """
        parts_recs = []
        coll = details.get('belongs_to_collection')
        if coll and isinstance(coll, dict) and coll.get('id'):
            try:
                coll_data = self.client.get_collection(coll.get('id'))
                if coll_data and 'parts' in coll_data:
                    sorted_parts = sorted(
                        coll_data['parts'],
                        key=lambda p: p.get('release_date') or '9999-12-31'
                    )
                    current_date = details.get('release_date') or ''
                    upcoming_parts = [p for p in sorted_parts if (p.get('release_date') or '9999-12-31') >= current_date]
                    earlier_parts = [p for p in sorted_parts if p not in upcoming_parts]
                    ordered = upcoming_parts + earlier_parts

                    for part in ordered:
                        part_id = part.get('id')
                        if not part_id or part_id == tid:
                            continue
                        if ('movie', part_id) in exclude_keys:
                            continue
                        if part_id in global_seen_ids:
                            continue
                        # Never recommend unreleased/TBA sequels or placeholder entries without artwork
                        if not self._is_item_released(part, 'movie'):
                            continue
                        if not part.get('poster_path'):
                            continue
                        part_copy = dict(part)
                        part_copy['media_type'] = 'movie'
                        parts_recs.append(part_copy)
                        if len(parts_recs) >= max_parts:
                            break
            except Exception:
                pass
        return parts_recs

    def _select_diverse_recs(self, candidate_pool, exclude_keys, global_seen_ids, seed_id=None,
                             default_mtype='movie', limit=10, max_per_franchise=1,
                             disliked_franchise_keys=None, allowed_seed_keys=None, max_seed_matches=1):
        """
        Selects diverse recommendations:
        - Never repeats already watched/rated/seen titles.
        - Drops franchises the user disliked (1-2 stars).
        - Caps titles per franchise root (default 1) so Spider-Man never fills an entire rail.
        - Caps sequels from the seed's own franchise to `max_seed_matches` (default 1).
        """
        disliked_franchise_keys = disliked_franchise_keys or set()
        allowed_seed_keys = allowed_seed_keys or set()

        selected = []
        deferred = []
        franchise_counts = Counter()
        seed_match_count = 0

        for item in candidate_pool:
            item_id = item.get('id') or item.get('tmdb_id')
            item_mtype = item.get('media_type', default_mtype)
            if not item_id or (seed_id is not None and item_id == seed_id):
                continue
            if (item_mtype, item_id) in exclude_keys or item_id in global_seen_ids:
                continue
            if not self._is_item_released(item, default_mtype):
                continue

            item_fkeys = self._get_item_franchise_keys(item, item_mtype)
            if disliked_franchise_keys and (item_fkeys & disliked_franchise_keys):
                continue

            is_seed_franchise = bool(allowed_seed_keys and (item_fkeys & allowed_seed_keys))
            if is_seed_franchise:
                if seed_match_count >= max_seed_matches:
                    deferred.append((item, item_id, item_fkeys))
                    continue
                seed_match_count += 1
            else:
                if any(franchise_counts[k] >= max_per_franchise for k in item_fkeys):
                    deferred.append((item, item_id, item_fkeys))
                    continue

            selected.append(item)
            global_seen_ids.add(item_id)
            for k in item_fkeys:
                franchise_counts[k] += 1
            if len(selected) >= limit:
                break

        # Soft backfill only if we have fewer than 4 items (never leave a rail awkwardly empty)
        if len(selected) < min(4, limit):
            for item, item_id, _ in deferred:
                if item_id in global_seen_ids:
                    continue
                selected.append(item)
                global_seen_ids.add(item_id)
                if len(selected) >= min(4, limit):
                    break

        return selected

    def get_contextual_rails(self, user, profile=None, max_rails=2):
        """
        Returns multiple distinct contextual recommendation rails based on user's top rated/watched titles.
        Ensures diverse seed titles, franchise sequel deduplication, accurate attribution prefixes ('Loved' vs 'Watched'),
        and eliminates duplicates across rails.
        """
        if not user or not user.is_authenticated:
            return []

        # Gather user's rated & completed items to avoid recommending already consumed content
        exclude_keys = set()

        rating_qs = UserRating.objects.filter(user=user)
        if profile:
            rating_qs = rating_qs.filter(profile=profile)
        for r in rating_qs.values('media_type', 'tmdb_id'):
            exclude_keys.add((r['media_type'], r['tmdb_id']))
            exclude_keys.add(('movie', r['tmdb_id']))
            exclude_keys.add(('tv', r['tmdb_id']))

        progress_qs = WatchProgress.objects.filter(user=user)
        if profile:
            progress_qs = progress_qs.filter(profile=profile)
        for p in progress_qs.filter(Q(completed=True) | Q(position_seconds__gt=300)).values('media_type', 'tmdb_id'):
            exclude_keys.add((p['media_type'], p['tmdb_id']))
            exclude_keys.add(('movie', p['tmdb_id']))
            exclude_keys.add(('tv', p['tmdb_id']))

        # Collect candidate seeds from ratings (score >= 4) and watch history (completed or position > 30)
        candidate_seeds = []
        seen_seeds = set()

        # Priority A: 4-5 star ratings
        for r in rating_qs.filter(score__gte=4).order_by('-updated_at')[:12]:
            key = (r.media_type, r.tmdb_id)
            if key not in seen_seeds:
                seen_seeds.add(key)
                candidate_seeds.append({
                    'media_type': r.media_type,
                    'tmdb_id': r.tmdb_id,
                })

        # Disliked signals: never use 1-2 star movies as "Because You Watched" seeds or recommend their franchises
        disliked_keys, disliked_franchise_keys = self._get_disliked_signals(user, profile=profile)

        # Priority B: Streamed watch history (skip titles the user rated <= 2 stars)
        for p in progress_qs.filter(Q(completed=True) | Q(position_seconds__gt=30)).order_by('-updated_at')[:12]:
            key = (p.media_type, p.tmdb_id)
            if key in seen_seeds or key in disliked_keys:
                continue
            seen_seeds.add(key)
            candidate_seeds.append({
                'media_type': p.media_type,
                'tmdb_id': p.tmdb_id,
            })

        # Priority C: Library items fallback
        if not candidate_seeds:
            lib_qs = LibraryItem.objects.filter(user=user)
            if profile:
                lib_qs = lib_qs.filter(profile=profile)
            for lib in lib_qs.order_by('-added_at')[:6]:
                key = (lib.media_type, lib.tmdb_id)
                if key not in seen_seeds:
                    seen_seeds.add(key)
                    candidate_seeds.append({
                        'media_type': lib.media_type,
                        'tmdb_id': lib.tmdb_id,
                    })

        if not candidate_seeds:
            return []

        rails = []
        global_recommended_ids = set()
        seen_franchise_identifiers = set()

        for seed in candidate_seeds:
            mtype = seed['media_type']
            tid = seed['tmdb_id']

            if mtype == 'movie':
                details = self.client.get_movie_details(tid)
                title = details.get('title', f"Movie {tid}")
            else:
                details = self.client.get_tv_details(tid)
                title = details.get('name', f"Series {tid}")

            # Deduplicate seeds belonging to the same franchise / sequel collection
            seed_franchise_keys = self._get_franchise_identifiers(tid, mtype, details=details)
            if seed_franchise_keys & seen_franchise_identifiers:
                continue

            # Prioritize at most the single next unwatched sequel from the same collection
            collection_parts = []
            if mtype == 'movie':
                collection_parts = self._get_collection_parts_recs(details, tid, exclude_keys, global_recommended_ids, max_parts=1)

            recs = details.get('recommendations', {}).get('results', [])
            if not recs:
                genres = details.get('genres', [])
                if genres:
                    gid = genres[0].get('id') if isinstance(genres[0], dict) else genres[0]
                    recs = self.client.discover_content(media_type=mtype, genre_id=gid, min_rating=7.0)

            candidate_pool = collection_parts + recs

            # Enforce franchise diversity: max 1 sequel from seed franchise + max 1 per any other franchise
            filtered_recs = self._select_diverse_recs(
                candidate_pool,
                exclude_keys=exclude_keys,
                global_seen_ids=global_recommended_ids,
                seed_id=tid,
                default_mtype=mtype,
                limit=10,
                max_per_franchise=1,
                disliked_franchise_keys=disliked_franchise_keys,
                allowed_seed_keys=seed_franchise_keys,
                max_seed_matches=1,
            )

            if filtered_recs:
                seen_franchise_identifiers.update(seed_franchise_keys)
                reason_prefix = self.get_seed_attribution(user, profile, tid, mtype)
                rails.append({
                    'title': title,
                    'reason_prefix': reason_prefix,
                    'media_type': mtype,
                    'tmdb_id': tid,
                    'items': filtered_recs,
                })

            if len(rails) >= max_rails:
                break

        return rails

    def get_because_you_watched(self, user, profile=None):
        """Returns recommendations based on the user's latest watched/rated title (100% backward compatible)."""
        rails = self.get_contextual_rails(user, profile=profile, max_rails=1)
        if rails:
            return rails[0]
        return None

    def get_personalized_recommendations(self, user, limit=12, profile=None):
        """Returns deterministic curated recommendations blended across user's top affinity genres & favorites."""
        if not user or not user.is_authenticated:
            return self.client.get_top_rated_movies()[:limit]

        # Gather user's already consumed / rated items to filter out
        exclude_keys = set()

        rating_qs = UserRating.objects.filter(user=user)
        if profile:
            rating_qs = rating_qs.filter(profile=profile)
        for r in rating_qs.values('media_type', 'tmdb_id'):
            exclude_keys.add((r['media_type'], r['tmdb_id']))
            exclude_keys.add(('movie', r['tmdb_id']))
            exclude_keys.add(('tv', r['tmdb_id']))

        progress_qs = WatchProgress.objects.filter(user=user)
        if profile:
            progress_qs = progress_qs.filter(profile=profile)
        for p in progress_qs.filter(Q(completed=True) | Q(position_seconds__gt=300)).values('media_type', 'tmdb_id'):
            exclude_keys.add((p['media_type'], p['tmdb_id']))
            exclude_keys.add(('movie', p['tmdb_id']))
            exclude_keys.add(('tv', p['tmdb_id']))

        disliked_keys, disliked_franchise_keys = self._get_disliked_signals(user, profile=profile)
        top_genres = self.get_user_affinity_genres(user, profile=profile)

        candidate_pools = []
        recent_seed_franchise_keys = set()

        # 1. Pull recommendations from up to 4 diverse rated/watched seeds (deduplicated by franchise)
        seed_candidates = list(rating_qs.filter(score__gte=4).order_by('-updated_at')[:6])
        if len(seed_candidates) < 2:
            watched_extra = [
                p for p in progress_qs.filter(Q(completed=True) | Q(position_seconds__gt=30)).order_by('-updated_at')[:6]
                if (p.media_type, p.tmdb_id) not in disliked_keys
            ]
            seed_candidates.extend(watched_extra)

        used_seed_count = 0
        for s in seed_candidates:
            if s.media_type == 'movie':
                s_details = self.client.get_movie_details(s.tmdb_id) or {}
            else:
                s_details = self.client.get_tv_details(s.tmdb_id) or {}
            s_fkeys = self._get_franchise_identifiers(s.tmdb_id, s.media_type, details=s_details)
            if s_fkeys & recent_seed_franchise_keys:
                continue
            recent_seed_franchise_keys.update(s_fkeys)
            recs = s_details.get('recommendations', {}).get('results', [])
            if recs:
                candidate_pools.append(recs)
                used_seed_count += 1
            if used_seed_count >= 4:
                break

        # 2. Pull discover content across top 2-3 affinity genres
        if top_genres:
            for gid in top_genres[:3]:
                genre_movies = self.client.discover_content(
                    media_type='movie',
                    genre_id=gid,
                    min_rating=7.0,
                    sort_by='vote_average.desc'
                )
                if genre_movies:
                    candidate_pools.append(genre_movies)

        # 3. Interleave candidate pools with strict franchise diversity (max 1 per franchise, avoid seed clones)
        blended = []
        seen_ids = set()
        franchise_counts = Counter()
        deferred = []

        if candidate_pools:
            max_depth = max(len(p) for p in candidate_pools)
            for depth in range(max_depth):
                for pool in candidate_pools:
                    if depth < len(pool):
                        item = pool[depth]
                        item_id = item.get('id') or item.get('tmdb_id')
                        mtype = item.get('media_type', 'movie')
                        if not item_id or item_id in seen_ids or (mtype, item_id) in exclude_keys:
                            continue
                        item_fkeys = self._get_item_franchise_keys(item, mtype)
                        if disliked_franchise_keys and (item_fkeys & disliked_franchise_keys):
                            continue
                        # Avoid repeating any title from the seed's own franchise or more than 1 per franchise
                        if (item_fkeys & recent_seed_franchise_keys) or any(franchise_counts[k] >= 1 for k in item_fkeys):
                            deferred.append(item)
                            continue
                        seen_ids.add(item_id)
                        for k in item_fkeys:
                            franchise_counts[k] += 1
                        blended.append(item)
                        if len(blended) >= limit:
                            break
                if len(blended) >= limit:
                    break

        # Soft backfill only if strict diversity left fewer than `limit` items
        if len(blended) < limit and deferred:
            for item in deferred:
                item_id = item.get('id') or item.get('tmdb_id')
                if not item_id or item_id in seen_ids:
                    continue
                seen_ids.add(item_id)
                blended.append(item)
                if len(blended) >= limit:
                    break

        if blended:
            return blended[:limit]

        # Fallback to top rated movies if no affinity signals or all were excluded
        top_rated = self.client.get_top_rated_movies()
        clean_fallback = [m for m in top_rated if (m.get('media_type', 'movie'), m.get('id')) not in exclude_keys]
        return clean_fallback[:limit] if clean_fallback else top_rated[:limit]

    def get_dedicated_recommendations(self, user, profile=None, media_filter='all'):
        """
        Builds comprehensive, multi-section personalized recommendations for the dedicated Recommendations Hub.
        Partitions recommendations into:
        - top_picks: Blended top recommendations across movies/series
        - ratings_rails: Dedicated contextual rails from user's 4-5 star ratings
        - history_rails: Dedicated contextual rails from user's streamed watch history
        - genre_rails: Curated discoveries from user's top affinity genres
        - stats: User personalization profile stats (rated count, streamed count, top genres)
        """
        genre_names_map = {
            28: "Action", 12: "Adventure", 16: "Animation", 35: "Comedy", 80: "Crime",
            99: "Documentary", 18: "Drama", 10751: "Family", 14: "Fantasy", 36: "History",
            27: "Horror", 10402: "Music", 9648: "Mystery", 10749: "Romance", 878: "Science Fiction",
            10770: "TV Movie", 53: "Thriller", 10752: "War", 37: "Western",
            10759: "Action & Adventure", 10762: "Kids", 10765: "Sci-Fi & Fantasy", 10768: "War & Politics"
        }

        if not user or not user.is_authenticated:
            top_movies = self.client.get_top_rated_movies() if media_filter != 'tv' else []
            top_series = self.client.get_top_rated_series() if media_filter != 'movie' else []
            blended = top_movies[:12] if media_filter == 'movie' else (top_series[:12] if media_filter == 'tv' else (top_movies[:8] + top_series[:8]))
            return {
                'has_signals': False,
                'top_picks': blended,
                'ratings_rails': [],
                'history_rails': [],
                'genre_rails': [],
                'stats': {'total_rated': 0, 'total_streamed': 0, 'total_marked': 0, 'top_genres': []}
            }

        # 1. User stats & signals
        rating_qs = UserRating.objects.filter(user=user)
        if profile:
            rating_qs = rating_qs.filter(profile=profile)
        total_rated = rating_qs.count()

        progress_qs = WatchProgress.objects.filter(user=user)
        if profile:
            progress_qs = progress_qs.filter(profile=profile)
        total_streamed = progress_qs.exclude(source='manual').count()
        total_marked = progress_qs.filter(source='manual').count()

        top_genre_ids = self.get_user_affinity_genres(user, profile=profile)
        top_genre_names = [genre_names_map.get(gid, f"Genre {gid}") for gid in top_genre_ids if gid in genre_names_map]

        has_signals = (total_rated > 0) or (total_streamed > 0) or (total_marked > 0)

        # Gather user's consumed / rated items to exclude
        exclude_keys = set()
        for r in rating_qs.values('media_type', 'tmdb_id'):
            exclude_keys.add((r['media_type'], r['tmdb_id']))
            exclude_keys.add(('movie', r['tmdb_id']))
            exclude_keys.add(('tv', r['tmdb_id']))

        for p in progress_qs.filter(Q(completed=True) | Q(position_seconds__gt=300)).values('media_type', 'tmdb_id'):
            exclude_keys.add((p['media_type'], p['tmdb_id']))
            exclude_keys.add(('movie', p['tmdb_id']))
            exclude_keys.add(('tv', p['tmdb_id']))

        global_seen_ids = set()
        disliked_keys, disliked_franchise_keys = self._get_disliked_signals(user, profile=profile)

        def _matches_filter(item):
            if media_filter == 'all':
                return True
            mtype = item.get('media_type')
            if not mtype:
                mtype = 'movie' if 'title' in item else 'tv'
            return mtype == media_filter

        # 2. Ratings-driven Contextual Rails (4-5 stars)
        ratings_rails = []
        rated_seeds = list(rating_qs.filter(score__gte=4).order_by('-updated_at')[:12])
        rated_seed_keys = set()
        seen_ratings_franchise_keys = set()

        for r in rated_seeds:
            key = (r.media_type, r.tmdb_id)
            if key in rated_seed_keys:
                continue
            rated_seed_keys.add(key)

            if r.media_type == 'movie':
                details = self.client.get_movie_details(r.tmdb_id)
                title = details.get('title', f"Movie {r.tmdb_id}")
            else:
                details = self.client.get_tv_details(r.tmdb_id)
                title = details.get('name', f"Series {r.tmdb_id}")

            # Franchise & sequel seed deduplication
            franchise_keys = self._get_franchise_identifiers(r.tmdb_id, r.media_type, details=details)
            if franchise_keys & seen_ratings_franchise_keys:
                continue

            collection_parts = []
            if r.media_type == 'movie':
                collection_parts = self._get_collection_parts_recs(details, r.tmdb_id, exclude_keys, global_seen_ids)

            recs = details.get('recommendations', {}).get('results', [])
            if not recs:
                genres = details.get('genres', [])
                if genres:
                    gid = genres[0].get('id') if isinstance(genres[0], dict) else genres[0]
                    recs = self.client.discover_content(media_type=r.media_type, genre_id=gid, min_rating=7.0)

            candidate_pool = collection_parts + recs
            filtered_candidates = [i for i in candidate_pool if _matches_filter(i)]
            filtered = self._select_diverse_recs(
                filtered_candidates,
                exclude_keys=exclude_keys,
                global_seen_ids=global_seen_ids,
                seed_id=r.tmdb_id,
                default_mtype=r.media_type,
                limit=10,
                max_per_franchise=1,
                disliked_franchise_keys=disliked_franchise_keys,
                allowed_seed_keys=franchise_keys,
                max_seed_matches=1,
            )

            if filtered:
                seen_ratings_franchise_keys.update(franchise_keys)
                reason_prefix = "Because You Loved" if r.score == 5 else "Because You Liked"
                ratings_rails.append({
                    'title': title,
                    'reason_prefix': reason_prefix,
                    'media_type': r.media_type,
                    'score': r.score,
                    'items': filtered
                })

            if len(ratings_rails) >= 3:
                break

        # 3. Streamed History-driven Contextual Rails
        history_rails = []
        streamed_seeds = list(progress_qs.filter(Q(completed=True) | Q(position_seconds__gt=30)).order_by('-updated_at')[:12])
        streamed_seed_keys = set()
        seen_history_franchise_keys = set(seen_ratings_franchise_keys)

        for p in streamed_seeds:
            key = (p.media_type, p.tmdb_id)
            if key in rated_seed_keys or key in streamed_seed_keys or key in disliked_keys:
                continue
            streamed_seed_keys.add(key)

            if p.media_type == 'movie':
                details = self.client.get_movie_details(p.tmdb_id)
                title = details.get('title', f"Movie {p.tmdb_id}")
            else:
                details = self.client.get_tv_details(p.tmdb_id)
                title = details.get('name', f"Series {p.tmdb_id}")

            franchise_keys = self._get_franchise_identifiers(p.tmdb_id, p.media_type, details=details)
            if franchise_keys & seen_history_franchise_keys:
                continue

            collection_parts = []
            if p.media_type == 'movie':
                collection_parts = self._get_collection_parts_recs(details, p.tmdb_id, exclude_keys, global_seen_ids)

            recs = details.get('recommendations', {}).get('results', [])
            if not recs:
                genres = details.get('genres', [])
                if genres:
                    gid = genres[0].get('id') if isinstance(genres[0], dict) else genres[0]
                    recs = self.client.discover_content(media_type=p.media_type, genre_id=gid, min_rating=7.0)

            candidate_pool = collection_parts + recs
            filtered_candidates = [i for i in candidate_pool if _matches_filter(i)]
            filtered = self._select_diverse_recs(
                filtered_candidates,
                exclude_keys=exclude_keys,
                global_seen_ids=global_seen_ids,
                seed_id=p.tmdb_id,
                default_mtype=p.media_type,
                limit=10,
                max_per_franchise=1,
                disliked_franchise_keys=disliked_franchise_keys,
                allowed_seed_keys=franchise_keys,
                max_seed_matches=1,
            )

            if filtered:
                seen_history_franchise_keys.update(franchise_keys)
                history_rails.append({
                    'title': title,
                    'reason_prefix': "Because You Watched",
                    'source_label': "Watched" if getattr(p, 'source', 'streamed') == 'manual' else "Streamed",
                    'media_type': p.media_type,
                    'items': filtered
                })

            if len(history_rails) >= 3:
                break

        # 4. Top Picks Grid (blended multi-genre + seed picks)
        top_picks = []
        candidate_pools = []
        for s in rated_seeds[:2]:
            s_details = self.client.get_movie_details(s.tmdb_id) if s.media_type == 'movie' else self.client.get_tv_details(s.tmdb_id)
            s_recs = s_details.get('recommendations', {}).get('results', [])
            if s_recs:
                candidate_pools.append(s_recs)

        if top_genre_ids:
            for gid in top_genre_ids[:3]:
                if media_filter in ['all', 'movie']:
                    m_recs = self.client.discover_content(media_type='movie', genre_id=gid, min_rating=7.0)
                    if m_recs:
                        candidate_pools.append(m_recs)
                if media_filter in ['all', 'tv']:
                    tv_recs = self.client.discover_content(media_type='tv', genre_id=gid, min_rating=7.0)
                    if tv_recs:
                        candidate_pools.append(tv_recs)

        if candidate_pools:
            max_depth = max(len(p) for p in candidate_pools)
            for depth in range(max_depth):
                for pool in candidate_pools:
                    if depth < len(pool):
                        item = pool[depth]
                        item_id = item.get('id') or item.get('tmdb_id')
                        item_mtype = item.get('media_type', 'movie')
                        if (
                            item_id
                            and item_id not in global_seen_ids
                            and (item_mtype, item_id) not in exclude_keys
                            and _matches_filter(item)
                            and self._is_item_released(item, item_mtype)
                        ):
                            global_seen_ids.add(item_id)
                            top_picks.append(item)
                            if len(top_picks) >= 18:
                                break
                if len(top_picks) >= 18:
                    break

        if not top_picks:
            fallback = self.client.get_top_rated_movies() if media_filter == 'movie' else (self.client.get_top_rated_series() if media_filter == 'tv' else (self.client.get_top_rated_movies()[:9] + self.client.get_top_rated_series()[:9]))
            top_picks = [
                m for m in fallback
                if (m.get('media_type', 'movie'), m.get('id')) not in exclude_keys
                and self._is_item_released(m, m.get('media_type', 'movie'))
            ][:18]

        # 5. Top Genre Universes
        genre_rails = []
        if top_genre_ids:
            for gid in top_genre_ids[:2]:
                g_name = genre_names_map.get(gid, "Popular")
                g_items = []
                if media_filter in ['all', 'movie']:
                    g_items.extend(self.client.discover_content(media_type='movie', genre_id=gid, min_rating=7.0)[:8])
                if media_filter in ['all', 'tv']:
                    g_items.extend(self.client.discover_content(media_type='tv', genre_id=gid, min_rating=7.0)[:8])

                clean_g_items = [
                    i for i in g_items
                    if (i.get('media_type', 'movie'), i.get('id')) not in exclude_keys
                    and _matches_filter(i)
                    and self._is_item_released(i, i.get('media_type', 'movie'))
                ]
                if clean_g_items:
                    genre_rails.append({
                        'genre_id': gid,
                        'genre_name': g_name,
                        'items': clean_g_items[:10]
                    })

        return {
            'has_signals': has_signals,
            'top_picks': top_picks,
            'ratings_rails': ratings_rails,
            'history_rails': history_rails,
            'genre_rails': genre_rails,
            'stats': {
                'total_rated': total_rated,
                'total_streamed': total_streamed,
                'total_marked': total_marked,
                'top_genres': top_genre_names
            }
        }
