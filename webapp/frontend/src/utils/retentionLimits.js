/**
 * The longest a recording, a transcript or the trash can be kept as a number
 * (#1587): a hundred years, as `settings_service.py` has it. Longer than that
 * is "keep forever", which is a choice of its own.
 */
export const MAX_RETENTION_DAYS = 36500;
export const MAX_RETENTION_MONTHS = 1200;
