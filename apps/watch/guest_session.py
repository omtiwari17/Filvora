import time

GUEST_PROGRESS_SESSION_KEY = 'guest_watch_progress'
GUEST_SERVER_SESSION_KEY = 'guest_server_prefs'
GUEST_PROGRESS_TTL_SECONDS = 12 * 3600  # 12 hours temporary session window (not saved permanently)
GUEST_MAX_PROGRESS_ITEMS = 6
GUEST_MAX_SERVER_PREFS = 10


def _clean_int(value):
    if value is None or str(value).strip() == '':
        return None
    try:
        return int(value)
    except (ValueError, TypeError):
        return None


def _title_key(media_type: str, tmdb_id: int) -> str:
    return f"{media_type}:{int(tmdb_id)}"


def _server_key(media_type: str, tmdb_id: int, season=None, episode=None) -> str:
    return f"{media_type}:{int(tmdb_id)}:{_clean_int(season) or 0}:{_clean_int(episode) or 0}"


def get_guest_progress_map(request) -> dict:
    """Returns non-expired temporary currently-playing map ordered newest-first."""
    raw = request.session.get(GUEST_PROGRESS_SESSION_KEY)
    if not isinstance(raw, dict) or not raw:
        return {}

    now = time.time()
    fresh = []
    pruned = False

    for key, entry in raw.items():
        if not isinstance(entry, dict):
            pruned = True
            continue
        updated_at = float(entry.get('updated_at') or 0)
        if (now - updated_at) > GUEST_PROGRESS_TTL_SECONDS or entry.get('completed'):
            pruned = True
            continue
        if float(entry.get('position_seconds') or 0) < 15:
            pruned = True
            continue
        fresh.append((key, entry))

    fresh.sort(key=lambda kv: float(kv[1].get('updated_at') or 0), reverse=True)
    if len(fresh) > GUEST_MAX_PROGRESS_ITEMS:
        fresh = fresh[:GUEST_MAX_PROGRESS_ITEMS]
        pruned = True

    cleaned = dict(fresh)
    if pruned:
        if cleaned:
            request.session[GUEST_PROGRESS_SESSION_KEY] = cleaned
        else:
            request.session.pop(GUEST_PROGRESS_SESSION_KEY, None)
        request.session.modified = True

    return cleaned


def upsert_guest_progress(
    request,
    tmdb_id: int,
    media_type: str,
    position_seconds: float,
    duration_seconds: float,
    season=None,
    episode=None,
    completed: bool = False,
) -> int:
    """Stores temporary currently-playing progress in session; deletes it if completed."""
    current = dict(get_guest_progress_map(request))
    key = _title_key(media_type, tmdb_id)

    if completed:
        if key in current:
            del current[key]
            if current:
                request.session[GUEST_PROGRESS_SESSION_KEY] = current
            else:
                request.session.pop(GUEST_PROGRESS_SESSION_KEY, None)
            request.session.modified = True
        return 100

    pct = 0
    if duration_seconds > 0:
        pct = min(100, round((position_seconds / duration_seconds) * 100))

    s_num = _clean_int(season) if media_type == 'tv' else None
    ep_num = _clean_int(episode) if media_type == 'tv' else None

    current[key] = {
        'tmdb_id': int(tmdb_id),
        'media_type': media_type,
        'season': s_num,
        'episode': ep_num,
        'position_seconds': float(position_seconds),
        'duration_seconds': float(duration_seconds),
        'progress_percentage': pct,
        'completed': False,
        'updated_at': time.time(),
    }

    sorted_items = sorted(
        current.items(),
        key=lambda kv: float(kv[1].get('updated_at') or 0),
        reverse=True,
    )[:GUEST_MAX_PROGRESS_ITEMS]

    request.session[GUEST_PROGRESS_SESSION_KEY] = dict(sorted_items)
    request.session.modified = True
    return pct


def remove_guest_progress(request, tmdb_id, media_type: str = 'movie', season=None, episode=None) -> bool:
    """Removes a temporary currently-playing entry from the guest session."""
    current = dict(get_guest_progress_map(request))
    key = _title_key(media_type, int(tmdb_id))
    entry = current.get(key)
    if not entry:
        return False

    s_num = _clean_int(season)
    ep_num = _clean_int(episode)
    if media_type == 'tv' and (s_num is not None or ep_num is not None):
        if s_num is not None and entry.get('season') != s_num:
            return False
        if ep_num is not None and entry.get('episode') != ep_num:
            return False

    del current[key]
    if current:
        request.session[GUEST_PROGRESS_SESSION_KEY] = current
    else:
        request.session.pop(GUEST_PROGRESS_SESSION_KEY, None)
    request.session.modified = True
    return True


def get_guest_resume_item(request, tmdb_id: int, media_type: str, season=None, episode=None):
    """Returns temporary guest resume entry for exact movie or episode if >= 30s."""
    current = get_guest_progress_map(request)
    entry = current.get(_title_key(media_type, tmdb_id))
    if not entry:
        return None
    if media_type == 'tv':
        if entry.get('season') != _clean_int(season) or entry.get('episode') != _clean_int(episode):
            return None
    if float(entry.get('position_seconds') or 0) < 30:
        return None
    return entry


def get_guest_server_pref(request, tmdb_id: int, media_type: str, season=None, episode=None):
    prefs = request.session.get(GUEST_SERVER_SESSION_KEY)
    if not isinstance(prefs, dict):
        return None
    return prefs.get(_server_key(media_type, tmdb_id, season, episode))


def set_guest_server_pref(request, tmdb_id: int, media_type: str, provider_id: str, season=None, episode=None):
    if not provider_id:
        return
    prefs = dict(request.session.get(GUEST_SERVER_SESSION_KEY) or {})
    key = _server_key(media_type, tmdb_id, season, episode)
    prefs[key] = provider_id
    if len(prefs) > GUEST_MAX_SERVER_PREFS:
        keys = list(prefs.keys())[-GUEST_MAX_SERVER_PREFS:]
        prefs = {k: prefs[k] for k in keys}
    request.session[GUEST_SERVER_SESSION_KEY] = prefs
    request.session.modified = True


def migrate_guest_session_to_user(request, user, profile=None) -> dict:
    """
    Migrates temporary guest watch progress and server preferences stored in
    request.session into permanent database records for the authenticated user/profile.
    Cleans up guest session keys upon completion to prevent duplicate processing.
    """
    if not user or not user.is_authenticated:
        return {'migrated_progress': 0, 'migrated_prefs': 0}

    if profile is None:
        from apps.accounts.utils import get_active_profile
        profile = get_active_profile(request)

    migrated_progress = 0
    migrated_prefs = 0

    # 1. Migrate temporary guest watch progress
    raw_progress = request.session.get(GUEST_PROGRESS_SESSION_KEY)
    if isinstance(raw_progress, dict) and raw_progress:
        from apps.watch.models import WatchProgress
        from django.utils import timezone

        for entry in list(raw_progress.values()):
            if not isinstance(entry, dict):
                continue
            tmdb_id = _clean_int(entry.get('tmdb_id'))
            if not tmdb_id:
                continue

            media_type = entry.get('media_type', 'movie')
            if media_type not in ('movie', 'tv'):
                media_type = 'movie'

            season = _clean_int(entry.get('season')) if media_type == 'tv' else None
            episode = _clean_int(entry.get('episode')) if media_type == 'tv' else None

            try:
                pos = float(entry.get('position_seconds') or 0.0)
                dur = float(entry.get('duration_seconds') or 0.0)
            except (ValueError, TypeError):
                continue

            completed = bool(entry.get('completed'))
            # Ignore negligible positions under 15s unless completed
            if pos < 15 and not completed:
                continue

            defaults = {
                'position_seconds': pos,
                'duration_seconds': dur,
                'completed': completed,
            }
            if completed:
                defaults['completed_at'] = timezone.now()
            else:
                defaults['completed_at'] = None

            existing = WatchProgress.objects.filter(
                user=user,
                profile=profile,
                tmdb_id=tmdb_id,
                media_type=media_type,
                season=season,
                episode=episode,
            ).first()

            if existing:
                if existing.completed and not completed:
                    continue
                if existing.position_seconds > pos and not completed:
                    continue
                for attr, val in defaults.items():
                    setattr(existing, attr, val)
                existing.save()
            else:
                WatchProgress.objects.create(
                    user=user,
                    profile=profile,
                    tmdb_id=tmdb_id,
                    media_type=media_type,
                    season=season,
                    episode=episode,
                    **defaults
                )
            migrated_progress += 1

    # 2. Migrate temporary guest server preferences
    raw_prefs = request.session.get(GUEST_SERVER_SESSION_KEY)
    if isinstance(raw_prefs, dict) and raw_prefs:
        from apps.playback.models import PlaybackServerPreference

        for key, provider_id in list(raw_prefs.items()):
            if not provider_id or not isinstance(key, str):
                continue
            parts = key.split(':')
            if len(parts) >= 2:
                media_type = parts[0]
                tmdb_id = _clean_int(parts[1])
                if not tmdb_id:
                    continue
                season = _clean_int(parts[2]) if len(parts) > 2 else None
                episode = _clean_int(parts[3]) if len(parts) > 3 else None
                if season == 0:
                    season = None
                if episode == 0:
                    episode = None

                PlaybackServerPreference.objects.update_or_create(
                    user=user,
                    profile=profile,
                    tmdb_id=tmdb_id,
                    media_type=media_type,
                    season=season,
                    episode=episode,
                    defaults={'provider_id': str(provider_id)}
                )
                migrated_prefs += 1

    # Clean up guest session storage
    if hasattr(request, 'session'):
        if GUEST_PROGRESS_SESSION_KEY in request.session:
            del request.session[GUEST_PROGRESS_SESSION_KEY]
        if GUEST_SERVER_SESSION_KEY in request.session:
            del request.session[GUEST_SERVER_SESSION_KEY]
        if hasattr(request.session, 'modified'):
            request.session.modified = True

    return {
        'migrated_progress': migrated_progress,
        'migrated_prefs': migrated_prefs,
    }

