// Shows a file with line numbers, colours and marked lines.

import { make } from "./dom.js";
import { highlight } from "./highlight.js";

const LINE_HEIGHT = 22; // The same as in style.css.
const LINES_PER_BLOCK = 200;

/** Shows the text of a file, and scrolls to a place in it. */
export function showCode(container, text, place) {
  if (container.dataset.path !== place.path) {
    const lines = highlight(text, place.path).map((parts, i) => {
      const line = make("div", { className: "line" }, ...parts.map(([kind, part]) => (kind ? make("span", { className: kind, textContent: part }) : part)));
      line.dataset.number = i + 1; // Shown by the style sheet, so copied code has no numbers.
      return line;
    });
    // The browser only draws the blocks that are visible, which keeps long files fast.
    const blocks = [];
    for (let i = 0; i < lines.length; i += LINES_PER_BLOCK) {
      const part = lines.slice(i, i + LINES_PER_BLOCK);
      const block = make("div", { className: "block" }, ...part);
      block.style.containIntrinsicHeight = `${part.length * LINE_HEIGHT}px`;
      blocks.push(block);
    }
    container.replaceChildren(...blocks);
    container.dataset.path = place.path;
  }

  const lineAt = (number) => container.children[Math.floor((number - 1) / LINES_PER_BLOCK)]?.children[(number - 1) % LINES_PER_BLOCK];
  for (const line of container.querySelectorAll(".inside")) line.classList.remove("inside", "match");
  for (let n = place.start; n <= place.end; n++) lineAt(n)?.classList.add("inside");
  for (const n of place.lines ?? []) lineAt(n)?.classList.add("match");

  // Show the start of the function if the first match is visible as well.
  const visible = Math.floor(container.clientHeight / LINE_HEIGHT);
  const match = place.lines?.[0] ?? place.start;
  const top = match - place.start < visible - 6 ? place.start - 2 : match - Math.floor(visible / 3);
  container.scrollTo(0, Math.max(0, top - 1) * LINE_HEIGHT);
}
