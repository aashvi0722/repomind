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

/** Finds the code for an issue. Calls onStep while it works, and returns the guide. */
export async function openIssue(link, onStep, signal) {
  const response = await post("/api/issue", { link }, signal);
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let rest = "";
  for (;;) {
    const { done, value } = await reader.read().catch((error) => {
      if (error.name === "AbortError") throw error;
      throw new Error(OFFLINE);
    });
    if (done) throw new Error(OFFLINE);
    const lines = (rest + value).split("\n");
    rest = lines.pop();
    for (const line of lines) {
      const message = JSON.parse(line);
      if (message.error) throw new Error(message.error);
      if (message.guide) return message.guide;
      onStep(message.step);
    }
  }
}

export async function readFile(repo, path) {
  const response = await request(`/api/file?${new URLSearchParams({ repo, path })}`);
  return (await response.json()).text;
}

export async function ask(question, signal) {
  return (await post("/api/ask", question, signal)).json();
}

export async function about() {
  return (await request("/api/about")).json();
}
