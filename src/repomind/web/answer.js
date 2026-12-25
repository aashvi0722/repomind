// Shows the text of an answer. It understands the few signs that AI models use, and creates
// elements from them. The text itself is never read as HTML, and links and images stay text.

const BLOCK = /^\s*```/;
const BULLET = /^\s*(?:[-*]|\d+[.)])\s+/;
const HEADING = /^#{1,6}\s+/;
const INLINE = /`([^`\n]+)`|\*\*([^*\n]+)\*\*/g;

/**
 * Splits an answer into paragraphs, list items and code. This is separate from showing it, so
 * that it can be tested without a browser.
 * @returns {{kind: "text" | "item" | "code", text: string}[]}
 */
export function blocks(text) {
  const found = [];
  let code = null;
  let isNew = true; // Whether the next line starts a paragraph.
  for (const line of text.split("\n")) {
    if (BLOCK.test(line)) {
      if (code) code = null;
      else found.push((code = { kind: "code", text: "" }));
      isNew = true;
    } else if (code) {
      code.text += (code.text && "\n") + line;
    } else if (!line.trim()) {
      isNew = true;
    } else if (BULLET.test(line)) {
      found.push({ kind: "item", text: line.replace(BULLET, "") });
      isNew = false;
    } else if (HEADING.test(line)) {
      found.push({ kind: "text", text: `**${line.replace(HEADING, "").replaceAll("**", "")}**` });
      isNew = true;
    } else if (isNew) {
      found.push({ kind: "text", text: line.trim() });
      isNew = false;
    } else {
      found.at(-1).text += ` ${line.trim()}`;
    }
  }
  return found;
}

/** Splits a line into ordinary text, `code` and **strong** parts. */
export function inline(text) {
  const parts = [];
  let position = 0;
  for (const match of text.matchAll(INLINE)) {
    if (match.index > position) parts.push({ kind: "text", text: text.slice(position, match.index) });
    parts.push(match[1] ? { kind: "code", text: match[1] } : { kind: "strong", text: match[2] });
    position = match.index + match[0].length;
  }
  if (position < text.length) parts.push({ kind: "text", text: text.slice(position) });
  return parts;
}

/** Splits text at the names that lead to a line of code. Ordinary words only count in code. */
export function mentionsIn(text, isCode, mentions) {
  const names = [...mentions.keys()].filter((name) => isCode || /_|[a-z][A-Z]|\s/.test(name));
  if (!names.length) return [text];
  const longest = names.sort((a, b) => b.length - a.length).map((name) => name.replace(/\W/g, "\\$&"));
  return text.split(new RegExp(`(?<!\\w)(${longest.join("|")})(?!\\w)`)).filter(Boolean);
}

/**
 * Creates the elements for an answer.
 * @param {string} text
 * @param {Map<string, object>} mentions What each name leads to.
 * @param {(mention: object) => void} open Called when a name is clicked.
 */
export function render(text, mentions = new Map(), open = () => {}) {
  const add = (parent, content, isCode) => {
    for (const part of mentionsIn(content, isCode, mentions)) {
      const mention = mentions.get(part);
      if (!mention) {
        parent.append(part);
        continue;
      }
      const button = document.createElement("button");
      button.type = "button";
      button.className = "mention";
      button.textContent = part;
      button.title = `${mention.path}, line ${mention.lines[0]}`;
      button.addEventListener("click", () => open(mention));
      parent.append(button);
    }
  };
  return blocks(text).map((block) => {
    const element = document.createElement({ text: "p", item: "div", code: "pre" }[block.kind]);
    element.className = block.kind;
    if (block.kind === "code") {
      element.textContent = block.text;
      return element;
    }
    for (const part of inline(block.text)) {
      const parent = part.kind === "text" ? element : document.createElement(part.kind);
      add(parent, part.text, part.kind === "code");
      if (parent !== element) element.append(parent);
    }
    return element;
  });
}
