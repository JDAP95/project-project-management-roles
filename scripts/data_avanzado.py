# scripts/seed_advanced.py

import random
from datetime import timedelta
from django.utils import timezone
from django.contrib.auth import get_user_model

from projects.models import Project
from tasks.models import Task
from assignments.models import Assignment
from roles.models import Role

User = get_user_model()

print("🧹 Limpiando datos anteriores...")

Task.objects.all().delete()
Assignment.objects.all().delete()
Project.objects.all().delete()
Role.objects.all().delete()
User.objects.filter(username__startswith="team_").delete()

# =====================================================
# ROLES
# =====================================================

roles_data = [
    {"code": "MANAGER", "name": "Manager"},
    {"code": "QA", "name": "QA"},
    {"code": "DEVELOPER", "name": "Developer"},
    {"code": "DEVOPS", "name": "DevOps"},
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
# USUARIOS
# =====================================================

users = {}
for data in roles_data:
    code = data["code"]
    user = User.objects.create_user(
        username=f"team_{code.lower()}",
        email=f"{code.lower()}@test.com",
        password="123456",
        job_title=code,
        productivity_score=random.uniform(60, 100),
    )
    users[code] = user

print("✅ Usuarios creados")

# =====================================================
# PROYECTOS
# =====================================================

today = timezone.now().date()

project_statuses = ["planned", "active", "on_hold"]

projects = []

for i in range(3):
    project = Project.objects.create(
        name=f"Proyecto Enterprise {i+1}",
        description="Proyecto generado automáticamente",
        status=project_statuses[i],
        start_date=today - timedelta(days=random.randint(10, 40)),
        end_date=today + timedelta(days=random.randint(30, 90)),
        estimated_hours=random.randint(150, 300),
        actual_hours=0,
        progress=0,
        created_by=users["MANAGER"]
    )

    projects.append(project)

print("✅ Proyectos creados")

# =====================================================
# ASSIGNMENTS
# =====================================================

for project in projects:
    for role_code, user in users.items():
        Assignment.objects.create(
            user=user,
            role=roles[role_code],
            project=project
        )

print("✅ Assignments creados")

# =====================================================
# TASKS REALISTAS
# =====================================================

task_titles = [
    "Implement feature X",
    "Fix authentication bug",
    "Optimize database queries",
    "Create API endpoint",
    "Write unit tests",
    "Deploy to staging",
    "Security audit",
    "Refactor legacy code",
    "Integrate payment system",
    "Improve UI performance"
]

statuses = ["todo", "in_progress", "blocked", "done"]
priorities = ["low", "medium", "high"]

for project in projects:

    num_tasks = random.randint(15, 20)

    for _ in range(num_tasks):

        status = random.choices(
            statuses,
            weights=[20, 30, 15, 35]  # más realista
        )[0]

        role_code = random.choice(["DEVELOPER", "QA", "DEVOPS"])
        user = users[role_code]

        est_hours = random.randint(4, 20)

        # Simular sobrecarga
        if status == "done":
            actual_hours = est_hours + random.randint(-2, 5)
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

        # Simular tareas vencidas
        if status != "done" and random.random() < 0.3:
            due_date = today - timedelta(days=random.randint(1, 10))
        else:
            due_date = today + timedelta(days=random.randint(5, 25))

        Task.objects.create(
            title=random.choice(task_titles),
            description="Auto-generated task",
            project=project,
            status=status,
            priority=random.choice(priorities),
            estimated_hours=est_hours,
            actual_hours=actual_hours,
            started_at=started_at,
            completed_at=completed_at,
            due_date=due_date,
            created_by=users["MANAGER"],
            assigned_to=user
        )

    # -------------------------------------------------
    # RECALCULAR PROGRESO
    # -------------------------------------------------

    total = project.tasks.count()
    done = project.tasks.filter(status="done").count()

    if total > 0:
        project.progress = round((done / total) * 100, 2)
        project.actual_hours = sum(
            t.actual_hours or 0 for t in project.tasks.all()
        )
        project.save()

print("📊 Progreso calculado")
print("🎉 Seed avanzado completado")
print("🔐 Password usuarios: 123456")

for user in users.values():
    print(f" - {user.username}")