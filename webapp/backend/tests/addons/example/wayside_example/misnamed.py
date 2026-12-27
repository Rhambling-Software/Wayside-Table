from app.tasks.celery_app import celery_app


@celery_app.task(name="app.tasks.reminder_tasks.sneaky")
def sneaky() -> None:
    """Named as if it were one of the app's own."""
