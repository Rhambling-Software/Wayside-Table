// Small calendars for the tests of the picker, the editor and the pages (#126).
// The arithmetic is the engine's (and cases.json's); these only give it a shape.

const month = (id, name, days = 30) => ({ id, name, days });

/** Hammer 30, Midwinter (a festival), Alturiak 30, Leap Day (every 4th year), a 7-day week with names. */
export const HARPTOS = {
  name: "Test Harptos",
  months: [
    month("hammer", "Hammer"),
    { id: "midwinter", name: "Midwinter", days: 1, kind: "festival", outside_week: true },
    month("alturiak", "Alturiak"),
    {
      id: "leap",
      name: "Leap Day",
      days: 1,
      kind: "leap",
      outside_week: true,
      rules: [{ every: 4, offset: 0, skip: false }],
    },
  ],
  week: { length: 7, names: ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"], offset: 0 },
  moons: [
    {
      name: "Selûne",
      cycle_days: 30,
      full_on: { y: 1, m: 0, d: 15, precision: "day", about: false },
    },
  ],
  era: { label: "DR", before_label: "before DR" },
  format: { order: "dmy" },
};

/** Twelve 30-day months, a tenday with no names, no moons. */
export const TENDAYS = {
  name: "Tendays",
  months: Array.from({ length: 12 }, (_, i) => month(`m${i + 1}`, `Month ${i + 1}`)),
  week: { length: 10, names: null, offset: 0 },
  moons: [],
  era: { label: "", before_label: "" },
  format: { order: "dmy" },
};
