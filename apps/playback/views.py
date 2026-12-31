import json
from django.shortcuts import render, redirect
from django.http import JsonResponse, HttpResponseBadRequest
from django.views.decorators.csrf import csrf_exempt, ensure_csrf_cookie
from django.contrib.auth.decorators import login_required
from apps.tmdb.client import TMDBClient
from apps.watch.models import WatchProgress
from apps.watch.guest_session import (
    get_guest_resume_item,
    get_guest_server_pref,
    set_guest_server_pref,
)
from apps.playback.models import PlaybackServerPreference
from apps.playback.providers import registry, get_provider

def format_time(seconds: float) -> str:
    secs = int(seconds)
    hours = secs // 3600
    minutes = (secs % 3600) // 60
    remaining_seconds = secs % 60
    if hours > 0:
        return f"{hours}:{minutes:02d}:{remaining_seconds:02d}"
    return f"{minutes:02d}:{remaining_seconds:02d}"

def _slice_drawer_episodes(episodes_list: list, current_ep: int, window_size: int = 100) -> list:
    """Keeps drawer episode rendering responsive even for mega-seasons (>100 episodes)."""
    if not episodes_list or len(episodes_list) <= window_size:
        return episodes_list or []
    idx = 0
    for i, ep in enumerate(episodes_list):
        if ep.get('episode_number') == current_ep:
            idx = i
            break
    half = window_size // 2
    start = max(0, idx - half)
    end = start + window_size
    if end > len(episodes_list):
        end = len(episodes_list)
        start = max(0, end - window_size)
    return episodes_list[start:end]


def _attach_episode_watch_progress(request, tmdb_id, season, drawer_episodes):
    """Attaches seen status, progress percentage, and remaining time to drawer episode items."""
    if not drawer_episodes:
        return drawer_episodes or []

    progress_by_ep = {}
    try:
        t_id = int(tmdb_id)
        s_id = int(season)
    except (ValueError, TypeError):
        return drawer_episodes

    if request.user.is_authenticated:
        from apps.accounts.utils import get_active_profile
        profile = get_active_profile(request)
        records = WatchProgress.objects.filter(
            user=request.user,
            profile=profile,
            tmdb_id=t_id,
            media_type='tv',
            season=s_id
        ).only('episode', 'position_seconds', 'duration_seconds', 'completed')
        for r in records:
            if r.episode is not None:
                progress_by_ep[r.episode] = {
                    'completed': r.completed,
                    'position_seconds': r.position_seconds,
                    'duration_seconds': r.duration_seconds,
                    'pct': r.progress_percentage
                }
    else:
        from apps.watch.guest_session import GUEST_PROGRESS_SESSION_KEY
        guest_dict = request.session.get(GUEST_PROGRESS_SESSION_KEY, {})
        if isinstance(guest_dict, dict):
            for entry in guest_dict.values():
                if isinstance(entry, dict) and entry.get('media_type') == 'tv':
                    try:
                        g_tmdb = int(entry.get('tmdb_id'))
                        g_season = int(entry.get('season') or 0)
                        g_ep = int(entry.get('episode') or 0)
                    except (ValueError, TypeError):
                        continue
                    if g_tmdb == t_id and g_season == s_id and g_ep:
                        pos = float(entry.get('position_seconds') or 0)
                        dur = float(entry.get('duration_seconds') or 0)
                        pct = (pos / dur * 100) if dur > 0 else 0
                        progress_by_ep[g_ep] = {
                            'completed': bool(entry.get('completed')),
                            'position_seconds': pos,
                            'duration_seconds': dur,
                            'pct': min(100, max(0, round(pct, 1)))
                        }

    enhanced_episodes = []
    for ep in drawer_episodes:
        ep_copy = dict(ep)
        ep_num = ep_copy.get('episode_number')
        prog = progress_by_ep.get(ep_num)
        if prog:
            if prog['completed']:
                ep_copy['is_seen'] = True
            elif prog['position_seconds'] >= 15:
                ep_copy['has_progress'] = True
                ep_copy['progress_pct'] = prog['pct']
                if prog['duration_seconds'] > prog['position_seconds']:
                    rem_mins = max(1, round((prog['duration_seconds'] - prog['position_seconds']) / 60))
                    ep_copy['remaining_str'] = f"{rem_mins}m left"
        enhanced_episodes.append(ep_copy)

    return enhanced_episodes


@ensure_csrf_cookie
def watch(request, media_type, tmdb_id, season=None, episode=None):
    try:
        raw_id = int(tmdb_id)
        if media_type == 'movie' and raw_id in TMDBClient.DEPRECATED_STUB_ALIASES:
            canonical_id = TMDBClient.DEPRECATED_STUB_ALIASES[raw_id]
            qs = request.META.get('QUERY_STRING', '')
            suffix = f"?{qs}" if qs else ""
            return redirect(f'/watch/movie/{canonical_id}/{suffix}')
    except (ValueError, TypeError):
        pass

    client = TMDBClient()
    server_id = request.GET.get('server')
    s_num = season if season is not None else (1 if media_type == 'tv' else None)
    ep_num = episode if episode is not None else (1 if media_type == 'tv' else None)

    profile = None
    if request.user.is_authenticated:
        from apps.accounts.utils import get_active_profile
        profile = get_active_profile(request)

    # If no server specified, check saved profile preference (or temporary guest session preference)
    if not server_id:
        if request.user.is_authenticated:
            pref = PlaybackServerPreference.objects.filter(
                user=request.user,
                profile=profile,
                tmdb_id=tmdb_id,
                media_type=media_type,
                season=s_num,
                episode=ep_num
            ).first()
            if pref:
                server_id = pref.provider_id
        else:
            server_id = get_guest_server_pref(request, tmdb_id, media_type, season=s_num, episode=ep_num)

    provider = get_provider(server_id)
    ordered_providers = registry.get_ordered_providers(preferred_id=provider.id)
    next_provider = registry.get_next_provider(provider.id)

    previous_episode = None
    drawer_seasons = []
    drawer_episodes = []
    if media_type == 'movie':
        media = client.get_movie(tmdb_id)
        title = media.get('title', 'Unknown Movie')
        stream_id = media.get('stream_tmdb_id') or tmdb_id
        source = provider.get_movie_source(stream_id)
        video_url = source.url
        next_episode = None
    else:
        media = client.get_tv(tmdb_id)
        series_name = media.get('name', 'Unknown Series')
        title = f"{series_name} - S{s_num}:E{ep_num}"
        source = provider.get_episode_source(tmdb_id, s_num, ep_num)
        video_url = source.url
        
        # Calculate accurate next & previous episode with season rollover
        if ep_num > 1:
            previous_episode = {
                'season': s_num,
                'episode': ep_num - 1,
                'url': f"/watch/tv/{tmdb_id}/{s_num}/{ep_num - 1}/"
            }

        # Check season episodes to determine if next episode is in current season or next season
        from apps.catalog.utils import annotate_episodes_air_status, get_episode_air_status
        current_season_data = client.get_tv_season(tmdb_id, s_num)
        episodes_in_season = current_season_data.get('episodes', [])
        total_eps_in_season = len(episodes_in_season) if episodes_in_season else 99
        drawer_seasons = [s for s in media.get('seasons', []) if s.get('season_number', 0) > 0]
        if not drawer_seasons:
            total_s = media.get('number_of_seasons') or max(1, s_num or 1)
            drawer_seasons = [{'season_number': i, 'name': f'Season {i}'} for i in range(1, total_s + 1)]
        drawer_episodes = _slice_drawer_episodes(episodes_in_season, ep_num or 1)
        drawer_episodes, _, _ = annotate_episodes_air_status(
            drawer_episodes,
            season_air_date=current_season_data.get('air_date'),
            series_status=media.get('status'),
        )
        drawer_episodes = _attach_episode_watch_progress(request, tmdb_id, s_num or 1, drawer_episodes)

        next_ep_title = ""
        next_ep_still = ""
        next_ep_meta = None
        next_ep_season_air_date = current_season_data.get('air_date')
        next_s_num = s_num
        next_e_num = ep_num + 1

        if ep_num < total_eps_in_season:
            next_s_num = s_num
            next_e_num = ep_num + 1
            # Find next episode metadata
            for ep in episodes_in_season:
                if ep.get('episode_number') == next_e_num:
                    next_ep_meta = ep
                    next_ep_title = ep.get('name', f"Episode {next_e_num}")
                    next_ep_still = ep.get('still_path', '')
                    break
        else:
            # Check if next season exists
            seasons_list = [s for s in media.get('seasons', []) if s.get('season_number', 0) > s_num]
            if seasons_list:
                next_s_num = s_num + 1
                next_e_num = 1
                next_season_data = client.get_tv_season(tmdb_id, next_s_num)
                next_ep_season_air_date = next_season_data.get('air_date')
                next_season_eps = next_season_data.get('episodes', [])
                if next_season_eps:
                    next_ep_meta = next_season_eps[0]
                    next_ep_title = next_season_eps[0].get('name', "Episode 1")
                    next_ep_still = next_season_eps[0].get('still_path', '')
            else:
                next_s_num = None
                next_e_num = None

        upcoming_next_episode = None
        if next_s_num and next_e_num:
            next_status = get_episode_air_status(
                next_ep_meta or {},
                season_air_date=next_ep_season_air_date,
                series_status=media.get('status'),
            )
            if next_status['is_upcoming']:
                next_episode = None
                upcoming_next_episode = {
                    'season': next_s_num,
                    'episode': next_e_num,
                    'title': next_ep_title or f"Episode {next_e_num}",
                    'air_date_display': next_status['air_date_display'],
                    'air_date_short': next_status['air_date_short'],
                    'air_countdown': next_status['air_countdown'],
                }
            else:
                next_episode = {
                    'season': next_s_num,
                    'episode': next_e_num,
                    'title': next_ep_title or f"Episode {next_e_num}",
                    'still_path': next_ep_still,
                    'series_name': series_name,
                    'url': f"/watch/tv/{tmdb_id}/{next_s_num}/{next_e_num}/"
                }
        else:
            next_episode = None
    
    # Check if user has saved watch progress (or temporary guest session progress) to resume
    resume_position = 0
    resume_formatted = ""
    if request.user.is_authenticated:
        progress = WatchProgress.objects.filter(
            user=request.user,
            profile=profile,
            tmdb_id=tmdb_id,
            media_type=media_type,
            season=s_num if media_type == 'tv' else None,
            episode=ep_num if media_type == 'tv' else None
        ).first()

        if progress and not progress.completed and progress.position_seconds >= 30:
            resume_position = round(progress.position_seconds, 1)
            resume_formatted = format_time(progress.position_seconds)
    else:
        guest_entry = get_guest_resume_item(request, tmdb_id, media_type, season=s_num, episode=ep_num)
        if guest_entry:
            pos = float(guest_entry.get('position_seconds') or 0)
            resume_position = round(pos, 1)
            resume_formatted = format_time(pos)

    # Direct timestamp requested via query param (e.g. ?t=3420 from bookmarks or server switch)
    requested_t = request.GET.get('t')
    is_direct_jump = False
    if requested_t:
        try:
            t_float = float(requested_t)
            if t_float >= 0:
                resume_position = round(t_float, 1)
                resume_formatted = format_time(t_float)
                is_direct_jump = True

                # For embed players, append start timestamp query parameters so video starts at target time on initial load
                t_int = int(t_float)
                if not (".m3u8" in video_url or ".mp4" in video_url):
                    sep = '&' if '?' in video_url else '?'
                    video_url = f"{video_url}{sep}startAt={t_int}&t={t_int}&start={t_int}&time={t_int}"
        except (ValueError, TypeError):
            pass

    # Fetch existing saved scene bookmarks & user rating for authenticated user profile only
    saved_bookmarks = []
    user_rating = 0
    end_suggestions = []
    if request.user.is_authenticated:
        from apps.library.models import SceneBookmark
        from apps.watch.models import UserRating
        saved_bookmarks = SceneBookmark.objects.filter(
            user=request.user,
            profile=profile,
            tmdb_id=tmdb_id,
            media_type=media_type,
            season=s_num if media_type == 'tv' else None,
            episode=ep_num if media_type == 'tv' else None
        ).order_by('position_seconds')
        existing_rating = UserRating.objects.filter(
            user=request.user,
            profile=profile,
            tmdb_id=tmdb_id,
            media_type=media_type,
        ).values_list('score', flat=True).first()
        user_rating = int(existing_rating or 0)

    # Prepare 2 quick "Watch Next" suggestions for movie / final-episode end-screen card
    if media_type == 'movie' or not next_episode:
        recs_raw = (media or {}).get('recommendations', {}).get('results') or []
        for rec in recs_raw:
            rec_id = rec.get('id')
            if not rec_id or int(rec_id) == int(tmdb_id):
                continue
            rec_title = rec.get('title') or rec.get('name') or ''
            if not rec_title:
                continue
            end_suggestions.append({
                'id': rec_id,
                'title': rec_title,
                'poster_path': rec.get('poster_path') or '',
                'year': (rec.get('release_date') or rec.get('first_air_date') or '')[:4],
                'watch_url': f"/watch/tv/{rec_id}/1/1/" if media_type == 'tv' else f"/watch/movie/{rec_id}/",
            })
            if len(end_suggestions) >= 2:
                break

    return render(request, 'playback/watch.html', {
        'media': media,
        'title': title,
        'parent_movie': media.get('parent_movie') if media_type == 'movie' else None,
        'source': source,
        'video_url': video_url,
        'media_type': media_type,
        'tmdb_id': tmdb_id,
        'season': s_num or '',
        'episode': ep_num or '',
        'resume_position': resume_position,
        'resume_formatted': resume_formatted,
        'is_direct_jump': is_direct_jump,
        'saved_bookmarks': saved_bookmarks,
        'user_rating': user_rating,
        'end_suggestions': end_suggestions,
        'providers': ordered_providers,
        'current_server': provider.id,
        'current_provider': provider,
        'next_provider': next_provider,
        'previous_episode': previous_episode,
        'next_episode': next_episode,
        'upcoming_next_episode': upcoming_next_episode if media_type == 'tv' else None,
        'drawer_seasons': drawer_seasons,
        'drawer_episodes': drawer_episodes,
        'drawer_active_season': s_num or 1,
        'series_backdrop': (media or {}).get('backdrop_path') or (media or {}).get('poster_path') or '',
    })


def player_episodes(request, tmdb_id, season):
    """HTMX partial returning episodes for the in-player slide-over drawer."""
    from apps.catalog.utils import annotate_episodes_air_status
    client = TMDBClient()
    media = client.get_tv(tmdb_id)
    season_data = client.get_tv_season(tmdb_id, season)
    episodes_list = season_data.get('episodes', [])
    try:
        active_season = int(request.GET.get('active_season') or season)
    except (ValueError, TypeError):
        active_season = season
    try:
        active_episode = int(request.GET.get('active_episode') or 1)
    except (ValueError, TypeError):
        active_episode = 1
    current_server = request.GET.get('server', '')
    target_ep = active_episode if active_season == season else 1
    drawer_episodes = _slice_drawer_episodes(episodes_list, target_ep)
    drawer_episodes, _, _ = annotate_episodes_air_status(
        drawer_episodes,
        season_air_date=season_data.get('air_date'),
        series_status=(media or {}).get('status'),
    )
    drawer_episodes = _attach_episode_watch_progress(request, tmdb_id, season, drawer_episodes)
    return render(request, 'playback/partials/drawer_episodes.html', {
        'tmdb_id': tmdb_id,
        'series_backdrop': (media or {}).get('backdrop_path') or (media or {}).get('poster_path') or '',
        'drawer_active_season': season,
        'drawer_episodes': drawer_episodes,
        'season': active_season,
        'episode': active_episode,
        'current_server': current_server,
    })


@csrf_exempt
def report_server_success(request):
    """Saves working server provider persistently for accounts or temporarily in session for guests."""
    if request.method != 'POST':
        return HttpResponseBadRequest("POST required")

    try:
        if request.content_type == 'application/json':
            data = json.loads(request.body)
        else:
            data = request.POST

        tmdb_id = int(data.get('tmdb_id'))
        media_type = data.get('media_type', 'movie')
        provider_id = data.get('provider_id')
        season = int(data.get('season')) if data.get('season') else None
        episode = int(data.get('episode')) if data.get('episode') else None

        if provider_id:
            if request.user.is_authenticated:
                from apps.accounts.utils import get_active_profile
                profile = get_active_profile(request)
                PlaybackServerPreference.objects.update_or_create(
                    user=request.user,
                    profile=profile,
                    tmdb_id=tmdb_id,
                    media_type=media_type,
                    season=season,
                    episode=episode,
                    defaults={'provider_id': provider_id}
                )
            else:
                set_guest_server_pref(request, tmdb_id, media_type, provider_id, season=season, episode=episode)

        return JsonResponse({'status': 'ok', 'saved_provider': provider_id})
    except (ValueError, TypeError, KeyError) as e:
        return JsonResponse({'status': 'error', 'message': str(e)}, status=400)


@login_required
def diagnostics(request):
    """Returns diagnostics for all registered playback providers."""
    results = registry.run_diagnostics()
    if request.headers.get('Accept') == 'application/json' or request.GET.get('format') == 'json':
        return JsonResponse({'providers': results})
    return render(request, 'playback/diagnostics.html', {'diagnostics': results})
