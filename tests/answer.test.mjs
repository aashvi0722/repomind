import assert from "node:assert/strict";
import { test } from "node:test";

import { blocks, inline, mentionsIn } from "../src/repomind/web/answer.js";

test("splits paragraphs, lists and code", () => {
  const text = "# Title\nOne\ntwo\n\nThree:\n1. a\n   more\n- b\n```python\nx = 1\n\n- y\n```\nEnd";
  assert.deepEqual(blocks(text).map(({ kind, text }) => [kind, text]), [
    ["text", "**Title**"],
    ["text", "One two"],
    ["text", "Three:"],
    ["item", "a more"],
    ["item", "b"],
    ["code", "x = 1\n\n- y"],
    ["text", "End"],
  ]);
});

test("an answer that is still being written", () => {
  assert.deepEqual(blocks(""), []);
  assert.deepEqual(blocks("```py"), [{ kind: "code", text: "" }]);
  assert.deepEqual(blocks("```py\nx = "), [{ kind: "code", text: "x = " }]);
  assert.deepEqual(inline("a `b"), [{ kind: "text", text: "a `b" }]);
});

test("finds code and strong text, and leaves everything else alone", () => {
  assert.deepEqual(inline("a `b` **c** ![x](http://y) <b>"), [
    { kind: "text", text: "a " },
    { kind: "code", text: "b" },
    { kind: "text", text: " " },
    { kind: "strong", text: "c" },
    { kind: "text", text: " ![x](http://y) <b>" },
  ]);
});

test("links names, but ordinary words only in code", () => {
  const names = new Map([["verify", 1], ["cert_verify", 2], ["line 85", 3], ["HTTPAdapter", 4]]);
  assert.deepEqual(mentionsIn("cert_verify(verify)", true, names), ["cert_verify", "(", "verify", ")"]);
  assert.deepEqual(mentionsIn("To verify, cert_verify", false, names), ["To verify, ", "cert_verify"]);
  assert.deepEqual(mentionsIn("line 85, line 855", false, names), ["line 85", ", line 855"]);
  assert.deepEqual(mentionsIn("nothing", false, new Map()), ["nothing"]);
});
