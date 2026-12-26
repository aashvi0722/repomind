// Small helpers for the elements of the page.

export const $ = (id) => document.getElementById(id);

/** Creates an element. Text is always added as text, so nothing in it can become HTML. */
export function make(tag, properties = {}, ...children) {
  const { className, ...rest } = properties;
  const element = Object.assign(document.createElement(tag), rest);
  if (className) element.className = className;
  element.append(...children);
  return element;
}

export const fileName = (path) => path.split("/").pop();

/** Lets a long name break after "." and "_" instead of anywhere. */
export const breakable = (name) => name.split(/(?<=[._])/).flatMap((part) => [part, make("wbr")]);
