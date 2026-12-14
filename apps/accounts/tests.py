from django.test import TestCase, Client
from django.contrib.auth.models import User
from apps.accounts.models import UserProfile

class AccountsTestCase(TestCase):
    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user(username='accountuser', password='password123')

    def test_profiles_view(self):
        self.client.login(username='accountuser', password='password123')
        response = self.client.get('/accounts/profiles/')
        self.assertEqual(response.status_code, 200)
        self.assertIn('profiles', response.context)
        self.assertGreaterEqual(len(response.context['profiles']), 1)

    def test_create_profile(self):
        self.client.login(username='accountuser', password='password123')
        response = self.client.post('/accounts/profiles/create/', {
            'name': 'Kids Profile',
            'is_kids': 'on'
        })
        self.assertEqual(response.status_code, 302)
        kids_profile = UserProfile.objects.filter(user=self.user, name='Kids Profile').first()
        self.assertIsNotNone(kids_profile)
        self.assertTrue(kids_profile.is_kids)

    def test_switch_profile(self):
        self.client.login(username='accountuser', password='password123')
        p = UserProfile.objects.create(user=self.user, name='Guest', is_kids=False)
        response = self.client.get(f'/accounts/profiles/{p.id}/switch/')
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.client.session.get('active_profile_id'), p.id)

    def test_delete_profile(self):
        self.client.login(username='accountuser', password='password123')
        p1 = UserProfile.objects.create(user=self.user, name='Profile 1')
        p2 = UserProfile.objects.create(user=self.user, name='Profile 2')
        response = self.client.post(f'/accounts/profiles/{p2.id}/delete/')
        self.assertEqual(response.status_code, 302)
        self.assertFalse(UserProfile.objects.filter(id=p2.id).exists())

    def test_update_profile(self):
        self.client.login(username='accountuser', password='password123')
        p = UserProfile.objects.create(user=self.user, name='Original Name', is_kids=False)
        response = self.client.post(f'/accounts/profiles/{p.id}/update/', {
            'name': 'Updated Name',
            'is_kids': 'on',
            'avatar_color': '3b82f6'
        })
        self.assertEqual(response.status_code, 302)
        p.refresh_from_db()
        self.assertEqual(p.name, 'Updated Name')
        self.assertTrue(p.is_kids)
        self.assertIn('3b82f6', p.avatar)

    def test_register_view_get(self):
        response = self.client.get('/accounts/register/')
        self.assertEqual(response.status_code, 200)
        self.assertIn('form', response.context)

    def test_register_valid_submission(self):
        response = self.client.post('/accounts/register/', {
            'username': 'newuser123',
            'password1': 'SecretP@ssword123!',
            'password2': 'SecretP@ssword123!'
        })
        self.assertEqual(response.status_code, 302)
        new_user = User.objects.filter(username='newuser123').first()
        self.assertIsNotNone(new_user)
        # Default profile auto-created
        profile = UserProfile.objects.filter(user=new_user).first()
        self.assertIsNotNone(profile)
        self.assertEqual(profile.name, 'Newuser123')
        self.assertEqual(self.client.session.get('active_profile_id'), profile.id)

    def test_register_invalid_submission(self):
        response = self.client.post('/accounts/register/', {
            'username': 'baduser',
            'password1': 'passwordOne',
            'password2': 'passwordMismatch'
        })
        self.assertEqual(response.status_code, 200)
        self.assertFalse(User.objects.filter(username='baduser').exists())

    def test_delete_last_remaining_profile_prevented(self):
        self.client.login(username='accountuser', password='password123')
        # Ensure only 1 profile exists
        UserProfile.objects.filter(user=self.user).delete()
        sole_profile = UserProfile.objects.create(user=self.user, name='Sole Profile')
        self.assertEqual(UserProfile.objects.filter(user=self.user).count(), 1)
        # Attempt delete
        response = self.client.post(f'/accounts/profiles/{sole_profile.id}/delete/')
        self.assertEqual(response.status_code, 302)
        # Profile still exists because count was 1
        self.assertTrue(UserProfile.objects.filter(id=sole_profile.id).exists())

    def test_cross_user_profile_access_forbidden(self):
        other_user = User.objects.create_user(username='otheruser', password='password123')
        other_profile = UserProfile.objects.create(user=other_user, name='Other Profile')
        self.client.login(username='accountuser', password='password123')
        # Switching to someone else's profile returns 404
        res_switch = self.client.get(f'/accounts/profiles/{other_profile.id}/switch/')
        self.assertEqual(res_switch.status_code, 404)
        # Deleting someone else's profile returns 404
        res_del = self.client.post(f'/accounts/profiles/{other_profile.id}/delete/')
        self.assertEqual(res_del.status_code, 404)

    def test_unauthenticated_profiles_redirect(self):
        response = self.client.get('/accounts/profiles/')
        self.assertEqual(response.status_code, 302)
        self.assertIn('/accounts/login/', response.url)

    def test_login_view_renders_minimalist_auth_header(self):
        response = self.client.get('/accounts/login/')
        self.assertEqual(response.status_code, 200)
        content = response.content.decode('utf-8')
        # Minimalist auth header should be present
        self.assertIn('Sign Up', content)
        self.assertIn('Browse Catalog', content)
        self.assertIn('id_username', content)
        self.assertIn('id_password', content)
        self.assertIn('togglePasswordVisibility', content)
        # Global header search should NOT be present on distraction-free auth view
        self.assertNotIn('id="header-search"', content)

    def test_login_valid_submission(self):
        response = self.client.post('/accounts/login/', {
            'username': 'accountuser',
            'password': 'password123'
        })
        self.assertEqual(response.status_code, 302)

    def test_register_view_renders_minimalist_auth_header(self):
        response = self.client.get('/accounts/register/')
        self.assertEqual(response.status_code, 200)
        content = response.content.decode('utf-8')
        self.assertIn('Sign In', content)
        self.assertIn('Browse Catalog', content)
        self.assertIn('id_username', content)
        self.assertIn('id_password1', content)
        self.assertIn('id_password2', content)
        self.assertIn('togglePasswordVisibility', content)
        self.assertNotIn('id="header-search"', content)

    def test_register_migrates_guest_session_progress(self):
        """Verifies that user registration claims guest watch progress and server preferences."""
        from apps.watch.guest_session import GUEST_PROGRESS_SESSION_KEY, GUEST_SERVER_SESSION_KEY
        from apps.watch.models import WatchProgress
        from apps.playback.models import PlaybackServerPreference

        # Seed guest session in client
        session = self.client.session
        session[GUEST_PROGRESS_SESSION_KEY] = {
            'movie:157336': {
                'tmdb_id': 157336,
                'media_type': 'movie',
                'position_seconds': 1420.0,
                'duration_seconds': 7200.0,
                'completed': False,
                'updated_at': 1700000000.0,
            }
        }
        session[GUEST_SERVER_SESSION_KEY] = {
            'movie:157336:0:0': 'vidfast'
        }
        session.save()

        # Submit registration
        res = self.client.post('/accounts/register/', {
            'username': 'migratedguestuser',
            'password1': 'StrongP@ssword123!',
            'password2': 'StrongP@ssword123!'
        })
        self.assertEqual(res.status_code, 302)

        new_user = User.objects.filter(username='migratedguestuser').first()
        self.assertIsNotNone(new_user)

        # Verify progress was claimed
        progress = WatchProgress.objects.filter(user=new_user, tmdb_id=157336).first()
        self.assertIsNotNone(progress)
        self.assertEqual(progress.position_seconds, 1420.0)
        self.assertEqual(progress.duration_seconds, 7200.0)
        self.assertFalse(progress.completed)

        # Verify server preference was claimed
        pref = PlaybackServerPreference.objects.filter(user=new_user, tmdb_id=157336).first()
        self.assertIsNotNone(pref)
        self.assertEqual(pref.provider_id, 'vidfast')

        # Verify session keys were cleared and welcome notice was set
        post_session = self.client.session
        self.assertNotIn(GUEST_PROGRESS_SESSION_KEY, post_session)
        self.assertNotIn(GUEST_SERVER_SESSION_KEY, post_session)
        self.assertIn('filvora_guest_migrated_notice', post_session)
        self.assertIn('Restored 1 guest stream', post_session['filvora_guest_migrated_notice'])

    def test_login_migrates_guest_session_progress(self):
        """Verifies that user login claims guest watch progress into active profile."""
        from apps.watch.guest_session import GUEST_PROGRESS_SESSION_KEY
        from apps.watch.models import WatchProgress

        session = self.client.session
        session[GUEST_PROGRESS_SESSION_KEY] = {
            'tv:1399': {
                'tmdb_id': 1399,
                'media_type': 'tv',
                'season': 1,
                'episode': 2,
                'position_seconds': 950.0,
                'duration_seconds': 3600.0,
                'completed': False,
                'updated_at': 1700000000.0,
            }
        }
        session.save()

        # Log in
        res = self.client.post('/accounts/login/', {
            'username': 'accountuser',
            'password': 'password123'
        })
        self.assertEqual(res.status_code, 302)

        # Verify claimed
        progress = WatchProgress.objects.filter(user=self.user, tmdb_id=1399, season=1, episode=2).first()
        self.assertIsNotNone(progress)
        self.assertEqual(progress.position_seconds, 950.0)

    def test_navbar_quick_profile_switcher_and_next_redirect(self):
        """Verifies navbar renders 1-click profile switch links and switch_profile preserves safe next URL."""
        self.client.login(username='accountuser', password='password123')
        p1 = UserProfile.objects.create(user=self.user, name='Main', is_kids=False)
        p2 = UserProfile.objects.create(user=self.user, name='Kids', is_kids=True)

        session = self.client.session
        session['active_profile_id'] = p1.id
        session.save()

        res = self.client.get('/movies/')
        self.assertEqual(res.status_code, 200)
        html = res.content.decode('utf-8')
        self.assertIn(f'/accounts/profiles/{p2.id}/switch/?next=', html)
        self.assertIn('Manage Profiles', html)

        # Switching with safe next URL returns user directly to /movies/
        sw_res = self.client.get(f'/accounts/profiles/{p2.id}/switch/?next=/movies/')
        self.assertEqual(sw_res.status_code, 302)
        self.assertEqual(sw_res.url, '/movies/')
        self.assertEqual(self.client.session.get('active_profile_id'), p2.id)

        # Open redirect protection: external next falls back to /
        ext_res = self.client.get(f'/accounts/profiles/{p1.id}/switch/?next=https://evil.example.com/')
        self.assertEqual(ext_res.status_code, 302)
        self.assertEqual(ext_res.url, '/')


