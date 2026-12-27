from app.tasks.celery_app import celery_app


@celery_app.task(name="addon.tick")
def tick() -> str:
    return "tock"
