import re
from django.shortcuts import render, redirect
from django.http import HttpResponse, JsonResponse
from apps.tmdb.client import TMDBClient
from apps.library.models import LibraryItem, FavoritePerson
from apps.watch.models import UserRating, WatchProgress
from .utils import annotate_episodes_air_status

def get_pagination_context(page, total_pages=500):
    try:
        current = max(1, int(page or 1))
    except (ValueError, TypeError):
        current = 1
    
    total_pages = max(1, int(total_pages or 1))
    if current > total_pages:
        current = total_pages

    if total_pages <= 1:
        return {
            'current_page': 1,
            'total_pages': 1,
            'has_prev': False,
            'prev_page': 1,
            'has_next': False,
            'next_page': 1,
            'page_numbers': [],
        }

    start_p = max(1, current - 2)
    end_p = min(total_pages, current + 2)
    page_numbers = list(range(start_p, end_p + 1))
    return {
        'current_page': current,
        'total_pages': total_pages,
        'has_prev': current > 1,
        'prev_page': current - 1,
        'has_next': current < total_pages,
        'next_page': current + 1,
        'page_numbers': page_numbers,
    }

def parse_selected_genres(request):
    raw_genres = request.GET.get('genre') or request.GET.get('genres') or ''
    return [g.strip() for g in raw_genres.replace('|', ',').split(',') if g.strip()]

def build_genre_toggle_url(request, target_gid, current_list):
    gid_str = str(target_gid)
    if gid_str in current_list:
        new_list = [g for g in current_list if g != gid_str]
    else:
        new_list = current_list + [gid_str]
    params = request.GET.copy()
    if new_list:
        params['genre'] = ','.join(new_list)
    else:
        params.pop('genre', None)
        params.pop('genres', None)
    params.pop('page', None)
    qs = params.urlencode()
    return f"{request.path}?{qs}" if qs else request.path

def build_clear_genres_url(request):
    params = request.GET.copy()
    params.pop('genre', None)
    params.pop('genres', None)
    params.pop('page', None)
    qs = params.urlencode()
    return f"{request.path}?{qs}" if qs else request.path

def build_filter_url(request, key, value):
    """
    Toggles a single-choice filter parameter (such as duration or decade).
    If the parameter is already active, clicking it toggles it off.
    Otherwise, it sets key=value and resets page.
    """
    params = request.GET.copy()
    current_val = params.get(key, '').strip().lower()
    if current_val == str(value).strip().lower():
        params.pop(key, None)
    else:
        params[key] = str(value)
    params.pop('page', None)
    qs = params.urlencode()
    return f"{request.path}?{qs}" if qs else request.path

def build_clear_filter_url(request, key):
    params = request.GET.copy()
    params.pop(key, None)
    params.pop('page', None)
    qs = params.urlencode()
    return f"{request.path}?{qs}" if qs else request.path

def build_clear_all_filters_url(request):
    params = request.GET.copy()
    cat = params.get('category')
    new_params = {}
    if cat and cat != 'popular':
        new_params['category'] = cat
    from urllib.parse import urlencode
    qs = urlencode(new_params)
    return f"{request.path}?{qs}" if qs else request.path

def get_duration_options(request, media_type='movie'):
    current_dur = request.GET.get('duration', '').strip().lower()
    if media_type == 'movie':
        options = [
            {'key': 'under_90', 'label': 'Under 90m', 'short_label': '<90m', 'hint': 'Quick bite under 1.5 hours'},
            {'key': '90_120', 'label': '90–120m', 'short_label': '90-120m', 'hint': 'Standard 1.5h to 2h feature'},
            {'key': 'over_120', 'label': '2h+', 'short_label': '2h+', 'hint': 'Epic length 2 hours or more'},
        ]
    else:
        options = [
            {'key': 'under_30', 'label': 'Under 30m', 'short_label': '<30m', 'hint': 'Quick bite episodes & sitcoms'},
            {'key': '30_60', 'label': '30–60m', 'short_label': '30-60m', 'hint': 'Standard 1-hour drama episodes'},
            {'key': 'over_60', 'label': '60m+', 'short_label': '60m+', 'hint': 'Prestige & extended episodes'},
        ]
    for opt in options:
        opt['is_active'] = (current_dur == opt['key'])
        opt['toggle_url'] = build_filter_url(request, 'duration', opt['key'])
    return options

def get_decade_options(request):
    current_dec = request.GET.get('decade', '').strip().lower()
    options = [
        {'key': '2020s', 'label': '2020s', 'hint': '2020 – Present'},
        {'key': '2010s', 'label': '2010s', 'hint': '2010 – 2019'},
        {'key': '2000s', 'label': '2000s', 'hint': '2000 – 2009'},
        {'key': '1990s', 'label': '1990s', 'hint': '1990 – 1999'},
        {'key': 'classics', 'label': 'Classics', 'hint': 'Pre-1990 releases'},
    ]
    for opt in options:
        opt['is_active'] = (current_dec == opt['key'])
        opt['toggle_url'] = build_filter_url(request, 'decade', opt['key'])
    return options

def movie_browse(request):
    client = TMDBClient()
    category = request.GET.get('category', 'popular')
    selected_genres_list = parse_selected_genres(request)
    genre_param = ','.join(selected_genres_list) if selected_genres_list else None
    explicit_sort = request.GET.get('sort')
    audience = request.GET.get('audience', 'all')
    duration = request.GET.get('duration', '').strip().lower() or None
    decade = request.GET.get('decade', '').strip().lower() or None
    page = request.GET.get('page', '1')
    kids_mode = is_kids_profile(request)

    if explicit_sort:
        sort_by = explicit_sort
    elif category == 'top_rated':
        sort_by = 'vote_average.desc'
    else:
        sort_by = 'popularity.desc'

    movies = client.get_movies_catalog(
        category=category,
        genre_id=genre_param,
        sort_by=sort_by,
        page=page,
        kids_only=kids_mode,
        audience=audience,
        duration=duration,
        decade=decade
    )
    genres = client.get_genres_list('movie')
    for g in genres:
        gid_str = str(g['id'])
        g['is_active'] = gid_str in selected_genres_list
        g['toggle_url'] = build_genre_toggle_url(request, g['id'], selected_genres_list)

    active_genres_info = [g for g in genres if g.get('is_active')]
    clear_genres_url = build_clear_genres_url(request)

    duration_options = get_duration_options(request, 'movie')
    decade_options = get_decade_options(request)
    active_duration_info = next((d for d in duration_options if d['is_active']), None)
    active_decade_info = next((d for d in decade_options if d['is_active']), None)
    clear_duration_url = build_clear_filter_url(request, 'duration')
    clear_decade_url = build_clear_filter_url(request, 'decade')
    clear_all_filters_url = build_clear_all_filters_url(request)

    user_saved_ids = set()
    if request.user.is_authenticated:
        from apps.accounts.utils import get_active_profile
        profile = get_active_profile(request)
        user_saved_ids = set(LibraryItem.objects.filter(user=request.user, profile=profile).values_list('tmdb_id', flat=True))

    pagination = get_pagination_context(page)

    response = render(request, 'catalog/movie_browse.html', {
        'movies': movies,
        'genres': genres,
        'active_genres_info': active_genres_info,
        'selected_category': category,
        'selected_genre': genre_param,
        'selected_genres': selected_genres_list,
        'clear_genres_url': clear_genres_url,
        'selected_sort': sort_by,
        'selected_audience': audience,
        'selected_duration': duration,
        'selected_decade': decade,
        'duration_options': duration_options,
        'decade_options': decade_options,
        'active_duration_info': active_duration_info,
        'active_decade_info': active_decade_info,
        'clear_duration_url': clear_duration_url,
        'clear_decade_url': clear_decade_url,
        'clear_all_filters_url': clear_all_filters_url,
        'pagination': pagination,
        'user_saved_ids': user_saved_ids
    })
    if not request.user.is_authenticated:
        response['Cache-Control'] = 'public, max-age=180, stale-while-revalidate=600'
    return response

def movie_detail(request, tmdb_id):
    try:
        raw_id = int(tmdb_id)
        if raw_id in TMDBClient.DEPRECATED_STUB_ALIASES:
            return redirect(f'/movies/{TMDBClient.DEPRECATED_STUB_ALIASES[raw_id]}/')
    except (ValueError, TypeError):
        pass

    client = TMDBClient()
    movie = client.get_movie_details(tmdb_id)
    movie['display_title'] = movie.get('title', f"Movie {tmdb_id}")

    # Check if movie is saved in user's library for active profile
    in_library = False
    user_saved_ids = set()
    profile = None
    if request.user.is_authenticated:
        from apps.accounts.utils import get_active_profile
        profile = get_active_profile(request)
        user_saved_ids = set(LibraryItem.objects.filter(user=request.user, profile=profile).values_list('tmdb_id', flat=True))
        in_library = int(tmdb_id) in user_saved_ids

    cast = []
    directors = []
    if 'credits' in movie:
        if 'cast' in movie['credits']:
            cast = movie['credits']['cast'][:16]
        if 'crew' in movie['credits']:
            directors = [c for c in movie['credits']['crew'] if c.get('job') == 'Director']

    recommendations = []
    if 'recommendations' in movie and 'results' in movie['recommendations']:
        recommendations = movie['recommendations']['results'][:10]

    # Get user's existing rating for this movie
    user_rating = 0
    is_watched = False
    if request.user.is_authenticated:
        from apps.accounts.utils import get_active_profile
        profile = get_active_profile(request)
        rating_obj = UserRating.objects.filter(
            user=request.user, profile=profile, tmdb_id=tmdb_id, media_type='movie'
        ).first()
        if rating_obj:
            user_rating = rating_obj.score
        is_watched = WatchProgress.objects.filter(
            user=request.user, profile=profile, tmdb_id=tmdb_id, media_type='movie', completed=True
        ).exists()

    # Fetch official franchise saga collection if movie belongs to a collection
    collection = None
    belongs_to = movie.get('belongs_to_collection')
    if belongs_to and isinstance(belongs_to, dict) and belongs_to.get('id'):
        collection = client.get_collection(belongs_to.get('id'))
        if collection and 'parts' in collection:
            curr_id = int(tmdb_id)
            curr_order = None
            part_ids = [p['id'] for p in collection['parts'] if p.get('id')]

            # Query watched, saved, and rated for active profile
            watched_part_ids = set()
            saved_part_ids = set()
            user_ratings_dict = {}
            if request.user.is_authenticated and profile:
                watched_part_ids = set(WatchProgress.objects.filter(
                    user=request.user, profile=profile, tmdb_id__in=part_ids, media_type='movie', completed=True
                ).values_list('tmdb_id', flat=True))
                saved_part_ids = set(LibraryItem.objects.filter(
                    user=request.user, profile=profile, tmdb_id__in=part_ids, media_type='movie'
                ).values_list('tmdb_id', flat=True))
                user_ratings_dict = dict(UserRating.objects.filter(
                    user=request.user, profile=profile, tmdb_id__in=part_ids, media_type='movie'
                ).values_list('tmdb_id', 'score'))

            watched_count = len(watched_part_ids)
            total_count = len(part_ids)
            is_all_watched = (watched_count == total_count and total_count > 0)
            is_all_saved = (len(saved_part_ids) == total_count and total_count > 0)
            collection_ratings = [user_ratings_dict[pid] for pid in part_ids if pid in user_ratings_dict]
            avg_float = round(sum(collection_ratings) / len(collection_ratings), 1) if collection_ratings else 0
            avg_score = int(round(avg_float)) if collection_ratings else 0
            is_mixed = len(set(collection_ratings)) > 1
            avg_display = f"{avg_float:.1f}" if is_mixed else str(avg_score)

            collection['watched_count'] = watched_count
            collection['total_count'] = total_count
            collection['is_all_watched'] = is_all_watched
            collection['is_all_saved'] = is_all_saved
            collection['completion_percent'] = int((watched_count / total_count) * 100) if total_count > 0 else 0
            collection['collection_score'] = avg_score
            collection['collection_avg_display'] = avg_display
            collection['collection_is_mixed'] = is_mixed
            collection['movie_ids_str'] = ','.join(str(pid) for pid in part_ids)

            for part in collection['parts']:
                pid = part.get('id')
                part['is_watched'] = pid in watched_part_ids
                part['in_library'] = pid in saved_part_ids
                part['user_rating'] = user_ratings_dict.get(pid, 0)
                if pid == curr_id:
                    part['is_current'] = True
                    curr_order = part.get('franchise_order', 1)
                else:
                    part['is_current'] = False
            
            collection['current_chapter_num'] = curr_order or 1
            for part in collection['parts']:
                p_order = part.get('franchise_order', 1)
                if part['is_current']:
                    part['saga_relation'] = 'Now Viewing'
                elif curr_order and p_order < curr_order:
                    part['saga_relation'] = 'Prequel'
                elif curr_order and p_order > curr_order:
                    part['saga_relation'] = 'Sequel'
                else:
                    part['saga_relation'] = f"Chapter {p_order}"

    return render(request, 'catalog/movie_detail.html', {
        'movie': movie,
        'in_library': in_library,
        'user_saved_ids': user_saved_ids,
        'cast': cast,
        'directors': directors,
        'recommendations': recommendations,
        'collection': collection,
        'user_rating': user_rating,
        'is_watched': is_watched,
        'trailer_key': movie.get('trailer_key'),
        'star_range': [1, 2, 3, 4, 5],
    })

def series_browse(request):
    client = TMDBClient()
    category = request.GET.get('category', 'popular')
    selected_genres_list = parse_selected_genres(request)
    genre_param = ','.join(selected_genres_list) if selected_genres_list else None
    explicit_sort = request.GET.get('sort')
    audience = request.GET.get('audience', 'all')
    duration = request.GET.get('duration', '').strip().lower() or None
    decade = request.GET.get('decade', '').strip().lower() or None
    page = request.GET.get('page', '1')
    kids_mode = is_kids_profile(request)

    if explicit_sort:
        sort_by = explicit_sort
    elif category == 'top_rated':
        sort_by = 'vote_average.desc'
    else:
        sort_by = 'popularity.desc'

    series_list = client.get_series_catalog(
        category=category,
        genre_id=genre_param,
        sort_by=sort_by,
        page=page,
        kids_only=kids_mode,
        audience=audience,
        duration=duration,
        decade=decade
    )
    genres = client.get_genres_list('tv')
    for g in genres:
        gid_str = str(g['id'])
        g['is_active'] = gid_str in selected_genres_list
        g['toggle_url'] = build_genre_toggle_url(request, g['id'], selected_genres_list)

    active_genres_info = [g for g in genres if g.get('is_active')]
    clear_genres_url = build_clear_genres_url(request)

    duration_options = get_duration_options(request, 'tv')
    decade_options = get_decade_options(request)
    active_duration_info = next((d for d in duration_options if d['is_active']), None)
    active_decade_info = next((d for d in decade_options if d['is_active']), None)
    clear_duration_url = build_clear_filter_url(request, 'duration')
    clear_decade_url = build_clear_filter_url(request, 'decade')
    clear_all_filters_url = build_clear_all_filters_url(request)

    user_saved_ids = set()
    if request.user.is_authenticated:
        from apps.accounts.utils import get_active_profile
        profile = get_active_profile(request)
        user_saved_ids = set(LibraryItem.objects.filter(user=request.user, profile=profile).values_list('tmdb_id', flat=True))

    pagination = get_pagination_context(page)

    response = render(request, 'catalog/series_browse.html', {
        'series_list': series_list,
        'genres': genres,
        'active_genres_info': active_genres_info,
        'selected_category': category,
        'selected_genre': genre_param,
        'selected_genres': selected_genres_list,
        'clear_genres_url': clear_genres_url,
        'selected_sort': sort_by,
        'selected_audience': audience,
        'selected_duration': duration,
        'selected_decade': decade,
        'duration_options': duration_options,
        'decade_options': decade_options,
        'active_duration_info': active_duration_info,
        'active_decade_info': active_decade_info,
        'clear_duration_url': clear_duration_url,
        'clear_decade_url': clear_decade_url,
        'clear_all_filters_url': clear_all_filters_url,
        'pagination': pagination,
        'user_saved_ids': user_saved_ids
    })
    if not request.user.is_authenticated:
        response['Cache-Control'] = 'public, max-age=180, stale-while-revalidate=600'
    return response


def format_season_runtime(minutes: int) -> str:
    """Format total minutes into human-readable duration (e.g. '6h 38m')."""
    if not minutes:
        return ""
    hrs = minutes // 60
    mins = minutes % 60
    if hrs > 0 and mins > 0:
        return f"{hrs}h {mins}m"
    elif hrs > 0:
        return f"{hrs} hrs"
    return f"{mins}m"


def get_series_season_partitions(series: dict, chunk_size: int = 100) -> list:
    """
    Extracts and organizes seasons for a TV series.
    For standard series (e.g. Breaking Bad, Stranger Things), returns the official TMDB seasons.
    For mega-seasons (e.g. Taarak Mehta Ka Ooltah Chashmah, daily soaps, or continuous anime where
    a single season has > 100 episodes), automatically partitions the massive episode catalog into
    clean, manageable seasons/volumes of 100 episodes (matching SonyLIV/official platform streaming seasons).
    """
    raw_seasons = [s for s in series.get('seasons', []) if s.get('season_number', 0) > 0]
    if not raw_seasons:
        num_seasons = series.get('number_of_seasons', 1) or 1
        return [{
            'partition_id': i,
            'season_number': i,
            'tmdb_season_number': i,
            'name': f"Season {i}",
            'range_label': '',
            'start_episode': 1,
            'end_episode': 10,
            'episode_count': 10,
            'is_chunked': False,
        } for i in range(1, num_seasons + 1)]

    # Case 1: Exactly 1 season with > 100 episodes (e.g. Taarak Mehta Ka Ooltah Chashmah with 4,800+ episodes)
    if len(raw_seasons) == 1 and raw_seasons[0].get('episode_count', 0) > chunk_size:
        s0 = raw_seasons[0]
        total_eps = s0.get('episode_count', 0)
        tmdb_s = s0.get('season_number', 1)
        partitions = []
        part_idx = 1
        for start_ep in range(1, total_eps + 1, chunk_size):
            end_ep = min(start_ep + chunk_size - 1, total_eps)
            count = end_ep - start_ep + 1
            partitions.append({
                'partition_id': part_idx,
                'season_number': part_idx,
                'tmdb_season_number': tmdb_s,
                'name': f"Season {part_idx}",
                'range_label': f"Eps {start_ep}–{end_ep}",
                'start_episode': start_ep,
                'end_episode': end_ep,
                'episode_count': count,
                'is_chunked': True,
                'poster_path': s0.get('poster_path', ''),
            })
            part_idx += 1
        return partitions

    # Case 2: General series (standard seasons or multi-season shows)
    partitions = []
    for s in raw_seasons:
        s_num = s.get('season_number', 1)
        ep_count = s.get('episode_count', 0)
        if ep_count > chunk_size:
            part_idx = 1
            for start_ep in range(1, ep_count + 1, chunk_size):
                end_ep = min(start_ep + chunk_size - 1, ep_count)
                count = end_ep - start_ep + 1
                pid = int(f"{s_num}{part_idx:02d}")
                partitions.append({
                    'partition_id': pid,
                    'season_number': s_num,
                    'tmdb_season_number': s_num,
                    'name': f"Season {s_num} (Part {part_idx})",
                    'range_label': f"Eps {start_ep}–{end_ep}",
                    'start_episode': start_ep,
                    'end_episode': end_ep,
                    'episode_count': count,
                    'is_chunked': True,
                    'poster_path': s.get('poster_path', ''),
                })
                part_idx += 1
        else:
            partitions.append({
                'partition_id': s_num,
                'season_number': s_num,
                'tmdb_season_number': s_num,
                'name': s.get('name') or f"Season {s_num}",
                'range_label': '',
                'start_episode': 1,
                'end_episode': ep_count,
                'episode_count': ep_count,
                'is_chunked': False,
                'poster_path': s.get('poster_path', ''),
            })

    return partitions


def series_detail(request, tmdb_id):
    client = TMDBClient()
    series = client.get_tv_details(tmdb_id)
    series['display_title'] = series.get('name', f"Series {tmdb_id}")

    in_library = False
    profile = None
    if request.user.is_authenticated:
        from apps.accounts.utils import get_active_profile
        profile = get_active_profile(request)
        in_library = LibraryItem.objects.filter(
            user=request.user,
            profile=profile,
            tmdb_id=tmdb_id,
            media_type='tv'
        ).exists()

    cast = []
    creators = series.get('created_by', [])
    if 'credits' in series and 'cast' in series['credits']:
        cast = series['credits']['cast'][:16]

    # Partition seasons (breaks mega-seasons like TMKOC into clean 100-episode seasons)
    seasons = get_series_season_partitions(series)
    avg_runtime = series.get('episode_run_time', [45])[0] if series.get('episode_run_time') else 45

    # Cache TMDB season data in a dict to avoid redundant fetches
    loaded_tmdb_seasons = {}
    for s in seasons:
        tmdb_s = s.get('tmdb_season_number', 1)
        if tmdb_s not in loaded_tmdb_seasons:
            loaded_tmdb_seasons[tmdb_s] = client.get_tv_season(tmdb_id, tmdb_s).get('episodes', [])
        
        all_s_eps = loaded_tmdb_seasons[tmdb_s]
        if s.get('is_chunked'):
            start_i = s['start_episode'] - 1
            end_i = s['end_episode']
            part_eps = all_s_eps[start_i:end_i]
        else:
            part_eps = all_s_eps

        if part_eps:
            s['episode_count'] = len(part_eps)

        s_total_mins = sum(e.get('runtime') or avg_runtime for e in part_eps)
        if not s_total_mins and s.get('episode_count'):
            s_total_mins = s.get('episode_count', 0) * avg_runtime

        s['total_minutes'] = s_total_mins
        s['total_hours_formatted'] = format_season_runtime(s_total_mins)
        s['total_hours_decimal'] = f"{round(s_total_mins / 60.0, 1)} hrs" if s_total_mins else ""

    # Compute season-wise watch time if user is logged in
    if request.user.is_authenticated:
        from apps.watch.models import WatchProgress
        user_progress = WatchProgress.objects.filter(
            user=request.user,
            profile=profile,
            tmdb_id=tmdb_id,
            media_type='tv'
        )
        season_stats = {}
        for p in user_progress:
            s_num = p.season or 1
            if s_num not in season_stats:
                season_stats[s_num] = 0
            season_stats[s_num] += p.position_seconds

        for s in seasons:
            s_num = s.get('season_number', 1)
            sec = season_stats.get(s_num, 0)
            if sec >= 3600:
                s['play_time_formatted'] = f"{round(sec / 3600.0, 1)} hrs"
            elif sec >= 60:
                s['play_time_formatted'] = f"{int(sec // 60)} mins"
            elif sec > 0:
                s['play_time_formatted'] = f"{int(sec)}s"
            else:
                s['play_time_formatted'] = None

    initial_partition = seasons[0] if seasons else None
    initial_season_num = initial_partition['partition_id'] if initial_partition else 1
    tmdb_initial_s = initial_partition.get('tmdb_season_number', 1) if initial_partition else 1

    all_init_eps = loaded_tmdb_seasons.get(tmdb_initial_s, [])
    if initial_partition and initial_partition.get('is_chunked'):
        raw_episodes = all_init_eps[initial_partition['start_episode'] - 1 : initial_partition['end_episode']]
    else:
        raw_episodes = all_init_eps

    init_season_air_date = initial_partition.get('air_date') if initial_partition else None
    episodes, aired_count, upcoming_count = annotate_episodes_air_status(
        raw_episodes,
        season_air_date=init_season_air_date,
        series_status=series.get('status'),
    )

    first_ep_upcoming = bool(episodes) and episodes[0].get('is_upcoming') and aired_count == 0
    series_premiere_display = episodes[0].get('air_date_display') if first_ep_upcoming else ''

    initial_season_runtime = initial_partition.get('total_hours_formatted', '') if initial_partition else ''
    initial_season_decimal = initial_partition.get('total_hours_decimal', '') if initial_partition else ''

    # Get user's existing rating for this series
    user_rating = 0
    is_watched = False
    if request.user.is_authenticated:
        rating_obj = UserRating.objects.filter(
            user=request.user, profile=profile, tmdb_id=tmdb_id, media_type='tv'
        ).first()
        if rating_obj:
            user_rating = rating_obj.score
        is_watched = WatchProgress.objects.filter(
            user=request.user, profile=profile, tmdb_id=tmdb_id, media_type='tv', completed=True
        ).exists()

    recommendations = []
    if 'recommendations' in series and 'results' in series['recommendations']:
        recommendations = series['recommendations']['results'][:10]

    return render(request, 'catalog/series_detail.html', {
        'series': series,
        'series_backdrop': series.get('backdrop_path') or series.get('poster_path') or '',
        'in_library': in_library,
        'cast': cast,
        'creators': creators,
        'seasons': seasons,
        'current_season': initial_season_num,
        'current_partition': initial_partition,
        'episodes': episodes,
        'aired_count': aired_count,
        'upcoming_count': upcoming_count,
        'first_ep_upcoming': first_ep_upcoming,
        'series_premiere_display': series_premiere_display,
        'initial_season_runtime': initial_season_runtime,
        'initial_season_decimal': initial_season_decimal,
        'recommendations': recommendations,
        'user_rating': user_rating,
        'is_watched': is_watched,
        'trailer_key': series.get('trailer_key'),
        'star_range': [1, 2, 3, 4, 5],
    })


def trailer_api(request, media_type, tmdb_id):
    """API endpoint to dynamically fetch the official YouTube trailer key for any title."""
    client = TMDBClient()
    trailer_key = client.get_official_trailer(tmdb_id, media_type)
    return JsonResponse({'trailer_key': trailer_key, 'tmdb_id': tmdb_id, 'media_type': media_type})


def spotlight_meta_api(request, media_type, tmdb_id):
    """Lightweight JSON metadata for Spotlight preview pane: top cast, genres, runtime, library & watched state."""
    norm_type = 'tv' if media_type in ('tv', 'series') else 'movie'
    client = TMDBClient()
    details = client.get_tv_details(tmdb_id) if norm_type == 'tv' else client.get_movie_details(tmdb_id)
    if not details:
        return JsonResponse({'top_cast': [], 'genres': [], 'runtime_label': '', 'in_library': False, 'is_watched': False})

    raw_cast = (details.get('credits') or {}).get('cast') or []
    top_cast = [
        {
            'id': c.get('id'),
            'name': c.get('name', ''),
            'character': c.get('character', ''),
            'profile_path': c.get('profile_path') or '',
        }
        for c in raw_cast[:4]
        if c.get('id') and c.get('name')
    ]

    genres = [g.get('name') for g in (details.get('genres') or [])[:3] if g.get('name')]

    runtime_label = ''
    if norm_type == 'movie':
        mins = details.get('runtime') or 0
        if mins:
            h, m = divmod(int(mins), 60)
            runtime_label = f"{h}h {m}m" if h else f"{m}m"
    else:
        seasons_count = details.get('number_of_seasons') or 0
        if seasons_count:
            runtime_label = f"{seasons_count} Season{'s' if seasons_count != 1 else ''}"

    in_library = False
    is_watched = False
    if request.user.is_authenticated:
        from apps.accounts.utils import get_active_profile
        profile = get_active_profile(request)
        in_library = LibraryItem.objects.filter(
            user=request.user, profile=profile, tmdb_id=tmdb_id, media_type=norm_type
        ).exists()
        is_watched = WatchProgress.objects.filter(
            user=request.user, profile=profile, tmdb_id=tmdb_id, media_type=norm_type, completed=True
        ).exists()
    else:
        guest_progress = request.session.get('guest_watch_progress', {})
        key = f"{norm_type}:{tmdb_id}"
        if isinstance(guest_progress.get(key), dict) and guest_progress[key].get('completed'):
            is_watched = True

    return JsonResponse({
        'tmdb_id': int(tmdb_id),
        'media_type': norm_type,
        'top_cast': top_cast,
        'genres': genres,
        'runtime_label': runtime_label,
        'trailer_key': details.get('trailer_key') or '',
        'in_library': in_library,
        'is_watched': is_watched,
    })


def season_episodes(request, tmdb_id, season_number):
    client = TMDBClient()
    series = client.get_tv_details(tmdb_id)
    seasons = get_series_season_partitions(series)

    target_partition = None
    target_num = int(season_number) if str(season_number).isdigit() else 1
    for s in seasons:
        if s.get('partition_id') == target_num:
            target_partition = s
            break

    if not target_partition:
        for s in seasons:
            if s.get('season_number') == target_num:
                target_partition = s
                break

    if not target_partition and seasons:
        target_partition = seasons[0]

    if target_partition:
        real_tmdb_s = target_partition.get('tmdb_season_number', 1)
        season_data = client.get_tv_season(tmdb_id, real_tmdb_s)
        all_eps = season_data.get('episodes', [])

        if target_partition.get('is_chunked'):
            start_i = target_partition['start_episode'] - 1
            end_i = target_partition['end_episode']
            raw_episodes = all_eps[start_i:end_i]
        else:
            raw_episodes = all_eps

        disp_season_num = target_partition['partition_id']
        season_air_date = target_partition.get('air_date') or season_data.get('air_date')
    else:
        disp_season_num = target_num
        season_data = client.get_tv_season(tmdb_id, disp_season_num)
        raw_episodes = season_data.get('episodes', [])
        season_air_date = season_data.get('air_date')

    episodes, aired_count, upcoming_count = annotate_episodes_air_status(
        raw_episodes,
        season_air_date=season_air_date,
        series_status=series.get('status'),
    )

    avg_runtime = series.get('episode_run_time', [45])[0] if series.get('episode_run_time') else 45
    total_mins = sum(ep.get('runtime') or avg_runtime for ep in episodes)
    total_formatted = format_season_runtime(total_mins)

    return render(request, 'catalog/partials/episode_list.html', {
        'tmdb_id': tmdb_id,
        'series_backdrop': series.get('backdrop_path') or series.get('poster_path') or '',
        'season_number': disp_season_num,
        'partition': target_partition,
        'episodes': episodes,
        'aired_count': aired_count,
        'upcoming_count': upcoming_count,
        'season_total_runtime': total_formatted,
        'season_total_hours_decimal': f"{round(total_mins / 60.0, 1)} hrs" if total_mins else "",
        'season_total_minutes': total_mins,
    })

KNOWN_RATINGS = {'G', 'PG', 'PG-13', 'R', 'NC-17', '18+', 'TV-MA', 'TV-14', 'TV-PG', 'TV-G', 'TV-Y7', 'TV-Y'}

def parse_search_query(raw_q, explicit_rating=None):
    raw_q = (raw_q or '').strip()
    rating = (explicit_rating or '').strip().upper()
    clean_q = raw_q

    # Check for formats like "rating:PG-13", "cert:R", "t=rating", "rating=R", "cert=PG-13", "rate:18+", "t=R"
    match = re.search(r'(?:rating|cert|rate|t)[=:]([a-zA-Z0-9\-+]+)', clean_q, re.IGNORECASE)
    if match:
        found_rating = match.group(1).upper()
        if found_rating in KNOWN_RATINGS or found_rating in ['R', 'PG13', 'TVMA', 'TV14', 'PG', 'G', '18+']:
            if found_rating == 'PG13': found_rating = 'PG-13'
            elif found_rating == 'TVMA': found_rating = 'TV-MA'
            elif found_rating == 'TV14': found_rating = 'TV-14'
            rating = found_rating
        clean_q = re.sub(r'(?:rating|cert|rate|t)[=:][a-zA-Z0-9\-+]+', '', clean_q, flags=re.IGNORECASE).strip()

    # Check if query itself is an age rating (e.g. "PG-13", "R", "TV-MA", "18+", "PG", "G")
    upper_q = clean_q.upper()
    if upper_q in KNOWN_RATINGS or upper_q in ['PG13', 'TVMA', 'TV14', 'R-RATED', 'ADULT']:
        if upper_q in ['PG13', 'PG-13']: rating = 'PG-13'
        elif upper_q in ['TVMA', 'TV-MA']: rating = 'TV-MA'
        elif upper_q in ['TV14', 'TV-14']: rating = 'TV-14'
        elif upper_q in ['R', 'R-RATED']: rating = 'R'
        elif upper_q in ['18+', 'ADULT']: rating = '18+'
        elif upper_q in ['PG', 'G', 'NC-17', 'TV-PG', 'TV-G', 'TV-Y7', 'TV-Y']: rating = upper_q
        clean_q = ''
    elif not rating and len(clean_q.split()) > 1:
        # Check if the last word in a multi-word search is a rating code (e.g. "Batman PG-13", "Deadpool R")
        words = clean_q.split()
        last_word = words[-1].upper()
        if last_word in KNOWN_RATINGS:
            rating = last_word
            clean_q = " ".join(words[:-1]).strip()

    return clean_q, rating

def search_suggest(request):
    raw_q = request.GET.get('q', '').strip()
    explicit_rating = request.GET.get('rating') or request.GET.get('cert')
    clean_q, rating_filter = parse_search_query(raw_q, explicit_rating)

    client = TMDBClient()
    
    if clean_q and len(clean_q) >= 2:
        categorized = client.search_categorized(clean_q)
        if rating_filter:
            categorized['movies'] = [m for m in categorized['movies'] if m.get('age_rating', '').upper() == rating_filter or rating_filter in m.get('age_rating', '').upper()]
            categorized['series'] = [s for s in categorized['series'] if s.get('age_rating', '').upper() == rating_filter or rating_filter in s.get('age_rating', '').upper()]
    elif rating_filter:
        movies = client.discover_content(media_type='movie', certification=rating_filter)[:4]
        series = client.discover_content(media_type='tv', certification=rating_filter)[:4]
        categorized = {'movies': movies, 'series': series, 'people': []}
    else:
        categorized = {'movies': [], 'series': [], 'people': []}

    return render(request, 'catalog/partials/search_suggestions.html', {
        'categorized': categorized,
        'movies': categorized['movies'][:4],
        'series': categorized['series'][:4],
        'people': categorized['people'][:3],
        'has_results': bool(categorized['movies'] or categorized['series'] or categorized['people']),
        'query': raw_q,
    })

def search_results(request):
    raw_q = request.GET.get('q', '').strip()
    page = request.GET.get('page', '1')
    explicit_rating = request.GET.get('rating') or request.GET.get('cert')
    clean_q, rating_filter = parse_search_query(raw_q, explicit_rating)

    client = TMDBClient()
    results = []

    try:
        p_num = max(1, int(page))
    except (ValueError, TypeError):
        p_num = 1

    total_pages = 1

    if clean_q:
        search_data = client.search_multi_paginated(clean_q, page=p_num)
        results = search_data['results']
        total_pages = search_data.get('total_pages', 1)

        if rating_filter:
            results = [r for r in results if r.get('age_rating', '').upper() == rating_filter or rating_filter in r.get('age_rating', '').upper()]
            total_pages = 1 if len(results) < 20 else total_pages
    elif rating_filter:
        movie_results = client.discover_content(media_type='movie', certification=rating_filter, page=p_num)
        tv_results = client.discover_content(media_type='tv', certification=rating_filter, page=p_num)
        results = movie_results + tv_results
        total_pages = 1 if len(results) < 20 else 5

    user_saved_ids = set()
    if request.user.is_authenticated:
        from apps.accounts.utils import get_active_profile
        profile = get_active_profile(request)
        user_saved_ids = set(LibraryItem.objects.filter(user=request.user, profile=profile).values_list('tmdb_id', flat=True))

    pagination = get_pagination_context(page, total_pages=total_pages)

    return render(request, 'catalog/search_results.html', {
        'results': results,
        'query': raw_q,
        'clean_query': clean_q,
        'selected_rating': rating_filter,
        'pagination': pagination,
        'user_saved_ids': user_saved_ids,
    })

def is_kids_profile(request):
    if not request.user.is_authenticated:
        return False
    from apps.accounts.utils import get_active_profile
    p = get_active_profile(request)
    return bool(p and p.is_kids)

def discover(request):
    client = TMDBClient()
    media_type = request.GET.get('type', 'movie')
    if media_type not in ['movie', 'tv']:
        media_type = 'movie'
    genre_id = request.GET.get('genre')
    year = request.GET.get('year')
    min_rating = request.GET.get('rating')
    mood = request.GET.get('mood')
    language = request.GET.get('language')
    certification = request.GET.get('certification')
    sort_by = request.GET.get('sort', 'popularity.desc')
    page = request.GET.get('page', '1')
    kids_mode = is_kids_profile(request)

    results = client.discover_content(
        media_type=media_type,
        genre_id=genre_id,
        year=year,
        min_rating=min_rating,
        mood=mood,
        language=language,
        certification=certification,
        kids_only=kids_mode,
        sort_by=sort_by,
        page=page
    )

    genres = client.get_genres_list(media_type)
    user_saved_ids = set()
    if request.user.is_authenticated:
        from apps.accounts.utils import get_active_profile
        profile = get_active_profile(request)
        user_saved_ids = set(LibraryItem.objects.filter(user=request.user, profile=profile).values_list('tmdb_id', flat=True))

    total_pages = 1 if len(results) < 24 and str(page).strip() in ['1', ''] else 500
    pagination = get_pagination_context(page, total_pages=total_pages)

    return render(request, 'catalog/discover.html', {
        'results': results,
        'genres': genres,
        'media_type': media_type,
        'selected_genre': genre_id,
        'selected_year': year,
        'selected_rating': min_rating,
        'selected_mood': mood,
        'selected_language': language,
        'selected_certification': certification,
        'selected_sort': sort_by,
        'is_kids_mode': kids_mode,
        'user_saved_ids': user_saved_ids,
        'pagination': pagination,
    })

def surprise_me(request):
    from django.shortcuts import redirect
    client = TMDBClient()
    media_type = request.GET.get('type', 'movie')
    genre_id = request.GET.get('genre')
    mood = request.GET.get('mood')
    pick = client.get_surprise_title(media_type=media_type, genre_id=genre_id, mood=mood)
    
    if pick.get('media_type') == 'tv':
        return redirect(f"/series/{pick['id']}/")
    return redirect(f"/movies/{pick['id']}/")

def genres_view(request):
    client = TMDBClient()
    active_type = request.GET.get('type', 'movie')
    if active_type not in ['movie', 'tv']:
        active_type = 'movie'
    movie_genres = client.get_genres_list('movie')
    tv_genres = client.get_genres_list('tv')
    return render(request, 'catalog/genres.html', {
        'movie_genres': movie_genres,
        'tv_genres': tv_genres,
        'active_type': active_type,
        'genres': movie_genres if active_type == 'movie' else tv_genres,
    })

def person_detail(request, person_id):
    client = TMDBClient()
    person = client.get_person(person_id)
    combined = person.get('combined_credits', {})
    raw_cast = combined.get('cast', []) or []
    raw_crew = combined.get('crew', []) or []

    # Get active filter parameters
    selected_role = request.GET.get('role', 'all').lower().strip()
    selected_type = request.GET.get('type', 'all').lower().strip()
    selected_sort = request.GET.get('sort', 'popularity').lower().strip()
    search_query = request.GET.get('q', '').strip()

    # User saved IDs and watch progress for active profile or guest
    user_saved_ids = set()
    user_watched_ids = set()
    is_favorite = False
    if request.user.is_authenticated:
        from apps.accounts.utils import get_active_profile
        profile = get_active_profile(request)
        user_saved_ids = set(LibraryItem.objects.filter(user=request.user, profile=profile).values_list('tmdb_id', flat=True))
        is_favorite = FavoritePerson.objects.filter(user=request.user, profile=profile, person_id=person_id).exists()
        user_watched_ids = set(WatchProgress.objects.filter(
            user=request.user, profile=profile, completed=True
        ).values_list('tmdb_id', flat=True))
    else:
        guest_progress = request.session.get('guest_watch_progress', {})
        for k, v in guest_progress.items():
            if isinstance(v, dict) and (v.get('completed') or v.get('position_seconds', 0) > 300):
                try:
                    user_watched_ids.add(int(v.get('tmdb_id') or k.split(':')[-1]))
                except (ValueError, TypeError):
                    pass

    # Process cast credits
    processed_cast = []
    for c in raw_cast:
        if not c.get('id'):
            continue
        c_copy = dict(c)
        c_copy['credit_type'] = 'cast'
        c_copy['character'] = c.get('character', '').strip()
        c_copy['job'] = 'Actor'
        c_copy['department'] = 'Acting'
        c_copy['display_title'] = c.get('title') or c.get('name') or 'Unknown Title'
        c_copy['title'] = c_copy['display_title']
        c_copy['name'] = c_copy['display_title']
        c_copy['media_type'] = c.get('media_type', 'movie')
        c_copy['release_date'] = c.get('release_date') or c.get('first_air_date') or ''
        c_copy['release_year'] = c_copy['release_date'][:4]
        c_copy['vote_average'] = c.get('vote_average') or 0.0
        c_copy['vote_count'] = c.get('vote_count') or 0
        c_copy['is_watched'] = c['id'] in user_watched_ids
        c_copy['in_library'] = c['id'] in user_saved_ids
        client._attach_age_rating(c_copy, c_copy['media_type'])
        c_copy['role_badge'] = f"as {c_copy['character']}" if c_copy['character'] else "Acting"
        processed_cast.append(c_copy)

    # Process crew credits
    processed_crew = []
    for c in raw_crew:
        if not c.get('id'):
            continue
        c_copy = dict(c)
        c_copy['credit_type'] = 'crew'
        c_copy['character'] = ''
        c_copy['job'] = c.get('job', '').strip() or 'Crew'
        c_copy['department'] = c.get('department', '').strip() or 'Production'
        c_copy['display_title'] = c.get('title') or c.get('name') or 'Unknown Title'
        c_copy['title'] = c_copy['display_title']
        c_copy['name'] = c_copy['display_title']
        c_copy['media_type'] = c.get('media_type', 'movie')
        c_copy['release_date'] = c.get('release_date') or c.get('first_air_date') or ''
        c_copy['release_year'] = c_copy['release_date'][:4]
        c_copy['vote_average'] = c.get('vote_average') or 0.0
        c_copy['vote_count'] = c.get('vote_count') or 0
        c_copy['is_watched'] = c['id'] in user_watched_ids
        c_copy['in_library'] = c['id'] in user_saved_ids
        client._attach_age_rating(c_copy, c_copy['media_type'])
        c_copy['role_badge'] = c_copy['job']
        processed_crew.append(c_copy)

    # 1. Quick-Filter Rail: Directed Works
    directed_dict = {}
    for c in processed_crew:
        if c['job'].lower() == 'director' or c['department'].lower() == 'directing':
            cid = (c['id'], c['media_type'])
            if cid not in directed_dict or c.get('popularity', 0) > directed_dict[cid].get('popularity', 0):
                directed_dict[cid] = c
    directed_rail = sorted(directed_dict.values(), key=lambda x: (x.get('vote_count', 0), x.get('popularity', 0)), reverse=True)[:18]

    # 2. Quick-Filter Rail: Starring & Acting Roles
    acting_dict = {}
    for c in processed_cast:
        cid = (c['id'], c['media_type'])
        if cid not in acting_dict or c.get('popularity', 0) > acting_dict[cid].get('popularity', 0):
            acting_dict[cid] = c
    acting_rail = sorted(acting_dict.values(), key=lambda x: (x.get('vote_count', 0), x.get('popularity', 0)), reverse=True)[:18]

    # 3. Quick-Filter Rail: Writing & Producing Roles
    production_dict = {}
    for c in processed_crew:
        if c['department'].lower() in ['writing', 'production'] and c['job'].lower() != 'director':
            cid = (c['id'], c['media_type'])
            if cid not in production_dict or c.get('popularity', 0) > production_dict[cid].get('popularity', 0):
                production_dict[cid] = c
    production_rail = sorted(production_dict.values(), key=lambda x: (x.get('vote_count', 0), x.get('popularity', 0)), reverse=True)[:18]

    # Build Complete Deduplicated Filmography with merged roles
    merged_items = {}
    for c in (processed_crew + processed_cast):
        cid = (c['id'], c['media_type'])
        if cid not in merged_items:
            item = dict(c)
            item['roles'] = [c['role_badge']]
            item['departments'] = {c['department'].lower()}
            item['is_director'] = (c['job'].lower() == 'director' or c['department'].lower() == 'directing')
            item['is_actor'] = (c['credit_type'] == 'cast')
            item['is_writer_producer'] = (c['department'].lower() in ['writing', 'production'])
            merged_items[cid] = item
        else:
            item = merged_items[cid]
            if c['role_badge'] not in item['roles']:
                item['roles'].append(c['role_badge'])
            item['departments'].add(c['department'].lower())
            if c['job'].lower() == 'director' or c['department'].lower() == 'directing':
                item['is_director'] = True
            if c['credit_type'] == 'cast':
                item['is_actor'] = True
            if c['department'].lower() in ['writing', 'production']:
                item['is_writer_producer'] = True
            if c.get('vote_count', 0) > item.get('vote_count', 0):
                item['vote_count'] = c['vote_count']
                item['vote_average'] = c['vote_average']
                item['popularity'] = c.get('popularity', 0)

    for item in merged_items.values():
        item['role_summary'] = ' • '.join(item['roles'])

    all_credits = list(merged_items.values())

    # Calculate Counts for Quick Filter Badges
    counts = {
        'all': len(all_credits),
        'acting': sum(1 for x in all_credits if x['is_actor']),
        'directing': sum(1 for x in all_credits if x['is_director']),
        'production': sum(1 for x in all_credits if x['is_writer_producer']),
        'movies': sum(1 for x in all_credits if x['media_type'] == 'movie'),
        'tv': sum(1 for x in all_credits if x['media_type'] == 'tv'),
    }

    # Filter by role
    filtered_credits = all_credits
    if selected_role == 'acting':
        filtered_credits = [x for x in filtered_credits if x['is_actor']]
    elif selected_role == 'directing':
        filtered_credits = [x for x in filtered_credits if x['is_director']]
    elif selected_role == 'production':
        filtered_credits = [x for x in filtered_credits if x['is_writer_producer']]

    # Filter by media type
    if selected_type == 'movie':
        filtered_credits = [x for x in filtered_credits if x['media_type'] == 'movie']
    elif selected_type == 'tv':
        filtered_credits = [x for x in filtered_credits if x['media_type'] == 'tv']

    # Filter by search query
    if search_query:
        q_lower = search_query.lower()
        filtered_credits = [
            x for x in filtered_credits
            if q_lower in x.get('display_title', '').lower()
            or q_lower in x.get('character', '').lower()
            or any(q_lower in r.lower() for r in x.get('roles', []))
        ]

    # Sort filtered credits
    if selected_sort == 'newest':
        filtered_credits.sort(key=lambda x: x.get('release_date') or '0000-00-00', reverse=True)
    elif selected_sort == 'oldest':
        filtered_credits.sort(key=lambda x: x.get('release_date') or '9999-99-99')
    elif selected_sort == 'rating':
        filtered_credits.sort(key=lambda x: (x.get('vote_average', 0), x.get('vote_count', 0)), reverse=True)
    elif selected_sort == 'title':
        filtered_credits.sort(key=lambda x: x.get('display_title', '').lower())
    else:  # 'popularity' / default
        filtered_credits.sort(key=lambda x: (x.get('vote_count', 0), x.get('popularity', 0)), reverse=True)

    # Role options list
    role_options = [
        {'id': 'all', 'label': 'All Roles', 'count': counts['all'], 'available': True},
        {'id': 'acting', 'label': 'Acting & Cast', 'count': counts['acting'], 'available': counts['acting'] > 0},
        {'id': 'directing', 'label': 'Directing', 'count': counts['directing'], 'available': counts['directing'] > 0},
        {'id': 'production', 'label': 'Writing & Producing', 'count': counts['production'], 'available': counts['production'] > 0},
    ]

    type_options = [
        {'id': 'all', 'label': 'All Formats', 'count': counts['all']},
        {'id': 'movie', 'label': 'Movies', 'count': counts['movies']},
        {'id': 'tv', 'label': 'TV Series', 'count': counts['tv']},
    ]

    sort_options = [
        {'id': 'popularity', 'label': 'Most Acclaimed'},
        {'id': 'newest', 'label': 'Release Date (Newest)'},
        {'id': 'oldest', 'label': 'Release Date (Oldest)'},
        {'id': 'rating', 'label': 'Highest Rated'},
        {'id': 'title', 'label': 'Title (A–Z)'},
    ]

    context = {
        'person': person,
        'credits': filtered_credits,
        'all_credits_count': len(all_credits),
        'filtered_count': len(filtered_credits),
        'counts': counts,
        'directed_rail': directed_rail,
        'acting_rail': acting_rail,
        'production_rail': production_rail,
        'has_multiple_rails': (len(directed_rail) > 0 and (len(acting_rail) > 0 or len(production_rail) > 0)),
        'role_options': role_options,
        'selected_role': selected_role,
        'type_options': type_options,
        'selected_type': selected_type,
        'sort_options': sort_options,
        'selected_sort': selected_sort,
        'search_query': search_query,
        'user_saved_ids': user_saved_ids,
        'is_favorite': is_favorite,
    }

    if request.headers.get('HX-Request') and request.GET.get('partial') == 'grid':
        return render(request, 'catalog/partials/person_filmography_grid.html', context)

    response = render(request, 'catalog/person_detail.html', context)
    if not request.user.is_authenticated:
        response['Cache-Control'] = 'public, max-age=180, stale-while-revalidate=600'
    return response

def collections_hub(request):
    client = TMDBClient()
    selected_category = request.GET.get('category', 'all').lower().strip()
    selected_status = request.GET.get('status', 'all').lower().strip()
    selected_sort = request.GET.get('sort', 'popular').lower().strip()
    search_query = request.GET.get('q', '').strip()

    all_franchises = client.get_curated_franchises()

    # Calculate user watch progress and saved items
    watched_movie_ids = set()
    saved_movie_ids = set()
    if request.user.is_authenticated:
        from apps.accounts.utils import get_active_profile
        profile = get_active_profile(request)
        watched_movie_ids = set(WatchProgress.objects.filter(
            user=request.user, profile=profile, media_type='movie', completed=True
        ).values_list('tmdb_id', flat=True))
        saved_movie_ids = set(LibraryItem.objects.filter(
            user=request.user, profile=profile, media_type='movie'
        ).values_list('tmdb_id', flat=True))
    else:
        # Support guest watch progress from session
        guest_progress = request.session.get('guest_watch_progress', {})
        for k, v in guest_progress.items():
            if isinstance(v, dict) and (v.get('completed') or v.get('position_seconds', 0) > 300):
                try:
                    watched_movie_ids.add(int(v.get('tmdb_id') or k.split(':')[-1]))
                except (ValueError, TypeError):
                    pass

    def _augment_franchise(f):
        parts = f.get('parts', [])
        released_parts = [p for p in parts if p.get('is_released', True)]
        progress_parts = released_parts if released_parts else parts
        total_parts = len(parts)
        released_count = len(progress_parts)
        upcoming_count = max(0, total_parts - len(released_parts))
        watched_count = sum(1 for p in progress_parts if p.get('id') in watched_movie_ids)
        completion_percent = int((watched_count / released_count) * 100) if released_count > 0 else 0
        is_all_watched = (watched_count == released_count and released_count > 0)
        is_in_progress = (0 < watched_count < released_count)
        is_unwatched = (watched_count == 0)
        saved_count = sum(1 for p in parts if p.get('id') in saved_movie_ids)
        is_all_saved = (saved_count == total_parts and total_parts > 0)
        next_movie = next((p for p in progress_parts if p.get('id') not in watched_movie_ids), None)

        f_copy = dict(f)
        f_copy['watched_count'] = watched_count
        f_copy['total_parts'] = total_parts
        f_copy['released_count'] = released_count
        f_copy['upcoming_count'] = upcoming_count
        f_copy['completion_percent'] = completion_percent
        f_copy['is_all_watched'] = is_all_watched
        f_copy['is_in_progress'] = is_in_progress
        f_copy['is_unwatched'] = is_unwatched
        f_copy['is_all_saved'] = is_all_saved
        f_copy['next_movie'] = next_movie
        f_copy['movie_ids_str'] = ','.join(str(p['id']) for p in parts if p.get('id'))
        return f_copy

    category_counts = {'all': len(all_franchises)}
    completed_sagas = 0
    in_progress_sagas = 0
    augmented_franchises = []

    for f in all_franchises:
        cat_key = f.get('category', 'other')
        category_counts[cat_key] = category_counts.get(cat_key, 0) + 1

        f_copy = _augment_franchise(f)
        if f_copy['is_all_watched']:
            completed_sagas += 1
        elif f_copy['is_in_progress']:
            in_progress_sagas += 1

        # Category filter
        if selected_category != 'all' and cat_key != selected_category:
            continue

        # Search query filter if provided
        if search_query:
            q_lower = search_query.lower()
            parts = f_copy.get('parts', [])
            name_match = q_lower in f_copy.get('name', '').lower()
            universe_match = q_lower in f_copy.get('universe', '').lower()
            part_match = any(q_lower in p.get('title', '').lower() for p in parts)
            if not (name_match or universe_match or part_match):
                continue

        # Status filter
        if selected_status == 'completed' and not f_copy['is_all_watched']:
            continue
        elif selected_status == 'in_progress' and not f_copy['is_in_progress']:
            continue
        elif selected_status == 'unwatched' and not f_copy['is_unwatched']:
            continue

        augmented_franchises.append(f_copy)

    total_sagas = len(all_franchises)

    # Live TMDB collection search (supplements curated list when user searches)
    tmdb_search_results = []
    if len(search_query) >= 2:
        shown_ids = {f['id'] for f in augmented_franchises}
        raw_live = client.search_collections(search_query, limit=12, exclude_ids=shown_ids)
        for item in raw_live:
            aug = _augment_franchise(item)
            if selected_status == 'completed' and not aug['is_all_watched']:
                continue
            elif selected_status == 'in_progress' and not aug['is_in_progress']:
                continue
            elif selected_status == 'unwatched' and not aug['is_unwatched']:
                continue
            tmdb_search_results.append(aug)

    # Sorting
    if selected_sort == 'progress':
        augmented_franchises.sort(key=lambda x: (x.get('completion_percent', 0), x.get('watched_count', 0)), reverse=True)
    elif selected_sort == 'movies_count':
        augmented_franchises.sort(key=lambda x: x.get('total_parts', 0), reverse=True)
    elif selected_sort == 'rating':
        augmented_franchises.sort(key=lambda x: x.get('vote_average', 0), reverse=True)
    elif selected_sort == 'name':
        augmented_franchises.sort(key=lambda x: x.get('name', '').lower())
    else:  # popular / default
        augmented_franchises.sort(key=lambda x: (x.get('featured', False), x.get('vote_average', 0)), reverse=True)

    categories = [
        {'id': 'all', 'label': 'All Sagas', 'count': category_counts.get('all', 0)},
        {'id': 'superhero', 'label': 'Superhero', 'count': category_counts.get('superhero', 0)},
        {'id': 'scifi', 'label': 'Sci-Fi', 'count': category_counts.get('scifi', 0)},
        {'id': 'action', 'label': 'Action & Espionage', 'count': category_counts.get('action', 0)},
        {'id': 'animation', 'label': 'Animation', 'count': category_counts.get('animation', 0)},
        {'id': 'horror', 'label': 'Horror', 'count': category_counts.get('horror', 0)},
        {'id': 'indian', 'label': 'Indian Cinema', 'count': category_counts.get('indian', 0)},
        {'id': 'fantasy', 'label': 'Fantasy & Magic', 'count': category_counts.get('fantasy', 0)},
        {'id': 'adventure', 'label': 'Adventure', 'count': category_counts.get('adventure', 0)},
        {'id': 'classics', 'label': 'Classics', 'count': category_counts.get('classics', 0)},
    ]

    status_options = [
        {'id': 'all', 'label': 'All Sagas'},
        {'id': 'in_progress', 'label': 'In Progress'},
        {'id': 'completed', 'label': 'Completed'},
        {'id': 'unwatched', 'label': 'Unwatched'},
    ]

    sort_options = [
        {'id': 'popular', 'label': 'Featured & Popular'},
        {'id': 'progress', 'label': 'Your Watch Progress'},
        {'id': 'rating', 'label': 'Highest Rated'},
        {'id': 'movies_count', 'label': 'Most Movies'},
        {'id': 'name', 'label': 'Alphabetical (A-Z)'},
    ]

    # Select spotlight hero saga (hide spotlight noise while actively searching)
    hero_franchise = None
    if augmented_franchises and not search_query:
        hero_candidate = next((f for f in augmented_franchises if f.get('is_in_progress')), None)
        hero_franchise = hero_candidate or augmented_franchises[0]
        next_id = hero_franchise['next_movie'].get('id') if hero_franchise.get('next_movie') else None
        hero_franchise['parts_preview'] = [
            {
                **p,
                'is_watched': p.get('id') in watched_movie_ids,
                'is_next': bool(next_id and p.get('id') == next_id),
            }
            for p in hero_franchise.get('parts', [])[:4]
        ]

    response = render(request, 'catalog/collections_hub.html', {
        'franchises': augmented_franchises,
        'tmdb_search_results': tmdb_search_results,
        'hero_franchise': hero_franchise,
        'categories': categories,
        'selected_category': selected_category,
        'status_options': status_options,
        'selected_status': selected_status,
        'sort_options': sort_options,
        'selected_sort': selected_sort,
        'search_query': search_query,
        'total_sagas': total_sagas,
        'completed_sagas': completed_sagas,
        'in_progress_sagas': in_progress_sagas,
    })
    if not request.user.is_authenticated:
        response['Cache-Control'] = 'public, max-age=180, stale-while-revalidate=600'
    return response

def collection_detail(request, collection_id):
    client = TMDBClient()
    collection = client.get_collection(collection_id)
    if not collection or not collection.get('parts'):
        return redirect('/collections/')

    parts = collection.get('parts', [])
    part_ids = [p['id'] for p in parts if p.get('id')]

    # Check user watch progress, ratings, saved items
    watched_part_ids = set()
    saved_part_ids = set()
    user_ratings_dict = {}
    if request.user.is_authenticated:
        from apps.accounts.utils import get_active_profile
        profile = get_active_profile(request)
        watched_part_ids = set(WatchProgress.objects.filter(
            user=request.user, profile=profile, tmdb_id__in=part_ids, media_type='movie', completed=True
        ).values_list('tmdb_id', flat=True))
        saved_part_ids = set(LibraryItem.objects.filter(
            user=request.user, profile=profile, tmdb_id__in=part_ids, media_type='movie'
        ).values_list('tmdb_id', flat=True))
        user_ratings_dict = dict(UserRating.objects.filter(
            user=request.user, profile=profile, tmdb_id__in=part_ids, media_type='movie'
        ).values_list('tmdb_id', 'score'))
    else:
        guest_progress = request.session.get('guest_watch_progress', {})
        for k, v in guest_progress.items():
            if isinstance(v, dict) and (v.get('completed') or v.get('position_seconds', 0) > 300):
                try:
                    watched_part_ids.add(int(v.get('tmdb_id') or k.split(':')[-1]))
                except (ValueError, TypeError):
                    pass

    released_part_ids = [p['id'] for p in parts if p.get('id') and p.get('is_released', True)]
    progress_ids = released_part_ids if released_part_ids else part_ids
    upcoming_count = max(0, len(part_ids) - len(released_part_ids))

    total_count = len(progress_ids)
    watched_count = sum(1 for pid in progress_ids if pid in watched_part_ids)
    completion_percent = int((watched_count / total_count) * 100) if total_count > 0 else 0
    is_all_watched = (watched_count == total_count and total_count > 0)
    is_all_saved = (len(saved_part_ids) == len(part_ids) and len(part_ids) > 0)

    collection_ratings = [user_ratings_dict[pid] for pid in progress_ids if pid in user_ratings_dict]
    avg_float = round(sum(collection_ratings) / len(collection_ratings), 1) if collection_ratings else 0
    avg_score = int(round(avg_float)) if collection_ratings else 0
    is_mixed = len(set(collection_ratings)) > 1
    avg_display = f"{avg_float:.1f}" if is_mixed else str(avg_score)

    collection['watched_count'] = watched_count
    collection['total_count'] = total_count
    collection['released_count'] = len(progress_ids)
    collection['upcoming_count'] = upcoming_count
    collection['is_all_watched'] = is_all_watched
    collection['is_all_saved'] = is_all_saved
    collection['completion_percent'] = completion_percent
    collection['collection_score'] = avg_score
    collection['collection_avg_display'] = avg_display
    collection['collection_is_mixed'] = is_mixed
    collection['movie_ids_str'] = ','.join(str(pid) for pid in part_ids)

    # Next unwatched released movie
    next_up_movie = None
    for part in parts:
        pid = part.get('id')
        part['is_watched'] = pid in watched_part_ids
        part['in_library'] = pid in saved_part_ids
        part['user_rating'] = user_ratings_dict.get(pid, 0)
        if not next_up_movie and not part['is_watched'] and part.get('is_released', True):
            next_up_movie = part

    # Calculate total runtime and average TMDB rating
    total_runtime = sum(p.get('runtime', 0) or 0 for p in parts)
    valid_ratings = [p.get('vote_average') for p in parts if p.get('vote_average')]
    avg_vote = round(sum(valid_ratings) / len(valid_ratings), 1) if valid_ratings else 8.0

    # Earliest to latest year
    release_years = [p.get('release_year') for p in parts if p.get('release_year')]
    if len(release_years) > 1 and release_years[0] != release_years[-1]:
        release_span = f"{release_years[0]} – {release_years[-1]}"
    elif release_years:
        release_span = str(release_years[0])
    else:
        release_span = ""

    # Look up universe and tagline from curated registry if available
    curated_info = next((c for c in client.CURATED_FRANCHISES if c['id'] == int(collection_id)), None)
    universe = curated_info['universe'] if curated_info else "Cinematic Universe"
    tagline = curated_info['tagline'] if curated_info else collection.get('overview', '')
    category = curated_info['category'] if curated_info else "Cinematic Saga"

    response = render(request, 'catalog/collection_detail.html', {
        'collection': collection,
        'parts': parts,
        'next_up_movie': next_up_movie,
        'total_runtime': total_runtime,
        'avg_vote': avg_vote,
        'release_span': release_span,
        'universe': universe,
        'tagline': tagline,
        'category': category,
        'star_range': [1, 2, 3, 4, 5],
    })
    if not request.user.is_authenticated:
        response['Cache-Control'] = 'public, max-age=180, stale-while-revalidate=600'
    return response


