from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import PermissionDenied
from django.test import TestCase, RequestFactory, override_settings
from django.utils import timezone
from django.views.generic import ListView

from core import permissions as p

from core.mixins import (
    ActiveUserRequiredMixin,
    ManagerRequiredMixin,
    ProjectAccessMixin,
    ProjectManagementMixin,
)

from users.models import User
from users.services import change_user_status

from roles.models import Role

from projects.models import Project
from projects.services import create_project

from assignments.models import Assignment
from assignments.services import create_assignment

from tasks.models import Task
from tasks.services import persist_task

from messaging.models import Chat, Message
from messaging.services import create_private_chat, send_message


@override_settings(
    PASSWORD_HASHERS=[
        "django.contrib.auth.hashers.MD5PasswordHasher",
    ]
)
class CorePermissionTests(TestCase):

    # ======================================================
    # TEST DATA
    # ======================================================

    @classmethod
    def setUpTestData(cls):

        cls.admin = User.objects.create_superuser(
            username="core_admin",
            email="core_admin@example.com",
            password="CoreTestPassword123!",
            account_type=User.AccountType.MANAGER,
        )

        cls.manager_a = cls.create_manager("manager_a")
        cls.manager_b = cls.create_manager("manager_b")
        cls.inactive_manager = cls.create_manager(
            "inactive_manager",
        )

        change_user_status(
            actor=cls.admin,
            user_id=cls.inactive_manager.pk,
            is_active=False,
            administrative=True,
        )

        cls.inactive_manager.refresh_from_db()

        cls.member_a = cls.create_member(
            "member_a",
            cls.manager_a,
        )

        cls.member_b = cls.create_member(
            "member_b",
            cls.manager_a,
        )

        cls.external_member = cls.create_member(
            "external_member",
            cls.manager_b,
        )

        cls.inactive_member = cls.create_member(
            "inactive_member",
            cls.manager_a,
        )

        change_user_status(
            actor=cls.manager_a,
            user_id=cls.inactive_member.pk,
            is_active=False,
        )

        cls.inactive_member.refresh_from_db()

        cls.manager_role = Role.objects.get(
            code=Role.MANAGER_CODE,
        )

        cls.member_role = Role.objects.create(
            code="CORE_DEVELOPER",
            name="Core Developer",
            is_active=True,
        )

        cls.inactive_role = Role.objects.create(
            code="CORE_INACTIVE",
            name="Core Inactive",
            is_active=False,
        )

        cls.project_a = cls.make_project(
            "Core Project A",
            cls.manager_a,
        )

        cls.project_b = cls.make_project(
            "Core Project B",
            cls.manager_b,
        )

        cls.assignment_a = create_assignment(
            user=cls.member_a,
            project=cls.project_a,
            role=cls.member_role,
        )

        cls.assignment_b = create_assignment(
            user=cls.member_b,
            project=cls.project_a,
            role=cls.member_role,
        )

        cls.external_assignment = create_assignment(
            user=cls.external_member,
            project=cls.project_b,
            role=cls.member_role,
        )

        cls.task_a = cls.make_task(
            "Task A",
            cls.project_a,
            cls.manager_a,
            cls.member_a,
        )

        cls.task_b = cls.make_task(
            "Task B",
            cls.project_a,
            cls.manager_a,
            cls.member_b,
        )

        cls.external_task = cls.make_task(
            "External Task",
            cls.project_b,
            cls.manager_b,
            cls.external_member,
        )

        cls.public_chat = Chat.objects.get(
            project=cls.project_a,
            is_private=False,
        )

        cls.external_chat = Chat.objects.get(
            project=cls.project_b,
            is_private=False,
        )

        cls.private_chat = create_private_chat(
            user=cls.manager_a,
            project=cls.project_a,
            participants=[cls.member_a],
            name="Core Private Chat",
        )

        cls.public_message = send_message(
            user=cls.manager_a,
            chat=cls.public_chat,
            content="Public test message",
        )

        cls.private_message = send_message(
            user=cls.manager_a,
            chat=cls.private_chat,
            content="Private test message",
        )

    # ======================================================
    # TEST HELPERS
    # ======================================================

    @classmethod
    def create_manager(cls, username):

        return User.objects.create_user(
            username=username,
            email=f"{username}@example.com",
            password="CoreTestPassword123!",
            account_type=User.AccountType.MANAGER,
        )

    @classmethod
    def create_member(cls, username, manager):

        return User.objects.create_user(
            username=username,
            email=f"{username}@example.com",
            password="CoreTestPassword123!",
            account_type=User.AccountType.MEMBER,
            created_by=manager,
        )

    @classmethod
    def make_project(cls, name, manager):

        return create_project(
            project=Project(
                name=name,
                description="Core permission testing",
                start_date=timezone.localdate(),
                estimated_hours=100,
            ),
            user=manager,
        )

    @classmethod
    def make_task(cls, title, project, manager, member):

        return persist_task(
            Task(
                title=title,
                description="Core permission testing",
                project=project,
                created_by=manager,
                assigned_to=member,
                estimated_hours=10,
                status=Task.Status.TODO,
            )
        )

    def assert_queryset_ids(self, queryset, *objects):

        self.assertCountEqual(
            list(queryset.values_list("pk", flat=True)),
            [obj.pk for obj in objects],
        )

    # ======================================================
    # AUTHENTICATION AND AUTHORIZATION — 6 TESTS
    # ======================================================

    def test_active_authenticated_user(self):

        self.assertTrue(
            p.is_active_authenticated_user(self.member_a)
        )

    def test_anonymous_user_is_rejected(self):

        self.assertFalse(
            p.is_active_authenticated_user(AnonymousUser())
        )

    def test_inactive_user_is_rejected(self):

        self.assertFalse(
            p.is_active_authenticated_user(self.inactive_member)
        )

    def test_missing_user_is_rejected(self):

        self.assertFalse(
            p.is_active_authenticated_user(None)
        )

    def test_project_management_authorization(self):

        for actor, expected in (
            (self.admin, True),
            (self.manager_a, True),
            (self.member_a, False),
            (self.inactive_manager, False),
            (AnonymousUser(), False),
        ):

            with self.subTest(actor=actor):

                self.assertEqual(
                    p.can_manage_projects(actor),
                    expected,
                )

    def test_admin_authorization(self):

        self.assertTrue(p.can_access_admin(self.admin))

        for actor in (
            self.manager_a,
            self.member_a,
            self.inactive_manager,
            AnonymousUser(),
        ):

            with self.subTest(actor=actor):

                self.assertFalse(
                    p.can_access_admin(actor)
                )

        self.admin.is_staff = False

        self.assertFalse(
            p.can_access_admin(self.admin)
        )

    # ======================================================
    # MEMBER MANAGEMENT — 5 TESTS
    # ======================================================

    def test_manager_manages_only_own_members(self):

        queryset = p.get_manageable_members(
            self.manager_a,
            User.objects.all(),
        )

        self.assert_queryset_ids(
            queryset,
            self.member_a,
            self.member_b,
            self.inactive_member,
        )

    def test_superuser_manages_all_ordinary_members(self):

        queryset = p.get_manageable_members(
            self.admin,
            User.objects.all(),
        )

        self.assert_queryset_ids(
            queryset,
            self.member_a,
            self.member_b,
            self.external_member,
            self.inactive_member,
        )

    def test_member_cannot_manage_members(self):

        self.assertFalse(
            p.get_manageable_members(
                self.member_a,
                User.objects.all(),
            ).exists()
        )

    def test_inactive_manager_cannot_manage_members(self):

        self.assertFalse(
            p.get_manageable_members(
                self.inactive_manager,
                User.objects.all(),
            ).exists()
        )

    def test_member_queryset_preserves_existing_filters(self):

        queryset = p.get_manageable_members(
            self.manager_a,
            User.objects.filter(is_active=False),
        )

        self.assert_queryset_ids(
            queryset,
            self.inactive_member,
        )

    # ======================================================
    # PROJECT PERMISSIONS — 6 TESTS
    # ======================================================

    def test_manager_accesses_only_owned_projects(self):

        self.assert_queryset_ids(
            p.get_accessible_projects(
                self.manager_a,
                Project.objects.all(),
            ),
            self.project_a,
        )

    def test_member_accesses_only_assigned_projects(self):

        self.assert_queryset_ids(
            p.get_accessible_projects(
                self.member_a,
                Project.objects.all(),
            ),
            self.project_a,
        )

    def test_superuser_accesses_all_projects(self):

        self.assert_queryset_ids(
            p.get_accessible_projects(
                self.admin,
                Project.objects.all(),
            ),
            self.project_a,
            self.project_b,
        )

    def test_manager_manages_only_owned_projects(self):

        self.assert_queryset_ids(
            p.get_manageable_projects(
                self.manager_a,
                Project.objects.all(),
            ),
            self.project_a,
        )

    def test_member_cannot_manage_projects(self):

        self.assertFalse(
            p.get_manageable_projects(
                self.member_a,
                Project.objects.all(),
            ).exists()
        )

    def test_inactive_and_anonymous_project_access(self):

        for actor in (
            self.inactive_manager,
            self.inactive_member,
            AnonymousUser(),
        ):

            with self.subTest(actor=actor):

                self.assertFalse(
                    p.get_accessible_projects(
                        actor,
                        Project.objects.all(),
                    ).exists()
                )

    # ======================================================
    # ASSIGNMENTS AND ROLES — 5 TESTS
    # ======================================================

    def test_accessible_assignments_are_project_scoped(self):

        queryset = p.get_accessible_assignments(
            self.member_a,
            Assignment.objects.all(),
        )

        owner_assignment = Assignment.objects.get(
            project=self.project_a,
            user=self.manager_a,
        )

        self.assert_queryset_ids(
            queryset,
            owner_assignment,
            self.assignment_a,
            self.assignment_b,
        )

    def test_manager_assignment_is_not_manageable(self):

        queryset = p.get_manageable_assignments(
            self.manager_a,
            Assignment.objects.all(),
        )

        self.assert_queryset_ids(
            queryset,
            self.assignment_a,
            self.assignment_b,
        )

    def test_member_cannot_manage_assignments(self):

        self.assertFalse(
            p.get_manageable_assignments(
                self.member_a,
                Assignment.objects.all(),
            ).exists()
        )

    def test_assignable_users_are_active_owned_members(self):

        self.assert_queryset_ids(
            p.get_assignable_users(self.manager_a),
            self.member_a,
            self.member_b,
        )

    def test_assignable_roles_exclude_manager_and_inactive(self):

        queryset = p.get_assignable_roles(
            self.manager_a,
        )

        self.assertTrue(
            queryset.filter(pk=self.member_role.pk).exists()
        )

        self.assertFalse(
            queryset.filter(
                pk__in=[
                    self.manager_role.pk,
                    self.inactive_role.pk,
                ],
            ).exists()
        )

    # ======================================================
    # TASK PERMISSIONS — 5 TESTS
    # ======================================================

    def test_member_accesses_tasks_in_assigned_project(self):

        self.assert_queryset_ids(
            p.get_accessible_tasks(
                self.member_a,
                Task.objects.all(),
            ),
            self.task_a,
            self.task_b,
        )

    def test_manager_manages_only_owned_project_tasks(self):

        self.assert_queryset_ids(
            p.get_manageable_tasks(
                self.manager_a,
                Task.objects.all(),
            ),
            self.task_a,
            self.task_b,
        )

    def test_member_cannot_manage_tasks(self):

        self.assertFalse(
            p.get_manageable_tasks(
                self.member_a,
                Task.objects.all(),
            ).exists()
        )

    def test_member_updates_only_own_tasks(self):

        self.assert_queryset_ids(
            p.get_updatable_tasks(
                self.member_a,
                Task.objects.all(),
            ),
            self.task_a,
        )

    def test_superuser_updates_all_tasks(self):

        self.assert_queryset_ids(
            p.get_updatable_tasks(
                self.admin,
                Task.objects.all(),
            ),
            self.task_a,
            self.task_b,
            self.external_task,
        )

    # ======================================================
    # MESSAGING PERMISSIONS — 7 TESTS
    # ======================================================

    def test_member_accesses_project_public_chat(self):

        self.assertTrue(
            p.get_accessible_chats(
                self.member_b,
                Chat.objects.all(),
            ).filter(pk=self.public_chat.pk).exists()
        )

    def test_member_cannot_access_external_chat(self):

        self.assertFalse(
            p.can_send_message(
                self.member_a,
                self.external_chat,
            )
        )

    def test_private_chat_participant_has_access(self):

        self.assertTrue(
            p.can_send_message(
                self.member_a,
                self.private_chat,
            )
        )

    def test_private_chat_nonparticipant_has_no_access(self):

        self.assertFalse(
            p.can_send_message(
                self.member_b,
                self.private_chat,
            )
        )

    def test_superuser_cannot_bypass_private_chat(self):

        self.assertFalse(
            p.can_send_message(
                self.admin,
                self.private_chat,
            )
        )

    def test_private_message_visibility(self):

        self.assertTrue(
            p.can_read_message(
                self.member_a,
                self.private_message,
            )
        )

        self.assertFalse(
            p.can_read_message(
                self.member_b,
                self.private_message,
            )
        )

        self.assertFalse(
            p.can_read_message(
                self.admin,
                self.private_message,
            )
        )

    def test_message_queryset_respects_chat_privacy(self):

        self.assert_queryset_ids(
            p.get_accessible_messages(
                self.member_b,
                Message.objects.all(),
            ),
            self.public_message,
        )

    # ======================================================
    # AUTHORIZATION MIXINS — 6 TESTS
    # ======================================================

    def make_request(self, user):

        request = RequestFactory().get("/")
        request.user = user

        return request

    def test_active_user_mixin_accepts_active_user(self):

        class Probe(ActiveUserRequiredMixin, ListView):

            model = Project

        response = Probe.as_view()(
            self.make_request(self.member_a)
        )

        self.assertEqual(response.status_code, 200)

    def test_active_user_mixin_redirects_anonymous_user(self):

        class Probe(ActiveUserRequiredMixin, ListView):

            model = Project

        response = Probe.as_view()(
            self.make_request(AnonymousUser())
        )

        self.assertEqual(response.status_code, 302)

    def test_active_user_mixin_rejects_inactive_user(self):

        class Probe(ActiveUserRequiredMixin, ListView):

            model = Project

        with self.assertRaises(PermissionDenied):

            Probe.as_view()(
                self.make_request(self.inactive_member)
            )

    def test_manager_mixin_rejects_member(self):

        class Probe(ManagerRequiredMixin, ListView):

            model = Project

        with self.assertRaises(PermissionDenied):

            Probe.as_view()(
                self.make_request(self.member_a)
            )

    def test_project_access_mixin_filters_queryset(self):

        class Probe(ProjectAccessMixin, ListView):

            model = Project

        view = Probe()

        view.setup(
            self.make_request(self.member_a)
        )

        self.assert_queryset_ids(
            view.get_queryset(),
            self.project_a,
        )

    def test_project_management_mixin_filters_queryset(self):

        class Probe(ProjectManagementMixin, ListView):

            model = Project

        view = Probe()

        view.setup(
            self.make_request(self.manager_a)
        )

        self.assert_queryset_ids(
            view.get_queryset(),
            self.project_a,
        )
    # ======================================================
    # ADDITIONAL PERMISSION COVERAGE
    # ======================================================

    def test_unknown_account_type_denies_project_and_task_access(self):
        actor = User.objects.get(pk=self.member_a.pk)
        actor.account_type = "UNKNOWN"
        self.assert_queryset_ids(p.get_accessible_projects(actor, Project.objects.all()))
        self.assert_queryset_ids(p.get_updatable_tasks(actor, Task.objects.all()))

    def test_invalid_actors_cannot_manage_projects_or_assign(self):
        for actor in (None, AnonymousUser(), self.inactive_manager, self.inactive_member):
            with self.subTest(actor=actor):
                self.assert_queryset_ids(p.get_manageable_projects(actor, Project.objects.all()))
                self.assert_queryset_ids(p.get_assignable_users(actor))
                self.assert_queryset_ids(p.get_assignable_roles(actor))
                self.assert_queryset_ids(p.get_task_assignable_users(actor, self.project_a))

    def test_superuser_assignable_users_are_active_ordinary_members(self):
        queryset = p.get_assignable_users(self.admin)
        self.assert_queryset_ids(queryset, self.member_a, self.member_b, self.external_member)
        names = list(queryset.values_list("username", flat=True))
        self.assertEqual(names, sorted(names))

    def test_member_cannot_choose_assignment_users_or_roles(self):
        self.assert_queryset_ids(p.get_assignable_users(self.member_a))
        self.assert_queryset_ids(p.get_assignable_roles(self.member_a))
        self.assert_queryset_ids(p.get_task_assignable_users(self.member_a, self.project_a))

    def test_task_assignable_users_require_manageable_project(self):
        for project in (None, Project(), self.project_b):
            with self.subTest(project=project):
                self.assert_queryset_ids(p.get_task_assignable_users(self.manager_a, project))
        self.assert_queryset_ids(p.get_task_assignable_users(self.manager_a, self.project_a),
                                 self.manager_a, self.member_a, self.member_b)

    def test_invalid_actors_have_no_messaging_permissions(self):
        for actor in (None, AnonymousUser(), self.inactive_manager, self.inactive_member):
            with self.subTest(actor=actor):
                self.assert_queryset_ids(p.get_accessible_chats(actor, Chat.objects.all()))
                self.assert_queryset_ids(p.get_accessible_messages(actor, Message.objects.all()))
                self.assertFalse(p.can_create_private_chat(actor, self.project_a))
                self.assert_queryset_ids(p.get_chat_assignable_users(actor, self.project_a))
                self.assertFalse(p.can_send_message(actor, self.public_chat))
                self.assertFalse(p.can_read_message(actor, self.public_message))

    def test_missing_or_unsaved_messaging_objects_are_denied(self):
        for project in (None, Project()):
            with self.subTest(project=project):
                self.assertFalse(p.can_create_private_chat(self.manager_a, project))
                self.assert_queryset_ids(p.get_chat_assignable_users(self.manager_a, project))
        for chat in (None, Chat()):
            with self.subTest(chat=chat):
                self.assertFalse(p.can_send_message(self.manager_a, chat))
        for message in (None, Message()):
            with self.subTest(message=message):
                self.assertFalse(p.can_read_message(self.manager_a, message))

    def test_private_chat_candidates_require_project_access(self):
        self.assertFalse(p.can_create_private_chat(self.member_a, self.project_b))
        self.assert_queryset_ids(p.get_chat_assignable_users(self.member_a, self.project_b))
        self.assertTrue(p.can_create_private_chat(self.member_a, self.project_a))
        self.assert_queryset_ids(p.get_chat_assignable_users(self.member_a, self.project_a),
                                 self.manager_a, self.member_b)

    def test_permission_querysets_preserve_existing_filters(self):
        self.assert_queryset_ids(p.get_accessible_projects(self.admin, Project.objects.filter(pk=self.project_b.pk)), self.project_b)
        self.assert_queryset_ids(p.get_manageable_projects(self.manager_a, Project.objects.filter(pk=self.project_b.pk)))
        self.assert_queryset_ids(p.get_manageable_assignments(self.admin, Assignment.objects.filter(pk=self.assignment_a.pk)), self.assignment_a)
        self.assert_queryset_ids(p.get_updatable_tasks(self.member_a, Task.objects.filter(pk=self.task_b.pk)))
        self.assert_queryset_ids(p.get_accessible_chats(self.member_a, Chat.objects.filter(pk=self.external_chat.pk)))
        self.assert_queryset_ids(p.get_accessible_messages(self.member_b, Message.objects.filter(pk=self.private_message.pk)))

# ======================================================
# SECURITY AND ADMIN MIXIN COVERAGE
# ======================================================

from unittest.mock import patch
from django.contrib.admin import AdminSite
from core.mixins import (
    MemberManagementMixin, ProjectManagerRequiredMixin,
    PrivateChatCreateMixin, MessageAccessMixin,
)
from core.admin_mixins import SuperuserModelAdmin, ReadOnlyModelAdmin


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class SecurityMixinTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        # Reuse fixture builders, not the existing test methods.
        for name in ("create_manager", "create_member", "make_project", "make_task"):
            setattr(cls, name, classmethod(getattr(CorePermissionTests, name).__func__))
        CorePermissionTests.setUpTestData.__func__(cls)
        cls.external_message = send_message(
            user=cls.manager_b, chat=cls.external_chat, content="External message",
        )

    def make_view(self, view_class, user):
        request = RequestFactory().get("/")
        request.user = user
        view = view_class()
        view.request = request
        return view

    def assert_ids(self, queryset, *objects):
        self.assertCountEqual(queryset.values_list("pk", flat=True), [obj.pk for obj in objects])

    def test_member_management_queryset(self):
        class Probe(MemberManagementMixin, ListView):
            model = User
        for actor, expected in (
            (self.manager_a, (self.member_a, self.member_b, self.inactive_member)),
            (self.admin, (self.member_a, self.member_b, self.inactive_member, self.external_member)),
            (self.member_a, ()), (self.inactive_manager, ()), (AnonymousUser(), ()),
        ):
            with self.subTest(actor=actor):
                self.assert_ids(self.make_view(Probe, actor).get_queryset(), *expected)

    def test_member_management_preserves_base_queryset(self):
        class Probe(MemberManagementMixin, ListView):
            model = User
            queryset = User.objects.filter(is_active=True)
        self.assert_ids(self.make_view(Probe, self.manager_a).get_queryset(), self.member_a, self.member_b)

    def test_project_manager_requires_get_project_implementation(self):
        view = self.make_view(ProjectManagerRequiredMixin, self.manager_a)
        with self.assertRaises(NotImplementedError):
            view.test_func()

    def test_project_manager_authorization(self):
        for actor, project, expected in (
            (self.manager_a, None, False), (self.manager_a, Project(), False),
            (self.manager_a, self.project_a, True), (self.manager_b, self.project_a, False),
            (self.admin, self.project_a, True), (self.member_a, self.project_a, False),
        ):
            with self.subTest(actor=actor, project=project):
                view = self.make_view(ProjectManagerRequiredMixin, actor)
                with patch.object(view, "get_project", return_value=project) as getter:
                    self.assertIs(view.test_func(), expected)
                    if actor == self.member_a:
                        getter.assert_not_called()

    def test_private_chat_requires_get_project_implementation(self):
        view = self.make_view(PrivateChatCreateMixin, self.member_a)
        with self.assertRaises(NotImplementedError):
            view.test_func()

    def test_private_chat_rejects_inactive_and_anonymous_before_lookup(self):
        for actor in (self.inactive_member, AnonymousUser()):
            with self.subTest(actor=actor):
                view = self.make_view(PrivateChatCreateMixin, actor)
                with patch.object(view, "get_project") as getter:
                    self.assertFalse(view.test_func())
                    getter.assert_not_called()

    def test_private_chat_project_authorization(self):
        for project, expected in ((self.project_a, True), (self.project_b, False), (None, False)):
            with self.subTest(project=project):
                view = self.make_view(PrivateChatCreateMixin, self.member_a)
                with patch.object(view, "get_project", return_value=project):
                    self.assertIs(view.test_func(), expected)

    def test_message_access_respects_privacy(self):
        class Probe(MessageAccessMixin, ListView):
            model = Message
        for actor, expected in (
            (self.member_a, (self.public_message, self.private_message)),
            (self.member_b, (self.public_message,)),
            (self.external_member, (self.external_message,)),
            (self.admin, (self.public_message, self.external_message)),
            (self.inactive_member, ()), (AnonymousUser(), ()),
        ):
            with self.subTest(actor=actor):
                self.assert_ids(self.make_view(Probe, actor).get_queryset(), *expected)

    def test_message_access_preserves_base_queryset(self):
        class Probe(MessageAccessMixin, ListView):
            model = Message
            queryset = Message.objects.filter(chat__is_private=True)
        self.assert_ids(self.make_view(Probe, self.member_a).get_queryset(), self.private_message)
        self.assert_ids(self.make_view(Probe, self.admin).get_queryset())


class AdminMixinTests(TestCase):
    def actors(self):
        # Permission predicates inspect these flags; no database writes needed.
        for active, staff, superuser, account_type, allowed in (
            (True, True, True, User.AccountType.MANAGER, True),
            (True, False, True, User.AccountType.MANAGER, False),
            (False, True, True, User.AccountType.MANAGER, False),
            (True, True, False, User.AccountType.MANAGER, False),
            (True, False, False, User.AccountType.MANAGER, False),
            (True, False, False, User.AccountType.MEMBER, False),
        ):
            yield User(is_active=active, is_staff=staff, is_superuser=superuser, account_type=account_type), allowed
        yield AnonymousUser(), False

    def test_superuser_admin_permission_matrix(self):
        model_admin = SuperuserModelAdmin(Project, AdminSite())
        for actor, allowed in self.actors():
            with self.subTest(actor=actor, allowed=allowed):
                request = RequestFactory().get("/admin/")
                request.user = actor
                for method in ("has_admin_access", "has_module_permission", "has_view_permission", "has_add_permission", "has_change_permission", "has_delete_permission"):
                    self.assertEqual(getattr(model_admin, method)(request), allowed, method)
                self.assertEqual(model_admin.get_actions(request), {})

    def test_read_only_admin_permission_matrix(self):
        model_admin = ReadOnlyModelAdmin(Project, AdminSite())
        for actor, allowed in self.actors():
            with self.subTest(actor=actor, allowed=allowed):
                request = RequestFactory().get("/admin/")
                request.user = actor
                self.assertEqual(model_admin.has_module_permission(request), allowed)
                self.assertEqual(model_admin.has_view_permission(request), allowed)
                self.assertFalse(model_admin.has_add_permission(request))
                self.assertFalse(model_admin.has_change_permission(request))
                self.assertFalse(model_admin.has_delete_permission(request))
                self.assertEqual(model_admin.get_actions(request), {})
