import json
from django.test import TestCase, Client
from django.contrib.auth.models import User
from apps.watch.models import WatchProgress, UserRating


class WatchTestCase(TestCase):
    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user(username='watchuser', password='password123')

    def test_save_progress_json(self):
        self.client.login(username='watchuser', password='password123')
        payload = {
            'tmdb_id': 157336,
            'media_type': 'movie',
            'position': 300,
            'duration': 6000
        }
        response = self.client.post(
            '/progress/save/',
            data=json.dumps(payload),
            content_type='application/json'
        )
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data['status'], 'ok')
        self.assertEqual(data['completed'], False)
        self.assertEqual(data['progress_percentage'], 5.0)

        progress = WatchProgress.objects.get(user=self.user, tmdb_id=157336)
        self.assertEqual(progress.position_seconds, 300)
        self.assertEqual(progress.duration_seconds, 6000)

    def test_save_progress_completed_threshold(self):
        self.client.login(username='watchuser', password='password123')
        payload = {
            'tmdb_id': 157336,
            'media_type': 'movie',
            'position': 5800,
            'duration': 6000
        }
        response = self.client.post(
            '/progress/save/',
            data=json.dumps(payload),
            content_type='application/json'
        )
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertTrue(data['completed'])

    def test_remove_progress_htmx(self):
        self.client.login(username='watchuser', password='password123')
        WatchProgress.objects.create(
            user=self.user,
            tmdb_id=157336,
            media_type='movie',
            position_seconds=300,
            duration_seconds=6000
        )
        response = self.client.post(
            '/progress/remove/',
            {'tmdb_id': 157336, 'media_type': 'movie'},
            HTTP_HX_REQUEST='true'
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content.decode('utf-8'), '')
        self.assertFalse(WatchProgress.objects.filter(user=self.user, tmdb_id=157336).exists())

    def test_remove_progress_specific_episode_by_progress_id(self):
        """Verifies deleting a specific episode removes only that episode, preserving other episodes of same series."""
        self.client.login(username='watchuser', password='password123')
        ep4 = WatchProgress.objects.create(
            user=self.user,
            tmdb_id=94997,
            media_type='tv',
            season=3,
            episode=4,
            position_seconds=3600,
            duration_seconds=3600,
            completed=True
        )
        ep5 = WatchProgress.objects.create(
            user=self.user,
            tmdb_id=94997,
            media_type='tv',
            season=3,
            episode=5,
            position_seconds=3700,
            duration_seconds=3700,
            completed=True
        )
        response = self.client.post(
            '/progress/remove/',
            {'progress_id': ep5.id, 'tmdb_id': 94997, 'media_type': 'tv', 'season': 3, 'episode': 5},
            HTTP_HX_REQUEST='true'
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers.get('HX-Trigger'), 'historyRemoved')
        # ep5 should be deleted, ep4 MUST still exist
        self.assertFalse(WatchProgress.objects.filter(id=ep5.id).exists())
        self.assertTrue(WatchProgress.objects.filter(id=ep4.id).exists())

    def test_remove_progress_watch_remove_alias(self):
        """Verifies legacy/alias POST /watch/remove/ works identically and returns 200."""
        self.client.login(username='watchuser', password='password123')
        prog = WatchProgress.objects.create(
            user=self.user,
            tmdb_id=299534,
            media_type='movie',
            position_seconds=500,
            duration_seconds=7200
        )
        response = self.client.post(
            '/watch/remove/',
            {'progress_id': prog.id, 'tmdb_id': 299534, 'media_type': 'movie'},
            HTTP_HX_REQUEST='true'
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(WatchProgress.objects.filter(id=prog.id).exists())

    def test_history_view(self):
        self.client.login(username='watchuser', password='password123')
        prog = WatchProgress.objects.create(
            user=self.user,
            tmdb_id=157336,
            media_type='movie',
            position_seconds=1200,
            duration_seconds=7200
        )
        response = self.client.get('/history/')
        self.assertEqual(response.status_code, 200)
        self.assertIn('grouped_history', response.context)
        self.assertEqual(response.context['total_items'], 1)
        html = response.content.decode('utf-8')
        self.assertIn('hx-post="/progress/remove/"', html)
        self.assertIn(f'"progress_id": "{prog.id}"', html)

    def test_clear_history(self):
        self.client.login(username='watchuser', password='password123')
        WatchProgress.objects.create(
            user=self.user,
            tmdb_id=157336,
            media_type='movie',
            position_seconds=1200,
            duration_seconds=7200
        )
        response = self.client.post('/history/clear/')
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, '/history/')
        self.assertEqual(WatchProgress.objects.filter(user=self.user).count(), 0)

    def test_clear_history_watch_alias(self):
        """Verifies POST /watch/history/clear/ clears history and redirects to /history/."""
        self.client.login(username='watchuser', password='password123')
        WatchProgress.objects.create(
            user=self.user,
            tmdb_id=157336,
            media_type='movie',
            position_seconds=1200,
            duration_seconds=7200
        )
        response = self.client.post('/watch/history/clear/')
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, '/history/')
        self.assertEqual(WatchProgress.objects.filter(user=self.user).count(), 0)

    def test_analytics_view(self):
        self.client.login(username='watchuser', password='password123')
        WatchProgress.objects.create(
            user=self.user,
            tmdb_id=157336,
            media_type='movie',
            position_seconds=3600,
            duration_seconds=7200,
            completed=True
        )
        response = self.client.get('/analytics/')
        self.assertEqual(response.status_code, 200)
        self.assertIn('total_hours', response.context)
        self.assertEqual(response.context['total_hours'], 1.0)
        self.assertEqual(response.context['completed_count'], 1)

    def test_analytics_view_season_breakdown(self):
        self.client.login(username='watchuser', password='password123')
        # S1 E1: 3600s
        WatchProgress.objects.create(
            user=self.user,
            tmdb_id=1399,
            media_type='tv',
            season=1,
            episode=1,
            position_seconds=3600,
            duration_seconds=3600,
            completed=True
        )
        # S2 E1: 1800s
        WatchProgress.objects.create(
            user=self.user,
            tmdb_id=1399,
            media_type='tv',
            season=2,
            episode=1,
            position_seconds=1800,
            duration_seconds=3600,
            completed=False
        )
        response = self.client.get('/analytics/')
        self.assertEqual(response.status_code, 200)
        self.assertIn('series_season_list', response.context)
        self.assertTrue(len(response.context['series_season_list']) >= 1)
        series_item = response.context['series_season_list'][0]
        self.assertEqual(series_item['id'], 1399)
        self.assertEqual(len(series_item['formatted_seasons']), 2)
        self.assertEqual(series_item['formatted_seasons'][0]['season_number'], 1)
        self.assertEqual(series_item['formatted_seasons'][0]['play_time_str'], '1.0 hrs')
        self.assertEqual(series_item['formatted_seasons'][1]['season_number'], 2)
        self.assertEqual(series_item['formatted_seasons'][1]['play_time_str'], '30 mins')


class UserRatingTestCase(TestCase):
    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user(username='rateuser', password='password123')

    def test_rate_content_json(self):
        self.client.login(username='rateuser', password='password123')
        payload = {'tmdb_id': 550, 'media_type': 'movie', 'score': 4}
        response = self.client.post(
            '/progress/rate/',
            data=json.dumps(payload),
            content_type='application/json'
        )
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data['status'], 'ok')
        self.assertEqual(data['score'], 4)
        self.assertTrue(data['created'])
        self.assertTrue(UserRating.objects.filter(user=self.user, tmdb_id=550, score=4).exists())

    def test_rate_content_update(self):
        self.client.login(username='rateuser', password='password123')
        UserRating.objects.create(user=self.user, tmdb_id=550, media_type='movie', score=3)
        payload = {'tmdb_id': 550, 'media_type': 'movie', 'score': 5}
        response = self.client.post(
            '/progress/rate/',
            data=json.dumps(payload),
            content_type='application/json'
        )
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data['score'], 5)
        self.assertFalse(data['created'])
        self.assertEqual(UserRating.objects.get(user=self.user, tmdb_id=550).score, 5)

    def test_rate_content_invalid_score(self):
        self.client.login(username='rateuser', password='password123')
        payload = {'tmdb_id': 550, 'media_type': 'movie', 'score': 6}
        response = self.client.post(
            '/progress/rate/',
            data=json.dumps(payload),
            content_type='application/json'
        )
        self.assertEqual(response.status_code, 400)

    def test_rate_content_zero_score(self):
        self.client.login(username='rateuser', password='password123')
        payload = {'tmdb_id': 550, 'media_type': 'movie', 'score': 0}
        response = self.client.post(
            '/progress/rate/',
            data=json.dumps(payload),
            content_type='application/json'
        )
        self.assertEqual(response.status_code, 400)

    def test_remove_rating(self):
        self.client.login(username='rateuser', password='password123')
        UserRating.objects.create(user=self.user, tmdb_id=550, media_type='movie', score=4)
        response = self.client.post(
            '/progress/rate/remove/',
            data=json.dumps({'tmdb_id': 550, 'media_type': 'movie'}),
            content_type='application/json'
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(UserRating.objects.filter(user=self.user, tmdb_id=550).exists())

    def test_rate_requires_login(self):
        payload = {'tmdb_id': 550, 'media_type': 'movie', 'score': 4}
        response = self.client.post(
            '/progress/rate/',
            data=json.dumps(payload),
            content_type='application/json'
        )
        self.assertEqual(response.status_code, 302)  # Redirect to login

    def test_rate_tv_series(self):
        self.client.login(username='rateuser', password='password123')
        payload = {'tmdb_id': 1399, 'media_type': 'tv', 'score': 5}
        response = self.client.post(
            '/progress/rate/',
            data=json.dumps(payload),
            content_type='application/json'
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(UserRating.objects.filter(user=self.user, tmdb_id=1399, media_type='tv', score=5).exists())

    def test_unique_constraint(self):
        self.client.login(username='rateuser', password='password123')
        UserRating.objects.create(user=self.user, tmdb_id=550, media_type='movie', score=3)
        # Rating same content again should update, not create duplicate
        payload = {'tmdb_id': 550, 'media_type': 'movie', 'score': 5}
        self.client.post(
            '/progress/rate/',
            data=json.dumps(payload),
            content_type='application/json'
        )
        self.assertEqual(UserRating.objects.filter(user=self.user, tmdb_id=550, media_type='movie').count(), 1)

    def test_multi_profile_history_and_ratings_isolation(self):
        """Verify that WatchProgress and UserRatings are strictly segregated between profiles."""
        from apps.accounts.models import UserProfile
        p1 = UserProfile.objects.create(user=self.user, name='Profile One', is_kids=False)
        p2 = UserProfile.objects.create(user=self.user, name='Profile Two', is_kids=True)

        self.client.login(username='rateuser', password='password123')

        # Select Profile 1
        session = self.client.session
        session['active_profile_id'] = p1.id
        session.save()

        # Save progress and rate title on Profile 1
        self.client.post(
            '/progress/save/',
            data=json.dumps({'tmdb_id': 157336, 'media_type': 'movie', 'position': 300, 'duration': 6000}),
            content_type='application/json'
        )
        self.client.post(
            '/progress/rate/',
            data=json.dumps({'tmdb_id': 157336, 'media_type': 'movie', 'score': 5}),
            content_type='application/json'
        )

        # Verify Profile 1 has progress & rating
        self.assertTrue(WatchProgress.objects.filter(user=self.user, profile=p1, tmdb_id=157336).exists())
        self.assertTrue(UserRating.objects.filter(user=self.user, profile=p1, tmdb_id=157336, score=5).exists())

        # Switch to Profile 2
        session['active_profile_id'] = p2.id
        session.save()

        # Profile 2 history should be completely empty
        res = self.client.get('/history/')
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.context['total_items'], 0)
        self.assertEqual(res.context['total_rated'], 0)

        # Rate on Profile 2 with a different score
        self.client.post(
            '/progress/rate/',
            data=json.dumps({'tmdb_id': 157336, 'media_type': 'movie', 'score': 2}),
            content_type='application/json'
        )
        self.assertEqual(UserRating.objects.get(user=self.user, profile=p1, tmdb_id=157336).score, 5)
        self.assertEqual(UserRating.objects.get(user=self.user, profile=p2, tmdb_id=157336).score, 2)

    def test_save_progress_below_threshold_ignored(self):
        self.client.login(username=self.user.username, password='password123')
        payload = {
            'tmdb_id': 157336,
            'media_type': 'movie',
            'position': 10, # below 15s threshold
            'duration': 6000
        }
        response = self.client.post(
            '/progress/save/',
            data=json.dumps(payload),
            content_type='application/json'
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['status'], 'ignored')
        self.assertFalse(WatchProgress.objects.filter(user=self.user, tmdb_id=157336).exists())

    def test_save_progress_tv_series(self):
        self.client.login(username=self.user.username, password='password123')
        payload = {
            'tmdb_id': 1399,
            'media_type': 'tv',
            'season': 3,
            'episode': 9,
            'position': 1800,
            'duration': 3600
        }
        response = self.client.post(
            '/progress/save/',
            data=json.dumps(payload),
            content_type='application/json'
        )
        self.assertEqual(response.status_code, 200)
        wp = WatchProgress.objects.filter(user=self.user, tmdb_id=1399, season=3, episode=9).first()
        self.assertIsNotNone(wp)
        self.assertEqual(wp.position_seconds, 1800)

    def test_save_progress_get_rejected(self):
        self.client.login(username=self.user.username, password='password123')
        response = self.client.get('/progress/save/')
        self.assertEqual(response.status_code, 400)

    def test_clear_history_get_safely_redirects(self):
        self.client.login(username=self.user.username, password='password123')
        WatchProgress.objects.create(

            user=self.user,
            tmdb_id=157336,
            media_type='movie',
            position_seconds=1200,
            duration_seconds=7200
        )
        # GET should not delete history
        response = self.client.get('/history/clear/')
        self.assertEqual(response.status_code, 302)
        self.assertTrue(WatchProgress.objects.filter(user=self.user).exists())

    def test_rate_content_missing_fields(self):
        self.client.login(username='rateuser', password='password123')
        response = self.client.post(
            '/progress/rate/',
            data=json.dumps({}),
            content_type='application/json'
        )
        self.assertEqual(response.status_code, 400)

    def test_rate_content_htmx_partial(self):
        self.client.login(username='rateuser', password='password123')
        response = self.client.post(
            '/progress/rate/',
            {'tmdb_id': 550, 'media_type': 'movie', 'score': 4},
            HTTP_HX_REQUEST='true'
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn('rating-container', response.content.decode('utf-8'))

    def test_analytics_empty_state(self):
        """Verifies analytics view displays clean empty state when user has zero watch history."""
        self.client.force_login(self.user)
        response = self.client.get('/analytics/')
        self.assertEqual(response.status_code, 200)
        html = response.content.decode('utf-8')
        self.assertIn('No Streaming Activity Yet', html)
        self.assertIn('Start Streaming', html)
        self.assertNotIn('None Aficionado', html)

    def test_toggle_watched_mark_and_unmark_movie(self):
        """Verifies 1-click toggle_watched marks movie as watched and second click unmarks it."""
        self.client.login(username='rateuser', password='password123')
        # 1. Mark as watched
        res1 = self.client.post('/progress/mark-watched/', {
            'tmdb_id': 550,
            'media_type': 'movie',
            'variant': 'card'
        })
        self.assertEqual(res1.status_code, 200)
        self.assertTrue(WatchProgress.objects.filter(user=self.user, tmdb_id=550, media_type='movie', completed=True).exists())

        # 2. Unmark as watched
        res2 = self.client.post('/progress/mark-watched/', {
            'tmdb_id': 550,
            'media_type': 'movie',
            'variant': 'card'
        })
        self.assertEqual(res2.status_code, 200)
        self.assertFalse(WatchProgress.objects.filter(user=self.user, tmdb_id=550, media_type='movie', completed=True).exists())

    def test_toggle_watched_tv_series(self):
        """Verifies 1-click toggle_watched marks a TV series as watched."""
        self.client.login(username='rateuser', password='password123')
        res = self.client.post('/progress/mark-watched/', {
            'tmdb_id': 1399,
            'media_type': 'tv',
            'variant': 'card'
        })
        self.assertEqual(res.status_code, 200)
        self.assertTrue(WatchProgress.objects.filter(user=self.user, tmdb_id=1399, media_type='tv', completed=True).exists())

    def test_toggle_watched_htmx_card_variant(self):
        """Verifies HTMX card variant returns card_watch_button with correct tooltips and classes."""
        self.client.login(username='rateuser', password='password123')
        res = self.client.post(
            '/progress/mark-watched/',
            {'tmdb_id': 550, 'media_type': 'movie', 'variant': 'card'},
            HTTP_HX_REQUEST='true'
        )
        self.assertEqual(res.status_code, 200)
        content = res.content.decode('utf-8')
        self.assertIn('card-watch-btn-movie-550', content)
        self.assertIn('Watched (Click to unmark)', content)
        self.assertIn('bg-white text-zinc-950', content)

    def test_toggle_watched_htmx_detail_variant(self):
        """Verifies HTMX detail variant returns detail_watch_button with text badge."""
        self.client.login(username='rateuser', password='password123')
        res = self.client.post(
            '/progress/mark-watched/',
            {'tmdb_id': 550, 'media_type': 'movie', 'variant': 'detail'},
            HTTP_HX_REQUEST='true'
        )
        self.assertEqual(res.status_code, 200)
        content = res.content.decode('utf-8')
        self.assertIn('detail-watch-btn-550', content)
        self.assertIn('Watched', content)
        self.assertIn('bg-white text-zinc-950', content)

    def test_rate_content_card_variant_htmx(self):
        """Verifies rating content with variant='card' returns card_rating_button with score badge."""
        self.client.login(username='rateuser', password='password123')
        res = self.client.post(
            '/progress/rate/',
            {'tmdb_id': 550, 'media_type': 'movie', 'score': 5, 'variant': 'card'},
            HTTP_HX_REQUEST='true'
        )
        self.assertEqual(res.status_code, 200)
        content = res.content.decode('utf-8')
        self.assertIn('card-rate-movie-550', content)
        self.assertIn('Your rating: 5/5', content)
        self.assertIn('text-amber-300', content)

    def test_remove_rating_card_variant_htmx(self):
        """Verifies removing rating with variant='card' returns unrated card_rating_button."""
        self.client.login(username='rateuser', password='password123')
        UserRating.objects.create(user=self.user, tmdb_id=550, media_type='movie', score=4)
        res = self.client.post(
            '/progress/rate/remove/',
            {'tmdb_id': 550, 'media_type': 'movie', 'variant': 'card'},
            HTTP_HX_REQUEST='true'
        )
        self.assertEqual(res.status_code, 200)
        content = res.content.decode('utf-8')
        self.assertIn('card-rate-movie-550', content)
        self.assertIn('Rate with stars', content)
        self.assertFalse(UserRating.objects.filter(user=self.user, tmdb_id=550).exists())

    def test_multi_profile_watch_context_processor(self):
        """Verifies user_watch_context strictly segregates watched IDs and ratings across profiles."""
        from apps.accounts.models import UserProfile
        from apps.watch.context_processors import user_watch_context
        from django.test.client import RequestFactory

        p1 = UserProfile.objects.create(user=self.user, name="Profile 1")
        p2 = UserProfile.objects.create(user=self.user, name="Profile 2")

        # Set p1 data
        WatchProgress.objects.create(user=self.user, profile=p1, tmdb_id=100, media_type='movie', completed=True)
        UserRating.objects.create(user=self.user, profile=p1, tmdb_id=100, media_type='movie', score=5)

        # Set p2 data
        WatchProgress.objects.create(user=self.user, profile=p2, tmdb_id=200, media_type='tv', completed=True)
        UserRating.objects.create(user=self.user, profile=p2, tmdb_id=200, media_type='tv', score=3)

        factory = RequestFactory()

        # Request for p1
        req1 = factory.get('/')
        req1.user = self.user
        req1.session = {'active_profile_id': p1.id}
        ctx1 = user_watch_context(req1)
        self.assertIn(100, ctx1['user_watched_movie_ids'])
        self.assertNotIn(200, ctx1['user_watched_ids'])
        self.assertEqual(ctx1['user_movie_ratings'].get(100), 5)
        self.assertIsNone(ctx1['user_tv_ratings'].get(200))

        # Request for p2
        req2 = factory.get('/')
        req2.user = self.user
        req2.session = {'active_profile_id': p2.id}
        ctx2 = user_watch_context(req2)
        self.assertIn(200, ctx2['user_watched_tv_ids'])
        self.assertNotIn(100, ctx2['user_watched_ids'])
        self.assertEqual(ctx2['user_tv_ratings'].get(200), 3)
        self.assertIsNone(ctx2['user_movie_ratings'].get(100))

    def test_toggle_collection_watched_batch(self):
        """Test batch marking an entire franchise saga as watched and unmarking it."""
        from apps.accounts.models import UserProfile
        self.client.force_login(self.user)
        profile = UserProfile.objects.create(user=self.user, name="Saga Fan")
        session = self.client.session
        session['active_profile_id'] = profile.id
        session.save()

        movie_ids = [438631, 693134]  # Dune Part 1 & Dune Part 2
        payload = {
            'collection_id': 726871,
            'movie_ids': '438631,693134',
        }

        # 1. First toggle -> marks all as completed
        res = self.client.post('/progress/collection/mark-watched/', data=payload, HTTP_HX_REQUEST='true')
        self.assertEqual(res.status_code, 200)
        self.assertIn('sagaWatchedChanged', res.headers.get('HX-Trigger', ''))

        for mid in movie_ids:
            p = WatchProgress.objects.get(user=self.user, profile=profile, tmdb_id=mid, media_type='movie')
            self.assertTrue(p.completed)

        # 2. Second toggle -> unmarks all
        res2 = self.client.post('/progress/collection/mark-watched/', data=payload, HTTP_HX_REQUEST='true')
        self.assertEqual(res2.status_code, 200)
        for mid in movie_ids:
            p_exists = WatchProgress.objects.filter(user=self.user, profile=profile, tmdb_id=mid, media_type='movie', completed=True).exists()
            self.assertFalse(p_exists)

    def test_rate_collection_batch(self):
        """Test batch rating all movies in a franchise collection (1-5 stars)."""
        from apps.accounts.models import UserProfile
        self.client.force_login(self.user)
        profile = UserProfile.objects.create(user=self.user, name="Saga Critic")
        session = self.client.session
        session['active_profile_id'] = profile.id
        session.save()

        movie_ids = [438631, 693134]
        payload = {
            'collection_id': 726871,
            'movie_ids': '438631,693134',
            'score': 5,
        }

        res = self.client.post('/progress/collection/rate/', data=payload, HTTP_HX_REQUEST='true')
        self.assertEqual(res.status_code, 200)
        self.assertIn('sagaRatingChanged', res.headers.get('HX-Trigger', ''))

        for mid in movie_ids:
            rating = UserRating.objects.get(user=self.user, profile=profile, tmdb_id=mid, media_type='movie')
            self.assertEqual(rating.score, 5)

    def test_rate_collection_preserves_existing_individual_ratings(self):
        """Ensures batch rating a saga only rates unrated movies and displays mixed average score."""
        from apps.accounts.models import UserProfile
        self.client.force_login(self.user)
        profile = UserProfile.objects.create(user=self.user, name="Mixed Critic")
        session = self.client.session
        session['active_profile_id'] = profile.id
        session.save()

        UserRating.objects.create(user=self.user, profile=profile, tmdb_id=438631, media_type='movie', score=5)
        res = self.client.post(
            '/progress/collection/rate/',
            data=json.dumps({'collection_id': 726871, 'movie_ids': [438631, 693134], 'score': 3}),
            content_type='application/json'
        )
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(body['rated_movie_ids'], [693134])
        self.assertEqual(body['skipped_count'], 1)
        self.assertTrue(body['is_mixed'])
        self.assertEqual(body['avg_display'], '4.0')
        self.assertEqual(UserRating.objects.get(user=self.user, profile=profile, tmdb_id=438631).score, 5)
        self.assertEqual(UserRating.objects.get(user=self.user, profile=profile, tmdb_id=693134).score, 3)

    def test_remove_collection_rating_batch(self):
        """Test clearing batch ratings for all movies in a franchise collection."""
        from apps.accounts.models import UserProfile
        self.client.force_login(self.user)
        profile = UserProfile.objects.create(user=self.user, name="Saga Neutral")
        session = self.client.session
        session['active_profile_id'] = profile.id
        session.save()

        movie_ids = [438631, 693134]
        for mid in movie_ids:
            UserRating.objects.create(user=self.user, profile=profile, tmdb_id=mid, media_type='movie', score=4)

        payload = {
            'collection_id': 726871,
            'movie_ids': '438631,693134',
        }
        res = self.client.post('/progress/collection/rate/remove/', data=payload, HTTP_HX_REQUEST='true')
        self.assertEqual(res.status_code, 200)

        ratings_count = UserRating.objects.filter(user=self.user, profile=profile, tmdb_id__in=movie_ids).count()
        self.assertEqual(ratings_count, 0)

    def test_watch_date_single_day_display(self):
        """Test single-day watch date display formatting for completed and in-progress titles."""
        from django.utils import timezone
        import datetime
        dt = timezone.make_aware(datetime.datetime(2026, 9, 18, 14, 30))
        p = WatchProgress.objects.create(
            user=self.user,
            tmdb_id=101,
            media_type='movie',
            completed=True,
            created_at=dt,
            completed_at=dt + datetime.timedelta(hours=2)
        )
        self.assertFalse(p.is_multi_day)
        self.assertEqual(p.watch_date_display, "Sep 18, 2026")
        self.assertEqual(p.watch_date_tooltip, "Completed on Sep 18, 2026")

    def test_watch_date_multi_day_display(self):
        """Test multi-day date span formatting across same-month, cross-month, and cross-year."""
        from django.utils import timezone
        import datetime

        # Same month span
        d1 = timezone.make_aware(datetime.datetime(2026, 9, 15, 10, 0))
        d2 = timezone.make_aware(datetime.datetime(2026, 9, 18, 20, 0))
        p_same_month = WatchProgress.objects.create(
            user=self.user,
            tmdb_id=102,
            media_type='movie',
            completed=True,
            created_at=d1,
            completed_at=d2
        )
        self.assertTrue(p_same_month.is_multi_day)
        self.assertEqual(p_same_month.watch_date_display, "Sep 15 – 18, 2026")
        self.assertEqual(p_same_month.watch_date_tooltip, "Started Sep 15, 2026 • Completed Sep 18, 2026")

        # Cross month span
        d3 = timezone.make_aware(datetime.datetime(2026, 8, 28, 10, 0))
        d4 = timezone.make_aware(datetime.datetime(2026, 9, 2, 12, 0))
        p_cross_month = WatchProgress.objects.create(
            user=self.user,
            tmdb_id=103,
            media_type='movie',
            completed=True,
            created_at=d3,
            completed_at=d4
        )
        self.assertTrue(p_cross_month.is_multi_day)
        self.assertEqual(p_cross_month.watch_date_display, "Aug 28 – Sep 02, 2026")

        # Cross year span
        d5 = timezone.make_aware(datetime.datetime(2025, 12, 28, 10, 0))
        d6 = timezone.make_aware(datetime.datetime(2026, 1, 2, 12, 0))
        p_cross_year = WatchProgress.objects.create(
            user=self.user,
            tmdb_id=104,
            media_type='movie',
            completed=True,
            created_at=d5,
            completed_at=d6
        )
        self.assertTrue(p_cross_year.is_multi_day)
        self.assertEqual(p_cross_year.watch_date_display, "Dec 28, 2025 – Jan 02, 2026")

    def test_watch_date_in_progress_multi_day(self):
        """Test in-progress multi-day span formatting."""
        from django.utils import timezone
        import datetime
        d1 = timezone.make_aware(datetime.datetime(2026, 9, 10, 10, 0))
        d2 = timezone.make_aware(datetime.datetime(2026, 9, 14, 18, 0))
        p = WatchProgress.objects.create(
            user=self.user,
            tmdb_id=105,
            media_type='movie',
            completed=False,
            created_at=d1
        )
        WatchProgress.objects.filter(id=p.id).update(updated_at=d2)
        p.refresh_from_db()
        self.assertTrue(p.is_multi_day)
        self.assertEqual(p.watch_date_display, "Sep 10 – 14, 2026")
        self.assertEqual(p.watch_date_tooltip, "Started Sep 10, 2026 • Last played Sep 14, 2026")

    def test_completed_at_timestamp_lifecycle(self):
        """Test completed_at lifecycle in toggle_watched and save_progress."""
        self.client.force_login(self.user)
        # 1. Toggle watched -> sets completed_at
        res = self.client.post('/progress/mark-watched/', data={'tmdb_id': 106, 'media_type': 'movie'}, HTTP_HX_REQUEST='true')
        self.assertEqual(res.status_code, 200)
        p = WatchProgress.objects.get(user=self.user, tmdb_id=106)
        self.assertTrue(p.completed)
        self.assertIsNotNone(p.completed_at)

        # 2. Toggle watched again on full-watched record -> deletes record
        res2 = self.client.post('/progress/mark-watched/', data={'tmdb_id': 106, 'media_type': 'movie'}, HTTP_HX_REQUEST='true')
        self.assertEqual(res2.status_code, 200)
        self.assertFalse(WatchProgress.objects.filter(user=self.user, tmdb_id=106).exists())

        # 3. Test save_progress setting completed_at when completed, and clearing when in progress
        payload_completed = {
            'tmdb_id': 108,
            'media_type': 'movie',
            'position': 5800,
            'duration': 6000
        }
        res3 = self.client.post('/progress/save/', data=json.dumps(payload_completed), content_type='application/json')
        self.assertEqual(res3.status_code, 200)
        p_saved = WatchProgress.objects.get(user=self.user, tmdb_id=108)
        self.assertTrue(p_saved.completed)
        self.assertIsNotNone(p_saved.completed_at)

        # In-progress save (<90%) clears completed_at
        payload_inprogress = {
            'tmdb_id': 108,
            'media_type': 'movie',
            'position': 1200,
            'duration': 6000
        }
        res4 = self.client.post('/progress/save/', data=json.dumps(payload_inprogress), content_type='application/json')
        self.assertEqual(res4.status_code, 200)
        p_saved.refresh_from_db()
        self.assertFalse(p_saved.completed)
        self.assertIsNone(p_saved.completed_at)

    def test_history_view_watch_date_enrichment(self):
        """Test that history view enriches cards with watch_date_display and tooltip."""
        self.client.force_login(self.user)
        p = WatchProgress.objects.create(
            user=self.user,
            tmdb_id=107,
            media_type='movie',
            completed=True,
            position_seconds=5400,
            duration_seconds=5400
        )
        res = self.client.get('/history/')
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, p.watch_date_display)
        # Check rendered calendar pill
        self.assertContains(res, 'viewBox="0 0 24 24"')

    def test_watch_date_legacy_and_chronological_clamping(self):
        """Test that if created_at > updated_at or completed_at is None, properties clamp cleanly."""
        from django.utils import timezone
        import datetime

        d_past = timezone.make_aware(datetime.datetime(2026, 9, 15, 16, 25))
        d_future_err = timezone.make_aware(datetime.datetime(2026, 9, 18, 17, 5))

        # Erroneous future created_at with completed=True and completed_at=None
        p = WatchProgress.objects.create(
            user=self.user,
            tmdb_id=109,
            media_type='movie',
            completed=True,
            created_at=d_future_err
        )
        WatchProgress.objects.filter(id=p.id).update(updated_at=d_past)
        p.refresh_from_db()

        # Effective start dt should clamp to effective end dt (d_past)
        self.assertEqual(p.effective_end_dt.date(), d_past.date())
        self.assertEqual(p.effective_start_dt.date(), d_past.date())
        self.assertFalse(p.is_multi_day)
        self.assertEqual(p.watch_date_display, "Sep 15, 2026")
        self.assertEqual(p.watch_date_tooltip, "Completed on Sep 15, 2026")

    def test_watch_date_single_sitting_supergirl_scenario(self):
        """Test single-sitting scenario where a movie is watched and completed on the same date."""
        from django.utils import timezone
        import datetime

        d_watch = timezone.make_aware(datetime.datetime(2026, 9, 15, 20, 0))
        p = WatchProgress.objects.create(
            user=self.user,
            tmdb_id=1081003,  # Supergirl
            media_type='movie',
            completed=True,
            created_at=d_watch,
            completed_at=d_watch + datetime.timedelta(hours=2)
        )
        self.assertFalse(p.is_multi_day)
        self.assertEqual(p.watch_date_display, "Sep 15, 2026")
        self.assertEqual(p.watch_date_tooltip, "Completed on Sep 15, 2026")

    def test_migrate_guest_session_to_user_function(self):
        """Verifies migrate_guest_session_to_user bulk-migrates session progress and server preferences."""
        from apps.watch.guest_session import (
            migrate_guest_session_to_user,
            GUEST_PROGRESS_SESSION_KEY,
            GUEST_SERVER_SESSION_KEY,
        )
        from apps.accounts.models import UserProfile
        from apps.playback.models import PlaybackServerPreference
        from django.test.client import RequestFactory

        profile = UserProfile.objects.create(user=self.user, name="Rate User Profile")

        factory = RequestFactory()
        req = factory.get('/')
        req.user = self.user
        req.session = {
            'active_profile_id': profile.id,
            GUEST_PROGRESS_SESSION_KEY: {
                'movie:157336': {
                    'tmdb_id': 157336,
                    'media_type': 'movie',
                    'position_seconds': 1800.0,
                    'duration_seconds': 7200.0,
                    'completed': False,
                },
                'tv:1399': {
                    'tmdb_id': 1399,
                    'media_type': 'tv',
                    'season': 1,
                    'episode': 3,
                    'position_seconds': 2400.0,
                    'duration_seconds': 3600.0,
                    'completed': True,
                }
            },
            GUEST_SERVER_SESSION_KEY: {
                'movie:157336:0:0': 'autoembed',
                'tv:1399:1:3': 'vidfast',
            }
        }

        stats = migrate_guest_session_to_user(req, self.user, profile)
        self.assertEqual(stats['migrated_progress'], 2)
        self.assertEqual(stats['migrated_prefs'], 2)

        # Check DB records
        p_movie = WatchProgress.objects.filter(user=self.user, profile=profile, tmdb_id=157336).first()
        self.assertIsNotNone(p_movie)
        self.assertEqual(p_movie.position_seconds, 1800.0)
        self.assertFalse(p_movie.completed)

        p_tv = WatchProgress.objects.filter(user=self.user, profile=profile, tmdb_id=1399, season=1, episode=3).first()
        self.assertIsNotNone(p_tv)
        self.assertTrue(p_tv.completed)

        pref_movie = PlaybackServerPreference.objects.filter(user=self.user, profile=profile, tmdb_id=157336).first()
        self.assertIsNotNone(pref_movie)
        self.assertEqual(pref_movie.provider_id, 'autoembed')

        # Session keys must be purged
        self.assertNotIn(GUEST_PROGRESS_SESSION_KEY, req.session)
        self.assertNotIn(GUEST_SERVER_SESSION_KEY, req.session)

    def test_claim_guest_data_endpoint(self):
        """Verifies POST /progress/claim-guest/ merges localStorage streams and guest watchlist into account."""
        from apps.library.models import LibraryItem

        self.client.login(username='rateuser', password='password123')
        payload = {
            'streams': [
                {
                    'tmdb_id': 550,
                    'media_type': 'movie',
                    'position': 1600,
                    'duration': 7200,
                    'completed': False
                }
            ],
            'watchlist': [
                {
                    'tmdb_id': 157336,
                    'media_type': 'movie'
                }
            ]
        }

        res = self.client.post(
            '/progress/claim-guest/',
            data=json.dumps(payload),
            content_type='application/json'
        )
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data.get('status'), 'ok')
        self.assertEqual(data.get('migrated_streams'), 1)
        self.assertEqual(data.get('migrated_watchlist'), 1)

        # Verify DB records exist
        prog = WatchProgress.objects.filter(user=self.user, tmdb_id=550).first()
        self.assertIsNotNone(prog)
        self.assertEqual(prog.position_seconds, 1600.0)

        item = LibraryItem.objects.filter(user=self.user, tmdb_id=157336).first()
        self.assertIsNotNone(item)

    def test_claim_guest_data_unauthenticated_rejected(self):
        """Unauthenticated requests to /progress/claim-guest/ must be rejected with 401."""
        res = self.client.post(
            '/progress/claim-guest/',
            data=json.dumps({'streams': []}),
            content_type='application/json'
        )
        self.assertEqual(res.status_code, 401)

    def test_claim_guest_data_watch_alias(self):
        """Verifies /watch/claim-guest/ backward-compatible alias functions identically."""
        self.client.login(username='rateuser', password='password123')
        res = self.client.post(
            '/watch/claim-guest/',
            data=json.dumps({'streams': [{'tmdb_id': 603, 'media_type': 'movie', 'position': 300, 'duration': 7200}]}),
            content_type='application/json'
        )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json().get('migrated_streams'), 1)

    def test_watch_changed_has_rating_and_cache_invalidation(self):
        """Verifies toggle_watched includes has_rating and rate_content invalidates affinity cache."""
        from django.core.cache import cache
        user = User.objects.create_user(username='promptuser', password='password123')
        self.client.login(username='promptuser', password='password123')

        res_watch = self.client.post(
            '/progress/mark-watched/',
            {'tmdb_id': 550, 'media_type': 'movie', 'variant': 'card'},
            HTTP_HX_REQUEST='true'
        )
        self.assertEqual(res_watch.status_code, 200)
        hx = json.loads(res_watch['HX-Trigger'])
        self.assertTrue(hx['watchChanged']['is_watched'])
        self.assertFalse(hx['watchChanged']['has_rating'])

        profile = user.profiles.first()
        cache_key = f"user_affinity_genres_{user.id}_{profile.id if profile else 'default'}"
        cache.set(cache_key, [28, 878], timeout=900)

        res_rate = self.client.post(
            '/progress/rate/',
            data=json.dumps({'tmdb_id': 550, 'media_type': 'movie', 'score': 5}),
            content_type='application/json'
        )
        self.assertEqual(res_rate.status_code, 200)
        self.assertIsNone(cache.get(cache_key))

    def test_saga_actions_skip_unreleased_movies(self):
        """Verifies marking or rating a saga skips unreleased upcoming movies and clears legacy rows on unmark."""
        from unittest.mock import patch
        from apps.accounts.models import UserProfile
        from apps.tmdb.client import TMDBClient

        self.client.force_login(self.user)
        profile = UserProfile.objects.create(user=self.user, name="Release Guard")
        session = self.client.session
        session['active_profile_id'] = profile.id
        session.save()

        mock_coll = {
            'id': 86311,
            'parts': [
                {'id': 24428, 'title': 'The Avengers', 'release_date': '2012-04-25', 'is_released': True},
                {'id': 299534, 'title': 'Avengers: Endgame', 'release_date': '2019-04-24', 'is_released': True},
                {'id': 1003598, 'title': 'Avengers: Secret Wars', 'release_date': '2027-12-17', 'is_released': False},
            ],
        }
        all_ids = [24428, 299534, 1003598]

        with patch.object(TMDBClient, 'get_collection', return_value=mock_coll):
            # Mark saga watched -> only released films are marked
            res = self.client.post(
                '/progress/collection/mark-watched/',
                data=json.dumps({'collection_id': 86311, 'movie_ids': all_ids}),
                content_type='application/json'
            )
            self.assertEqual(res.status_code, 200)
            body = res.json()
            self.assertTrue(body['is_all_watched'])
            self.assertEqual(body['watched_count'], 2)
            self.assertEqual(body['total_count'], 2)
            self.assertEqual(body['skipped_unreleased'], 1)
            self.assertTrue(WatchProgress.objects.filter(user=self.user, profile=profile, tmdb_id=24428, completed=True).exists())
            self.assertFalse(WatchProgress.objects.filter(user=self.user, profile=profile, tmdb_id=1003598).exists())

            # Rate saga -> only released films are rated
            res_rate = self.client.post(
                '/progress/collection/rate/',
                data=json.dumps({'collection_id': 86311, 'movie_ids': all_ids, 'score': 5}),
                content_type='application/json'
            )
            self.assertEqual(res_rate.status_code, 200)
            rbody = res_rate.json()
            self.assertEqual(sorted(rbody['rated_movie_ids']), [24428, 299534])
            self.assertEqual(rbody['skipped_unreleased'], 1)
            self.assertFalse(UserRating.objects.filter(user=self.user, profile=profile, tmdb_id=1003598).exists())

            # Simulate a legacy unreleased row marked watched before this fix, then toggle off -> clears it too
            WatchProgress.objects.create(
                user=self.user, profile=profile, tmdb_id=1003598, media_type='movie',
                completed=True, position_seconds=7200.0, duration_seconds=7200.0
            )
            res_off = self.client.post(
                '/progress/collection/mark-watched/',
                data=json.dumps({'collection_id': 86311, 'movie_ids': all_ids}),
                content_type='application/json'
            )
            self.assertEqual(res_off.status_code, 200)
            self.assertFalse(res_off.json()['is_all_watched'])
            self.assertFalse(WatchProgress.objects.filter(user=self.user, profile=profile, tmdb_id__in=all_ids).exists())

    def test_is_release_date_released_helper(self):
        """Verifies TMDBClient.is_release_date_released handles past, future, year-only, and blank dates."""
        import datetime
        from apps.tmdb.client import TMDBClient
        today = datetime.date(2027, 1, 1)
        self.assertTrue(TMDBClient.is_release_date_released('2019-04-24', today=today))
        self.assertTrue(TMDBClient.is_release_date_released('2027-01-01', today=today))
        self.assertFalse(TMDBClient.is_release_date_released('2027-12-17', today=today))
        self.assertFalse(TMDBClient.is_release_date_released('', today=today))
        self.assertFalse(TMDBClient.is_release_date_released(None, today=today))
        self.assertTrue(TMDBClient.is_release_date_released('1999', today=today))
        self.assertFalse(TMDBClient.is_release_date_released('2027', today=today))

    def test_watch_source_separation_and_scoped_clear(self):
        """Verifies streamed vs manual source tracking, upgrade on play, /history/ tabs, and scoped clear."""
        from apps.accounts.models import UserProfile

        self.client.force_login(self.user)
        profile = UserProfile.objects.create(user=self.user, name="Source Tester")
        session = self.client.session
        session['active_profile_id'] = profile.id
        session.save()

        # 1. Manual mark watched -> source='manual'
        res_m = self.client.post('/progress/mark-watched/', data={'tmdb_id': 603, 'media_type': 'movie'})
        self.assertEqual(res_m.status_code, 200)
        p_manual = WatchProgress.objects.get(user=self.user, profile=profile, tmdb_id=603)
        self.assertEqual(p_manual.source, 'manual')

        # 2. Actual player stream save -> source='streamed'
        res_s = self.client.post(
            '/progress/save/',
            data=json.dumps({'tmdb_id': 550, 'media_type': 'movie', 'position': 1800, 'duration': 7200}),
            content_type='application/json'
        )
        self.assertEqual(res_s.status_code, 200)
        p_streamed = WatchProgress.objects.get(user=self.user, profile=profile, tmdb_id=550)
        self.assertEqual(p_streamed.source, 'streamed')

        # 3. /history/ separates counts and fixes white play icon
        res_h = self.client.get('/history/')
        self.assertEqual(res_h.status_code, 200)
        self.assertEqual(res_h.context['total_items'], 1)
        self.assertEqual(res_h.context['total_marked'], 1)
        html = res_h.content.decode('utf-8')
        self.assertIn('Marked Watched (1)', html)
        self.assertIn('fill-zinc-950', html)
        self.assertNotIn('fill-white translate-x-0.5', html)

        # 4. Streaming a previously marked movie upgrades it to 'streamed'
        res_u = self.client.post(
            '/progress/save/',
            data=json.dumps({'tmdb_id': 603, 'media_type': 'movie', 'position': 900, 'duration': 8100}),
            content_type='application/json'
        )
        self.assertEqual(res_u.status_code, 200)
        p_manual.refresh_from_db()
        self.assertEqual(p_manual.source, 'streamed')

        # 5. Re-add a manual item, then verify Clear Streamed keeps manual rows
        self.client.post('/progress/mark-watched/', data={'tmdb_id': 155, 'media_type': 'movie'})
        self.client.post('/history/clear/', data={'scope': 'streamed'})
        self.assertFalse(WatchProgress.objects.filter(user=self.user, profile=profile, source='streamed').exists())
        self.assertTrue(WatchProgress.objects.filter(user=self.user, profile=profile, tmdb_id=155, source='manual').exists())










