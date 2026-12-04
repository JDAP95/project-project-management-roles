from django.test import TestCase, override_settings
from django.core.exceptions import ValidationError, PermissionDenied
from django.contrib.auth.hashers import make_password
from django.db import IntegrityError, OperationalError, transaction
from django.http import Http404, HttpResponse
from django.urls import reverse
from django.utils import timezone
from django import forms
from datetime import date
from users.forms import BaseAccountCreationForm
from django.core.exceptions import NON_FIELD_ERRORS
from django.test import SimpleTestCase
from unittest.mock import PropertyMock, patch
from types import SimpleNamespace

from users.security import (
    MAX_SECURITY_INTEGER,
    validate_initial_session_version,
    validate_protected_update_fields,
    validate_active_status_transition,
    validate_current_actor_credentials,
)

from django.contrib.auth.models import AnonymousUser
from django.contrib.auth.hashers import identify_hasher

from users.models import User, validate_timezone, validate_productivity_score
from users.views import UserFormPersistenceMixin, MemberPersistenceMixin
from users.forms import RegisterForm,MemberCreationForm, MemberUpdateForm, MemberPasswordForm

from assignments.models import Assignment
from roles.models import Role
from tasks.models import Task
from projects.models import Project
from projects.services import create_project

from users.services import change_user_status, UserStatusConflictError
from django.contrib.admin import AdminSite
from django.contrib.auth.admin import UserAdmin
from django.contrib.auth.forms import UserChangeForm
from django.test import RequestFactory
from users.admin import AdminUserChangeForm, CustomUserAdmin
from core.admin_forms import JDProTeamAdminAuthenticationForm
from core.admin_site import JDProTeamAdminSite


@override_settings(
    PASSWORD_HASHERS=[
        "django.contrib.auth.hashers.MD5PasswordHasher",
    ]
)
class UserTests(TestCase):

    PASSWORD = "OriginalSecurePassword123!"
    NEW_PASSWORD = "UpdatedSecurePassword456!"

    # ======================================================
    # TEST DATA
    # ======================================================

    @classmethod
    def setUpTestData(cls):

        cls.admin = User.objects.create_superuser(
            username="users_admin",
            email="users_admin@example.com",
            password=cls.PASSWORD,
            account_type=User.AccountType.MANAGER,
        )

        cls.manager = User.objects.create_user(
            username="users_manager",
            email="users_manager@example.com",
            password=cls.PASSWORD,
            account_type=User.AccountType.MANAGER,
        )

        cls.external_manager = User.objects.create_user(
            username="external_manager",
            email="external_manager@example.com",
            password=cls.PASSWORD,
            account_type=User.AccountType.MANAGER,
        )

        cls.member = User.objects.create_user(
            username="users_member",
            email="users_member@example.com",
            password=cls.PASSWORD,
            account_type=User.AccountType.MEMBER,
            created_by=cls.manager,
        )

        cls.external_member = User.objects.create_user(
            username="external_member",
            email="external_member@example.com",
            password=cls.PASSWORD,
            account_type=User.AccountType.MEMBER,
            created_by=cls.external_manager,
        )

    # ======================================================
    # TEST HELPERS
    # ======================================================

    def make_user(self, **overrides):

        data = {
            "username": "new_test_user",
            "email": "new_test_user@example.com",
            "account_type": User.AccountType.MEMBER,
            "created_by": self.manager,
        }

        data.update(overrides)

        user = User(**data)

        user.set_password(self.PASSWORD)

        return user

    def registration_data(self, **overrides):

        data = {
            "username": "new_registered_user",
            "email": "new_registered_user@example.com",
            "job_title": "Developer",
            "password1": self.PASSWORD,
            "password2": self.PASSWORD,
        }

        data.update(overrides)

        return data

    def update_data(self, **overrides):

        data = {
            "username": self.member.username,
            "email": self.member.email,
            "job_title": "Backend Developer",
        }

        data.update(overrides)

        return data

    def assert_valid_form(self, form):

        self.assertTrue(
            form.is_valid(),
            form.errors.as_json(),
        )

    # ======================================================
    # USER MODEL — 8 TESTS
    # ======================================================

    def test_valid_manager_model(self):

        user = self.make_user(
            account_type=User.AccountType.MANAGER,
            created_by=None,
        )

        user.full_clean()

    def test_valid_member_model(self):

        user = self.make_user()

        user.full_clean()

    def test_manager_cannot_have_creator(self):

        user = self.make_user(
            account_type=User.AccountType.MANAGER,
            created_by=self.manager,
        )

        with self.assertRaises(ValidationError):

            user.full_clean()

    def test_member_requires_creator(self):

        user = self.make_user(
            created_by=None,
        )

        with self.assertRaises(ValidationError):

            user.full_clean()

    def test_member_cannot_create_another_member(self):

        user = self.make_user(
            created_by=self.member,
        )

        with self.assertRaises(ValidationError):

            user.full_clean()

    def test_user_cannot_be_own_creator(self):

        self.member.created_by = self.member

        with self.assertRaises(ValidationError):

            self.member.full_clean()

    def test_invalid_account_type_is_rejected(self):

        user = self.make_user(
            account_type="invalid",
        )

        with self.assertRaises(ValidationError):

            user.full_clean()

    def test_invalid_productivity_score_is_rejected(self):

        for value in (-1, float("inf"), float("nan")):

            with self.subTest(value=value):

                user = self.make_user(
                    productivity_score=value,
                )

                with self.assertRaises(ValidationError):

                    user.full_clean()

    # ======================================================
    # PROTECTED SECURITY FIELDS — 6 TESTS
    # ======================================================

    def test_new_user_requires_initial_session_version_zero(self):

        user = self.make_user(
            session_version=1,
        )

        with self.assertRaises(ValidationError):

            user.save(force_insert=True)

        self.assertFalse(
            User.objects.filter(
                username=user.username,
            ).exists()
        )

    def test_queryset_update_cannot_modify_security_fields(self):

        for field, value in (
            ("is_active", False),
            ("session_version", 100),
            ("password", "unsafe"),
        ):

            with self.subTest(field=field):

                with self.assertRaises(ValidationError):

                    User.objects.filter(
                        pk=self.member.pk,
                    ).update(**{field: value})

    def test_bulk_update_cannot_modify_security_fields(self):

        for field, value in (
            ("is_active", False),
            ("session_version", 100),
            ("password", "unsafe"),
        ):

            with self.subTest(field=field):

                member = User.objects.get(
                    pk=self.member.pk,
                )

                setattr(member, field, value)

                with self.assertRaises(ValidationError):

                    User.objects.bulk_update(
                        [member],
                        [field],
                    )

    def test_update_or_create_cannot_modify_security_fields(self):

        for field, value in (
            ("is_active", False),
            ("session_version", 100),
            ("password", "unsafe"),
        ):

            with self.subTest(field=field):

                with self.assertRaises(ValidationError):

                    User.objects.update_or_create(
                        pk=self.member.pk,
                        defaults={field: value},
                    )

    def test_explicit_save_cannot_modify_security_fields(self):

        for field, value in (
            ("is_active", False),
            ("session_version", 100),
            ("password", "unsafe"),
        ):

            with self.subTest(field=field):

                member = User.objects.get(
                    pk=self.member.pk,
                )

                setattr(member, field, value)

                with self.assertRaises(ValidationError):

                    member.save(
                        update_fields=[field],
                    )

    def test_ordinary_save_preserves_security_fields(self):

        original_password = self.member.password
        original_version = self.member.session_version

        self.member.is_active = False
        self.member.session_version = 100
        self.member.password = "unsafe"
        self.member.job_title = "Updated Developer"

        self.member.save()

        self.member.refresh_from_db()

        self.assertTrue(self.member.is_active)

        self.assertEqual(
            self.member.session_version,
            original_version,
        )

        self.assertEqual(
            self.member.password,
            original_password,
        )

        self.assertEqual(
            self.member.job_title,
            "Updated Developer",
        )

    # ======================================================
    # PUBLIC REGISTRATION — 6 TESTS
    # ======================================================

    def test_registration_creates_manager(self):

        form = RegisterForm(
            data=self.registration_data(),
        )

        self.assert_valid_form(form)

        user = form.save()

        self.assertEqual(
            user.account_type,
            User.AccountType.MANAGER,
        )

        self.assertIsNone(user.created_by)

        self.assertTrue(user.is_active)
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)

        self.assertTrue(
            user.check_password(self.PASSWORD)
        )

    def test_registration_ignores_privilege_injection(self):

        form = RegisterForm(
            data=self.registration_data(
                is_superuser=True,
                is_staff=True,
                is_active=False,
                account_type=User.AccountType.MEMBER,
                created_by=self.manager.pk,
                session_version=100,
            ),
        )

        self.assert_valid_form(form)

        user = form.save()

        self.assertFalse(user.is_superuser)
        self.assertFalse(user.is_staff)
        self.assertTrue(user.is_active)

        self.assertEqual(
            user.account_type,
            User.AccountType.MANAGER,
        )

        self.assertIsNone(user.created_by)

        self.assertEqual(user.session_version, 0)

    def test_registration_rejects_duplicate_username(self):

        form = RegisterForm(
            data=self.registration_data(
                username=self.manager.username,
            ),
        )

        self.assertFalse(form.is_valid())

        self.assertIn("username", form.errors)

    def test_registration_requires_email(self):

        form = RegisterForm(
            data=self.registration_data(
                email="",
            ),
        )

        self.assertFalse(form.is_valid())

        self.assertIn("email", form.errors)

    def test_registration_rejects_short_password(self):

        form = RegisterForm(
            data=self.registration_data(
                password1="Ab1!",
                password2="Ab1!",
            ),
        )

        self.assertFalse(form.is_valid())

        self.assertIn("password2", form.errors)

    def test_registration_rejects_password_mismatch(self):

        form = RegisterForm(
            data=self.registration_data(
                password2=self.NEW_PASSWORD,
            ),
        )

        self.assertFalse(form.is_valid())

        self.assertIn("password2", form.errors)

    # ======================================================
    # MEMBER CREATION — 5 TESTS
    # ======================================================

    def test_manager_creates_member(self):

        form = MemberCreationForm(
            manager=self.manager,
            data=self.registration_data(),
        )

        self.assert_valid_form(form)

        member = form.save()

        self.assertEqual(
            member.account_type,
            User.AccountType.MEMBER,
        )

        self.assertEqual(
            member.created_by_id,
            self.manager.pk,
        )

        self.assertTrue(member.is_active)
        self.assertFalse(member.is_staff)
        self.assertFalse(member.is_superuser)

    def test_superuser_creates_member(self):

        form = MemberCreationForm(
            manager=self.admin,
            data=self.registration_data(),
        )

        self.assert_valid_form(form)

        member = form.save()

        self.assertEqual(
            member.created_by_id,
            self.admin.pk,
        )

        self.assertEqual(
            member.account_type,
            User.AccountType.MEMBER,
        )

    def test_member_cannot_create_member(self):

        with self.assertRaises(PermissionDenied):

            MemberCreationForm(
                manager=self.member,
                data=self.registration_data(),
            )

    def test_anonymous_user_cannot_create_member(self):

        with self.assertRaises(PermissionDenied):

            MemberCreationForm(
                manager=AnonymousUser(),
                data=self.registration_data(),
            )

    def test_member_creation_revalidates_manager_status(self):

        form = MemberCreationForm(
            manager=self.manager,
            data=self.registration_data(),
        )

        self.assert_valid_form(form)

        change_user_status(
            actor=self.admin,
            user_id=self.manager.pk,
            is_active=False,
            administrative=True,
        )

        with self.assertRaises(PermissionDenied):

            form.save()

        self.assertFalse(
            User.objects.filter(
                username="new_registered_user",
            ).exists()
        )

    # ======================================================
    # MEMBER UPDATE — 4 TESTS
    # ======================================================

    def test_member_update_persists_allowed_fields(self):

        form = MemberUpdateForm(
            instance=self.member,
            data=self.update_data(
                email="updated@example.com",
                job_title="Senior Developer",
            ),
        )

        self.assert_valid_form(form)

        form.save()

        self.member.refresh_from_db()

        self.assertEqual(
            self.member.email,
            "updated@example.com",
        )

        self.assertEqual(
            self.member.job_title,
            "Senior Developer",
        )

    def test_member_update_ignores_privilege_injection(self):

        original_password = self.member.password

        form = MemberUpdateForm(
            instance=self.member,
            data=self.update_data(
                is_staff=True,
                is_superuser=True,
                is_active=False,
                account_type=User.AccountType.MANAGER,
                created_by=self.external_manager.pk,
                session_version=100,
                password="unsafe",
            ),
        )

        self.assert_valid_form(form)

        form.save()

        self.member.refresh_from_db()

        self.assertFalse(self.member.is_staff)
        self.assertFalse(self.member.is_superuser)
        self.assertTrue(self.member.is_active)

        self.assertEqual(
            self.member.account_type,
            User.AccountType.MEMBER,
        )

        self.assertEqual(
            self.member.created_by_id,
            self.manager.pk,
        )

        self.assertEqual(
            self.member.session_version,
            0,
        )

        self.assertEqual(
            self.member.password,
            original_password,
        )

    def test_member_update_rejects_manager_instance(self):

        with self.assertRaises(PermissionDenied):

            MemberUpdateForm(
                instance=self.manager,
                data=self.update_data(),
            )

    def test_member_update_rejects_unsaved_instance(self):

        with self.assertRaises(PermissionDenied):

            MemberUpdateForm(
                instance=self.make_user(),
                data=self.update_data(),
            )

    # ======================================================
    # PASSWORD MANAGEMENT — 3 TESTS
    # ======================================================

    def test_password_form_persists_hashed_password(self):

        form = MemberPasswordForm(
            user=self.member,
            data={
                "new_password1": self.NEW_PASSWORD,
                "new_password2": self.NEW_PASSWORD,
            },
        )

        self.assert_valid_form(form)

        form.save()

        self.member.refresh_from_db()

        self.assertNotEqual(
            self.member.password,
            self.NEW_PASSWORD,
        )

        self.assertTrue(
            self.member.check_password(
                self.NEW_PASSWORD,
            )
        )

        self.assertFalse(
            self.member.check_password(
                self.PASSWORD,
            )
        )

    def test_password_form_rejects_mismatch(self):

        form = MemberPasswordForm(
            user=self.member,
            data={
                "new_password1": self.NEW_PASSWORD,
                "new_password2": self.PASSWORD,
            },
        )

        self.assertFalse(form.is_valid())

        self.assertIn(
            "new_password2",
            form.errors,
        )

    @override_settings(
        PASSWORD_HASHERS=[
            "django.contrib.auth.hashers.PBKDF2PasswordHasher",
            "django.contrib.auth.hashers.MD5PasswordHasher",
        ]
    )
    def test_password_hash_is_automatically_upgraded(self):

        member = User.objects.get(
            pk=self.member.pk,
        )

        self.assertEqual(
            identify_hasher(member.password).algorithm,
            "md5",
        )

        self.assertTrue(
            member.check_password(self.PASSWORD)
        )

        member.refresh_from_db()

        self.assertEqual(
            identify_hasher(member.password).algorithm,
            "pbkdf2_sha256",
        )

        self.assertTrue(
            member.check_password(self.PASSWORD)
        )

    # ======================================================
    # STATUS AUTHORIZATION — 4 TESTS
    # ======================================================

    def test_manager_cannot_deactivate_external_member(self):

        with self.assertRaises(PermissionDenied):

            change_user_status(
                actor=self.manager,
                user_id=self.external_member.pk,
                is_active=False,
            )

        self.external_member.refresh_from_db()

        self.assertTrue(
            self.external_member.is_active
        )

    def test_member_cannot_deactivate_another_account(self):

        with self.assertRaises(PermissionDenied):

            change_user_status(
                actor=self.member,
                user_id=self.external_member.pk,
                is_active=False,
            )

        self.external_member.refresh_from_db()

        self.assertTrue(
            self.external_member.is_active
        )

    def test_manager_cannot_use_administrative_transition(self):

        with self.assertRaises(PermissionDenied):

            change_user_status(
                actor=self.manager,
                user_id=self.external_member.pk,
                is_active=False,
                administrative=True,
            )

        self.external_member.refresh_from_db()

        self.assertTrue(
            self.external_member.is_active
        )

    def test_superuser_can_deactivate_external_member(self):

        change_user_status(
            actor=self.admin,
            user_id=self.external_member.pk,
            is_active=False,
            administrative=True,
        )

        self.external_member.refresh_from_db()

        self.assertFalse(
            self.external_member.is_active
        )

        self.assertEqual(
            self.external_member.session_version,
            1,
        )


class SecurityValidationTests(SimpleTestCase):

    def assert_error_codes(self, operation, expected):
        with self.assertRaises(ValidationError) as caught:
            operation()
        self.assertEqual(
            {field: [error.code for error in errors]
             for field, errors in caught.exception.error_dict.items()},
            {field: [code] for field, code in expected.items()},
        )

    def test_initial_session_version(self):
        self.assertIsNone(validate_initial_session_version(0))
        for value in (1, -1, False, True, 0.0, '0', None):
            with self.subTest(value=value):
                self.assert_error_codes(
                    lambda: validate_initial_session_version(value),
                    {'session_version': 'invalid_initial_session_version'},
                )

    def test_protected_update_fields(self):
        for fields in ([], ['username'], ['email', 'job_title']):
            with self.subTest(fields=fields):
                self.assertIsNone(validate_protected_update_fields(fields))
        for fields in (['password'], ['is_active'], ['session_version'],
                       ['username', 'password', 'is_active', 'session_version']):
            with self.subTest(fields=fields):
                self.assert_error_codes(
                    lambda: validate_protected_update_fields(fields),
                    {field: 'protected_security_field' for field in fields
                     if field in ('password', 'is_active', 'session_version')},
                )

    def transition(self, **overrides):
        data = dict(user_id=1, expected_is_active=True,
                    expected_session_version=0, new_is_active=False)
        data.update(overrides)
        return validate_active_status_transition(**data)

    def test_transition_valid_boundaries(self):
        for old in (True, False):
            for new in (True, False):
                for version in (0, MAX_SECURITY_INTEGER - 1, MAX_SECURITY_INTEGER):
                    if old and not new and version == MAX_SECURITY_INTEGER:
                        continue
                    with self.subTest(old=old, new=new, version=version):
                        self.assertIsNone(self.transition(
                            user_id=MAX_SECURITY_INTEGER, expected_is_active=old,
                            new_is_active=new, expected_session_version=version))

    def test_transition_invalid_parameters(self):
        cases = {
            'user_id': ('invalid_user_id', (0, -1, MAX_SECURITY_INTEGER + 1, True, '1', None)),
            'expected_is_active': ('invalid_expected_active_status', (0, 1, 'true', None)),
            'new_is_active': ('invalid_new_active_status', (0, 1, 'false', None)),
            'expected_session_version': ('invalid_expected_session_version', (-1, MAX_SECURITY_INTEGER + 1, False, 0.0, '0', None)),
        }
        for field, (code, values) in cases.items():
            for value in values:
                with self.subTest(field=field, value=value):
                    self.assert_error_codes(lambda: self.transition(**{field: value}), {field: code})

    def test_transition_accumulates_errors(self):
        self.assert_error_codes(
            lambda: self.transition(user_id=0, expected_is_active=1,
                                    new_is_active=0, expected_session_version=-1),
            {'user_id': 'invalid_user_id', 'expected_is_active': 'invalid_expected_active_status',
             'new_is_active': 'invalid_new_active_status',
             'expected_session_version': 'invalid_expected_session_version'},
        )

    def test_transition_rejects_overflow(self):
        self.assert_error_codes(
            lambda: self.transition(expected_session_version=MAX_SECURITY_INTEGER),
            {'expected_session_version': 'session_version_overflow'},
        )


@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class SecurityTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user(
            username='security_manager', email='security_manager@example.com',
            password='SecurityTestPassword123!', account_type=User.AccountType.MANAGER,
        )
        cls.other = User.objects.create_user(
            username='security_other', email='security_other@example.com',
            password='SecurityTestPassword123!', account_type=User.AccountType.MANAGER,
        )

    def pair(self):
        return (User.objects.get(pk=self.user.pk), User.objects.get(pk=self.user.pk))

    def assert_denied(self, actor, current_actor, message):
        with self.assertRaisesMessage(PermissionDenied, message):
            validate_current_actor_credentials(actor=actor, current_actor=current_actor)

    def test_valid_credentials(self):
        actor, current = self.pair()
        self.assertIsNone(validate_current_actor_credentials(actor=actor, current_actor=current))

    def test_invalid_persistence(self):
        message = 'A valid persisted user account is required.'
        actor, current = self.pair()
        for a, c in ((None, current), (actor, None), (User(), current),
                     (actor, User()), (actor, self.other)):
            with self.subTest(actor=a, current=c):
                self.assert_denied(a, c, message)
        actor, current = self.pair()
        actor.pk = None
        self.assert_denied(actor, current, message)
        actor, current = self.pair()
        actor._state.db = 'different_database'
        self.assert_denied(actor, current, message)

    def test_deferred_credentials(self):
        for field in ('is_active', 'session_version', 'password'):
            with self.subTest(field=field):
                deferred = User.objects.defer(field).get(pk=self.user.pk)
                self.assertIn(field, deferred.get_deferred_fields())
                self.assert_denied(deferred, self.user, 'Incomplete authentication credentials.')
                self.assert_denied(self.user, deferred, 'Incomplete authentication credentials.')

    def test_inactive_credentials(self):
        actor, current = self.pair()
        actor.is_active = False
        self.assert_denied(actor, current, 'A valid active user account is required.')
        actor, current = self.pair()
        current.is_active = False
        self.assert_denied(actor, current, 'A valid active user account is required.')

    def test_unauthenticated_actor(self):
        actor, current = self.pair()
        with patch.object(User, 'is_authenticated', new_callable=PropertyMock, return_value=False):
            self.assert_denied(actor, current, 'A valid active user account is required.')

    def test_stale_session_version(self):
        actor, current = self.pair()
        current.session_version += 1
        self.assert_denied(actor, current, 'User credentials are no longer valid.')

    def test_changed_password(self):
        actor, current = self.pair()
        current.set_password('DifferentSecurityPassword456!')
        self.assertEqual(actor.session_version, current.session_version)
        self.assert_denied(actor, current, 'User credentials are no longer valid.')

# ==========================================================
# USER MANAGER TESTS
# ==========================================================

@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class UserManagerTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user(
            username="orm_manager", email="orm_manager@example.com",
            password="OriginalSecurePassword123!",
            account_type=User.AccountType.MANAGER,
        )

    def make_user(self, name, version=0):
        user = User(username=name, email=f"{name}@example.com",
                    account_type=User.AccountType.MANAGER,
                    session_version=version)
        user.set_password("OriginalSecurePassword123!")
        return user

    def transition(self, **overrides):
        data = dict(user_id=self.user.pk, expected_is_active=True,
                    expected_session_version=0, new_is_active=False)
        data.update(overrides)
        return User.objects.all()._transition_active_status(**data)

    def test_historical_model_without_session_version(self):
        from django.core.exceptions import FieldDoesNotExist
        queryset = User.objects.all()
        self.assertTrue(queryset._has_session_version_field())
        with patch.object(User._meta, "get_field", side_effect=FieldDoesNotExist):
            self.assertFalse(queryset._has_session_version_field())
            with self.assertRaises(ValidationError) as caught:
                self.transition()
        self.assertEqual(caught.exception.error_dict["session_version"][0].code,
                         "session_version_not_supported")
        self.user.refresh_from_db()
        self.assertTrue(self.user.is_active)
        self.assertEqual(self.user.session_version, 0)

    def test_status_transition_and_reactivation(self):
        previous = self.user.updated_at
        self.assertEqual(self.transition(), 1)
        self.user.refresh_from_db()
        self.assertFalse(self.user.is_active)
        self.assertEqual(self.user.session_version, 1)
        self.assertGreaterEqual(self.user.updated_at, previous)
        self.assertEqual(self.transition(expected_is_active=False,
                         expected_session_version=1, new_is_active=True), 1)
        self.user.refresh_from_db()
        self.assertTrue(self.user.is_active)
        self.assertEqual(self.user.session_version, 1)

    def test_status_transition_noop_and_conflicts(self):
        previous = self.user.updated_at
        for overrides in (dict(new_is_active=True),
                          dict(expected_session_version=1),
                          dict(expected_is_active=False, new_is_active=True),
                          dict(user_id=MAX_SECURITY_INTEGER)):
            with self.subTest(overrides=overrides):
                self.assertEqual(self.transition(**overrides), 0)
        self.user.refresh_from_db()
        self.assertTrue(self.user.is_active)
        self.assertEqual(self.user.session_version, 0)
        self.assertEqual(self.user.updated_at, previous)

    def test_password_transition_compare_and_swap(self):
        original = self.user.password
        replacement_user = self.make_user("replacement")
        replacement_user.set_password("DifferentSecurePassword456!")
        replacement = replacement_user.password
        queryset = User.objects.all()
        for overrides in (dict(expected_password="wrong"),
                          dict(expected_session_version=1),
                          dict(user_id=MAX_SECURITY_INTEGER)):
            data = dict(user_id=self.user.pk, expected_password=original,
                        expected_session_version=0, new_password=replacement)
            data.update(overrides)
            with self.subTest(overrides=overrides):
                self.assertEqual(queryset._transition_password(**data), 0)
        self.user.refresh_from_db()
        self.assertEqual(self.user.password, original)
        self.assertEqual(queryset._transition_password(
            user_id=self.user.pk, expected_password=original,
            expected_session_version=0, new_password=replacement), 1)
        self.user.refresh_from_db()
        self.assertEqual(self.user.password, replacement)
        self.assertEqual(self.user.session_version, 0)

    def test_ordinary_queryset_update(self):
        self.assertEqual(User.objects.filter(pk=self.user.pk).update(job_title="Developer"), 1)
        self.user.refresh_from_db()
        self.assertEqual(self.user.job_title, "Developer")

    def test_update_or_create_allowed_and_no_defaults(self):
        user, created = User.objects.update_or_create(pk=self.user.pk,
                                                      defaults={"job_title": "Developer"})
        self.assertFalse(created)
        self.assertEqual(user.job_title, "Developer")
        user, created = User.objects.update_or_create(pk=self.user.pk)
        self.assertFalse(created)
        self.assertEqual(user.job_title, "Developer")
        self.user.refresh_from_db()
        self.assertEqual(self.user.job_title, "Developer")

    def test_bulk_update_allowed_generator(self):
        self.user.job_title = "Bulk Developer"
        self.assertEqual(User.objects.bulk_update([self.user], (f for f in ["job_title"])), 1)
        self.user.refresh_from_db()
        self.assertEqual(self.user.job_title, "Bulk Developer")

    def test_bulk_create_valid_generator(self):
        users = [self.make_user("bulk_one"), self.make_user("bulk_two")]
        User.objects.bulk_create(user for user in users)
        self.assertCountEqual(User.objects.filter(username__in=["bulk_one", "bulk_two"])
                              .values_list("session_version", flat=True), [0, 0])

    def test_bulk_create_rejects_invalid_version_without_partial_insert(self):
        for version in (1, -1, False):
            with self.subTest(version=version):
                with self.assertRaises(ValidationError) as caught:
                    User.objects.bulk_create([self.make_user("bulk_valid"),
                                              self.make_user("bulk_invalid", version)])
                self.assertEqual(caught.exception.error_dict["session_version"][0].code,
                                 "invalid_initial_session_version")
                self.assertFalse(User.objects.filter(username__in=["bulk_valid", "bulk_invalid"]).exists())

    def test_bulk_create_rejects_protected_conflict_fields(self):
        for field in ("password", "is_active", "session_version"):
            with self.subTest(field=field):
                with self.assertRaises(ValidationError) as caught:
                    User.objects.bulk_create([self.make_user(self.user.username)],
                        update_conflicts=True, update_fields=[field], unique_fields=["username"])
                self.assertEqual(caught.exception.error_dict[field][0].code, "protected_security_field")

    def test_bulk_create_updates_allowed_conflict_fields(self):
        candidate = self.make_user(self.user.username)
        candidate.job_title = "Conflict Developer"
        original_password = self.user.password
        User.objects.bulk_create([candidate], update_conflicts=True,
                                 update_fields=["job_title"], unique_fields=["username"])
        self.user.refresh_from_db()
        self.assertEqual(self.user.job_title, "Conflict Developer")
        self.assertEqual(self.user.password, original_password)
        self.assertEqual(self.user.session_version, 0)

    def test_bulk_create_historical_compatibility_branch(self):
        from users.managers import UserQuerySet
        # Simulate the compatibility decision, not a real historical schema.
        with patch.object(UserQuerySet, "_has_session_version_field", return_value=False):
            User.objects.bulk_create([self.make_user("bulk_legacy")])
        self.assertTrue(User.objects.filter(username="bulk_legacy", session_version=0).exists())

# ==========================================================
# USER STATUS SERVICE TESTS
# ==========================================================

from django.db import DEFAULT_DB_ALIAS, transaction
from django.db.transaction import TransactionManagementError
from django.test import TransactionTestCase
from users.managers import UserQuerySet
from users import services as user_services


@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class UserServiceTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.manager = User.objects.create_user(
            username='service_manager', email='service_manager@example.com',
            password='ServicePassword123!', account_type=User.AccountType.MANAGER,
        )
        cls.member = User.objects.create_user(
            username='service_member', email='service_member@example.com',
            password='ServicePassword123!', account_type=User.AccountType.MEMBER,
            created_by=cls.manager,
        )
        cls.admin = User.objects.create_superuser(
            username='service_admin', email='service_admin@example.com',
            password='ServicePassword123!', account_type=User.AccountType.MANAGER,
        )

    def change(self, **overrides):
        data = dict(actor=self.manager, user_id=self.member.pk, is_active=False)
        data.update(overrides)
        return change_user_status(**data)

    def assert_unchanged(self):
        current = User.objects.get(pk=self.member.pk)
        for field in ('is_active', 'session_version', 'updated_at', 'password'):
            self.assertEqual(getattr(current, field), getattr(self.member, field))

    def test_invalid_actor_type(self):
        for actor in (None, AnonymousUser(), object()):
            with self.subTest(actor=actor):
                with self.assertRaisesMessage(PermissionDenied, 'A valid user account is required.'):
                    self.change(actor=actor)
        self.assert_unchanged()

    def test_unpersisted_or_invalid_actor_identifier(self):
        with self.assertRaisesMessage(PermissionDenied, 'A persisted user account is required.'):
            self.change(actor=User())
        for pk in (None, True, '1', 0, -1, MAX_SECURITY_INTEGER + 1):
            actor = User.objects.get(pk=self.manager.pk)
            actor.pk = pk
            with self.subTest(pk=pk):
                with self.assertRaisesMessage(PermissionDenied, 'A persisted user account is required.'):
                    self.change(actor=actor)
        self.assert_unchanged()

    def test_invalid_transition_parameters(self):
        cases = {
            'user_id': ('invalid_user_id', (None, True, '1', 0, -1, MAX_SECURITY_INTEGER + 1)),
            'is_active': ('invalid_active_status', (None, 0, 1, 'false')),
            'administrative': ('invalid_administrative_context', (None, 0, 1, 'true')),
        }
        for field, (code, values) in cases.items():
            for value in values:
                with self.subTest(field=field, value=value):
                    with self.assertRaises(ValidationError) as caught:
                        self.change(**{field: value})
                    self.assertEqual(set(caught.exception.error_dict), {field})
                    self.assertEqual(caught.exception.error_dict[field][0].code, code)
        self.assert_unchanged()

    def test_accumulated_input_errors(self):
        with self.assertRaises(ValidationError) as caught:
            self.change(user_id=0, is_active=1, administrative='true')
        self.assertEqual({k: v[0].code for k, v in caught.exception.error_dict.items()}, {
            'user_id': 'invalid_user_id', 'is_active': 'invalid_active_status',
            'administrative': 'invalid_administrative_context',
        })
        self.assert_unchanged()

    def test_unsupported_database_context(self):
        with patch('users.services.router.db_for_write', return_value='unsupported'):
            with self.assertRaisesMessage(PermissionDenied, 'Unsupported user database context.'):
                self.change()
        actor = User.objects.get(pk=self.manager.pk)
        actor._state.db = 'unsupported'
        with patch('users.services.router.db_for_write', return_value=DEFAULT_DB_ALIAS):
            with self.assertRaisesMessage(PermissionDenied, 'Unsupported user database context.'):
                self.change(actor=actor)
        self.assert_unchanged()

    def test_missing_persisted_actor(self):
        actor = User.objects.get(pk=self.manager.pk)
        actor.pk = MAX_SECURITY_INTEGER
        self.assertFalse(User.objects.filter(pk=actor.pk).exists())
        with self.assertRaisesMessage(PermissionDenied, 'A valid user account is required.'):
            self.change(actor=actor)
        self.assert_unchanged()

    def test_missing_target(self):
        self.assertFalse(User.objects.filter(pk=MAX_SECURITY_INTEGER).exists())
        with self.assertRaisesMessage(User.DoesNotExist, 'The requested user does not exist.'):
            self.change(user_id=MAX_SECURITY_INTEGER)
        self.assert_unchanged()

    def test_self_deactivation_is_forbidden(self):
        for actor, administrative in ((self.manager, False), (self.admin, True)):
            with self.subTest(actor=actor):
                with self.assertRaises(ValidationError) as caught:
                    self.change(actor=actor, user_id=actor.pk, administrative=administrative)
                self.assertEqual(caught.exception.error_dict['is_active'][0].code,
                                 'self_deactivation_not_allowed')
                current = User.objects.get(pk=actor.pk)
                self.assertTrue(current.is_active)
                self.assertEqual(current.session_version, actor.session_version)
                self.assertEqual(current.updated_at, actor.updated_at)

    def test_missing_persisted_result(self):
        with self.assertRaisesMessage(user_services.UserStatusConflictError,
                                      'The updated user could not be retrieved.') as caught:
            user_services._get_status_transition_result(
                user_id=MAX_SECURITY_INTEGER, expected_is_active=False,
                expected_session_version=1, using=DEFAULT_DB_ALIAS)
        self.assertIsInstance(caught.exception.__cause__, User.DoesNotExist)

    def test_mismatched_persisted_result(self):
        for active, version in ((False, 0), (True, 1)):
            with self.subTest(active=active, version=version):
                with self.assertRaisesMessage(user_services.UserStatusConflictError,
                                              'The persisted user status does not match'):
                    user_services._get_status_transition_result(
                        user_id=self.member.pk, expected_is_active=active,
                        expected_session_version=version, using=DEFAULT_DB_ALIAS)
        self.assert_unchanged()

    def test_conditional_update_conflict(self):
        for rows in (0, 2):
            with self.subTest(rows=rows):
                with patch.object(UserQuerySet, '_transition_active_status', return_value=rows):
                    with self.assertRaisesMessage(user_services.UserStatusConflictError,
                                                  'The user status changed concurrently'):
                        self.change()
                self.assert_unchanged()

    def test_real_update_rolls_back_on_inconsistent_result(self):
        original = UserQuerySet._transition_active_status

        def inconsistent_update(queryset, **kwargs):
            self.assertEqual(original(queryset, **kwargs), 1)
            current = User.objects.get(pk=self.member.pk)
            self.assertFalse(current.is_active)
            # Restore active status through the controlled ORM transition,
            # leaving a result inconsistent with the service's expectation.
            self.assertEqual(original(queryset, user_id=current.pk,
                expected_is_active=False, expected_session_version=current.session_version,
                new_is_active=True), 1)
            return 1

        with patch.object(UserQuerySet, '_transition_active_status', new=inconsistent_update):
            with self.assertRaisesMessage(user_services.UserStatusConflictError,
                                          'The persisted user status does not match'):
                self.change()
        self.assert_unchanged()

    def test_status_lifecycle_and_redundant_operations(self):
        initial = self.change(is_active=True)
        self.assertEqual(initial.updated_at, self.member.updated_at)
        self.assertEqual(initial.session_version, self.member.session_version)
        inactive = self.change()
        self.assertFalse(inactive.is_active)
        self.assertEqual(inactive.session_version, initial.session_version + 1)
        repeated = self.change()
        self.assertEqual(repeated.updated_at, inactive.updated_at)
        self.assertEqual(repeated.session_version, inactive.session_version)
        active = self.change(is_active=True)
        self.assertTrue(active.is_active)
        self.assertEqual(active.session_version, inactive.session_version)
        repeated = self.change(is_active=True)
        self.assertEqual(repeated.updated_at, active.updated_at)
        self.assertEqual(repeated.session_version, active.session_version)
        self.assertEqual(repeated.password, initial.password)


class UserServiceTransactionTests(TransactionTestCase):

    def test_locked_retrieval_requires_atomic_transaction(self):
        self.assertFalse(transaction.get_connection(DEFAULT_DB_ALIAS).in_atomic_block)
        with self.assertRaisesMessage(TransactionManagementError,
                                      'User status retrieval requires an active atomic transaction.'):
            user_services._get_locked_status_users(
                actor_id=1, user_id=2, using=DEFAULT_DB_ALIAS)

from django.test import SimpleTestCase
from unittest.mock import PropertyMock, patch

from users.security import (
    MAX_SECURITY_INTEGER,
    validate_initial_session_version,
    validate_protected_update_fields,
    validate_active_status_transition,
    validate_current_actor_credentials,
)

from django.contrib.auth.models import AnonymousUser
from django.contrib.auth.hashers import identify_hasher
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase, override_settings

from users.models import User

from users.forms import (
    RegisterForm,
    MemberCreationForm,
    MemberUpdateForm,
    MemberPasswordForm,
)

from users.services import change_user_status


@override_settings(
    PASSWORD_HASHERS=[
        "django.contrib.auth.hashers.MD5PasswordHasher",
    ]
)
class UserTests(TestCase):

    PASSWORD = "OriginalSecurePassword123!"
    NEW_PASSWORD = "UpdatedSecurePassword456!"

    # ======================================================
    # TEST DATA
    # ======================================================

    @classmethod
    def setUpTestData(cls):

        cls.admin = User.objects.create_superuser(
            username="users_admin",
            email="users_admin@example.com",
            password=cls.PASSWORD,
            account_type=User.AccountType.MANAGER,
        )

        cls.manager = User.objects.create_user(
            username="users_manager",
            email="users_manager@example.com",
            password=cls.PASSWORD,
            account_type=User.AccountType.MANAGER,
        )

        cls.external_manager = User.objects.create_user(
            username="external_manager",
            email="external_manager@example.com",
            password=cls.PASSWORD,
            account_type=User.AccountType.MANAGER,
        )

        cls.member = User.objects.create_user(
            username="users_member",
            email="users_member@example.com",
            password=cls.PASSWORD,
            account_type=User.AccountType.MEMBER,
            created_by=cls.manager,
        )

        cls.external_member = User.objects.create_user(
            username="external_member",
            email="external_member@example.com",
            password=cls.PASSWORD,
            account_type=User.AccountType.MEMBER,
            created_by=cls.external_manager,
        )

    # ======================================================
    # TEST HELPERS
    # ======================================================

    def make_user(self, **overrides):

        data = {
            "username": "new_test_user",
            "email": "new_test_user@example.com",
            "account_type": User.AccountType.MEMBER,
            "created_by": self.manager,
        }

        data.update(overrides)

        user = User(**data)

        user.set_password(self.PASSWORD)

        return user

    def registration_data(self, **overrides):

        data = {
            "username": "new_registered_user",
            "email": "new_registered_user@example.com",
            "job_title": "Developer",
            "password1": self.PASSWORD,
            "password2": self.PASSWORD,
        }

        data.update(overrides)

        return data

    def update_data(self, **overrides):

        data = {
            "username": self.member.username,
            "email": self.member.email,
            "job_title": "Backend Developer",
        }

        data.update(overrides)

        return data

    def assert_valid_form(self, form):

        self.assertTrue(
            form.is_valid(),
            form.errors.as_json(),
        )

    # ======================================================
    # USER MODEL — 8 TESTS
    # ======================================================

    def test_valid_manager_model(self):

        user = self.make_user(
            account_type=User.AccountType.MANAGER,
            created_by=None,
        )

        user.full_clean()

    def test_valid_member_model(self):

        user = self.make_user()

        user.full_clean()

    def test_manager_cannot_have_creator(self):

        user = self.make_user(
            account_type=User.AccountType.MANAGER,
            created_by=self.manager,
        )

        with self.assertRaises(ValidationError):

            user.full_clean()

    def test_member_requires_creator(self):

        user = self.make_user(
            created_by=None,
        )

        with self.assertRaises(ValidationError):

            user.full_clean()

    def test_member_cannot_create_another_member(self):

        user = self.make_user(
            created_by=self.member,
        )

        with self.assertRaises(ValidationError):

            user.full_clean()

    def test_user_cannot_be_own_creator(self):

        self.member.created_by = self.member

        with self.assertRaises(ValidationError):

            self.member.full_clean()

    def test_invalid_account_type_is_rejected(self):

        user = self.make_user(
            account_type="invalid",
        )

        with self.assertRaises(ValidationError):

            user.full_clean()

    def test_invalid_productivity_score_is_rejected(self):

        for value in (-1, float("inf"), float("nan")):

            with self.subTest(value=value):

                user = self.make_user(
                    productivity_score=value,
                )

                with self.assertRaises(ValidationError):

                    user.full_clean()

    # ======================================================
    # PROTECTED SECURITY FIELDS — 6 TESTS
    # ======================================================

    def test_new_user_requires_initial_session_version_zero(self):

        user = self.make_user(
            session_version=1,
        )

        with self.assertRaises(ValidationError):

            user.save(force_insert=True)

        self.assertFalse(
            User.objects.filter(
                username=user.username,
            ).exists()
        )

    def test_queryset_update_cannot_modify_security_fields(self):

        for field, value in (
            ("is_active", False),
            ("session_version", 100),
            ("password", "unsafe"),
        ):

            with self.subTest(field=field):

                with self.assertRaises(ValidationError):

                    User.objects.filter(
                        pk=self.member.pk,
                    ).update(**{field: value})

    def test_bulk_update_cannot_modify_security_fields(self):

        for field, value in (
            ("is_active", False),
            ("session_version", 100),
            ("password", "unsafe"),
        ):

            with self.subTest(field=field):

                member = User.objects.get(
                    pk=self.member.pk,
                )

                setattr(member, field, value)

                with self.assertRaises(ValidationError):

                    User.objects.bulk_update(
                        [member],
                        [field],
                    )

    def test_update_or_create_cannot_modify_security_fields(self):

        for field, value in (
            ("is_active", False),
            ("session_version", 100),
            ("password", "unsafe"),
        ):

            with self.subTest(field=field):

                with self.assertRaises(ValidationError):

                    User.objects.update_or_create(
                        pk=self.member.pk,
                        defaults={field: value},
                    )

    def test_explicit_save_cannot_modify_security_fields(self):

        for field, value in (
            ("is_active", False),
            ("session_version", 100),
            ("password", "unsafe"),
        ):

            with self.subTest(field=field):

                member = User.objects.get(
                    pk=self.member.pk,
                )

                setattr(member, field, value)

                with self.assertRaises(ValidationError):

                    member.save(
                        update_fields=[field],
                    )

    def test_ordinary_save_preserves_security_fields(self):

        original_password = self.member.password
        original_version = self.member.session_version

        self.member.is_active = False
        self.member.session_version = 100
        self.member.password = "unsafe"
        self.member.job_title = "Updated Developer"

        self.member.save()

        self.member.refresh_from_db()

        self.assertTrue(self.member.is_active)

        self.assertEqual(
            self.member.session_version,
            original_version,
        )

        self.assertEqual(
            self.member.password,
            original_password,
        )

        self.assertEqual(
            self.member.job_title,
            "Updated Developer",
        )

    # ======================================================
    # PUBLIC REGISTRATION — 6 TESTS
    # ======================================================

    def test_registration_creates_manager(self):

        form = RegisterForm(
            data=self.registration_data(),
        )

        self.assert_valid_form(form)

        user = form.save()

        self.assertEqual(
            user.account_type,
            User.AccountType.MANAGER,
        )

        self.assertIsNone(user.created_by)

        self.assertTrue(user.is_active)
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)

        self.assertTrue(
            user.check_password(self.PASSWORD)
        )

    def test_registration_ignores_privilege_injection(self):

        form = RegisterForm(
            data=self.registration_data(
                is_superuser=True,
                is_staff=True,
                is_active=False,
                account_type=User.AccountType.MEMBER,
                created_by=self.manager.pk,
                session_version=100,
            ),
        )

        self.assert_valid_form(form)

        user = form.save()

        self.assertFalse(user.is_superuser)
        self.assertFalse(user.is_staff)
        self.assertTrue(user.is_active)

        self.assertEqual(
            user.account_type,
            User.AccountType.MANAGER,
        )

        self.assertIsNone(user.created_by)

        self.assertEqual(user.session_version, 0)

    def test_registration_rejects_duplicate_username(self):

        form = RegisterForm(
            data=self.registration_data(
                username=self.manager.username,
            ),
        )

        self.assertFalse(form.is_valid())

        self.assertIn("username", form.errors)

    def test_registration_requires_email(self):

        form = RegisterForm(
            data=self.registration_data(
                email="",
            ),
        )

        self.assertFalse(form.is_valid())

        self.assertIn("email", form.errors)

    def test_registration_rejects_short_password(self):

        form = RegisterForm(
            data=self.registration_data(
                password1="Ab1!",
                password2="Ab1!",
            ),
        )

        self.assertFalse(form.is_valid())

        self.assertIn("password2", form.errors)

    def test_registration_rejects_password_mismatch(self):

        form = RegisterForm(
            data=self.registration_data(
                password2=self.NEW_PASSWORD,
            ),
        )

        self.assertFalse(form.is_valid())

        self.assertIn("password2", form.errors)

    # ======================================================
    # MEMBER CREATION — 5 TESTS
    # ======================================================

    def test_manager_creates_member(self):

        form = MemberCreationForm(
            manager=self.manager,
            data=self.registration_data(),
        )

        self.assert_valid_form(form)

        member = form.save()

        self.assertEqual(
            member.account_type,
            User.AccountType.MEMBER,
        )

        self.assertEqual(
            member.created_by_id,
            self.manager.pk,
        )

        self.assertTrue(member.is_active)
        self.assertFalse(member.is_staff)
        self.assertFalse(member.is_superuser)

    def test_superuser_creates_member(self):

        form = MemberCreationForm(
            manager=self.admin,
            data=self.registration_data(),
        )

        self.assert_valid_form(form)

        member = form.save()

        self.assertEqual(
            member.created_by_id,
            self.admin.pk,
        )

        self.assertEqual(
            member.account_type,
            User.AccountType.MEMBER,
        )

    def test_member_cannot_create_member(self):

        with self.assertRaises(PermissionDenied):

            MemberCreationForm(
                manager=self.member,
                data=self.registration_data(),
            )

    def test_anonymous_user_cannot_create_member(self):

        with self.assertRaises(PermissionDenied):

            MemberCreationForm(
                manager=AnonymousUser(),
                data=self.registration_data(),
            )

    def test_member_creation_revalidates_manager_status(self):

        form = MemberCreationForm(
            manager=self.manager,
            data=self.registration_data(),
        )

        self.assert_valid_form(form)

        change_user_status(
            actor=self.admin,
            user_id=self.manager.pk,
            is_active=False,
            administrative=True,
        )

        with self.assertRaises(PermissionDenied):

            form.save()

        self.assertFalse(
            User.objects.filter(
                username="new_registered_user",
            ).exists()
        )

    # ======================================================
    # MEMBER UPDATE — 4 TESTS
    # ======================================================

    def test_member_update_persists_allowed_fields(self):

        form = MemberUpdateForm(
            instance=self.member,
            data=self.update_data(
                email="updated@example.com",
                job_title="Senior Developer",
            ),
        )

        self.assert_valid_form(form)

        form.save()

        self.member.refresh_from_db()

        self.assertEqual(
            self.member.email,
            "updated@example.com",
        )

        self.assertEqual(
            self.member.job_title,
            "Senior Developer",
        )

    def test_member_update_ignores_privilege_injection(self):

        original_password = self.member.password

        form = MemberUpdateForm(
            instance=self.member,
            data=self.update_data(
                is_staff=True,
                is_superuser=True,
                is_active=False,
                account_type=User.AccountType.MANAGER,
                created_by=self.external_manager.pk,
                session_version=100,
                password="unsafe",
            ),
        )

        self.assert_valid_form(form)

        form.save()

        self.member.refresh_from_db()

        self.assertFalse(self.member.is_staff)
        self.assertFalse(self.member.is_superuser)
        self.assertTrue(self.member.is_active)

        self.assertEqual(
            self.member.account_type,
            User.AccountType.MEMBER,
        )

        self.assertEqual(
            self.member.created_by_id,
            self.manager.pk,
        )

        self.assertEqual(
            self.member.session_version,
            0,
        )

        self.assertEqual(
            self.member.password,
            original_password,
        )

    def test_member_update_rejects_manager_instance(self):

        with self.assertRaises(PermissionDenied):

            MemberUpdateForm(
                instance=self.manager,
                data=self.update_data(),
            )

    def test_member_update_rejects_unsaved_instance(self):

        with self.assertRaises(PermissionDenied):

            MemberUpdateForm(
                instance=self.make_user(),
                data=self.update_data(),
            )

    # ======================================================
    # PASSWORD MANAGEMENT — 3 TESTS
    # ======================================================

    def test_password_form_persists_hashed_password(self):

        form = MemberPasswordForm(
            user=self.member,
            data={
                "new_password1": self.NEW_PASSWORD,
                "new_password2": self.NEW_PASSWORD,
            },
        )

        self.assert_valid_form(form)

        form.save()

        self.member.refresh_from_db()

        self.assertNotEqual(
            self.member.password,
            self.NEW_PASSWORD,
        )

        self.assertTrue(
            self.member.check_password(
                self.NEW_PASSWORD,
            )
        )

        self.assertFalse(
            self.member.check_password(
                self.PASSWORD,
            )
        )

    def test_password_form_rejects_mismatch(self):

        form = MemberPasswordForm(
            user=self.member,
            data={
                "new_password1": self.NEW_PASSWORD,
                "new_password2": self.PASSWORD,
            },
        )

        self.assertFalse(form.is_valid())

        self.assertIn(
            "new_password2",
            form.errors,
        )

    @override_settings(
        PASSWORD_HASHERS=[
            "django.contrib.auth.hashers.PBKDF2PasswordHasher",
            "django.contrib.auth.hashers.MD5PasswordHasher",
        ]
    )
    def test_password_hash_is_automatically_upgraded(self):

        member = User.objects.get(
            pk=self.member.pk,
        )

        self.assertEqual(
            identify_hasher(member.password).algorithm,
            "md5",
        )

        self.assertTrue(
            member.check_password(self.PASSWORD)
        )

        member.refresh_from_db()

        self.assertEqual(
            identify_hasher(member.password).algorithm,
            "pbkdf2_sha256",
        )

        self.assertTrue(
            member.check_password(self.PASSWORD)
        )

    # ======================================================
    # STATUS AUTHORIZATION — 4 TESTS
    # ======================================================

    def test_manager_cannot_deactivate_external_member(self):

        with self.assertRaises(PermissionDenied):

            change_user_status(
                actor=self.manager,
                user_id=self.external_member.pk,
                is_active=False,
            )

        self.external_member.refresh_from_db()

        self.assertTrue(
            self.external_member.is_active
        )

    def test_member_cannot_deactivate_another_account(self):

        with self.assertRaises(PermissionDenied):

            change_user_status(
                actor=self.member,
                user_id=self.external_member.pk,
                is_active=False,
            )

        self.external_member.refresh_from_db()

        self.assertTrue(
            self.external_member.is_active
        )

    def test_manager_cannot_use_administrative_transition(self):

        with self.assertRaises(PermissionDenied):

            change_user_status(
                actor=self.manager,
                user_id=self.external_member.pk,
                is_active=False,
                administrative=True,
            )

        self.external_member.refresh_from_db()

        self.assertTrue(
            self.external_member.is_active
        )

    def test_superuser_can_deactivate_external_member(self):

        change_user_status(
            actor=self.admin,
            user_id=self.external_member.pk,
            is_active=False,
            administrative=True,
        )

        self.external_member.refresh_from_db()

        self.assertFalse(
            self.external_member.is_active
        )

        self.assertEqual(
            self.external_member.session_version,
            1,
        )


class SecurityValidationTests(SimpleTestCase):

    def assert_error_codes(self, operation, expected):
        with self.assertRaises(ValidationError) as caught:
            operation()
        self.assertEqual(
            {field: [error.code for error in errors]
             for field, errors in caught.exception.error_dict.items()},
            {field: [code] for field, code in expected.items()},
        )

    def test_initial_session_version(self):
        self.assertIsNone(validate_initial_session_version(0))
        for value in (1, -1, False, True, 0.0, '0', None):
            with self.subTest(value=value):
                self.assert_error_codes(
                    lambda: validate_initial_session_version(value),
                    {'session_version': 'invalid_initial_session_version'},
                )

    def test_protected_update_fields(self):
        for fields in ([], ['username'], ['email', 'job_title']):
            with self.subTest(fields=fields):
                self.assertIsNone(validate_protected_update_fields(fields))
        for fields in (['password'], ['is_active'], ['session_version'],
                       ['username', 'password', 'is_active', 'session_version']):
            with self.subTest(fields=fields):
                self.assert_error_codes(
                    lambda: validate_protected_update_fields(fields),
                    {field: 'protected_security_field' for field in fields
                     if field in ('password', 'is_active', 'session_version')},
                )

    def transition(self, **overrides):
        data = dict(user_id=1, expected_is_active=True,
                    expected_session_version=0, new_is_active=False)
        data.update(overrides)
        return validate_active_status_transition(**data)

    def test_transition_valid_boundaries(self):
        for old in (True, False):
            for new in (True, False):
                for version in (0, MAX_SECURITY_INTEGER - 1, MAX_SECURITY_INTEGER):
                    if old and not new and version == MAX_SECURITY_INTEGER:
                        continue
                    with self.subTest(old=old, new=new, version=version):
                        self.assertIsNone(self.transition(
                            user_id=MAX_SECURITY_INTEGER, expected_is_active=old,
                            new_is_active=new, expected_session_version=version))

    def test_transition_invalid_parameters(self):
        cases = {
            'user_id': ('invalid_user_id', (0, -1, MAX_SECURITY_INTEGER + 1, True, '1', None)),
            'expected_is_active': ('invalid_expected_active_status', (0, 1, 'true', None)),
            'new_is_active': ('invalid_new_active_status', (0, 1, 'false', None)),
            'expected_session_version': ('invalid_expected_session_version', (-1, MAX_SECURITY_INTEGER + 1, False, 0.0, '0', None)),
        }
        for field, (code, values) in cases.items():
            for value in values:
                with self.subTest(field=field, value=value):
                    self.assert_error_codes(lambda: self.transition(**{field: value}), {field: code})

    def test_transition_accumulates_errors(self):
        self.assert_error_codes(
            lambda: self.transition(user_id=0, expected_is_active=1,
                                    new_is_active=0, expected_session_version=-1),
            {'user_id': 'invalid_user_id', 'expected_is_active': 'invalid_expected_active_status',
             'new_is_active': 'invalid_new_active_status',
             'expected_session_version': 'invalid_expected_session_version'},
        )

    def test_transition_rejects_overflow(self):
        self.assert_error_codes(
            lambda: self.transition(expected_session_version=MAX_SECURITY_INTEGER),
            {'expected_session_version': 'session_version_overflow'},
        )


@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class SecurityTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user(
            username='security_manager', email='security_manager@example.com',
            password='SecurityTestPassword123!', account_type=User.AccountType.MANAGER,
        )
        cls.other = User.objects.create_user(
            username='security_other', email='security_other@example.com',
            password='SecurityTestPassword123!', account_type=User.AccountType.MANAGER,
        )

    def pair(self):
        return (User.objects.get(pk=self.user.pk), User.objects.get(pk=self.user.pk))

    def assert_denied(self, actor, current_actor, message):
        with self.assertRaisesMessage(PermissionDenied, message):
            validate_current_actor_credentials(actor=actor, current_actor=current_actor)

    def test_valid_credentials(self):
        actor, current = self.pair()
        self.assertIsNone(validate_current_actor_credentials(actor=actor, current_actor=current))

    def test_invalid_persistence(self):
        message = 'A valid persisted user account is required.'
        actor, current = self.pair()
        for a, c in ((None, current), (actor, None), (User(), current),
                     (actor, User()), (actor, self.other)):
            with self.subTest(actor=a, current=c):
                self.assert_denied(a, c, message)
        actor, current = self.pair()
        actor.pk = None
        self.assert_denied(actor, current, message)
        actor, current = self.pair()
        actor._state.db = 'different_database'
        self.assert_denied(actor, current, message)

    def test_deferred_credentials(self):
        for field in ('is_active', 'session_version', 'password'):
            with self.subTest(field=field):
                deferred = User.objects.defer(field).get(pk=self.user.pk)
                self.assertIn(field, deferred.get_deferred_fields())
                self.assert_denied(deferred, self.user, 'Incomplete authentication credentials.')
                self.assert_denied(self.user, deferred, 'Incomplete authentication credentials.')

    def test_inactive_credentials(self):
        actor, current = self.pair()
        actor.is_active = False
        self.assert_denied(actor, current, 'A valid active user account is required.')
        actor, current = self.pair()
        current.is_active = False
        self.assert_denied(actor, current, 'A valid active user account is required.')

    def test_unauthenticated_actor(self):
        actor, current = self.pair()
        with patch.object(User, 'is_authenticated', new_callable=PropertyMock, return_value=False):
            self.assert_denied(actor, current, 'A valid active user account is required.')

    def test_stale_session_version(self):
        actor, current = self.pair()
        current.session_version += 1
        self.assert_denied(actor, current, 'User credentials are no longer valid.')

    def test_changed_password(self):
        actor, current = self.pair()
        current.set_password('DifferentSecurityPassword456!')
        self.assertEqual(actor.session_version, current.session_version)
        self.assert_denied(actor, current, 'User credentials are no longer valid.')

# ==========================================================
# USER MANAGER TESTS
# ==========================================================

@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class UserManagerTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user(
            username="orm_manager", email="orm_manager@example.com",
            password="OriginalSecurePassword123!",
            account_type=User.AccountType.MANAGER,
        )

    def make_user(self, name, version=0):
        user = User(username=name, email=f"{name}@example.com",
                    account_type=User.AccountType.MANAGER,
                    session_version=version)
        user.set_password("OriginalSecurePassword123!")
        return user

    def transition(self, **overrides):
        data = dict(user_id=self.user.pk, expected_is_active=True,
                    expected_session_version=0, new_is_active=False)
        data.update(overrides)
        return User.objects.all()._transition_active_status(**data)

    def test_historical_model_without_session_version(self):
        from django.core.exceptions import FieldDoesNotExist
        queryset = User.objects.all()
        self.assertTrue(queryset._has_session_version_field())
        with patch.object(User._meta, "get_field", side_effect=FieldDoesNotExist):
            self.assertFalse(queryset._has_session_version_field())
            with self.assertRaises(ValidationError) as caught:
                self.transition()
        self.assertEqual(caught.exception.error_dict["session_version"][0].code,
                         "session_version_not_supported")
        self.user.refresh_from_db()
        self.assertTrue(self.user.is_active)
        self.assertEqual(self.user.session_version, 0)

    def test_status_transition_and_reactivation(self):
        previous = self.user.updated_at
        self.assertEqual(self.transition(), 1)
        self.user.refresh_from_db()
        self.assertFalse(self.user.is_active)
        self.assertEqual(self.user.session_version, 1)
        self.assertGreaterEqual(self.user.updated_at, previous)
        self.assertEqual(self.transition(expected_is_active=False,
                         expected_session_version=1, new_is_active=True), 1)
        self.user.refresh_from_db()
        self.assertTrue(self.user.is_active)
        self.assertEqual(self.user.session_version, 1)

    def test_status_transition_noop_and_conflicts(self):
        previous = self.user.updated_at
        for overrides in (dict(new_is_active=True),
                          dict(expected_session_version=1),
                          dict(expected_is_active=False, new_is_active=True),
                          dict(user_id=MAX_SECURITY_INTEGER)):
            with self.subTest(overrides=overrides):
                self.assertEqual(self.transition(**overrides), 0)
        self.user.refresh_from_db()
        self.assertTrue(self.user.is_active)
        self.assertEqual(self.user.session_version, 0)
        self.assertEqual(self.user.updated_at, previous)

    def test_password_transition_compare_and_swap(self):
        original = self.user.password
        replacement_user = self.make_user("replacement")
        replacement_user.set_password("DifferentSecurePassword456!")
        replacement = replacement_user.password
        queryset = User.objects.all()
        for overrides in (dict(expected_password="wrong"),
                          dict(expected_session_version=1),
                          dict(user_id=MAX_SECURITY_INTEGER)):
            data = dict(user_id=self.user.pk, expected_password=original,
                        expected_session_version=0, new_password=replacement)
            data.update(overrides)
            with self.subTest(overrides=overrides):
                self.assertEqual(queryset._transition_password(**data), 0)
        self.user.refresh_from_db()
        self.assertEqual(self.user.password, original)
        self.assertEqual(queryset._transition_password(
            user_id=self.user.pk, expected_password=original,
            expected_session_version=0, new_password=replacement), 1)
        self.user.refresh_from_db()
        self.assertEqual(self.user.password, replacement)
        self.assertEqual(self.user.session_version, 0)

    def test_ordinary_queryset_update(self):
        self.assertEqual(User.objects.filter(pk=self.user.pk).update(job_title="Developer"), 1)
        self.user.refresh_from_db()
        self.assertEqual(self.user.job_title, "Developer")

    def test_update_or_create_allowed_and_no_defaults(self):
        user, created = User.objects.update_or_create(pk=self.user.pk,
                                                      defaults={"job_title": "Developer"})
        self.assertFalse(created)
        self.assertEqual(user.job_title, "Developer")
        user, created = User.objects.update_or_create(pk=self.user.pk)
        self.assertFalse(created)
        self.assertEqual(user.job_title, "Developer")
        self.user.refresh_from_db()
        self.assertEqual(self.user.job_title, "Developer")

    def test_bulk_update_allowed_generator(self):
        self.user.job_title = "Bulk Developer"
        self.assertEqual(User.objects.bulk_update([self.user], (f for f in ["job_title"])), 1)
        self.user.refresh_from_db()
        self.assertEqual(self.user.job_title, "Bulk Developer")

    def test_bulk_create_valid_generator(self):
        users = [self.make_user("bulk_one"), self.make_user("bulk_two")]
        User.objects.bulk_create(user for user in users)
        self.assertCountEqual(User.objects.filter(username__in=["bulk_one", "bulk_two"])
                              .values_list("session_version", flat=True), [0, 0])

    def test_bulk_create_rejects_invalid_version_without_partial_insert(self):
        for version in (1, -1, False):
            with self.subTest(version=version):
                with self.assertRaises(ValidationError) as caught:
                    User.objects.bulk_create([self.make_user("bulk_valid"),
                                              self.make_user("bulk_invalid", version)])
                self.assertEqual(caught.exception.error_dict["session_version"][0].code,
                                 "invalid_initial_session_version")
                self.assertFalse(User.objects.filter(username__in=["bulk_valid", "bulk_invalid"]).exists())

    def test_bulk_create_rejects_protected_conflict_fields(self):
        for field in ("password", "is_active", "session_version"):
            with self.subTest(field=field):
                with self.assertRaises(ValidationError) as caught:
                    User.objects.bulk_create([self.make_user(self.user.username)],
                        update_conflicts=True, update_fields=[field], unique_fields=["username"])
                self.assertEqual(caught.exception.error_dict[field][0].code, "protected_security_field")

    def test_bulk_create_updates_allowed_conflict_fields(self):
        candidate = self.make_user(self.user.username)
        candidate.job_title = "Conflict Developer"
        original_password = self.user.password
        User.objects.bulk_create([candidate], update_conflicts=True,
                                 update_fields=["job_title"], unique_fields=["username"])
        self.user.refresh_from_db()
        self.assertEqual(self.user.job_title, "Conflict Developer")
        self.assertEqual(self.user.password, original_password)
        self.assertEqual(self.user.session_version, 0)

    def test_bulk_create_historical_compatibility_branch(self):
        from users.managers import UserQuerySet
        # Simulate the compatibility decision, not a real historical schema.
        with patch.object(UserQuerySet, "_has_session_version_field", return_value=False):
            User.objects.bulk_create([self.make_user("bulk_legacy")])
        self.assertTrue(User.objects.filter(username="bulk_legacy", session_version=0).exists())

# ==========================================================
# USER STATUS SERVICE TESTS
# ==========================================================

from django.db import DEFAULT_DB_ALIAS, transaction
from django.db.transaction import TransactionManagementError
from django.test import TransactionTestCase
from users.managers import UserQuerySet
from users import services as user_services


@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class UserServiceTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.manager = User.objects.create_user(
            username='service_manager', email='service_manager@example.com',
            password='ServicePassword123!', account_type=User.AccountType.MANAGER,
        )
        cls.member = User.objects.create_user(
            username='service_member', email='service_member@example.com',
            password='ServicePassword123!', account_type=User.AccountType.MEMBER,
            created_by=cls.manager,
        )
        cls.admin = User.objects.create_superuser(
            username='service_admin', email='service_admin@example.com',
            password='ServicePassword123!', account_type=User.AccountType.MANAGER,
        )

    def change(self, **overrides):
        data = dict(actor=self.manager, user_id=self.member.pk, is_active=False)
        data.update(overrides)
        return change_user_status(**data)

    def assert_unchanged(self):
        current = User.objects.get(pk=self.member.pk)
        for field in ('is_active', 'session_version', 'updated_at', 'password'):
            self.assertEqual(getattr(current, field), getattr(self.member, field))

    def test_invalid_actor_type(self):
        for actor in (None, AnonymousUser(), object()):
            with self.subTest(actor=actor):
                with self.assertRaisesMessage(PermissionDenied, 'A valid user account is required.'):
                    self.change(actor=actor)
        self.assert_unchanged()

    def test_unpersisted_or_invalid_actor_identifier(self):
        with self.assertRaisesMessage(PermissionDenied, 'A persisted user account is required.'):
            self.change(actor=User())
        for pk in (None, True, '1', 0, -1, MAX_SECURITY_INTEGER + 1):
            actor = User.objects.get(pk=self.manager.pk)
            actor.pk = pk
            with self.subTest(pk=pk):
                with self.assertRaisesMessage(PermissionDenied, 'A persisted user account is required.'):
                    self.change(actor=actor)
        self.assert_unchanged()

    def test_invalid_transition_parameters(self):
        cases = {
            'user_id': ('invalid_user_id', (None, True, '1', 0, -1, MAX_SECURITY_INTEGER + 1)),
            'is_active': ('invalid_active_status', (None, 0, 1, 'false')),
            'administrative': ('invalid_administrative_context', (None, 0, 1, 'true')),
        }
        for field, (code, values) in cases.items():
            for value in values:
                with self.subTest(field=field, value=value):
                    with self.assertRaises(ValidationError) as caught:
                        self.change(**{field: value})
                    self.assertEqual(set(caught.exception.error_dict), {field})
                    self.assertEqual(caught.exception.error_dict[field][0].code, code)
        self.assert_unchanged()

    def test_accumulated_input_errors(self):
        with self.assertRaises(ValidationError) as caught:
            self.change(user_id=0, is_active=1, administrative='true')
        self.assertEqual({k: v[0].code for k, v in caught.exception.error_dict.items()}, {
            'user_id': 'invalid_user_id', 'is_active': 'invalid_active_status',
            'administrative': 'invalid_administrative_context',
        })
        self.assert_unchanged()

    def test_unsupported_database_context(self):
        with patch('users.services.router.db_for_write', return_value='unsupported'):
            with self.assertRaisesMessage(PermissionDenied, 'Unsupported user database context.'):
                self.change()
        actor = User.objects.get(pk=self.manager.pk)
        actor._state.db = 'unsupported'
        with patch('users.services.router.db_for_write', return_value=DEFAULT_DB_ALIAS):
            with self.assertRaisesMessage(PermissionDenied, 'Unsupported user database context.'):
                self.change(actor=actor)
        self.assert_unchanged()

    def test_missing_persisted_actor(self):
        actor = User.objects.get(pk=self.manager.pk)
        actor.pk = MAX_SECURITY_INTEGER
        self.assertFalse(User.objects.filter(pk=actor.pk).exists())
        with self.assertRaisesMessage(PermissionDenied, 'A valid user account is required.'):
            self.change(actor=actor)
        self.assert_unchanged()

    def test_missing_target(self):
        self.assertFalse(User.objects.filter(pk=MAX_SECURITY_INTEGER).exists())
        with self.assertRaisesMessage(User.DoesNotExist, 'The requested user does not exist.'):
            self.change(user_id=MAX_SECURITY_INTEGER)
        self.assert_unchanged()

    def test_self_deactivation_is_forbidden(self):
        for actor, administrative in ((self.manager, False), (self.admin, True)):
            with self.subTest(actor=actor):
                with self.assertRaises(ValidationError) as caught:
                    self.change(actor=actor, user_id=actor.pk, administrative=administrative)
                self.assertEqual(caught.exception.error_dict['is_active'][0].code,
                                 'self_deactivation_not_allowed')
                current = User.objects.get(pk=actor.pk)
                self.assertTrue(current.is_active)
                self.assertEqual(current.session_version, actor.session_version)
                self.assertEqual(current.updated_at, actor.updated_at)

    def test_missing_persisted_result(self):
        with self.assertRaisesMessage(user_services.UserStatusConflictError,
                                      'The updated user could not be retrieved.') as caught:
            user_services._get_status_transition_result(
                user_id=MAX_SECURITY_INTEGER, expected_is_active=False,
                expected_session_version=1, using=DEFAULT_DB_ALIAS)
        self.assertIsInstance(caught.exception.__cause__, User.DoesNotExist)

    def test_mismatched_persisted_result(self):
        for active, version in ((False, 0), (True, 1)):
            with self.subTest(active=active, version=version):
                with self.assertRaisesMessage(user_services.UserStatusConflictError,
                                              'The persisted user status does not match'):
                    user_services._get_status_transition_result(
                        user_id=self.member.pk, expected_is_active=active,
                        expected_session_version=version, using=DEFAULT_DB_ALIAS)
        self.assert_unchanged()

    def test_conditional_update_conflict(self):
        for rows in (0, 2):
            with self.subTest(rows=rows):
                with patch.object(UserQuerySet, '_transition_active_status', return_value=rows):
                    with self.assertRaisesMessage(user_services.UserStatusConflictError,
                                                  'The user status changed concurrently'):
                        self.change()
                self.assert_unchanged()

    def test_real_update_rolls_back_on_inconsistent_result(self):
        original = UserQuerySet._transition_active_status

        def inconsistent_update(queryset, **kwargs):
            self.assertEqual(original(queryset, **kwargs), 1)
            current = User.objects.get(pk=self.member.pk)
            self.assertFalse(current.is_active)
            # Restore active status through the controlled ORM transition,
            # leaving a result inconsistent with the service's expectation.
            self.assertEqual(original(queryset, user_id=current.pk,
                expected_is_active=False, expected_session_version=current.session_version,
                new_is_active=True), 1)
            return 1

        with patch.object(UserQuerySet, '_transition_active_status', new=inconsistent_update):
            with self.assertRaisesMessage(user_services.UserStatusConflictError,
                                          'The persisted user status does not match'):
                self.change()
        self.assert_unchanged()

    def test_status_lifecycle_and_redundant_operations(self):
        initial = self.change(is_active=True)
        self.assertEqual(initial.updated_at, self.member.updated_at)
        self.assertEqual(initial.session_version, self.member.session_version)
        inactive = self.change()
        self.assertFalse(inactive.is_active)
        self.assertEqual(inactive.session_version, initial.session_version + 1)
        repeated = self.change()
        self.assertEqual(repeated.updated_at, inactive.updated_at)
        self.assertEqual(repeated.session_version, inactive.session_version)
        active = self.change(is_active=True)
        self.assertTrue(active.is_active)
        self.assertEqual(active.session_version, inactive.session_version)
        repeated = self.change(is_active=True)
        self.assertEqual(repeated.updated_at, active.updated_at)
        self.assertEqual(repeated.session_version, active.session_version)
        self.assertEqual(repeated.password, initial.password)


class UserServiceTransactionTests(TransactionTestCase):

    def test_locked_retrieval_requires_atomic_transaction(self):
        self.assertFalse(transaction.get_connection(DEFAULT_DB_ALIAS).in_atomic_block)
        with self.assertRaisesMessage(TransactionManagementError,
                                      'User status retrieval requires an active atomic transaction.'):
            user_services._get_locked_status_users(
                actor_id=1, user_id=2, using=DEFAULT_DB_ALIAS)



# ==========================================================
# USER MODEL COVERAGE TESTS
# ==========================================================


class UserModelCoverageTests(TestCase):

    @classmethod
    def setUpTestData(cls):

        cls.manager = User.objects.create_user(
            username="model_coverage_manager",
            email="model_coverage_manager@example.com",
            password="SecurePassword123!",
            account_type=User.AccountType.MANAGER,
        )

        cls.member = User.objects.create_user(
            username="model_coverage_member",
            email="model_coverage_member@example.com",
            password="SecurePassword123!",
            account_type=User.AccountType.MEMBER,
            created_by=cls.manager,
        )

    # ======================================================
    # VALIDATORS
    # ======================================================

    def test_timezone_validator_accepts_valid_timezones(self):

        for value in ("UTC", "Europe/Madrid"):

            with self.subTest(value=value):

                validate_timezone(value)

    def test_timezone_validator_rejects_invalid_timezones(self):

        for value in ("Invalid/Timezone", "../UTC"):

            with self.subTest(value=value):

                with self.assertRaises(ValidationError) as context:

                    validate_timezone(value)

                self.assertEqual(
                    context.exception.code,
                    "invalid_timezone",
                )

    def test_productivity_validator_rejects_non_finite_values(self):

        for value in (
            float("nan"),
            float("inf"),
            float("-inf"),
        ):

            with self.subTest(value=value):

                with self.assertRaises(ValidationError) as context:

                    validate_productivity_score(value)

                self.assertEqual(
                    context.exception.code,
                    "invalid_productivity_score",
                )

    # ======================================================
    # MODEL VALIDATION
    # ======================================================

    def test_clean_rejects_nonexistent_creator(self):

        nonexistent_id = (
            User.objects.order_by("-pk").first().pk + 1
        )

        user = User(
            username="nonexistent_creator_member",
            account_type=User.AccountType.MEMBER,
            created_by_id=nonexistent_id,
        )

        with self.assertRaises(ValidationError) as context:

            user.clean()

        self.assertIn(
            "created_by",
            context.exception.message_dict,
        )

        self.assertIn(
            "The account creator does not exist.",
            context.exception.message_dict["created_by"],
        )

    def test_string_representation_returns_username(self):

        self.assertEqual(
            str(self.member),
            self.member.username,
        )

    # ======================================================
    # PASSWORD TRANSITION PREPARATION
    # ======================================================

    def test_repeated_password_preparation_preserves_original_state(self):

        user = User.objects.get(pk=self.member.pk)

        original_state = (
            user.password,
            user.session_version,
        )

        user.set_password("FirstNewPassword123!")

        self.assertEqual(
            user._expected_password_state,
            original_state,
        )

        user.set_password("SecondNewPassword123!")

        self.assertEqual(
            user._expected_password_state,
            original_state,
        )

        user.save(update_fields=["password"])

        user.refresh_from_db()

        self.assertTrue(
            user.check_password("SecondNewPassword123!")
        )

        self.assertFalse(
            user.check_password("FirstNewPassword123!")
        )

        self.assertFalse(
            user.check_password("SecurePassword123!")
        )

        self.assertFalse(
            user._password_transition_pending
        )

        self.assertFalse(
            hasattr(user, "_expected_password_state")
        )

    def test_password_preparation_rejects_deferred_credentials(self):

        for field in ("password", "session_version"):

            with self.subTest(field=field):

                user = (
                    User.objects
                    .defer(field)
                    .get(pk=self.member.pk)
                )

                with self.assertRaisesMessage(
                    ValidationError,
                    "Password changes require fully "
                    "loaded security credentials.",
                ):

                    user.set_password(
                        "DeferredPassword123!"
                    )

                self.assertFalse(
                    hasattr(
                        user,
                        "_expected_password_state",
                    )
                )

    # ======================================================
    # PASSWORD VERIFICATION
    # ======================================================

    async def test_async_password_verification(self):

        user = self.member

        self.assertTrue(
            await user.acheck_password(
                "SecurePassword123!"
            )
        )

        self.assertFalse(
            await user.acheck_password(
                "IncorrectPassword123!"
            )
        )

    @override_settings(
        PASSWORD_HASHERS=[
            "django.contrib.auth.hashers.PBKDF2PasswordHasher",
            "django.contrib.auth.hashers.PBKDF2SHA1PasswordHasher",
        ]
    )
    def test_password_hash_upgrade_uses_controlled_transition(self):

        raw_password = "LegacyPassword123!"

        legacy_user = User(
            username="legacy_hash_user",
            account_type=User.AccountType.MANAGER,
            password=make_password(
                raw_password,
                hasher="pbkdf2_sha1",
            ),
        )

        legacy_user.save()

        original_hash = legacy_user.password

        original_session_version = (
            legacy_user.session_version
        )

        self.assertTrue(
            legacy_user.check_password(raw_password)
        )

        legacy_user.refresh_from_db()

        self.assertNotEqual(
            legacy_user.password,
            original_hash,
        )

        self.assertTrue(
            legacy_user.password.startswith(
                "pbkdf2_sha256$"
            )
        )

        self.assertEqual(
            legacy_user.session_version,
            original_session_version,
        )

        self.assertTrue(
            legacy_user.check_password(raw_password)
        )

    def test_password_change_updates_session_auth_hash(self):

        user = User.objects.get(pk=self.member.pk)

        original_hash = user.get_session_auth_hash()

        user.set_password("UpdatedPassword123!")

        user.save(update_fields=["password"])

        user.refresh_from_db()

        self.assertNotEqual(
            user.get_session_auth_hash(),
            original_hash,
        )

        self.assertTrue(
            user.check_password("UpdatedPassword123!")
        )

    # ======================================================
    # CONTROLLED PASSWORD PERSISTENCE
    # ======================================================

    def test_password_persistence_requires_pending_transition(self):

        user = User.objects.get(pk=self.member.pk)

        original_password = user.password

        with self.assertRaisesMessage(
            ValidationError,
            "Password changes must use "
            "a controlled operation.",
        ):

            user._persist_password_transition(
                using="default",
            )

        user.refresh_from_db()

        self.assertEqual(
            user.password,
            original_password,
        )

    def test_password_persistence_requires_original_state(self):

        user = User.objects.get(pk=self.member.pk)

        original_password = user.password

        user._password_transition_pending = True

        with self.assertRaisesMessage(
            ValidationError,
            "The original password state is unavailable.",
        ):

            user._persist_password_transition(
                using="default",
            )

        user.refresh_from_db()

        self.assertEqual(
            user.password,
            original_password,
        )

    def test_password_persistence_rejects_database_mismatch(self):

        user = User.objects.get(pk=self.member.pk)

        original_password = user.password

        user.set_password("DatabaseMismatch123!")

        with self.assertRaisesMessage(
            ValidationError,
            "Unsupported password database context.",
        ):

            user.save(
                using="unsupported_database",
                update_fields=["password"],
            )

        persisted = User.objects.get(pk=user.pk)

        self.assertEqual(
            persisted.password,
            original_password,
        )

    # ======================================================
    # SAVE ARGUMENT VALIDATION
    # ======================================================

    def test_save_rejects_incompatible_force_arguments(self):

        user = User.objects.get(pk=self.member.pk)

        invalid_arguments = (
            {
                "force_insert": True,
                "force_update": True,
            },
            {
                "force_insert": True,
                "update_fields": ["job_title"],
            },
        )

        for arguments in invalid_arguments:

            with self.subTest(arguments=arguments):

                with self.assertRaisesMessage(
                    ValueError,
                    "Cannot force both insert and "
                    "updating in model saving.",
                ):

                    user.save(**arguments)

    def test_save_with_empty_update_fields_is_noop(self):

        user = User.objects.get(pk=self.member.pk)

        original_job_title = user.job_title

        user.job_title = "Not Persisted"

        with self.assertNumQueries(0):

            user.save(update_fields=[])

        user.refresh_from_db()

        self.assertEqual(
            user.job_title,
            original_job_title,
        )

    def test_new_user_cannot_be_updated(self):

        invalid_arguments = (
            {"force_update": True},
            {"update_fields": ["job_title"]},
        )

        for arguments in invalid_arguments:

            with self.subTest(arguments=arguments):

                user = User(
                    username="invalid_new_user_update",
                    account_type=User.AccountType.MANAGER,
                )

                with self.assertRaisesMessage(
                    ValueError,
                    "New accounts must be inserted, "
                    "not updated.",
                ):

                    user.save(**arguments)

                self.assertTrue(user._state.adding)

                self.assertIsNone(user.pk)

        self.assertFalse(
            User.objects.filter(
                username="invalid_new_user_update",
            ).exists()
        )

    def test_existing_user_cannot_be_inserted_again(self):

        user = User.objects.get(pk=self.member.pk)

        original_count = User.objects.count()

        with self.assertRaisesMessage(
            ValueError,
            "Existing accounts cannot be inserted again.",
        ):

            user.save(force_insert=True)

        self.assertEqual(
            User.objects.count(),
            original_count,
        )

    def test_save_without_ordinary_fields_is_noop(self):

        user = (
            User.objects
            .only("pk")
            .get(pk=self.member.pk)
        )

        self.assertEqual(
            user._get_unprotected_update_fields(),
            frozenset(),
        )

        with self.assertNumQueries(0):

            user.save()

    # ======================================================
    # DEFERRED FIELD PERSISTENCE
    # ======================================================

    def test_save_preserves_deferred_fields(self):

        original = User.objects.get(pk=self.member.pk)

        user = (
            User.objects
            .only("pk", "job_title")
            .get(pk=self.member.pk)
        )

        user.job_title = "Updated Job Title"

        user.save()

        persisted = User.objects.get(pk=user.pk)

        self.assertEqual(
            persisted.job_title,
            "Updated Job Title",
        )

        self.assertEqual(
            persisted.password,
            original.password,
        )

        self.assertEqual(
            persisted.session_version,
            original.session_version,
        )

        self.assertEqual(
            persisted.is_active,
            original.is_active,
        )

        self.assertEqual(
            persisted.email,
            original.email,
        )

    # ======================================================
    # PASSWORD TRANSITION ATOMICITY
    # ======================================================

    def test_password_transition_rolls_back_on_ordinary_save_failure(self):

        user = User.objects.get(pk=self.member.pk)

        original_password = user.password

        original_session_version = user.session_version

        original_job_title = user.job_title

        user.set_password("RollbackPassword123!")

        user.job_title = "Rollback Job Title"

        with patch(
            "django.contrib.auth.models.AbstractUser.save",
            side_effect=RuntimeError(
                "Simulated ordinary persistence failure"
            ),
        ):

            with self.assertRaisesMessage(
                RuntimeError,
                "Simulated ordinary persistence failure",
            ):

                user.save(
                    update_fields=[
                        "password",
                        "job_title",
                    ],
                )

        persisted = User.objects.get(pk=user.pk)

        self.assertEqual(
            persisted.password,
            original_password,
        )

        self.assertEqual(
            persisted.session_version,
            original_session_version,
        )

        self.assertEqual(
            persisted.job_title,
            original_job_title,
        )

        self.assertTrue(
            persisted.check_password(
                "SecurePassword123!"
            )
        )

        self.assertFalse(
            persisted.check_password(
                "RollbackPassword123!"
            )
        )

class UserFormPersistenceMixinTests(TestCase):
    class TestForm(forms.Form):
        username = forms.CharField()
        protected_field = forms.CharField(required=False, disabled=True)

    def get_test_form(self):
        form = self.TestForm(data={'username': 'coverage_user'})
        self.assertTrue(form.is_valid())
        return form

    def check_mapping(self, error, field, message):
        form = self.get_test_form()
        UserFormPersistenceMixin().add_persistence_error(form, error)
        self.assertIn(message, form.errors[field])

    def test_persistence_error_maps_enabled_field(self):
        self.check_mapping(ValidationError({'username': 'Conflict'}), 'username', 'Conflict')

    def test_persistence_error_maps_unknown_field(self):
        self.check_mapping(ValidationError({'unknown': 'Conflict'}), '__all__', 'Conflict')

    def test_persistence_error_maps_disabled_field(self):
        self.check_mapping(ValidationError({'protected_field': 'Conflict'}), '__all__', 'Conflict')

    def test_persistence_error_maps_general_validation_error(self):
        self.check_mapping(ValidationError('Conflict'), '__all__', 'Conflict')

    def test_persistence_error_hides_integrity_details(self):
        form = self.get_test_form()
        with self.assertLogs('users.views', level='WARNING'):
            UserFormPersistenceMixin().add_persistence_error(form, IntegrityError('private details'))
        self.assertIn('The account could not be saved because of a data integrity conflict.', form.non_field_errors())
        self.assertNotIn('private details', str(form.errors))

    def exercise_persistence(self, error=None):
        test = self
        class ParentView:
            def form_valid(self, form):
                if error is not None:
                    self.object = User.objects.create_user(username='view_rollback_manager', password='SecurePassword123!', account_type=User.AccountType.MANAGER)
                    raise error
                return HttpResponse(status=302)
        class TestView(UserFormPersistenceMixin, ParentView):
            def get_form(self):
                return test.get_test_form()
            def form_invalid(self, form):
                self.invalid_form = form
                return HttpResponse(status=200)
        view = TestView()
        original = self.get_test_form()
        response = view.form_valid(original)
        if error is None:
            self.assertEqual(response.status_code, 302)
        else:
            self.assertEqual(response.status_code, 200)
            self.assertIsNone(view.object)
            self.assertIsNot(view.invalid_form, original)
            self.assertFalse(User.objects.filter(username='view_rollback_manager').exists())
        return view

    def test_form_valid_returns_success_response(self):
        self.exercise_persistence()

    def test_form_valid_recovers_from_validation_error(self):
        view = self.exercise_persistence(ValidationError({'username': 'Conflict'}))
        self.assertIn('Conflict', view.invalid_form.errors['username'])

    def test_form_valid_rolls_back_integrity_error(self):
        with self.assertLogs('users.views', level='WARNING'):
            view = self.exercise_persistence(IntegrityError('private details'))
        self.assertTrue(view.invalid_form.non_field_errors())


class UserViewsFixture(TestCase):
    password = 'SecurePassword123!'
    new_password = 'DifferentStrongPassword456!'

    @classmethod
    def setUpTestData(cls):
        def account(name, creator=None):
            return User.objects.create_user(username=name, email=f'{name}@example.com', password=cls.password, account_type=User.AccountType.MEMBER if creator else User.AccountType.MANAGER, created_by=creator)
        cls.manager = account('views_manager')
        cls.external_manager = account('views_external_manager')
        cls.member = account('views_member', cls.manager)
        cls.external_member = account('views_external_member', cls.external_manager)

    def url(self, name, member=None):
        return reverse('users:' + name, kwargs={'pk': member.pk} if member is not None else None)

    def login_manager(self):
        self.client.force_login(self.manager)

    def creation_data(self, username):
        return {'username': username, 'email': f'{username}@example.com', 'job_title': 'Developer', 'password1': self.password, 'password2': self.password}

    def update_data(self):
        return {'username': 'views_member_updated', 'email': 'updated@example.com', 'job_title': 'Engineer'}

    def password_data(self):
        return {'new_password1': self.new_password, 'new_password2': self.new_password}


class MemberPersistenceMixinTests(UserViewsFixture):
    def mixin(self, user):
        view = MemberPersistenceMixin()
        view.request = SimpleNamespace(user=user)
        return view

    def test_get_current_manager_returns_persisted_manager(self):
        actor = self.mixin(self.manager).get_current_manager()
        self.assertEqual(actor.pk, self.manager.pk)
        self.assertIsNot(actor, self.manager)

    def test_get_current_manager_rejects_regular_member(self):
        with self.assertRaises(PermissionDenied):
            self.mixin(self.member).get_current_manager()

    def test_get_current_manager_rejects_nonexistent_actor(self):
        actor = User(pk=User.objects.order_by('-pk').first().pk + 1, account_type=User.AccountType.MANAGER)
        with self.assertRaises(PermissionDenied):
            self.mixin(actor).get_current_manager()

    def test_get_current_manager_rejects_stale_session_version(self):
        actor = User.objects.get(pk=self.manager.pk)
        actor.session_version += 1
        with self.assertRaises(PermissionDenied):
            self.mixin(actor).get_current_manager()

    def test_get_current_manager_rejects_stale_password(self):
        actor = User.objects.get(pk=self.manager.pk)
        current = User.objects.get(pk=actor.pk)
        current.set_password(self.new_password)
        current.save(update_fields=['password'])
        with self.assertRaises(PermissionDenied):
            self.mixin(actor).get_current_manager()

    def test_get_current_member_with_lock(self):
        with transaction.atomic():
            self.assertEqual(self.mixin(self.manager).get_current_member(self.member.pk), self.member)

    def test_get_current_member_without_lock(self):
        self.assertEqual(self.mixin(self.manager).get_current_member(self.member.pk, lock=False), self.member)

    def test_get_current_member_rejects_external_member(self):
        with self.assertRaises(Http404):
            self.mixin(self.manager).get_current_member(self.external_member.pk, lock=False)

    def test_get_current_member_rejects_manager_account(self):
        with self.assertRaises(Http404):
            self.mixin(self.manager).get_current_member(self.external_manager.pk, lock=False)

    def test_get_current_member_accepts_inactive_managed_member(self):
        change_user_status(actor=self.manager, user_id=self.member.pk, is_active=False)
        self.assertFalse(self.mixin(self.manager).get_current_member(self.member.pk, lock=False).is_active)


class UserViewsCoverageTests(UserViewsFixture):
    def test_login_success(self):
        response = self.client.post(self.url('login'), {'username': self.manager.username, 'password': self.password})
        self.assertRedirects(response, reverse('projects:list'), fetch_redirect_response=False)
        self.assertEqual(self.client.session['_auth_user_id'], str(self.manager.pk))

    def test_login_invalid_credentials(self):
        response = self.client.post(self.url('login'), {'username': self.manager.username, 'password': 'wrong'})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['form'].errors)
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_logout_requires_post(self):
        self.login_manager()
        self.assertEqual(self.client.get(self.url('logout')).status_code, 405)
        self.assertRedirects(self.client.post(self.url('logout')), self.url('login'), fetch_redirect_response=False)
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_register_creates_manager_without_privileges(self):
        data = self.creation_data('views_registered')
        data.update(is_staff=True, is_superuser=True)
        response = self.client.post(self.url('register'), data)
        self.assertRedirects(response, self.url('login'), fetch_redirect_response=False)
        user = User.objects.get(username=data['username'])
        self.assertEqual(user.account_type, User.AccountType.MANAGER)
        self.assertIsNone(user.created_by_id)
        self.assertFalse(user.is_staff or user.is_superuser)
        self.assertTrue(user.check_password(self.password))

    def test_register_authenticated_redirects(self):
        self.login_manager()
        self.assertRedirects(self.client.get(self.url('register')), self.url('user-dashboard'), fetch_redirect_response=False)

    def test_register_invalid_form(self):
        data = self.creation_data('views_invalid_registration')
        data['password2'] = 'mismatch'
        response = self.client.post(self.url('register'), data)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['form'].errors)
        self.assertFalse(User.objects.filter(username=data['username']).exists())

    def test_register_persistence_conflict(self):
        with patch('users.views.RegisterForm.save', side_effect=IntegrityError('private details')):
            with self.assertLogs('users.views', level='WARNING'):
                response = self.client.post(self.url('register'), self.creation_data('views_failed_registration'))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['form'].non_field_errors())
        self.assertFalse(User.objects.filter(username='views_failed_registration').exists())

    def test_member_create_get_and_post(self):
        self.login_manager()
        self.assertEqual(self.client.get(self.url('create')).status_code, 200)
        data = self.creation_data('views_new_member')
        data.update(is_staff=True, is_superuser=True, account_type=User.AccountType.MANAGER, created_by=self.external_manager.pk)
        response = self.client.post(self.url('create'), data)
        self.assertRedirects(response, self.url('list'), fetch_redirect_response=False)
        member = User.objects.get(username=data['username'])
        self.assertEqual(member.created_by_id, self.manager.pk)
        self.assertEqual(member.account_type, User.AccountType.MEMBER)
        self.assertFalse(member.is_staff or member.is_superuser)

    def test_member_list_isolated(self):
        self.login_manager()
        response = self.client.get(self.url('list'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(set(response.context['members']), {self.member})

    def test_regular_member_cannot_manage_members(self):
        self.client.force_login(self.member)
        for name, target in [('create', None), ('list', None), ('update', self.member), ('update-password', self.member)]:
            with self.subTest(name=name):
                self.assertEqual(self.client.get(self.url(name, target)).status_code, 403)
        self.assertEqual(self.client.post(self.url('update-status', self.member), {'action': 'deactivate'}).status_code, 403)

    def test_external_member_cannot_be_managed(self):
        self.login_manager()
        for name, data in [('update', self.update_data()), ('update-password', self.password_data()), ('update-status', {'action': 'deactivate'})]:
            with self.subTest(name=name):
                self.assertEqual(self.client.post(self.url(name, self.external_member), data).status_code, 404)
        self.external_member.refresh_from_db()
        self.assertTrue(self.external_member.is_active)
        self.assertTrue(self.external_member.check_password(self.password))

    def test_member_update_success(self):
        self.login_manager()
        url = self.url('update', self.member)
        self.assertEqual(self.client.get(url).status_code, 200)
        data = self.update_data()
        data.update(is_staff=True, is_superuser=True, created_by=self.external_manager.pk)
        self.assertRedirects(self.client.post(url, data), self.url('list'), fetch_redirect_response=False)
        self.member.refresh_from_db()
        self.assertEqual(self.member.username, data['username'])
        self.assertEqual(self.member.email, data['email'])
        self.assertEqual(self.member.job_title, data['job_title'])
        self.assertEqual(self.member.created_by_id, self.manager.pk)
        self.assertFalse(self.member.is_staff or self.member.is_superuser)

    def test_member_update_persistence_errors(self):
        self.login_manager()
        for error in (ValidationError({'email': 'Conflict'}), IntegrityError('private details')):
            with self.subTest(error=type(error).__name__):
                with patch('users.views.MemberUpdateForm.save', side_effect=error):
                    response = self.client.post(self.url('update', self.member), self.update_data())
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.context['form'].errors)
                self.member.refresh_from_db()
                self.assertEqual(self.member.username, 'views_member')
                self.assertEqual(response.context['object'].username, 'views_member')

    def test_status_lifecycle(self):
        self.login_manager()
        url = self.url('update-status', self.member)
        initial_version = self.member.session_version
        for action, expected in [('deactivate', False), ('activate', True)]:
            self.assertRedirects(self.client.post(url, {'action': action}), self.url('list'), fetch_redirect_response=False)
            self.member.refresh_from_db()
            self.assertEqual(self.member.is_active, expected)
            self.assertEqual(self.member.session_version, initial_version + 1)

    def test_status_invalid_action_and_method(self):
        self.login_manager()
        url = self.url('update-status', self.member)
        self.assertEqual(self.client.get(url).status_code, 405)
        with patch('users.views.change_user_status') as service:
            self.assertEqual(self.client.post(url, {'action': 'invalid'}).status_code, 400)
            service.assert_not_called()

    def test_status_service_errors(self):
        self.login_manager()
        cases = [(User.DoesNotExist(), 404), (ValidationError('invalid'), 400), (UserStatusConflictError(), 409), (IntegrityError('private details'), 409), (OperationalError('private details'), 503)]
        for error, status in cases:
            with self.subTest(error=type(error).__name__):
                with patch('users.views.change_user_status', side_effect=error):
                    response = self.client.post(self.url('update-status', self.member), {'action': 'deactivate'})
                self.assertEqual(response.status_code, status)
                self.assertNotIn(b'private details', response.content)
                self.member.refresh_from_db()
                self.assertTrue(self.member.is_active)

    def test_password_update_success_and_session_revocation(self):
        from django.test import Client
        member_client = Client()
        member_client.force_login(self.member)
        self.login_manager()
        url = self.url('update-password', self.member)
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertRedirects(self.client.post(url, self.password_data()), self.url('list'), fetch_redirect_response=False)
        self.member.refresh_from_db()
        self.assertTrue(self.member.check_password(self.new_password))
        self.assertFalse(self.member.check_password(self.password))
        self.assertEqual(member_client.get(self.url('user-dashboard')).status_code, 302)

    def test_password_update_persistence_errors(self):
        self.login_manager()
        for error in (ValidationError('Password rejected'), IntegrityError('private details')):
            with self.subTest(error=type(error).__name__):
                with patch('users.views.MemberPasswordForm.save', side_effect=error):
                    response = self.client.post(self.url('update-password', self.member), self.password_data())
                self.assertEqual(response.status_code, 200)
                form = response.context['form']
                self.assertTrue(form.non_field_errors())
                self.assertFalse(form.data)
                self.assertNotContains(response, self.new_password)
                self.member.refresh_from_db()
                self.assertTrue(self.member.check_password(self.password))

    def test_dashboard_empty(self):
        self.client.force_login(self.member)
        response = self.client.get(self.url('user-dashboard'))
        self.assertEqual(response.status_code, 200)
        for key in ('total_tasks', 'completed_tasks', 'in_progress_tasks', 'pending_tasks', 'blocked_tasks', 'total_hours', 'total_projects', 'completion_rate'):
            self.assertEqual(response.context[key], 0)
        self.assertEqual(response.context['tasks'], [])

    def test_dashboard_kpis_and_isolation(self):
        def project(name, owner):
            return create_project(project=Project(name=name, start_date=date(2026, 12, 1), estimated_hours=100), user=owner)
        own = project('Views own project', self.manager)
        external = project('Views external project', self.external_manager)
        role = Role.objects.create(code='VIEWS_COVERAGE', name='Views Coverage', is_active=True)
        assignment = Assignment(user=self.member, project=own, role=role)
        assignment.full_clean()
        assignment.save()
        now = timezone.now()
        tasks = []
        for status in (Task.Status.TODO, Task.Status.IN_PROGRESS, Task.Status.BLOCKED, Task.Status.DONE):
            task = Task(title='Views ' + str(status), project=own, created_by=self.manager, assigned_to=self.member, status=status, estimated_hours=10, actual_hours=2 if status == Task.Status.DONE else None, started_at=now if status in (Task.Status.IN_PROGRESS, Task.Status.DONE) else None, completed_at=now if status == Task.Status.DONE else None)
            task.full_clean()
            task.save()
            tasks.append(task)
        other = Task(title='External task', project=external, created_by=self.external_manager, estimated_hours=10)
        other.full_clean()
        other.save()
        self.client.force_login(self.member)
        response = self.client.get(self.url('user-dashboard'))
        self.assertEqual(response.status_code, 200)
        context = response.context
        for key, value in {'total_tasks': 4, 'completed_tasks': 1, 'in_progress_tasks': 1, 'pending_tasks': 1, 'blocked_tasks': 1, 'total_hours': 2, 'total_projects': 1, 'completion_rate': 25}.items():
            self.assertEqual(context[key], value, key)
        self.assertEqual(set(context['tasks']), set(tasks))
        self.assertEqual(set(context['projects']), {own})
        self.assertEqual(context['manageable_task_ids'], set())
        self.assertEqual(context['updatable_task_ids'], {task.pk for task in tasks})


@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class UserAdminCoverageTests(TestCase):
    PASSWORD = UserTests.PASSWORD
    setUpTestData = classmethod(UserTests.setUpTestData.__func__)

    def setUp(self):
        self.model_admin = CustomUserAdmin(User, AdminSite())
        self.factory = RequestFactory()

    def request(self, actor=None, method='post'):
        request = getattr(self.factory, method)('/admin/users/user/1/change/')
        request.user = self.admin if actor is None else actor
        return request

    def persist(self, obj, fields=(), actor=None, change=True):
        return self.model_admin.save_model(self.request(actor), obj,
            SimpleNamespace(changed_data=list(fields)), change)

    def privileged_member(self, creator=True, children=False):
        user = User.objects.create_superuser(
            username='privileged_member', email='privileged@example.com',
            password=self.PASSWORD, account_type=User.AccountType.MEMBER,
            created_by=self.manager if creator else None)
        if children:
            User.objects.create_user(username='privileged_child',
                password=self.PASSWORD, account_type=User.AccountType.MEMBER,
                created_by=user)
        return user

    def test_change_form_new_missing_and_ordinary(self):
        for instance in (User(), self.member, self.admin):
            with self.subTest(instance=instance):
                form = AdminUserChangeForm(instance=instance)
                with patch.object(UserChangeForm, 'clean', return_value={}) as parent:
                    self.assertEqual(form.clean(), {})
                    parent.assert_called_once()
        form = AdminUserChangeForm(instance=User(pk=999999))
        with patch.object(UserChangeForm, 'clean', return_value={}):
            with self.assertRaisesMessage(ValidationError, 'no longer exists'):
                form.clean()

    def test_change_form_superuser_demotion(self):
        for creator, children in ((False, False), (True, True), (True, False)):
            with self.subTest(creator=creator, children=children), transaction.atomic():
                user = self.privileged_member(creator, children)
                form = AdminUserChangeForm(instance=user)
                with patch.object(UserChangeForm, 'clean', return_value={'is_superuser': False}):
                    if not creator or children:
                        with self.assertRaises(ValidationError):
                            form.clean()
                    else:
                        self.assertEqual(form.clean(), {'is_superuser': False})
                transaction.set_rollback(True)

    def test_admin_permissions_and_readonly_fields(self):
        request = self.request()
        self.assertFalse(self.model_admin.has_add_permission(request))
        self.assertFalse(self.model_admin.has_delete_permission(request, self.member))
        protected = {'is_active', 'is_staff', 'is_superuser'}
        self.assertTrue(protected <= set(self.model_admin.get_readonly_fields(request, self.admin)))
        for obj in (None, self.member):
            self.assertFalse(protected & set(self.model_admin.get_readonly_fields(request, obj)))
        with self.assertRaises(PermissionDenied):
            self.persist(User(), change=False)

    def test_save_rejects_missing_or_unauthorized_actor_and_target(self):
        for actor in (self.manager, User(pk=999999)):
            with self.subTest(actor=actor), self.assertRaises(PermissionDenied):
                self.persist(self.member, actor=actor)
        stale = User.objects.get(pk=self.admin.pk)
        stale.session_version += 1
        with self.assertRaises(PermissionDenied):
            self.persist(self.member, actor=stale)
        with self.assertRaises(UserStatusConflictError):
            self.persist(User(pk=999999))

    def test_save_rejects_self_privilege_changes(self):
        for field in ('is_active', 'is_staff', 'is_superuser'):
            obj = User.objects.get(pk=self.admin.pk)
            setattr(obj, field, False)
            with self.subTest(field=field), self.assertRaises(PermissionDenied):
                self.persist(obj, [field])
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.is_active and self.admin.is_staff and self.admin.is_superuser)

    def test_save_preserves_protected_fields_and_handles_noop(self):
        obj = User.objects.get(pk=self.member.pk)
        original = obj.password
        obj.job_title = 'Admin updated'
        obj.password = 'unsafe'
        obj.session_version = 999
        obj.created_by = self.external_manager
        self.persist(obj, ['job_title', 'password', 'session_version', 'created_by'])
        self.assertEqual(obj.job_title, 'Admin updated')
        self.assertEqual(obj.password, original)
        self.assertEqual(obj.session_version, self.member.session_version)
        self.assertEqual(obj.created_by_id, self.manager.pk)
        previous = obj.updated_at
        self.persist(obj)
        self.assertEqual(obj.updated_at, previous)

    def test_save_status_transition_and_rollback(self):
        obj = User.objects.get(pk=self.member.pk)
        obj.is_active = False
        obj.job_title = 'Rollback title'
        with patch('users.admin.change_user_status', side_effect=UserStatusConflictError('conflict')):
            with self.assertRaises(UserStatusConflictError):
                self.persist(obj, ['job_title', 'is_active'])
        obj.refresh_from_db()
        self.assertEqual(obj.job_title, self.member.job_title)
        self.assertTrue(obj.is_active)
        obj.is_active = False
        self.persist(obj, ['is_active'])
        self.assertFalse(obj.is_active)
        self.assertEqual(obj.session_version, self.member.session_version + 1)
        obj.is_active = True
        self.persist(obj, ['is_active'])
        self.assertTrue(obj.is_active)
        self.assertEqual(obj.session_version, self.member.session_version + 1)

    def test_save_revalidates_superuser_demotion(self):
        for creator, children in ((False, False), (True, True), (True, False)):
            with self.subTest(creator=creator, children=children), transaction.atomic():
                user = self.privileged_member(creator, children)
                user.is_superuser = False
                if not creator or children:
                    with self.assertRaises(ValidationError):
                        self.persist(user, ['is_superuser'])
                    user.refresh_from_db()
                    self.assertTrue(user.is_superuser)
                else:
                    self.persist(user, ['is_superuser'])
                    self.assertFalse(user.is_superuser)
                transaction.set_rollback(True)

    def test_changeform_error_responses(self):
        request = self.request()
        for error, expected in ((ValidationError('invalid'), 'data is invalid'),
                                (UserStatusConflictError('conflict'), 'data conflict'),
                                (IntegrityError('conflict'), 'data conflict'),
                                (OperationalError('unavailable'), 'at this time')):
            with self.subTest(error=error), patch.object(UserAdmin, 'changeform_view', side_effect=error), patch.object(self.model_admin, 'message_user') as notify:
                response = self.model_admin.changeform_view(request, str(self.member.pk))
                self.assertEqual(response.status_code, 302)
                self.assertEqual(response.url, request.path)
                self.assertIn(expected, notify.call_args.args[1])
        response = HttpResponse('success')
        with patch.object(UserAdmin, 'changeform_view', return_value=response):
            self.assertIs(self.model_admin.changeform_view(request), response)

    def test_password_view_safe_methods_and_authorized_post(self):
        response = HttpResponse('success')
        for method in ('get', 'head', 'options', 'trace', 'post'):
            with self.subTest(method=method), patch.object(UserAdmin, 'user_change_password', return_value=response) as parent:
                request = self.request(method=method)
                self.assertIs(self.model_admin.user_change_password(request, str(self.member.pk)), response)
                parent.assert_called_once_with(request, str(self.member.pk), '')

    def test_password_view_rejects_unauthorized_and_stale_actor(self):
        stale = User.objects.get(pk=self.admin.pk)
        stale.session_version += 1
        for actor in (self.manager, stale):
            with self.subTest(actor=actor), patch.object(UserAdmin, 'user_change_password') as parent:
                with self.assertRaises(PermissionDenied):
                    self.model_admin.user_change_password(self.request(actor), str(self.member.pk))
                parent.assert_not_called()

    def test_password_view_persistence_errors(self):
        request = self.request()
        for error in (ValidationError('invalid'), IntegrityError('conflict'), OperationalError('unavailable')):
            with self.subTest(error=error), patch.object(UserAdmin, 'user_change_password', side_effect=error), patch.object(self.model_admin, 'message_user') as notify:
                response = self.model_admin.user_change_password(request, str(self.member.pk))
                self.assertEqual(response.status_code, 302)
                self.assertEqual(response.url, request.path)
                self.assertIn('password could not be updated', notify.call_args.args[1])

    def test_core_admin_authentication_and_site(self):
        site = JDProTeamAdminSite()
        form = JDProTeamAdminAuthenticationForm()
        self.assertIs(site.login_form, JDProTeamAdminAuthenticationForm)
        self.assertIsNone(form.confirm_login_allowed(self.admin))
        self.assertTrue(site.has_permission(self.request()))
        staff = User.objects.get(pk=self.manager.pk)
        staff.is_staff = True
        for user in (self.manager, staff, self.member):
            with self.subTest(user=user):
                with self.assertRaises(ValidationError):
                    form.confirm_login_allowed(user)
                self.assertFalse(site.has_permission(self.request(user)))


@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class UserFormsCoverageTests(TestCase):
    PASSWORD = UserTests.PASSWORD
    setUpTestData = classmethod(UserTests.setUpTestData.__func__)
    registration_data = UserTests.registration_data
    update_data = UserTests.update_data
    assert_valid_form = UserTests.assert_valid_form

    def test_validation_error_mapping(self):
        form = MemberUpdateForm(instance=self.member, data=self.update_data())
        self.assert_valid_form(form)
        form.fields['email'].disabled = True
        form._update_errors(ValidationError({
            'username': ValidationError('Invalid username', code='invalid_name'),
            'email': ValidationError('Disabled email', code='disabled_email'),
            'account_type': ValidationError('Protected account', code='protected_account'),
        }))
        self.assertTrue(form.has_error('username', 'invalid_name'))
        self.assertTrue(form.has_error(NON_FIELD_ERRORS, 'disabled_email'))
        self.assertTrue(form.has_error(NON_FIELD_ERRORS, 'protected_account'))
        self.assertNotIn('email', form.errors)
        form._update_errors(ValidationError('General error', code='general_error'))
        self.assertTrue(form.has_error(NON_FIELD_ERRORS, 'general_error'))

    def test_creation_requires_new_instance(self):
        for instance in (self.manager, User(pk=999999)):
            with self.subTest(instance=instance):
                with self.assertRaisesMessage(ValueError, 'a new unsaved user'):
                    RegisterForm(instance=instance, data=self.registration_data())

    def test_base_creation_requires_account_configuration(self):
        with self.assertRaisesMessage(NotImplementedError, 'Subclasses must configure'):
            BaseAccountCreationForm(data=self.registration_data())

    def test_registration_without_commit(self):
        form = RegisterForm(data=self.registration_data())
        self.assert_valid_form(form)
        user = form.save(commit=False)
        self.assertIsNone(user.pk)
        self.assertTrue(user._state.adding)
        self.assertEqual(user.account_type, User.AccountType.MANAGER)
        self.assertIsNone(user.created_by_id)
        self.assertTrue(user.check_password(self.PASSWORD))
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)
        self.assertTrue(user.is_active)
        self.assertFalse(User.objects.filter(username=user.username).exists())

    def test_member_creation_requires_persisted_manager(self):
        for pk in (None, self.manager.pk):
            manager = User(pk=pk, account_type=User.AccountType.MANAGER, is_active=True)
            with self.subTest(pk=pk):
                with self.assertRaisesMessage(PermissionDenied, 'must be a saved user'):
                    MemberCreationForm(manager=manager, data=self.registration_data())

    def test_member_creation_without_commit(self):
        form = MemberCreationForm(manager=self.manager, data=self.registration_data())
        self.assert_valid_form(form)
        member = form.save(commit=False)
        self.assertIsNone(member.pk)
        self.assertEqual(member.account_type, User.AccountType.MEMBER)
        self.assertEqual(member.created_by_id, self.manager.pk)
        self.assertTrue(member.check_password(self.PASSWORD))
        self.assertFalse(member.is_staff)
        self.assertFalse(member.is_superuser)
        self.assertTrue(member.is_active)
        self.assertFalse(User.objects.filter(username=member.username).exists())
        change_user_status(actor=self.admin, user_id=self.manager.pk,
                           is_active=False, administrative=True)
        with self.assertRaises(PermissionDenied):
            form.save(commit=False)

    def test_member_update_without_commit(self):
        original_email = self.member.email
        original_password = self.member.password
        form = MemberUpdateForm(instance=self.member,
                                data=self.update_data(email='pending@example.com'))
        self.assert_valid_form(form)
        member = form.save(commit=False)
        self.assertEqual(member.email, 'pending@example.com')
        self.assertEqual(member.pk, self.member.pk)
        self.assertEqual(member.password, original_password)
        persisted = User.objects.get(pk=member.pk)
        self.assertEqual(persisted.email, original_email)
        self.assertEqual(persisted.password, original_password)
