import { useCallback, useEffect, useState } from "react";

export type BusinessTab = "floor" | "today" | "prospects" | "outreach" | "settings";
const BUSINESS_TABS: BusinessTab[] = ["floor", "today", "prospects", "outreach", "settings"];

/** Where the user is. It lives in the address (#/studio/7), so reload, back and forward work. */
export type Route =
  | { page: "chat"; id: number | null }
  /** ``project``: the business whose website is open. */
  | { page: "studio"; project: number | null }
  | { page: "business"; tab: BusinessTab }
  | { page: "plans" }
  | { page: "library" };

export function parseRoute(hash: string): Route {
  const [page, rest] = hash.replace(/^#\/?/, "").split("/");
  const id = /^\d+$/.test(rest ?? "") ? Number(rest) : null;
  if (page === "studio") return { page, project: id };
  if (page === "business") return { page, tab: BUSINESS_TABS.find((t) => t === rest) ?? "floor" };
  if (page === "plans" || page === "library") return { page };
  return { page: "chat", id };
}

export function formatRoute(route: Route): string {
  if (route.page === "chat") return route.id === null ? "#/chat" : `#/chat/${route.id}`;
  if (route.page === "studio") return route.project === null ? "#/studio" : `#/studio/${route.project}`;
  if (route.page === "business") return `#/business/${route.tab}`;
  return `#/${route.page}`;
}

export function useRoute(): [Route, (route: Route, options?: { replace?: boolean }) => void] {
  const [route, setRoute] = useState(() => parseRoute(window.location.hash));
  useEffect(() => {
    const onChange = () => setRoute(parseRoute(window.location.hash));
    window.addEventListener("hashchange", onChange);
    window.addEventListener("popstate", onChange);
    return () => {
      window.removeEventListener("hashchange", onChange);
      window.removeEventListener("popstate", onChange);
    };
  }, []);
  const go = useCallback((next: Route, options: { replace?: boolean } = {}) => {
    const hash = formatRoute(next);
    if (hash !== window.location.hash) window.history[options.replace ? "replaceState" : "pushState"](null, "", hash);
    setRoute(next);
  }, []);
  return [route, go];
}
