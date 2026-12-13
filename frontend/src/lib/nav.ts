export type Route = "home" | "speak" | "khata" | "history";

export const ROUTES: Route[] = ["home", "speak", "khata", "history"];

/** The landing page. It is its own page, so it is reached by an ordinary link, not a hash. */
export const LANDING = "/welcome";

export function parseHash(): { route: Route; param: string | null } {
  const [, r, p] = window.location.hash.replace(/^#/, "").split("/");
  const route = (ROUTES.includes(r as Route) ? r : "home") as Route;
  return { route, param: p ?? null };
}

export function navigate(route: Route, param?: string | number) {
  window.location.hash = `/${route}${param !== undefined ? `/${param}` : ""}`;
}
