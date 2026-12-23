- **[webapp] The worker container no longer collects zombie processes.** Its
  health check could leave finished `celery` processes behind that nothing
  cleaned up. The container now runs an init process that does (`init: true`).
