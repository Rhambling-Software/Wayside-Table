import { useCallback } from "react";
import { useNavigate } from "react-router";

/**
 * A real href, routed on a plain left click — so a link or a button to
 * another page is still a place you can copy the address of or open in a new
 * tab. This week's, for the session page's links (#730).
 */
export function useRouted() {
  const navigate = useNavigate();
  return useCallback(
    (href) => ({
      href,
      onClick: (e) => {
        if (e.defaultPrevented) return;
        if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
        e.preventDefault();
        navigate(href);
      },
    }),
    [navigate],
  );
}
