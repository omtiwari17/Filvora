import json
from django.http import JsonResponse, HttpResponseBadRequest
from django.views.decorators.csrf import csrf_exempt
from django.contrib.auth.decorators import login_required
from django.utils import timezone
from .models import WatchProgress, UserRating
from .guest_session import upsert_guest_progress, remove_guest_progress
from apps.accounts.utils import get_active_profile



@csrf_exempt
def save_progress(request):
    if request.method != 'POST':
        return HttpResponseBadRequest("POST required")

    try:
        if request.content_type and 'application/json' in request.content_type:
            raw_body = request.body.decode('utf-8', errors='ignore').strip()
            data = json.loads(raw_body) if raw_body else {}
        else:
            data = request.POST

        if not isinstance(data, dict) or data.get('tmdb_id') in (None, '', 'null', 'undefined'):
            return JsonResponse({'status': 'ignored', 'message': 'Missing tmdb_id'})

        tmdb_id = int(data.get('tmdb_id'))
        media_type = data.get('media_type', 'movie')
        position_seconds = float(data.get('position') or 0)
        duration_seconds = float(data.get('duration') or 0)
        raw_season = data.get('season')
        raw_episode = data.get('episode')
        season = int(raw_season) if raw_season not in (None, '', 'null', 'undefined') else None
        episode = int(raw_episode) if raw_episode not in (None, '', 'null', 'undefined') else None

        # Determine if video is completed (e.g. >90% watched or <=30s remaining)
        completed = False
        if duration_seconds > 0:
            if position_seconds >= (duration_seconds * 0.9) or (duration_seconds - position_seconds) <= 30:
                completed = True

        # Ignore negligible positions (< 15s) that occur during page load or failed streams
        if position_seconds < 15 and not completed:
            return JsonResponse({'status': 'ignored', 'message': 'Position below threshold'})

        if not request.user.is_authenticated:
            pct = upsert_guest_progress(
                request,
                tmdb_id=tmdb_id,
                media_type=media_type,
                position_seconds=position_seconds,
                duration_seconds=duration_seconds,
                season=season,
                episode=episode,
                completed=completed,
            )
            return JsonResponse({
                'status': 'ok',
                'completed': completed,
                'progress_percentage': pct,
                'temporary': True,
            })

        profile = get_active_profile(request)

        defaults = {
            'position_seconds': position_seconds,
            'duration_seconds': duration_seconds,
            'completed': completed,
            'source': 'streamed',
        }
        if completed:
            defaults['completed_at'] = timezone.now()
        else:
            defaults['completed_at'] = None

        progress, _ = WatchProgress.objects.update_or_create(
            user=request.user,
            profile=profile,
            tmdb_id=tmdb_id,
            media_type=media_type,
            season=season,
            episode=episode,
            defaults=defaults
        )

        return JsonResponse({
            'status': 'ok',
            'completed': completed,
            'progress_percentage': progress.progress_percentage
        })
    except (ValueError, TypeError, KeyError) as e:
        return JsonResponse({'status': 'error', 'message': str(e)}, status=400)


@csrf_exempt
def claim_guest_data(request):
    """
    Accepts client-side guest localStorage records (streams and guest watchlist)
    and merges them into the authenticated user's active profile.
    Supports both application/json and form-encoded payloads.
    Requires an authenticated user session.
    """
    if request.method != 'POST':
        return HttpResponseBadRequest("POST required")

    if not request.user.is_authenticated:
        return JsonResponse({'status': 'unauthenticated', 'message': 'Sign in to claim guest data'}, status=401)

    try:
        if request.content_type == 'application/json':
            data = json.loads(request.body)
        else:
            data = request.POST

        profile = get_active_profile(request)
        migrated_streams = 0
        migrated_watchlist = 0

        # 1. Process client-reported streams
        streams = data.get('streams') or []
        if isinstance(streams, dict):
            streams = [streams]
        elif not isinstance(streams, list):
            streams = []

        for s in streams:
            if not isinstance(s, dict):
                continue
            try:
                t_id = int(s.get('tmdb_id'))
                m_type = s.get('media_type', 'movie')
                if m_type not in ('movie', 'tv'):
                    m_type = 'movie'
                pos = float(s.get('position') or s.get('position_seconds') or 0.0)
                dur = float(s.get('duration') or s.get('duration_seconds') or 0.0)
                s_num = int(s.get('season')) if s.get('season') else None
                ep_num = int(s.get('episode')) if s.get('episode') else None
                comp = bool(s.get('completed'))

                if pos < 15 and not comp:
                    continue

                existing = WatchProgress.objects.filter(
                    user=request.user,
                    profile=profile,
                    tmdb_id=t_id,
                    media_type=m_type,
                    season=s_num,
                    episode=ep_num,
                ).first()

                defaults = {
                    'position_seconds': pos,
                    'duration_seconds': dur,
                    'completed': comp,
                }
                if comp:
                    defaults['completed_at'] = timezone.now()

                if existing:
                    if existing.completed and not comp:
                        continue
                    if existing.position_seconds > pos and not comp:
                        continue
                    for attr, val in defaults.items():
                        setattr(existing, attr, val)
                    existing.save()
                else:
                    WatchProgress.objects.create(
                        user=request.user,
                        profile=profile,
                        tmdb_id=t_id,
                        media_type=m_type,
                        season=s_num,
                        episode=ep_num,
                        **defaults
                    )
                migrated_streams += 1
            except (ValueError, TypeError):
                continue

        # 2. Process client-reported guest watchlist
        from apps.library.models import LibraryItem
        watchlist = data.get('watchlist') or []
        if isinstance(watchlist, dict):
            watchlist = [watchlist]
        elif not isinstance(watchlist, list):
            watchlist = []

        for w in watchlist:
            if not isinstance(w, dict):
                continue
            try:
                t_id = int(w.get('tmdb_id'))
                m_type = w.get('media_type', 'movie')
                if m_type not in ('movie', 'tv'):
                    m_type = 'movie'

                _, created = LibraryItem.objects.get_or_create(
                    user=request.user,
                    profile=profile,
                    tmdb_id=t_id,
                    media_type=m_type
                )
                if created:
                    migrated_watchlist += 1
            except (ValueError, TypeError):
                continue

        return JsonResponse({
            'status': 'ok',
            'migrated_streams': migrated_streams,
            'migrated_watchlist': migrated_watchlist,
        })
    except Exception as e:
        return JsonResponse({'status': 'error', 'message': str(e)}, status=400)



from datetime import timedelta
from django.shortcuts import render, redirect
from apps.tmdb.client import TMDBClient

def format_time_str(seconds: float) -> str:
    secs = int(seconds or 0)
    hours = secs // 3600
    minutes = (secs % 3600) // 60
    remaining_seconds = secs % 60
    if hours > 0:
        return f"{hours}:{minutes:02d}:{remaining_seconds:02d}"
    return f"{minutes:02d}:{remaining_seconds:02d}"

@login_required
def history_view(request):
    client = TMDBClient()
    profile = get_active_profile(request)
    items = WatchProgress.objects.filter(user=request.user, profile=profile).order_by('-updated_at')
    
    now = timezone.now()
    today = now.date()
    yesterday = today - timedelta(days=1)
    seven_days_ago = today - timedelta(days=7)

    grouped_streamed = {
        'Today': [],
        'Yesterday': [],
        'This Week': [],
        'Earlier': []
    }
    grouped_marked = {
        'Today': [],
        'Yesterday': [],
        'This Week': [],
        'Earlier': []
    }

    # Pre-fetch user ratings for active profile for quick lookup
    user_ratings = {}
    rated_items_records = list(UserRating.objects.filter(user=request.user, profile=profile).order_by('-updated_at'))
    for r in rated_items_records:
        user_ratings[(r.tmdb_id, r.media_type)] = r.score

    streamed_count = 0
    marked_count = 0

    for p in items:
        item_date = p.updated_at.date()
        if p.media_type == 'movie':
            data = dict(client.get_movie(p.tmdb_id))
            data['display_title'] = data.get('title', f"Movie {p.tmdb_id}")
            data['sub_label'] = "Movie"
            data['watch_url'] = f"/watch/movie/{p.tmdb_id}/"
        else:
            data = dict(client.get_tv(p.tmdb_id))
            s_num = p.season or 1
            ep_num = p.episode or 1
            data['display_title'] = data.get('name', f"Series {p.tmdb_id}")
            data['sub_label'] = "Series" if not p.season else f"S{s_num:02d}E{ep_num:02d}"
            data['watch_url'] = f"/watch/tv/{p.tmdb_id}/{s_num}/{ep_num}/"

        data['id'] = p.tmdb_id
        data['progress_id'] = p.id
        data['season'] = p.season
        data['episode'] = p.episode
        data['media_type'] = p.media_type
        data['source'] = p.source
        data['position_formatted'] = format_time_str(p.position_seconds)
        data['duration_formatted'] = format_time_str(p.duration_seconds)
        data['progress_percentage'] = p.progress_percentage
        data['completed'] = p.completed
        data['created_at'] = p.created_at
        data['completed_at'] = p.completed_at
        data['is_multi_day'] = p.is_multi_day
        data['watch_date_display'] = p.watch_date_display
        data['watch_date_tooltip'] = p.watch_date_tooltip
        data['updated_at'] = p.updated_at
        data['rating_score'] = user_ratings.get((p.tmdb_id, p.media_type), 0)

        target_map = grouped_marked if p.source == 'manual' else grouped_streamed
        if p.source == 'manual':
            marked_count += 1
        else:
            streamed_count += 1

        if item_date == today:
            target_map['Today'].append(data)
        elif item_date == yesterday:
            target_map['Yesterday'].append(data)
        elif item_date >= seven_days_ago:
            target_map['This Week'].append(data)
        else:
            target_map['Earlier'].append(data)

    # Build standalone Rated Titles list (including unstreamed titles that were rated)
    rated_titles = []
    for r in rated_items_records:
        if r.media_type == 'movie':
            r_data = dict(client.get_movie(r.tmdb_id))
            r_data['display_title'] = r_data.get('title', f"Movie {r.tmdb_id}")
            r_data['sub_label'] = "Movie"
            r_data['watch_url'] = f"/watch/movie/{r.tmdb_id}/"
            r_data['detail_url'] = f"/movies/{r.tmdb_id}/"
        else:
            r_data = dict(client.get_tv(r.tmdb_id))
            r_data['display_title'] = r_data.get('name', f"Series {r.tmdb_id}")
            r_data['sub_label'] = "TV Series"
            r_data['watch_url'] = f"/watch/tv/{r.tmdb_id}/1/1/"
            r_data['detail_url'] = f"/series/{r.tmdb_id}/"

        r_data['id'] = r.tmdb_id
        r_data['media_type'] = r.media_type
        r_data['rating_score'] = r.score
        r_data['rated_at'] = r.updated_at
        rated_titles.append(r_data)

    # Filter out empty date groups
    active_streamed = {k: v for k, v in grouped_streamed.items() if v}
    active_marked = {k: v for k, v in grouped_marked.items() if v}

    return render(request, 'watch/history.html', {
        'grouped_history': active_streamed,
        'grouped_marked': active_marked,
        'total_items': streamed_count,
        'total_marked': marked_count,
        'rated_titles': rated_titles,
        'total_rated': len(rated_titles),
        'star_range': [1, 2, 3, 4, 5],
    })

@csrf_exempt
def remove_progress(request):
    if request.method != 'POST':
        return HttpResponseBadRequest("POST required")

    try:
        if request.content_type == 'application/json':
            data = json.loads(request.body)
        else:
            data = request.POST

        progress_id = data.get('progress_id')
        tmdb_id = data.get('tmdb_id')
        media_type = data.get('media_type', 'movie')
        season = data.get('season')
        episode = data.get('episode')

        if not request.user.is_authenticated:
            if not tmdb_id:
                return JsonResponse({'status': 'error', 'message': 'tmdb_id required'}, status=400)
            remove_guest_progress(request, int(tmdb_id), media_type=media_type, season=season, episode=episode)
            if request.headers.get('HX-Request'):
                from django.http import HttpResponse
                response = HttpResponse("", status=200)
                response['HX-Trigger'] = 'historyRemoved'
                return response
            return JsonResponse({'status': 'ok', 'message': 'Removed temporary playback progress'})

        profile = get_active_profile(request)

        if progress_id:
            try:
                WatchProgress.objects.filter(
                    user=request.user,
                    profile=profile,
                    id=int(progress_id)
                ).delete()
            except (ValueError, TypeError):
                pass
        elif tmdb_id:
            filter_kwargs = {
                'user': request.user,
                'profile': profile,
                'tmdb_id': int(tmdb_id),
                'media_type': media_type,
            }
            if season is not None and str(season).strip() != '':
                try:
                    filter_kwargs['season'] = int(season)
                except (ValueError, TypeError):
                    pass
            if episode is not None and str(episode).strip() != '':
                try:
                    filter_kwargs['episode'] = int(episode)
                except (ValueError, TypeError):
                    pass

            WatchProgress.objects.filter(**filter_kwargs).delete()

        if request.headers.get('HX-Request'):
            from django.http import HttpResponse
            response = HttpResponse("", status=200)
            response['HX-Trigger'] = 'historyRemoved'
            return response

        return JsonResponse({'status': 'ok', 'message': 'Removed from watch history'})
    except (ValueError, TypeError, KeyError) as e:
        return JsonResponse({'status': 'error', 'message': str(e)}, status=400)

@login_required
def clear_history(request):
    if request.method == 'POST':
        profile = get_active_profile(request)
        scope = (request.POST.get('scope') or request.GET.get('scope') or 'streamed').lower().strip()
        qs = WatchProgress.objects.filter(user=request.user, profile=profile)
        if scope == 'manual':
            qs.filter(source='manual').delete()
        elif scope == 'all':
            qs.delete()
        else:
            qs.exclude(source='manual').delete()
    return redirect('/history/')


@csrf_exempt
@login_required
def toggle_watched(request):
    """
    HTMX / JSON endpoint: toggle watched/completed status for a title (movie or series)
    for the active profile.
    """
    if request.method != 'POST':
        return HttpResponseBadRequest("POST required")

    try:
        if request.content_type == 'application/json':
            data = json.loads(request.body)
        else:
            data = request.POST

        tmdb_id = int(data.get('tmdb_id'))
        media_type = data.get('media_type', 'movie')
        variant = data.get('variant', 'card')
        profile = get_active_profile(request)

        # Check existing progress
        progress = WatchProgress.objects.filter(
            user=request.user,
            profile=profile,
            tmdb_id=tmdb_id,
            media_type=media_type,
        ).first()

        if progress and progress.completed:
            # Unmark as watched: if it was only marked as watched (position >= duration), delete record
            if progress.position_seconds >= progress.duration_seconds or progress.duration_seconds == 7200.0:
                progress.delete()
            else:
                progress.completed = False
                progress.completed_at = None
                progress.save()
            is_watched = False
        else:
            # Mark as watched
            now = timezone.now()
            if progress:
                progress.completed = True
                progress.completed_at = now
                if progress.duration_seconds <= 0:
                    progress.duration_seconds = 7200.0
                progress.position_seconds = progress.duration_seconds
                progress.save()
            else:
                WatchProgress.objects.create(
                    user=request.user,
                    profile=profile,
                    tmdb_id=tmdb_id,
                    media_type=media_type,
                    source='manual',
                    position_seconds=7200.0,
                    duration_seconds=7200.0,
                    completed=True,
                    completed_at=now,
                    created_at=now
                )
            is_watched = True

        if request.headers.get('HX-Request'):
            from django.template.loader import render_to_string
            from django.http import HttpResponse
            if variant == 'detail':
                template_name = 'components/detail_watch_button.html'
            else:
                template_name = 'components/card_watch_button.html'
            html = render_to_string(template_name, {
                'tmdb_id': tmdb_id,
                'media_type': media_type,
                'is_watched': is_watched,
            })
            has_rating = UserRating.objects.filter(
                user=request.user,
                profile=profile,
                tmdb_id=tmdb_id,
                media_type=media_type,
            ).exists()
            resp = HttpResponse(html)
            resp['HX-Trigger'] = json.dumps({
                'watchChanged': {
                    'tmdb_id': tmdb_id,
                    'media_type': media_type,
                    'is_watched': is_watched,
                    'has_rating': has_rating,
                }
            })
            return resp

        return JsonResponse({'status': 'ok', 'is_watched': is_watched})
    except (ValueError, TypeError, KeyError) as e:
        return JsonResponse({'status': 'error', 'message': str(e)}, status=400)


@csrf_exempt
@login_required
def rate_content(request):
    """HTMX endpoint: create or update a user rating (1-5 stars) for active profile."""
    if request.method != 'POST':
        return HttpResponseBadRequest("POST required")

    try:
        if request.content_type == 'application/json':
            data = json.loads(request.body)
        else:
            data = request.POST

        tmdb_id = int(data.get('tmdb_id'))
        media_type = data.get('media_type', 'movie')
        score = int(data.get('score', 0))
        variant = data.get('variant')

        if score < 1 or score > 5:
            return JsonResponse({'status': 'error', 'message': 'Score must be 1-5'}, status=400)

        profile = get_active_profile(request)

        rating, created = UserRating.objects.update_or_create(
            user=request.user,
            profile=profile,
            tmdb_id=tmdb_id,
            media_type=media_type,
            defaults={'score': score}
        )

        # Invalidate recommendation affinity cache immediately so suggestions reflect this rating
        from django.core.cache import cache
        cache.delete(f"user_affinity_genres_{request.user.id}_{profile.id if profile else 'default'}")

        # Return HTMX partial: re-render the star widget with the new score
        if request.headers.get('HX-Request'):
            from django.template.loader import render_to_string
            from django.http import HttpResponse
            if variant == 'card':
                html = render_to_string('components/card_rating_button.html', {
                    'tmdb_id': tmdb_id,
                    'media_type': media_type,
                    'current_rating': score,
                })
            else:
                html = render_to_string('components/rating_stars.html', {
                    'rating_score': score,
                    'tmdb_id': tmdb_id,
                    'media_type': media_type,
                    'star_range': [1, 2, 3, 4, 5],
                })
            resp = HttpResponse(html)
            resp['HX-Trigger'] = json.dumps({
                'ratingChanged': {
                    'tmdb_id': tmdb_id,
                    'media_type': media_type,
                    'score': score
                }
            })
            return resp

        return JsonResponse({
            'status': 'ok',
            'score': score,
            'created': created,
        })
    except (ValueError, TypeError, KeyError) as e:
        return JsonResponse({'status': 'error', 'message': str(e)}, status=400)


@csrf_exempt
@login_required
def remove_rating(request):
    """HTMX endpoint: delete a user rating for active profile."""
    if request.method != 'POST':
        return HttpResponseBadRequest("POST required")

    try:
        if request.content_type == 'application/json':
            data = json.loads(request.body)
        else:
            data = request.POST

        tmdb_id = int(data.get('tmdb_id'))
        media_type = data.get('media_type', 'movie')
        variant = data.get('variant')
        profile = get_active_profile(request)

        UserRating.objects.filter(
            user=request.user,
            profile=profile,
            tmdb_id=tmdb_id,
            media_type=media_type
        ).delete()

        # Invalidate recommendation affinity cache immediately
        from django.core.cache import cache
        cache.delete(f"user_affinity_genres_{request.user.id}_{profile.id if profile else 'default'}")

        if request.headers.get('HX-Request'):
            from django.template.loader import render_to_string
            from django.http import HttpResponse
            if variant == 'card':
                html = render_to_string('components/card_rating_button.html', {
                    'tmdb_id': tmdb_id,
                    'media_type': media_type,
                    'current_rating': 0,
                })
            else:
                html = render_to_string('components/rating_stars.html', {
                    'rating_score': 0,
                    'tmdb_id': tmdb_id,
                    'media_type': media_type,
                    'star_range': [1, 2, 3, 4, 5],
                })
            resp = HttpResponse(html)
            resp['HX-Trigger'] = json.dumps({
                'ratingChanged': {
                    'tmdb_id': tmdb_id,
                    'media_type': media_type,
                    'score': 0
                }
            })
            return resp

        return JsonResponse({'status': 'ok', 'message': 'Rating removed'})
    except (ValueError, TypeError, KeyError) as e:
        return JsonResponse({'status': 'error', 'message': str(e)}, status=400)


def _parse_movie_ids(data):
    """Safely extracts a list of integer movie IDs from POST or JSON payloads."""
    movie_ids_raw = data.get('movie_ids', '')
    if isinstance(movie_ids_raw, list):
        return [int(x) for x in movie_ids_raw if str(x).isdigit()]
    if isinstance(movie_ids_raw, str):
        if movie_ids_raw.startswith('[') and movie_ids_raw.endswith(']'):
            try:
                parsed = json.loads(movie_ids_raw)
                return [int(x) for x in parsed if str(x).isdigit()]
            except Exception:
                pass
        return [int(x.strip()) for x in movie_ids_raw.split(',') if x.strip().isdigit()]
    return []


def _split_released_movie_ids(collection_id, movie_ids):
    """Separate released movie IDs from unreleased upcoming entries using TMDB collection dates."""
    if not movie_ids or not collection_id:
        return list(movie_ids), 0
    try:
        client = TMDBClient()
        coll_data = client.get_collection(collection_id)
        if not coll_data or not coll_data.get('parts'):
            return list(movie_ids), 0
        unreleased_ids = {
            p['id'] for p in coll_data['parts']
            if p.get('id') and not p.get('is_released', True)
        }
        if not unreleased_ids:
            return list(movie_ids), 0
        released_ids = [mid for mid in movie_ids if mid not in unreleased_ids]
        skipped = len(movie_ids) - len(released_ids)
        return released_ids, skipped
    except Exception:
        return list(movie_ids), 0


@csrf_exempt
@login_required
def toggle_collection_watched(request):
    """Batch toggle watched status for released movies in a franchise collection for active profile."""
    if request.method != 'POST':
        return HttpResponseBadRequest("POST required")

    try:
        if request.content_type == 'application/json':
            data = json.loads(request.body)
        else:
            data = request.POST

        collection_id = int(data.get('collection_id', 0))
        movie_ids = _parse_movie_ids(data)

        profile = get_active_profile(request)
        if not movie_ids and collection_id:
            client = TMDBClient()
            coll_data = client.get_collection(collection_id)
            if coll_data and 'parts' in coll_data:
                movie_ids = [p['id'] for p in coll_data['parts']]

        if not movie_ids:
            return JsonResponse({'status': 'error', 'message': 'No movie IDs provided'}, status=400)

        target_ids, skipped_unreleased = _split_released_movie_ids(collection_id, movie_ids)
        if not target_ids:
            return JsonResponse({
                'status': 'error',
                'message': 'No released movies in this saga yet.'
            }, status=400)

        existing_all = WatchProgress.objects.filter(
            user=request.user,
            profile=profile,
            tmdb_id__in=movie_ids,
            media_type='movie',
            completed=True
        )
        existing_released_ids = set(
            existing_all.filter(tmdb_id__in=target_ids).values_list('tmdb_id', flat=True)
        )

        # If all released movies are already completed, unmark all (including any legacy unreleased entries)
        if len(existing_released_ids) >= len(target_ids):
            affected_ids = list(existing_all.values_list('tmdb_id', flat=True))
            for p in existing_all:
                if p.position_seconds >= p.duration_seconds or p.duration_seconds == 7200.0:
                    p.delete()
                else:
                    p.completed = False
                    p.completed_at = None
                    p.save()
            is_all_watched = False
            watched_count = 0
        else:
            # Mark only released movies as completed (skip unreleased upcoming titles)
            # Preserve real 'streamed' records instead of overwriting them with fake 7200s manual rows
            now = timezone.now()
            existing_map = {
                p.tmdb_id: p
                for p in WatchProgress.objects.filter(
                    user=request.user, profile=profile, tmdb_id__in=target_ids, media_type='movie'
                )
            }
            for mid in target_ids:
                existing_row = existing_map.get(mid)
                if existing_row and existing_row.source == 'streamed':
                    if not existing_row.completed:
                        existing_row.completed = True
                        existing_row.completed_at = now
                        existing_row.save(update_fields=['completed', 'completed_at', 'updated_at'])
                else:
                    WatchProgress.objects.update_or_create(
                        user=request.user,
                        profile=profile,
                        tmdb_id=mid,
                        media_type='movie',
                        defaults={
                            'source': 'manual',
                            'completed': True,
                            'completed_at': now,
                            'position_seconds': 7200.0,
                            'duration_seconds': 7200.0,
                        }
                    )
            affected_ids = target_ids
            is_all_watched = True
            watched_count = len(target_ids)

        if request.headers.get('HX-Request'):
            from django.template.loader import render_to_string
            from django.http import HttpResponse

            total_count = len(target_ids)
            percent = int((watched_count / total_count) * 100) if total_count > 0 else 0

            # Get user ratings for these released parts
            ratings = list(UserRating.objects.filter(
                user=request.user, profile=profile, tmdb_id__in=target_ids, media_type='movie'
            ).values_list('score', flat=True))
            avg_score = int(round(sum(ratings) / len(ratings))) if ratings else 0

            from apps.library.models import LibraryItem
            saved_count = LibraryItem.objects.filter(
                user=request.user, profile=profile, tmdb_id__in=movie_ids, media_type='movie'
            ).count()

            html = render_to_string('components/collection_actions_bar.html', {
                'collection': {
                    'id': collection_id,
                    'parts': [{'id': mid} for mid in movie_ids],
                    'watched_count': watched_count,
                    'total_count': total_count,
                    'released_count': total_count,
                    'upcoming_count': skipped_unreleased,
                    'is_all_watched': is_all_watched,
                    'completion_percent': percent,
                    'is_all_saved': saved_count == len(movie_ids),
                    'collection_score': avg_score,
                    'movie_ids_str': ','.join(str(x) for x in movie_ids),
                },
                'movie_ids_str': ','.join(str(x) for x in movie_ids),
                'user_watched_ids': set(target_ids) if is_all_watched else set(),
            }, request=request)
            resp = HttpResponse(html)
            resp['HX-Trigger'] = json.dumps({
                'sagaWatchedChanged': {
                    'collection_id': collection_id,
                    'is_all_watched': is_all_watched,
                    'movie_ids': affected_ids,
                    'skipped_unreleased': skipped_unreleased if is_all_watched else 0,
                    'has_rating': avg_score > 0,
                }
            })
            return resp

        return JsonResponse({
            'status': 'ok',
            'is_all_watched': is_all_watched,
            'watched_count': watched_count,
            'total_count': len(target_ids),
            'skipped_unreleased': skipped_unreleased if is_all_watched else 0,
        })
    except (ValueError, TypeError, KeyError) as e:
        return JsonResponse({'status': 'error', 'message': str(e)}, status=400)


@csrf_exempt
@login_required
def rate_collection(request):
    """Batch rate all released movies in a franchise collection for active profile."""
    if request.method != 'POST':
        return HttpResponseBadRequest("POST required")

    try:
        if request.content_type and 'application/json' in request.content_type:
            raw_body = request.body.decode('utf-8', errors='ignore').strip()
            data = json.loads(raw_body) if raw_body else {}
        else:
            data = request.POST

        raw_cid = data.get('collection_id', 0)
        collection_id = int(raw_cid) if raw_cid not in (None, '', 'null', 'undefined') else 0
        movie_ids = _parse_movie_ids(data)
        score = int(data.get('score', 0))

        if score < 1 or score > 5:
            return JsonResponse({'status': 'error', 'message': 'Score must be 1-5'}, status=400)

        profile = get_active_profile(request)
        if not movie_ids and collection_id:
            client = TMDBClient()
            coll_data = client.get_collection(collection_id)
            if coll_data and 'parts' in coll_data:
                movie_ids = [p['id'] for p in coll_data['parts']]

        if not movie_ids:
            return JsonResponse({'status': 'error', 'message': 'No movie IDs provided'}, status=400)

        target_ids, skipped_unreleased = _split_released_movie_ids(collection_id, movie_ids)
        if not target_ids:
            return JsonResponse({'status': 'error', 'message': 'No released movies in this saga yet.'}, status=400)

        existing_ratings = dict(
            UserRating.objects.filter(
                user=request.user,
                profile=profile,
                tmdb_id__in=target_ids,
                media_type='movie',
            ).values_list('tmdb_id', 'score')
        )

        # Preserve individual ratings: only apply batch score to unrated released movies in the saga
        unrated_ids = [mid for mid in target_ids if mid not in existing_ratings]
        skipped_count = len(target_ids) - len(unrated_ids)

        for mid in unrated_ids:
            UserRating.objects.create(
                user=request.user,
                profile=profile,
                tmdb_id=mid,
                media_type='movie',
                score=score,
            )
            existing_ratings[mid] = score

        # Invalidate recommendation affinity cache immediately
        from django.core.cache import cache
        cache.delete(f"user_affinity_genres_{request.user.id}_{profile.id if profile else 'default'}")

        all_scores = list(existing_ratings.values())
        avg_float = round(sum(all_scores) / len(all_scores), 1) if all_scores else 0
        avg_int = int(round(avg_float)) if all_scores else 0
        is_mixed = len(set(all_scores)) > 1
        avg_display = f"{avg_float:.1f}" if is_mixed else str(avg_int)

        if request.headers.get('HX-Request'):
            from django.template.loader import render_to_string
            from django.http import HttpResponse

            watched_count = WatchProgress.objects.filter(
                user=request.user, profile=profile, tmdb_id__in=target_ids, media_type='movie', completed=True
            ).count()
            total_count = len(target_ids)
            percent = int((watched_count / total_count) * 100) if total_count > 0 else 0

            from apps.library.models import LibraryItem
            saved_count = LibraryItem.objects.filter(
                user=request.user, profile=profile, tmdb_id__in=movie_ids, media_type='movie'
            ).count()

            html = render_to_string('components/collection_actions_bar.html', {
                'collection': {
                    'id': collection_id,
                    'parts': [{'id': mid} for mid in movie_ids],
                    'watched_count': watched_count,
                    'total_count': total_count,
                    'released_count': total_count,
                    'upcoming_count': skipped_unreleased,
                    'is_all_watched': watched_count == total_count,
                    'completion_percent': percent,
                    'is_all_saved': saved_count == len(movie_ids),
                    'collection_score': avg_int,
                    'collection_avg_display': avg_display,
                    'collection_is_mixed': is_mixed,
                    'movie_ids_str': ','.join(str(x) for x in movie_ids),
                },
                'movie_ids_str': ','.join(str(x) for x in movie_ids),
                'collection_score': avg_int,
            }, request=request)
            resp = HttpResponse(html)
            resp['HX-Trigger'] = json.dumps({
                'sagaRatingChanged': {
                    'collection_id': collection_id,
                    'score': score,
                    'avg_score': avg_int,
                    'avg_display': avg_display,
                    'is_mixed': is_mixed,
                    'movie_ids': unrated_ids,
                    'skipped_count': skipped_count,
                    'skipped_unreleased': skipped_unreleased,
                }
            })
            return resp

        return JsonResponse({
            'status': 'ok',
            'score': score,
            'avg_score': avg_int,
            'avg_display': avg_display,
            'is_mixed': is_mixed,
            'rated_movie_ids': unrated_ids,
            'total_rated': len(unrated_ids),
            'skipped_count': skipped_count,
            'skipped_unreleased': skipped_unreleased,
        })
    except (ValueError, TypeError, KeyError) as e:
        return JsonResponse({'status': 'error', 'message': str(e)}, status=400)


@csrf_exempt
@login_required
def remove_collection_rating(request):
    """Remove rating from all movies in a franchise collection for active profile."""
    if request.method != 'POST':
        return HttpResponseBadRequest("POST required")

    try:
        if request.content_type and 'application/json' in request.content_type:
            raw_body = request.body.decode('utf-8', errors='ignore').strip()
            data = json.loads(raw_body) if raw_body else {}
        else:
            data = request.POST

        raw_cid = data.get('collection_id', 0)
        collection_id = int(raw_cid) if raw_cid not in (None, '', 'null', 'undefined') else 0
        movie_ids = _parse_movie_ids(data)
        profile = get_active_profile(request)

        if not movie_ids and collection_id:
            client = TMDBClient()
            coll_data = client.get_collection(collection_id)
            if coll_data and 'parts' in coll_data:
                movie_ids = [p['id'] for p in coll_data['parts']]

        if not movie_ids:
            return JsonResponse({'status': 'error', 'message': 'No movie IDs provided'}, status=400)

        UserRating.objects.filter(
            user=request.user,
            profile=profile,
            tmdb_id__in=movie_ids,
            media_type='movie'
        ).delete()

        # Invalidate recommendation affinity cache immediately
        from django.core.cache import cache
        cache.delete(f"user_affinity_genres_{request.user.id}_{profile.id if profile else 'default'}")

        if request.headers.get('HX-Request'):
            from django.template.loader import render_to_string
            from django.http import HttpResponse

            watched_count = WatchProgress.objects.filter(
                user=request.user, profile=profile, tmdb_id__in=movie_ids, media_type='movie', completed=True
            ).count()
            total_count = len(movie_ids)
            percent = int((watched_count / total_count) * 100) if total_count > 0 else 0

            from apps.library.models import LibraryItem
            saved_count = LibraryItem.objects.filter(
                user=request.user, profile=profile, tmdb_id__in=movie_ids, media_type='movie'
            ).count()

            html = render_to_string('components/collection_actions_bar.html', {
                'collection': {
                    'id': collection_id,
                    'parts': [{'id': mid} for mid in movie_ids],
                    'watched_count': watched_count,
                    'total_count': total_count,
                    'is_all_watched': watched_count == total_count,
                    'completion_percent': percent,
                    'is_all_saved': saved_count == total_count,
                    'collection_score': 0,
                    'movie_ids_str': ','.join(str(x) for x in movie_ids),
                },
                'movie_ids_str': ','.join(str(x) for x in movie_ids),
                'collection_score': 0,
            }, request=request)
            resp = HttpResponse(html)
            resp['HX-Trigger'] = json.dumps({
                'sagaRatingChanged': {
                    'collection_id': collection_id,
                    'score': 0,
                    'movie_ids': movie_ids
                }
            })
            return resp

        return JsonResponse({'status': 'ok', 'message': 'Collection ratings removed'})
    except (ValueError, TypeError, KeyError) as e:
        return JsonResponse({'status': 'error', 'message': str(e)}, status=400)



@login_required
def analytics_view(request):
    from collections import Counter
    client = TMDBClient()
    profile = get_active_profile(request)
    items = list(WatchProgress.objects.filter(user=request.user, profile=profile).order_by('-updated_at'))
    streamed_items = [p for p in items if p.source != 'manual']

    # Only count actual streamed playback time (exclude fake 7200s manually-marked rows)
    total_seconds = sum(p.position_seconds for p in streamed_items)
    total_hours = round(total_seconds / 3600.0, 1)

    movie_items = [p for p in items if p.media_type == 'movie']
    tv_items = [p for p in streamed_items if p.media_type == 'tv']
    completed_items = [p for p in items if p.completed]
    
    total_movies = len(set(p.tmdb_id for p in movie_items))
    total_episodes = len(tv_items)
    
    # Genre calculations
    genre_counter = Counter()
    for p in items[:25]:
        if p.media_type == 'movie':
            details = client.get_movie_details(p.tmdb_id)
        else:
            details = client.get_tv_details(p.tmdb_id)
        for g in details.get('genres', []):
            gname = g.get('name') if isinstance(g, dict) else str(g)
            if gname:
                genre_counter[gname] += 1

    total_genre_hits = sum(genre_counter.values()) or 1
    top_genres = []
    for gname, count in genre_counter.most_common(5):
        top_genres.append({
            'name': gname,
            'count': count,
            'percentage': int((count / total_genre_hits) * 100)
        })

    favorite_genre = top_genres[0]['name'] if top_genres else "Cinematic Variety"

    # Season-wise play time breakdown for TV series
    series_season_breakdown = {}
    for p in tv_items:
        series_id = p.tmdb_id
        season_num = p.season or 1
        if series_id not in series_season_breakdown:
            series_season_breakdown[series_id] = {
                'id': series_id,
                'title': '',
                'total_seconds': 0,
                'total_episodes': 0,
                'seasons': {}
            }
        
        series_season_breakdown[series_id]['total_seconds'] += p.position_seconds
        series_season_breakdown[series_id]['total_episodes'] += 1

        if season_num not in series_season_breakdown[series_id]['seasons']:
            series_season_breakdown[series_id]['seasons'][season_num] = {
                'season_number': season_num,
                'total_seconds': 0,
                'episodes_count': 0,
                'completed_count': 0,
            }
        
        s_data = series_season_breakdown[series_id]['seasons'][season_num]
        s_data['total_seconds'] += p.position_seconds
        s_data['episodes_count'] += 1
        if p.completed:
            s_data['completed_count'] += 1

    series_season_list = []
    for s_id, s_info in series_season_breakdown.items():
        tv_details = client.get_tv(s_id)
        s_info['title'] = tv_details.get('name') or tv_details.get('title') or f"Series {s_id}"
        s_info['poster_path'] = tv_details.get('poster_path')
        s_info['total_hours'] = round(s_info['total_seconds'] / 3600.0, 1)
        s_info['total_hours_formatted'] = f"{s_info['total_hours']} hrs" if s_info['total_hours'] >= 1.0 else f"{max(1, int(s_info['total_seconds'] // 60))} mins"
        
        formatted_seasons = []
        for s_num in sorted(s_info['seasons'].keys()):
            s_data = s_info['seasons'][s_num]
            hrs = round(s_data['total_seconds'] / 3600.0, 1)
            mins = int((s_data['total_seconds'] % 3600) // 60)
            if hrs >= 1.0:
                play_time_str = f"{hrs} hrs"
            elif s_data['total_seconds'] >= 60:
                play_time_str = f"{mins} mins"
            else:
                play_time_str = f"{int(s_data['total_seconds'])}s"
            
            formatted_seasons.append({
                'season_number': s_num,
                'play_time_str': play_time_str,
                'play_time_hours': hrs,
                'episodes_watched': s_data['episodes_count'],
                'episodes_completed': s_data['completed_count'],
            })
        
        s_info['formatted_seasons'] = formatted_seasons
        series_season_list.append(s_info)
    
    series_season_list.sort(key=lambda x: x['total_seconds'], reverse=True)

    # Most watched item
    most_watched_title = "None yet"
    if items:
        longest_p = max(items, key=lambda x: x.position_seconds)
        if longest_p.media_type == 'movie':
            data = client.get_movie(longest_p.tmdb_id)
            most_watched_title = data.get('title', f"Movie {longest_p.tmdb_id}")
        else:
            data = client.get_tv(longest_p.tmdb_id)
            most_watched_title = data.get('name', f"Series {longest_p.tmdb_id}")

    # User rating stats
    all_ratings = list(UserRating.objects.filter(user=request.user, profile=profile).values_list('score', flat=True))
    total_ratings = len(all_ratings)
    avg_rating = round(sum(all_ratings) / total_ratings, 1) if total_ratings > 0 else 0

    return render(request, 'watch/analytics.html', {
        'total_hours': total_hours,
        'total_movies': total_movies,
        'total_episodes': total_episodes,
        'completed_count': len(completed_items),
        'top_genres': top_genres,
        'favorite_genre': favorite_genre,
        'most_watched_title': most_watched_title,
        'total_titles': len(items),
        'series_season_list': series_season_list,
        'avg_rating': avg_rating,
        'total_ratings': total_ratings,
    })


