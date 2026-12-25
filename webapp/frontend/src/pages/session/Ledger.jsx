/**
 * Loot & XP (SE-133; the drawing's `ledger`; #112's endpoints; #730).
 *
 * What the session brought in, itemised and read-only — the campaign's loot
 * ledger is where any of it is changed, and "Everything the party carries →"
 * goes there. Three tables, each a real table with its row headers:
 *
 * - **Loot**: how many, what it is worth, who has it (a character, or the
 *   party pool);
 * - **Experience**: the party's award and each member's own;
 * - **Coin**: every amount with its sign as well as its colour — "+1,250 sp",
 *   "−12 sp" — so nothing is said by colour alone.
 *
 * Only the tables with something in them. A read that fails says so, and the
 * rest of the page is untouched.
 */

import { Banner, Button } from "../../ui/index.js";
import { nameOf } from "../../components/session/roster.js";
import { signedAmount } from "./read.js";

function holderName(userId, members) {
  if (!userId) return "Party pool";
  const m = members.find((x) => x.user_id === userId);
  return m ? nameOf(m) : "A former member";
}

function worth(row) {
  if (!row.est_value) return null;
  return row.currency && !String(row.est_value).includes(row.currency)
    ? `${row.est_value} ${row.currency}`
    : row.est_value;
}

const Dash = () => (
  <span className="faint">
    <span aria-hidden="true">—</span>
    <span className="sr-only">not given</span>
  </span>
);

export default function Ledger({ read, members, campaignId, routed }) {
  if (read.status === "failed") {
    return (
      <Banner
        kind="warn"
        title="Wayside Table couldn’t load loot and XP"
        actions={
          <Button size="sm" onClick={read.retry}>
            Try again
          </Button>
        }
      >
        The rest of the page is fine.
      </Banner>
    );
  }
  const { loot = [], xp = [], gold = [] } = read.result ?? {};

  return (
    <div className="ledger">
      {loot.length > 0 && (
        <div className="scroll-x">
          <table className="sess-grid">
            <thead>
              <tr>
                <th scope="col">Loot</th>
                <th scope="col">How many</th>
                <th scope="col">Worth</th>
                <th scope="col">Who has it</th>
              </tr>
            </thead>
            <tbody>
              {loot.map((row) => (
                <tr key={row.id}>
                  <th scope="row">{row.name}</th>
                  <td className="amt">{row.qty}</td>
                  <td>{worth(row) ?? <Dash />}</td>
                  <td>{holderName(row.holder_user_id, members)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {(xp.length > 0 || gold.length > 0) && (
        <div className="ledger__two">
          {xp.length > 0 && (
            <table className="sess-grid">
              <thead>
                <tr>
                  <th scope="col">Experience</th>
                  <th scope="col">XP</th>
                </tr>
              </thead>
              <tbody>
                {xp.map((row) => (
                  <tr key={row.id}>
                    <th scope="row">
                      {row.scope === "party" ? "The party" : holderName(row.member_user_id, members)}
                      {row.note && <span className="sub">{row.note}</span>}
                    </th>
                    <td className="amt">{Number(row.amount).toLocaleString()}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {gold.length > 0 && (
            <table className="sess-grid">
              <thead>
                <tr>
                  <th scope="col">Coin</th>
                  <th scope="col">Amount</th>
                </tr>
              </thead>
              <tbody>
                {gold.map((row) => {
                  const n = Number(row.amount);
                  return (
                    <tr key={row.id}>
                      <th scope="row">
                        {row.description ||
                          (row.member_user_id ? holderName(row.member_user_id, members) : "The party")}
                      </th>
                      <td className={`amt${n > 0 ? " amt--plus" : n < 0 ? " amt--minus" : ""}`}>
                        {signedAmount(row.amount, row.currency)}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
        </div>
      )}
      <p className="ledger__all">
        <a className="linkish" {...routed(`/campaigns/${campaignId}/wiki/party`)}>
          Everything the party carries <span aria-hidden="true">→</span>
        </a>
      </p>
    </div>
  );
}
