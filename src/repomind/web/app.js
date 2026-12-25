import { render } from "./answer.js";
import * as api from "./api.js";
import { highlight, languageName } from "./highlight.js";

const EXAMPLES = [
  { link: "psf/requests#3829", title: "Session.verify=False ignored when REQUESTS_CA_BUNDLE is set" },
];
const MAX_RECENT = 5;
const LINE_HEIGHT = 22; // The same as in style.css.
const LINES_PER_BLOCK = 200;

const $ = (id) => document.getElementById(id);

/** Creates an element. Text is always added as text, so nothing in it can become HTML. */
function make(tag, properties = {}, ...children) {
  const { className, ...rest } = properties;
  const element = Object.assign(document.createElement(tag), rest);
  if (className) element.className = className;
  element.append(...children);
  return element;
}

const fileName = (path) => path.split("/").pop();

/** Lets a long name break after "." and "_" instead of anywhere. */
const breakable = (name) => name.split(/(?<=[._])/).flatMap((part) => [part, make("wbr")]);

// ---- Colours ----

function showTheme() {
  const dark = document.documentElement.dataset.theme === "dark";
  $("theme").setAttribute("aria-label", `Switch to ${dark ? "light" : "dark"} mode`);
  $("theme").lastElementChild.textContent = dark ? "Light" : "Dark";
}

$("theme").addEventListener("click", () => {
  const root = document.documentElement;
  root.dataset.theme = root.dataset.theme === "dark" ? "light" : "dark";
  store("theme", root.dataset.theme);
  showTheme();
});

// ---- Things to remember in this browser ----

function store(name, value) {
  try {
    localStorage.setItem(name, value);
  } catch {
    // Storage can be full or switched off. Everything else still works.
  }
}

function recentIssues() {
  try {
    const saved = JSON.parse(localStorage.getItem("recent"));
    const isValid = (item) => typeof item?.link === "string" && typeof item?.title === "string";
    return Array.isArray(saved) ? saved.filter(isValid) : [];
  } catch {
    return [];
  }
}

function remember(link, title) {
  const others = recentIssues().filter((item) => item.link !== link);
  store("recent", JSON.stringify([{ link, title }, ...others].slice(0, MAX_RECENT)));
}

// ---- Screens ----

let search = new AbortController(); // Stops the running search when another one starts.

function showScreen(name) {
  document.body.dataset.screen = name;
  for (const input of document.querySelectorAll("[data-search] input")) input.value = current.link;
}

function showHome(error = "") {
  search.abort();
  const recent = recentIssues();
  $("links-title").textContent = recent.length ? "Recent:" : "Or try one:";
  $("links").replaceChildren(
    ...(recent.length ? recent : EXAMPLES).map(({ link, title }) => {
      const label = make("span", { className: "mono", textContent: link });
      const anchor = make("a", { href: pathOf(link) }, label, ` ${title}`);
      return make("li", {}, anchor);
    }),
  );
  $("error").textContent = error;
  document.title = "RepoMind";
  showScreen("home");
  $("link").focus();
}

/** Turns psf/requests#3829 into /psf/requests/issues/3829. */
const pathOf = (link) => `/${link.replace("#", "/issues/")}`;

async function findCode(link, { isNew = true } = {}) {
  search.abort();
  search = new AbortController();
  const { signal } = search;
  current.link = link;
  $("searched").textContent = link;
  $("steps").replaceChildren();
  $("error").textContent = "";
  showScreen("searching");
  try {
    const guide = await api.openIssue(
      link,
      (step) => $("steps").append(make("li", { textContent: step })),
      signal,
    );
    if (signal.aborted) return;
    const name = `${guide.issue.repo}#${guide.issue.number}`;
    remember(name, guide.issue.title);
    current.link = guide.issue.url.replace("https://", "");
    if (location.pathname !== pathOf(name)) {
      history[isNew ? "pushState" : "replaceState"](null, "", pathOf(name));
    }
    showGuide(guide);
  } catch (error) {
    if (signal.aborted) return;
    if (location.pathname !== "/") history.replaceState(null, "", "/");
    showHome(error.message);
  }
}

for (const form of document.querySelectorAll("[data-search]")) {
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    const link = form.elements.link.value.trim();
    if (link) findCode(link);
  });
}

function openAddress() {
  if (location.pathname === "/") {
    current.link = "";
    showHome();
  } else {
    findCode(`github.com${location.pathname}`, { isNew: false });
  }
}

// Links inside the page change what is shown, without loading the page again.
document.addEventListener("click", (event) => {
  const anchor = event.target.closest("a");
  const isPlain = !(event.ctrlKey || event.metaKey || event.shiftKey || event.altKey);
  if (!anchor || anchor.target || !isPlain) return;
  event.preventDefault();
  if (anchor.pathname !== location.pathname) history.pushState(null, "", anchor.pathname);
  openAddress();
});
addEventListener("popstate", openAddress);

// ---- The result ----

const current = {
  link: "",
  guide: null,
  place: null, // What the code panel shows: a path and lines, and why.
  tabs: [], // One place for every open file.
  files: new Map(), // Promises of the text of files, by path.
};

function showGuide(guide) {
  const { issue, code } = guide;
  Object.assign(current, { guide, place: null, tabs: [], files: new Map() });
  document.title = `${issue.title} - RepoMind`;

  $("issue-link").textContent = `${issue.repo} #${issue.number}`;
  $("issue-link").href = issue.url;
  $("issue-title").textContent = issue.title;
  $("issue-state").textContent = describeState(issue);
  $("issue-body").textContent = issue.body || "This issue has no description.";
  $("issue-body").parentElement.open = false;

  $("places").replaceChildren(...guide.places.map((place, i) => placeButton(place, i + 1)));
  $("tests").replaceChildren(...guide.tests.map((place) => placeButton(place)));
  if (!guide.tests.length) $("tests").append(make("li", { className: "none", textContent: "No matching tests found." }));
  if (!guide.places.length) {
    const text = "No matching code found. The issue may be about something that is not in the code, such as the documentation.";
    $("places").append(make("li", { className: "none", textContent: text }));
  }

  $("status-code").textContent = `${issue.repo} at ${code.commit.slice(0, 7)}, ${code.files.toLocaleString("en")} files read`;
  resetChat();
  showScreen("result");
  const first = guide.places[0] ?? guide.tests[0];
  if (first) showPlace(first);
  else clearCode();
}

function describeState({ open, assigned, comments, labels }) {
  const facts = [];
  if (!open) facts.push("Closed, so the code may already be fixed.");
  else if (assigned) facts.push("Open, but someone is already assigned.");
  else facts.push("Open, and nobody is assigned.");
  if (comments) facts.push(`${comments} ${comments === 1 ? "comment" : "comments"} on GitHub.`);
  if (labels.length) facts.push(`Labels: ${labels.join(", ")}.`);
  return facts.join(" ");
}

function placeButton(place, number) {
  const button = make(
    "button",
    { type: "button", onclick: () => showPlace(place, { scroll: true }) },
    make("span", { className: "name" }, ...breakable(place.name === place.path ? fileName(place.path) : place.name)),
    make("span", { className: "where", textContent: `${fileName(place.path)}:${place.start}` }),
  );
  button.place = place;
  if (number) button.prepend(make("span", { className: "number", textContent: number }));
  return make("li", {}, button);
}

function readFile(path) {
  if (!current.files.has(path)) {
    const text = api.readFile(current.guide.issue.repo, path);
    text.catch(() => current.files.delete(path)); // So that it can be tried again.
    current.files.set(path, text);
  }
  return current.files.get(path);
}

async function showPlace(place, { scroll = false } = {}) {
  const { guide } = current;
  current.place = place;
  const tab = current.tabs.findIndex(({ path }) => path === place.path);
  if (tab < 0) current.tabs.push(place);
  else current.tabs[tab] = place;

  $("path").textContent = place.path;
  $("code-link").hidden = false;
  const path = place.path.split("/").map(encodeURIComponent).join("/");
  $("code-link").href = `${guide.code.url}/blob/${guide.code.commit}/${path}#L${place.start}-L${place.end}`;
  $("why").replaceChildren(...explainPlace(place));
  $("status-file").textContent = `${languageName(place.path)}, lines ${place.start} to ${place.end}`;
  for (const button of document.querySelectorAll(".places button")) {
    button.setAttribute("aria-pressed", button.place === place);
  }
  showTabs();
  showIdeas();

  // Without waiting for the code, so that the page never seems stuck.
  if ($("lines").dataset.path !== place.path) $("lines").replaceChildren();
  try {
    const text = await readFile(place.path);
    if (current.place !== place) return; // Something else was opened meanwhile.
    showCode(text, place);
  } catch (error) {
    if (current.place !== place) return;
    $("lines").dataset.path = "";
    $("lines").replaceChildren(make("p", { className: "error", textContent: error.message }));
  }
  if (scroll && matchMedia("(max-width: 900px)").matches) $("tabs").scrollIntoView();
}

function explainPlace({ reason, terms = [], name, text }) {
  const list = terms.flatMap((term, i) => {
    const separator = i === 0 ? "" : i === terms.length - 1 ? " and " : ", ";
    return [separator, make("strong", { textContent: term })];
  });
  const words = list.length ? ["It shares ", ...list, " with the issue."] : [];
  if (reason === "trace") return ["The error in the issue passes through this code. ", ...words];
  if (reason === "name") return ["The issue mentions ", make("strong", { textContent: name.split(".").pop() }), ". ", ...words];
  if (reason === "words") return words;
  if (text) return ["The answer mentions ", make("strong", { textContent: text }), " here."];
  return ["The AI was given this code."];
}

function clearCode() {
  $("tabs").replaceChildren();
  $("why").replaceChildren();
  $("path").textContent = $("status-file").textContent = "";
  $("code-link").hidden = true;
  $("lines").replaceChildren();
  $("lines").dataset.path = "";
  showIdeas();
}

function showTabs() {
  $("tabs").replaceChildren(
    ...current.tabs.map((place) => {
      const name = fileName(place.path);
      const isOpen = place === current.place;
      const open = make("button", { type: "button", textContent: name, title: place.path, onclick: () => showPlace(place) });
      open.setAttribute("aria-pressed", isOpen);
      const tab = make("div", { className: isOpen ? "tab open" : "tab" }, open);
      if (current.tabs.length > 1) {
        const close = make("button", { type: "button", className: "close", textContent: "×", onclick: () => closeTab(place) });
        close.setAttribute("aria-label", `Close ${name}`);
        tab.append(close);
      }
      return tab;
    }),
  );
  $("tabs").querySelector(".open").scrollIntoView({ block: "nearest", inline: "nearest" });
}

function closeTab(place) {
  const index = current.tabs.indexOf(place);
  current.tabs.splice(index, 1);
  if (place === current.place) showPlace(current.tabs[Math.max(0, index - 1)]);
  else showTabs();
}

function showCode(text, place) {
  const container = $("lines");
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

// ---- Questions ----

const EXPLAIN_ISSUE = /^(please )?explain (this|the) issue\b/i;
const MAX_BODY = 6000; // More of an issue does not fit into the prompt.
let asking = null; // Stops the answer that is being written.
let exchanges = []; // Questions and answers that a follow-up can refer to.

function resetChat() {
  asking?.abort();
  exchanges = [];
  $("chat").replaceChildren();
  $("ask").reset();
}

function showIdeas() {
  const { place, guide } = current;
  const isIdle = !$("chat").childElementCount;
  $("ideas").hidden = !isIdle;
  if (!isIdle) return;
  const ideas = [["Explain this issue in simple words", explain]];
  if (place) {
    const name = place.name === place.path ? fileName(place.path) : place.name.split(".").pop();
    ideas.push([`What does ${name} do?`, ask]);
    if (guide.places.includes(place)) ideas.push([`How could ${name} cause this issue?`, ask]);
  }
  $("ideas").replaceChildren(
    ...ideas.map(([text, run]) => make("button", { type: "button", textContent: text, onclick: () => run(text) })),
  );
}

function ask(question) {
  const { guide, place } = current;
  const { title, body, repo } = guide.issue;
  const request = {
    repo,
    question,
    title: title.slice(0, 300),
    body: body.slice(0, MAX_BODY),
    about: place && { path: place.path, line: place.start },
    history: exchanges.slice(-2),
  };
  return converse(question, (onText, signal) => api.ask(request, onText, signal));
}

function explain(question) {
  const { title, body } = current.guide.issue;
  const request = { title: title.slice(0, 300), body: body.slice(0, MAX_BODY) };
  return converse(question, (onText, signal) => api.explain(request, onText, signal));
}

/** Shows a question, and the answer while it is being written. */
async function converse(question, answer) {
  asking?.abort();
  const mine = (asking = new AbortController());
  const { signal } = mine;
  const waiting = make("p", { className: "waiting", textContent: "Reading... On a small computer, the first words can take a minute." });
  const reply = make("div", { className: "answer" }, waiting);
  const chat = $("chat");
  chat.append(make("div", { className: "question", textContent: question }), reply);
  chat.setAttribute("aria-busy", true); // Screen readers wait for the whole answer.
  $("ideas").hidden = true;
  setAsking(true);
  chat.scrollTop = chat.scrollHeight;

  let text = "";
  let isDrawing = false;
  const draw = (sources) => {
    // Follow the text, unless someone has scrolled up to read.
    const follows = chat.scrollHeight - chat.scrollTop - chat.clientHeight < 60;
    const mentions = new Map(sources?.mentions.map((mention) => [mention.text, mention]));
    reply.replaceChildren(...render(text, mentions, (mention) => showPlace(mention, { scroll: true })));
    if (sources) reply.append(...sourcesOf(sources));
    if (follows) chat.scrollTop = chat.scrollHeight;
  };
  const onText = (part) => {
    text += part;
    if (isDrawing) return;
    isDrawing = true;
    requestAnimationFrame(() => {
      isDrawing = false;
      if (asking === mine && !signal.aborted) draw();
    });
  };

  try {
    const sources = await answer(onText, signal);
    if (signal.aborted) return;
    asking = null;
    draw(sources);
    exchanges.push({ question: question.slice(0, 2000), answer: text.slice(0, 2000) });
  } catch (error) {
    if (asking === mine) asking = null;
    if (text) draw();
    else reply.replaceChildren();
    if (signal.aborted) reply.append(make("p", { className: "hint", textContent: "Stopped." }));
    else reply.append(make("p", { className: "error", textContent: error.message }));
  }
  if (!asking) {
    setAsking(false);
    chat.setAttribute("aria-busy", false);
  }
}

function sourcesOf({ mentions, sources, unknown }) {
  const parts = [];
  if (unknown.length) {
    const names = `Careful: ${unknown.join(", ")} ${unknown.length === 1 ? "is" : "are"} nowhere in this project.`;
    parts.push(make("p", { className: "warning", textContent: `${names} The AI may have made this up.` }));
  }
  if (mentions.length) {
    parts.push(make("p", { className: "hint", textContent: "Click a name to see it in the code. Small AI models often get details wrong, so check them there." }));
  } else if (sources.length) {
    const buttons = sources.slice(0, 3).map((source) =>
      make("button", { type: "button", title: source.name, textContent: `${fileName(source.path)}:${source.start}`, onclick: () => showPlace(source, { scroll: true }) }),
    );
    parts.push(
      make("p", { className: "hint", textContent: "The AI was given this code. Small AI models often get details wrong, so check them there:" }),
      make("div", { className: "sources" }, ...buttons),
    );
  }
  return parts;
}

function setAsking(isAsking) {
  const button = $("ask").lastElementChild;
  button.textContent = isAsking ? "Stop" : "Ask";
  button.classList.toggle("stop", isAsking);
}

$("ask").addEventListener("submit", (event) => {
  event.preventDefault();
  if (asking) return asking.abort();
  const question = event.target.elements.question.value.trim();
  if (!question || !current.guide) return;
  event.target.reset();
  if (EXPLAIN_ISSUE.test(question)) explain(question);
  else ask(question);
});

// ---- Keys: "/" for a new issue, and 1 to 5 for the places ----

document.addEventListener("keydown", (event) => {
  if (event.target.matches("input") || event.ctrlKey || event.metaKey || event.altKey) return;
  if (event.key === "/") {
    const input = [...document.querySelectorAll("[data-search] input")].find((i) => i.offsetParent);
    if (!input) return;
    event.preventDefault();
    input.focus();
    input.select();
  } else if (document.body.dataset.screen === "result" && /^[1-5]$/.test(event.key)) {
    $("places").children[event.key - 1]?.querySelector("button")?.click();
  }
});

// ---- Start ----

for (const gutter of document.querySelectorAll(".gutter")) {
  gutter.append(...Array.from({ length: 40 }, (_, i) => make("div", { textContent: i + 1 })));
}
showTheme();
openAddress();
api
  .about()
  .then(({ model, place }) => {
    $("status-ai").textContent = `AI: ${model} on ${place}`;
  })
  .catch(() => {}); // Only a detail in the status bar.
