import { Component, type ReactNode } from "react";

// Each screen is its own file, named after its contents (App.tsx). When a new
// release goes out, the files of the old one are gone, so a page still running
// the old release finds nothing when it opens a screen it has not opened yet,
// and the screen stayed blank until the person pressed Refresh (2026-12-20).
// Now the page reloads itself once, which fetches the new release and opens the
// same screen.

const KEY = "myerp-reloaded-for-new-version";
let reloading = false;

/** Reloads the page for a new release, but not twice within a minute (no loops). */
export function reloadForNewVersion(): boolean {
  const last = Number(sessionStorage.getItem(KEY) ?? 0);
  if (Date.now() - last < 60_000) return false;
  sessionStorage.setItem(KEY, String(Date.now()));
  reloading = true;
  window.location.reload();
  return true;
}

/** Vite's own signal that a screen's file could not be fetched. */
export function reloadWhenFilesGone() {
  window.addEventListener("vite:preloadError", (event) => {
    if (reloadForNewVersion()) event.preventDefault();
  });
}

const isMissingFile = (error: unknown) =>
  error instanceof Error &&
  /dynamically imported module|Importing a module script failed|error loading dynamically imported|Failed to fetch|preload/i.test(
    error.message,
  );

/** Around each screen: never a blank page if the screen's file fails to come. */
export class ScreenLoadGuard extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  componentDidCatch(error: unknown) {
    if (reloading || (isMissingFile(error) && reloadForNewVersion())) return;
    console.error(error);
  }

  render() {
    if (!this.state.failed) return this.props.children;
    // The new version is on its way: the page's empty band, as while a screen opens.
    if (reloading) return <section className="page" aria-busy="true" />;
    return (
      <section className="page">
        <p>
          This screen could not open. A new version of MyERP may have just come out, or the
          connection dropped.
        </p>
        <button type="button" onClick={() => window.location.reload()}>
          Reload
        </button>
      </section>
    );
  }
}
