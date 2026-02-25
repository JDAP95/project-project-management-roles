def update_project_progress(project):
    tasks = project.tasks.all()

    if not tasks:
        project.progress = 0
    else:
        completed_tasks = tasks.filter(status="done").count()
        project.progress = (completed_tasks / tasks.count()) * 100
    project.save(update_fields=["progress"])