import assert from "node:assert/strict";
import { test } from "node:test";

import { highlight, languageName } from "../src/repomind/web/highlight.js";

const kinds = (code, path = "a.py") =>
  highlight(code, path).map((line) => line.filter(([kind]) => kind).map(([kind, text]) => `${kind}:${text}`));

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
    "/* a\nb */ x = `c\n${d}` // e",
    "/*/ a */ b /**/ c `` d",
    "#include <a>\n  #  define B(x) x // y",
  ]) {
    for (const path of ["a.py", "a.js", "a.ts", "a.java", "a.go", "a.c", "a.hpp", "unknown"]) {
      const text = highlight(code, path).map((line) => line.map(([, part]) => part).join(""));
      assert.equal(text.join("\n"), code);
    }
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
  const code = `${"'\\".repeat(50_000)}\n${"a".repeat(200_000)}\n${'"""'.repeat(20_000)}\n${"/*".repeat(50_000)}`;
  for (const path of ["a.py", "a.js", "a.cpp"]) highlight(code, path);
  assert.ok(performance.now() - start < 2_000);
});

test("knows the parts of other languages", () => {
  assert.deepEqual(kinds("const x = this.add(`a\nb`); // sum", "a.ts"), [
    ["keyword:const", "self:this", "call:add", "string:`a"],
    ["string:b`", "comment:// sum"],
  ]);
  assert.deepEqual(kinds("/* a\n b */ func (s *Shop) Total() int {", "a.go"), [
    ["comment:/* a"],
    ["comment: b */", "keyword:func", "call:Total", "keyword:int"],
  ]);
  assert.deepEqual(kinds('#include "a.h"\nauto x = 1; # y', "a.cpp"), [
    ["decorator:#include", 'string:"a.h"'],
    ["keyword:auto", "number:1"],
  ]);
  assert.deepEqual(kinds('@Override public void run() {}', "A.java"), [
    ["decorator:@Override", "keyword:public", "keyword:void", "call:run"],
  ]);
  assert.deepEqual(kinds("x = 'it' # not // a comment", "a.py"), [["string:'it'", "comment:# not // a comment"]]);
});

test("names the language of a file", () => {
  const paths = ["a.py", "a/b.tsx", "a.min.js", "A.java", "a.go", "a.h", "a.cc"];
  assert.deepEqual(paths.map(languageName), ["Python", "TypeScript", "JavaScript", "Java", "Go", "C", "C++"]);
});
