- **[webapp] The Review checklist's "Recap email" row is truthful before approval** (#871,
  D162). Since the recap now fires on approval rather than at processing time, the row had
  no record to read yet and showed a bare "No record". It now reads a server-computed
  forecast — "To four people, once you approve" when the campaign has recaps on and someone
  would get one, or "Skipped" with why (recaps off, or nobody on the attendance list has
  opted in) — the same check the send itself makes, made read-only.
