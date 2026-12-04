from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from assignments.models import Assignment
from projects.models import Project
from roles.models import Role
from users.models import User
from tasks.models import Task
from assignments.services import create_assignment
import json
from messaging.models import Chat, Message, MessageRead


@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class AccountIntegrationTests(TestCase):
    PASSWORD = 'IntegrationSecurePassword123!'

    def account_data(self, username):
        return {
            'username': username,
            'email': f'{username}@example.com',
            'job_title': 'Developer',
            'password1': self.PASSWORD,
            'password2': self.PASSWORD,
        }

    def login(self, client, user):
        response = client.post(reverse('users:login'), {
            'username': user.username, 'password': self.PASSWORD,
        })
        self.assertRedirects(response, reverse('projects:list'), fetch_redirect_response=False)
        self.assertEqual(client.session['_auth_user_id'], str(user.pk))

    def register_manager(self):
        response = self.client.post(reverse('users:register'), self.account_data('integration_manager'))
        self.assertRedirects(response, reverse('users:login'), fetch_redirect_response=False)
        manager = User.objects.get(username='integration_manager')
        self.assertEqual(manager.account_type, User.AccountType.MANAGER)
        self.assertIsNone(manager.created_by_id)
        self.assertFalse(manager.is_staff or manager.is_superuser)
        self.login(self.client, manager)
        return manager

    def project_data(self):
        return {
            'name': 'Integration Project', 'description': 'Integration testing',
            'status': Project.Status.PLANNED, 'start_date': timezone.localdate(),
            'estimated_hours': 100, 'actual_hours': 0,
        }

    def create_project(self, manager):
        response = self.client.post(reverse('projects:create'), self.project_data())
        self.assertRedirects(response, reverse('projects:list'), fetch_redirect_response=False)
        return Project.objects.get(name='Integration Project', created_by=manager)

    def test_registration_login_and_manager_role(self):
        manager = self.register_manager()
        project = self.create_project(manager)
        assignment = Assignment.objects.get(project=project, user=manager)
        self.assertEqual(assignment.role.code, Role.MANAGER_CODE)
        self.assertTrue(assignment.role.is_active)
        response = self.client.get(reverse('projects:detail', args=[project.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['can_manage_project'])

    def test_created_member_authentication_and_restricted_access(self):
        manager = self.register_manager()
        project = self.create_project(manager)
        response = self.client.post(reverse('users:create'), self.account_data('integration_member'))
        self.assertRedirects(response, reverse('users:list'), fetch_redirect_response=False)
        member = User.objects.get(username='integration_member')
        self.assertEqual(member.created_by_id, manager.pk)
        self.assertEqual(member.account_type, User.AccountType.MEMBER)
        self.assertFalse(member.is_staff or member.is_superuser)
        member_client = Client()
        self.login(member_client, member)
        response = member_client.get(reverse('projects:list'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(list(response.context['projects']), [])
        self.assertEqual(member_client.get(reverse('projects:detail', args=[project.pk])).status_code, 404)
        self.assertEqual(member_client.post(reverse('projects:create'), self.project_data()).status_code, 403)
        self.assertEqual(member_client.post(reverse('users:create'), self.account_data('forbidden_member')).status_code, 403)
        self.assertFalse(User.objects.filter(username='forbidden_member').exists())
        self.assertEqual(Project.objects.count(), 1)

    def test_logout_revokes_access_to_protected_pages(self):
        manager = self.register_manager()
        project = self.create_project(manager)
        urls = [reverse('users:user-dashboard'), reverse('projects:list'), reverse('projects:detail', args=[project.pk])]
        for url in urls:
            self.assertEqual(self.client.get(url).status_code, 200)
        self.assertRedirects(self.client.post(reverse('users:logout')), reverse('users:login'), fetch_redirect_response=False)
        self.assertNotIn('_auth_user_id', self.client.session)
        for url in urls:
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 302)
                self.assertEqual(response.url.split('?')[0], reverse('users:login'))



@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class AssignmentIntegrationTests(TestCase):
    PASSWORD = AccountIntegrationTests.PASSWORD
    login = AccountIntegrationTests.login

    @classmethod
    def setUpTestData(cls):
        from projects.services import create_project
        for name in ('manager', 'external_manager'):
            setattr(cls, name, User.objects.create_user(
                username=f'integration_{name}', email=f'{name}@example.com',
                password=cls.PASSWORD, account_type=User.AccountType.MANAGER))
        for name, owner in (('member', cls.manager), ('external_member', cls.external_manager)):
            setattr(cls, name, User.objects.create_user(
                username=f'integration_{name}', email=f'{name}@example.com',
                password=cls.PASSWORD, account_type=User.AccountType.MEMBER, created_by=owner))
        cls.role = Role.objects.create(code='INT_DEV', name='Integration Developer', is_active=True)
        cls.other_role = Role.objects.create(code='INT_QA', name='Integration QA', is_active=True)
        for name, owner in (('project', cls.manager), ('external_project', cls.external_manager)):
            setattr(cls, name, create_project(project=Project(name=name, start_date=timezone.localdate(), estimated_hours=100), user=owner))

    def setUp(self):
        self.login(self.client, self.manager)
        self.member_client = Client()
        self.login(self.member_client, self.member)

    def assignment_data(self, **overrides):
        data = dict(user=self.member.pk, project=self.project.pk, role=self.role.pk)
        data.update(overrides)
        return data

    def add_member(self):
        response = self.client.post(reverse('assignments:create'), self.assignment_data())
        self.assertRedirects(response, reverse('assignments:list'), fetch_redirect_response=False)
        return Assignment.objects.get(user=self.member, project=self.project, role=self.role)

    def test_assignment_grants_project_access_in_existing_session(self):
        detail = reverse('projects:detail', args=[self.project.pk])
        self.assertEqual(self.member_client.get(detail).status_code, 404)
        assignment = self.add_member()
        response = self.member_client.get(detail)
        self.assertEqual(response.status_code, 200)
        self.assertIn(assignment, response.context['members'])
        self.assertFalse(response.context['can_manage_project'])
        response = self.member_client.get(reverse('projects:list'))
        self.assertEqual(response.status_code, 200)
        self.assertCountEqual(response.context['projects'], [self.project])

    def test_role_change_and_assignment_removal_revoke_access(self):
        assignment = self.add_member()
        detail = reverse('projects:detail', args=[self.project.pk])
        self.assertEqual(self.member_client.get(detail).status_code, 200)
        response = self.client.post(reverse('assignments:update', args=[assignment.pk]), self.assignment_data(role=self.other_role.pk))
        self.assertRedirects(response, reverse('assignments:list'), fetch_redirect_response=False)
        assignment.refresh_from_db()
        self.assertEqual(assignment.role_id, self.other_role.pk)
        self.assertEqual(assignment.user_id, self.member.pk)
        self.assertEqual(assignment.project_id, self.project.pk)
        response = self.member_client.get(detail)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['members'].get(pk=assignment.pk).role_id, self.other_role.pk)
        response = self.client.post(reverse('assignments:delete', args=[assignment.pk]))
        self.assertRedirects(response, reverse('assignments:list'), fetch_redirect_response=False)
        self.assertFalse(Assignment.objects.filter(pk=assignment.pk).exists())
        self.assertEqual(self.member_client.get(detail).status_code, 404)
        response = self.member_client.get(reverse('projects:list'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(list(response.context['projects']), [])
        self.assertTrue(Assignment.objects.filter(project=self.project, user=self.manager, role__code=Role.MANAGER_CODE).exists())

    def test_managers_cannot_cross_project_or_member_boundaries(self):
        assignment = self.add_member()
        external_client = Client()
        self.login(external_client, self.external_manager)
        count = Assignment.objects.count()
        for data, field in ((self.assignment_data(project=self.external_project.pk), 'project'),
                            (self.assignment_data(user=self.external_member.pk), 'user')):
            with self.subTest(field=field):
                response = self.client.post(reverse('assignments:create'), data)
                self.assertEqual(response.status_code, 200)
                self.assertIn(field, response.context['form'].errors)
        for action in ('update', 'delete'):
            with self.subTest(action=action):
                response = external_client.post(reverse(f'assignments:{action}', args=[assignment.pk]), self.assignment_data(role=self.other_role.pk))
                self.assertEqual(response.status_code, 404)
        self.assertEqual(external_client.get(reverse('projects:detail', args=[self.project.pk])).status_code, 404)
        self.assertEqual(self.member_client.get(reverse('projects:detail', args=[self.external_project.pk])).status_code, 404)
        assignment.refresh_from_db()
        self.assertEqual(assignment.role_id, self.role.pk)
        self.assertEqual(Assignment.objects.count(), count)


@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class TaskIntegrationTests(TestCase):
    PASSWORD = AccountIntegrationTests.PASSWORD
    login = AccountIntegrationTests.login

    @classmethod
    def setUpTestData(cls):
        AssignmentIntegrationTests.setUpTestData.__func__(cls)
        cls.other_member = User.objects.create_user(
            username='integration_other_member', email='other_member@example.com',
            password=cls.PASSWORD, account_type=User.AccountType.MEMBER,
            created_by=cls.manager)
        for member in (cls.member, cls.other_member):
            create_assignment(user=member, project=cls.project, role=cls.role)

    def setUp(self):
        self.login(self.client, self.manager)
        self.member_client = Client()
        self.login(self.member_client, self.member)

    def create_task(self, title, assignee=None):
        response = self.client.post(reverse('projects:task_create', args=[self.project.pk]), {
            'title': title, 'description': '', 'project': self.project.pk,
            'status': Task.Status.TODO, 'priority': Task.Priority.MEDIUM,
            'estimated_hours': 10, 'actual_hours': '', 'due_date': '',
            'assigned_to': (assignee or self.member).pk,
        })
        self.assertRedirects(response, reverse('projects:detail', args=[self.project.pk]), fetch_redirect_response=False)
        return Task.objects.get(project=self.project, title=title)

    def change_progress(self, task, status, hours=4):
        response = self.member_client.post(reverse('projects:task_progress', args=[self.project.pk, task.pk]), {
            'status': status, 'actual_hours': hours,
        })
        self.assertRedirects(response, reverse('projects:detail', args=[self.project.pk]), fetch_redirect_response=False)
        task.refresh_from_db()
        self.assertEqual(task.status, status)
        self.assertEqual(task.actual_hours, hours)

    def assert_progress(self, expected):
        self.project.refresh_from_db()
        self.assertEqual(self.project.progress, expected)
        response = self.member_client.get(reverse('projects:detail', args=[self.project.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['object'].progress, expected)

    def test_task_creation_and_completion_update_project(self):
        first = self.create_task('First integration task')
        second = self.create_task('Second integration task')
        self.assertEqual(first.assigned_to_id, self.member.pk)
        self.assertEqual(first.created_by_id, self.manager.pk)
        self.assertIsNone(first.started_at)
        self.assertIsNone(first.completed_at)
        self.assert_progress(0)
        self.change_progress(first, Task.Status.IN_PROGRESS)
        started = first.started_at
        self.assertIsNotNone(started)
        self.assertIsNone(first.completed_at)
        self.assert_progress(0)
        self.change_progress(first, Task.Status.DONE)
        self.assertEqual(first.started_at, started)
        self.assertGreaterEqual(first.completed_at, started)
        self.assert_progress(50)
        self.change_progress(second, Task.Status.DONE)
        self.assert_progress(100)

    def test_reopening_and_deleting_tasks_recalculate_progress(self):
        first = self.create_task('Reopened task')
        second = self.create_task('Remaining task')
        for task in (first, second):
            self.change_progress(task, Task.Status.DONE)
        self.assert_progress(100)
        started = first.started_at
        self.change_progress(first, Task.Status.IN_PROGRESS)
        self.assertEqual(first.started_at, started)
        self.assertIsNone(first.completed_at)
        self.assert_progress(50)
        for task, expected in ((first, 100), (second, 0)):
            pk = task.pk
            response = self.client.post(reverse('projects:task_delete', args=[self.project.pk, pk]))
            self.assertRedirects(response, reverse('projects:detail', args=[self.project.pk]), fetch_redirect_response=False)
            self.assertFalse(Task.objects.filter(pk=pk).exists())
            self.assert_progress(expected)

    def test_member_cannot_modify_another_members_task(self):
        task = self.create_task('Other member task', self.other_member)
        response = self.member_client.get(reverse('tasks:detail', args=[task.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context['can_update_progress'])
        for action in ('task_progress', 'task_update', 'task_delete'):
            with self.subTest(action=action):
                response = self.member_client.post(reverse('projects:' + action, args=[self.project.pk, task.pk]), {
                    'status': Task.Status.DONE, 'actual_hours': 9,
                })
                self.assertIn(response.status_code, (403, 404))
        task.refresh_from_db()
        self.assertEqual(task.status, Task.Status.TODO)
        self.assertIsNone(task.actual_hours)
        self.assertIsNone(task.completed_at)
        self.assertEqual(task.assigned_to_id, self.other_member.pk)
        self.assert_progress(0)



@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class MessagingIntegrationTests(TestCase):
    PASSWORD = AssignmentIntegrationTests.PASSWORD
    setUpTestData = classmethod(AssignmentIntegrationTests.setUpTestData.__func__)
    setUp = AssignmentIntegrationTests.setUp
    login = AssignmentIntegrationTests.login
    assignment_data = AssignmentIntegrationTests.assignment_data
    add_member = AssignmentIntegrationTests.add_member

    def chat_url(self, action, chat=None):
        kwargs = {'project_id': self.project.pk}
        if chat is not None:
            kwargs['pk'] = chat.pk
        return reverse(f'messaging:chat_{action}', kwargs=kwargs)

    def send(self, client, chat, content):
        url = self.chat_url('detail', chat)
        self.assertRedirects(client.post(url, {'content': content}), url,
                             fetch_redirect_response=False)
        return Message.objects.get(chat=chat, content=content.strip())

    def mark_read(self, client, chat, message):
        return client.post(self.chat_url('mark_as_read', chat),
                           {'message_ids': json.dumps([str(message.pk)])})

    def create_private(self):
        response = self.client.post(self.chat_url('create'), {
            'name': 'Integration private', 'participants': [self.member.pk]})
        chat = Chat.objects.get(project=self.project, is_private=True,
                                name='Integration private')
        self.assertRedirects(response, self.chat_url('detail', chat),
                             fetch_redirect_response=False)
        self.assertSetEqual(set(chat.participants.values_list('pk', flat=True)),
                            {self.manager.pk, self.member.pk})
        return chat

    def test_public_chat_membership_messages_and_read_receipts(self):
        chat = Chat.objects.get(project=self.project, is_private=False)
        listing = self.chat_url('list')
        detail = self.chat_url('detail', chat)
        self.assertEqual(self.member_client.get(detail).status_code, 404)
        message = self.send(self.client, chat, '  Welcome to the project  ')
        self.assertEqual(message.sender_id, self.manager.pk)
        self.add_member()
        response = self.member_client.get(listing)
        self.assertEqual(response.status_code, 200)
        self.assertIn(chat, response.context['public_chats'])
        self.assertEqual(response.context['total_unread_messages'], 1)
        response = self.member_client.get(detail)
        self.assertEqual(response.status_code, 200)
        self.assertIn(message, response.context['chat_messages'])
        self.assertFalse(MessageRead.objects.filter(message=message, user=self.member).exists())
        for _ in range(2):
            response = self.mark_read(self.member_client, chat, message)
            self.assertEqual(response.status_code, 200)
            self.assertTrue(response.json()['success'])
        self.assertEqual(MessageRead.objects.filter(message=message, user=self.member).count(), 1)
        reply = self.send(self.member_client, chat, 'Thank you')
        self.assertEqual(reply.sender_id, self.member.pk)
        self.assertEqual(self.member_client.get(listing).context['total_unread_messages'], 0)
        self.assertEqual(self.client.get(listing).context['total_unread_messages'], 1)

    def test_private_chat_isolated_from_other_project_members(self):
        self.add_member()
        other = User.objects.create_user(username='integration_other',
            email='integration_other@example.com', password=self.PASSWORD,
            account_type=User.AccountType.MEMBER, created_by=self.manager)
        response = self.client.post(reverse('assignments:create'), self.assignment_data(user=other.pk))
        self.assertRedirects(response, reverse('assignments:list'), fetch_redirect_response=False)
        other_client = Client()
        self.login(other_client, other)
        chat = self.create_private()
        message = self.send(self.client, chat, 'Private information')
        detail = self.chat_url('detail', chat)
        response = self.member_client.get(detail)
        self.assertEqual(response.status_code, 200)
        self.assertIn(message, response.context['chat_messages'])
        self.send(self.member_client, chat, 'Private reply')
        response = other_client.get(self.chat_url('list'))
        self.assertEqual(response.status_code, 200)
        self.assertNotIn(chat, response.context['private_chats'])
        self.assertEqual(response.context['total_unread_messages'], 0)
        self.assertEqual(other_client.get(detail).status_code, 404)
        self.assertEqual(other_client.post(detail, {'content': 'Forbidden'}).status_code, 404)
        self.assertEqual(self.mark_read(other_client, chat, message).status_code, 404)
        self.assertEqual(Message.objects.filter(chat=chat).count(), 2)
        self.assertFalse(MessageRead.objects.filter(message=message, user=other).exists())

    def test_assignment_removal_revokes_chat_access_in_existing_session(self):
        assignment = self.add_member()
        public = Chat.objects.get(project=self.project, is_private=False)
        private = self.create_private()
        messages = [(chat, self.send(self.client, chat, 'Before removal'))
                    for chat in (public, private)]
        for chat, message in messages:
            self.assertEqual(self.member_client.get(self.chat_url('detail', chat)).status_code, 200)
        response = self.client.post(reverse('assignments:delete', args=[assignment.pk]))
        self.assertRedirects(response, reverse('assignments:list'), fetch_redirect_response=False)
        self.assertFalse(Assignment.objects.filter(pk=assignment.pk).exists())
        self.assertEqual(self.member_client.session.get('_auth_user_id'), str(self.member.pk))
        self.assertEqual(self.member_client.get(self.chat_url('list')).status_code, 404)
        for chat, message in messages:
            with self.subTest(chat=chat.pk):
                detail = self.chat_url('detail', chat)
                self.assertEqual(self.member_client.get(detail).status_code, 404)
                self.assertEqual(self.member_client.post(detail, {'content': 'Forbidden'}).status_code, 404)
                self.assertEqual(self.mark_read(self.member_client, chat, message).status_code, 404)
                self.assertEqual(Message.objects.filter(chat=chat).count(), 1)
                self.assertFalse(MessageRead.objects.filter(message=message, user=self.member).exists())
                self.assertEqual(self.client.get(detail).status_code, 200)



@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class DashboardIntegrationTests(TestCase):
    PASSWORD = TaskIntegrationTests.PASSWORD
    login = TaskIntegrationTests.login
    setUpTestData = classmethod(TaskIntegrationTests.setUpTestData.__func__)
    setUp = TaskIntegrationTests.setUp
    create_task = TaskIntegrationTests.create_task
    change_progress = TaskIntegrationTests.change_progress

    def assert_dashboard_metrics(self, total, completed, pending, running, estimated, actual, progress):
        for client in (self.client, self.member_client):
            detail = client.get(reverse('projects:dashboard', args=[self.project.pk]))
            global_view = client.get(reverse('projects:global_dashboard'))
            self.assertEqual(detail.status_code, 200)
            self.assertEqual(global_view.status_code, 200)
            for key, expected in {
                'total_tasks': total, 'completed_tasks': completed,
                'pending_tasks': pending, 'in_progress_tasks': running,
                'total_estimated': estimated, 'total_actual': actual,
                'project_progress_width': progress,
                'hours_progress': round(actual / estimated * 100) if estimated else 0,
                'progress_data': [progress, 100 - progress],
                'tasks_by_status_data': [pending, running, 0, completed],
            }.items():
                self.assertEqual(detail.context[key], expected, key)
            for key, expected in {
                'total_tasks_global': total, 'completed_global': completed,
                'pending_global': pending, 'in_progress_global': running,
                'total_estimated_hours': estimated, 'total_actual_hours': actual,
                'portfolio_progress': [progress],
            }.items():
                self.assertEqual(global_view.context[key], expected, key)
            portfolio = global_view.context['portfolio']
            self.assertEqual(len(portfolio), 1)
            self.assertEqual(portfolio[0]['project'].pk, self.project.pk)
            self.assertEqual(portfolio[0]['progress'], progress)

    def test_dashboard_metrics_follow_task_creation_and_completion(self):
        self.assert_dashboard_metrics(0, 0, 0, 0, 0, 0, 0)
        first = self.create_task('Dashboard first task')
        second = self.create_task('Dashboard second task')
        self.assert_dashboard_metrics(2, 0, 2, 0, 20, 0, 0)
        self.change_progress(first, Task.Status.DONE, hours=6)
        self.change_progress(second, Task.Status.IN_PROGRESS, hours=2)
        self.assert_dashboard_metrics(2, 1, 0, 1, 20, 8, 50)
        self.change_progress(second, Task.Status.DONE, hours=10)
        self.assert_dashboard_metrics(2, 2, 0, 0, 20, 16, 100)

    def test_dashboard_metrics_follow_reopening_and_deletion(self):
        first = self.create_task('Dashboard reopened task')
        second = self.create_task('Dashboard retained task')
        self.change_progress(first, Task.Status.DONE, hours=8)
        self.change_progress(second, Task.Status.DONE, hours=12)
        self.assert_dashboard_metrics(2, 2, 0, 0, 20, 20, 100)
        self.change_progress(first, Task.Status.IN_PROGRESS, hours=9)
        self.assert_dashboard_metrics(2, 1, 0, 1, 20, 21, 50)
        for task, expected in ((first, (1, 1, 0, 0, 10, 12, 100)),
                               (second, (0, 0, 0, 0, 0, 0, 0))):
            response = self.client.post(reverse('projects:task_delete', args=[self.project.pk, task.pk]))
            self.assertRedirects(response, reverse('projects:detail', args=[self.project.pk]), fetch_redirect_response=False)
            self.assert_dashboard_metrics(*expected)

    def test_dashboard_metrics_are_scoped_to_accessible_projects(self):
        task = self.create_task('Dashboard restricted task')
        self.change_progress(task, Task.Status.DONE, hours=7)
        external_client = Client()
        self.login(external_client, self.external_manager)
        global_url = reverse('projects:global_dashboard')
        detail_url = reverse('projects:dashboard', args=[self.project.pk])
        response = external_client.get(global_url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual([row['project'].pk for row in response.context['portfolio']], [self.external_project.pk])
        self.assertEqual(response.context['total_tasks_global'], 0)
        self.assertEqual(response.context['total_actual_hours'], 0)
        self.assertEqual(external_client.get(detail_url).status_code, 404)
        self.assertEqual(self.member_client.get(reverse('projects:dashboard', args=[self.external_project.pk])).status_code, 404)
        self.assert_dashboard_metrics(1, 1, 0, 0, 10, 7, 100)



@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class ProjectLifecycleIntegrationTests(TestCase):
    PASSWORD = AccountIntegrationTests.PASSWORD
    account_data = AccountIntegrationTests.account_data
    login = AccountIntegrationTests.login
    register_manager = AccountIntegrationTests.register_manager
    project_data = AccountIntegrationTests.project_data
    create_project = AccountIntegrationTests.create_project
    assignment_data = AssignmentIntegrationTests.assignment_data
    add_member = AssignmentIntegrationTests.add_member
    create_task = TaskIntegrationTests.create_task
    change_progress = TaskIntegrationTests.change_progress
    chat_url = MessagingIntegrationTests.chat_url
    send = MessagingIntegrationTests.send
    mark_read = MessagingIntegrationTests.mark_read
    create_private = MessagingIntegrationTests.create_private
    assert_dashboard_metrics = DashboardIntegrationTests.assert_dashboard_metrics

    def test_complete_project_lifecycle(self):
        self.role = Role.objects.create(code='E2E_DEV', name='E2E Developer', is_active=True)
        self.manager = self.register_manager()
        self.project = self.create_project(self.manager)
        project_id = self.project.pk
        self.assertTrue(Assignment.objects.filter(project=self.project, user=self.manager,
                                                 role__code=Role.MANAGER_CODE).exists())
        public = Chat.objects.get(project=self.project, is_private=False)
        self.assertFalse(public.participants.exists())
        members = []
        for username in ('e2e_member_one', 'e2e_member_two'):
            response = self.client.post(reverse('users:create'), self.account_data(username))
            self.assertRedirects(response, reverse('users:list'), fetch_redirect_response=False)
            member = User.objects.get(username=username, created_by=self.manager)
            self.assertEqual(member.account_type, User.AccountType.MEMBER)
            client = Client()
            self.login(client, member)
            self.assertEqual(client.get(reverse('projects:detail', args=[project_id])).status_code, 404)
            self.member = member
            self.add_member()
            self.assertEqual(client.get(reverse('projects:detail', args=[project_id])).status_code, 200)
            members.append((member, client))
        self.member, self.member_client = members[0]
        first = self.create_task('E2E implementation')
        second = self.create_task('E2E review', assignee=members[1][0])
        self.assertEqual(first.assigned_to_id, self.member.pk)
        self.assertEqual(second.assigned_to_id, members[1][0].pk)
        public_message = self.send(self.client, public, 'E2E project announcement')
        private = self.create_private()
        private_message = self.send(self.client, private, 'E2E implementation discussion')
        for chat, message in ((public, public_message), (private, private_message)):
            response = self.member_client.get(self.chat_url('detail', chat))
            self.assertEqual(response.status_code, 200)
            self.assertIn(message, response.context['chat_messages'])
            response = self.mark_read(self.member_client, chat, message)
            self.assertEqual(response.status_code, 200)
            self.assertTrue(response.json()['success'])
            self.assertTrue(MessageRead.objects.filter(message=message, user=self.member).exists())
        self.assertEqual(members[1][1].get(self.chat_url('detail', private)).status_code, 404)
        self.send(self.member_client, private, 'E2E implementation confirmed')
        self.change_progress(first, Task.Status.IN_PROGRESS, hours=2)
        self.change_progress(first, Task.Status.DONE, hours=8)
        self.project.refresh_from_db()
        self.assertEqual(self.project.progress, 50)
        self.member, self.member_client = members[1]
        self.change_progress(second, Task.Status.DONE, hours=6)
        self.project.refresh_from_db()
        self.assertEqual(self.project.progress, 100)
        self.assert_dashboard_metrics(2, 2, 0, 0, 20, 14, 100)
        chat_ids = list(Chat.objects.filter(project_id=project_id).values_list('pk', flat=True))
        message_ids = list(Message.objects.filter(chat_id__in=chat_ids).values_list('pk', flat=True))
        self.assertEqual(len(chat_ids), 2)
        self.assertEqual(len(message_ids), 3)
        self.assertEqual(MessageRead.objects.filter(message_id__in=message_ids).count(), 2)
        response = self.client.post(reverse('projects:delete', args=[project_id]))
        self.assertRedirects(response, reverse('projects:list'), fetch_redirect_response=False)
        self.assertFalse(Project.objects.filter(pk=project_id).exists())
        self.assertFalse(Assignment.objects.filter(project_id=project_id).exists())
        self.assertFalse(Task.objects.filter(project_id=project_id).exists())
        self.assertFalse(Chat.objects.filter(pk__in=chat_ids).exists())
        self.assertFalse(Message.objects.filter(pk__in=message_ids).exists())
        self.assertFalse(MessageRead.objects.filter(message_id__in=message_ids).exists())
        self.assertEqual(User.objects.filter(pk__in=[self.manager.pk, *[m.pk for m, _ in members]]).count(), 3)
        self.assertTrue(Role.objects.filter(pk=self.role.pk).exists())
        self.assertTrue(Role.objects.filter(code=Role.MANAGER_CODE).exists())
        for client in (self.client, *[c for _, c in members]):
            self.assertEqual(client.get(reverse('projects:detail', args=[project_id])).status_code, 404)
            self.assertEqual(client.get(reverse('projects:list')).status_code, 200)
            dashboard = client.get(reverse('projects:global_dashboard'))
            self.assertEqual(dashboard.status_code, 200)
            self.assertEqual(dashboard.context['total_tasks_global'], 0)
            self.assertEqual(list(dashboard.context['portfolio']), [])



@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class SessionRevocationHTTPTests(TestCase):
    PASSWORD = TaskIntegrationTests.PASSWORD
    NEW_PASSWORD = 'ReplacementSecurePassword456!'
    setUpTestData = classmethod(TaskIntegrationTests.setUpTestData.__func__)
    setUp = TaskIntegrationTests.setUp
    login = TaskIntegrationTests.login
    create_task = TaskIntegrationTests.create_task

    def prepare_sessions(self):
        self.task = self.create_task('Session security task')
        self.chat = Chat.objects.get(project=self.project, is_private=False)
        self.second_client = Client()
        self.login(self.second_client, self.member)
        self.protected_urls = [
            reverse('users:user-dashboard'),
            reverse('projects:detail', args=[self.project.pk]),
            reverse('tasks:detail', args=[self.task.pk]),
            reverse('messaging:chat_detail', kwargs={'project_id': self.project.pk, 'pk': self.chat.pk}),
        ]
        for client in (self.member_client, self.second_client):
            for url in self.protected_urls:
                self.assertEqual(client.get(url).status_code, 200)
        self.assertNotEqual(self.member_client.session.session_key,
                            self.second_client.session.session_key)

    def set_status(self, action):
        response = self.client.post(reverse('users:update-status', args=[self.member.pk]), {'action': action})
        self.assertRedirects(response, reverse('users:list'), fetch_redirect_response=False)
        self.member.refresh_from_db()
        self.assertEqual(self.member.is_active, action == 'activate')

    def assert_login_redirect(self, response):
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url.split('?')[0], reverse('users:login'))

    def assert_revoked(self):
        for client in (self.member_client, self.second_client):
            with self.subTest(session=client.session.session_key):
                self.assert_login_redirect(client.post(
                    reverse('projects:task_progress', args=[self.project.pk, self.task.pk]),
                    {'status': Task.Status.DONE, 'actual_hours': 4}))
                self.assert_login_redirect(client.post(self.protected_urls[-1], {'content': 'Revoked session message'}))
                for url in self.protected_urls:
                    self.assert_login_redirect(client.get(url))
        self.task.refresh_from_db()
        self.project.refresh_from_db()
        self.assertEqual(self.task.status, Task.Status.TODO)
        self.assertEqual(self.project.progress, 0)
        self.assertFalse(Message.objects.filter(chat=self.chat, content='Revoked session message').exists())

    def assert_fresh_login(self, password):
        fresh = Client()
        response = fresh.post(reverse('users:login'), {'username': self.member.username, 'password': password})
        self.assertRedirects(response, reverse('projects:list'), fetch_redirect_response=False)
        self.assertEqual(fresh.session['_auth_user_id'], str(self.member.pk))
        for url in self.protected_urls:
            self.assertEqual(fresh.get(url).status_code, 200)

    def test_deactivation_revokes_http_access_and_writes(self):
        self.prepare_sessions()
        self.set_status('deactivate')
        self.assert_revoked()
        fresh = Client()
        fresh.post(reverse('users:login'), {'username': self.member.username, 'password': self.PASSWORD})
        self.assertNotIn('_auth_user_id', fresh.session)
        self.assertEqual(self.client.get(self.protected_urls[1]).status_code, 200)

    def test_reactivation_does_not_restore_unused_http_sessions(self):
        self.prepare_sessions()
        self.set_status('deactivate')
        self.set_status('activate')
        self.assert_revoked()
        self.assert_fresh_login(self.PASSWORD)

    def test_manager_password_change_revokes_http_sessions(self):
        self.prepare_sessions()
        response = self.client.post(reverse('users:update-password', args=[self.member.pk]), {
            'new_password1': self.NEW_PASSWORD, 'new_password2': self.NEW_PASSWORD})
        self.assertRedirects(response, reverse('users:list'), fetch_redirect_response=False)
        self.member.refresh_from_db()
        self.assertTrue(self.member.check_password(self.NEW_PASSWORD))
        self.assert_revoked()
        fresh = Client()
        fresh.post(reverse('users:login'), {'username': self.member.username, 'password': self.PASSWORD})
        self.assertNotIn('_auth_user_id', fresh.session)
        self.assert_fresh_login(self.NEW_PASSWORD)
