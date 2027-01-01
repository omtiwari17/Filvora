from django.test import TestCase, Client
from django.contrib.auth.models import User
from apps.library.models import LibraryItem
from apps.tmdb.client import TMDBClient

class CatalogViewsTestCase(TestCase):
    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user(username='cataloguser', password='password123')

    def test_movie_browse(self):
        response = self.client.get('/movies/?category=top_rated&page=2')
        self.assertEqual(response.status_code, 200)
        self.assertIn('movies', response.context)
        self.assertIn('genres', response.context)
        self.assertIn('pagination', response.context)
        self.assertEqual(response.context['pagination']['current_page'], 2)

    def test_movie_detail(self):
        response = self.client.get('/movies/157336/')
        self.assertEqual(response.status_code, 200)
        self.assertIn('movie', response.context)
        self.assertEqual(response.context['movie']['id'], 157336)
        self.assertIn('theatrical_release_display', response.context['movie'])
        self.assertIn('ott_release_display', response.context['movie'])
        content = response.content.decode('utf-8')
        self.assertIn('OTT:', content)

    def test_series_detail_air_dates_rendering(self):
        response = self.client.get('/series/1399/')
        self.assertEqual(response.status_code, 200)
        self.assertIn('first_air_display', response.context['series'])
        content = response.content.decode('utf-8')
        self.assertIn('Premiere:', content)

    def test_series_browse(self):
        response = self.client.get('/series/?category=trending&page=1')
        self.assertEqual(response.status_code, 200)
        self.assertIn('series_list', response.context)
        self.assertIn('genres', response.context)
        self.assertIn('pagination', response.context)

    def test_series_detail(self):
        response = self.client.get('/series/1399/')
        self.assertEqual(response.status_code, 200)
        self.assertIn('series', response.context)
        self.assertEqual(response.context['series']['id'], 1399)

    def test_season_episodes(self):
        response = self.client.get('/series/1399/season/1/')
        self.assertEqual(response.status_code, 200)
        self.assertIn('episodes', response.context)

    def test_search_results(self):
        response = self.client.get('/search/?q=Interstellar')
        self.assertEqual(response.status_code, 200)
        self.assertIn('results', response.context)

    def test_search_with_age_rating(self):
        response = self.client.get('/search/?q=Interstellar rating:PG-13')
        self.assertEqual(response.status_code, 200)
        self.assertIn('results', response.context)
        self.assertEqual(response.context['selected_rating'], 'PG-13')

    def test_search_standalone_rating_query(self):
        response = self.client.get('/search/?q=PG-13')
        self.assertEqual(response.status_code, 200)
        self.assertIn('results', response.context)
        self.assertEqual(response.context['selected_rating'], 'PG-13')

        response2 = self.client.get('/search/?q=t=R')
        self.assertEqual(response2.status_code, 200)
        self.assertIn('results', response2.context)
        self.assertEqual(response2.context['selected_rating'], 'R')

    def test_search_suggest(self):
        response = self.client.get('/search/suggest/?q=Dune')
        self.assertEqual(response.status_code, 200)
        self.assertIn('categorized', response.context)

    def test_gta_vi_search_and_detail(self):
        response = self.client.get('/search/?q=GTA+VI')
        self.assertEqual(response.status_code, 200)
        self.assertIn('results', response.context)
        self.assertTrue(any(r.get('id') in [1744462, 1222222] for r in response.context['results']))

        detail_resp = self.client.get('/movies/1744462/')
        self.assertEqual(detail_resp.status_code, 200)
        self.assertEqual(detail_resp.context['movie']['title'], "Grand Theft Auto VI: An Extended Look")

    def test_discover_view(self):
        response = self.client.get('/discover/?type=movie&genre=28&rating=7.0&page=2')
        self.assertEqual(response.status_code, 200)
        self.assertIn('results', response.context)
        self.assertIn('genres', response.context)
        self.assertIn('pagination', response.context)
        self.assertEqual(response.context['pagination']['current_page'], 2)
        self.assertEqual(response.context['media_type'], 'movie')

    def test_surprise_me_redirect(self):
        response = self.client.get('/surprise-me/?type=movie')
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.url.startswith('/movies/') or response.url.startswith('/series/'))

    def test_genres_view(self):
        response = self.client.get('/genres/')
        self.assertEqual(response.status_code, 200)
        self.assertIn('genres', response.context)

    def test_discover_with_language_and_certification(self):
        response = self.client.get('/discover/?type=movie&language=ja&certification=PG-13')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['selected_language'], 'ja')
        self.assertEqual(response.context['selected_certification'], 'PG-13')

    def test_kids_profile_discover_enforcement(self):
        self.client.login(username='cataloguser', password='password123')
        from apps.accounts.models import UserProfile
        kids_profile = UserProfile.objects.create(user=self.user, name='Kids', is_kids=True)
        session = self.client.session
        session['active_profile_id'] = kids_profile.id
        session.save()

        response = self.client.get('/discover/?type=movie')
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['is_kids_mode'])

    def test_person_detail_view(self):
        response = self.client.get('/person/10297/') # Matthew McConaughey / actor mock
        self.assertEqual(response.status_code, 200)
        self.assertIn('person', response.context)
        self.assertIn('credits', response.context)
        self.assertIn('counts', response.context)
        self.assertIn('role_options', response.context)
        self.assertIn('type_options', response.context)
        self.assertIn('sort_options', response.context)
        content = response.content.decode('utf-8')
        self.assertIn('Complete Filmography', content)
        self.assertIn('Matthew McConaughey', content)

    def test_person_detail_role_filtering(self):
        """Verifies filtering by role (directing, acting) on /person/<id>/."""
        # Mock person with both directing and acting credits
        from unittest.mock import patch
        mock_person = {
            'id': 999,
            'name': 'Multi Artist',
            'biography': 'A multi-talented director and actor.',
            'profile_path': None,
            'known_for_department': 'Directing',
            'combined_credits': {
                'cast': [
                    {
                        'id': 101,
                        'title': 'Actor Film',
                        'character': 'Hero',
                        'media_type': 'movie',
                        'release_date': '2020-01-01',
                        'vote_average': 8.0,
                        'vote_count': 500
                    }
                ],
                'crew': [
                    {
                        'id': 202,
                        'title': 'Director Film',
                        'job': 'Director',
                        'department': 'Directing',
                        'media_type': 'movie',
                        'release_date': '2022-01-01',
                        'vote_average': 8.5,
                        'vote_count': 1000
                    }
                ]
            }
        }
        with patch.object(TMDBClient, 'get_person', return_value=mock_person):
            # Test directing filter
            res_dir = self.client.get('/person/999/?role=directing')
            self.assertEqual(res_dir.status_code, 200)
            self.assertEqual(res_dir.context['selected_role'], 'directing')
            self.assertEqual(len(res_dir.context['credits']), 1)
            self.assertEqual(res_dir.context['credits'][0]['id'], 202)
            self.assertTrue(res_dir.context['credits'][0]['is_director'])

            # Test acting filter
            res_act = self.client.get('/person/999/?role=acting')
            self.assertEqual(res_act.status_code, 200)
            self.assertEqual(res_act.context['selected_role'], 'acting')
            self.assertEqual(len(res_act.context['credits']), 1)
            self.assertEqual(res_act.context['credits'][0]['id'], 101)
            self.assertTrue(res_act.context['credits'][0]['is_actor'])

    def test_person_detail_format_and_sort(self):
        """Verifies media format (movie/tv) and sorting on /person/<id>/."""
        from unittest.mock import patch
        mock_person = {
            'id': 888,
            'name': 'Format Artist',
            'biography': 'Bio text.',
            'profile_path': None,
            'known_for_department': 'Acting',
            'combined_credits': {
                'cast': [
                    {
                        'id': 301,
                        'title': 'Older Movie',
                        'character': 'Lead',
                        'media_type': 'movie',
                        'release_date': '2010-05-01',
                        'vote_average': 7.0,
                        'vote_count': 100
                    },
                    {
                        'id': 302,
                        'title': 'Newer Movie',
                        'character': 'Lead',
                        'media_type': 'movie',
                        'release_date': '2023-08-01',
                        'vote_average': 9.0,
                        'vote_count': 2000
                    },
                    {
                        'id': 303,
                        'name': 'TV Drama Series',
                        'character': 'Recurring',
                        'media_type': 'tv',
                        'first_air_date': '2021-03-01',
                        'vote_average': 8.5,
                        'vote_count': 800
                    }
                ],
                'crew': []
            }
        }
        with patch.object(TMDBClient, 'get_person', return_value=mock_person):
            # Test format filter: tv
            res_tv = self.client.get('/person/888/?type=tv')
            self.assertEqual(res_tv.status_code, 200)
            self.assertEqual(len(res_tv.context['credits']), 1)
            self.assertEqual(res_tv.context['credits'][0]['media_type'], 'tv')

            # Test format filter: movie with sort: newest
            res_sort = self.client.get('/person/888/?type=movie&sort=newest')
            self.assertEqual(res_sort.status_code, 200)
            self.assertEqual(len(res_sort.context['credits']), 2)
            self.assertEqual(res_sort.context['credits'][0]['id'], 302)  # 2023
            self.assertEqual(res_sort.context['credits'][1]['id'], 301)  # 2010

    def test_person_detail_htmx_partial_grid(self):
        """Verifies HTMX partial grid endpoint returns only the grid fragment without full page shell."""
        response = self.client.get('/person/10297/?role=acting&partial=grid', HTTP_HX_REQUEST='true')
        self.assertEqual(response.status_code, 200)
        content = response.content.decode('utf-8')
        self.assertIn('person-filmography-grid-container', content)
        self.assertNotIn('<!DOCTYPE html>', content)

    def test_person_detail_favorite_context(self):
        """Verifies person detail view correctly evaluates and exposes is_favorite boolean."""
        from django.contrib.auth.models import User
        from apps.library.models import FavoritePerson
        user = User.objects.create_user(username='personfan', password='password123')
        self.client.login(username='personfan', password='password123')

        # Initially not favorited
        res1 = self.client.get('/person/10297/')
        self.assertEqual(res1.status_code, 200)
        self.assertFalse(res1.context['is_favorite'])

        # Favorite the artist
        FavoritePerson.objects.create(user=user, person_id=10297, name='Matthew McConaughey')
        res2 = self.client.get('/person/10297/')
        self.assertEqual(res2.status_code, 200)
        self.assertTrue(res2.context['is_favorite'])

    def test_trailer_api(self):
        response = self.client.get('/trailer/movie/550/')
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertIn('trailer_key', data)
        self.assertEqual(data['tmdb_id'], 550)
        self.assertEqual(data['media_type'], 'movie')

    def test_movie_detail_trailer_context(self):
        response = self.client.get('/movies/550/')
        self.assertEqual(response.status_code, 200)
        self.assertIn('trailer_key', response.context)

    def test_franchise_collection_context(self):
        response = self.client.get('/movies/245891/')
        self.assertEqual(response.status_code, 200)
        self.assertIn('collection', response.context)
        col = response.context['collection']
        if col:
            self.assertIn('parts', col)
            self.assertTrue(len(col['parts']) >= 1)
            has_current = any(p.get('is_current') for p in col['parts'])
            self.assertTrue(has_current)

    def test_movie_browse_with_audience_filter(self):
        response = self.client.get('/movies/?category=popular&genre=35&audience=live_action&sort=popularity.desc')
        self.assertEqual(response.status_code, 200)
        self.assertIn('movies', response.context)
        self.assertEqual(response.context['selected_audience'], 'live_action')
        self.assertEqual(response.context['selected_genre'], '35')
        self.assertEqual(response.context['selected_category'], 'popular')

    def test_series_browse_with_tv_genre_and_audience(self):
        response = self.client.get('/series/?category=popular&genre=10759&audience=mature')
        self.assertEqual(response.status_code, 200)
        self.assertIn('series_list', response.context)
        self.assertEqual(response.context['selected_audience'], 'mature')
        self.assertEqual(response.context['selected_genre'], '10759')
        # Ensure TV genres are provided
        tv_genre_names = [g['name'] for g in response.context['genres']]
        self.assertIn('Action & Adventure', tv_genre_names)

    def test_genres_view_with_tv_type(self):
        response = self.client.get('/genres/?type=tv')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['active_type'], 'tv')
        self.assertIn('tv_genres', response.context)
        self.assertIn('movie_genres', response.context)

    def test_mega_season_partitioning(self):
        from apps.catalog.views import get_series_season_partitions
        mock_series_mega = {
            'number_of_seasons': 1,
            'seasons': [{'season_number': 1, 'name': 'Season 1', 'episode_count': 4808}]
        }
        partitions = get_series_season_partitions(mock_series_mega)
        self.assertEqual(len(partitions), 49)
        self.assertEqual(partitions[0]['name'], 'Season 1')
        self.assertEqual(partitions[0]['range_label'], 'Eps 1–100')
        self.assertEqual(partitions[0]['start_episode'], 1)
        self.assertEqual(partitions[0]['end_episode'], 100)
        self.assertEqual(partitions[48]['name'], 'Season 49')
        self.assertEqual(partitions[48]['range_label'], 'Eps 4801–4808')
        self.assertEqual(partitions[48]['episode_count'], 8)

    def test_standard_season_partitioning(self):
        from apps.catalog.views import get_series_season_partitions
        mock_series_std = {
            'number_of_seasons': 3,
            'seasons': [
                {'season_number': 1, 'name': 'Season 1', 'episode_count': 10},
                {'season_number': 2, 'name': 'Season 2', 'episode_count': 12},
                {'season_number': 3, 'name': 'Season 3', 'episode_count': 8},
            ]
        }
        partitions = get_series_season_partitions(mock_series_std)
        self.assertEqual(len(partitions), 3)
        self.assertFalse(partitions[0]['is_chunked'])
        self.assertEqual(partitions[0]['name'], 'Season 1')

    def test_tmkoc_series_detail_and_season_episodes(self):
        # Taarak Mehta Ka Ooltah Chashmah TMDB ID: 8630
        response = self.client.get('/series/8630/')
        self.assertEqual(response.status_code, 200)
        self.assertIn('seasons', response.context)
        # Should be partitioned into 49 seasons
        self.assertEqual(len(response.context['seasons']), 49)
        # Season 1 should have 100 episodes
        self.assertEqual(len(response.context['episodes']), 100)

        # Test fetching Season 2 (episodes 101 to 200)
        season_2_resp = self.client.get('/series/8630/season/2/')
        self.assertEqual(season_2_resp.status_code, 200)
        eps = season_2_resp.context['episodes']
        self.assertEqual(len(eps), 100)
        self.assertEqual(eps[0]['episode_number'], 101)
        self.assertEqual(eps[-1]['episode_number'], 200)

    def test_search_empty_query(self):
        response = self.client.get('/search/?q=')
        self.assertEqual(response.status_code, 200)
        self.assertIn('results', response.context)
        self.assertEqual(len(response.context['results']), 0)

    def test_trailer_api_tv_series(self):
        response = self.client.get('/trailer/tv/1399/')
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertIn('trailer_key', data)
        self.assertEqual(data['tmdb_id'], 1399)
        self.assertEqual(data['media_type'], 'tv')

    def test_surprise_me_tv_type(self):
        response = self.client.get('/surprise-me/?type=tv')
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.url.startswith('/series/'))

    def test_movie_browse_sort_ratings(self):
        response = self.client.get('/movies/?category=popular&sort=vote_average.desc')
        self.assertEqual(response.status_code, 200)
        self.assertIn('movies', response.context)
        self.assertEqual(response.context['selected_sort'], 'vote_average.desc')

    def test_genres_empty_state(self):
        """Verifies empty state is rendered when genres list is empty."""
        from unittest.mock import patch
        with patch('apps.tmdb.client.TMDBClient.get_genres_list', return_value=[]):
            response = self.client.get('/genres/')
            self.assertEqual(response.status_code, 200)
            html = response.content.decode('utf-8')
            self.assertIn('Genres Unavailable', html)
            self.assertIn('Check Connection & Retry', html)

    def test_series_detail_season_episode_count_badges(self):
        """Verifies that season tabs display episode counts and render horizontal scroll controls."""
        response = self.client.get('/series/1399/')
        self.assertEqual(response.status_code, 200)
        html = response.content.decode('utf-8')

        # Verify season tabs track and horizontal navigation controls are present
        self.assertIn('id="season-tabs-track"', html)
        self.assertIn('id="season-rail-prev-btn"', html)
        self.assertIn('id="season-rail-next-btn"', html)
        self.assertIn('id="season-rail-fade-left"', html)
        self.assertIn('id="season-rail-fade-right"', html)

        # Verify episode count text exists on buttons
        self.assertTrue('Episode' in html or 'Episodes' in html)

    def test_card_click_to_details_navigation(self):
        """Verifies movie and TV series cards include navigateToCard click handler and data-card-url attributes."""
        # Test movie browse cards
        res_movie = self.client.get('/movies/')
        self.assertEqual(res_movie.status_code, 200)
        html_movie = res_movie.content.decode('utf-8')
        self.assertIn('navigateToCard(event,', html_movie)
        self.assertIn('data-card-url="/movies/', html_movie)
        self.assertIn('event.stopPropagation();', html_movie)

        # Test TV browse cards
        res_tv = self.client.get('/series/')
        self.assertEqual(res_tv.status_code, 200)
        html_tv = res_tv.content.decode('utf-8')
        self.assertIn('navigateToCard(event,', html_tv)
        self.assertIn('data-card-url="/series/', html_tv)

    def test_detail_hero_viewport_fit_and_framing(self):
        """Verifies movie and series detail views render responsive full-bleed hero framing without cutoffs or overlaps."""
        # Test movie detail hero
        res_movie = self.client.get('/movies/299534/')
        self.assertEqual(res_movie.status_code, 200)
        html_movie = res_movie.content.decode('utf-8')
        self.assertIn('md:min-h-[100svh]', html_movie)
        self.assertIn('max-h-[1080px]', html_movie)
        self.assertIn('min-h-[300px]', html_movie)
        self.assertIn('object-top', html_movie)
        self.assertIn('aspect-[2/3]', html_movie)
        self.assertIn('w-44', html_movie)
        self.assertIn('md:w-56', html_movie)
        self.assertNotIn('md:h-[80vh]', html_movie)
        self.assertNotIn('md:-mt-80', html_movie)

        # Test TV series detail hero
        res_tv = self.client.get('/series/1399/')
        self.assertEqual(res_tv.status_code, 200)
        html_tv = res_tv.content.decode('utf-8')
        self.assertIn('md:min-h-[100svh]', html_tv)
        self.assertIn('max-h-[1080px]', html_tv)
        self.assertIn('min-h-[300px]', html_tv)
        self.assertIn('object-top', html_tv)
        self.assertIn('aspect-[2/3]', html_tv)
        self.assertIn('w-44', html_tv)
        self.assertIn('md:w-56', html_tv)
        self.assertNotIn('md:h-[80vh]', html_tv)
        self.assertNotIn('md:-mt-80', html_tv)

    def test_rail_navigation_controls_and_boundary_isolation(self):
        """Verifies horizontal rails include boundary-isolated next/prev buttons and navigateToCard exclusions."""
        res = self.client.get('/')
        self.assertEqual(res.status_code, 200)
        html = res.content.decode('utf-8')

        # 1. Verify rail-prev-btn starts with is-hidden !hidden so it is hidden at scrollLeft = 0
        self.assertIn('rail-prev-btn is-hidden !hidden', html)

        # 2. Verify rail-next-btn exists on rails with proper accessibility label
        self.assertIn('rail-next-btn', html)
        self.assertIn('aria-label="Scroll right"', html)

        # 3. Verify CSS rules for rail button visibility and pointer events are injected
        self.assertIn('.rail-prev-btn, .rail-next-btn { pointer-events: auto !important; }', html)
        self.assertIn('.rail-prev-btn.is-hidden, .rail-next-btn.is-hidden', html)

        # 4. Verify navigateToCard explicitly guards against clicks from rail-next-btn and rail-prev-btn
        self.assertIn('.rail-next-btn, .rail-prev-btn', html)

    def test_browse_and_discover_release_date_sort_options(self):
        """Verifies movies, series, and discover views include newest and oldest release date sort options."""
        res_movies = self.client.get('/movies/?sort=primary_release_date.asc')
        self.assertEqual(res_movies.status_code, 200)
        html_movies = res_movies.content.decode('utf-8')
        self.assertIn('value="primary_release_date.desc"', html_movies)
        self.assertIn('value="primary_release_date.asc"', html_movies)
        self.assertIn('Release Date (Newest)', html_movies)
        self.assertIn('Release Date (Oldest)', html_movies)

        res_series = self.client.get('/series/?sort=first_air_date.asc')
        self.assertEqual(res_series.status_code, 200)
        html_series = res_series.content.decode('utf-8')
        self.assertIn('value="first_air_date.desc"', html_series)
        self.assertIn('value="first_air_date.asc"', html_series)
        self.assertIn('Release Date (Newest)', html_series)
        self.assertIn('Release Date (Oldest)', html_series)

        res_discover = self.client.get('/discover/?type=tv&sort=primary_release_date.asc')
        self.assertEqual(res_discover.status_code, 200)
        html_discover = res_discover.content.decode('utf-8')
        self.assertIn('value="primary_release_date.desc"', html_discover)
        self.assertIn('value="primary_release_date.asc"', html_discover)

    def test_guest_card_and_detail_account_actions_prompt_login(self):
        """Verifies account buttons on cards and detail views stay visible to guests and invoke promptAuthModal."""
        self.client.logout()

        # 1. Movie catalog cards render all action buttons with promptAuthModal triggers
        res_movies = self.client.get('/movies/')
        self.assertEqual(res_movies.status_code, 200)
        html_movies = res_movies.content.decode('utf-8')
        self.assertIn('promptAuthModal', html_movies)
        self.assertIn('id="auth-prompt-modal"', html_movies)
        self.assertIn('Sign In to Continue', html_movies)
        self.assertIn('/accounts/login/?next=', html_movies)

        # 2. Movie detail view hero action buttons prompt login when unauthenticated
        res_detail = self.client.get('/movies/157336/')
        self.assertEqual(res_detail.status_code, 200)
        html_detail = res_detail.content.decode('utf-8')
        self.assertIn("promptAuthModal('Add to My List'", html_detail)
        self.assertIn("promptAuthModal('Mark as Watched'", html_detail)
        self.assertIn("promptAuthModal('Rate Titles'", html_detail)
        self.assertIn('id="auth-prompt-modal"', html_detail)

        # 3. Authenticated users still have active HTMX endpoints
        self.client.login(username='cataloguser', password='password123')
        res_auth = self.client.get('/movies/157336/')
        self.assertEqual(res_auth.status_code, 200)
        html_auth = res_auth.content.decode('utf-8')
        self.assertIn('hx-post="/library/toggle/"', html_auth)
        self.assertIn('/progress/mark-watched/', html_auth)

    def test_canonical_movie_alias_redirects_and_search_deduplication(self):
        """Verifies stale stubs redirect to live entries, and live editions render independently with linked parents."""
        # 1. Stale/deleted duplicate stub ID 1824694 redirects to live TMDB entry 1824935
        res_movie_stale = self.client.get('/movies/1824694/')
        self.assertEqual(res_movie_stale.status_code, 302)
        self.assertEqual(res_movie_stale.url, '/movies/1824935/')

        # 2. Watch URL for stale stub ID redirects to live entry watch URL
        res_watch_stale = self.client.get('/watch/movie/1824694/?server=vidlink')
        self.assertEqual(res_watch_stale.status_code, 302)
        self.assertEqual(res_watch_stale.url, '/watch/movie/1824935/?server=vidlink')

        # 3. Live edition 1824935 renders independently without redirecting away
        res_live = self.client.get('/movies/1824935/')
        self.assertEqual(res_live.status_code, 200)
        html_live = res_live.content.decode('utf-8')
        self.assertIn('Avengers Endgame: Encore', html_live)
        self.assertIn('/movies/299534/', html_live)  # Links to parent theatrical cut

        # 4. Live edition watch page renders independently and links to original cut
        res_live_watch = self.client.get('/watch/movie/1824935/')
        self.assertEqual(res_live_watch.status_code, 200)
        html_live_watch = res_live_watch.content.decode('utf-8')
        self.assertIn('Avengers Endgame: Encore', html_live_watch)
        self.assertIn('/watch/movie/299534/', html_live_watch)

    def test_guest_catalog_cache_control_headers(self):
        """Verifies unauthenticated guest requests to catalog browse views receive public Cache-Control headers."""
        res_movies = self.client.get('/movies/')
        self.assertEqual(res_movies.status_code, 200)
        self.assertIn('Cache-Control', res_movies.headers)
        self.assertIn('public', res_movies.headers['Cache-Control'])
        self.assertIn('max-age=180', res_movies.headers['Cache-Control'])

        res_series = self.client.get('/series/')
        self.assertEqual(res_series.status_code, 200)
        self.assertIn('Cache-Control', res_series.headers)
        self.assertIn('public', res_series.headers['Cache-Control'])

    def test_multi_select_genre_filtering_movies(self):
        """Verifies multi-genre filtering on /movies/?genre=28,878 populates selected_genres and active_genres_info."""
        response = self.client.get('/movies/?genre=28,878')
        self.assertEqual(response.status_code, 200)
        self.assertIn('selected_genres', response.context)
        self.assertEqual(response.context['selected_genres'], ['28', '878'])
        self.assertIn('active_genres_info', response.context)
        active_names = [g['name'] for g in response.context['active_genres_info']]
        self.assertIn('Action', active_names)
        self.assertIn('Sci-Fi', active_names)
        html = response.content.decode('utf-8')
        self.assertIn('(2 selected)', html)
        self.assertIn('Reset to All', html)

    def test_multi_select_genre_filtering_series(self):
        """Verifies multi-genre filtering on /series/?genre=10759,10765 populates active genres and toggle URLs."""
        response = self.client.get('/series/?genre=10759,10765')
        self.assertEqual(response.status_code, 200)
        self.assertIn('selected_genres', response.context)
        self.assertEqual(response.context['selected_genres'], ['10759', '10765'])
        html = response.content.decode('utf-8')
        self.assertIn('(2 selected)', html)
        self.assertIn('Reset to All', html)

    def test_resolve_multi_genre_media_mapping(self):
        """Verifies TMDBClient _resolve_genre_for_media_type cleanly translates multi-genre comma strings."""
        from apps.tmdb.client import TMDBClient
        client = TMDBClient()
        # Movie action (28) -> TV action & adventure (10759)
        # Movie sci-fi (878) -> TV sci-fi & fantasy (10765)
        resolved_tv = client._resolve_genre_for_media_type('28,878', media_type='tv')
        self.assertEqual(resolved_tv, '10759,10765')

        # Movie media type preserves movie genres
        resolved_movie = client._resolve_genre_for_media_type('28,878', media_type='movie')
        self.assertEqual(resolved_movie, '28,878')

    def test_quick_peek_modal_and_card_attributes(self):
        """Verifies Phase 4 Quick Peek modal elements and rich card data attributes on catalog pages."""
        res_movies = self.client.get('/movies/')
        self.assertEqual(res_movies.status_code, 200)
        html_movies = res_movies.content.decode('utf-8')

        # Modal dialog and controls in base template
        self.assertIn('id="quick-peek-modal"', html_movies)
        self.assertIn('id="quick-peek-backdrop"', html_movies)
        self.assertIn('id="quick-peek-watch-btn"', html_movies)
        self.assertIn('id="quick-peek-detail-btn"', html_movies)
        self.assertIn('id="quick-peek-trailer-btn"', html_movies)
        self.assertIn('closeQuickPeekModal()', html_movies)

        # Card attributes and peek triggers
        self.assertIn('data-overview=', html_movies)
        self.assertIn('data-rating=', html_movies)
        self.assertIn('data-age-rating=', html_movies)
        self.assertIn('openQuickPeek', html_movies)

        # Verify series browse also contains modal and card attributes
        res_series = self.client.get('/series/')
        self.assertEqual(res_series.status_code, 200)
        html_series = res_series.content.decode('utf-8')
        self.assertIn('id="quick-peek-modal"', html_series)
        self.assertIn('data-media-type="tv"', html_series)
        self.assertIn('openQuickPeek', html_series)

    def test_catalog_grid_list_view_switcher(self):
        """Verifies Phase 4 2-segment Grid vs. Compact Detail List layout switcher on /movies/ and /series/."""
        res_movies = self.client.get('/movies/')
        self.assertEqual(res_movies.status_code, 200)
        html_movies = res_movies.content.decode('utf-8')

        self.assertIn('id="catalog-grid"', html_movies)
        self.assertIn('id="catalog-view-grid-btn"', html_movies)
        self.assertIn('id="catalog-view-list-btn"', html_movies)
        self.assertIn("setCatalogView('grid')", html_movies)
        self.assertIn("setCatalogView('list')", html_movies)

        res_series = self.client.get('/series/')
        self.assertEqual(res_series.status_code, 200)
        html_series = res_series.content.decode('utf-8')

        self.assertIn('id="catalog-grid"', html_series)
        self.assertIn('id="catalog-view-grid-btn"', html_series)
        self.assertIn('id="catalog-view-list-btn"', html_series)
        self.assertIn("setCatalogView('grid')", html_series)
        self.assertIn("setCatalogView('list')", html_series)

    def test_movie_browse_duration_and_decade_filtering(self):
        """Verifies Priority 2 Duration & Release Decade filter chips on /movies/."""
        # 1. Test Duration filter (Under 90m)
        res_dur = self.client.get('/movies/?duration=under_90')
        self.assertEqual(res_dur.status_code, 200)
        self.assertEqual(res_dur.context['selected_duration'], 'under_90')
        self.assertIsNotNone(res_dur.context['active_duration_info'])
        self.assertEqual(res_dur.context['active_duration_info']['label'], 'Under 90m')
        html_dur = res_dur.content.decode('utf-8')
        self.assertIn('Under 90m', html_dur)
        self.assertIn('Duration:', html_dur)
        self.assertIn('id="active-filter-chips"', html_dur)

        # 2. Test Decade filter (2010s)
        res_dec = self.client.get('/movies/?decade=2010s')
        self.assertEqual(res_dec.status_code, 200)
        self.assertEqual(res_dec.context['selected_decade'], '2010s')
        self.assertIsNotNone(res_dec.context['active_decade_info'])
        self.assertEqual(res_dec.context['active_decade_info']['label'], '2010s')
        html_dec = res_dec.content.decode('utf-8')
        self.assertIn('Decade: 2010s', html_dec)

        # 3. Test Combined Duration + Decade + Genre filter
        res_combo = self.client.get('/movies/?duration=90_120&decade=2020s&genre=28')
        self.assertEqual(res_combo.status_code, 200)
        self.assertEqual(res_combo.context['selected_duration'], '90_120')
        self.assertEqual(res_combo.context['selected_decade'], '2020s')
        self.assertIn('28', res_combo.context['selected_genres'])
        html_combo = res_combo.content.decode('utf-8')
        self.assertIn('Duration: 90–120m', html_combo)
        self.assertIn('Decade: 2020s', html_combo)

    def test_series_browse_duration_and_decade_filtering(self):
        """Verifies Priority 2 Duration & Release Decade filter chips on /series/."""
        # 1. Test TV Episode Duration filter (Under 30m)
        res_dur = self.client.get('/series/?duration=under_30')
        self.assertEqual(res_dur.status_code, 200)
        self.assertEqual(res_dur.context['selected_duration'], 'under_30')
        self.assertIsNotNone(res_dur.context['active_duration_info'])
        self.assertEqual(res_dur.context['active_duration_info']['label'], 'Under 30m')
        html_dur = res_dur.content.decode('utf-8')
        self.assertIn('Under 30m', html_dur)
        self.assertIn('Duration: Under 30m', html_dur)

        # 2. Test TV Decade filter (Classics)
        res_dec = self.client.get('/series/?decade=classics')
        self.assertEqual(res_dec.status_code, 200)
        self.assertEqual(res_dec.context['selected_decade'], 'classics')
        self.assertIsNotNone(res_dec.context['active_decade_info'])
        self.assertEqual(res_dec.context['active_decade_info']['label'], 'Classics')
        html_dec = res_dec.content.decode('utf-8')
        self.assertIn('Decade: Classics', html_dec)

    def test_tmdb_client_duration_and_decade_parameter_resolution(self):
        """Verifies TMDBClient discover_content resolves duration and decade to correct TMDB API query bounds."""
        from unittest.mock import patch
        client = TMDBClient()

        # Movie: under_90 and 2010s
        with patch.object(client, '_fetch_paginated_24', return_value=[]) as mock_fetch:
            client.discover_content(media_type='movie', duration='under_90', decade='2010s')
            mock_fetch.assert_called_once()
            _, kwargs = mock_fetch.call_args
            params = mock_fetch.call_args[0][1]
            self.assertEqual(params.get('with_runtime.lte'), '90')
            self.assertEqual(params.get('primary_release_date.gte'), '2010-01-01')
            self.assertEqual(params.get('primary_release_date.lte'), '2019-12-31')

        # Movie: over_120 and classics
        with patch.object(client, '_fetch_paginated_24', return_value=[]) as mock_fetch:
            client.discover_content(media_type='movie', duration='over_120', decade='classics')
            params = mock_fetch.call_args[0][1]
            self.assertEqual(params.get('with_runtime.gte'), '120')
            self.assertEqual(params.get('primary_release_date.lte'), '1989-12-31')

        # TV: under_30 and 2020s
        with patch.object(client, '_fetch_paginated_24', return_value=[]) as mock_fetch:
            client.discover_content(media_type='tv', duration='under_30', decade='2020s')
            params = mock_fetch.call_args[0][1]
            self.assertEqual(params.get('with_runtime.lte'), '30')
            self.assertEqual(params.get('first_air_date.gte'), '2020-01-01')
            self.assertLessEqual(params.get('first_air_date.lte'), '2029-12-31')

        # TV: 30_60 and 2010s
        with patch.object(client, '_fetch_paginated_24', return_value=[]) as mock_fetch:
            client.discover_content(media_type='tv', duration='30_60', decade='2010s')
            params = mock_fetch.call_args[0][1]
            self.assertEqual(params.get('with_runtime.gte'), '30')
            self.assertEqual(params.get('with_runtime.lte'), '60')
            self.assertEqual(params.get('first_air_date.gte'), '2010-01-01')
            self.assertEqual(params.get('first_air_date.lte'), '2019-12-31')

    def test_collections_hub_anonymous(self):
        """Verifies /collections/ renders properly for anonymous visitors with cache headers and curated sagas."""
        response = self.client.get('/collections/')
        self.assertEqual(response.status_code, 200)
        self.assertIn('franchises', response.context)
        self.assertIn('hero_franchise', response.context)
        self.assertIn('categories', response.context)
        self.assertIn('status_options', response.context)
        self.assertIn('sort_options', response.context)
        self.assertTrue(len(response.context['franchises']) >= 5)
        self.assertIn('Cache-Control', response.headers)
        self.assertIn('public', response.headers['Cache-Control'])
        content = response.content.decode('utf-8')
        self.assertIn('Cinematic Sagas', content)
        self.assertIn('/collections/', content)

    def test_collections_hub_authenticated_progress_and_status_filter(self):
        """Verifies /collections/ tracks user progress and properly filters by progress status."""
        from apps.accounts.models import UserProfile
        from apps.watch.models import WatchProgress

        profile, _ = UserProfile.objects.get_or_create(user=self.user, defaults={'name': 'Main'})
        self.client.login(username='cataloguser', password='password123')
        session = self.client.session
        session['active_profile_id'] = profile.id
        session.save()

        # Mark one part of Avengers saga as watched
        client = TMDBClient()
        avengers_col = client.get_collection(86311)
        part_id = avengers_col['parts'][0]['id']
        WatchProgress.objects.create(
            user=self.user,
            profile=profile,
            tmdb_id=part_id,
            media_type='movie',
            completed=True,
            position_seconds=7200,
            duration_seconds=7200
        )

        response = self.client.get('/collections/')
        self.assertEqual(response.status_code, 200)
        avengers_item = next((f for f in response.context['franchises'] if f['id'] == 86311), None)
        self.assertIsNotNone(avengers_item)
        self.assertGreaterEqual(avengers_item['watched_count'], 1)
        self.assertTrue(avengers_item['is_in_progress'] or avengers_item['is_all_watched'])

        # Test status filter: in_progress
        res_in_prog = self.client.get('/collections/?status=in_progress')
        self.assertEqual(res_in_prog.status_code, 200)
        in_prog_ids = [f['id'] for f in res_in_prog.context['franchises']]
        if avengers_item['is_in_progress']:
            self.assertIn(86311, in_prog_ids)

    def test_collections_hub_category_and_sorting(self):
        """Verifies filtering by category and sorting on /collections/."""
        # Category filter: superhero
        res_superhero = self.client.get('/collections/?category=superhero')
        self.assertEqual(res_superhero.status_code, 200)
        for f in res_superhero.context['franchises']:
            self.assertEqual(f['category'], 'superhero')

        # Category filter: scifi
        res_scifi = self.client.get('/collections/?category=scifi')
        self.assertEqual(res_scifi.status_code, 200)
        for f in res_scifi.context['franchises']:
            self.assertEqual(f['category'], 'scifi')

        # Sort: movies_count
        res_sort = self.client.get('/collections/?sort=movies_count')
        self.assertEqual(res_sort.status_code, 200)
        franchises = res_sort.context['franchises']
        part_counts = [f['total_parts'] for f in franchises]
        self.assertEqual(part_counts, sorted(part_counts, reverse=True))

    def test_collection_detail_view_and_redirect(self):
        """Verifies /collections/<id>/ displays chapter timeline and invalid IDs redirect cleanly."""
        response = self.client.get('/collections/86311/')
        self.assertEqual(response.status_code, 200)
        self.assertIn('collection', response.context)
        self.assertIn('parts', response.context)
        self.assertIn('universe', response.context)
        self.assertTrue(len(response.context['parts']) >= 1)
        content = response.content.decode('utf-8')
        self.assertIn('Chronological Release Order', content)
        self.assertIn('Chapter 1', content)

        # Invalid collection ID redirects to hub
        from unittest.mock import patch
        with patch.object(TMDBClient, 'get_collection', return_value=None):
            res_invalid = self.client.get('/collections/99999999/')
            self.assertEqual(res_invalid.status_code, 302)
            self.assertEqual(res_invalid.url, '/collections/')

    def test_curated_franchise_ids_unique_and_accurate(self):
        """Verifies curated franchise registry has unique TMDB IDs and corrected saga mappings."""
        franchises = TMDBClient.CURATED_FRANCHISES
        ids = [f['id'] for f in franchises]
        self.assertEqual(len(ids), len(set(ids)), "Duplicate TMDB collection ID found in CURATED_FRANCHISES")
        self.assertGreaterEqual(len(franchises), 70)

        by_id = {f['id']: f['name'] for f in franchises}
        expected = {
            87359: 'Mission: Impossible Series',
            2344: 'The Matrix Saga',
            131292: 'Iron Man Trilogy',
            131295: 'Captain America Saga',
            131635: 'The Hunger Games Saga',
            230: 'The Godfather Trilogy',
            102322: 'Sherlock Holmes (Guy Ritchie)',
            1029834: 'Drishyam Saga (Hindi)',
            573436: 'Spider-Verse Saga',
            313086: 'The Conjuring Saga',
        }
        for col_id, expected_name in expected.items():
            self.assertIn(col_id, by_id)
            self.assertEqual(by_id[col_id], expected_name)

        categories = {f['category'] for f in franchises}
        for required_cat in ('superhero', 'scifi', 'action', 'animation', 'horror', 'indian', 'fantasy', 'adventure', 'classics'):
            self.assertIn(required_cat, categories)

    def test_collections_hub_live_tmdb_search_and_category_counts(self):
        """Verifies /collections/ exposes category counts and live TMDB search results excluding duplicates."""
        from unittest.mock import patch
        mock_live = [{
            'id': 999888,
            'name': 'Live Test Saga Collection',
            'tmdb_name': 'Live Test Saga Collection',
            'universe': 'TMDB Collection',
            'category': 'tmdb',
            'tagline': 'A live TMDB collection outside the curated registry.',
            'overview': 'A live TMDB collection outside the curated registry.',
            'featured': False,
            'is_live_search': True,
            'poster_path': '/testposter.jpg',
            'backdrop_path': '/testbackdrop.jpg',
            'parts': [{'id': 777111, 'title': 'Live Test Part 1', 'release_year': '2020', 'vote_average': 7.5}],
            'total_parts': 1,
            'release_span': '2020',
            'vote_average': 7.5,
            'parts_sample': [{'id': 777111, 'title': 'Live Test Part 1', 'poster_path': '/testposter.jpg'}],
        }]
        with patch.object(TMDBClient, 'search_collections', return_value=mock_live) as mock_search:
            res = self.client.get('/collections/?q=LiveTest')
            self.assertEqual(res.status_code, 200)
            mock_search.assert_called_once()
            self.assertEqual(len(res.context['tmdb_search_results']), 1)
            self.assertEqual(res.context['tmdb_search_results'][0]['id'], 999888)
            content = res.content.decode('utf-8')
            self.assertIn('More from TMDB', content)
            self.assertIn('Live Test Saga Collection', content)
            cat_ids = {c['id'] for c in res.context['categories']}
            self.assertIn('animation', cat_ids)
            self.assertIn('horror', cat_ids)
            self.assertIn('indian', cat_ids)
            self.assertTrue(all('count' in c for c in res.context['categories']))

    def test_curated_franchises_skips_caching_mock_fallbacks(self):
        """Ensures a transient TMDB failure returning is_mock=True never poisons the 6-hour list cache."""
        from unittest.mock import patch
        from django.core.cache import cache

        client = TMDBClient()
        TMDBClient._cache.clear()
        cache.clear()

        mock_col = {
            'id': 404609,
            'name': 'John Wick: The Baba Yaga Saga',
            'overview': 'Mock',
            'poster_path': '/gOa5QhSrMKB4HrBtNUSFz4OjuAT.jpg',
            'backdrop_path': '/fSwYa5q2xRkBoOOjueLpkLf3N1m.jpg',
            'parts': [{'id': 1, 'title': 'Ch1', 'release_year': '2012', 'vote_average': 8.1}],
            'is_mock': True,
        }
        with patch.object(TMDBClient, 'get_collection', return_value=mock_col):
            res = client.get_curated_franchises(category='action')
            self.assertTrue(len(res) >= 1)
            self.assertTrue(all(item.get('is_mock') for item in res))
            self.assertFalse(any(k.startswith('filvora_curated_franchises_v3_action_') for k in TMDBClient._cache))

    def test_spotlight_meta_api_returns_top_cast_and_user_state(self):
        """Verifies /spotlight/meta/<type>/<id>/ returns top cast, genres, runtime, and user library/watched state."""
        from unittest.mock import patch
        from apps.accounts.models import UserProfile
        from apps.watch.models import WatchProgress

        mock_movie = {
            'id': 550,
            'runtime': 139,
            'genres': [{'id': 18, 'name': 'Drama'}, {'id': 53, 'name': 'Thriller'}],
            'trailer_key': 'SUXWAEX2jlg',
            'credits': {
                'cast': [
                    {'id': 819, 'name': 'Edward Norton', 'character': 'The Narrator', 'profile_path': '/5XBzD5WuTyVQZeS4VI25z2moMeY.jpg'},
                    {'id': 287, 'name': 'Brad Pitt', 'character': 'Tyler Durden', 'profile_path': '/cckcYc2v0yh1tc9QjRelptcOBko.jpg'},
                ]
            }
        }
        with patch.object(TMDBClient, 'get_movie_details', return_value=mock_movie):
            # Anonymous request
            res_anon = self.client.get('/spotlight/meta/movie/550/')
            self.assertEqual(res_anon.status_code, 200)
            data = res_anon.json()
            self.assertEqual(data['runtime_label'], '2h 19m')
            self.assertEqual(data['genres'], ['Drama', 'Thriller'])
            self.assertEqual(len(data['top_cast']), 2)
            self.assertEqual(data['top_cast'][0]['name'], 'Edward Norton')
            self.assertFalse(data['in_library'])
            self.assertFalse(data['is_watched'])

            # Authenticated with library + watched
            profile, _ = UserProfile.objects.get_or_create(user=self.user, defaults={'name': 'Main'})
            self.client.login(username='cataloguser', password='password123')
            session = self.client.session
            session['active_profile_id'] = profile.id
            session.save()

            LibraryItem.objects.create(user=self.user, profile=profile, tmdb_id=550, media_type='movie')
            WatchProgress.objects.create(
                user=self.user, profile=profile, tmdb_id=550, media_type='movie',
                completed=True, position_seconds=7200, duration_seconds=7200
            )
            res_auth = self.client.get('/spotlight/meta/movie/550/')
            self.assertEqual(res_auth.status_code, 200)
            auth_data = res_auth.json()
            self.assertTrue(auth_data['in_library'])
            self.assertTrue(auth_data['is_watched'])

    def test_library_toggle_json_variant(self):
        """Verifies POST /library/toggle/ with variant=json returns JSON in_library status."""
        self.client.login(username='cataloguser', password='password123')
        res_add = self.client.post('/library/toggle/', {'tmdb_id': '550', 'media_type': 'movie', 'variant': 'json'})
        self.assertEqual(res_add.status_code, 200)
        self.assertTrue(res_add.json()['in_library'])

        res_rem = self.client.post('/library/toggle/', {'tmdb_id': '550', 'media_type': 'movie', 'variant': 'json'})
        self.assertEqual(res_rem.status_code, 200)
        self.assertFalse(res_rem.json()['in_library'])

    def test_episode_air_status_helper_edge_cases(self):
        """Verifies get_episode_air_status handles today, tomorrow, future, past, and TBA placeholders."""
        from datetime import date, timedelta
        from apps.catalog.utils import get_episode_air_status

        today = date(2026, 12, 25)

        s_today = get_episode_air_status({'episode_number': 1, 'name': 'Pilot', 'air_date': '2026-12-25'}, today=today)
        self.assertFalse(s_today['is_upcoming'])
        self.assertTrue(s_today['is_aired'])

        s_tomorrow = get_episode_air_status({'episode_number': 2, 'name': 'Episode 2', 'air_date': '2026-12-26'}, today=today)
        self.assertTrue(s_tomorrow['is_upcoming'])
        self.assertEqual(s_tomorrow['air_countdown'], 'Tomorrow')

        s_soon = get_episode_air_status({'episode_number': 3, 'name': 'Episode 3', 'air_date': (today + timedelta(days=9)).isoformat()}, today=today)
        self.assertTrue(s_soon['is_upcoming'])
        self.assertEqual(s_soon['air_countdown'], 'In 9 days')

        s_far = get_episode_air_status({'episode_number': 4, 'name': 'Episode 4', 'air_date': (today + timedelta(days=45)).isoformat()}, today=today)
        self.assertTrue(s_far['is_upcoming'])
        self.assertEqual(s_far['air_countdown'], s_far['air_date_display'])

        s_tba = get_episode_air_status({'episode_number': 5, 'name': 'Episode 5'}, series_status='Returning Series', today=today)
        self.assertTrue(s_tba['is_upcoming'])
        self.assertEqual(s_tba['air_date_display'], 'TBA')

        s_ended_nodate = get_episode_air_status({'episode_number': 5, 'name': 'Episode 5'}, series_status='Ended', today=today)
        self.assertFalse(s_ended_nodate['is_upcoming'])

    def test_upcoming_episodes_ui_and_hero_premiere_cta(self):
        """Verifies unreleased episodes render as muted Upcoming cards without Play links and hide toggle."""
        from datetime import timedelta
        from unittest.mock import patch
        from django.utils import timezone

        today = timezone.localdate()
        future_date_1 = (today + timedelta(days=9)).isoformat()
        future_date_2 = (today + timedelta(days=16)).isoformat()

        mock_series = {
            'id': 999111,
            'name': 'Upcoming Test Show',
            'status': 'Returning Series',
            'number_of_seasons': 1,
            'number_of_episodes': 3,
            'seasons': [{'season_number': 1, 'name': 'Season 1', 'episode_count': 3, 'air_date': today.isoformat()}],
            'episode_run_time': [45],
        }
        mock_season = {
            'season_number': 1,
            'air_date': today.isoformat(),
            'episodes': [
                {'episode_number': 1, 'season_number': 1, 'name': 'Pilot', 'overview': 'First episode.', 'air_date': today.isoformat(), 'runtime': 50},
                {'episode_number': 2, 'season_number': 1, 'name': 'Episode 2', 'overview': '', 'air_date': future_date_1, 'runtime': 45},
                {'episode_number': 3, 'season_number': 1, 'name': 'Episode 3', 'overview': '', 'air_date': future_date_2, 'runtime': 45},
            ],
        }
        with patch.object(TMDBClient, 'get_tv_details', return_value=mock_series), \
             patch.object(TMDBClient, 'get_tv_season', return_value=mock_season):
            res = self.client.get('/series/999111/')
            self.assertEqual(res.status_code, 200)
            self.assertEqual(res.context['aired_count'], 1)
            self.assertEqual(res.context['upcoming_count'], 2)
            self.assertFalse(res.context['first_ep_upcoming'])
            html = res.content.decode('utf-8')
            self.assertIn('1 Live', html)
            self.assertIn('2 Upcoming', html)
            self.assertIn('Hide upcoming', html)
            self.assertIn('Play Ep 1', html)
            self.assertNotIn('Play Ep 2', html)
            self.assertNotIn('Play Ep 3', html)
            self.assertIn('In 9 days', html)
            self.assertIn('Scheduled to premiere on', html)

        # Entire season unreleased -> hero CTA shows Premieres instead of Watch S1 E1
        all_future_season = {
            'season_number': 1,
            'air_date': future_date_1,
            'episodes': [
                {'episode_number': 1, 'season_number': 1, 'name': 'Episode 1', 'overview': '', 'air_date': future_date_1, 'runtime': 50},
            ],
        }
        with patch.object(TMDBClient, 'get_tv_details', return_value=mock_series), \
             patch.object(TMDBClient, 'get_tv_season', return_value=all_future_season):
            res_fut = self.client.get('/series/999111/')
            self.assertEqual(res_fut.status_code, 200)
            self.assertTrue(res_fut.context['first_ep_upcoming'])
            html_fut = res_fut.content.decode('utf-8')
            self.assertIn('Premieres ', html_fut)
            self.assertNotIn('Watch S1 E1', html_fut)







