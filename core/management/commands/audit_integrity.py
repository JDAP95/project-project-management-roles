import re

from django.db.models import CheckConstraint
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.db.models import Count, F
from django.db.migrations.executor import MigrationExecutor

from users.models import User
from roles.models import Role
from projects.models import Project
from assignments.models import Assignment
from tasks.models import Task
from messaging.models import Chat, Message, MessageRead


AUDITED_MODELS = (
    User,
    Role,
    Project,
    Assignment,
    Task,
    Chat,
    Message,
    MessageRead,
)


class Command(BaseCommand):

    help = "Audits database constraints and business data integrity."

    def handle(self, *args, **options):

        self.passed = 0
        self.failed = 0

        with transaction.atomic():

            self.audit_migrations()
            self.audit_database()
            self.audit_constraints()
            self.audit_users()
            self.audit_roles()
            self.audit_projects()
            self.audit_assignments()
            self.audit_tasks()
            self.audit_messaging()

        self.stdout.write("\n" + "=" * 60)

        self.stdout.write(
            f"Passed: {self.passed}"
        )

        self.stdout.write(
            f"Failed: {self.failed}"
        )

        self.stdout.write(
            f"Total: {self.passed + self.failed}"
        )

        if self.failed:

            raise CommandError(
                "Database integrity audit failed."
            )

        self.stdout.write(
            self.style.SUCCESS(
                "Database integrity audit completed successfully."
            )
        )

    # ======================================================
    # REPORTING
    # ======================================================

    def verify(self, condition, description):

        if condition:

            self.passed += 1

            self.stdout.write(
                self.style.SUCCESS(
                    f"[PASS] {description}"
                )
            )

        else:

            self.failed += 1

            self.stdout.write(
                self.style.ERROR(
                    f"[FAIL] {description}"
                )
            )

    def verify_empty(self, queryset, description):

        invalid_count = queryset.count()

        self.verify(
            invalid_count == 0,
            f"{description} (invalid: {invalid_count})",
        )

    # ======================================================
    # MIGRATIONS
    # ======================================================

    def audit_migrations(self):

        self.stdout.write("\nMIGRATIONS")

        executor = MigrationExecutor(connection)

        plan = executor.migration_plan(
            executor.loader.graph.leaf_nodes()
        )

        self.verify(
            not plan,
            "No pending migrations",
        )

    # ======================================================
    # DATABASE ENGINE
    # ======================================================

    def audit_database(self):

        self.stdout.write("\nDATABASE")

        if connection.vendor == "sqlite":

            with connection.cursor() as cursor:

                cursor.execute(
                    "PRAGMA integrity_check"
                )

                self.verify(
                    cursor.fetchall() == [("ok",)],
                    "SQLite structural integrity",
                )

                cursor.execute(
                    "PRAGMA foreign_keys"
                )

                self.verify(
                    cursor.fetchone() == (1,),
                    "Foreign key enforcement enabled",
                )

                cursor.execute(
                    "PRAGMA foreign_key_check"
                )

                self.verify(
                    not cursor.fetchall(),
                    "No broken foreign key references",
                )

        else:

            self.stdout.write(
                "SQLite-specific checks skipped."
            )

    # ======================================================
    # DATABASE CONSTRAINTS
    # ======================================================

    def audit_constraints(self):

        self.stdout.write("\nDATABASE CONSTRAINTS")

        with connection.cursor() as cursor:

            for model in AUDITED_MODELS:

                table = model._meta.db_table

                actual_constraints = (
                    connection.introspection.get_constraints(
                        cursor,
                        table,
                    )
                )

                sqlite_table_sql = ""

                if connection.vendor == "sqlite":

                    cursor.execute(
                        "SELECT sql FROM sqlite_master "
                        "WHERE type = 'table' AND name = %s",
                        [table],
                    )

                    row = cursor.fetchone()

                    if row and row[0]:

                        sqlite_table_sql = row[0]

                for constraint in model._meta.constraints:

                    details = actual_constraints.get(
                        constraint.name,
                        {},
                    )

                    exists = constraint.name in actual_constraints

                    if isinstance(constraint, CheckConstraint):

                        exists = bool(details.get("check"))

                        if (
                            not exists
                            and connection.vendor == "sqlite"
                        ):

                            pattern = (
                                r'\bCONSTRAINT\s+"'
                                + re.escape(constraint.name)
                                + r'"\s+CHECK\s*\('
                            )

                            exists = bool(
                                re.search(
                                    pattern,
                                    sqlite_table_sql,
                                    flags=re.IGNORECASE,
                                )
                            )

                    self.verify(
                        exists,
                        f"{table}: {constraint.name}",
                    )
    # ======================================================
    # USERS
    # ======================================================

    def audit_users(self):

        self.stdout.write("\nUSERS")

        self.verify_empty(
            User.objects.exclude(
                account_type__in=User.AccountType.values,
            ),
            "Valid account types",
        )

        self.verify_empty(
            User.objects.filter(
                account_type=User.AccountType.MANAGER,
                created_by__isnull=False,
            ),
            "Managers have no account creator",
        )

        self.verify_empty(
            User.objects.filter(
                account_type=User.AccountType.MEMBER,
                is_superuser=False,
                created_by__isnull=True,
            ),
            "Ordinary members have an account creator",
        )

        self.verify_empty(
            User.objects.filter(
                pk=F("created_by_id"),
            ),
            "No self-created accounts",
        )

        self.verify_empty(
            User.objects.filter(
                created_by__isnull=False,
                created_by__is_superuser=False,
            ).exclude(
                created_by__account_type=User.AccountType.MANAGER,
            ),
            "Valid account creators",
        )

        self.verify_empty(
            User.objects.filter(
                session_version__lt=0,
            ),
            "Non-negative session versions",
        )

        self.verify_empty(
            User.objects.filter(
                productivity_score__lt=0,
            ),
            "Non-negative productivity scores",
        )

    # ======================================================
    # ROLES
    # ======================================================

    def audit_roles(self):

        self.stdout.write("\nROLES")

        self.verify(
            Role.objects.filter(
                code=Role.MANAGER_CODE,
                is_active=True,
            ).count() == 1,
            "Exactly one active MANAGER system role",
        )

        self.verify(
            Role.objects.filter(
                code__iexact=Role.MANAGER_CODE,
            ).count() == 1,
            "No alternative MANAGER role codes",
        )

    # ======================================================
    # PROJECTS
    # ======================================================

    def audit_projects(self):

        self.stdout.write("\nPROJECTS")

        self.verify_empty(
            Project.objects.filter(
                progress__lt=0,
            ),
            "Project progress is non-negative",
        )

        self.verify_empty(
            Project.objects.filter(
                progress__gt=100,
            ),
            "Project progress does not exceed 100",
        )

        self.verify_empty(
            Project.objects.filter(
                end_date__lt=F("start_date"),
            ),
            "Valid project date ranges",
        )

        self.verify_empty(
            Project.objects.filter(
                estimated_hours__lt=0,
            ),
            "Non-negative estimated project hours",
        )

        self.verify_empty(
            Project.objects.filter(
                actual_hours__lt=0,
            ),
            "Non-negative actual project hours",
        )

        invalid_manager_assignments = 0
        invalid_public_chats = 0

        for project in Project.objects.iterator():

            if Assignment.objects.filter(
                project=project,
                user_id=project.created_by_id,
                role__code=Role.MANAGER_CODE,
            ).count() != 1:

                invalid_manager_assignments += 1

            if Chat.objects.filter(
                project=project,
                is_private=False,
            ).count() != 1:

                invalid_public_chats += 1

        self.verify(
            invalid_manager_assignments == 0,
            "Every project has its owner MANAGER assignment "
            f"(invalid: {invalid_manager_assignments})",
        )

        self.verify(
            invalid_public_chats == 0,
            "Every project has exactly one public chat "
            f"(invalid: {invalid_public_chats})",
        )

    # ======================================================
    # ASSIGNMENTS
    # ======================================================

    def audit_assignments(self):

        self.stdout.write("\nASSIGNMENTS")

        duplicates = (
            Assignment.objects
            .values("user_id", "project_id")
            .annotate(total=Count("pk"))
            .filter(total__gt=1)
        )

        self.verify_empty(
            duplicates,
            "No duplicate project assignments",
        )

        self.verify_empty(
            Assignment.objects.filter(
                role__code=Role.MANAGER_CODE,
            ).exclude(
                user_id=F("project__created_by_id"),
            ),
            "MANAGER assignments belong to project owners",
        )

    # ======================================================
    # TASKS
    # ======================================================

    def audit_tasks(self):

        self.stdout.write("\nTASKS")

        self.verify_empty(
            Task.objects.exclude(
                status__in=Task.Status.values,
            ),
            "Valid task statuses",
        )

        self.verify_empty(
            Task.objects.filter(
                estimated_hours__lt=0,
            ),
            "Non-negative estimated task hours",
        )

        self.verify_empty(
            Task.objects.filter(
                actual_hours__lt=0,
            ),
            "Non-negative actual task hours",
        )

        self.verify_empty(
            Task.objects.filter(
                completed_at__lt=F("started_at"),
            ),
            "Valid task lifecycle chronology",
        )

        self.verify_empty(
            Task.objects.filter(
                status=Task.Status.DONE,
                completed_at__isnull=True,
            ),
            "Completed tasks have completion timestamps",
        )

        self.verify_empty(
            Task.objects.exclude(
                status=Task.Status.DONE,
            ).filter(
                completed_at__isnull=False,
            ),
            "Incomplete tasks have no completion timestamp",
        )

    # ======================================================
    # MESSAGING
    # ======================================================

    def audit_messaging(self):

        self.stdout.write("\nMESSAGING")

        self.verify_empty(
            Chat.objects.filter(
                is_private=False,
                participants__isnull=False,
            ).distinct(),
            "Public chats have no explicit participants",
        )

        self.verify_empty(
            Message.objects.filter(
                content="",
            ),
            "No empty messages",
        )

        duplicates = (
            MessageRead.objects
            .values("message_id", "user_id")
            .annotate(total=Count("pk"))
            .filter(total__gt=1)
        )

        self.verify_empty(
            duplicates,
            "No duplicate read receipts",
        )

        self.verify_empty(
            MessageRead.objects.filter(
                user_id=F("message__sender_id"),
            ),
            "No read receipts for own messages",
        )

        self.verify_empty(
            MessageRead.objects.filter(
                read_at__lt=F("message__timestamp"),
            ),
            "Valid read receipt chronology",
        )