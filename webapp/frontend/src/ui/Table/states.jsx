import { Table } from "./index.jsx";

export default {
  title: "Table",
  blurb: "A plain data table, wrapped so it scrolls sideways rather than widening the page.",
  states: [
    {
      name: "A random table",
      render: () => (
        <Table
          roll
          caption="What the surveyors want"
          columns={[
            { key: "d6", label: "d6" },
            { key: "result", label: "The surveyors want" },
          ]}
          rows={[
            { d6: 1, result: "your names, spelled out" },
            { d6: 2, result: "your cargo, itemised" },
            { d6: 3, result: "nothing, and that is worse" },
            { d6: 4, result: "a look at the ledger" },
            { d6: 5, result: "a ferry fare, in scrip" },
            { d6: 6, result: "you gone by nightfall" },
          ]}
        />
      ),
    },
    {
      name: "A session log, right-aligned numbers",
      render: () => (
        <Table
          columns={[
            { key: "n", label: "Session" },
            { key: "date", label: "Date" },
            { key: "attendance", label: "Attendance", align: "right" },
          ]}
          rows={[
            { n: 14, date: "Mon 22 Sep", attendance: "4 of 4" },
            { n: 13, date: "Mon 15 Sep", attendance: "3 of 4" },
            { n: 12, date: "Mon 8 Sep", attendance: "4 of 4" },
          ]}
        />
      ),
    },
  ],
};
