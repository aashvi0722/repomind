// Run with: node --test tests/highlight.test.mjs
import assert from "node:assert/strict";
import { test } from "node:test";

import { highlight } from "../src/repomind/web/highlight.js";

const kinds = (code) =>
  highlight(code).map((line) => line.filter(([kind]) => kind).map(([kind, text]) => `${kind}:${text}`));

test("never loses or changes text", () => {
  for (const code of [
    "",
    "\n\n",
    "x = 1",
    "'''",
    '"""a\nb"""c = "d',
    "f'{x}' r\"\\d\" b'''x'''",
    "'unfinished",
    'x = "\\"" # "',
    "é = '日本' + 𝕏",
    "@a.b\ndef c(): pass",
  ]) {
    const text = highlight(code).map((line) => line.map(([, part]) => part).join(""));
    assert.equal(text.join("\n"), code);
  }
});

test("knows the parts of Python", () => {
  assert.deepEqual(kinds("def add(self, n=1): # sum"), [
    ["keyword:def", "call:add", "self:self", "number:1", "comment:# sum"],
  ]);
  assert.deepEqual(kinds("@cached\nx.if_ = defined"), [["decorator:@cached"], []]);
  assert.deepEqual(kinds('x = "# no" + \'it\\\'s\''), [['string:"# no"', "string:'it\\'s'"]]);
});

test("follows strings over several lines", () => {
  assert.deepEqual(kinds('"""One\ndef two\n"""\ndef three(): pass'), [
    ['string:"""One'],
    ["string:def two"],
    ['string:"""'],
    ["keyword:def", "call:three", "keyword:pass"],
  ]);
  assert.deepEqual(kinds('"""One line""" + x'), [['string:"""One line"""']]);
});

test("long lines stay fast", () => {
  const start = performance.now();
  highlight(`${"'\\".repeat(50_000)}\n${"a".repeat(200_000)}\n${'"""'.repeat(20_000)}`);
  assert.ok(performance.now() - start < 2_000);
});
