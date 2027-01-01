from django.test import TestCase, Client
from django.contrib.auth.models import User
from apps.watch.models import WatchProgress, UserRating
from apps.library.models import LibraryItem

class CoreViewsTestCase(TestCase):
    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user(username='testuser', password='password123')

    def test_home_view_anonymous(self):
        response = self.client.get('/')
        self.assertEqual(response.status_code, 200)
        self.assertIn('trending_movies', response.context)
        self.assertIn('trending_series', response.context)
        self.assertIn('popular_movies', response.context)
        self.assertIn('upcoming_releases', response.context)
        self.assertEqual(len(response.context['continue_watching']), 0)

    def test_home_view_authenticated_with_continue_watching(self):
        self.client.login(username='testuser', password='password123')
        WatchProgress.objects.create(
            user=self.user,
            tmdb_id=157336,
            media_type='movie',
            position_seconds=120,
            duration_seconds=7200,
            completed=False
        )
        response = self.client.get('/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.context['continue_watching']), 1)
        self.assertEqual(response.context['continue_watching'][0]['tmdb_id'], 157336)
        self.assertIsNotNone(response.context['because_title'])

    def test_home_view_with_my_list_preview(self):
        self.client.login(username='testuser', password='password123')
        LibraryItem.objects.create(user=self.user, tmdb_id=157336, media_type='movie')
        response = self.client.get('/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.context['my_list_preview']), 1)
        self.assertIn('scifi_movies', response.context)
        self.assertIn('recommended_for_you', response.context)

    def test_recommendation_engine_affinity(self):
        from apps.core.recommendations import RecommendationEngine
        engine = RecommendationEngine()
        WatchProgress.objects.create(
            user=self.user,
            tmdb_id=157336,
            media_type='movie',
            position_seconds=3600,
            duration_seconds=7200,
            completed=True
        )
        recs = engine.get_personalized_recommendations(self.user)
        self.assertIsNotNone(recs)
        self.assertGreater(len(recs), 0)

        because = engine.get_because_you_watched(self.user)
        self.assertIsNotNone(because)
        self.assertEqual(because['title'], 'Interstellar')

    def test_pwa_assets_and_manifest(self):
        import os, json
        from django.conf import settings
        manifest_path = os.path.join(settings.BASE_DIR, 'static', 'manifest.json')
        self.assertTrue(os.path.exists(manifest_path))
        with open(manifest_path, 'r', encoding='utf-8') as f:
            data = json.load(f)
            self.assertEqual(data['short_name'], 'Filvora')
            self.assertEqual(data['display'], 'standalone')

        sw_path = os.path.join(settings.BASE_DIR, 'static', 'sw.js')
        self.assertTrue(os.path.exists(sw_path))

        # Check manifest linked in base HTML
        response = self.client.get('/')
        self.assertIn('manifest.json', response.content.decode('utf-8'))

    def test_csrf_failure_view_browser(self):
        from apps.core.views import csrf_failure
        from django.test import RequestFactory
        factory = RequestFactory()
        request = factory.post('/accounts/login/', {'username': 'test'})
        request.META['HTTP_REFERER'] = '/accounts/login/'
        response = csrf_failure(request, reason="CSRF token from POST incorrect.")
        self.assertEqual(response.status_code, 403)
        self.assertIn('Security Token Refreshed', response.content.decode('utf-8'))
        self.assertIn('csrf-countdown', response.content.decode('utf-8'))
        # Ensure fresh CSRF cookie was issued
        self.assertIn('csrftoken', response.cookies)

    def test_csrf_failure_view_htmx(self):
        from apps.core.views import csrf_failure
        from django.test import RequestFactory
        factory = RequestFactory()
        request = factory.post('/library/toggle/', HTTP_HX_REQUEST='true')
        response = csrf_failure(request, reason="CSRF token from POST incorrect.")
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response['HX-Refresh'], 'true')
        self.assertIn('csrftoken', response.cookies)

    def test_csrf_failure_view_json(self):
        from apps.core.views import csrf_failure
        from django.test import RequestFactory
        import json
        factory = RequestFactory()
        request = factory.post('/library/bookmark/add/', HTTP_ACCEPT='application/json')
        response = csrf_failure(request, reason="CSRF token from POST incorrect.")
        self.assertEqual(response.status_code, 403)
        data = json.loads(response.content.decode('utf-8'))
        self.assertEqual(data['status'], 'error')
        self.assertIn('csrftoken', response.cookies)

    def test_csrf_settings_configuration(self):
        from django.conf import settings
        self.assertEqual(settings.CSRF_FAILURE_VIEW, 'apps.core.views.csrf_failure')
        self.assertFalse(settings.CSRF_COOKIE_HTTPONLY)
        self.assertEqual(settings.CSRF_COOKIE_SAMESITE, 'Lax')
        self.assertIn('http://localhost:8000', settings.CSRF_TRUSTED_ORIGINS)
        self.assertIn('http://localhost', settings.CSRF_TRUSTED_ORIGINS)
        self.assertIn('http://127.0.0.1:8000', settings.CSRF_TRUSTED_ORIGINS)
        self.assertIn('http://127.0.0.1', settings.CSRF_TRUSTED_ORIGINS)

    def test_404_handler(self):
        response = self.client.get('/definitely-non-existent-page-xyz-123/')
        self.assertEqual(response.status_code, 404)

    def test_kids_mode_homepage_content_filtering(self):
        from apps.accounts.models import UserProfile
        kids_profile = UserProfile.objects.create(user=self.user, name='Kids Profile', is_kids=True)
        self.client.login(username='testuser', password='password123')
        session = self.client.session
        session['active_profile_id'] = kids_profile.id
        session.save()

        response = self.client.get('/')
        self.assertEqual(response.status_code, 200)
        self.assertIsNotNone(response.context['active_profile'])
        self.assertTrue(response.context['active_profile'].is_kids)


    def test_recommendations_with_empty_history(self):
        from apps.core.recommendations import RecommendationEngine
        engine = RecommendationEngine()
        # User has 0 watch progress
        recs = engine.get_personalized_recommendations(self.user)
        self.assertIsInstance(recs, list)
        self.assertGreater(len(recs), 0)
        because = engine.get_because_you_watched(self.user)
        self.assertIsNone(because)

    def test_home_view_offline_empty_state(self):
        """Verifies cinematic offline empty state billboard renders when catalog is empty or offline."""
        from unittest.mock import patch
        with patch('apps.tmdb.client.TMDBClient.get_trending_movies', return_value=[]), \
             patch('apps.tmdb.client.TMDBClient.get_trending_series', return_value=[]), \
             patch('apps.tmdb.client.TMDBClient.get_popular_movies', return_value=[]), \
             patch('apps.tmdb.client.TMDBClient.get_popular_series', return_value=[]), \
             patch('apps.tmdb.client.TMDBClient.get_top_rated_movies', return_value=[]), \
             patch('apps.tmdb.client.TMDBClient.get_top_rated_series', return_value=[]), \
             patch('apps.tmdb.client.TMDBClient.get_action_movies', return_value=[]), \
             patch('apps.tmdb.client.TMDBClient.get_scifi_movies', return_value=[]), \
             patch('apps.tmdb.client.TMDBClient.get_animation_movies', return_value=[]), \
             patch('apps.tmdb.client.TMDBClient.get_movies_catalog', return_value=[]):
            response = self.client.get('/')
            self.assertEqual(response.status_code, 200)
            self.assertTrue(response.context['is_empty_catalog'])
            html = response.content.decode('utf-8')
            self.assertIn('offline-hero-billboard', html)
            self.assertIn("You're Currently Offline", html)
            self.assertIn('Check Connection & Retry', html)
            self.assertIn('/library/', html)

    def test_offline_vendor_assets_and_critical_css(self):
        """Verifies offline vendor assets exist locally and critical inline CSS safeguards against FOUC & SVG explosion."""
        import os
        from django.conf import settings
        tailwind_css = os.path.join(settings.BASE_DIR, 'static', 'css', 'tailwind.css')
        htmx_vendor = os.path.join(settings.BASE_DIR, 'static', 'vendor', 'htmx.min.js')
        self.assertTrue(os.path.exists(tailwind_css), "static/css/tailwind.css must exist for zero-FOUC offline use")
        self.assertTrue(os.path.exists(htmx_vendor), "static/vendor/htmx.min.js must exist for offline use")

        response = self.client.get('/')
        html = response.content.decode('utf-8')
        # Critical inline CSS safeguards
        self.assertIn('background-color: #09090b', html)
        self.assertIn('svg.w-4', html)
        self.assertIn('css/tailwind.css', html)
        self.assertIn('vendor/htmx.min.js', html)

    def test_network_status_indicator_present(self):
        """Verifies ambient floating network status HUD indicator is rendered in base template."""
        response = self.client.get('/')
        html = response.content.decode('utf-8')
        self.assertIn('id="network-status-indicator"', html)
        self.assertIn('id="network-status-badge"', html)

    def test_unstreamed_5_star_rating_attribution(self):
        """Verifies that rating a movie 5 stars without streaming it attributes as 'Because You Loved' and NEVER 'Because You Watched'."""
        from apps.core.recommendations import RecommendationEngine
        from apps.watch.models import UserRating
        from apps.accounts.models import UserProfile

        engine = RecommendationEngine()
        profile = UserProfile.objects.create(user=self.user, name='Main Profile')

        # User rated movie 5 stars but never streamed it on Filvora
        UserRating.objects.create(
            user=self.user,
            profile=profile,
            tmdb_id=157336,
            media_type='movie',
            score=5
        )

        attr = engine.get_seed_attribution(self.user, profile, 157336, 'movie')
        self.assertEqual(attr, "Because You Loved")

        rail = engine.get_because_you_watched(self.user, profile=profile)
        self.assertIsNotNone(rail)
        self.assertEqual(rail['reason_prefix'], "Because You Loved")
        self.assertNotEqual(rail['reason_prefix'], "Because You Watched")

        # Verify on HomeView
        self.client.login(username='testuser', password='password123')
        session = self.client.session
        session['active_profile_id'] = profile.id
        session.save()

        response = self.client.get('/')
        self.assertEqual(response.status_code, 200)
        html = response.content.decode('utf-8')
        self.assertIn('Because You Loved', html)
        self.assertNotIn('Because You Watched <span class="text-brand-500">Interstellar</span>', html)

    def test_unstreamed_4_star_rating_attribution(self):
        """Verifies that rating a movie 4 stars without streaming it attributes as 'Because You Liked'."""
        from apps.core.recommendations import RecommendationEngine
        from apps.watch.models import UserRating

        engine = RecommendationEngine()
        UserRating.objects.create(
            user=self.user,
            tmdb_id=550,
            media_type='movie',
            score=4
        )
        attr = engine.get_seed_attribution(self.user, None, 550, 'movie')
        self.assertEqual(attr, "Because You Liked")

    def test_streamed_title_attribution(self):
        """Verifies that streaming a movie on Filvora without rating it attributes as 'Because You Watched'."""
        from apps.core.recommendations import RecommendationEngine
        engine = RecommendationEngine()
        WatchProgress.objects.create(
            user=self.user,
            tmdb_id=550,
            media_type='movie',
            position_seconds=120,
            duration_seconds=7200,
            completed=False
        )
        attr = engine.get_seed_attribution(self.user, None, 550, 'movie')
        self.assertEqual(attr, "Because You Watched")

    def test_multi_seed_contextual_rails_diversity(self):
        """Verifies that rating multiple movies yields multiple distinct contextual rails with no duplicates."""
        from apps.core.recommendations import RecommendationEngine
        from apps.watch.models import UserRating

        engine = RecommendationEngine()
        # Rate two different movies
        UserRating.objects.create(user=self.user, tmdb_id=157336, media_type='movie', score=5)
        UserRating.objects.create(user=self.user, tmdb_id=550, media_type='movie', score=4)

        rails = engine.get_contextual_rails(self.user, max_rails=2)
        self.assertGreaterEqual(len(rails), 1)
        # Ensure seed IDs are distinct
        seed_ids = [r['tmdb_id'] for r in rails]
        self.assertEqual(len(seed_ids), len(set(seed_ids)))

    def test_personalized_recommendations_exclusions(self):
        """Verifies that movies already rated or watched are excluded from recommended_for_you."""
        from apps.core.recommendations import RecommendationEngine
        from apps.watch.models import UserRating

        engine = RecommendationEngine()
        # User rated Interstellar (157336)
        UserRating.objects.create(user=self.user, tmdb_id=157336, media_type='movie', score=5)
        recs = engine.get_personalized_recommendations(self.user)
        self.assertIsNotNone(recs)
        rec_ids = [m.get('id') for m in recs]
        # Seed itself must be excluded from recommendations
        self.assertNotIn(157336, rec_ids)

    def test_profile_isolation_in_recommendations(self):
        """Verifies that ratings in Profile 1 do not leak recommendations into Profile 2."""
        from apps.core.recommendations import RecommendationEngine
        from apps.watch.models import UserRating
        from apps.accounts.models import UserProfile

        engine = RecommendationEngine()
        p1 = UserProfile.objects.create(user=self.user, name='Profile 1')
        p2 = UserProfile.objects.create(user=self.user, name='Profile 2')

        UserRating.objects.create(user=self.user, profile=p1, tmdb_id=157336, media_type='movie', score=5)

        # Profile 1 should have contextual rails
        rails_p1 = engine.get_contextual_rails(self.user, profile=p1)
        self.assertGreater(len(rails_p1), 0)

        # Profile 2 has 0 ratings and 0 watch progress, should have empty contextual rails
        rails_p2 = engine.get_contextual_rails(self.user, profile=p2)
        self.assertEqual(len(rails_p2), 0)

    def test_recommendations_view_authenticated(self):
        """Verifies /recommendations/ dedicated page renders 200 OK with personalized payload for authenticated user."""
        from apps.watch.models import UserRating
        UserRating.objects.create(user=self.user, tmdb_id=157336, media_type='movie', score=5)
        self.client.login(username='testuser', password='password123')

        response = self.client.get('/recommendations/')
        self.assertEqual(response.status_code, 200)
        self.assertIn('top_picks', response.context)
        self.assertIn('ratings_rails', response.context)
        self.assertIn('stats', response.context)
        self.assertEqual(response.context['media_filter'], 'all')
        html = response.content.decode('utf-8')
        self.assertIn('Personalized Recommendations', html)
        self.assertIn('Because You Loved', html)

    def test_recommendations_view_anonymous(self):
        """Verifies /recommendations/ dedicated page renders 200 OK with general fallback content for guest visitors."""
        response = self.client.get('/recommendations/')
        self.assertEqual(response.status_code, 200)
        self.assertIn('top_picks', response.context)
        html = response.content.decode('utf-8')
        self.assertIn('Personalized Recommendations', html)

    def test_recommendations_view_type_filters(self):
        """Verifies /recommendations/?type=movie and /recommendations/?type=tv apply type filters."""
        self.client.login(username='testuser', password='password123')

        resp_movie = self.client.get('/recommendations/?type=movie')
        self.assertEqual(resp_movie.status_code, 200)
        self.assertEqual(resp_movie.context['media_filter'], 'movie')

        resp_tv = self.client.get('/recommendations/?type=tv')
        self.assertEqual(resp_tv.status_code, 200)
        self.assertEqual(resp_tv.context['media_filter'], 'tv')

    def test_dedicated_recommendations_ratings_and_history_partitioning(self):
        """Verifies that get_dedicated_recommendations cleanly separates ratings-driven picks from history-driven picks."""
        from apps.core.recommendations import RecommendationEngine
        from apps.watch.models import UserRating

        engine = RecommendationEngine()
        # Seed 1: Rated 5 stars (never streamed)
        UserRating.objects.create(user=self.user, tmdb_id=157336, media_type='movie', score=5)
        # Seed 2: Streamed on Filvora (never rated)
        WatchProgress.objects.create(
            user=self.user,
            tmdb_id=550,
            media_type='movie',
            position_seconds=600,
            duration_seconds=7200,
            completed=True
        )

        data = engine.get_dedicated_recommendations(self.user, media_filter='all')
        self.assertTrue(data['has_signals'])
        self.assertEqual(data['stats']['total_rated'], 1)
        self.assertEqual(data['stats']['total_streamed'], 1)

        # Ratings rails must contain the 5-star rated title with 'Because You Loved'
        self.assertGreaterEqual(len(data['ratings_rails']), 1)
        self.assertEqual(data['ratings_rails'][0]['reason_prefix'], "Because You Loved")
        self.assertEqual(data['ratings_rails'][0]['title'], "Interstellar")

        # History rails must contain the streamed title with 'Because You Watched'
        self.assertGreaterEqual(len(data['history_rails']), 1)
        self.assertEqual(data['history_rails'][0]['reason_prefix'], "Because You Watched")

    def test_franchise_sequels_seed_deduplication(self):
        """Verifies that rating two sequels in the same franchise (e.g. Across the Spider-Verse and Into the Spider-Verse)
        does not produce two duplicate franchise rails, but deduplicates to 1 franchise rail and picks a diverse second seed."""
        from apps.core.recommendations import RecommendationEngine
        from apps.watch.models import UserRating
        from apps.accounts.models import UserProfile

        engine = RecommendationEngine()
        profile = UserProfile.objects.create(user=self.user, name='SpiderFan')

        # User rates 3 movies 5-star:
        # 1. Spider-Man: Across the Spider-Verse (part of Spider-Verse collection 573436)
        # 2. Spider-Man: Into the Spider-Verse (part of Spider-Verse collection 573436)
        # 3. Interstellar (standalone movie, no collection)
        UserRating.objects.create(user=self.user, profile=profile, tmdb_id=569094, media_type='movie', score=5)
        UserRating.objects.create(user=self.user, profile=profile, tmdb_id=324857, media_type='movie', score=5)
        UserRating.objects.create(user=self.user, profile=profile, tmdb_id=157336, media_type='movie', score=5)

        rails = engine.get_contextual_rails(self.user, profile=profile, max_rails=2)
        self.assertEqual(len(rails), 2)

        # Verify that we do not have two Spider-Verse rails
        titles = [r['title'] for r in rails]
        spider_verse_rails = [t for t in titles if 'Spider' in t]
        self.assertEqual(len(spider_verse_rails), 1, "Expected only 1 Spider-Man franchise rail, but got multiple!")

        # Verify the second rail is Interstellar (diverse favorite)
        self.assertIn('Interstellar', titles)

    def test_unwatched_sequel_prioritized_in_collection_recommendations(self):
        """Verifies that if a user rated/watched a movie in a collection, unstreamed sequels in that collection are prioritized."""
        from apps.core.recommendations import RecommendationEngine
        from apps.watch.models import UserRating
        from apps.accounts.models import UserProfile

        engine = RecommendationEngine()
        profile = UserProfile.objects.create(user=self.user, name='Collector')

        # User rated Into the Spider-Verse (324857) only
        UserRating.objects.create(user=self.user, profile=profile, tmdb_id=324857, media_type='movie', score=5)

        rails = engine.get_contextual_rails(self.user, profile=profile, max_rails=1)
        self.assertEqual(len(rails), 1)
        rail = rails[0]

        # The sequel (Across the Spider-Verse, id 569094) should be among the top items
        item_ids = [item.get('id') for item in rail['items']]
        self.assertIn(569094, item_ids, "Expected sequel (Across the Spider-Verse) to be recommended for Into the Spider-Verse!")

    def test_favicon_and_device_app_icons_exist_and_valid(self):
        """Verifies that all device OS icons, favicons, maskable icons, and OpenGraph preview files exist with valid non-empty byte sizes."""
        import os
        from django.conf import settings

        base_static = settings.STATICFILES_DIRS[0]
        icons_dir = os.path.join(base_static, 'icons')

        expected_files = [
            'favicon.ico',
            'favicon.svg',
            'favicon-16x16.png',
            'favicon-32x32.png',
            'favicon-48x48.png',
            'apple-touch-icon.png',
            'apple-touch-icon-120x120.png',
            'apple-touch-icon-152x152.png',
            'icon-192.png',
            'icon-192-maskable.png',
            'icon-512.png',
            'icon-512-maskable.png',
            'mstile-150x150.png',
            'mstile-310x310.png',
            'safari-pinned-tab.svg',
            'browserconfig.xml',
            'og-image.png'
        ]

        for fname in expected_files:
            fpath = os.path.join(icons_dir, fname)
            self.assertTrue(os.path.exists(fpath), f"Expected asset missing: {fpath}")
            size = os.path.getsize(fpath)
            self.assertGreater(size, 100, f"Asset file is unexpectedly small or empty: {fpath} ({size} bytes)")

        # Verify static/favicon.ico mirror exists
        self.assertTrue(os.path.exists(os.path.join(base_static, 'favicon.ico')))

    def test_root_favicon_and_manifest_redirects(self):
        """Verifies that requests to root /favicon.ico, /manifest.json, /browserconfig.xml, and /sw.js redirect correctly."""
        for endpoint, target_sub in [
            ('/favicon.ico', '/static/icons/favicon.ico'),
            ('/manifest.json', '/static/manifest.json'),
            ('/browserconfig.xml', '/static/icons/browserconfig.xml'),
            ('/sw.js', '/static/sw.js')
        ]:
            response = self.client.get(endpoint)
            self.assertEqual(response.status_code, 301, f"Expected 301 redirect for {endpoint}")
            self.assertIn(target_sub, response.url, f"Unexpected redirect target for {endpoint}: {response.url}")

    def test_base_template_meta_and_icons_integration(self):
        """Verifies that base.html includes all required multi-device favicon, apple-touch-icon, Windows tile, OG, and install modal tags."""
        response = self.client.get('/')
        self.assertEqual(response.status_code, 200)
        content = response.content.decode('utf-8')

        # Favicons
        self.assertIn('rel="icon" type="image/svg+xml" href="/static/icons/favicon.svg', content)
        self.assertIn('rel="icon" type="image/x-icon" href="/static/icons/favicon.ico', content)
        self.assertIn('rel="icon" type="image/png" sizes="32x32"', content)
        self.assertIn('rel="icon" type="image/png" sizes="16x16"', content)

        # Apple Touch Icons
        self.assertIn('rel="apple-touch-icon" sizes="180x180"', content)
        self.assertIn('rel="mask-icon" href="/static/icons/safari-pinned-tab.svg', content)
        self.assertIn('name="apple-mobile-web-app-capable" content="yes"', content)

        # Windows Tiles
        self.assertIn('name="msapplication-TileImage" content="/static/icons/mstile-150x150.png"', content)
        self.assertIn('name="msapplication-config" content="/static/icons/browserconfig.xml"', content)

        # OpenGraph
        self.assertIn('property="og:image" content="/static/icons/og-image.png"', content)
        self.assertIn('name="twitter:image" content="/static/icons/og-image.png"', content)

        # Manifest
        self.assertIn('rel="manifest" href="/static/manifest.json"', content)

        # Install App Modal
        self.assertIn('id="install-app-modal"', content)
        self.assertIn('triggerPwaInstall', content)
        self.assertIn('openInstallModal', content)

    def test_manifest_json_structure_and_local_icons(self):
        """Verifies that static/manifest.json is valid JSON with proper local multi-OS icon references and maskable assets."""
        import json, os
        from django.conf import settings

        manifest_path = os.path.join(settings.STATICFILES_DIRS[0], 'manifest.json')
        self.assertTrue(os.path.exists(manifest_path))

        with open(manifest_path, 'r', encoding='utf-8') as f:
            manifest = json.load(f)

        self.assertEqual(manifest.get('name'), 'Filvora - Ultimate Cinematic Streaming')
        self.assertEqual(manifest.get('short_name'), 'Filvora')
        self.assertEqual(manifest.get('display'), 'standalone')
        self.assertEqual(manifest.get('background_color'), '#09090b')

        icons = manifest.get('icons', [])
        self.assertGreaterEqual(len(icons), 4)

        icon_srcs = [i['src'] for i in icons]
        self.assertIn('/static/icons/icon-192.png', icon_srcs)
        self.assertIn('/static/icons/icon-512.png', icon_srcs)
        self.assertIn('/static/icons/icon-192-maskable.png', icon_srcs)
        self.assertIn('/static/icons/icon-512-maskable.png', icon_srcs)

        # Verify maskable purpose is declared
        purposes = [i.get('purpose') for i in icons]
        self.assertIn('maskable', purposes)


class AdminDashboardTestCase(TestCase):
    def setUp(self):
        self.client = Client()
        self.regular_user = User.objects.create_user(username='regular', password='password123')
        self.staff_user = User.objects.create_user(username='staffadmin', password='password123', is_staff=True)
        self.superuser = User.objects.create_superuser(username='superadmin', password='password123', email='admin@filvora.com')

    def test_admin_dashboard_anonymous_redirect(self):
        response = self.client.get('/admin/dashboard/')
        self.assertEqual(response.status_code, 302)
        self.assertIn('/accounts/login/', response.url)

    def test_admin_dashboard_non_staff_redirect(self):
        self.client.login(username='regular', password='password123')
        response = self.client.get('/admin/dashboard/')
        self.assertEqual(response.status_code, 302)

    def test_admin_dashboard_staff_access_success(self):
        self.client.login(username='staffadmin', password='password123')
        # Create active stream and rating to verify feed rendering
        WatchProgress.objects.create(
            user=self.staff_user,
            tmdb_id=157336,
            media_type='movie',
            position_seconds=1200,
            duration_seconds=7200,
            completed=False
        )
        UserRating.objects.create(
            user=self.staff_user,
            tmdb_id=157336,
            media_type='movie',
            score=5
        )
        response = self.client.get('/admin/dashboard/')
        self.assertEqual(response.status_code, 200)
        self.assertIn('system', response.context)
        self.assertIn('users', response.context)
        self.assertIn('streaming', response.context)
        self.assertIn('ratings', response.context)
        self.assertIn('library', response.context)
        self.assertIn('models', response.context)
        content = response.content.decode('utf-8')
        self.assertIn('Admin & Developer Dashboard', content)
        self.assertIn('Purge Cache', content)
        self.assertIn('Test TMDB Ping', content)
        self.assertIn('TMDB #157336', content)

    def test_admin_purge_cache_endpoint(self):
        self.client.login(username='staffadmin', password='password123')
        response = self.client.post('/admin/dashboard/purge-cache/', HTTP_HX_REQUEST='true')
        self.assertEqual(response.status_code, 200)
        self.assertIn('Cache Purged', response.content.decode('utf-8'))

    def test_admin_ping_tmdb_endpoint(self):
        self.client.login(username='staffadmin', password='password123')
        response = self.client.get('/admin/dashboard/ping-tmdb/', HTTP_HX_REQUEST='true')
        self.assertEqual(response.status_code, 200)

    def test_admin_check_db_endpoint(self):
        self.client.login(username='staffadmin', password='password123')
        response = self.client.post('/admin/dashboard/check-db/', HTTP_HX_REQUEST='true')
        self.assertEqual(response.status_code, 200)
        self.assertIn('PRAGMA check', response.content.decode('utf-8'))

    def test_admin_reset_breaker_endpoint(self):
        self.client.login(username='staffadmin', password='password123')
        response = self.client.post('/admin/dashboard/reset-breaker/', HTTP_HX_REQUEST='true')
        self.assertEqual(response.status_code, 200)
        self.assertIn('Circuit Breaker Reset', response.content.decode('utf-8'))

    def test_admin_quick_inspect_endpoints(self):
        self.client.login(username='staffadmin', password='password123')
        # inspect by username
        resp1 = self.client.get('/admin/dashboard/inspect/?q=regular')
        self.assertEqual(resp1.status_code, 200)
        self.assertIn('regular', resp1.content.decode('utf-8'))

        # inspect by tmdb id
        resp2 = self.client.get('/admin/dashboard/inspect/?q=157336')
        self.assertEqual(resp2.status_code, 200)
        self.assertIn('TMDB ID #157336', resp2.content.decode('utf-8'))

    def test_admin_models_registered_in_django_admin(self):
        from django.contrib import admin
        from apps.accounts.models import UserProfile
        from apps.library.models import LibraryItem, CustomCollection, SceneBookmark, FavoritePerson
        from apps.playback.models import PlaybackServerPreference
        from apps.watch.models import WatchProgress, UserRating

        self.assertIn(UserProfile, admin.site._registry)
        self.assertIn(LibraryItem, admin.site._registry)
        self.assertIn(CustomCollection, admin.site._registry)
        self.assertIn(SceneBookmark, admin.site._registry)
        self.assertIn(FavoritePerson, admin.site._registry)
        self.assertIn(PlaybackServerPreference, admin.site._registry)
        self.assertIn(WatchProgress, admin.site._registry)
        self.assertIn(UserRating, admin.site._registry)

    def test_phase1_navbar_active_state_and_version_sync(self):
        """Verifies Phase 1 UI polish: SSR active nav pill, xl badge visibility, and v3.0 footer sync."""
        res = self.client.get('/movies/')
        self.assertEqual(res.status_code, 200)
        html = res.content.decode('utf-8')
        self.assertIn('href="/movies/" class="nav-link whitespace-nowrap px-2.5 lg:px-3 py-1 lg:py-1.5 rounded-full border transition-all duration-200 bg-white/10 text-white font-semibold border-white/15"', html)
        self.assertIn('hidden xl:inline-block', html)
        from django.conf import settings
        self.assertIn(f'Filvora {settings.APP_VERSION_SHORT}', html)
        self.assertIn(settings.APP_RELEASE_TAG, html)
        self.assertNotIn('Filvora v2.5', html)

    def test_phase2_card_hover_stability_and_poster_fade(self):
        """Verifies Phase 2 UI polish: single-axis hover lift, specular card surface, and poster-fade images."""
        res = self.client.get('/')
        self.assertEqual(res.status_code, 200)
        html = res.content.decode('utf-8')
        self.assertIn('group-hover/card:scale-105', html)
        self.assertIn('card-surface-specular', html)
        self.assertIn('poster-fade', html)

    def test_server_management_routes_require_staff(self):
        """Ensures /server-hub/, /server-hub/log/, and /server-access/ are never exposed to unauthenticated guests."""
        for route in ('/server-hub/', '/server-hub/log/', '/server-access/', '/phone-server/'):
            res = self.client.get(route)
            self.assertEqual(res.status_code, 302, f'{route} should redirect unauthenticated guests')
            self.assertIn('/accounts/login/', res.url)

    def test_phase3_mobile_card_quick_sheet(self):
        """Verifies Phase 3 UI polish: shared mobile quick-action bottom sheet and card triggers."""
        res = self.client.get('/')
        self.assertEqual(res.status_code, 200)
        html = res.content.decode('utf-8')
        self.assertIn('id="mobile-card-sheet"', html)
        self.assertIn('id="sheet-watchlist-btn"', html)
        self.assertIn('id="sheet-watched-btn"', html)
        self.assertIn('openCardQuickSheet(this)', html)

    def test_phase4_hero_spotlight_carousel_and_calm_hierarchy(self):
        """Verifies Phase 4 UI polish: multi-spotlight hero slides, calm status dot, and carousel controls."""
        res = self.client.get('/')
        self.assertEqual(res.status_code, 200)
        self.assertIn('hero_slides', res.context)
        self.assertGreaterEqual(len(res.context['hero_slides']), 1)
        self.assertLessEqual(len(res.context['hero_slides']), 5)
        html = res.content.decode('utf-8')
        self.assertIn('id="hero-spotlight"', html)
        self.assertIn('class="hero-slide', html)
        hero_chunk = html.split('id="hero-spotlight"', 1)[1].split('</section>', 1)[0]
        self.assertNotIn('animate-pulse-slow', hero_chunk)
        self.assertNotIn('animate-ping', hero_chunk)
        if len(res.context['hero_slides']) > 1:
            self.assertIn('id="hero-prev-btn"', html)
            self.assertIn('id="hero-next-btn"', html)
            self.assertIn('id="hero-dots"', html)

    def test_phase5_filter_chips_sort_pills_and_watchlist_view_toggle(self):
        """Verifies Phase 5 UI polish: active filter chips, browse sort pills, and My List grid/list toggle."""
        res_movies = self.client.get('/movies/?genre=28&sort=primary_release_date.asc')
        self.assertEqual(res_movies.status_code, 200)
        html_m = res_movies.content.decode('utf-8')
        self.assertIn('id="browse-sort-pills"', html_m)
        self.assertIn('id="active-filter-chips"', html_m)
        self.assertIn('Sort: Release Date (Oldest)', html_m)

        res_discover = self.client.get('/discover/?type=tv&rating=8.0&sort=primary_release_date.desc')
        self.assertEqual(res_discover.status_code, 200)
        html_d = res_discover.content.decode('utf-8')
        self.assertIn('id="discover-sort-pills"', html_d)
        self.assertIn('id="discover-active-chips"', html_d)
        self.assertNotIn('Phase 04', html_d)

        from apps.library.models import LibraryItem
        LibraryItem.objects.create(user=self.regular_user, tmdb_id=157336, media_type='movie')
        self.client.login(username='regular', password='password123')
        res_lib = self.client.get('/library/')
        self.assertEqual(res_lib.status_code, 200)
        html_l = res_lib.content.decode('utf-8')
        self.assertIn('id="watchlist-view-grid-btn"', html_l)
        self.assertIn('id="watchlist-view-list-btn"', html_l)
        self.assertIn('watchlist-list-release', html_l)
        self.assertIn('watchlist-list-actions', html_l)
        self.assertIn('main.js?v=', html_l)
        self.assertIn('setWatchlistView(', html_l)

    def test_phase6_view_transitions_and_shimmer_skeletons(self):
        """Verifies Phase 6 polish: native @view-transition, search shimmer skeletons, and season episode skeleton."""
        res_home = self.client.get('/')
        self.assertEqual(res_home.status_code, 200)
        html_home = res_home.content.decode('utf-8')
        self.assertIn('@view-transition', html_home)
        self.assertIn('id="search-loading-skeleton"', html_home)
        self.assertIn('id="mobile-search-loading-skeleton"', html_home)
        self.assertIn('hx-indicator="#search-loading-skeleton"', html_home)

        res_series = self.client.get('/series/1399/')
        self.assertEqual(res_series.status_code, 200)
        html_series = res_series.content.decode('utf-8')
        self.assertIn('id="episodes-loading-skeleton"', html_series)
        self.assertIn('skeleton-shimmer', html_series)
        if 'id="season-tabs-track"' in html_series:
            self.assertIn('hx-indicator="#episodes-loading-skeleton"', html_series)

    def test_home_upcoming_does_not_force_gta_vi(self):
        """HomeView should not forcibly prepend the released GTA VI special into Upcoming Blockbusters."""
        from unittest.mock import patch
        mock_upcoming = [
            {"id": 999001, "title": "Future Release One", "release_date": "2027-05-01", "media_type": "movie"},
            {"id": 999002, "title": "Future Release Two", "release_date": "2027-06-15", "media_type": "movie"},
        ]
        with patch('apps.tmdb.client.TMDBClient.get_movies_catalog', return_value=mock_upcoming):
            res = self.client.get('/')
        self.assertEqual(res.status_code, 200)
        upcoming = res.context['upcoming_releases']
        self.assertEqual([m['id'] for m in upcoming], [999001, 999002])
        self.assertFalse(any(m.get('id') in [1744462, 1222222] for m in upcoming))

    def test_logged_out_navbar_prevents_overlap(self):
        """Logged-out navbar hides account links (Recommended, My List), uses bounded flex containers, and syncs xl search breakpoints."""
        self.client.logout()
        res = self.client.get('/')
        self.assertEqual(res.status_code, 200)
        html = res.content.decode('utf-8')
        self.assertIn('min-w-0 flex-1 overflow-x-auto no-scrollbar', html)
        self.assertIn('class="hidden xl:block relative" id="navbar-search-container"', html)
        self.assertIn('class="hidden xl:hidden fixed top-0 left-0 right-0 z-[60]', html)
        nav_html = html.split('<nav', 1)[1].split('</nav>', 1)[0]
        self.assertNotIn('href="/library/"', nav_html)
        self.assertNotIn('href="/recommendations/"', nav_html)
        self.assertIn('Sign In', nav_html)
        self.assertIn('Sign Up', nav_html)

        # Logged-in users still see Recommended and My List in the top navbar
        self.client.login(username='regular', password='password123')
        res_auth = self.client.get('/')
        self.assertEqual(res_auth.status_code, 200)
        html_auth = res_auth.content.decode('utf-8')
        nav_html_auth = html_auth.split('<nav', 1)[1].split('</nav>', 1)[0]
        self.assertIn('href="/library/"', nav_html_auth)
        self.assertIn('href="/recommendations/"', nav_html_auth)

    def test_horizontal_rail_smooth_drag_and_anti_snap_assets(self):
        """Horizontal rails disable scroll-smooth/snap interference and support left/right mouse drag without ghost drags."""
        import os
        from django.conf import settings
        css_path = os.path.join(settings.BASE_DIR, 'static', 'css', 'main.css')
        js_path = os.path.join(settings.BASE_DIR, 'static', 'js', 'main.js')
        with open(css_path, 'r', encoding='utf-8') as f:
            css = f.read()
        with open(js_path, 'r', encoding='utf-8') as f:
            js = f.read()

        self.assertIn('scroll-behavior: auto !important;', css)
        self.assertIn('scroll-snap-type: none !important;', css)
        self.assertIn('.rail-track.is-dragging > *', css)
        self.assertIn("track.addEventListener('dragstart'", js)
        self.assertIn("track.addEventListener('contextmenu'", js)
        self.assertIn('e.button !== 0 && e.button !== 2', js)
        self.assertIn('requestAnimationFrame(step)', js)

    def test_mobile_host_sqlite_pragmas_and_mmap(self):
        """Verifies SQLite PRAGMAs include WAL, memory-mapped I/O (128MB), RAM cache, and memory temp store for phone flash endurance."""
        from django.conf import settings
        db_opts = settings.DATABASES['default'].get('OPTIONS', {})
        init_cmd = db_opts.get('init_command', '')
        self.assertIn('PRAGMA journal_mode=WAL;', init_cmd)
        self.assertIn('PRAGMA synchronous=NORMAL;', init_cmd)
        self.assertIn('PRAGMA mmap_size=134217728;', init_cmd)
        self.assertIn('PRAGMA cache_size=-8000;', init_cmd)
        self.assertIn('PRAGMA temp_store=MEMORY;', init_cmd)

    def test_bounded_log_rotation_configuration(self):
        """Verifies server logging enforces 5MB maximum file size with 2 backups to prevent phone flash storage bloat."""
        from django.conf import settings
        logging_conf = getattr(settings, 'LOGGING', {})
        handlers = logging_conf.get('handlers', {})
        self.assertIn('rotating_file', handlers)
        rotating = handlers['rotating_file']
        self.assertEqual(rotating['class'], 'logging.handlers.RotatingFileHandler')
        self.assertLessEqual(rotating['maxBytes'], 5 * 1024 * 1024)
        self.assertLessEqual(rotating['backupCount'], 2)

    def test_whitenoise_and_static_cache_configuration(self):
        """Verifies WhiteNoise middleware is configured for compressed, immutable static asset serving."""
        from django.conf import settings
        self.assertIn('whitenoise.middleware.WhiteNoiseMiddleware', settings.MIDDLEWARE)
        self.assertIn('whitenoise', settings.STATICFILES_STORAGE.lower())
        self.assertTrue(getattr(settings, 'WHITENOISE_USE_FINDERS', False))

    def test_mobile_bottom_navigation_dock_rendered(self):
        """Verifies mobile bottom navigation dock renders with links to Home, Discover, Movies, Series, and My List."""
        response = self.client.get('/')
        self.assertEqual(response.status_code, 200)
        html = response.content.decode('utf-8')
        self.assertIn('Mobile Bottom Navigation Bar', html)
        self.assertIn('href="/"', html)
        self.assertIn('href="/discover/"', html)
        self.assertIn('href="/movies/"', html)
        self.assertIn('href="/series/"', html)
        self.assertIn('href="/library/"', html)

    def test_continue_watching_remaining_display_and_glow_bar(self):
        """Verifies Continue Watching calculates remaining_display (e.g. Xm left) and renders glow bar."""
        self.client.login(username='regular', password='password123')
        # 1200 position, 3600 duration -> 2400 remaining (40m left)
        WatchProgress.objects.create(
            user=self.regular_user,
            tmdb_id=157336,
            media_type='movie',
            position_seconds=1200,
            duration_seconds=3600,
            completed=False
        )
        response = self.client.get('/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.context['continue_watching']), 1)
        cw_item = response.context['continue_watching'][0]
        self.assertEqual(cw_item['remaining_display'], '40m left')
        html = response.content.decode('utf-8')
        self.assertIn('40m left', html)
        self.assertIn('shadow-[0_0_8px_rgba(229,9,20,0.8)]', html)

    def test_user_watch_context_progress_map(self):
        """Verifies user_watch_context populates user_progress_map for in-progress titles (5% to 95%)."""
        self.client.login(username='regular', password='password123')
        WatchProgress.objects.create(
            user=self.regular_user,
            tmdb_id=99999,
            media_type='movie',
            position_seconds=1800,
            duration_seconds=3600, # 50%
            completed=False
        )
        response = self.client.get('/')
        self.assertEqual(response.status_code, 200)
        self.assertIn('user_progress_map', response.context)
        self.assertIn('movie:99999', response.context['user_progress_map'])
        self.assertEqual(response.context['user_progress_map']['movie:99999'], 50.0)

    def test_platform_badge_svg_rendering(self):
        """Verifies platform_badge component renders official SVG vector logos for major streaming services."""
        from django.template.loader import render_to_string
        disney_html = render_to_string('components/platform_badge.html', {'platform': 'Disney+'})
        self.assertIn('Disney+', disney_html)
        self.assertIn('<svg', disney_html)

        netflix_html = render_to_string('components/platform_badge.html', {'platform': 'Netflix'})
        self.assertIn('Netflix', netflix_html)
        self.assertIn('#e50914', netflix_html)

        apple_html = render_to_string('components/platform_badge.html', {'platform': 'Apple TV+'})
        self.assertIn('Apple TV+', apple_html)

        prime_html = render_to_string('components/platform_badge.html', {'platform': 'Prime Video'})
        self.assertIn('Prime Video', prime_html)

    def test_spotlight_modal_rendered_in_base_template(self):
        """Verifies Command-K Spotlight modal component is rendered in base template with Omnibar input and shortcuts."""
        response = self.client.get('/')
        self.assertEqual(response.status_code, 200)
        html = response.content.decode('utf-8')
        self.assertIn('id="spotlight-modal"', html)
        self.assertIn('id="spotlight-input"', html)
        self.assertIn('id="spotlight-results"', html)
        self.assertIn('Ctrl K', html)
        self.assertIn('ESC', html)

    def test_spotlight_recent_searches_scoped_to_active_profile(self):
        """Verifies active profile ID is exposed for profile-isolated Spotlight search history."""
        from django.contrib.auth.models import User
        from apps.accounts.models import UserProfile

        # Guest user receives 'guest' scope
        guest_resp = self.client.get('/')
        self.assertIn("window.__activeProfileId = 'guest';", guest_resp.content.decode('utf-8'))

        user = User.objects.create_user(username='search_scope_user', password='pw')
        p1 = UserProfile.objects.create(user=user, name='Profile One')
        p2 = UserProfile.objects.create(user=user, name='Profile Two')
        self.client.force_login(user)

        resp1 = self.client.get('/')
        self.assertIn(f"window.__activeProfileId = '{p1.id}';", resp1.content.decode('utf-8'))

        # Switch to second profile and verify scope changes
        self.client.post(f'/accounts/profiles/{p2.id}/switch/')
        resp2 = self.client.get('/')
        self.assertIn(f"window.__activeProfileId = '{p2.id}';", resp2.content.decode('utf-8'))

    def test_home_rate_what_you_watched_rail(self):
        """Verifies Home shows unrated completed titles and hides them once rated."""
        from apps.watch.models import WatchProgress, UserRating
        user = User.objects.create_user(username='raterailuser', password='password123')
        profile = user.profiles.first()
        WatchProgress.objects.create(
            user=user,
            profile=profile,
            tmdb_id=550,
            media_type='movie',
            position_seconds=7000,
            duration_seconds=7200,
            completed=True,
        )
        self.client.login(username='raterailuser', password='password123')
        resp = self.client.get('/')
        self.assertEqual(resp.status_code, 200)
        self.assertIn('Rate What You Watched', resp.content.decode('utf-8'))

        UserRating.objects.create(
            user=user,
            profile=profile,
            tmdb_id=550,
            media_type='movie',
            score=5,
        )
        resp2 = self.client.get('/')
        self.assertEqual(resp2.status_code, 200)
        self.assertNotIn('id="rate-watched-section"', resp2.content.decode('utf-8'))

    def test_tv_season_and_series_milestone_rating_prompts(self):
        """TV shows only prompt after Season 1+ or full series, and re-ask after completing newer seasons."""
        import datetime
        from unittest.mock import patch
        from django.utils import timezone
        from apps.watch.models import WatchProgress, UserRating
        from apps.tmdb.client import TMDBClient

        user = User.objects.create_user(username='tvmsuser', password='password123')
        profile = user.profiles.first()
        self.client.login(username='tvmsuser', password='password123')

        mock_tv = {
            'id': 1396,
            'name': 'Breaking Bad',
            'first_air_date': '2008-01-20',
            'poster_path': '/bb.jpg',
            'seasons': [
                {'season_number': 0, 'episode_count': 9, 'air_date': '2009-02-17'},
                {'season_number': 1, 'episode_count': 3, 'air_date': '2008-01-20'},
                {'season_number': 2, 'episode_count': 2, 'air_date': '2009-03-08'},
                {'season_number': 3, 'episode_count': 2, 'air_date': '2010-03-21'},
            ],
        }
        now = timezone.now()

        with patch.object(TMDBClient, 'get_content_summary', return_value=mock_tv):
            # 1. Only 1 of 3 episodes in Season 1 completed -> must NOT ask yet
            WatchProgress.objects.create(
                user=user, profile=profile, tmdb_id=1396, media_type='tv',
                season=1, episode=1, completed=True, completed_at=now - datetime.timedelta(days=5)
            )
            r1 = self.client.get('/')
            self.assertEqual(r1.status_code, 200)
            self.assertEqual(r1.context['unrated_completed'], [])

            # 2. Complete Season 1 (episodes 2 and 3) -> asks with "Season 1 Complete"
            for ep in (2, 3):
                WatchProgress.objects.create(
                    user=user, profile=profile, tmdb_id=1396, media_type='tv',
                    season=1, episode=ep, completed=True, completed_at=now - datetime.timedelta(days=3)
                )
            r2 = self.client.get('/')
            items = r2.context['unrated_completed']
            self.assertEqual(len(items), 1)
            self.assertEqual(items[0]['prompt_key'], 'tv:1396:s1')
            self.assertEqual(items[0]['milestone_label'], 'Season 1 Complete')
            self.assertFalse(items[0]['is_re_rate'])

            # 3. Rate 4/5 right after Season 1 -> hidden until Season 2 completes
            rating = UserRating.objects.create(
                user=user, profile=profile, tmdb_id=1396, media_type='tv', score=4
            )
            UserRating.objects.filter(id=rating.id).update(updated_at=now - datetime.timedelta(days=2))
            r3 = self.client.get('/')
            self.assertEqual(r3.context['unrated_completed'], [])

            # 4. Finish Season 2 AFTER rating -> re-asks with "Update · Season 2 Complete" & Was 4/5
            for ep in (1, 2):
                WatchProgress.objects.create(
                    user=user, profile=profile, tmdb_id=1396, media_type='tv',
                    season=2, episode=ep, completed=True, completed_at=now - datetime.timedelta(hours=1)
                )
            r4 = self.client.get('/')
            items4 = r4.context['unrated_completed']
            self.assertEqual(len(items4), 1)
            self.assertEqual(items4[0]['prompt_key'], 'tv:1396:s2')
            self.assertEqual(items4[0]['milestone_label'], 'Season 2 Complete')
            self.assertTrue(items4[0]['is_re_rate'])
            self.assertEqual(items4[0]['current_score'], 4)
            self.assertEqual(items4[0]['default_hint'], 'Was 4/5')

            # 5. Finish Season 3 (all aired seasons done) -> "Series Complete"
            for ep in (1, 2):
                WatchProgress.objects.create(
                    user=user, profile=profile, tmdb_id=1396, media_type='tv',
                    season=3, episode=ep, completed=True, completed_at=now
                )
            r5 = self.client.get('/')
            items5 = r5.context['unrated_completed']
            self.assertEqual(len(items5), 1)
            self.assertEqual(items5[0]['prompt_key'], 'tv:1396:complete')
            self.assertEqual(items5[0]['milestone_label'], 'Series Complete')
            self.assertTrue(items5[0]['is_re_rate'])

    def test_recommendation_franchise_diversity_and_disliked_seed_exclusion(self):
        """Ensures Spider-Man clones are capped at 1 per rail and 1-2 star watched titles never become seeds."""
        from apps.core.recommendations import RecommendationEngine
        from apps.watch.models import WatchProgress, UserRating

        engine = RecommendationEngine()

        # Title root normalization
        self.assertEqual(engine._extract_title_root('Spider-Man: Homecoming'), 'spider-man')
        self.assertEqual(engine._extract_title_root('Spider-Man 2'), 'spider-man')
        self.assertEqual(engine._extract_title_root('The Amazing Spider-Man 2'), 'spider-man')
        self.assertEqual(engine._extract_title_root('Harry Potter and the Chamber of Secrets'), 'harry potter')

        # Diverse selection caps franchise clones
        pool = [
            {'id': 1, 'title': 'Spider-Man: Far From Home', 'media_type': 'movie'},
            {'id': 2, 'title': 'Spider-Man: No Way Home', 'media_type': 'movie'},
            {'id': 3, 'title': 'The Amazing Spider-Man', 'media_type': 'movie'},
            {'id': 4, 'title': 'Guardians of the Galaxy', 'media_type': 'movie'},
            {'id': 5, 'title': 'Doctor Strange', 'media_type': 'movie'},
            {'id': 6, 'title': 'Iron Man', 'media_type': 'movie'},
            {'id': 7, 'title': 'Deadpool', 'media_type': 'movie'},
        ]
        selected = engine._select_diverse_recs(
            pool,
            exclude_keys=set(),
            global_seen_ids=set(),
            seed_id=999,
            limit=5,
            max_per_franchise=1,
            allowed_seed_keys={'root_spider-man'},
            max_seed_matches=1,
        )
        selected_titles = [i['title'] for i in selected]
        spider_count = sum(1 for t in selected_titles if 'Spider-Man' in t)
        self.assertEqual(spider_count, 1)
        self.assertIn('Guardians of the Galaxy', selected_titles)
        self.assertIn('Deadpool', selected_titles)

        # Disliked watched title is excluded from watch-history seeds
        user = User.objects.create_user(username='divuser', password='password123')
        profile = user.profiles.first()
        WatchProgress.objects.create(
            user=user, profile=profile, tmdb_id=550, media_type='movie',
            position_seconds=7000, duration_seconds=7200, completed=True,
        )
        UserRating.objects.create(user=user, profile=profile, tmdb_id=550, media_type='movie', score=1)
        rails = engine.get_contextual_rails(user, profile=profile, max_rails=2)
        self.assertFalse(any(r['tmdb_id'] == 550 for r in rails))

    def test_recommendations_exclude_unreleased_and_posterless_sequels(self):
        """Ensures unreleased/TBA titles like Pushpa 3 or Krrish 4 never appear in recommendation rails."""
        from unittest.mock import patch
        from apps.core.recommendations import RecommendationEngine

        engine = RecommendationEngine()

        mock_coll = {
            'id': 921781,
            'parts': [
                {'id': 1, 'title': 'Pushpa: The Rise', 'release_date': '2021-12-17', 'poster_path': '/p1.jpg', 'is_released': True},
                {'id': 2, 'title': 'Pushpa 2 - The Rule', 'release_date': '2024-12-05', 'poster_path': '/p2.jpg', 'is_released': True},
                {'id': 3, 'title': 'Pushpa 3 - The Rampage', 'release_date': '', 'poster_path': None, 'is_released': False},
                {'id': 4, 'title': 'Pushpa 4 - Future', 'release_date': '2029-05-01', 'poster_path': '/p4.jpg', 'is_released': False},
            ],
        }
        details = {'belongs_to_collection': {'id': 921781}, 'release_date': '2024-12-05'}

        with patch.object(engine.client, 'get_collection', return_value=mock_coll):
            recs = engine._get_collection_parts_recs(details, tid=2, exclude_keys={('movie', 2)}, global_seen_ids=set(), max_parts=2)
            self.assertEqual([r['id'] for r in recs], [1])

        pool = [
            {'id': 10, 'title': 'Unreleased Movie', 'release_date': '2028-01-01', 'media_type': 'movie'},
            {'id': 11, 'title': 'TBA Sequel', 'release_date': '', 'media_type': 'movie'},
            {'id': 12, 'title': 'Salaar', 'release_date': '2023-12-22', 'media_type': 'movie'},
        ]
        selected = engine._select_diverse_recs(pool, exclude_keys=set(), global_seen_ids=set(), limit=5)
        self.assertEqual([r['id'] for r in selected], [12])














