// Talks to the RepoMind server on this computer.

const OFFLINE = "RepoMind has stopped. Start it again in the terminal.";

async function request(url, options) {
  let response;
  try {
    response = await fetch(url, options);
  } catch (error) {
    if (error.name === "AbortError") throw error;
    throw new Error(OFFLINE);
  }
  if (response.ok) return response;
  const reply = await response.json().catch(() => ({}));
  throw new Error(reply.error ?? "RepoMind could not do that. Please try again.");
}

function post(url, body, signal) {
  const headers = { "Content-Type": "application/json" };
  return request(url, { method: "POST", headers, body: JSON.stringify(body), signal });
}

/** Yields the messages of an answer that arrives bit by bit, one JSON object per line. */
async function* messages(url, body, signal) {
  const response = await post(url, body, signal);
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let rest = "";
  try {
    for (;;) {
      const { done, value } = await reader.read().catch((error) => {
        if (signal.aborted) throw error;
        throw new Error(OFFLINE);
      });
      if (done) return;
      const lines = (rest + value).split("\n");
      rest = lines.pop();
      for (const line of lines) {
        const message = JSON.parse(line);
        if (message.error) throw new Error(message.error);
        yield message;
      }
    }
  } finally {
    reader.cancel().catch(() => {}); // Lets the server stop as well.
  }
}

/** Finds the code for an issue. Calls onStep while it works, and returns the guide. */
export async function openIssue(link, onStep, signal) {
  for await (const { step, guide } of messages("/api/issue", { link }, signal)) {
    if (guide) return guide;
    onStep(step);
  }
  throw new Error(OFFLINE);
}

/** Asks the AI. Calls onText with every new part, and returns the sources. */
export async function ask(question, onText, signal) {
  for await (const { text, answer } of messages("/api/ask", question, signal)) {
    if (answer) return answer;
    onText(text);
  }
  throw new Error(OFFLINE);
}

export async function explain(issue, onText, signal) {
  for await (const { text } of messages("/api/explain", issue, signal)) onText(text);
}

export async function readFile(repo, path) {
  const response = await request(`/api/file?${new URLSearchParams({ repo, path })}`);
  return (await response.json()).text;
}

export async function about() {
  return (await request("/api/about")).json();
}
