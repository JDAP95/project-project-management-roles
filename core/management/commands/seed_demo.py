from getpass import getpass
from django.conf import settings

from django.contrib.auth.password_validation import validate_password
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from users.models import User
from users.services import change_user_status

from roles.models import Role
from projects.models import Project
from projects.services import create_project

from assignments.services import create_assignment

from tasks.models import Task
from tasks.services import persist_task

from messaging.models import Chat

from messaging.services import (
    create_private_chat,
    send_message,
    mark_message_as_read,
)

from django.core.exceptions import ValidationError


PREFIX = "jd_demo_"


class Command(BaseCommand):

    help = "Creates representative JDPROTEAM demonstration data."

    def handle(self, *args, **options):
        if not settings.DEBUG:

            raise CommandError(
                "Demo generation is only available in development."
            )

        password = getpass("Demo account password: ")

        try:

            validate_password(password)

        except ValidationError as error:

            raise CommandError(
                " ".join(error.messages)
            ) from None

        with transaction.atomic():

            self.ensure_available_namespace()

            self.create_demo_data(password)

        self.stdout.write(
            self.style.SUCCESS(
                "Demo data generated successfully."
            )
        )

    # ======================================================
    # NAMESPACE PROTECTION
    # ======================================================

    def ensure_available_namespace(self):

        if (
            User.objects.filter(
                username__startswith=PREFIX,
            ).exists()
            or Project.objects.filter(
                name__startswith=PREFIX,
            ).exists()
            or Role.objects.filter(
                code__startswith=PREFIX.upper(),
            ).exists()
        ):

            raise CommandError(
                "Demo data already exists. "
                "No records have been modified."
            )

    # ======================================================
    # USER CREATION
    # ======================================================

    def create_user(
        self,
        *,
        username,
        password,
        account_type,
        created_by=None,
        superuser=False,
    ):

        username = f"{PREFIX}{username}"

        user = User(
            username=username,
            email=f"{username}@example.com",
            account_type=account_type,
            created_by=created_by,
            is_active=True,
            is_staff=superuser,
            is_superuser=superuser,
        )

        user.set_password(password)

        user.full_clean()

        user.save(force_insert=True)

        return user

    # ======================================================
    # ROLE CREATION
    # ======================================================

    def create_roles(self):

        roles = []

        for code, name in (
            ("DEVELOPER", "Developer"),
            ("DESIGNER", "Designer"),
            ("TESTER", "Tester"),
            ("ANALYST", "Analyst"),
        ):

            role = Role(
                code=f"{PREFIX.upper()}{code}",
                name=f"Demo {name}",
                description=f"Demonstration {name} role",
                is_active=True,
            )

            role.full_clean()

            role.save(force_insert=True)

            roles.append(role)

        return roles

    # ======================================================
    # DEMONSTRATION DATA
    # ======================================================

    def create_demo_data(self, password):

        roles = self.create_roles()

        self.create_user(
            username="admin",
            password=password,
            account_type=User.AccountType.MANAGER,
            superuser=True,
        )

        for team_index in range(1, 3):

            manager = self.create_user(
                username=f"manager_{team_index}",
                password=password,
                account_type=User.AccountType.MANAGER,
            )

            members = []

            for member_index in range(1, 5):

                member = self.create_user(
                    username=(
                        f"team_{team_index}_member_{member_index}"
                    ),
                    password=password,
                    account_type=User.AccountType.MEMBER,
                    created_by=manager,
                )

                members.append(member)

            change_user_status(
                actor=manager,
                user_id=members[3].pk,
                is_active=False,
            )

            for project_index in range(1, 3):

                project = create_project(
                    project=Project(
                        name=(
                            f"{PREFIX}project_"
                            f"{team_index}_{project_index}"
                        ),
                        description=(
                            "Representative demonstration project."
                        ),
                        start_date=timezone.localdate(),
                        estimated_hours=100,
                    ),
                    user=manager,
                )

                for index, member in enumerate(members[:3]):

                    create_assignment(
                        user=member,
                        project=project,
                        role=roles[
                            (index + project_index - 1) % len(roles)
                        ],
                    )

                self.create_tasks(
                    project,
                    manager,
                    members[:3],
                )

                self.create_conversations(
                    project,
                    manager,
                    members[:3],
                )

    # ======================================================
    # TASK CREATION
    # ======================================================

    def create_tasks(self, project, manager, members):

        definitions = (
            ("Requirements analysis", Task.Status.TODO),
            ("Interface design", Task.Status.TODO),
            ("Backend development", Task.Status.IN_PROGRESS),
            ("Frontend development", Task.Status.IN_PROGRESS),
            ("Integration testing", Task.Status.DONE),
            ("Technical documentation", Task.Status.DONE),
        )

        for index, (title, status) in enumerate(definitions):

            task = Task(
                title=title,
                description=f"Demo task: {title}",
                project=project,
                created_by=manager,
                assigned_to=members[index % len(members)],
                estimated_hours=10,
                status=Task.Status.TODO,
            )

            task = persist_task(task)

            if status != Task.Status.TODO:

                task.status = status

                task.actual_hours = (
                    10 if status == Task.Status.DONE else 4
                )

                persist_task(
                    task,
                    update_fields=[
                        "status",
                        "actual_hours",
                    ],
                )

    # ======================================================
    # MESSAGING
    # ======================================================

    def create_conversations(self, project, manager, members):

        public_chat = Chat.objects.get(
            project=project,
            is_private=False,
        )

        private_chat = create_private_chat(
            user=manager,
            project=project,
            participants=[members[0]],
            name="Technical coordination",
        )

        for chat in (public_chat, private_chat):

            for index in range(4):

                sender = (
                    manager if index % 2 == 0 else members[0]
                )

                reader = (
                    members[0] if index % 2 == 0 else manager
                )

                message = send_message(
                    user=sender,
                    chat=chat,
                    content=f"Demonstration message {index + 1}",
                )

                if index < 2:

                    mark_message_as_read(
                        user=reader,
                        message=message,
                    )