import "./index.css";
import { createRootRoute, createRoute, createRouter, Link, RouterProvider } from "@tanstack/react-router";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { PageStopped } from "./components/PageStopped";
import { Shell } from "./components/Shell";
import { site, siteName } from "./data";
import { ChartPage, ClaimPage, DataPage, FilePage, ModelPage, NotePage, TablePage } from "./pages/AssetPages";
import { NoteOrNotebookPage, NotebookPage } from "./pages/NotebookPage";
import { Home } from "./pages/Home";
import { ChartsPage, ClaimsPage, NotesPage, TablesPage, DataListPage, DiagnosticsPage, FilesPage, LineagePage, ModelsPage, NotebooksPage, PipelinesPage } from "./pages/Lists";
import { PipelinePage } from "./pages/PipelinePage";
import { SearchPage } from "./pages/SearchPage";
import { relativeHashHistory } from "./hashHistory";
import { watchForRebuild } from "./rebuilt";

document.title = siteName;

// The look the settings chose ([site] theme): a block of colours in index.css. One this shell does not know is mono
const LOOKS = ["mono", "navy", "slate", "warm"];
document.documentElement.dataset.look = LOOKS.includes(site.look ?? "") ? site.look! : "mono";

// The manifest's favicon, and the settings' accent colour (the writer checked both); index.css derives the accent's shades
if (site.brand?.favicon) {
  document.querySelector('link[rel="icon"]')?.remove();
  const icon = document.createElement("link");
  icon.rel = "icon";
  icon.href = site.brand.favicon;
  document.head.appendChild(icon);
}
if (site.brand?.accent && /^#(?:[0-9a-f]{3}){1,2}$/i.test(site.brand.accent)) {
  document.documentElement.style.setProperty("--brand", site.brand.accent);
  document.documentElement.dataset.accent = "";
}

// The colours of its charts, where they are not index.css's own: eight for the light and eight for the dark (the writer checked them)
for (const [name, colors] of [["series", site.brand?.series], ["series-dark", site.brand?.series_dark]] as const) {
  if (!Array.isArray(colors) || colors.length !== 8 || !colors.every((c) => /^#[0-9a-f]{6}$/.test(c))) continue;
  colors.forEach((c, i) => document.documentElement.style.setProperty(`--${name}-${i + 1}`, c));
  if (name === "series-dark") document.documentElement.dataset.series = "";
}

// Code-based routes: the same tree a TanStack Start app would have, so moving to
// server rendering later keeps every page and every link.
const root = createRootRoute({
  component: Shell,
  notFoundComponent: () => (
    <p className="text-ink-3">
      Nothing is here.{" "}
      <Link to="/" className="font-medium text-accent-ink hover:underline">
        Go to the first page
      </Link>
    </p>
  ),
});
const r = (path: string, component: any) => createRoute({ getParentRoute: () => root, path, component });

const pipeRoute = createRoute({
  getParentRoute: () => root,
  path: "/p/$pipe",
  component: function Pipe() {
    const { pipe } = pipeRoute.useParams();
    return <PipelinePage key={pipe} pipe={pipe} />;
  },
});
const asset = (seg: string, C: any) => {
  const rt = createRoute({
    getParentRoute: () => root,
    path: `/p/$pipe/${seg}/$name`,
    component: function Asset() {
      const { pipe, name } = rt.useParams() as any;
      return <C key={`${pipe}/${name}`} pipe={pipe} name={name} />;
    },
  });
  return rt;
};

const tree = root.addChildren([
  r("/", Home),
  r("/charts", ChartsPage),
  r("/data", DataListPage),
  r("/tables", TablesPage),
  r("/notes", NotesPage),
  r("/claims", ClaimsPage),
  r("/models", ModelsPage),
  r("/notebooks", NotebooksPage),
  r("/files", FilesPage),
  r("/pipelines", PipelinesPage),
  r("/lineage", LineagePage),
  r("/search", SearchPage),
  r("/diagnostics", DiagnosticsPage),
  pipeRoute,
  asset("chart", ChartPage),
  asset("data", DataPage),
  // as a reference names it (`dataframe/yields`): every other kind's word is its route's already
  asset("dataframe", DataPage),
  asset("model", ModelPage),
  asset("notebook", NotebookPage),
  asset("note", NoteOrNotebookPage),
  asset("file", FilePage),
  asset("claim", ClaimPage),
  asset("table", TablePage),
]);

// Hash history: every page works from a folder of files, opened with file://, with no server.
// It is createHashHistory's, but with links written "#/p/…", relative to the page they are on
// (createHashHistory writes "/#/p/…" on a site served from its root, a dead link in a new tab
// from a copy in a folder or under a sub-path)
// An error in one page is that page's: without a component of its own, the root's took its place, menu and all
const router = createRouter({ routeTree: tree, history: relativeHashHistory(), defaultPreload: "intent", defaultErrorComponent: PageStopped });

// A site built again while this page is open: seen on the next move to another page (rebuilt.ts)
watchForRebuild(site.generated_at, site.stamped === true, (listener) => router.subscribe("onResolved", listener));

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <RouterProvider router={router} />
  </StrictMode>,
);
