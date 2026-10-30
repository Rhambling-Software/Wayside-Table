import { Pager } from "./index.jsx";

export default {
  title: "Pager",
  blurb: "Numbered pages under a long list: Previous, the numbers with ellipses, Next. The current page is marked for assistive tech, and not by colour alone.",
  states: [
    { name: "A few pages", render: () => <Pager page={2} pages={4} onPage={() => {}} /> },
    { name: "Many pages, in the middle", render: () => <Pager page={12} pages={30} onPage={() => {}} /> },
    { name: "First page", render: () => <Pager page={1} pages={30} onPage={() => {}} /> },
  ],
};
