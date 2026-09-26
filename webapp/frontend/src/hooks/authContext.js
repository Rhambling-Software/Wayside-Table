/**
 * The auth context itself, apart from the provider and `useAuth` (R1-4).
 *
 * `useAuth` throws outside an `AuthProvider`, which is right for a page that
 * cannot work without knowing who you are. The public frame is the other
 * kind: it asks only "is anybody signed in?" to decide where its wordmark
 * leads, and it is drawn in places no provider reaches — the crash screen,
 * which sits above the whole app. So it reads the context directly, and no
 * provider means nobody signed in.
 */

import { createContext } from "react";

export const AuthContext = createContext(null);
