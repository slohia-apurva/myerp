/** The whole site is drawn 14% smaller on a computer screen (Sidharth, 2026-12-21: "this size looks
 * good, lets do this for the entire site"): `zoom: 0.86` on the page in app.css. Phones and prints keep
 * their own size. Sizes read from the screen (getBoundingClientRect, the window, the visual viewport)
 * are in screen pixels; sizes written to styles are in page pixels, so divide by this to go from the
 * first to the second, and multiply to go back. */
export function pageZoom(): number {
  const root = document.documentElement as HTMLElement & { currentCSSZoom?: number };
  const z = root.currentCSSZoom ?? parseFloat(getComputedStyle(root).getPropertyValue("zoom"));
  return z > 0 ? z : 1;
}
