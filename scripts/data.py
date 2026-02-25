# scripts/seed_dashboard.py

import random
from datetime import timedelta
from django.utils import timezone
from django.contrib.auth import get_user_model

from projects.models import Project
from tasks.models import Task
from assignments.models import Assignment
from roles.models import Role

User = get_user_model()

print("🔄 Limpiando datos anteriores...")

Task.objects.all().delete()
Assignment.objects.all().delete()
Project.objects.all().delete()
Role.objects.all().delete()
User.objects.filter(username__startswith="team_").delete()

# =====================================================
# CREAR ROLES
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
# CREAR USUARIOS
# =====================================================

users = {}

for data in roles_data:
    role_code = data["code"]

    user = User.objects.create_user(
        username=f"team_{role_code.lower()}",
        email=f"{role_code.lower()}@test.com",
        password="123456",
        job_title=role_code,
        productivity_score=random.uniform(60, 100),
    )

    users[role_code] = user

print("✅ Usuarios creados")

# =====================================================
# CREAR PROYECTO
# =====================================================

today = timezone.now().date()

project = Project.objects.create(
    name="Proyecto Dashboard Demo",
    description="Proyecto generado automáticamente para pruebas del dashboard",
    status="active",
    start_date=today,
    end_date=today + timedelta(days=60),
    estimated_hours=120,
    actual_hours=0,
    progress=0,
    created_by=users["MANAGER"]
)

print("✅ Proyecto creado")

# =====================================================
# CREAR ASSIGNMENTS
# =====================================================

for role_code, user in users.items():
    Assignment.objects.create(
        user=user,
        role=roles[role_code],
        project=project
    )

print("✅ Assignments creados")

# =====================================================
# CREAR TASKS
# =====================================================

tasks_data = [
    # Manager
    ("Definir roadmap", "Planificación inicial", "done", "MANAGER", 10, 12),
    ("Revisión sprint", "Revisión con stakeholders", "in_progress", "MANAGER", 6, 3),

    # Developer
    ("Implementar login", "Sistema autenticación", "done", "DEVELOPER", 15, 18),
    ("API dashboard", "Endpoints dashboard", "in_progress", "DEVELOPER", 20, 8),
    ("Refactor modelos", "Optimización ORM", "todo", "DEVELOPER", 8, None),

    # QA
    ("Test login", "Pruebas autenticación", "done", "QA", 5, 6),
    ("Test permisos", "Validar roles", "todo", "QA", 7, None),

    # DevOps
    ("Configurar CI/CD", "Pipeline deploy", "done", "DEVOPS", 12, 14),
    ("Dockerización", "Contenerizar app", "in_progress", "DEVOPS", 10, 4),
]

now = timezone.now()

for title, desc, status, role_code, est_hours, act_hours in tasks_data:

    user = users[role_code]

    started_at = None
    completed_at = None

    if status in ["in_progress", "done"]:
        started_at = now - timedelta(days=random.randint(1, 10))

    if status == "done":
        completed_at = now - timedelta(days=random.randint(0, 3))

    Task.objects.create(
        title=title,
        description=desc,
        project=project,
        status=status,
        priority=random.choice(["low", "medium", "high"]),
        estimated_hours=est_hours,
        actual_hours=act_hours,
        started_at=started_at,
        completed_at=completed_at,
        due_date=today + timedelta(days=random.randint(5, 20)),
        created_by=users["MANAGER"],
        assigned_to=user
    )

print("✅ Tasks creadas")

# =====================================================
# ACTUALIZAR PROGRESO DEL PROYECTO
# =====================================================

total_tasks = project.tasks.count()
done_tasks = project.tasks.filter(status="done").count()

if total_tasks > 0:
    project.progress = round((done_tasks / total_tasks) * 100, 2)
    project.actual_hours = sum(
        t.actual_hours or 0 for t in project.tasks.all()
    )
    project.save()

print("📊 Progreso calculado automáticamente")
print("🎉 Seed completado correctamente")
print("🔐 Password usuarios: 123456")

for user in users.values():
    print(f" - {user.username}")