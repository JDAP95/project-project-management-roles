"""Controlled showcase data generation for JDPROTEAM."""
from datetime import timedelta
from django.conf import settings
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import transaction
from django.utils import timezone
from users.models import User
from roles.models import Role
from projects.models import Project
from projects.services import create_project
from assignments.services import create_assignment
from tasks.models import Task
from tasks.services import persist_task
from messaging.models import Chat
from messaging.services import create_private_chat, send_message, mark_message_as_read
from . import seed_demo
from getpass import getpass
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError

PREFIX = 'jd_showcase_'
TEAMS = (
    ('software', ('E-commerce platform', 'Enterprise CRM', 'Legacy migration'), ('Requirements', 'Architecture', 'Database', 'API', 'Frontend', 'Authentication', 'Integration', 'Testing', 'Documentation', 'Release')),
    ('marketing', ('Launch campaign', 'SEO strategy', 'Brand redesign'), ('Research', 'Audience analysis', 'Strategy', 'Copywriting', 'Visual assets', 'Landing page', 'Analytics', 'Review', 'Campaign setup', 'Reporting')),
    ('infra', ('CI/CD automation', 'Cloud migration', 'Infrastructure modernization'), ('Inventory', 'Architecture', 'Provisioning', 'Networking', 'Security', 'Automation', 'Monitoring', 'Testing', 'Documentation', 'Rollout')),
)
# completed, in progress, blocked, elapsed days, remaining days, actual hours
SCENARIOS = (
    ('Healthy', 8, 1, 0, 30, 20, 65),
    ('At risk', 4, 3, 1, 40, 5, 75),
    ('Critical', 2, 2, 4, 60, -10, 120),
)

class Command(seed_demo.Command):
    help = 'Creates three independent showcase teams and nine projects.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--allow-production',
            action='store_true',
            help='Explicitly authorize showcase generation in production.',
        )
        parser.add_argument(
            '--repair-existing',
            action='store_true',
            help='Populate missing showcase dashboard indicators.',
        )

    def handle(self, *args, **options):
        if options.get('repair_existing'):
            if not settings.DEBUG:
                raise CommandError(
                    'Showcase repair is only available in development.'
                )

            with transaction.atomic():
                self.populate_dashboard_indicators()
                call_command('audit_integrity')

            self.stdout.write(
                self.style.SUCCESS(
                    'Showcase dashboard indicators updated.'
                )
            )
            return

        if not settings.DEBUG and not options.get('allow_production'):
            raise CommandError(
                'Production showcase generation requires --allow-production.'
            )

        password = getpass('Showcase account password: ')

        try:
            validate_password(password)
        except ValidationError as error:
            raise CommandError(' '.join(error.messages)) from None

        with transaction.atomic():
            self.ensure_available_namespace()
            self.create_demo_data(password)

        self.stdout.write(
            self.style.SUCCESS('Showcase data generated successfully.')
        )

    def ensure_showcase_roles(self):
        roles = []

        for code, name in (
            ('ANALYST', 'Analyst'),
            ('DESIGNER', 'Designer'),
            ('DEVELOPER', 'Developer'),
            ('TESTER', 'Tester'),
        ):
            role = Role.objects.filter(code=code).first()

            if role is None:
                role = Role(
                    code=code,
                    name=name,
                    description=f'{name} role',
                    is_active=True,
                )
                role.full_clean()
                role.save(force_insert=True)

            elif not role.is_active:
                raise CommandError(f'Role {code} is inactive.')

            roles.append(role)

        return roles

    def populate_dashboard_indicators(self):
        today = timezone.localdate()
        for team_index, (team, names, _) in enumerate(TEAMS):
            manager = User.objects.get(username=f'{PREFIX}{team}_manager')
            members = list(User.objects.filter(
                username__startswith=f'{PREFIX}{team}_member_',
                created_by=manager,
                account_type=User.AccountType.MEMBER,
            ).order_by('username'))
            if not members:
                raise CommandError(f'No showcase members for {team}.')
            # Synthetic demonstration scores, not measured performance.
            for i, user in enumerate([manager, *members]):
                if user.productivity_score == 0:
                    user.productivity_score = 90 - team_index * 10 - (i % 5) * 4
                    user.full_clean()
                    user.save(update_fields=['productivity_score'])
            for name, scenario in zip(names, SCENARIOS):
                label = scenario[0]
                project = Project.objects.get(
                    name=f'{PREFIX}{name}', created_by=manager,
                    description=f'{label} showcase: {name}',
                )
                tasks = project.tasks.exclude(status=Task.Status.DONE).filter(
                    due_date__isnull=True, description=f'{name}: {label}',
                    created_by=manager,
                ).order_by('pk')
                for task in tasks:
                    task.due_date = (today - timedelta(days=3)
                                     if label == 'Critical'
                                     else today + timedelta(days=7 if label == 'At risk' else 14))
                    persist_task(task, update_fields=['due_date'])

    def ensure_available_namespace(self):
        if User.objects.filter(username__startswith=PREFIX).exists() or Project.objects.filter(name__startswith=PREFIX).exists():
            raise CommandError('Showcase already exists; no records modified.')

    def create_demo_data(self, password):
        roles = self.ensure_showcase_roles()
        today = timezone.localdate()
        # Reuse the existing validated user factory with a separate namespace.
        original = seed_demo.PREFIX
        seed_demo.PREFIX = PREFIX
        try:
            for team, names, titles in TEAMS:
                manager = self.create_user(username=f'{team}_manager', password=password, account_type=User.AccountType.MANAGER)
                members = [self.create_user(username=f'{team}_member_{i:02d}', password=password, account_type=User.AccountType.MEMBER, created_by=manager) for i, role in enumerate(roles, 1)]
                for member, role in zip(members, roles):
                    self.stdout.write(f'{member.username}: {role.name}')
                self.stdout.write(f'Manager: {manager.username}')
                for name, scenario in zip(names, SCENARIOS):
                    label, done, running, blocked, elapsed, remaining, actual = scenario
                    start = today - timedelta(days=elapsed)
                    end = today + timedelta(days=remaining)
                    project = create_project(project=Project(name=f'{PREFIX}{name}', description=f'{label} showcase: {name}', start_date=start, end_date=end, estimated_hours=100, actual_hours=actual), user=manager)
                    for member, role in zip(members, roles):
                        create_assignment(user=member, project=project, role=role)
                    count = max(10, len(members))
                    # Ten baseline tasks give 80%, 40%, 20%; extra roles get tasks too.
                    done_n = round(count * done / 10)
                    running_n = round(count * running / 10)
                    blocked_n = min(round(count * blocked / 10), count-done_n-running_n)
                    active_n = done_n + running_n + blocked_n
                    for i in range(count):
                        status = (Task.Status.DONE if i < done_n else Task.Status.IN_PROGRESS if i < done_n+running_n else Task.Status.BLOCKED if i < active_n else Task.Status.TODO)
                        estimated = 100 // count + (i < 100 % count)
                        hours = (actual // active_n + (i < actual % active_n)) if i < active_n else 0
                        task = persist_task(Task(title=f'{titles[i % len(titles)]} - {i+1}', description=f'{name}: {label}', project=project, created_by=manager, assigned_to=members[i % len(members)], estimated_hours=estimated, status=Task.Status.TODO))
                        if status != Task.Status.TODO:
                            task.status = status
                            task.actual_hours = hours
                            persist_task(task, update_fields=['status', 'actual_hours'])
                    public = Chat.objects.get(project=project, is_private=False)
                    private = create_private_chat(user=manager, project=project, participants=[members[0]], name='Project coordination')
                    for chat in (public, private):
                        for i, content in enumerate((f'{name}: weekly review.', f'Current assessment: {label}.', 'Please review outstanding tasks.', 'Next steps agreed; update progress after review.')):
                            sender, reader = (manager, members[0]) if i % 2 == 0 else (members[0], manager)
                            message = send_message(user=sender, chat=chat, content=content)
                            if i < 2:
                                mark_message_as_read(user=reader, message=message)
            self.populate_dashboard_indicators()
            call_command('audit_integrity')
        finally:
            seed_demo.PREFIX = original
