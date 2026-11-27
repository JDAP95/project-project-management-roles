from django.core.management.base import BaseCommand
from django.contrib.auth import get_user_model
from django.utils import timezone
from datetime import timedelta
import random

from your_app.models import Project, Task, Role, Assignment, Chat, Message

User = get_user_model()


class Command(BaseCommand):
    help = "Seed de datos para testear la app"

    def handle(self, *args, **kwargs):
        self.stdout.write("🧹 Limpiando datos...")
        self.clean_data()

        self.stdout.write("🎭 Creando roles...")
        roles = self.create_roles()

        self.stdout.write("👥 Creando equipos...")
        teams = self.create_teams()

        self.stdout.write("📁 Creando proyectos...")
        self.create_projects(teams, roles)

        self.stdout.write(self.style.SUCCESS("✅ Datos generados correctamente"))

    # ------------------------
    # CLEAN
    # ------------------------
    def clean_data(self):
        Message.objects.all().delete()
        Chat.objects.all().delete()
        Task.objects.all().delete()
        Assignment.objects.all().delete()
        Project.objects.all().delete()
        Role.objects.all().delete()
        User.objects.exclude(is_superuser=True).delete()

    # ------------------------
    # ROLES
    # ------------------------
    def create_roles(self):
        roles_data = [
            ("manager", "Manager"),
            ("developer", "Developer"),
            ("qa", "QA"),
        ]

        roles = {}
        for code, name in roles_data:
            role = Role.objects.create(code=code, name=name)
            roles[code] = role

        return roles

    # ------------------------
    # TEAMS (USERS)
    # ------------------------
    def create_teams(self):
        teams = []

        for t in range(1, 4):
            team_users = []

            for i in range(1, 4):
                user = User.objects.create_user(
                    username=f"team{t}_user{i}",
                    password="test1234",
                    job_title=random.choice(["Backend Dev", "Frontend Dev", "QA"]),
                    productivity_score=random.uniform(50, 100),
                )
                team_users.append(user)

            teams.append(team_users)

        return teams

    # ------------------------
    # PROJECTS
    # ------------------------
    def create_projects(self, teams, roles):
        for idx, team in enumerate(teams, start=1):

            # 3 tipos de proyecto
            project_types = [
                ("CRITICO", self.create_critical_project),
                ("AL_LIMITE", self.create_limit_project),
                ("OK", self.create_ok_project),
            ]

            for name_suffix, creator in project_types:
                project = creator(f"Equipo {idx} - {name_suffix}", team)

                # Assignments
                self.assign_users(project, team, roles)

                # Tasks
                self.create_tasks(project, team, name_suffix)

                # Chats + mensajes
                self.create_chats(project, team)

    # ------------------------
    # PROJECT TYPES
    # ------------------------
    def base_project(self, name, team):
        return Project.objects.create(
            name=name,
            description="Proyecto de prueba",
            status="active",
            start_date=timezone.now().date() - timedelta(days=30),
            end_date=timezone.now().date() + timedelta(days=30),
            estimated_hours=100,
            created_by=team[0],
        )

    def create_critical_project(self, name, team):
        project = self.base_project(name, team)
        project.progress = random.uniform(10, 30)
        project.actual_hours = 150  # exceso
        project.save()
        return project

    def create_limit_project(self, name, team):
        project = self.base_project(name, team)
        project.progress = random.uniform(40, 60)
        project.actual_hours = 90
        project.save()
        return project

    def create_ok_project(self, name, team):
        project = self.base_project(name, team)
        project.progress = random.uniform(70, 95)
        project.actual_hours = 80
        project.save()
        return project

    # ------------------------
    # ASSIGNMENTS
    # ------------------------
    def assign_users(self, project, team, roles):
        Assignment.objects.create(user=team[0], role=roles["manager"], project=project)
        Assignment.objects.create(user=team[1], role=roles["developer"], project=project)
        Assignment.objects.create(user=team[2], role=roles["qa"], project=project)

    # ------------------------
    # TASKS
    # ------------------------
    def create_tasks(self, project, team, type_label):
        for i in range(5):
            status = "todo"

            if type_label == "CRITICO":
                status = random.choice(["blocked", "in_progress"])
            elif type_label == "AL_LIMITE":
                status = random.choice(["in_progress", "todo"])
            elif type_label == "OK":
                status = random.choice(["done", "in_progress"])

            Task.objects.create(
                title=f"Tarea {i+1} - {project.name}",
                project=project,
                status=status,
                priority=random.choice(["low", "medium", "high"]),
                estimated_hours=random.uniform(5, 20),
                actual_hours=random.uniform(5, 25),
                due_date=timezone.now().date() + timedelta(days=random.randint(-5, 10)),
                created_by=team[0],
                assigned_to=random.choice(team),
            )

    # ------------------------
    # CHATS + MESSAGES
    # ------------------------
    def create_chats(self, project, team):
        # Chat público
        public_chat = Chat.objects.create(project=project, is_private=False)
        public_chat.participants.set(team)

        # Chat privado entre 2
        private_chat = Chat.objects.create(project=project, is_private=True)
        private_chat.participants.set(team[:2])

        # Mensajes
        for chat in [public_chat, private_chat]:
            for _ in range(5):
                Message.objects.create(
                    chat=chat,
                    sender=random.choice(team),
                    content=random.choice([
                        "¿Cómo va esto?",
                        "Hay un problema aquí",
                        "Todo correcto 👍",
                        "Revisad esta tarea",
                        "Bloqueado por dependencia"
                    ])
                )