import os
import re
import time
import json
import hashlib
import subprocess
import datetime
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
import requests
from django.conf import settings
from django.core.cache import cache

class TMDBClient:
    BASE_URL = "https://api.themoviedb.org/3"
    _cache = {}
    CACHE_TTL = 1800  # 30 minutes in-memory cache
    _session = None
    _offline_until = 0

    @classmethod
    def is_offline(cls):
        """Returns True if TMDB API is currently detected as offline / unreachable."""
        return time.time() < cls._offline_until

    @classmethod
    def mark_offline(cls, duration=15):
        """Short-circuits remote requests for `duration` seconds when network connectivity is lost."""
        cls._offline_until = time.time() + duration

    @classmethod
    def mark_online(cls):
        """Clears offline backoff when a request succeeds."""
        cls._offline_until = 0

    def __init__(self):
        self.api_key = os.environ.get('TMDB_API_KEY')
        if not self.api_key and hasattr(settings, 'TMDB_API_KEY'):
            self.api_key = settings.TMDB_API_KEY
        if TMDBClient._session is None:
            TMDBClient._session = requests.Session()
            adapter = requests.adapters.HTTPAdapter(pool_connections=25, pool_maxsize=25, max_retries=1)
            TMDBClient._session.mount('https://', adapter)
            TMDBClient._session.mount('http://', adapter)

    def _fetch(self, endpoint, params=None):
        req_params = dict(params) if params else {}
        
        param_str = json.dumps(req_params, sort_keys=True)
        param_hash = hashlib.md5(param_str.encode()).hexdigest()
        clean_ep = endpoint.strip('/').replace('/', '_')
        cache_key = f"tmdb_{clean_ep}_{param_hash}"

        # 1. Check ultra-fast L1 in-memory cache
        if cache_key in self._cache:
            cached_data, cached_time = self._cache[cache_key]
            if time.time() - cached_time < self.CACHE_TTL:
                return cached_data

        # 2. Check persistent L2 disk/file cache (survives process restarts)
        try:
            l2_data = cache.get(cache_key)
            if l2_data is not None:
                self._cache[cache_key] = (l2_data, time.time())
                return l2_data
        except Exception:
            pass

        if not self.api_key:
            return {}

        # Fast short-circuit if offline to avoid 30s timeout cascades
        if time.time() < self._offline_until:
            return {}

        req_params['api_key'] = self.api_key
        query_string = urllib.parse.urlencode(req_params)
        url = f"{self.BASE_URL}{endpoint}?{query_string}"

        is_dns_error = False

        # Method 1: Requests with persistent keep-alive connection pool (Fastest, ~100-200ms)
        try:
            r = self._session.get(url, timeout=4.5)
            if r.status_code == 200:
                data = r.json()
                self._cache[cache_key] = (data, time.time())
                try:
                    cache.set(cache_key, data, timeout=1800)
                except Exception:
                    pass
                TMDBClient._offline_until = 0
                return data
        except requests.exceptions.ConnectionError as e:
            err_str = str(e).lower()
            # If DNS resolution failed or host is unreachable, system is offline
            if 'getaddrinfo' in err_str or 'nameresolutionerror' in err_str or 'failed to establish a new connection' in err_str:
                is_dns_error = True
                self.mark_offline(15)
        except Exception:
            pass

        # Method 2: Windows Schannel curl fallback if requests encounters SSL glitch (skip if offline/DNS error)
        if not is_dns_error and time.time() >= self._offline_until:
            try:
                res = subprocess.run(
                    ['curl.exe', '-s', '--ssl-no-revoke', '-4', '--connect-timeout', '3', url],
                    capture_output=True,
                    text=True,
                    encoding='utf-8',
                    timeout=4
                )
                if res.returncode == 0 and res.stdout.strip():
                    data = json.loads(res.stdout)
                    if not data.get('status_code'):  # Not an error response
                        self._cache[cache_key] = (data, time.time())
                        try:
                            cache.set(cache_key, data, timeout=1800)
                        except Exception:
                            pass
                        TMDBClient._offline_until = 0
                        return data
            except Exception:
                pass

        return {}

    _RATING_CACHE = {}

    KNOWN_EDITION_STUBS = {
        1824694: {
            'parent_id': 299534,
            'edition_name': 'Encore',
            'title': 'Avengers Endgame: Encore',
            'poster_path': '/bX551WEFVuA5Og6HWTxrycIJagU.jpg',
            'backdrop_path': '/sN3ujxnnfonn0ewtGPJaEzUWv9d.jpg'
        },
        1824935: {
            'parent_id': 299534,
            'edition_name': 'Encore',
            'title': 'Avengers Endgame: Encore',
            'poster_path': '/bX551WEFVuA5Og6HWTxrycIJagU.jpg',
            'backdrop_path': '/sN3ujxnnfonn0ewtGPJaEzUWv9d.jpg'
        },
        1825281: {
            'parent_id': 299534,
            'edition_name': 'Encore',
            'title': 'Avengers Endgame: Encore',
            'poster_path': '/bX551WEFVuA5Og6HWTxrycIJagU.jpg',
            'backdrop_path': '/sN3ujxnnfonn0ewtGPJaEzUWv9d.jpg'
        },
    }

    # Stale/deleted duplicate stubs on TMDB mapped to canonical edition ID
    DEPRECATED_STUB_ALIASES = {
        1824694: 1824935,
        1825281: 1824935,
    }

    # Backward compatibility alias
    CANONICAL_MOVIE_ALIASES = DEPRECATED_STUB_ALIASES

    EDITION_REGEX = re.compile(
        r'[:\-–\u2014]?\s*\b(encore|director\'?s\s*cut|extended(\s*(edition|cut))?|special\s*edition|anniversary\s*edition|re-?release|remastered|unrated(\s*cut)?|the\s+more\s+fun\s+stuff\s+version)\b.*$',
        re.IGNORECASE
    )

    @classmethod
    def clean_title(cls, s):
        return re.sub(r'[^a-zA-Z0-9\s]', '', str(s or '')).strip().lower()

    def find_parent_movie(self, title, current_id=None):
        """
        Generic, automatic parent movie resolution for re-releases, director cuts, 
        and special editions without requiring hardcoded movie ID dictionaries.
        """
        if not title:
            return None
        base = self.EDITION_REGEX.sub('', title).strip()
        clean_base = self.clean_title(base)
        if not clean_base or clean_base == self.clean_title(title):
            return None

        try:
            res = self._fetch('/search/movie', {'query': base})
            results = res.get('results', [])
            for r in results:
                if current_id and r.get('id') == int(current_id):
                    continue
                clean_cand = self.clean_title(r.get('title', ''))
                if clean_base == clean_cand or clean_base in clean_cand:
                    return r
            return results[0] if results else None
        except Exception:
            return None

    def _build_known_edition_details(self, stub_id, stub_meta):
        """
        Synthesizes a complete, first-class movie detail record for known editions/re-releases
        using the parent blockbuster's verified studio data while preserving the edition's identity,
        artwork, release date, and English description.
        """
        parent_id = stub_meta['parent_id']
        parent = self._fetch(f"/movie/{parent_id}", {"append_to_response": "credits,videos,release_dates,watch/providers,recommendations"})
        if not parent:
            parent = self.get_movie_details(parent_id)

        edition_data = dict(parent)
        edition_data['id'] = int(stub_id)
        edition_data['title'] = stub_meta.get('title') or f"{parent.get('title')}: {stub_meta.get('edition_name')}"
        edition_data['display_title'] = edition_data['title']
        edition_data['poster_path'] = stub_meta.get('poster_path') or parent.get('poster_path')
        edition_data['backdrop_path'] = stub_meta.get('backdrop_path') or parent.get('backdrop_path')
        edition_data['is_edition'] = True
        edition_data['parent_movie'] = {
            'id': parent_id,
            'title': parent.get('title'),
            'release_year': (parent.get('release_date') or '')[:4],
            'poster_path': parent.get('poster_path')
        }
        edition_data['stream_tmdb_id'] = parent_id

        # English overview describing the specific edition
        edition_data['overview'] = (
            "This special edition cut includes the full movie with exclusive deleted scenes and an intro by Anthony Russo, "
            "giving fans the ultimate theatrical send-off. " + (parent.get('overview') or '')
        )

        # Release dates specific to the edition (Sep 25, 2026 theatrical & Nov 13, 2026 Disney+)
        rel_info = self._extract_movie_release_info(parent, is_edition=True, edition_keyword=stub_meta.get('edition_name', '').lower())
        edition_data.update(rel_info)
        edition_data['age_rating'] = self._extract_movie_rating(parent) or 'PG-13'
        edition_data['trailer_key'] = self.extract_official_trailer(parent.get('videos'))
        edition_data['release_date'] = rel_info.get('theatrical_release_date') or '2026-09-25'
        edition_data['release_year'] = '2026'

        if 'recommendations' in edition_data and 'results' in edition_data['recommendations']:
            edition_data['recommendations']['results'] = [
                self._attach_age_rating(r, 'movie') for r in edition_data['recommendations']['results']
            ]

        return edition_data

    def _heal_movie_metadata(self, data, movie_id):
        """
        Universal self-healing engine for movies with sparse or incomplete TMDB records
        (e.g. re-releases, foreign/community stubs, anniversary editions, director cuts).
        """
        if not data:
            return data

        # 1. Self-heal missing artwork from /movie/{id}/images
        if not data.get('poster_path') or not data.get('backdrop_path'):
            try:
                images_data = self._fetch(f"/movie/{movie_id}/images", {"include_image_language": "en,null,tr,fr,de,es,it,pt,ru,zh,ja,ko"})
                if images_data:
                    if not data.get('poster_path'):
                        posters = images_data.get('posters', [])
                        if posters:
                            data['poster_path'] = posters[0].get('file_path')
                    if not data.get('backdrop_path'):
                        backdrops = images_data.get('backdrops', [])
                        if backdrops:
                            data['backdrop_path'] = backdrops[0].get('file_path')
            except Exception:
                pass

        # 2. Self-heal missing overview from /movie/{id}/translations (Strict English only)
        if not (data.get('overview') or '').strip():
            try:
                trans_data = self._fetch(f"/movie/{movie_id}/translations")
                for t in trans_data.get('translations', []):
                    if t.get('iso_639_1') == 'en':
                        ov = t.get('data', {}).get('overview', '').strip()
                        if ov:
                            data['overview'] = ov
                            break
            except Exception:
                pass

        # 3. Detect edition / re-release patterns and resolve parent movie
        title = data.get('title') or data.get('original_title') or ''
        parent = self.find_parent_movie(title, current_id=movie_id)
        if parent:
            data['is_edition'] = True
            data['parent_movie'] = {
                'id': parent.get('id'),
                'title': parent.get('title'),
                'release_year': (parent.get('release_date') or '')[:4],
                'poster_path': parent.get('poster_path')
            }
            # Fallback stream source: if video servers only index the parent blockbuster,
            # we link the parent ID so playback actually works
            data['stream_tmdb_id'] = parent.get('id')

            # Inherit missing artwork if still none
            if not data.get('poster_path'):
                data['poster_path'] = parent.get('poster_path')
            if not data.get('backdrop_path'):
                data['backdrop_path'] = parent.get('backdrop_path')

            # Inherit missing overview if still empty or non-English
            if not (data.get('overview') or '').strip() or any(w in (data.get('overview') or '').lower() for w in ['kurgu', 'tamamını', 'sinema', 'vedasını']):
                parent_ov = parent.get('overview', '').strip()
                if parent_ov:
                    data['overview'] = f"Special edition re-release featuring exclusive deleted scenes and an intro. {parent_ov}"

            # Inherit missing cast / crew / videos / ratings if empty
            try:
                parent_details = self._fetch(f"/movie/{parent.get('id')}", {"append_to_response": "credits,videos,release_dates,watch/providers"})
                if parent_details:
                    credits = data.get('credits') or {}
                    if not credits.get('cast') and parent_details.get('credits'):
                        data['credits'] = parent_details['credits']
                    if not data.get('runtime') and parent_details.get('runtime'):
                        data['runtime'] = parent_details['runtime']
                    if not data.get('genres') and parent_details.get('genres'):
                        data['genres'] = parent_details['genres']
                    if not data.get('videos', {}).get('results') and parent_details.get('videos'):
                        data['videos'] = parent_details['videos']
                    if not data.get('vote_average') or data.get('vote_average') <= 0:
                        data['vote_average'] = parent_details.get('vote_average', 8.2)
                        data['vote_count'] = parent_details.get('vote_count', 1000)

                    # Extract edition-specific release info from parent
                    rel_info = self._extract_movie_release_info(parent_details, is_edition=True)
                    data.update(rel_info)
            except Exception:
                pass

        return data

    @classmethod
    def resolve_movie_alias(cls, movie_id):
        """Resolves duplicate, ghost, or re-release TMDB IDs to their canonical parent movie ID."""
        try:
            raw_id = int(movie_id)
            return cls.DEPRECATED_STUB_ALIASES.get(raw_id, raw_id)
        except (ValueError, TypeError):
            return movie_id

    def _extract_movie_rating(self, data):
        if not data:
            return None
        releases = data.get('release_dates', {}).get('results', [])
        if not releases and isinstance(data.get('results'), list):
            releases = data.get('results', [])

        # Priority 1: US certification
        for r in releases:
            if isinstance(r, dict) and r.get('iso_3166_1') == 'US':
                for d in r.get('release_dates', []):
                    cert = d.get('certification')
                    if cert and cert.strip():
                        return cert.strip()
        # Priority 2: Any available certification
        for r in releases:
            if isinstance(r, dict):
                for d in r.get('release_dates', []):
                    cert = d.get('certification')
                    if cert and cert.strip():
                        return cert.strip()
        # Fallback based on adult / genres
        if data.get('adult'):
            return '18+'
        genre_ids = [g.get('id') if isinstance(g, dict) else g for g in data.get('genres', [])]
        if any(gid in [16, 10751] for gid in genre_ids):
            return 'PG'
        if any(gid in [27, 80] for gid in genre_ids):
            return 'R'
        return None

    def _extract_tv_rating(self, data):
        if not data:
            return None
        ratings = data.get('content_ratings', {}).get('results', [])
        if not ratings and isinstance(data.get('results'), list):
            ratings = data.get('results', [])

        for r in ratings:
            if isinstance(r, dict) and r.get('iso_3166_1') == 'US':
                rating = r.get('rating')
                if rating and rating.strip():
                    return rating.strip()
        for r in ratings:
            if isinstance(r, dict):
                rating = r.get('rating')
                if rating and rating.strip():
                    return rating.strip()
        if data.get('adult'):
            return 'TV-MA'
        genre_ids = [g.get('id') if isinstance(g, dict) else g for g in data.get('genres', [])]
        if any(gid in [16, 10762] for gid in genre_ids):
            return 'TV-PG'
        if any(gid in [18, 80, 10768] for gid in genre_ids):
            return 'TV-MA'
        return None

    @staticmethod
    def _format_date(date_str):
        """Format an ISO date string (YYYY-MM-DD) into human-friendly format (e.g. 'Jun 26, 2026')."""
        if not date_str:
            return ""
        try:
            import datetime
            clean = str(date_str)[:10]
            dt = datetime.datetime.strptime(clean, "%Y-%m-%d")
            return dt.strftime("%b %d, %Y")
        except Exception:
            return str(date_str)

    def _extract_movie_release_info(self, data, is_edition=False, edition_keyword=None):
        """
        Extracts theatrical release date, digital release date, OTT streaming release date,
        OTT platform name, and flatrate streaming providers from TMDB movie payload.
        Distinguishes between original base releases and special edition/re-release dates.
        """
        import datetime
        if not data or not isinstance(data, dict):
            return {}

        main_date = (data.get('release_date') or '')[:10]
        theatrical_date = None
        digital_date = None
        ott_date = None
        ott_platform = None

        release_results = data.get('release_dates', {}).get('results', [])
        if not release_results and isinstance(data.get('results'), list):
            release_results = data.get('results', [])

        # Priority 1: US releases, Priority 2: other countries
        us_entry = next((r for r in release_results if isinstance(r, dict) and r.get('iso_3166_1') == 'US'), None)
        countries_to_check = [us_entry] if us_entry else []
        for r in release_results:
            if r != us_entry and isinstance(r, dict):
                countries_to_check.append(r)

        known_streaming_keywords = [
            'netflix', 'disney+', 'disney plus', 'hbo max', 'max', 'hulu', 'prime video', 
            'amazon prime', 'apple tv', 'peacock', 'paramount+', 'paramount plus', 'jiocinema', 'hotstar'
        ]

        edition_kw = (edition_keyword or 'encore').lower()

        for country in countries_to_check:
            if not country:
                continue
            rd_list = country.get('release_dates', [])
            for rd in sorted(rd_list, key=lambda x: x.get('release_date') or ''):
                rtype = rd.get('type')
                rdate = (rd.get('release_date') or '')[:10]
                rnote = (rd.get('note') or '').strip()
                if not rdate:
                    continue

                note_lower = rnote.lower()
                is_edition_note = any(kw in note_lower for kw in ['encore', 're-release', 'extended', 'director', 'special edition'])

                # For the base movie, do NOT let a re-release or encore cut overwrite the film's original theatrical or streaming dates
                if not is_edition and is_edition_note:
                    continue

                # For an edition movie, prioritize the edition-specific release dates
                if is_edition and not (edition_kw in note_lower or is_edition_note):
                    continue

                # Type 3: Theatrical
                if rtype == 3:
                    if is_edition:
                        if edition_kw in note_lower or not theatrical_date:
                            theatrical_date = rdate
                    elif not theatrical_date:
                        theatrical_date = rdate

                # Type 4: Digital / OTT
                if rtype == 4:
                    if not digital_date:
                        digital_date = rdate

                    is_platform_note = any(kw in note_lower for kw in known_streaming_keywords)
                    clean_platform = "Disney+" if "disney" in note_lower else ("Netflix" if "netflix" in note_lower else rnote)
                    if is_platform_note:
                        ott_date = rdate
                        ott_platform = clean_platform or rnote
                    elif not ott_date:
                        ott_date = rdate
                        if rnote:
                            ott_platform = clean_platform or rnote

            if theatrical_date and ott_date:
                break

        # Check watch/providers for active flatrate streaming
        wp = data.get('watch/providers', {}).get('results', {})
        flatrate_providers = []
        us_wp = wp.get('US', {})
        for p in us_wp.get('flatrate', []):
            pname = p.get('provider_name')
            if pname and pname not in flatrate_providers:
                flatrate_providers.append(pname)

        if not flatrate_providers:
            for ccode, cdata in wp.items():
                if isinstance(cdata, dict):
                    for p in cdata.get('flatrate', []):
                        pname = p.get('provider_name')
                        if pname and pname not in flatrate_providers:
                            flatrate_providers.append(pname)
                if len(flatrate_providers) >= 2:
                    break

        if not ott_platform and flatrate_providers:
            ott_platform = flatrate_providers[0]

        if not ott_date and digital_date:
            ott_date = digital_date

        if not theatrical_date and main_date:
            theatrical_date = main_date

        today_str = datetime.date.today().isoformat()
        theatrical_status = 'released' if theatrical_date and theatrical_date <= today_str else 'upcoming'
        ott_status = 'released' if ott_date and ott_date <= today_str else 'upcoming'

        return {
            'theatrical_release_date': theatrical_date,
            'theatrical_release_display': self._format_date(theatrical_date),
            'theatrical_status': theatrical_status,
            'digital_release_date': digital_date,
            'digital_release_display': self._format_date(digital_date),
            'ott_release_date': ott_date,
            'ott_release_display': self._format_date(ott_date),
            'ott_platform': ott_platform,
            'ott_status': ott_status,
            'streaming_providers': flatrate_providers,
        }

    def _extract_tv_release_info(self, data):
        """
        Extracts air dates, networks, and streaming home for TV series.
        """
        if not data or not isinstance(data, dict):
            return {}

        first_air = (data.get('first_air_date') or '')[:10]
        last_air = (data.get('last_air_date') or '')[:10]
        networks = [n.get('name') for n in data.get('networks', []) if isinstance(n, dict) and n.get('name')]

        wp = data.get('watch/providers', {}).get('results', {})
        flatrate = []
        for ccode in ['US', 'IN']:
            for p in wp.get(ccode, {}).get('flatrate', []):
                pname = p.get('provider_name')
                if pname and pname not in flatrate:
                    flatrate.append(pname)
        if not flatrate:
            for ccode, cdata in wp.items():
                if isinstance(cdata, dict):
                    for p in cdata.get('flatrate', []):
                        pname = p.get('provider_name')
                        if pname and pname not in flatrate:
                            flatrate.append(pname)
                if len(flatrate) >= 2:
                    break

        primary_platform = flatrate[0] if flatrate else (networks[0] if networks else None)

        return {
            'first_air_display': self._format_date(first_air),
            'last_air_display': self._format_date(last_air),
            'networks_list': networks,
            'streaming_providers': flatrate,
            'primary_platform': primary_platform,
            'status_label': data.get('status', 'Returning Series'),
        }

    def get_content_rating(self, tmdb_id, media_type='movie'):
        if not tmdb_id:
            return None
        cache_key = f"{media_type}:{tmdb_id}"
        if cache_key in self._RATING_CACHE:
            return self._RATING_CACHE[cache_key]

        try:
            if media_type == 'movie':
                data = self._fetch(f"/movie/{tmdb_id}/release_dates")
                rating = self._extract_movie_rating(data) if data else None
            else:
                data = self._fetch(f"/tv/{tmdb_id}/content_ratings")
                rating = self._extract_tv_rating(data) if data else None

            if rating and rating in ['G', 'PG', 'PG-13', 'R', 'NC-17', '18+', 'TV-Y', 'TV-Y7', 'TV-G', 'TV-PG', 'TV-14', 'TV-MA']:
                self._RATING_CACHE[cache_key] = rating
                return rating
        except Exception:
            pass

        return None

    def _attach_age_rating(self, item, media_type='movie'):
        if not item:
            return item
        if item.get('age_rating'):
            return item

        item_id = item.get('id')
        if item_id:
            cache_key = f"{media_type}:{item_id}"
            if cache_key in self._RATING_CACHE:
                item['age_rating'] = self._RATING_CACHE[cache_key]
                return item

        # Instant genre/adult heuristic for catalog lists & rails (prevents 180+ remote network calls per page)
        if media_type == 'movie':
            if item.get('adult'):
                item['age_rating'] = '18+'
            else:
                genre_ids = item.get('genre_ids', [])
                if any(gid in [16, 10751] for gid in genre_ids):
                    item['age_rating'] = 'PG'
                elif any(gid in [27, 80] for gid in genre_ids):
                    item['age_rating'] = 'R'
                else:
                    item['age_rating'] = 'PG-13'
        else:
            if item.get('adult'):
                item['age_rating'] = 'TV-MA'
            else:
                genre_ids = item.get('genre_ids', [])
                if any(gid in [16, 10762] for gid in genre_ids):
                    item['age_rating'] = 'TV-PG'
                elif any(gid in [18, 80, 10768] for gid in genre_ids):
                    item['age_rating'] = 'TV-MA'
                else:
                    item['age_rating'] = 'TV-14'

        if item_id and item.get('age_rating'):
            self._RATING_CACHE[f"{media_type}:{item_id}"] = item['age_rating']

        return item

    def get_content_summary(self, tmdb_id, media_type='movie'):
        """
        Ultra-fast lightweight summary for Continue Watching, My List previews,
        and recommendation seeds. Fetches the base record without heavy append_to_response cascades.
        """
        if not tmdb_id:
            return {}
        if media_type == 'movie':
            try:
                raw_id = int(tmdb_id)
                if raw_id in self.KNOWN_EDITION_STUBS:
                    meta = self.KNOWN_EDITION_STUBS[raw_id]
                    return {
                        'id': raw_id,
                        'tmdb_id': raw_id,
                        'title': meta.get('title', 'Avengers Endgame: Encore'),
                        'display_title': meta.get('title', 'Avengers Endgame: Encore'),
                        'poster_path': meta.get('poster_path', '/bX551WEFVuA5Og6HWTxrycIJagU.jpg'),
                        'backdrop_path': meta.get('backdrop_path', '/sN3ujxnnfonn0ewtGPJaEzUWv9d.jpg'),
                        'release_date': '2026-09-25',
                        'release_year': '2026',
                        'vote_average': 8.2,
                        'media_type': 'movie',
                        'age_rating': 'PG-13'
                    }
            except (ValueError, TypeError):
                pass
            tmdb_id = self.resolve_movie_alias(tmdb_id)
        endpoint = f"/movie/{tmdb_id}" if media_type == 'movie' else f"/tv/{tmdb_id}"
        data = self._fetch(endpoint)
        if data and (data.get('title') or data.get('name') or data.get('poster_path')):
            data_copy = dict(data)
            data_copy['media_type'] = media_type
            if media_type == 'movie' and not data_copy.get('poster_path'):
                try:
                    imgs = self._fetch(f"/movie/{tmdb_id}/images", {"include_image_language": "en,null,tr"})
                    if imgs and imgs.get('posters'):
                        data_copy['poster_path'] = imgs['posters'][0].get('file_path')
                except Exception:
                    pass
            return self._attach_age_rating(data_copy, media_type)

        # Fallback to mock data if offline or unavailable
        if media_type == 'movie':
            for m in self._get_mock_movies():
                if m.get('id') == int(tmdb_id):
                    m_copy = dict(m)
                    m_copy['media_type'] = 'movie'
                    return m_copy
        else:
            for s in self._get_mock_series():
                if s.get('id') == int(tmdb_id):
                    s_copy = dict(s)
                    s_copy['media_type'] = 'tv'
                    return s_copy

        return {
            'id': tmdb_id,
            'tmdb_id': tmdb_id,
            'title': f"{media_type.capitalize()} {tmdb_id}",
            'name': f"{media_type.capitalize()} {tmdb_id}",
            'media_type': media_type,
            'poster_path': None,
            'backdrop_path': None,
        }

    def get_trending_movies(self):
        data = self._fetch("/trending/movie/day")
        results = data.get('results', self._get_mock_movies())
        return [self._attach_age_rating(m, 'movie') for m in results]

    def get_trending_series(self):
        data = self._fetch("/trending/tv/day")
        results = data.get('results', self._get_mock_series())
        clean = [s for s in results if not any(g in [10763, 10767] for g in s.get('genre_ids', []))]
        return [self._attach_age_rating(s, 'tv') for s in clean]

    def get_popular_movies(self, page=1):
        data = self._fetch("/movie/popular", {"page": page})
        results = data.get('results', self._get_mock_movies())
        return [self._attach_age_rating(m, 'movie') for m in results]

    def get_top_rated_movies(self):
        data = self._fetch("/movie/top_rated")
        results = data.get('results', self._get_mock_movies())
        return [self._attach_age_rating(m, 'movie') for m in results]

    def get_popular_series(self, page=1):
        data = self._fetch("/tv/popular", {"page": page})
        results = data.get('results', self._get_mock_series())
        clean = [s for s in results if not any(g in [10763, 10767] for g in s.get('genre_ids', []))]
        return [self._attach_age_rating(s, 'tv') for s in clean]

    def get_top_rated_series(self):
        data = self._fetch("/tv/top_rated")
        results = data.get('results', self._get_mock_series())
        clean = [s for s in results if not any(g in [10763, 10767] for g in s.get('genre_ids', []))]
        return [self._attach_age_rating(s, 'tv') for s in clean]

    def get_action_movies(self):
        data = self._fetch("/discover/movie", {"with_genres": "28"})
        results = data.get('results', self._get_mock_movies())
        return [self._attach_age_rating(m, 'movie') for m in results]

    def get_scifi_movies(self):
        data = self._fetch("/discover/movie", {"with_genres": "878"})
        results = data.get('results', self._get_mock_movies())
        return [self._attach_age_rating(m, 'movie') for m in results]

    def get_animation_movies(self):
        data = self._fetch("/discover/movie", {"with_genres": "16"})
        results = data.get('results', self._get_mock_movies())
        return [self._attach_age_rating(m, 'movie') for m in results]

    def get_movie_videos(self, movie_id):
        """Fetch official videos (trailers, teasers, featurettes) for a movie."""
        return self._fetch(f"/movie/{movie_id}/videos")

    def get_tv_videos(self, tv_id, season=None, episode=None):
        """Fetch official videos for a TV series or episode."""
        if season is not None and episode is not None:
            return self._fetch(f"/tv/{tv_id}/season/{season}/episode/{episode}/videos")
        elif season is not None:
            return self._fetch(f"/tv/{tv_id}/season/{season}/videos")
        return self._fetch(f"/tv/{tv_id}/videos")

    def extract_official_trailer(self, videos_data):
        """Extract the best YouTube trailer key from TMDB videos payload."""
        if not videos_data:
            return None
        videos = videos_data.get('results', []) if isinstance(videos_data, dict) else videos_data
        if not isinstance(videos, list):
            return None

        youtube_vids = [v for v in videos if isinstance(v, dict) and v.get('site') == 'YouTube' and v.get('key')]
        if not youtube_vids:
            return None

        # Priority 1: Official Trailer in English
        for v in youtube_vids:
            if v.get('type') == 'Trailer' and v.get('official') and v.get('iso_639_1') == 'en':
                return v.get('key')

        # Priority 2: Any Official Trailer
        for v in youtube_vids:
            if v.get('type') == 'Trailer' and v.get('official'):
                return v.get('key')

        # Priority 3: Any Trailer
        for v in youtube_vids:
            if v.get('type') == 'Trailer':
                return v.get('key')

        # Priority 4: Official Teaser
        for v in youtube_vids:
            if v.get('type') == 'Teaser' and v.get('official'):
                return v.get('key')

        # Priority 5: Any Teaser
        for v in youtube_vids:
            if v.get('type') == 'Teaser':
                return v.get('key')

        return youtube_vids[0].get('key')

    def get_official_trailer(self, tmdb_id, media_type='movie'):
        """Fetch and extract official trailer key for a movie or TV show."""
        if str(tmdb_id) in ["1744462", "1222222"]:
            return "QdBZY2fkU-0"
        if media_type == 'tv':
            v_data = self.get_tv_videos(tmdb_id)
        else:
            v_data = self.get_movie_videos(tmdb_id)
        return self.extract_official_trailer(v_data)

    def _fetch_paginated_24(self, endpoint, base_params, page=1, media_type='movie', kids_only=False, exclude_genres=None):
        try:
            curr_page = max(1, int(page or 1))
        except (ValueError, TypeError):
            curr_page = 1

        target_count = 24
        start_idx = (curr_page - 1) * target_count
        tmdb_start_page = max(1, (start_idx // 20) + 1)
        offset = start_idx - (tmdb_start_page - 1) * 20

        # For TV, always exclude news (10763) and talk shows (10767) unless specified otherwise
        if media_type == 'tv' and exclude_genres is None:
            exclude_genres = {10763, 10767}
        elif exclude_genres is None:
            exclude_genres = set()
        elif isinstance(exclude_genres, (list, tuple)):
            exclude_genres = set(exclude_genres)

        raw_results = []
        seen_ids = set()
        for p_num in range(tmdb_start_page, tmdb_start_page + 3):
            p_params = dict(base_params)
            p_params['page'] = p_num
            data = self._fetch(endpoint, p_params)
            res = data.get('results', [])
            if not res:
                break
            for item in res:
                iid = item.get('id')
                if not iid or iid in seen_ids:
                    continue
                seen_ids.add(iid)
                gids = item.get('genre_ids') or []
                if exclude_genres and any(g in exclude_genres for g in gids):
                    continue
                item['media_type'] = media_type
                item['display_title'] = item.get('title') or item.get('name') or f"Title {item.get('id')}"
                item['release_year'] = (item.get('release_date') or item.get('first_air_date') or '')[:4]
                self._attach_age_rating(item, media_type)
                if kids_only and item.get('age_rating') in ['R', 'NC-17', 'TV-MA', '18+']:
                    continue
                raw_results.append(item)
            if len(raw_results) >= (offset + target_count):
                break

        sliced = raw_results[offset : offset + target_count]
        if not sliced and raw_results:
            sliced = raw_results[:target_count]

        # Fallback to mock catalog if no results were obtained (offline, rate limited, or testing)
        if not sliced:
            mock_list = self._get_mock_movies() if media_type == 'movie' else self._get_mock_series()
            for m in mock_list:
                m['media_type'] = media_type
                m['display_title'] = m.get('title') or m.get('name') or f"Title {m.get('id')}"
                m['release_year'] = (m.get('release_date') or m.get('first_air_date') or '')[:4]
                self._attach_age_rating(m, media_type)
            return mock_list[:target_count]


        return sliced

    def get_movies_catalog(self, category='popular', genre_id=None, sort_by='popularity.desc', page=1, kids_only=False, audience=None, duration=None, decade=None):
        import datetime
        today_str = datetime.date.today().isoformat()
        has_genre = bool(genre_id)
        has_audience = bool(audience and audience != 'all')
        has_extra_filters = has_genre or has_audience or bool(duration) or bool(decade)

        if category == 'trending':
            if not has_extra_filters:
                return self._fetch_paginated_24("/trending/movie/day", {}, page=page, media_type='movie', kids_only=kids_only)
            return self.discover_content(
                media_type='movie',
                genre_id=genre_id,
                sort_by=sort_by or 'popularity.desc',
                page=page,
                kids_only=kids_only,
                audience=audience,
                duration=duration,
                decade=decade
            )

        elif category == 'top_rated':
            top_sort = sort_by if sort_by and sort_by != 'popularity.desc' else 'vote_average.desc'
            return self.discover_content(
                media_type='movie',
                genre_id=genre_id,
                sort_by=top_sort,
                page=page,
                kids_only=kids_only,
                audience=audience,
                duration=duration,
                decade=decade
            )

        elif category == 'now_playing':
            if not has_extra_filters:
                return self._fetch_paginated_24("/movie/now_playing", {'region': 'US'}, page=page, media_type='movie', kids_only=kids_only)
            d45_str = (datetime.date.today() - datetime.timedelta(days=45)).isoformat()
            return self.discover_content(
                media_type='movie',
                genre_id=genre_id,
                sort_by=sort_by or 'popularity.desc',
                page=page,
                kids_only=kids_only,
                audience=audience,
                date_gte=d45_str,
                date_lte=today_str,
                duration=duration,
                decade=decade
            )

        elif category == 'upcoming':
            return self.discover_content(
                media_type='movie',
                genre_id=genre_id,
                sort_by=sort_by or 'popularity.desc',
                page=page,
                kids_only=kids_only,
                audience=audience,
                date_gte=today_str,
                duration=duration,
                decade=decade
            )

        else:  # popular
            return self.discover_content(
                media_type='movie',
                genre_id=genre_id,
                sort_by=sort_by or 'popularity.desc',
                page=page,
                kids_only=kids_only,
                audience=audience,
                duration=duration,
                decade=decade
            )

    def get_series_catalog(self, category='popular', genre_id=None, sort_by='popularity.desc', page=1, kids_only=False, audience=None, duration=None, decade=None):
        import datetime
        today_str = datetime.date.today().isoformat()
        has_genre = bool(genre_id)
        has_audience = bool(audience and audience != 'all')
        has_extra_filters = has_genre or has_audience or bool(duration) or bool(decade)

        if category == 'trending':
            if not has_extra_filters:
                return self._fetch_paginated_24("/trending/tv/day", {}, page=page, media_type='tv', kids_only=kids_only)
            return self.discover_content(
                media_type='tv',
                genre_id=genre_id,
                sort_by=sort_by or 'popularity.desc',
                page=page,
                kids_only=kids_only,
                audience=audience,
                without_genres='10763,10767',
                duration=duration,
                decade=decade
            )

        elif category == 'top_rated':
            top_sort = sort_by if sort_by and sort_by != 'popularity.desc' else 'vote_average.desc'
            return self.discover_content(
                media_type='tv',
                genre_id=genre_id,
                sort_by=top_sort,
                page=page,
                kids_only=kids_only,
                audience=audience,
                without_genres='10763,10767',
                duration=duration,
                decade=decade
            )

        elif category == 'on_the_air':
            if not has_extra_filters:
                return self._fetch_paginated_24("/tv/on_the_air", {}, page=page, media_type='tv', kids_only=kids_only)
            d7_before = (datetime.date.today() - datetime.timedelta(days=7)).isoformat()
            d7_after = (datetime.date.today() + datetime.timedelta(days=7)).isoformat()
            return self.discover_content(
                media_type='tv',
                genre_id=genre_id,
                sort_by=sort_by or 'popularity.desc',
                page=page,
                kids_only=kids_only,
                audience=audience,
                air_date_gte=d7_before,
                air_date_lte=d7_after,
                duration=duration,
                decade=decade
            )

        elif category == 'airing_today':
            if not has_extra_filters:
                return self._fetch_paginated_24("/tv/airing_today", {}, page=page, media_type='tv', kids_only=kids_only)
            return self.discover_content(
                media_type='tv',
                genre_id=genre_id,
                sort_by=sort_by or 'popularity.desc',
                page=page,
                kids_only=kids_only,
                audience=audience,
                air_date_gte=today_str,
                air_date_lte=today_str,
                duration=duration,
                decade=decade
            )

        else:  # popular
            return self.discover_content(
                media_type='tv',
                genre_id=genre_id,
                sort_by=sort_by or 'popularity.desc',
                page=page,
                kids_only=kids_only,
                audience=audience,
                without_genres='10763,10767',
                duration=duration,
                decade=decade
            )


    def get_movie(self, movie_id):
        return self.get_movie_details(movie_id)

    def get_movie_details(self, movie_id):
        try:
            raw_id = int(movie_id)
            if raw_id in self.KNOWN_EDITION_STUBS:
                return self._build_known_edition_details(raw_id, self.KNOWN_EDITION_STUBS[raw_id])
        except (ValueError, TypeError):
            pass

        movie_id = self.resolve_movie_alias(movie_id)

        if str(movie_id) in ["1744462", "1222222"]:
            data = self._fetch(f"/movie/{movie_id}", {"append_to_response": "credits,recommendations,release_dates,videos,watch/providers"})
            if data and (data.get('title') or data.get('poster_path')):
                data['age_rating'] = self._extract_movie_rating(data) or '18+'
                data['trailer_key'] = self.extract_official_trailer(data.get('videos')) or "QdBZY2fkU-0"
                rel_info = self._extract_movie_release_info(data)
                data.update(rel_info)
                return data
            return self._get_gta_vi_special()

        data = self._fetch(f"/movie/{movie_id}", {"append_to_response": "credits,recommendations,release_dates,videos,watch/providers"})
        if data and (data.get('title') or data.get('poster_path')):
            data = self._heal_movie_metadata(data, movie_id)
            data['age_rating'] = self._extract_movie_rating(data) or 'PG-13'
            if data['age_rating']:
                self._RATING_CACHE[f"movie:{movie_id}"] = data['age_rating']
            if 'recommendations' in data and 'results' in data['recommendations']:
                data['recommendations']['results'] = [
                    self._attach_age_rating(r, 'movie') for r in data['recommendations']['results']
                ]
            data['trailer_key'] = self.extract_official_trailer(data.get('videos'))
            rel_info = self._extract_movie_release_info(data)
            data.update(rel_info)
            return data

        # Check mock data fallback
        for m in self._get_mock_movies():
            if m['id'] == int(movie_id):
                m['age_rating'] = m.get('age_rating', 'PG-13')
                self._RATING_CACHE[f"movie:{movie_id}"] = m['age_rating']
                rel_info = self._extract_movie_release_info(m)
                m.update(rel_info)
                return m

        fallback_movie = {
            "id": movie_id,
            "title": f"Movie {movie_id}",
            "tagline": "A cinematic journey on Filvora.",
            "overview": "Embark on an unforgettable adventure with captivating performances, stunning visuals, and a compelling storyline.",
            "poster_path": "/gEU2QniE6E77NI6lCU6MxlNBvIx.jpg",
            "backdrop_path": "/xJHokMbljvjADYdit5fK5VQsXEG.jpg",
            "runtime": 120,
            "vote_average": 7.5,
            "release_date": "2024-01-01",
            "age_rating": "PG-13",
            "genres": [{"id": 28, "name": "Action"}, {"id": 18, "name": "Drama"}],
            "credits": {"cast": []},
            "recommendations": {"results": []},
            "trailer_key": None
        }
        rel_info = self._extract_movie_release_info(fallback_movie)
        fallback_movie.update(rel_info)
        return fallback_movie

    CURATED_FRANCHISES = [
        {
            'id': 86311,
            'name': 'The Avengers Saga',
            'universe': 'Marvel Cinematic Universe',
            'category': 'superhero',
            'tagline': "Earth's Mightiest Heroes unite across space and time against cosmic extinction.",
            'featured': True,
            'poster_path': '/7WsyChvgrma9vIuo44PV78CRx56.jpg',
            'backdrop_path': '/9BBTo63ANSmhC4e6r62OJFuK2GL.jpg',
        },
        {
            'id': 263,
            'name': 'The Dark Knight Trilogy',
            'universe': 'DC / Christopher Nolan',
            'category': 'superhero',
            'tagline': "The defining grim and gritty saga of Gotham's Caped Crusader.",
            'featured': True,
            'poster_path': '/3B236GcfbE2N0zJz5T5G87bM9Hn.jpg',
            'backdrop_path': '/dqK9Hag1054tghRQSqLSfrkvQnA.jpg',
        },
        {
            'id': 10,
            'name': 'Star Wars: The Skywalker Saga',
            'universe': 'Lucasfilm / Star Wars',
            'category': 'scifi',
            'tagline': "The legendary intergalactic struggle between the Light and the Dark sides of the Force.",
            'featured': True,
            'poster_path': '/db32LaOibwEliAmSL2jjDF6oDdj.jpg',
            'backdrop_path': '/8y6jZ5vI5sW9v5Z9u4t9m3c5w2x.jpg',
        },
        {
            'id': 1241,
            'name': 'Harry Potter Wizarding Saga',
            'universe': 'Wizarding World',
            'category': 'fantasy',
            'tagline': "Follow the Boy Who Lived from his first letter to the Battle of Hogwarts.",
            'featured': True,
            'poster_path': '/eVPs2Y0LyvTLZn6AP5Z6taG9W9.jpg',
            'backdrop_path': '/8t01e303N6zMh4LqHqR08gO4w0n.jpg',
        },
        {
            'id': 119,
            'name': 'The Lord of the Rings',
            'universe': 'Middle-earth / Peter Jackson',
            'category': 'fantasy',
            'tagline': "The monumental quest to cast the One Ring into the fires of Mount Doom.",
            'featured': True,
            'poster_path': '/oENHMhP3ug6Vv8aMubq3W5w9Q7u.jpg',
            'backdrop_path': '/2u7zbn8EudG6kLlBzUYqP8RyFU4.jpg',
        },
        {
            'id': 404609,
            'name': 'John Wick: The Baba Yaga Saga',
            'universe': 'Lionsgate / High Table',
            'category': 'action',
            'tagline': "The relentless odyssey of the legendary hitman who challenged the High Table.",
            'featured': True,
            'poster_path': '/gOa5QhSrMKB4HrBtNUSFz4OjuAT.jpg',
            'backdrop_path': '/fSwYa5q2xRkBoOOjueLpkLf3N1m.jpg',
        },
        {
            'id': 531241,
            'name': 'Spider-Man (Homecoming / MCU)',
            'universe': 'Marvel Cinematic Universe',
            'category': 'superhero',
            'tagline': "Peter Parker balances high school life with cosmic multiversal responsibility.",
            'featured': False,
            'poster_path': '/fVz8vG4uXbC3b1E9m9u5q7e3v8A.jpg',
            'backdrop_path': '/14QbnygCuTO0vl7b2Y0f8Da3AOc.jpg',
        },
        {
            'id': 556,
            'name': 'Spider-Man (Sam Raimi Trilogy)',
            'universe': 'Marvel / Sam Raimi',
            'category': 'superhero',
            'tagline': "The groundbreaking superhero trilogy that ushered in modern cinematic comic book lore.",
            'featured': False,
            'poster_path': '/rweIrveL43b4F5B3u3n4Q7u2w1x.jpg',
            'backdrop_path': '/m29OqU2b7i8k9P0o4r1s2t3u4v5.jpg',
        },
        {
            'id': 87359,
            'name': 'Mission: Impossible Series',
            'universe': 'Paramount / Ethan Hunt',
            'category': 'action',
            'tagline': "Tom Cruise risks everything in impossible, death-defying global espionage missions.",
            'featured': False,
            'poster_path': '/geEjCGfdmRAA1skBPwojcdvnZ8A.jpg',
            'backdrop_path': '/mroWh717g0Ah2c0rrPGW6f3EWMM.jpg',
        },
        {
            'id': 9485,
            'name': 'Fast & Furious: The Fast Saga',
            'universe': 'Universal / Dom Toretto',
            'category': 'action',
            'tagline': "Quarter-mile street racers evolve into world-saving operatives bound by family.",
            'featured': False,
            'poster_path': '/mwnmU12A3B4C5D6E7F8G9H0I1J2.jpg',
            'backdrop_path': '/4HodYYKEIsGOdinkGi2Ucz6X9i0.jpg',
        },
        {
            'id': 328,
            'name': 'Jurassic Park & World Saga',
            'universe': 'Universal / Steven Spielberg',
            'category': 'adventure',
            'tagline': "Genetic science resurrects prehistoric giants with catastrophic consequences.",
            'featured': False,
            'poster_path': '/jcPtwZ3jP8hQ6rQ1k2m3n4p5q6.jpg',
            'backdrop_path': '/jojfQ57x2e7q8r9s0t1u2v3w4x.jpg',
        },
        {
            'id': 2344,
            'name': 'The Matrix Saga',
            'universe': 'Warner Bros / The Wachowskis',
            'category': 'scifi',
            'tagline': "Humanity awakens to reality and battles artificial intelligence for liberation.",
            'featured': False,
            'poster_path': '/bV9qTVHTVf0gkW0j7p7M0ILD4pG.jpg',
            'backdrop_path': '/bRm2DEgUiYciDw3myHuYFInD7la.jpg',
        },
        {
            'id': 295,
            'name': 'Pirates of the Caribbean',
            'universe': 'Walt Disney Pictures',
            'category': 'adventure',
            'tagline': "Captain Jack Sparrow sets sail through supernatural waters, curses, and mythical beasts.",
            'featured': False,
            'poster_path': '/o5b0Xv7r8s9t0u1v2w3x4y5z6a.jpg',
            'backdrop_path': '/kMWL17L1H12M879G14u2019P1.jpg',
        },
        {
            'id': 131292,
            'name': 'Iron Man Trilogy',
            'universe': 'Marvel Cinematic Universe',
            'category': 'superhero',
            'tagline': "Genius, billionaire, playboy, philanthropist Tony Stark engineers his armored legacy.",
            'featured': False,
            'poster_path': '/fbeJ7f0aD4A112Bc1tnpzyn82xO.jpg',
            'backdrop_path': '/rI8zOWkRQJdlAyQ6WJOSlYK6JxZ.jpg',
        },
        {
            'id': 131295,
            'name': 'Captain America Saga',
            'universe': 'Marvel Cinematic Universe',
            'category': 'superhero',
            'tagline': "Steve Rogers and Sam Wilson carry the shield from WWII to a Brave New World.",
            'featured': False,
            'poster_path': '/2tOgiY533JSFp7OrVlkeRJvsZpI.jpg',
            'backdrop_path': '/7kVucUYqz8fZkOmFtA8opDwJFXM.jpg',
        },
        {
            'id': 131296,
            'name': 'Thor Saga',
            'universe': 'Marvel Cinematic Universe',
            'category': 'superhero',
            'tagline': "The God of Thunder navigates Asgardian royal duty, Ragnarok, and love.",
            'featured': False,
            'poster_path': '/pA2p5s8d9f0g1h2j3k4l5m6n7.jpg',
            'backdrop_path': '/kaIfm5ryEOwYg8pahVIq2YRSb3x.jpg',
        },
        {
            'id': 448150,
            'name': 'Deadpool Trilogy',
            'universe': 'Marvel / 20th Century Fox',
            'category': 'superhero',
            'tagline': "The fourth-wall-breaking Merc with a Mouth slashes his way across timelines.",
            'featured': False,
            'poster_path': '/8cdWjvZQUExUUTzyp4tmnAdvM2y.jpg',
            'backdrop_path': '/yDHYTjA3R0jFYba16jBB1jv8AmC.jpg',
        },
        {
            'id': 284433,
            'name': 'Guardians of the Galaxy',
            'universe': 'Marvel Cinematic Universe',
            'category': 'scifi',
            'tagline': "A ragtag band of galactic outlaws becomes an unlikely family saving the cosmos.",
            'featured': False,
            'poster_path': '/r2J02Z2OpNTctfOSN2Ydgii51I3.jpg',
            'backdrop_path': '/5YZbUmjbMa3ClvSW1Wj3D6XGolb.jpg',
        },
        {
            'id': 726871,
            'name': 'Dune Saga',
            'universe': 'Warner Bros / Denis Villeneuve',
            'category': 'scifi',
            'tagline': "Paul Atreides fulfills his prophetic destiny on the perilous desert planet Arrakis.",
            'featured': False,
            'poster_path': '/lxIGYkpvYjLtYtZH684AQft0FhD.jpg',
            'backdrop_path': '/ygVSGv86R0BTOKJIb8RQ1sFxs4q.jpg',
        },
        {
            'id': 131635,
            'name': 'The Hunger Games Saga',
            'universe': 'Lionsgate / Panem',
            'category': 'scifi',
            'tagline': "Katniss Everdeen ignites a nationwide revolution against the oppressive Capitol.",
            'featured': False,
            'poster_path': '/cEBNDEMGqvSvU0knEv9Wl3dk5kv.jpg',
            'backdrop_path': '/Ipp7cegtub4t0mu7xaKLQkYoGc.jpg',
        },
        {
            'id': 230,
            'name': 'The Godfather Trilogy',
            'universe': 'Paramount / Francis Ford Coppola',
            'category': 'classics',
            'tagline': "The rise and tragic moral fall of the Corleone Italian-American crime dynasty.",
            'featured': False,
            'poster_path': '/kKjIYmvpBUIxcYJ0LL9YZwv4nrZ.jpg',
            'backdrop_path': '/28eqCQ51SuLfkbzhQE7jCmTfYfy.jpg',
        },
        {
            'id': 173710,
            'name': 'Planet of the Apes (Reboot Saga)',
            'universe': '20th Century Studios',
            'category': 'scifi',
            'tagline': "Caesar leads an intelligent ape civilization from revolution to global reign.",
            'featured': False,
            'poster_path': '/afGkMC4HF0YtXYNkyfCgTDLFe6m.jpg',
            'backdrop_path': '/iMhm0g555HgQNIXAMvnlgOiW5Rz.jpg',
        },
        {
            'id': 8650,
            'name': 'Transformers Saga',
            'universe': 'Paramount / Hasbro',
            'category': 'action',
            'tagline': "Autobots and Decepticons bring their ancient cybertronian war to Earth.",
            'featured': False,
            'poster_path': '/1e2f3g4h5i6j7k8l9m0n1p2q3r.jpg',
            'backdrop_path': '/wPqYQz3G5P1r4s8t9u0v1w2x3y.jpg',
        },
        {
            'id': 8091,
            'name': 'Alien Anthology',
            'universe': '20th Century Studios / Ridley Scott',
            'category': 'scifi',
            'tagline': "The ultimate survival nightmare against the deadliest xenomorph lifecycle.",
            'featured': False,
            'poster_path': '/7i8j9k0l1m2n3p4q5r6s7t8u9v.jpg',
            'backdrop_path': '/AmR3JG1DYz52aqfQg3Yaq5Vy3G.jpg',
        },
        # --- Expanded Hollywood & Blockbuster Franchises ---
        {
            'id': 87096,
            'name': 'Avatar Saga',
            'universe': '20th Century / James Cameron',
            'category': 'scifi',
            'tagline': "Return to the bioluminescent world of Pandora as the Sully family fights to survive.",
            'featured': False,
        },
        {
            'id': 748,
            'name': 'X-Men Saga',
            'universe': 'Marvel / 20th Century Fox',
            'category': 'superhero',
            'tagline': "Mutants stand divided between coexistence and survival in a fearful world.",
            'featured': False,
        },
        {
            'id': 468552,
            'name': 'Wonder Woman Collection',
            'universe': 'DC Comics',
            'category': 'superhero',
            'tagline': "Diana Prince leaves Themyscira to defend humanity across eras of global conflict.",
            'featured': False,
        },
        {
            'id': 121938,
            'name': 'The Hobbit Trilogy',
            'universe': 'Middle-earth / Peter Jackson',
            'category': 'fantasy',
            'tagline': "Bilbo Baggins joins thirteen dwarves to reclaim the Lonely Mountain from Smaug.",
            'featured': False,
        },
        {
            'id': 84,
            'name': 'Indiana Jones Saga',
            'universe': 'Lucasfilm / Steven Spielberg',
            'category': 'adventure',
            'tagline': "The whip-cracking archaeologist races rivals to protect history's greatest relics.",
            'featured': False,
        },
        {
            'id': 645,
            'name': 'James Bond (007)',
            'universe': 'Eon Productions / MI6',
            'category': 'action',
            'tagline': "Decades of espionage, gadgets, and global threats with a license to kill.",
            'featured': False,
        },
        {
            'id': 31562,
            'name': 'The Bourne Saga',
            'universe': 'Universal / Treadstone',
            'category': 'action',
            'tagline': "An amnesiac assassin unravels the black-ops agency that created him.",
            'featured': False,
        },
        {
            'id': 528,
            'name': 'The Terminator Saga',
            'universe': 'Skynet / James Cameron',
            'category': 'scifi',
            'tagline': "Humanity battles relentless cybernetic hunters sent back across time.",
            'featured': False,
        },
        {
            'id': 8945,
            'name': 'Mad Max Saga',
            'universe': 'Warner Bros / George Miller',
            'category': 'action',
            'tagline': "High-octane survival across a ruthless, sun-bleached post-apocalyptic wasteland.",
            'featured': False,
        },
        {
            'id': 264,
            'name': 'Back to the Future Trilogy',
            'universe': 'Universal / Robert Zemeckis',
            'category': 'scifi',
            'tagline': "Marty McFly and Doc Brown bend past, present, and future in a DeLorean.",
            'featured': False,
        },
        {
            'id': 1570,
            'name': 'Die Hard Saga',
            'universe': '20th Century Studios',
            'category': 'action',
            'tagline': "John McClane finds himself in the wrong place at the wrong time—every single time.",
            'featured': False,
        },
        {
            'id': 102322,
            'name': 'Sherlock Holmes (Guy Ritchie)',
            'universe': 'Warner Bros / Baker Street',
            'category': 'adventure',
            'tagline': "Holmes and Watson match wits against Victorian conspiracies with razor precision.",
            'featured': False,
        },
        {
            'id': 531330,
            'name': 'Top Gun Saga',
            'universe': 'Paramount / Naval Aviation',
            'category': 'action',
            'tagline': "Maverick pushes Mach limits and trains the next generation of elite fighter pilots.",
            'featured': False,
        },
        {
            'id': 618529,
            'name': 'Doctor Strange Saga',
            'universe': 'Marvel Cinematic Universe',
            'category': 'superhero',
            'tagline': "The Sorcerer Supreme defends reality across fractured mystical dimensions.",
            'featured': False,
        },
        {
            'id': 529892,
            'name': 'Black Panther Saga',
            'universe': 'Marvel Cinematic Universe',
            'category': 'superhero',
            'tagline': "Wakanda defends its throne, heritage, and technological legacy against global rivals.",
            'featured': False,
        },
        {
            'id': 422834,
            'name': 'Ant-Man Trilogy',
            'universe': 'Marvel Cinematic Universe',
            'category': 'superhero',
            'tagline': "Size-shifting heists escalate into a battle inside the Quantum Realm.",
            'featured': False,
        },
        {
            'id': 558216,
            'name': 'Venom Trilogy',
            'universe': 'Sony / Marvel',
            'category': 'superhero',
            'tagline': "Eddie Brock and his chaotic alien symbiote become reluctant lethal protectors.",
            'featured': False,
        },
        {
            'id': 453993,
            'name': 'The Wolverine Trilogy',
            'universe': 'Marvel / 20th Century Fox',
            'category': 'superhero',
            'tagline': "Logan confronts his violent past from Weapon X to one final stand.",
            'featured': False,
        },
        {
            'id': 422837,
            'name': 'Blade Runner Collection',
            'universe': 'Warner Bros / Neon-Noir',
            'category': 'scifi',
            'tagline': "Replicants and detectives question memory, identity, and what makes life human.",
            'featured': False,
        },
        {
            'id': 399,
            'name': 'Predator Saga',
            'universe': '20th Century Studios',
            'category': 'scifi',
            'tagline': "An apex extraterrestrial hunter stalks Earth's deadliest warriors across centuries.",
            'featured': False,
        },
        {
            'id': 1539140,
            'name': 'Godzilla x Kong (MonsterVerse)',
            'universe': 'Legendary / MonsterVerse',
            'category': 'scifi',
            'tagline': "Ancient Titans collide and unite to defend the surface and Hollow Earth.",
            'featured': False,
        },
        {
            'id': 391860,
            'name': 'Kingsman Saga',
            'universe': '20th Century / Matthew Vaughn',
            'category': 'action',
            'tagline': "Impeccably tailored British spies blend razor wit with kinetic action.",
            'featured': False,
        },
        {
            'id': 523855,
            'name': 'The Equalizer Trilogy',
            'universe': 'Sony Pictures',
            'category': 'action',
            'tagline': "Robert McCall delivers quiet, calculated justice for the powerless.",
            'featured': False,
        },
        {
            'id': 14890,
            'name': 'Bad Boys Saga',
            'universe': 'Sony Pictures / Miami',
            'category': 'action',
            'tagline': "Mike Lowrey and Marcus Burnett bring explosive loyalty to Miami streets.",
            'featured': False,
        },
        {
            'id': 304,
            'name': "Ocean's Trilogy",
            'universe': 'Warner Bros / Steven Soderbergh',
            'category': 'classics',
            'tagline': "Danny Ocean's suave crew pulls off impossible, razor-sharp casino heists.",
            'featured': False,
        },
        {
            'id': 1575,
            'name': 'Rocky Saga',
            'universe': 'MGM / Philadelphia',
            'category': 'classics',
            'tagline': "The underdog fighter who proves heart and endurance outlast raw strength.",
            'featured': False,
        },
        {
            'id': 553717,
            'name': 'Creed Trilogy',
            'universe': 'MGM / Rocky Universe',
            'category': 'action',
            'tagline': "Adonis Creed steps out of Apollo's shadow to forge his own championship legacy.",
            'featured': False,
        },
        # --- Animation & Family ---
        {
            'id': 573436,
            'name': 'Spider-Verse Saga',
            'universe': 'Sony Pictures Animation',
            'category': 'animation',
            'tagline': "Miles Morales leaps across dazzling animated dimensions with the Spider-Society.",
            'featured': False,
        },
        {
            'id': 77816,
            'name': 'Kung Fu Panda Saga',
            'universe': 'DreamWorks Animation',
            'category': 'animation',
            'tagline': "Po discovers that becoming the Dragon Warrior starts with believing in yourself.",
            'featured': False,
        },
        {
            'id': 10194,
            'name': 'Toy Story Saga',
            'universe': 'Disney / Pixar',
            'category': 'animation',
            'tagline': "Woody, Buzz, and Andy's toys navigate friendship, growing up, and letting go.",
            'featured': False,
        },
        {
            'id': 2150,
            'name': 'Shrek Saga',
            'universe': 'DreamWorks Animation',
            'category': 'animation',
            'tagline': "A grumpy swamp ogre flips every classic fairy tale upside down.",
            'featured': False,
        },
        {
            'id': 89137,
            'name': 'How to Train Your Dragon',
            'universe': 'DreamWorks Animation',
            'category': 'animation',
            'tagline': "Hiccup and Toothless transform rival Vikings and dragons into lifelong allies.",
            'featured': False,
        },
        {
            'id': 468222,
            'name': 'The Incredibles Saga',
            'universe': 'Disney / Pixar',
            'category': 'animation',
            'tagline': "The Parr family balances everyday suburban chaos with saving the world.",
            'featured': False,
        },
        {
            'id': 386382,
            'name': 'Frozen Saga',
            'universe': 'Walt Disney Animation',
            'category': 'animation',
            'tagline': "Anna and Elsa uncover the power of sisterhood and Arendelle's hidden magic.",
            'featured': False,
        },
        {
            'id': 86066,
            'name': 'Despicable Me Saga',
            'universe': 'Illumination Entertainment',
            'category': 'animation',
            'tagline': "Supervillain Gru trades moon heists for fatherhood alongside mischievous Minions.",
            'featured': False,
        },
        {
            'id': 87118,
            'name': 'Cars Trilogy',
            'universe': 'Disney / Pixar',
            'category': 'animation',
            'tagline': "Lightning McQueen learns life off the track matters more than the Piston Cup.",
            'featured': False,
        },
        {
            'id': 8354,
            'name': 'Ice Age Saga',
            'universe': 'Blue Sky Studios',
            'category': 'animation',
            'tagline': "A quirky prehistoric herd survives shifting glaciers, dinosaurs, and Scrat.",
            'featured': False,
        },
        # --- Horror & Thriller ---
        {
            'id': 521226,
            'name': 'A Quiet Place Saga',
            'universe': 'Paramount Pictures',
            'category': 'horror',
            'tagline': "In a world hunted by sound, one whisper means certain death.",
            'featured': False,
        },
        {
            'id': 313086,
            'name': 'The Conjuring Saga',
            'universe': 'New Line / Warren Case Files',
            'category': 'horror',
            'tagline': "Paranormal investigators Ed and Lorraine Warren confront terrifying real-inspired hauntings.",
            'featured': False,
        },
        {
            'id': 228446,
            'name': 'Insidious Saga',
            'universe': 'Blumhouse Productions',
            'category': 'horror',
            'tagline': "Astral projection opens a dark gateway into the haunting realm of The Further.",
            'featured': False,
        },
        {
            'id': 2602,
            'name': 'Scream Saga',
            'universe': 'Woodsboro / Ghostface',
            'category': 'horror',
            'tagline': "Ghostface turns slasher movie rules into deadly games across generations.",
            'featured': False,
        },
        {
            'id': 656,
            'name': 'Saw Saga',
            'universe': 'Lionsgate / Jigsaw',
            'category': 'horror',
            'tagline': "Jigsaw's twisted moral traps test how far victims will go to survive.",
            'featured': False,
        },
        {
            'id': 8864,
            'name': 'Final Destination Saga',
            'universe': 'New Line Cinema',
            'category': 'horror',
            'tagline': "Cheat a deadly premonition once, and Death returns to collect every soul.",
            'featured': False,
        },
        {
            'id': 477962,
            'name': 'IT Duology',
            'universe': 'Warner Bros / Stephen King',
            'category': 'horror',
            'tagline': "The Losers' Club faces Derry's shape-shifting nightmare across two decades.",
            'featured': False,
        },
        # --- Indian / Bollywood & South Cinema ---
        {
            'id': 350309,
            'name': 'Baahubali Saga',
            'universe': 'Tollywood / S. S. Rajamouli',
            'category': 'indian',
            'tagline': "A royal epic of betrayal, valor, and legacy across the kingdom of Mahishmati.",
            'featured': False,
        },
        {
            'id': 657153,
            'name': 'K.G.F Saga',
            'universe': 'Kannada Cinema / Prashanth Neel',
            'category': 'indian',
            'tagline': "Rocky rises from the streets of Bombay to seize the Kolar Gold Fields.",
            'featured': False,
        },
        {
            'id': 921781,
            'name': 'Pushpa Saga',
            'universe': 'Tollywood / Sukumar',
            'category': 'indian',
            'tagline': "A fearless laborer climbs the dangerous red sandalwood smuggling empire.",
            'featured': False,
        },
        {
            'id': 44976,
            'name': 'Dhoom Saga',
            'universe': 'Yash Raj Films',
            'category': 'indian',
            'tagline': "High-speed heists pit stylish masterminds against relentless ACP Jai Dixit.",
            'featured': False,
        },
        {
            'id': 1029834,
            'name': 'Drishyam Saga (Hindi)',
            'universe': 'Bollywood Thriller',
            'category': 'indian',
            'tagline': "Vijay Salgaonkar builds an airtight alibi to shield his family from the law.",
            'featured': False,
        },
        {
            'id': 142022,
            'name': 'Hera Pheri Saga',
            'universe': 'Bollywood Comedy Classic',
            'category': 'indian',
            'tagline': "Raju, Shyam, and Baburao stumble into unforgettable get-rich-quick chaos.",
            'featured': False,
        },
        {
            'id': 483464,
            'name': 'Golmaal Saga',
            'universe': 'Rohit Shetty Universe',
            'category': 'indian',
            'tagline': "Madcap mistaken identities and slapstick pranks across five outrageous entries.",
            'featured': False,
        },
        {
            'id': 1793488,
            'name': 'Singham Saga',
            'universe': 'Rohit Shetty Cop Universe',
            'category': 'indian',
            'tagline': "Fearless Inspector Bajirao Singham battles systemic corruption head-on.",
            'featured': False,
        },
        {
            'id': 246091,
            'name': 'Krrish Saga',
            'universe': 'Bollywood Superhero',
            'category': 'indian',
            'tagline': "From a gentle alien encounter to India's soaring masked superhero.",
            'featured': False,
        },
        {
            'id': 44724,
            'name': 'Don Saga',
            'universe': 'Excel Entertainment',
            'category': 'indian',
            'tagline': "The slick criminal mastermind stays one deadly step ahead of Interpol.",
            'featured': False,
        },
        {
            'id': 44722,
            'name': 'Munna Bhai Saga',
            'universe': 'Rajkumar Hirani',
            'category': 'indian',
            'tagline': "A big-hearted Mumbai don spreads warmth, laughter, and Gandhigiri.",
            'featured': False,
        },
        {
            'id': 1639816,
            'name': 'Stree Saga',
            'universe': 'Maddock Horror Comedy Universe',
            'category': 'indian',
            'tagline': "Small-town friends confront supernatural legends with sharp wit and heart.",
            'featured': False,
        },
    ]

    def _build_franchise_item(self, entry, col, is_live_search=False):
        """Normalize a TMDB collection payload into a collections hub card dictionary."""
        parts = col.get('parts', []) if col else []
        if not parts:
            return None

        # Compute vote average of parts
        valid_scores = [p.get('vote_average') for p in parts if p.get('vote_average')]
        avg_vote = round(sum(valid_scores) / len(valid_scores), 1) if valid_scores else 0.0

        # Compute release span
        years = sorted(p.get('release_year') for p in parts if p.get('release_year'))
        if len(years) > 1 and years[0] != years[-1]:
            release_span = f"{years[0]} – {years[-1]}"
        elif years:
            release_span = str(years[0])
        else:
            release_span = ""

        # Fall back to first movie part's backdrop/poster when collection lacks its own art
        fallback_backdrop = next((p.get('backdrop_path') for p in parts if p.get('backdrop_path')), None)
        fallback_poster = next((p.get('poster_path') for p in parts if p.get('poster_path')), None)

        col_id = entry['id']
        name = entry.get('name') or col.get('name') or f"Collection #{col_id}"
        overview = col.get('overview') or entry.get('tagline') or ''
        tagline = entry.get('tagline') or overview

        return {
            'id': col_id,
            'name': name,
            'tmdb_name': col.get('name') or name,
            'universe': entry.get('universe') or 'TMDB Collection',
            'category': entry.get('category') or 'other',
            'tagline': tagline,
            'overview': overview,
            'featured': entry.get('featured', False),
            'is_live_search': is_live_search,
            'is_mock': bool(col.get('is_mock')),
            'poster_path': col.get('poster_path') or entry.get('poster_path') or fallback_poster,
            'backdrop_path': col.get('backdrop_path') or entry.get('backdrop_path') or fallback_backdrop,
            'parts': parts,
            'total_parts': len(parts),
            'release_span': release_span,
            'vote_average': avg_vote,
            'parts_sample': parts[:4],
        }

    def get_curated_franchises(self, category=None):
        """Fetch curated franchise collections in parallel with L1/L2 list caching."""
        entries = [
            e for e in self.CURATED_FRANCHISES
            if not (category and category != 'all' and e['category'] != category)
        ]
        if not entries:
            return []

        sig = hashlib.md5(
            "|".join(f"{e['id']}:{e['name']}:{e['category']}" for e in entries).encode()
        ).hexdigest()[:12]
        list_cache_key = f"filvora_curated_franchises_v3_{category or 'all'}_{sig}"

        # Fast path: L1 in-memory cache (skip if any entry was a mock fallback)
        if list_cache_key in self._cache:
            cached_data, cached_time = self._cache[list_cache_key]
            if time.time() - cached_time < 21600 and not any(i.get('is_mock') for i in cached_data):
                return [dict(item) for item in cached_data]

        # Second path: L2 persistent cache (survives restarts; skip poisoned mock entries)
        try:
            l2_data = cache.get(list_cache_key)
            if l2_data and not any(i.get('is_mock') for i in l2_data):
                self._cache[list_cache_key] = (l2_data, time.time())
                return [dict(item) for item in l2_data]
        except Exception:
            pass

        def _load_one(entry):
            col = self.get_collection(entry['id'])
            if not col:
                return None
            return self._build_franchise_item(entry, col, is_live_search=False)

        # Parallel fetch to avoid Gunicorn 30s timeouts on cold cache
        workers = min(10, len(entries))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            results = list(pool.map(_load_one, entries))

        franchises = [item for item in results if item]
        has_mock = any(item.get('is_mock') for item in franchises)

        # Only cache complete live results so transient connection resets never poison the 6h cache
        if franchises and not has_mock and not self.is_offline():
            self._cache[list_cache_key] = (franchises, time.time())
            try:
                cache.set(list_cache_key, franchises, timeout=21600)
            except Exception:
                pass

        return [dict(item) for item in franchises]

    def search_collections(self, query, limit=12, exclude_ids=None):
        """Live search TMDB collections and hydrate matching sagas in parallel."""
        q = (query or '').strip()
        if len(q) < 2:
            return []

        exclude = set(exclude_ids or [])
        data = self._fetch('/search/collection', {'query': q}) or {}
        raw_hits = data.get('results') or []
        hits = [h for h in raw_hits if h.get('id') and h['id'] not in exclude][:limit]
        if not hits:
            return []

        def _hydrate(hit):
            cid = hit['id']
            col = self.get_collection(cid)
            if not col or not col.get('parts'):
                return None
            entry = {
                'id': cid,
                'name': col.get('name') or hit.get('name') or f"Collection #{cid}",
                'universe': 'TMDB Collection',
                'category': 'tmdb',
                'tagline': col.get('overview') or '',
                'featured': False,
                'poster_path': hit.get('poster_path'),
                'backdrop_path': hit.get('backdrop_path'),
            }
            return self._build_franchise_item(entry, col, is_live_search=True)

        workers = min(6, len(hits))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            results = list(pool.map(_hydrate, hits))

        return [item for item in results if item]

    @staticmethod
    def is_release_date_released(release_date_str, today=None):
        """Return True only when a TMDB release_date/first_air_date is on or before today."""
        rel = (release_date_str or '').strip()
        if not rel:
            return False
        today_str = (today or datetime.date.today()).isoformat()
        if len(rel) >= 10:
            return rel[:10] <= today_str
        if len(rel) == 4 and rel.isdigit():
            return int(rel) < int(today_str[:4])
        return False

    def get_collection(self, collection_id):
        """Fetch full franchise collection details with chronologically ordered movie parts."""
        if not collection_id:
            return None
        data = self._fetch(f"/collection/{collection_id}")
        if (not data or not isinstance(data, dict) or not data.get('parts')) and not self.is_offline():
            time.sleep(0.15)
            data = self._fetch(f"/collection/{collection_id}")
        if not data or not isinstance(data, dict) or not data.get('parts'):
            return self._get_mock_collection(collection_id)
        
        parts = data.get('parts', [])
        parts.sort(key=lambda x: x.get('release_date') or '9999-99-99')
        for idx, part in enumerate(parts, 1):
            part['media_type'] = 'movie'
            part['display_title'] = part.get('title') or f"Part {idx}"
            part['release_year'] = (part.get('release_date') or '')[:4]
            part['franchise_order'] = idx
            part['is_released'] = self.is_release_date_released(part.get('release_date'))
            self._attach_age_rating(part, 'movie')
            
        data['parts'] = parts
        data['total_parts'] = len(parts)
        return data

    def _get_mock_collection(self, collection_id):
        raw_id = int(collection_id) if str(collection_id).isdigit() else 1
        curated = next((c for c in self.CURATED_FRANCHISES if c['id'] == raw_id), None)
        if curated:
            # Generate representative mock parts for the curated saga
            parts = [
                {
                    "id": raw_id * 100 + 1,
                    "title": f"{curated['name']}: Chapter 1",
                    "display_title": f"{curated['name']}: Chapter 1",
                    "release_date": "2012-05-04",
                    "release_year": "2012",
                    "poster_path": curated.get('poster_path') or "/gEU2QniE6E77NI6lCU6MxlNBvIx.jpg",
                    "vote_average": 8.1,
                    "age_rating": "PG-13",
                    "franchise_order": 1,
                    "media_type": "movie"
                },
                {
                    "id": raw_id * 100 + 2,
                    "title": f"{curated['name']}: Chapter 2",
                    "display_title": f"{curated['name']}: Chapter 2",
                    "release_date": "2015-05-01",
                    "release_year": "2015",
                    "poster_path": curated.get('poster_path') or "/xJHokMbljvjADYdit5fK5VQsXEG.jpg",
                    "vote_average": 8.3,
                    "age_rating": "PG-13",
                    "franchise_order": 2,
                    "media_type": "movie"
                },
                {
                    "id": raw_id * 100 + 3,
                    "title": f"{curated['name']}: Chapter 3",
                    "display_title": f"{curated['name']}: Chapter 3",
                    "release_date": "2018-04-27",
                    "release_year": "2018",
                    "poster_path": curated.get('poster_path') or "/7WsyChvgrma9vIuo44PV78CRx56.jpg",
                    "vote_average": 8.5,
                    "age_rating": "PG-13",
                    "franchise_order": 3,
                    "media_type": "movie"
                }
            ]
            return {
                "id": raw_id,
                "name": curated['name'],
                "overview": curated['tagline'],
                "poster_path": curated.get('poster_path') or "/sm7rZZivZm2NhJDucFf3gpfFdVt.jpg",
                "backdrop_path": curated.get('backdrop_path') or "/fSwYa5q2xRkBoOOjueLpkLf3N1m.jpg",
                "parts": parts,
                "total_parts": len(parts),
                "is_mock": True,
            }

        return {
            "id": raw_id,
            "name": "The Cinematic Saga Collection",
            "overview": "An epic journey chronicling every installment of the iconic franchise.",
            "poster_path": "/sm7rZZivZm2NhJDucFf3gpfFdVt.jpg",
            "backdrop_path": "/fSwYa5q2xRkBoOOjueLpkLf3N1m.jpg",
            "is_mock": True,
            "parts": [
                {
                    "id": 101,
                    "title": "Saga: Chapter 1",
                    "display_title": "Saga: Chapter 1",
                    "release_date": "2021-01-01",
                    "release_year": "2021",
                    "poster_path": "/gEU2QniE6E77NI6lCU6MxlNBvIx.jpg",
                    "vote_average": 8.1,
                    "age_rating": "PG-13",
                    "franchise_order": 1,
                    "media_type": "movie"
                },
                {
                    "id": 102,
                    "title": "Saga: Chapter 2",
                    "display_title": "Saga: Chapter 2",
                    "release_date": "2023-06-15",
                    "release_year": "2023",
                    "poster_path": "/xJHokMbljvjADYdit5fK5VQsXEG.jpg",
                    "vote_average": 8.5,
                    "age_rating": "PG-13",
                    "franchise_order": 2,
                    "media_type": "movie"
                }
            ],
            "total_parts": 2
        }

    def get_tv(self, tv_id):
        return self.get_tv_details(tv_id)

    def get_tv_details(self, tv_id):
        data = self._fetch(f"/tv/{tv_id}", {"append_to_response": "credits,recommendations,content_ratings,videos,watch/providers"})
        if data and (data.get('name') or data.get('poster_path')):
            data['age_rating'] = self._extract_tv_rating(data)
            if data['age_rating']:
                self._RATING_CACHE[f"tv:{tv_id}"] = data['age_rating']
            if 'recommendations' in data and 'results' in data['recommendations']:
                data['recommendations']['results'] = [
                    self._attach_age_rating(r, 'tv') for r in data['recommendations']['results']
                ]
            data['trailer_key'] = self.extract_official_trailer(data.get('videos'))
            tv_rel = self._extract_tv_release_info(data)
            data.update(tv_rel)
            return data

        # Check mock data fallback
        for s in self._get_mock_series():
            if s['id'] == int(tv_id):
                s['age_rating'] = s.get('age_rating', 'TV-MA')
                self._RATING_CACHE[f"tv:{tv_id}"] = s['age_rating']
                tv_rel = self._extract_tv_release_info(s)
                s.update(tv_rel)
                return s

        fallback_tv = {
            "id": tv_id,
            "name": f"Series {tv_id}",
            "tagline": "An extraordinary episodic journey.",
            "overview": "Follow an ensemble cast navigating intricate plots, unexpected twists, and gripping dramatic tension across every episode.",
            "poster_path": "/1XS1oqL89opfnbLl8WnZY1O1uJx.jpg",
            "backdrop_path": "/2OMB0ynKlyIenMJWI2Dy9IWT4c.jpg",
            "number_of_seasons": 1,
            "number_of_episodes": 10,
            "vote_average": 8.0,
            "first_air_date": "2024-01-01",
            "age_rating": "TV-MA",
            "genres": [{"id": 18, "name": "Drama"}, {"id": 10765, "name": "Sci-Fi & Fantasy"}],
            "seasons": [{"season_number": 1, "name": "Season 1", "episode_count": 10}],
            "credits": {"cast": []},
            "recommendations": {"results": []}
        }
        tv_rel = self._extract_tv_release_info(fallback_tv)
        fallback_tv.update(tv_rel)
        return fallback_tv

    def get_tv_season(self, tv_id, season_number):
        data = self._fetch(f"/tv/{tv_id}/season/{season_number}")
        if data and data.get('episodes'):
            return data

        return {
            "season_number": season_number,
            "episodes": [
                {
                    "episode_number": i,
                    "name": f"Episode {i}",
                    "overview": f"The story intensifies as new revelations come to light in chapter {i} of Season {season_number}.",
                    "still_path": "",
                    "air_date": "2024-01-01",
                    "runtime": 50
                } for i in range(1, 11)
            ]
        }

    def search_multi_paginated(self, query, page=1):
        if not query or not query.strip():
            return {'results': [], 'total_pages': 1, 'total_results': 0}
        data = self._fetch("/search/multi", {"query": query.strip(), "page": page})
        results = data.get('results', [])
        total_pages = data.get('total_pages', 1)
        total_results = data.get('total_results', len(results))
        
        filtered = []
        seen_ids = set()
        for r in results:
            if r.get('media_type') in ['movie', 'tv']:
                item_id = r.get('id')
                if item_id in self.DEPRECATED_STUB_ALIASES:
                    item_id = self.DEPRECATED_STUB_ALIASES[item_id]
                    r['id'] = item_id

                if item_id in self.KNOWN_EDITION_STUBS:
                    meta = self.KNOWN_EDITION_STUBS[item_id]
                    r['title'] = meta.get('title', r.get('title'))
                    r['poster_path'] = meta.get('poster_path', r.get('poster_path'))
                    r['release_year'] = '2026'
                    r['release_date'] = '2026-09-25'

                if item_id in seen_ids:
                    continue
                seen_ids.add(item_id)
                r['display_title'] = r.get('title') or r.get('name')
                r['release_year'] = (r.get('release_date') or r.get('first_air_date') or '')[:4]
                self._attach_age_rating(r, r.get('media_type'))

                # Quick artwork self-healing for search card if poster is missing
                if not r.get('poster_path') and r.get('media_type') == 'movie' and item_id:
                    try:
                        imgs = self._fetch(f"/movie/{item_id}/images", {"include_image_language": "en,null,tr"})
                        if imgs and imgs.get('posters'):
                            r['poster_path'] = imgs['posters'][0].get('file_path')
                    except Exception:
                        pass

                filtered.append(r)
        
        q_lower = query.lower()
        if any(term in q_lower for term in ['grand theft', 'gta', 'gta6', 'gta 6', 'gta vi', 'extended look', 'vice city', 'leonida', 'rockstar']):
            if not any(f.get('id') in [1744462, 1222222] or 'grand theft auto vi' in (f.get('title') or f.get('name') or '').lower() for f in filtered):
                gta = self._get_gta_vi_special()
                filtered.insert(0, gta)
                
        return {
            'results': filtered,
            'total_pages': total_pages,
            'total_results': total_results
        }

    def search_multi(self, query, page=1):
        return self.search_multi_paginated(query, page=page)['results']

    def search_categorized(self, query):
        if not query or not query.strip():
            return {'movies': [], 'series': [], 'people': []}
        data = self._fetch("/search/multi", {"query": query.strip()})
        results = data.get('results', [])
        categorized = {'movies': [], 'series': [], 'people': []}
        seen_movie_ids = set()
        for r in results:
            mtype = r.get('media_type')
            if mtype == 'movie':
                item_id = r.get('id')
                if item_id in self.DEPRECATED_STUB_ALIASES:
                    item_id = self.DEPRECATED_STUB_ALIASES[item_id]
                    r['id'] = item_id

                if item_id in self.KNOWN_EDITION_STUBS:
                    meta = self.KNOWN_EDITION_STUBS[item_id]
                    r['title'] = meta.get('title', r.get('title'))
                    r['poster_path'] = meta.get('poster_path', r.get('poster_path'))
                    r['release_year'] = '2026'
                    r['release_date'] = '2026-09-25'
                if item_id in seen_movie_ids:
                    continue
                seen_movie_ids.add(item_id)
                if not r.get('poster_path') and item_id:
                    try:
                        imgs = self._fetch(f"/movie/{item_id}/images", {"include_image_language": "en,null,tr"})
                        if imgs and imgs.get('posters'):
                            r['poster_path'] = imgs['posters'][0].get('file_path')
                    except Exception:
                        pass
                r['display_title'] = r.get('title', 'Unknown Movie')
                r['release_year'] = (r.get('release_date') or '')[:4]
                self._attach_age_rating(r, 'movie')
                categorized['movies'].append(r)
            elif mtype == 'tv':
                r['display_title'] = r.get('name', 'Unknown Series')
                r['release_year'] = (r.get('first_air_date') or '')[:4]
                self._attach_age_rating(r, 'tv')
                categorized['series'].append(r)
            elif mtype == 'person':
                r['display_title'] = r.get('name', 'Unknown Person')
                known_titles = [k.get('title') or k.get('name') for k in r.get('known_for', []) if (k.get('title') or k.get('name'))]
                r['known_for_text'] = ", ".join(known_titles[:2]) if known_titles else r.get('known_for_department', 'Acting')
                categorized['people'].append(r)

        q_lower = query.lower()
        if any(term in q_lower for term in ['grand theft', 'gta', 'gta6', 'gta 6', 'gta vi', 'extended look', 'vice city', 'leonida', 'rockstar']):
            if not any(m.get('id') in [1744462, 1222222] or 'grand theft auto vi' in (m.get('title') or '').lower() for m in categorized['movies']):
                gta = self._get_gta_vi_special()
                categorized['movies'].insert(0, gta)

        return categorized

    MOVIE_TO_TV_GENRE_MAP = {
        28: 10759,     # Action -> Action & Adventure
        12: 10759,     # Adventure -> Action & Adventure
        878: 10765,    # Sci-Fi -> Sci-Fi & Fantasy
        14: 10765,     # Fantasy -> Sci-Fi & Fantasy
        27: 9648,      # Horror -> Mystery
        53: 80,        # Thriller -> Crime
        10749: 18,     # Romance -> Drama
        10752: 10768,  # War -> War & Politics
    }
    TV_TO_MOVIE_GENRE_MAP = {
        10759: 28,     # Action & Adventure -> Action
        10765: 878,    # Sci-Fi & Fantasy -> Sci-Fi
        10768: 10752,  # War & Politics -> War
        10762: 10751,  # Kids -> Family
        10764: 99,     # Reality -> Documentary
    }

    def _resolve_genre_for_media_type(self, genre_id, media_type='movie'):
        if not genre_id:
            return None
        if isinstance(genre_id, str) and (',' in genre_id or '|' in genre_id):
            sep = ',' if ',' in genre_id else '|'
            parts = [p.strip() for p in genre_id.split(sep) if p.strip()]
            resolved = [str(self._resolve_genre_for_media_type(p, media_type)) for p in parts]
            return sep.join(resolved)
        try:
            gid = int(genre_id)
        except (ValueError, TypeError):
            return genre_id

        if media_type == 'tv':
            return self.MOVIE_TO_TV_GENRE_MAP.get(gid, gid)
        elif media_type == 'movie':
            return self.TV_TO_MOVIE_GENRE_MAP.get(gid, gid)
        return gid

    def get_genres_list(self, media_type='movie'):
        if media_type == 'tv':
            return [
                {"id": 10759, "name": "Action & Adventure", "slug": "action"},
                {"id": 16, "name": "Animation", "slug": "animation"},
                {"id": 35, "name": "Comedy", "slug": "comedy"},
                {"id": 80, "name": "Crime", "slug": "crime"},
                {"id": 99, "name": "Documentary", "slug": "documentary"},
                {"id": 18, "name": "Drama", "slug": "drama"},
                {"id": 10751, "name": "Family", "slug": "family"},
                {"id": 10762, "name": "Kids", "slug": "kids"},
                {"id": 9648, "name": "Mystery", "slug": "mystery"},
                {"id": 10764, "name": "Reality", "slug": "reality"},
                {"id": 10765, "name": "Sci-Fi & Fantasy", "slug": "scifi"},
                {"id": 10768, "name": "War & Politics", "slug": "war"},
                {"id": 37, "name": "Western", "slug": "western"},
            ]
        return [
            {"id": 28, "name": "Action", "slug": "action"},
            {"id": 12, "name": "Adventure", "slug": "adventure"},
            {"id": 16, "name": "Animation", "slug": "animation"},
            {"id": 35, "name": "Comedy", "slug": "comedy"},
            {"id": 80, "name": "Crime", "slug": "crime"},
            {"id": 99, "name": "Documentary", "slug": "documentary"},
            {"id": 18, "name": "Drama", "slug": "drama"},
            {"id": 10751, "name": "Family", "slug": "family"},
            {"id": 14, "name": "Fantasy", "slug": "fantasy"},
            {"id": 27, "name": "Horror", "slug": "horror"},
            {"id": 9648, "name": "Mystery", "slug": "mystery"},
            {"id": 10749, "name": "Romance", "slug": "romance"},
            {"id": 878, "name": "Sci-Fi", "slug": "scifi"},
            {"id": 53, "name": "Thriller", "slug": "thriller"},
            {"id": 10752, "name": "War", "slug": "war"},
            {"id": 37, "name": "Western", "slug": "western"},
        ]

    def discover_content(self, media_type='movie', genre_id=None, year=None, min_rating=None, mood=None, language=None, certification=None, kids_only=False, sort_by='popularity.desc', page=1, without_genres=None, audience=None, date_gte=None, date_lte=None, air_date_gte=None, air_date_lte=None, duration=None, decade=None, runtime_gte=None, runtime_lte=None):
        import datetime
        today_str = datetime.date.today().isoformat()
        sort_by = sort_by or "popularity.desc"
        if media_type == 'tv' and sort_by.startswith('primary_release_date.'):
            sort_by = sort_by.replace('primary_release_date.', 'first_air_date.', 1)

        # Adaptive vote thresholds for accuracy and high-quality titles
        if date_gte and date_gte >= today_str:
            default_vote_floor = 0
        elif sort_by == 'vote_average.desc':
            default_vote_floor = 300 if media_type == 'movie' else 150
        elif sort_by in ['popularity.desc', '']:
            default_vote_floor = 80 if media_type == 'movie' else 40
        else:
            default_vote_floor = 10 if media_type == 'movie' else 5

        params = {
            "page": page,
            "sort_by": sort_by,
            "vote_count.gte": default_vote_floor,
            "include_adult": 'false',
        }

        # Prevent unreleased/announced placeholder entries from polluting popular & newest catalogs
        if sort_by in ['popularity.desc', 'primary_release_date.desc', 'first_air_date.desc']:
            if not date_gte or date_gte < today_str:
                if media_type == 'movie':
                    params['primary_release_date.lte'] = today_str
                else:
                    params['first_air_date.lte'] = today_str

        # Duration / runtime mapping
        if duration:
            dur_key = str(duration).strip().lower()
            if media_type == 'movie':
                if dur_key in ['under_90', 'short', '<90']:
                    params['with_runtime.lte'] = '90'
                elif dur_key in ['90_120', 'medium', '90-120']:
                    params['with_runtime.gte'] = '90'
                    params['with_runtime.lte'] = '120'
                elif dur_key in ['over_120', 'long', '2h+', '>120']:
                    params['with_runtime.gte'] = '120'
            else:  # TV
                if dur_key in ['under_30', 'under_90', 'short', '<30', '<90']:
                    params['with_runtime.lte'] = '30'
                elif dur_key in ['30_60', '90_120', 'medium', '30-60']:
                    params['with_runtime.gte'] = '30'
                    params['with_runtime.lte'] = '60'
                elif dur_key in ['over_60', 'over_120', 'long', '60m+', '2h+']:
                    params['with_runtime.gte'] = '60'

        if runtime_gte is not None:
            params['with_runtime.gte'] = str(runtime_gte)
        if runtime_lte is not None:
            params['with_runtime.lte'] = str(runtime_lte)

        # Release decade mapping
        if decade:
            dec_key = str(decade).strip().lower()
            decade_start = None
            decade_end = None
            if dec_key in ['2020s', '2020']:
                decade_start = '2020-01-01'
                decade_end = '2029-12-31'
            elif dec_key in ['2010s', '2010']:
                decade_start = '2010-01-01'
                decade_end = '2019-12-31'
            elif dec_key in ['2000s', '2000']:
                decade_start = '2000-01-01'
                decade_end = '2009-12-31'
            elif dec_key in ['1990s', '1990']:
                decade_start = '1990-01-01'
                decade_end = '1999-12-31'
            elif dec_key in ['classics', 'classic', 'pre_1990', 'pre-1990']:
                decade_end = '1989-12-31'

            date_field = 'primary_release_date' if media_type == 'movie' else 'first_air_date'
            if decade_start:
                existing_gte = params.get(f'{date_field}.gte')
                params[f'{date_field}.gte'] = max(existing_gte, decade_start) if existing_gte else decade_start
            if decade_end:
                existing_lte = params.get(f'{date_field}.lte')
                params[f'{date_field}.lte'] = min(existing_lte, decade_end) if existing_lte else decade_end

        # Mood mappings (media-aware, using TMDB pipe OR operator)
        mood_map_movie = {
            'adrenaline': '28|12|53',
            'mind_bending': '878|9648|18',
            'relax': '35|10751',
            'funny': '35',
            'emotional': '18|10749',
            'scary': '27|53',
            'escape_reality': '14|878|12',
        }
        mood_map_tv = {
            'adrenaline': '10759|80',
            'mind_bending': '10765|9648|18',
            'relax': '35|10751|10762',
            'funny': '35',
            'emotional': '18|10766',
            'scary': '9648',
            'escape_reality': '10765|10759',
        }
        mood_map = mood_map_movie if media_type == 'movie' else mood_map_tv

        # Genre & mood resolution (explicit genre takes precedence)
        if genre_id:
            resolved_genre = self._resolve_genre_for_media_type(genre_id, media_type)
            params['with_genres'] = str(resolved_genre)
        elif mood and mood in mood_map:
            params['with_genres'] = mood_map[mood]

        # Audience modes (All, Live-Action, Kids & Family, Mature)
        if audience == 'live_action':
            # Exclude toddler/children animation so Comedy shows actual live-action comedy!
            excluded = '16,10751' if media_type == 'movie' else '16,10751,10762'
            without_genres = f"{without_genres},{excluded}" if without_genres else excluded
        elif audience == 'kids_family':
            if not params.get('with_genres'):
                params['with_genres'] = '10751|16' if media_type == 'movie' else '10751|10762'
            params['certification_country'] = 'US'
            params['certification.lte'] = 'PG' if media_type == 'movie' else 'TV-PG'
        elif audience == 'mature':
            params['certification_country'] = 'US'
            params['certification'] = 'R' if media_type == 'movie' else 'TV-MA'

        if media_type == 'tv':
            tv_excluded = '10763,10767'
            without_genres = f"{without_genres},{tv_excluded}" if without_genres else tv_excluded

        if without_genres:
            params['without_genres'] = str(without_genres)

        if year:
            if media_type == 'movie':
                params['primary_release_year'] = str(year)
            else:
                params['first_air_date_year'] = str(year)

        if date_gte:
            if media_type == 'movie':
                params['primary_release_date.gte'] = str(date_gte)
            else:
                params['first_air_date.gte'] = str(date_gte)

        if date_lte:
            if media_type == 'movie':
                params['primary_release_date.lte'] = str(date_lte)
            else:
                params['first_air_date.lte'] = str(date_lte)

        if air_date_gte:
            params['air_date.gte'] = str(air_date_gte)

        if air_date_lte:
            params['air_date.lte'] = str(air_date_lte)

        if min_rating:
            params['vote_average.gte'] = str(min_rating)

        if language:
            params['with_original_language'] = str(language)

        # Certification handling with cross-media normalization
        if certification:
            params['certification_country'] = 'US'
            cert_str = str(certification).strip().upper()
            if media_type == 'tv':
                if cert_str in ['R', '18+', 'TV-MA']:
                    params['certification'] = 'TV-MA'
                elif cert_str in ['PG-13', 'TV-14']:
                    params['certification'] = 'TV-14'
                elif cert_str in ['PG', 'TV-PG']:
                    params['certification'] = 'TV-PG'
                elif cert_str in ['G', 'TV-G', 'TV-Y', 'TV-Y7']:
                    params['certification'] = 'TV-G|TV-Y'
                else:
                    params['certification'] = cert_str
            else:
                if cert_str in ['TV-MA', '18+', 'R']:
                    params['certification'] = 'R'
                elif cert_str in ['TV-14', 'PG-13']:
                    params['certification'] = 'PG-13'
                elif cert_str in ['TV-PG', 'PG']:
                    params['certification'] = 'PG'
                elif cert_str in ['TV-G', 'G', 'TV-Y']:
                    params['certification'] = 'G'
                else:
                    params['certification'] = cert_str
        elif kids_only:
            params['certification_country'] = 'US'
            params['certification.lte'] = 'PG' if media_type == 'movie' else 'TV-PG'
            params['include_adult'] = 'false'

        endpoint = "/discover/movie" if media_type == 'movie' else "/discover/tv"
        return self._fetch_paginated_24(endpoint, params, page=page, media_type=media_type, kids_only=kids_only)

    def get_surprise_title(self, media_type='movie', genre_id=None, mood=None):
        import random
        results = self.discover_content(media_type=media_type, genre_id=genre_id, mood=mood, min_rating=7.0)
        if results:
            return random.choice(results[:15])
        fallback = self._get_mock_movies()[0]
        fallback['media_type'] = 'movie'
        return fallback

    def get_person(self, person_id):
        endpoint = f"/person/{person_id}"
        params = {"append_to_response": "combined_credits"}
        data = self._fetch(endpoint, params)
        if not data or 'name' not in data:
            return {
                "id": person_id,
                "name": "Featured Artist",
                "biography": "Information and filmography for this artist.",
                "profile_path": None,
                "known_for_department": "Acting",
                "combined_credits": {
                    "cast": self._get_mock_movies(),
                    "crew": [
                        {
                            "id": 550,
                            "title": "Fight Club",
                            "display_title": "Fight Club",
                            "job": "Director",
                            "department": "Directing",
                            "media_type": "movie",
                            "release_date": "1999-10-15",
                            "vote_average": 8.4,
                            "vote_count": 26000
                        }
                    ]
                }
            }
        return data

    def _get_gta_vi_special(self):
        return {
            "id": 1744462,
            "title": "Grand Theft Auto VI: An Extended Look",
            "name": "Grand Theft Auto VI: An Extended Look",
            "display_title": "Grand Theft Auto VI: An Extended Look",
            "tagline": "Welcome to Vice City. An exclusive extended cinematic showcase.",
            "overview": "See the premiere of an extended look at Grand Theft Auto VI, the next evolution in the groundbreaking Grand Theft Auto series.",
            "poster_path": "/xTZuh9ziUjIyHBWO9OvqNIPqVWe.jpg",
            "backdrop_path": "/po0uFYwWNByHQzHLCVJ6FetkN4M.jpg",
            "release_date": "2026-08-27",
            "first_air_date": "2026-08-27",
            "release_year": "2026",
            "theatrical_release_date": "2026-08-27",
            "theatrical_release_display": "Aug 27, 2026",
            "theatrical_status": "released",
            "ott_release_date": "2026-08-27",
            "ott_release_display": "Aug 27, 2026",
            "ott_platform": "YouTube / Rockstar Games",
            "ott_status": "released",
            "streaming_providers": ["YouTube"],
            "runtime": 65,
            "vote_average": 9.6,
            "vote_count": 12500,
            "age_rating": "18+",
            "media_type": "movie",
            "genres": [{"id": 28, "name": "Action"}, {"id": 80, "name": "Crime"}, {"id": 12, "name": "Adventure"}],
            "credits": {
                "cast": [
                    {"id": 1001, "name": "Lucia", "character": "Protagonist", "profile_path": None},
                    {"id": 1002, "name": "Jason", "character": "Protagonist", "profile_path": None},
                    {"id": 1003, "name": "Sam Houser", "character": "Executive Producer", "profile_path": None}
                ]
            },
            "recommendations": {
                "results": [
                    {
                        "id": 157336,
                        "title": "Interstellar",
                        "poster_path": "/gEU2QniE6E77NI6lCU6MxlNBvIx.jpg",
                        "vote_average": 8.4,
                        "release_date": "2014-11-05",
                        "age_rating": "PG-13",
                        "media_type": "movie"
                    }
                ]
            }
        }

    def _get_mock_movies(self):
        return [
            self._get_gta_vi_special(),
            {
                "id": 157336,
                "title": "Interstellar",
                "tagline": "Mankind was born on Earth. It was never meant to die here.",
                "overview": "The adventures of a group of explorers who make use of a newly discovered wormhole to surpass the limitations on human space travel and conquer the vast distances involved in an interstellar voyage.",
                "poster_path": "/gEU2QniE6E77NI6lCU6MxlNBvIx.jpg",
                "backdrop_path": "/xJHokMbljvjADYdit5fK5VQsXEG.jpg",
                "release_date": "2014-11-05",
                "theatrical_release_date": "2014-11-05",
                "theatrical_release_display": "Nov 05, 2014",
                "theatrical_status": "released",
                "digital_release_date": "2015-03-17",
                "digital_release_display": "Mar 17, 2015",
                "ott_release_date": "2015-03-31",
                "ott_release_display": "Mar 31, 2015",
                "ott_platform": "Paramount+",
                "ott_status": "released",
                "streaming_providers": ["Paramount+", "Prime Video"],
                "runtime": 169,
                "vote_average": 8.4,
                "genres": [{"id": 12, "name": "Adventure"}, {"id": 18, "name": "Drama"}, {"id": 878, "name": "Science Fiction"}]
            },
            {
                "id": 438631,
                "title": "Dune",
                "tagline": "Beyond fear, destiny awaits.",
                "overview": "Paul Atreides, a brilliant and gifted young man born into a great destiny beyond his understanding, must travel to the most dangerous planet in the universe to ensure the future of his family and his people.",
                "poster_path": "/d5NXSklXo0qyIYkgV94XAgMIckC.jpg",
                "backdrop_path": "/lzWHmYdfeFiMIY4JaMmtR7GEli3.jpg",
                "release_date": "2021-09-15",
                "theatrical_release_date": "2021-10-22",
                "theatrical_release_display": "Oct 22, 2021",
                "theatrical_status": "released",
                "digital_release_date": "2021-12-03",
                "digital_release_display": "Dec 03, 2021",
                "ott_release_date": "2021-12-03",
                "ott_release_display": "Dec 03, 2021",
                "ott_platform": "Max",
                "ott_status": "released",
                "streaming_providers": ["Max"],
                "runtime": 155,
                "vote_average": 7.8,
                "genres": [{"id": 878, "name": "Science Fiction"}, {"id": 12, "name": "Adventure"}]
            },
            {
                "id": 27205,
                "title": "Inception",
                "tagline": "Your mind is the scene of the crime.",
                "overview": "Cobb, a skilled thief who commits corporate espionage by infiltrating the subconscious of his targets, is offered a chance to regain his old life as payment for a task considered to be impossible.",
                "poster_path": "/oYuLEt3zVCKq57qu2F8dT7NIa6f.jpg",
                "backdrop_path": "/s3TBrRGB1jav7cUneYISv9NVIuu.jpg",
                "release_date": "2010-07-15",
                "theatrical_release_date": "2010-07-16",
                "theatrical_release_display": "Jul 16, 2010",
                "theatrical_status": "released",
                "digital_release_date": "2010-12-07",
                "digital_release_display": "Dec 07, 2010",
                "ott_release_date": "2010-12-07",
                "ott_release_display": "Dec 07, 2010",
                "ott_platform": "Netflix",
                "ott_status": "released",
                "streaming_providers": ["Netflix"],
                "runtime": 148,
                "vote_average": 8.4,
                "genres": [{"id": 28, "name": "Action"}, {"id": 878, "name": "Science Fiction"}, {"id": 12, "name": "Adventure"}]
            }
        ]

    def _get_mock_series(self):
        return [
            {
                "id": 1399,
                "name": "Game of Thrones",
                "tagline": "Winter Is Coming",
                "overview": "Seven noble families fight for control of the mythical land of Westeros. Friction between the houses leads to full-scale war.",
                "poster_path": "/1XS1oqL89opfnbLl8WnZY1O1uJx.jpg",
                "backdrop_path": "/2OMB0ynKlyIenMJWI2Dy9IWT4c.jpg",
                "first_air_date": "2011-04-17",
                "first_air_display": "Apr 17, 2011",
                "last_air_date": "2019-05-19",
                "last_air_display": "May 19, 2019",
                "networks_list": ["HBO"],
                "primary_platform": "HBO Max",
                "streaming_providers": ["HBO Max"],
                "status_label": "Ended",
                "status": "Ended",
                "number_of_seasons": 8,
                "number_of_episodes": 73,
                "vote_average": 8.4,
                "genres": [{"id": 10765, "name": "Sci-Fi & Fantasy"}, {"id": 18, "name": "Drama"}, {"id": 10759, "name": "Action & Adventure"}],
                "seasons": [
                    {"season_number": 1, "name": "Season 1", "episode_count": 10},
                    {"season_number": 2, "name": "Season 2", "episode_count": 10},
                    {"season_number": 3, "name": "Season 3", "episode_count": 10}
                ]
            },
            {
                "id": 66732,
                "name": "Stranger Things",
                "tagline": "Every ending has a beginning.",
                "overview": "When a young boy vanishes, a small town uncovers a mystery involving secret experiments, terrifying supernatural forces and one strange little girl.",
                "poster_path": "/49WJfeN0moxb9IPfGn8AIqMGskD.jpg",
                "backdrop_path": "/56v2KjBlU4XaOv9rVYEQypROD7P.jpg",
                "first_air_date": "2016-07-15",
                "first_air_display": "Jul 15, 2016",
                "last_air_date": "2025-12-31",
                "last_air_display": "Dec 31, 2025",
                "networks_list": ["Netflix"],
                "primary_platform": "Netflix",
                "streaming_providers": ["Netflix"],
                "status_label": "Ended",
                "status": "Ended",
                "number_of_seasons": 4,
                "number_of_episodes": 34,
                "vote_average": 8.6,
                "genres": [{"id": 18, "name": "Drama"}, {"id": 10765, "name": "Sci-Fi & Fantasy"}, {"id": 9648, "name": "Mystery"}],
                "seasons": [
                    {"season_number": 1, "name": "Season 1", "episode_count": 8},
                    {"season_number": 2, "name": "Season 2", "episode_count": 9}
                ]
            }
        ]
