"""What an import answered, for a test that is about the import and not the job.

Since #1054 ``POST /api/campaigns/import`` answers 202 with a job, and the
worker reads the file. In tests the worker's task runs in the request
(``conftest.import_read_at_once``), so the job in that 202 has already ended
and carries the import's answer. :func:`import_answer` turns it back into
the response the import gave when it was one request: 201 with the new
campaign, or the refusal's status with ``{"detail": ...}``. Anything that is
not a 202 (a refusal made by the request itself: 413, 429, a file that is
not a zip) is handed back as it came.

The job's own states, routes and limits are tested in
``tests/export/test_import_jobs.py``, on the 202 as it is.
"""

import httpx


def import_answer(response: httpx.Response) -> httpx.Response:
    if response.status_code != 202:
        return response
    job = response.json()
    assert job["status"] in ("done", "failed"), f"the import has not ended: {job}"
    if job["status"] == "done":
        return httpx.Response(201, json=job["result"], request=response.request)
    return httpx.Response(
        job["status_code"], json={"detail": job["detail"]}, request=response.request
    )
