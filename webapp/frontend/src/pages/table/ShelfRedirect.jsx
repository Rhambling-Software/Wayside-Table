/**
 * `/sessions/:id/shelf`, the GM's board's old address (D111, lane 5).
 *
 * The board is Table mode's GM face now, at `…/table`. The address stays — it
 * is linked from Prep, the planner and people's history, and paths are
 * contracts — and lands on the board, keeping any query it carried
 * (`?sweep=1`). Eager and outside the shell, like the other old addresses, so
 * no chrome paints for a route that at once goes somewhere else.
 */

import { Navigate, useLocation, useParams } from "react-router";

export default function ShelfRedirect() {
  const { id } = useParams();
  const { search } = useLocation();
  return <Navigate to={`/sessions/${id}/table${search}`} replace />;
}
