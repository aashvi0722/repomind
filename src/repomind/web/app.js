import { render } from "./answer.js";
import * as api from "./api.js";
import { showCode } from "./code.js";
import { $, breakable, fileName, make } from "./dom.js";
import { languageName } from "./highlight.js";

const EXAMPLES = [
  { link: "pallets/flask", title: "A web framework for Python" },
  { link: "psf/requests#3829", title: "Session.verify=False ignored when REQUESTS_CA_BUNDLE is set" },
];
const MAX_RECENT = 5;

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

function recentLinks() {
  try {
    const saved = JSON.parse(localStorage.getItem("recent"));
    const isValid = (item) => typeof item?.link === "string" && typeof item?.title === "string";
    return Array.isArray(saved) ? saved.filter(isValid) : [];
  } catch {
    return [];
  }
}

function remember(link, title) {
  const others = recentLinks().filter((item) => item.link !== link);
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
  const recent = recentLinks();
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

/** Turns psf/requests#3829 into /psf/requests/issues/3829, and leaves psf/requests alone. */
const pathOf = (link) => `/${link.replace("#", "/issues/")}`;

async function open(link, { isNew = true } = {}) {
  search.abort();
  search = new AbortController();
  const { signal } = search;
  current.link = link;
  $("searched").textContent = link;
  $("steps").replaceChildren();
  $("error").textContent = "";
  showScreen("searching");
  try {
    const onStep = (step) => $("steps").append(make("li", { textContent: step }));
    const opened = await api.open(link, onStep, signal);
    if (signal.aborted) return;
    resetChat();
    show(opened, isNew);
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
    if (link) open(link);
  });
}

function openAddress() {
  if (location.pathname === "/") {
    current.link = "";
    showHome();
  } else {
    open(`github.com${location.pathname}`, { isNew: false });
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
  repo: "",
  code: null, // The version of the project: commit, files and url.
  issue: null, // Missing while someone looks at a whole project.
  overview: null,
  place: null, // What the code panel shows: a path and lines, and why.
  tabs: [], // One place for every open file.
  files: new Map(), // Promises of the text of files, by path.
};

/** Shows a project or an issue that was opened. */
function show({ repo, code, issue = null, overview = null, results }, isNew) {
  const name = issue ? `${repo}#${issue.number}` : repo;
  const title = issue?.title ?? overview.project?.description ?? "";
  remember(name, title);
  if (location.pathname !== pathOf(name)) {
    history[isNew ? "pushState" : "replaceState"](null, "", pathOf(name));
  }
  document.title = `${issue?.title ?? repo} - RepoMind`;
  const link = `github.com${pathOf(name)}`;
  Object.assign(current, { link, repo, code, issue, overview, place: null, tabs: [], files: new Map() });

  $("project-card").hidden = $("open-issues").hidden = Boolean(issue);
  $("issue-card").hidden = !issue;
  $("results").hidden = !issue;
  $("ask-title").textContent = `Ask about this ${issue ? "issue" : "project"}`;
  $("status-code").textContent = `${repo} at ${code.commit.slice(0, 7)}, ${code.files.toLocaleString("en")} files read`;
  showScreen("result");
  if (issue) {
    showIssue(issue);
    showResults(results);
  } else {
    showProject(overview);
  }
}

function showResults({ places, tests }) {
  const { issue } = current;
  $("results").hidden = false;
  $("places-title").textContent = issue ? "Likely places, best first" : "Found in the code, best first";
  const none = (text) => make("li", { className: "none", textContent: text });
  const hint = issue
    ? "No matching code found. The issue may be about something that is not in the code, such as the documentation."
    : "Nothing found. Try words that could appear in the code.";
  $("places").replaceChildren(...(places.length ? places.map((place, i) => placeButton(place, i + 1)) : [none(hint)]));
  $("tests").replaceChildren(...(tests.length ? tests.map((place) => placeButton(place)) : [none("No matching tests found.")]));
  const first = places[0] ?? tests[0];
  if (first) showPlace(first);
  else showNoPlace();
}

// ---- An issue ----

function showIssue(issue) {
  $("to-project").textContent = `All about ${current.repo}`;
  $("to-project").href = pathOf(current.repo);
  $("issue-link").textContent = `${current.repo} #${issue.number}`;
  $("issue-link").href = issue.url;
  $("issue-title").textContent = issue.title;
  $("issue-state").textContent = describeState(issue);
  $("issue-body").textContent = issue.body || "This issue has no description.";
  $("pulls").replaceChildren(
    ...issue.pulls.map(({ number, title, url, state }) =>
      make("li", {}, "Pull request ", make("a", { href: url, target: "_blank", rel: "noopener", textContent: `#${number}` }), ` (${state}) mentions it: ${title}`),
    ),
  );
  const { comments } = issue;
  $("comments-details").hidden = !comments.length;
  $("comments-details").firstElementChild.textContent = `Read ${comments.length === 1 ? "the comment" : `${comments.length} comments`}`;
  $("comments").replaceChildren(
    ...comments.flatMap(({ author, is_maintainer, text }) => [
      make("strong", { textContent: is_maintainer ? `${author}, maintainer` : author }),
      make("p", { textContent: text }),
    ]),
  );
  for (const details of $("issue-card").querySelectorAll("details")) details.open = false;
}

function describeState({ open, assigned, labels, pulls }) {
  const facts = [];
  if (!open) facts.push("Closed, so the code may already be fixed.");
  else if (assigned) facts.push("Open, but someone is already assigned.");
  else if (pulls.some(({ state }) => state === "open")) facts.push("Open, but someone may already work on it.");
  else facts.push("Open, and nobody is assigned.");
  if (labels.length) facts.push(`Labels: ${labels.join(", ")}.`);
  return facts.join(" ");
}

/** Writes the discussion for the AI. Maintainers know most, so they come first. */
function discussionText({ comments, pulls }) {
  const inOrder = [...comments.filter((c) => c.is_maintainer), ...comments.filter((c) => !c.is_maintainer)];
  return [
    ...pulls.map(({ number, title, state }) => `Pull request #${number} (${state}): ${title}`),
    ...inOrder.map(({ author, is_maintainer, text }) => `${author}${is_maintainer ? " (maintainer)" : ""}: ${text.slice(0, 400)}`),
  ].join("\n");
}

// ---- A project ----

function showProject(overview) {
  $("project-link").href = current.code.url;
  $("project-name").textContent = current.repo;
  $("project-description").textContent = overview.project?.description ?? "";
  $("find").reset();
  $("open-issue").reset();
  $("overview").replaceChildren(...describeProject(overview));
  $("overview").scrollTop = 0;
  showNoPlace();
  showOpenIssues(current.repo);
}

function describeProject({ project, languages, folders, contributing, readme }) {
  const { url, commit } = current.code;
  const link = (text, href) => make("a", { href, textContent: text, target: "_blank", rel: "noopener" });
  const files = (count) => `${count.toLocaleString("en")} ${count === 1 ? "file" : "files"}`;
  const facts = [];
  if (project) {
    facts.push(`${project.stars.toLocaleString("en")} stars`);
    if (project.license) facts.push(`${project.license} license`);
    if (project.topics.length) facts.push(`about ${project.topics.slice(0, 6).join(", ")}`);
  }
  const parts = [make("h2", { textContent: current.repo })];
  if (project?.is_archived) parts.push(make("p", { className: "warning", textContent: "This project is archived, so it accepts no changes any more." }));
  if (project?.description) parts.push(make("p", { textContent: project.description }));
  if (facts.length) parts.push(make("p", { className: "hint", textContent: facts.join(" · ") }));
  if (project?.homepage) parts.push(make("p", {}, link(project.homepage.replace(/^https:\/\/|\/$/g, ""), project.homepage)));
  parts.push(
    make("h3", { textContent: "How it is built" }),
    make("p", { textContent: `Written in ${languages.map(([name, count]) => `${name} (${files(count)})`).join(", ")}.` }),
    make("ul", { className: "folders" }, ...folders.map(([name, count]) => make("li", {}, make("span", { className: "mono", textContent: name }), make("span", { textContent: files(count) })))),
    make("h3", { textContent: "How to contribute" }),
    make("p", {}, ...(contributing ? ["Read the ", link("guide for contributors", `${url}/blob/${commit}/${contributing}`), " first, then pick an issue on the left."] : ["This project has no guide for contributors. Look at recently merged pull requests to see how people work here."])),
  );
  if (readme) {
    parts.push(make("h3", { textContent: "What it says about itself" }), ...render(readme), make("p", {}, link("Read everything on GitHub", `${url}#readme`)));
  }
  return parts;
}

async function showOpenIssues(repo) {
  $("issues").replaceChildren();
  $("issues-note").textContent = "Loading...";
  let note = "";
  try {
    const issues = await api.openIssues(repo);
    if (current.repo !== repo || current.issue) return;
    $("issues").replaceChildren(...issues.map(issueLink));
    if (!issues.length) note = "None right now.";
  } catch (error) {
    if (current.repo !== repo || current.issue) return;
    note = error.message;
  }
  $("issues-note").textContent = note;
  $("issues-note").hidden = !note;
}

function issueLink({ number, title, comments, is_for_beginners }) {
  const details = [`#${number}`];
  if (is_for_beginners) details.push("good for beginners");
  if (comments) details.push(`${comments} ${comments === 1 ? "comment" : "comments"}`);
  const anchor = make(
    "a",
    { href: pathOf(`${current.repo}#${number}`) },
    make("span", { className: "name", textContent: title }),
    make("span", { className: "where", textContent: details.join(", ") }),
  );
  return make("li", {}, anchor);
}

$("find").addEventListener("submit", async (event) => {
  event.preventDefault();
  const words = event.target.elements.words.value.trim();
  const { repo } = current;
  if (!words) return;
  try {
    const results = await api.search(repo, words);
    if (current.repo === repo && !current.issue) showResults(results);
  } catch (error) {
    showResults({ places: [], tests: [] });
    $("places").replaceChildren(make("li", { className: "none error", textContent: error.message }));
  }
});

$("open-issue").addEventListener("submit", (event) => {
  event.preventDefault();
  const number = event.target.elements.number.value.replace("#", "").trim();
  if (/^\d{1,9}$/.test(number)) open(`${current.repo}#${number}`);
});

// ---- The code panel ----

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
    const text = api.readFile(current.repo, path);
    text.catch(() => current.files.delete(path)); // So that it can be tried again.
    current.files.set(path, text);
  }
  return current.files.get(path);
}

async function showPlace(place, { scroll = false } = {}) {
  const { code } = current;
  current.place = place;
  $("result").dataset.panel = "code";
  const tab = current.tabs.findIndex(({ path }) => path === place.path);
  if (tab < 0) current.tabs.push(place);
  else current.tabs[tab] = place;

  $("path").textContent = place.path;
  const path = place.path.split("/").map(encodeURIComponent).join("/");
  $("code-link").href = `${code.url}/blob/${code.commit}/${path}#L${place.start}-L${place.end}`;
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
    showCode($("lines"), text, place);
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
  const subject = current.issue ? "issue" : "search";
  const words = list.length ? ["It shares ", ...list, ` with the ${subject}.`] : [];
  if (reason === "trace") return [`The error in the ${subject} passes through this code. `, ...words];
  if (reason === "name") return [`The ${subject} mentions `, make("strong", { textContent: name.split(".").pop() }), ". ", ...words];
  if (reason === "words") return words;
  if (text) return ["The answer mentions ", make("strong", { textContent: text }), " here."];
  return ["The AI was given this code."];
}

/** Shows what a project is about, or nothing if there is no code for an issue. */
function showNoPlace() {
  current.place = null;
  $("result").dataset.panel = current.overview ? "overview" : "empty";
  $("status-file").textContent = "";
  for (const button of document.querySelectorAll(".places button")) button.setAttribute("aria-pressed", false);
  showTabs();
  showIdeas();
}

function showTabs() {
  const tabs = current.tabs.map((place) => {
    const name = fileName(place.path);
    const canClose = current.tabs.length > 1 || current.overview;
    return makeTab(name, place === current.place, () => showPlace(place), canClose && (() => closeTab(place)), place.path);
  });
  if (current.overview) tabs.unshift(makeTab("About", !current.place, showNoPlace));
  $("tabs").replaceChildren(...tabs);
  $("tabs").querySelector(".open")?.scrollIntoView({ block: "nearest", inline: "nearest" });
}

function makeTab(name, isOpen, open, close, title = "") {
  const button = make("button", { type: "button", textContent: name, title, onclick: open });
  button.setAttribute("aria-pressed", isOpen);
  const tab = make("div", { className: isOpen ? "tab open" : "tab" }, button);
  if (close) {
    const cross = make("button", { type: "button", className: "close", textContent: "×", onclick: close });
    cross.setAttribute("aria-label", `Close ${name}`);
    tab.append(cross);
  }
  return tab;
}

function closeTab(place) {
  const index = current.tabs.indexOf(place);
  current.tabs.splice(index, 1);
  const next = current.tabs[Math.max(0, index - 1)];
  if (place !== current.place) showTabs();
  else if (next) showPlace(next);
  else showNoPlace();
}

// ---- Questions ----

const EXPLAIN_ISSUE = /^(please )?explain (this|the) issue\b/i;
const OTHER_ISSUE = /(?:\bissue (?:number )?#?|(?:^|\s)#)(\d{1,9})\b/i;
const WHAT_IS_IT = /\b(explain|about|summar\w+|what is|what's|mean)\b/i;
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
  const { place, issue } = current;
  const isIdle = !$("chat").childElementCount;
  $("ideas").hidden = !isIdle;
  if (!isIdle) return;
  const name = place && (place.name === place.path ? fileName(place.path) : place.name.split(".").pop());
  const ideas = issue
    ? ["Explain this issue in simple words", issue.comments.length && "What did people say about it?", place && `How could ${name} cause this issue?`]
    : ["What does this project do?", place ? `What does ${name} do?` : "How is this project organised?", "How do I start contributing?"];
  $("ideas").replaceChildren(
    ...ideas.filter(Boolean).map((text) => make("button", { type: "button", textContent: text, onclick: () => ask(text) })),
  );
}

/** Answers a question. If it is about another issue of the project, that one is opened first. */
function ask(question) {
  const number = Number(OTHER_ISSUE.exec(question)?.[1]);
  const isOther = number && number !== current.issue?.number;
  return converse(question, async (onText, signal) => {
    if (isOther) {
      const opened = await api.open(`${current.repo}#${number}`, () => {}, signal);
      if (signal.aborted) return;
      show(opened, true);
    }
    const { issue } = current;
    if (issue && (EXPLAIN_ISSUE.test(question) || (isOther && WHAT_IS_IT.test(question)))) {
      return api.explain(aboutIssue(issue), onText, signal);
    }
    return api.ask({ ...describeQuestion(), question }, onText, signal);
  });
}

function aboutIssue(issue) {
  return {
    title: issue.title.slice(0, 300),
    body: issue.body.slice(0, MAX_BODY),
    discussion: discussionText(issue).slice(0, MAX_BODY),
  };
}

function describeQuestion() {
  const { repo, issue, place, overview } = current;
  return {
    repo,
    ...(issue ? aboutIssue(issue) : { description: (overview.project?.description ?? "").slice(0, 300) }),
    about: place && { path: place.path, line: place.start },
    history: exchanges.slice(-2),
  };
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
    // Without open code, an answer is easier to follow next to what it is about.
    const first = sources?.mentions[0];
    if (first && !current.place && !current.issue) showPlace(first);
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
  } else {
    parts.push(make("p", { className: "hint", textContent: "Based on what the project says about itself. Small AI models often get details wrong." }));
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
  if (!question || !current.repo) return;
  event.target.reset();
  ask(question);
});

// ---- Keys: "/" for a new link, and 1 to 5 for the places ----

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
