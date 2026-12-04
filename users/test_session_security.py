from django.contrib.auth import (
    HASH_SESSION_KEY,
    get_user,
)

from django.core.exceptions import ValidationError

from django.test import (
    Client,
    RequestFactory,
    TestCase,
    override_settings,
)

from django.utils.crypto import salted_hmac

from users.models import User
from users.services import change_user_status


# ==========================================================
# SESSION SECURITY INTEGRATION TESTS
# ==========================================================


@override_settings(
    PASSWORD_HASHERS=[
        "django.contrib.auth.hashers.PBKDF2PasswordHasher",
    ],
    SESSION_ENGINE="django.contrib.sessions.backends.db",
)
class SessionSecurityTests(TestCase):

    PASSWORD = "OriginalPassword123!"
    NEW_PASSWORD = "UpdatedPassword456!"

    @classmethod
    def setUpTestData(cls):

        cls.manager = User.objects.create_user(
            username="security_manager",
            email="manager@example.com",
            password=cls.PASSWORD,
            account_type=User.AccountType.MANAGER,
        )

        cls.member = User.objects.create_user(
            username="security_member",
            email="member@example.com",
            password=cls.PASSWORD,
            account_type=User.AccountType.MEMBER,
            created_by=cls.manager,
        )

    # ======================================================
    # SESSION HELPERS
    # ======================================================

    def authenticated_client(self):

        client = Client()

        self.assertTrue(
            client.login(
                username=self.member.username,
                password=self.PASSWORD,
            )
        )

        return client

    def get_authenticated_user(self, client):

        request = RequestFactory().get("/")

        request.session = client.session

        return get_user(request)

    def assert_authenticated(self, client):

        user = self.get_authenticated_user(client)

        self.assertTrue(user.is_authenticated)
        self.assertEqual(user.pk, self.member.pk)

    def assert_anonymous(self, client):

        user = self.get_authenticated_user(client)

        self.assertFalse(user.is_authenticated)

    def change_status(self, is_active):

        return change_user_status(
            actor=self.manager,
            user_id=self.member.pk,
            is_active=is_active,
            administrative=False,
        )

    # ======================================================
    # AUTHENTICATION
    # ======================================================

    def test_active_user_can_authenticate(self):

        client = self.authenticated_client()

        self.assert_authenticated(client)

    def test_multiple_sessions_are_supported(self):

        first = self.authenticated_client()
        second = self.authenticated_client()

        self.assertNotEqual(
            first.session.session_key,
            second.session.session_key,
        )

        self.assert_authenticated(first)
        self.assert_authenticated(second)

    # ======================================================
    # ACCOUNT DEACTIVATION
    # ======================================================

    def test_deactivation_increments_session_version(self):

        previous_version = self.member.session_version

        updated = self.change_status(False)

        self.member.refresh_from_db()

        self.assertFalse(updated.is_active)
        self.assertFalse(self.member.is_active)

        self.assertEqual(
            self.member.session_version,
            previous_version + 1,
        )

    def test_deactivation_revokes_multiple_sessions(self):

        first = self.authenticated_client()
        second = self.authenticated_client()

        self.change_status(False)

        self.assert_anonymous(first)
        self.assert_anonymous(second)

    def test_inactive_user_cannot_authenticate(self):

        self.change_status(False)

        client = Client()

        self.assertFalse(
            client.login(
                username=self.member.username,
                password=self.PASSWORD,
            )
        )

    def test_redundant_deactivation_preserves_version(self):

        first = self.change_status(False)
        second = self.change_status(False)

        self.assertEqual(
            first.session_version,
            second.session_version,
        )

    # ======================================================
    # ACCOUNT REACTIVATION
    # ======================================================

    def test_reactivation_preserves_session_version(self):

        deactivated = self.change_status(False)
        reactivated = self.change_status(True)

        self.assertTrue(reactivated.is_active)

        self.assertEqual(
            deactivated.session_version,
            reactivated.session_version,
        )

    def test_reactivation_does_not_restore_old_sessions(self):

        first = self.authenticated_client()
        second = self.authenticated_client()

        # Do not access either session while the account
        # is inactive.
        self.change_status(False)
        self.change_status(True)

        self.assert_anonymous(first)
        self.assert_anonymous(second)

    def test_reactivated_user_can_authenticate_again(self):

        self.change_status(False)
        self.change_status(True)

        client = self.authenticated_client()

        self.assert_authenticated(client)

    def test_redundant_activation_preserves_version(self):

        previous_version = self.member.session_version

        updated = self.change_status(True)

        self.assertEqual(
            updated.session_version,
            previous_version,
        )

    # ======================================================
    # PASSWORD SECURITY
    # ======================================================

    def test_password_change_revokes_existing_sessions(self):

        first = self.authenticated_client()
        second = self.authenticated_client()

        self.member.set_password(self.NEW_PASSWORD)

        self.member.save(
            update_fields=[
                "password",
                "updated_at",
            ],
        )

        self.assert_anonymous(first)
        self.assert_anonymous(second)

    def test_previous_password_is_rejected(self):

        self.member.set_password(self.NEW_PASSWORD)
        self.member.save(update_fields=["password"])

        client = Client()

        self.assertFalse(
            client.login(
                username=self.member.username,
                password=self.PASSWORD,
            )
        )

    def test_new_password_allows_authentication(self):

        self.member.set_password(self.NEW_PASSWORD)
        self.member.save(update_fields=["password"])

        client = Client()

        self.assertTrue(
            client.login(
                username=self.member.username,
                password=self.NEW_PASSWORD,
            )
        )

        self.assert_authenticated(client)

    def test_stale_ordinary_save_preserves_password(self):

        stale = User.objects.get(pk=self.member.pk)
        current = User.objects.get(pk=self.member.pk)

        current.set_password(self.NEW_PASSWORD)
        current.save(update_fields=["password"])

        stale.job_title = "Updated job title"
        stale.save()

        current.refresh_from_db()

        self.assertTrue(
            current.check_password(self.NEW_PASSWORD)
        )

        self.assertFalse(
            current.check_password(self.PASSWORD)
        )

        self.assertEqual(
            current.job_title,
            "Updated job title",
        )

    def test_stale_password_transition_is_rejected(self):

        first = User.objects.get(pk=self.member.pk)
        second = User.objects.get(pk=self.member.pk)

        first.set_password(self.NEW_PASSWORD)
        first.save(update_fields=["password"])

        second.set_password("ObsoletePassword789!")

        with self.assertRaises(ValidationError):

            second.save(update_fields=["password"])

        first.refresh_from_db()

        self.assertTrue(
            first.check_password(self.NEW_PASSWORD)
        )

        self.assertFalse(
            first.check_password("ObsoletePassword789!")
        )

    def test_password_transition_after_revocation_is_rejected(self):

        stale = User.objects.get(pk=self.member.pk)

        self.change_status(False)
        self.change_status(True)

        stale.set_password(self.NEW_PASSWORD)

        with self.assertRaises(ValidationError):

            stale.save(update_fields=["password"])

        self.member.refresh_from_db()

        self.assertTrue(
            self.member.check_password(self.PASSWORD)
        )

    def test_unusable_password_revokes_session(self):

        client = self.authenticated_client()

        self.member.set_unusable_password()
        self.member.save(update_fields=["password"])

        self.member.refresh_from_db()

        self.assertFalse(
            self.member.has_usable_password()
        )

        self.assert_anonymous(client)

    # ======================================================
    # LEGACY SESSION INVALIDATION
    # ======================================================

    def test_legacy_session_hash_is_rejected(self):

        client = self.authenticated_client()

        legacy_hash = salted_hmac(
            "django.contrib.auth.models.AbstractBaseUser.get_session_auth_hash",
            self.member.password,
            algorithm="sha256",
        ).hexdigest()

        session = client.session

        session[HASH_SESSION_KEY] = legacy_hash
        session.save()

        self.assert_anonymous(client)