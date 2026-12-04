from getpass import getpass

from django.conf import settings
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.db.models import Q

from users.models import User
from roles.models import Role
from projects.models import Project
from assignments.models import Assignment
from tasks.models import Task
from messaging.models import Chat, Message, MessageRead

from .seed_demo import PREFIX
from .seed_demo import Command as SeedDemoCommand


class Command(BaseCommand):

    help = "Safely removes or regenerates JDPROTEAM demo data."

    # ======================================================
    # COMMAND ARGUMENTS
    # ======================================================

    def add_arguments(self, parser):

        parser.add_argument(
            "--confirm",
            action="store_true",
        )

        parser.add_argument(
            "--regenerate",
            action="store_true",
        )

    # ======================================================
    # COMMAND EXECUTION
    # ======================================================

    def handle(self, *args, **options):

        if not settings.DEBUG:

            raise CommandError(
                "Demo reset is only available in development."
            )

        if connection.vendor != "sqlite":

            raise CommandError(
                "Demo reset currently requires SQLite."
            )

        confirm = options["confirm"]
        regenerate = options["regenerate"]

        if regenerate and not confirm:

            raise CommandError(
                "--regenerate requires --confirm."
            )

        password = None

        if regenerate:

            password = getpass("Demo account password: ")

            try:

                validate_password(password)

            except ValidationError as error:

                raise CommandError(
                    " ".join(error.messages)
                ) from None

        with transaction.atomic():

            datasets = self.get_demo_datasets()

            self.validate_dependencies(datasets)

            self.show_summary(datasets)

            if not confirm:

                self.stdout.write(
                    self.style.WARNING(
                        "Dry run completed. No records modified."
                    )
                )

                return

            self.delete_demo_data(datasets)

            if regenerate:

                generator = SeedDemoCommand()

                generator.ensure_available_namespace()

                generator.create_demo_data(password)

            call_command("audit_integrity")

        self.stdout.write(
            self.style.SUCCESS(
                "Demo data regenerated successfully."
                if regenerate
                else "Demo data removed successfully."
            )
        )

    # ======================================================
    # DEMO DATA SELECTION
    # ======================================================

    def get_demo_datasets(self):

        usernames = [
            f"{PREFIX}admin",
            f"{PREFIX}manager_1",
            f"{PREFIX}manager_2",
        ]

        usernames.extend(
            f"{PREFIX}team_{team}_member_{member}"
            for team in range(1, 3)
            for member in range(1, 5)
        )

        project_names = [
            f"{PREFIX}project_{team}_{project}"
            for team in range(1, 3)
            for project in range(1, 3)
        ]

        role_codes = [
            f"{PREFIX.upper()}{code}"
            for code in (
                "DEVELOPER",
                "DESIGNER",
                "TESTER",
                "ANALYST",
            )
        ]

        users = User.objects.filter(
            username__in=usernames,
        )

        projects = Project.objects.filter(
            name__in=project_names,
        )

        roles = Role.objects.filter(
            code__in=role_codes,
        )

        assignments = Assignment.objects.filter(
            project__in=projects,
        )

        tasks = Task.objects.filter(
            project__in=projects,
        )

        chats = Chat.objects.filter(
            project__in=projects,
        )

        messages = Message.objects.filter(
            chat__in=chats,
        )

        reads = MessageRead.objects.filter(
            message__in=messages,
        )

        return {
            "users": users,
            "projects": projects,
            "roles": roles,
            "assignments": assignments,
            "tasks": tasks,
            "chats": chats,
            "messages": messages,
            "reads": reads,
        }

    # ======================================================
    # DEPENDENCY PROTECTION
    # ======================================================

    def reject_if_exists(self, queryset, description):

        if queryset.exists():

            raise CommandError(
                f"Unsafe demo reset: {description}"
            )

    def validate_dependencies(self, datasets):

        users = datasets["users"]
        projects = datasets["projects"]
        roles = datasets["roles"]
        assignments = datasets["assignments"]
        tasks = datasets["tasks"]
        chats = datasets["chats"]
        messages = datasets["messages"]
        reads = datasets["reads"]

        # Reject unexpected records in the reserved namespace.

        self.reject_if_exists(
            User.objects.filter(
                username__startswith=PREFIX,
            ).exclude(pk__in=users),
            "Unexpected demo usernames.",
        )

        self.reject_if_exists(
            Project.objects.filter(
                name__startswith=PREFIX,
            ).exclude(pk__in=projects),
            "Unexpected demo project names.",
        )

        self.reject_if_exists(
            Role.objects.filter(
                code__startswith=PREFIX.upper(),
            ).exclude(pk__in=roles),
            "Unexpected demo role codes.",
        )

        # Validate demo account identity.

        for user in users:

            if user.email != f"{user.username}@example.com":

                raise CommandError(
                    "Unexpected demo account email."
                )

        # Real users created by demo accounts.

        self.reject_if_exists(
            User.objects.filter(
                created_by__in=users,
            ).exclude(pk__in=users),
            "Non-demo users depend on demo accounts.",
        )

        # Demo users created by real accounts.

        self.reject_if_exists(
            users.filter(
                created_by__isnull=False,
            ).exclude(created_by__in=users),
            "Demo accounts depend on non-demo creators.",
        )

        # Project ownership.

        self.reject_if_exists(
            Project.objects.filter(
                created_by__in=users,
            ).exclude(pk__in=projects),
            "Demo accounts own non-demo projects.",
        )

        self.reject_if_exists(
            projects.exclude(created_by__in=users),
            "Demo projects have non-demo owners.",
        )

        # Assignment dependencies.

        self.reject_if_exists(
            Assignment.objects.filter(
                Q(user__in=users) | Q(role__in=roles),
            ).exclude(pk__in=assignments),
            "Demo accounts or roles have external assignments.",
        )

        self.reject_if_exists(
            assignments.exclude(user__in=users),
            "Non-demo users belong to demo projects.",
        )

        self.reject_if_exists(
            assignments.exclude(
                Q(role__in=roles)
                | Q(role__code=Role.MANAGER_CODE)
            ),
            "Demo projects use non-demo roles.",
        )

        # Task dependencies.

        self.reject_if_exists(
            Task.objects.filter(
                Q(created_by__in=users)
                | Q(assigned_to__in=users),
            ).exclude(pk__in=tasks),
            "Demo accounts are linked to external tasks.",
        )

        self.reject_if_exists(
            tasks.filter(
                created_by__isnull=False,
            ).exclude(created_by__in=users),
            "Demo tasks have non-demo creators.",
        )

        self.reject_if_exists(
            tasks.filter(
                assigned_to__isnull=False,
            ).exclude(assigned_to__in=users),
            "Demo tasks have non-demo assignees.",
        )

        # Chat participation.

        self.reject_if_exists(
            Chat.objects.filter(
                participants__in=users,
            ).exclude(pk__in=chats),
            "Demo accounts participate in external chats.",
        )

        self.reject_if_exists(
            chats.filter(
                participants__isnull=False,
            ).exclude(
                pk__in=chats.exclude(
                    participants__in=users,
                ),
            ).filter(
                participants__in=User.objects.exclude(
                    pk__in=users,
                ),
            ),
            "Demo chats contain external participants.",
        )

        self.reject_if_exists(
            chats.filter(
                participants__in=User.objects.exclude(
                    pk__in=users,
                ),
            ),
            "Non-demo participants belong to demo chats.",
        )

        # Message dependencies.

        self.reject_if_exists(
            Message.objects.filter(
                sender__in=users,
            ).exclude(pk__in=messages),
            "Demo accounts sent external messages.",
        )

        self.reject_if_exists(
            messages.exclude(sender__in=users),
            "Non-demo accounts sent demo messages.",
        )

        # Read receipt dependencies.

        self.reject_if_exists(
            MessageRead.objects.filter(
                user__in=users,
            ).exclude(pk__in=reads),
            "Demo accounts read external messages.",
        )

        self.reject_if_exists(
            reads.exclude(user__in=users),
            "Non-demo accounts read demo messages.",
        )

    # ======================================================
    # SUMMARY
    # ======================================================

    def show_summary(self, datasets):

        self.stdout.write("\nDEMO DATA SUMMARY")

        total = 0

        for name, queryset in datasets.items():

            count = queryset.count()

            total += count

            self.stdout.write(
                f"{name}: {count}"
            )

        self.stdout.write(
            f"Total: {total}"
        )

    # ======================================================
    # CONTROLLED DELETION
    # ======================================================

    def delete_demo_data(self, datasets):

        datasets["reads"].delete()

        datasets["messages"].delete()

        datasets["chats"].delete()

        datasets["tasks"].delete()

        datasets["assignments"].delete()

        datasets["projects"].delete()

        datasets["roles"].delete()

        datasets["users"].filter(
            created_by__isnull=False,
        ).delete()

        datasets["users"].delete()

        SeedDemoCommand().ensure_available_namespace()