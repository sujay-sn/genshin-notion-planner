import type { ReactNode } from "react";
import {
  createBrowserRouter,
  Link,
  Outlet,
  RouterProvider,
  type RouteObject,
} from "react-router";
import { PlannerDataProvider, usePlanner } from "./app/PlannerData.tsx";
import { useSignedOut } from "./lib/api.ts";
import { Shell } from "./app/Shell.tsx";
import { TodayPage } from "./pages/TodayPage.tsx";
import { RosterPage } from "./pages/RosterPage.tsx";
import { CharacterPage } from "./pages/CharacterPage.tsx";
import { TeamsPage } from "./pages/TeamsPage.tsx";
import { LogPage } from "./pages/LogPage.tsx";
import { ExplorePage } from "./pages/ExplorePage.tsx";

function Gate({ children }: { children: ReactNode }) {
  const { status, error, refresh } = usePlanner();
  const signedOut = useSignedOut();
  // The sign-in banner above says what happened and how to fix it.
  if (status === "error" && signedOut) return null;
  if (status === "loading") {
    return (
      <section className="page-state" aria-busy="true">
        <div className="loader" aria-hidden="true" />
        <p>Reading your planner…</p>
      </section>
    );
  }
  if (status === "error") {
    return (
      <section className="page-state" role="alert">
        <h1 id="page-title" tabIndex={-1}>
          The planner API didn't answer
        </h1>
        <p>{error}</p>
        <p className="muted">
          If you're running locally, start the dev server with{" "}
          <code>npm run dev</code>, then try again.
        </p>
        <button type="button" className="button" onClick={() => void refresh()}>
          Try again
        </button>
      </section>
    );
  }
  return <>{children}</>;
}

function NotFound() {
  return (
    <section className="page-state">
      <h1 id="page-title" tabIndex={-1}>
        Nothing lives at this address
      </h1>
      <Link to="/" className="button">
        Go to Today
      </Link>
    </section>
  );
}

function Root() {
  return (
    <Shell>
      <Gate>
        <Outlet />
      </Gate>
    </Shell>
  );
}

export const appRoutes: RouteObject[] = [
  {
    path: "/",
    element: <Root />,
    children: [
      { index: true, element: <TodayPage /> },
      { path: "roster", element: <RosterPage /> },
      { path: "roster/:charKey", element: <CharacterPage /> },
      { path: "teams", element: <TeamsPage /> },
      { path: "explore", element: <ExplorePage /> },
      { path: "log", element: <LogPage /> },
      { path: "*", element: <NotFound /> },
    ],
  },
];

export function createAppRouter() {
  return createBrowserRouter(appRoutes);
}

export default function App({
  router = createAppRouter(),
}: {
  router?: Parameters<typeof RouterProvider>[0]["router"];
}) {
  return (
    <PlannerDataProvider>
      <RouterProvider router={router} />
    </PlannerDataProvider>
  );
}
