from datetime import datetime
from django.utils import timezone


def _parse_iso_date(date_str):
    if not date_str or not isinstance(date_str, str):
        return None
    try:
        return datetime.strptime(date_str.strip()[:10], '%Y-%m-%d').date()
    except (ValueError, TypeError):
        return None


def get_episode_air_status(ep, season_air_date=None, series_status=None, today=None):
    """Return air-status dict for a single TMDB episode."""
    if today is None:
        today = timezone.localdate()
    season_date = _parse_iso_date(season_air_date)
    status_norm = (series_status or '').strip().lower()
    is_active_series = status_norm in {'returning series', 'in production', 'planned', 'upcoming'}

    ep_date = _parse_iso_date(ep.get('air_date'))
    ep_num = ep.get('episode_number') or ''
    ep_name = (ep.get('name') or '').strip()
    is_placeholder = (
        not ep.get('still_path')
        and not (ep.get('overview') or '').strip()
        and ep_name.lower() in ('', f'episode {ep_num}'.lower())
    )

    is_upcoming = False
    air_date_display = ''
    air_date_short = ''
    days_until_air = None
    air_countdown = ''

    if ep_date:
        air_date_display = ep_date.strftime('%b %d, %Y').replace(' 0', ' ')
        air_date_short = ep_date.strftime('%b %d').replace(' 0', ' ')
        if ep_date > today:
            is_upcoming = True
            days_until_air = (ep_date - today).days
            if days_until_air == 1:
                air_countdown = 'Tomorrow'
            elif days_until_air <= 30:
                air_countdown = f'In {days_until_air} days'
            else:
                air_countdown = air_date_display
    elif season_date and season_date > today:
        is_upcoming = True
        air_date_display = season_date.strftime('%b %d, %Y').replace(' 0', ' ')
        air_date_short = season_date.strftime('%b %d').replace(' 0', ' ')
        days_until_air = (season_date - today).days
        if days_until_air == 1:
            air_countdown = 'Tomorrow'
        elif days_until_air <= 30:
            air_countdown = f'In {days_until_air} days'
        else:
            air_countdown = air_date_display
    elif is_active_series and is_placeholder:
        is_upcoming = True
        air_date_display = 'TBA'
        air_date_short = 'TBA'
        air_countdown = 'TBA'

    return {
        'is_upcoming': is_upcoming,
        'is_aired': not is_upcoming,
        'air_date_display': air_date_display,
        'air_date_short': air_date_short,
        'days_until_air': days_until_air,
        'air_countdown': air_countdown,
    }


def annotate_episodes_air_status(episodes, season_air_date=None, series_status=None):
    """
    Return a copied list of TMDB episode dicts annotated with air-status fields,
    along with (aired_count, upcoming_count).
    """
    today = timezone.localdate()
    annotated = []
    aired_count = 0
    upcoming_count = 0

    for ep in (episodes or []):
        ep_copy = dict(ep)
        status = get_episode_air_status(
            ep_copy,
            season_air_date=season_air_date,
            series_status=series_status,
            today=today,
        )
        ep_copy.update(status)
        if status['is_upcoming']:
            upcoming_count += 1
        else:
            aired_count += 1
        annotated.append(ep_copy)

    return annotated, aired_count, upcoming_count
