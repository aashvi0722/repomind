// Splits code into coloured parts. It returns text, never HTML.

const PYTHON = {
  keywords:
    "and as assert async await break case class continue def del elif else except finally for from " +
    "global if import in is lambda match None nonlocal not or pass raise return True False try while with yield",
  self: "self cls",
  comment: /#.*/,
  // Strings can start with letters, such as f"" and rb"".
  string: /\b[rbfuRBFU]{1,2}(?="|')/,
  long: { '"""': '"""', "'''": "'''" },
};

const JAVASCRIPT = {
  keywords:
    "abstract any as async await boolean break case catch class const continue debugger declare default " +
    "delete do else enum export extends false finally for from function get if implements import in " +
    "instanceof interface keyof let namespace new null number of private protected public readonly return " +
    "set static string super switch throw true try type typeof undefined unknown var void while yield",
  self: "this",
  comment: /\/\/.*/,
  long: { "/*": "*/", "`": "`" },
};

const JAVA = {
  keywords:
    "abstract assert boolean break byte case catch char class const continue default do double else enum " +
    "extends false final finally float for if implements import instanceof int interface long native new " +
    "null package permits private protected public record return sealed short static strictfp switch " +
    "synchronized throw throws transient true try var void volatile while yield",
  self: "this super",
  comment: /\/\/.*/,
  long: { "/*": "*/", '"""': '"""' },
};

const GO = {
  keywords:
    "any bool break byte case chan const continue default defer else error fallthrough false float64 for " +
    "func go goto if import int int64 interface map nil package range return rune select string struct " +
    "switch true type uint uint64 var",
  self: "",
  comment: /\/\/.*/,
  long: { "/*": "*/", "`": "`" },
};

const CPP = {
  keywords:
    "alignas auto bool break case catch char class const constexpr continue decltype default delete do " +
    "double else enum explicit extern false float for friend if inline int long mutable namespace new " +
    "noexcept nullptr NULL operator private protected public return short signed size_t sizeof static struct " +
    "switch template throw true try typedef typename union unsigned using virtual void volatile while",
  self: "this",
  comment: /\/\/.*/,
  decorator: /(?<=^\s*)#\s*\w+/, // Such as #include.
  long: { "/*": "*/" },
};

const LANGUAGES = [
  ["Python", PYTHON, "py"],
  ["JavaScript", JAVASCRIPT, "js jsx mjs cjs"],
  ["TypeScript", JAVASCRIPT, "ts tsx mts cts"],
  ["Java", JAVA, "java"],
  ["Go", GO, "go"],
  ["C", CPP, "c h"],
  ["C++", CPP, "cc cpp cxx hh hpp hxx"],
];

function languageOf(path) {
  const suffix = path.split(".").pop();
  return LANGUAGES.find(([, , suffixes]) => suffixes.split(" ").includes(suffix)) ?? LANGUAGES[0];
}

export const languageName = (path) => languageOf(path)[0];

const escape = (text) => text.replace(/[.*+?^${}()|[\]\\/]/g, "\\$&");
const anyOf = (words) => words.split(" ").join("|") || "(?!)";

function buildTokens({ keywords, self, comment, string, decorator, long }) {
  const prefix = string ? `(?:${string.source})?` : "";
  const parts = [
    `(?<long>${prefix}(?:${Object.keys(long).map(escape).join("|")}))`,
    `(?<comment>${comment.source})`,
    `(?<string>${prefix}(?:"(?:\\\\.|[^"\\\\])*"?|'(?:\\\\.|[^'\\\\])*'?))`,
    `(?<decorator>${(decorator ?? /(?<=^\s*)@[\w.]+/).source})`,
    `(?<keyword>(?<![.\\w])(?:${anyOf(keywords)})\\b)`,
    `(?<self>\\b(?:${anyOf(self)})\\b)`,
    "(?<number>\\b\\d[\\w.]*)",
    "(?<call>\\b[A-Za-z_]\\w*(?=\\())",
    "\\w+",
  ];
  return new RegExp(parts.join("|"), "g");
}

const tokens = new Map();

/** Returns the parts of every line, as [kind, text]. The kind of ordinary code is "". */
export function highlight(code, path) {
  const [, language] = languageOf(path);
  if (!tokens.has(language)) tokens.set(language, buildTokens(language));
  const token = tokens.get(language);
  let closing = ""; // Set while inside a string or comment that spans several lines.
  let kind = "";
  return code.split("\n").map((line) => {
    const parts = [];
    let position = 0;
    const add = (name, end) => {
      if (end > position) parts.push([name, line.slice(position, end)]);
      position = end;
    };
    const addLong = (from) => {
      const end = line.indexOf(closing, from);
      add(kind, end < 0 ? line.length : end + closing.length);
      if (end >= 0) closing = "";
    };

    if (closing) addLong(0);
    token.lastIndex = position;
    for (let match; !closing && (match = token.exec(line)); token.lastIndex = position) {
      const name = Object.keys(match.groups).find((group) => match.groups[group] !== undefined);
      add("", match.index);
      if (name === "long") {
        const opening = Object.keys(language.long).find((start) => match[0].endsWith(start));
        closing = language.long[opening];
        kind = opening === "/*" ? "comment" : "string";
        addLong(match.index + match[0].length);
      } else {
        add(name ?? "", match.index + match[0].length);
      }
    }
    add("", line.length);
    return joined(parts);
  });
}

/** Joins neighbours of the same kind, so that the page needs fewer elements. */
function joined(parts) {
  const result = [];
  for (const [kind, text] of parts) {
    if (result.at(-1)?.[0] === kind && !kind) result.at(-1)[1] += text;
    else result.push([kind, text]);
  }
  return result;
}
