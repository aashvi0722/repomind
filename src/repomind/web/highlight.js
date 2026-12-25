// Splits Python code into coloured parts. It returns text, never HTML.

const KEYWORDS =
  "and as assert async await break case class continue def del elif else except finally for from " +
  "global if import in is lambda match None nonlocal not or pass raise return True False try while with yield";

const TOKEN = new RegExp(
  [
    /(?<comment>#.*)/,
    /(?<string>\b[rbfuRBFU]{0,2}(?:"""|''')|\b[rbfuRBFU]{0,2}(?:"(?:\\.|[^"\\])*"?|'(?:\\.|[^'\\])*'?)|"""|'''|"(?:\\.|[^"\\])*"?|'(?:\\.|[^'\\])*'?)/,
    /(?<decorator>(?<=^\s*)@[\w.]+)/,
    new RegExp(`(?<keyword>(?<![.\\w])(?:${KEYWORDS.replaceAll(" ", "|")})\\b)`),
    /(?<self>\b(?:self|cls)\b)/,
    /(?<number>\b\d[\w.]*)/,
    /(?<call>\b[A-Za-z_]\w*(?=\())/,
    /(?:\w+)/,
  ]
    .map((part) => part.source)
    .join("|"),
  "g",
);

/** Returns the parts of every line, as [kind, text]. The kind of ordinary code is "". */
export function highlight(code) {
  let quote = ""; // Set while inside a string that spans several lines.
  return code.split("\n").map((line) => {
    const parts = [];
    let position = 0;
    const add = (kind, end) => {
      if (end > position) parts.push([kind, line.slice(position, end)]);
      position = end;
    };
    const endOfString = (from) => {
      const end = line.indexOf(quote, from);
      if (end < 0) return line.length;
      const after = end + quote.length;
      quote = "";
      return after;
    };

    if (quote) add("string", endOfString(0));
    TOKEN.lastIndex = position;
    for (let match; (match = TOKEN.exec(line)); ) {
      const kind = Object.keys(match.groups).find((name) => match.groups[name] !== undefined);
      if (!kind) continue;
      add("", match.index);
      let end = TOKEN.lastIndex;
      if (kind === "string" && /("""|''')$/.test(match[0]) && match[0].length <= 5) {
        quote = match[0].slice(-3);
        end = endOfString(end);
      }
      add(kind, end);
      TOKEN.lastIndex = end;
    }
    add("", line.length);
    return parts;
  });
}
