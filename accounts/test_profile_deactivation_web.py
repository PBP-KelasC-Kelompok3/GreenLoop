from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse


class ProfileDeactivationWebTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username='profile_deactivation_user',
            email='profile@example.com',
            password='Valid-delete-account-password-93!',
        )
        self.client.force_login(self.user)

    def test_profile_shows_deactivation_section_after_account_edit_form(self):
        response = self.client.get(reverse('profile'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Nonaktifkan Akun')
        content = response.content.decode()
        self.assertLess(
            content.index('name="username"'),
            content.index('id="deactivate-account-title"'),
        )

    def test_deactivation_dialog_has_password_cancel_and_confirmation_controls(self):
        response = self.client.get(reverse('profile'))

        self.assertContains(response, '<dialog', html=False)
        self.assertContains(response, 'id="deactivation-password"', html=False)
        self.assertContains(response, 'id="cancel-deactivation"', html=False)
        self.assertContains(response, 'id="confirm-deactivation"', html=False)
        self.assertContains(response, 'js/account_deactivation.')

    def test_admin_profile_also_shows_deactivation_section_below_account_edit(self):
        admin = get_user_model().objects.create_superuser(
            username='profile_deactivation_admin',
            email='admin@example.com',
            password='Valid-delete-account-password-93!',
        )
        self.client.force_login(admin)

        response = self.client.get(reverse('profile'))

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'accounts/admin_profile.html')
        self.assertContains(response, 'Nonaktifkan Akun')
        content = response.content.decode()
        self.assertLess(
            content.index('name="username"'),
            content.index('id="deactivate-account-title"'),
        )
