# scripts/seed_advanced.py

import random
from datetime import timedelta
from django.utils import timezone
from django.contrib.auth import get_user_model

from projects.models import Project
from tasks.models import Task
from assignments.models import Assignment
from roles.models import Role
from messaging.models import Chat, Message  # ajusta import si cambia

User = get_user_model()

print("🧹 Limpiando datos anteriores...")

Message.objects.all().delete()
Chat.objects.all().delete()
Task.objects.all().delete()
Assignment.objects.all().delete()
Project.objects.all().delete()
Role.objects.all().delete()
User.objects.filter(username__startswith="team").delete()

# =====================================================
# ROLES
# =====================================================

roles_data = [
    {"code": "MANAGER", "name": "Manager"},
    {"code": "QA", "name": "QA"},
    {"code": "DEVELOPER", "name": "Developer"},
]

roles = {}
for data in roles_data:
    role = Role.objects.create(
        code=data["code"],
        name=data["name"],
        description=f"Role {data['name']}",
        is_active=True
    )
    roles[data["code"]] = role

print("✅ Roles creados")

# =====================================================
# CREAR EQUIPOS (3 equipos x 3 users)
# =====================================================

teams = []

for t in range(1, 4):
    team_users = {}

    for role_data in roles_data:
        code = role_data["code"]

        user = User.objects.create_user(
            username=f"team{t}_{code.lower()}",
            email=f"team{t}_{code.lower()}@test.com",
            password="123456",
            job_title=code,
            productivity_score=random.uniform(60, 100),
        )

        team_users[code] = user

    teams.append(team_users)

print("✅ Equipos creados")

# =====================================================
# CONFIGURACIÓN PROYECTOS
# =====================================================

today = timezone.now().date()

project_types = [
    ("CRITICO", {"progress": (10, 30), "over_hours": 1.5}),
    ("LIMITE", {"progress": (40, 60), "over_hours": 1.1}),
    ("OK", {"progress": (70, 95), "over_hours": 0.9}),
]

task_titles = [
    "Implement feature X",
    "Fix authentication bug",
    "Optimize DB queries",
    "Create API endpoint",
    "Write tests",
    "Deploy to staging",
    "Security audit",
    "Refactor legacy code",
]

statuses_by_type = {
    "CRITICO": ["blocked", "in_progress", "blocked", "todo"],
    "LIMITE": ["in_progress", "todo", "in_progress"],
    "OK": ["done", "done", "in_progress"],
}

priorities = ["low", "medium", "high"]

# =====================================================
# CREACIÓN GLOBAL
# =====================================================

for idx, team in enumerate(teams, start=1):

    print(f"\n🚀 Creando datos para TEAM {idx}")

    for p_type, config in project_types:

        project = Project.objects.create(
            name=f"Team {idx} - Proyecto {p_type}",
            description="Proyecto generado automáticamente",
            status="active",
            start_date=today - timedelta(days=random.randint(20, 40)),
            end_date=today + timedelta(days=random.randint(20, 60)),
            estimated_hours=random.randint(120, 250),
            actual_hours=0,
            progress=0,
            created_by=team["MANAGER"]
        )

        # -------------------------
        # ASSIGNMENTS
        # -------------------------
        for role_code, user in team.items():
            Assignment.objects.create(
                user=user,
                role=roles[role_code],
                project=project
            )

        # -------------------------
        # TASKS
        # -------------------------
        num_tasks = random.randint(12, 18)

        for _ in range(num_tasks):

            status = random.choice(statuses_by_type[p_type])
            role_code = random.choice(["DEVELOPER", "QA"])
            user = team[role_code]

            est_hours = random.randint(4, 16)

            if status == "done":
                actual_hours = int(est_hours * random.uniform(0.8, config["over_hours"]))
            elif status == "in_progress":
                actual_hours = random.randint(1, est_hours)
            else:
                actual_hours = None

            started_at = None
            completed_at = None

            if status in ["in_progress", "done", "blocked"]:
                started_at = timezone.now() - timedelta(days=random.randint(1, 15))

            if status == "done":
                completed_at = timezone.now() - timedelta(days=random.randint(0, 5))

            # vencidas en crítico
            if p_type == "CRITICO" and random.random() < 0.5:
                due_date = today - timedelta(days=random.randint(1, 10))
            else:
                due_date = today + timedelta(days=random.randint(5, 25))

            Task.objects.create(
                title=random.choice(task_titles),
                description=f"{p_type} task",
                project=project,
                status=status,
                priority=random.choice(priorities),
                estimated_hours=est_hours,
                actual_hours=actual_hours,
                started_at=started_at,
                completed_at=completed_at,
                due_date=due_date,
                created_by=team["MANAGER"],
                assigned_to=user
            )

        # -------------------------
        # RECALCULAR MÉTRICAS
        # -------------------------
        total = project.tasks.count()
        done = project.tasks.filter(status="done").count()

        if total > 0:
            project.progress = round((done / total) * 100, 2)
            project.actual_hours = sum(t.actual_hours or 0 for t in project.tasks.all())
            project.save()

        # -------------------------
        # CHATS
        # -------------------------
        public_chat = Chat.objects.create(
            project=project,
            is_private=False
        )
        public_chat.participants.set(team.values())

        private_chat = Chat.objects.create(
            project=project,
            is_private=True
        )
        private_chat.participants.set(list(team.values())[:2])

        # -------------------------
        # MENSAJES
        # -------------------------
        messages_pool = [
            "Esto está bloqueado",
            "Revisad esto",
            "Todo OK",
            "Necesito ayuda",
            "Deploy fallando",
            "Bug encontrado",
        ]

        for chat in [public_chat, private_chat]:
            for _ in range(6):
                Message.objects.create(
                    chat=chat,
                    sender=random.choice(list(team.values())),
                    content=random.choice(messages_pool)
                )

print("\n🎉 Seed avanzado completado")
print("🔐 Password usuarios: 123456")