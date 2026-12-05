// Run with `npm test`.
import assert from "node:assert/strict";
import { test } from "node:test";
import { globPattern, glued, glueText, groupOf, navOrder, pageTitle, pyFormat, resolveEntry, type NavGroup } from "../src/sitePages.ts";

const PAGES = ["index_toc.md", "literature.md", "notes/index.md", "notes/units.md", "notes/tips_duration.md", "plan/index.md", "plan/r1.md", "data_sources.md"];

test("a toctree entry names a page as Sphinx reads a document's name", () => {
  assert.deepEqual(resolveEntry("literature", "index_toc.md", PAGES), ["literature.md"]);
  assert.deepEqual(resolveEntry("literature.md", "index_toc.md", PAGES), ["literature.md"]);
  assert.deepEqual(resolveEntry("notes/index", "index_toc.md", PAGES), ["notes/index.md"]);
  // relative to the page it is written on
  assert.deepEqual(resolveEntry("units", "notes/index.md", PAGES), ["notes/units.md"]);
  assert.deepEqual(resolveEntry("../literature", "notes/index.md", PAGES), ["literature.md"]);
  // from the site folder with a leading /
  assert.deepEqual(resolveEntry("/plan/r1", "notes/index.md", PAGES), ["plan/r1.md"]);
  // none: missing, climbing out, self, a web address
  assert.deepEqual(resolveEntry("goals", "index_toc.md", PAGES), []);
  assert.deepEqual(resolveEntry("../../x", "notes/index.md", PAGES), []);
  assert.deepEqual(resolveEntry("self", "notes/index.md", PAGES), []);
  assert.deepEqual(resolveEntry("https://example.org", "notes/index.md", PAGES), []);
});

test("a glob entry names every page it matches, sorted, but its own", () => {
  assert.deepEqual(resolveEntry("*", "notes/index.md", PAGES, true), ["notes/tips_duration.md", "notes/units.md"]);
  assert.deepEqual(resolveEntry("*", "notes/index.md", PAGES, false), []);
});

test("a page's title is its first heading, whole", () => {
  const long = "# Meeting Notes — Duration in the Repo Market (October 22, 2026)\n\ntext";
  assert.equal(pageTitle("meetings/2026-10-22.md", long), "Meeting Notes — Duration in the Repo Market (October 22, 2026)");
  assert.equal(pageTitle("notes/tips_duration.md", "no heading"), "tips duration");
});

test("the order of the page list, and the group a page is in", () => {
  const nav: NavGroup[] = [
    { caption: "The paper", items: [{ page: "plan/index.md", children: [{ page: "plan/r1.md" }] }, { page: "literature.md" }] },
    { caption: "Notes", items: [{ page: "notes/index.md" }, { url: "https://example.org", title: "Web" }] },
  ];
  assert.deepEqual(navOrder(nav), ["plan/index.md", "plan/r1.md", "literature.md", "notes/index.md"]);
  assert.equal(groupOf(nav, "plan/r1.md")?.caption, "The paper");
  assert.equal(groupOf(nav, "data_sources.md"), undefined);
});

test("Python format specs, as {glue:text}`name:spec` gives them", () => {
  assert.equal(pyFormat(0.296784255683741, ".0%"), "30%");
  assert.equal(pyFormat(0.296784255683741, ".1%"), "29.7%");
  assert.equal(pyFormat(3.14159, ".2f"), "3.14");
  assert.equal(pyFormat(1234567.891, ",.1f"), "1,234,567.9");
  assert.equal(pyFormat(-2.5, ".1f"), "-2.5");
  assert.equal(pyFormat(2.5, "+.1f"), "+2.5");
  assert.equal(pyFormat(42, "d"), "42");
  assert.equal(pyFormat(42, ">5d"), "   42");
  assert.equal(pyFormat(42, "05d"), "00042");
  assert.equal(pyFormat(12345.678, ".2e"), "1.23e+04");
  assert.equal(pyFormat(1.5, "nonsense"), undefined);
});

test("a glued value is pasted as myst-nb pastes it: text without its quotes, a number formatted", () => {
  const glue = {
    stock_list: { text: "'Apple, Microsoft, Disney'" },
    example_vol: { text: "0.296784255683741" },
    sample_start: { text: "1990" },
    "a:b": { text: "colon" },
  };
  assert.equal(glueText(glue, "stock_list"), "Apple, Microsoft, Disney");
  assert.equal(glueText(glue, "example_vol:.0%"), "30%");
  assert.equal(glueText(glue, "sample_start"), "1990");
  assert.equal(glueText(glue, "stock_list:.1f"), "Apple, Microsoft, Disney", "a spec on text leaves the text");
  assert.equal(glueText(glue, "a:b"), "colon", "a name may hold a colon");
  assert.equal(glueText(glue, "missing"), undefined);
  assert.equal(glued(glue, "example_vol:.0%")[1], ".0%");
});

test("a glob reads as Sphinx reads it: * within a folder, ** across, a lone [ as itself", () => {
  const pages = ["a.md", "sub/b.md", "guide/index.md", "a[x.md", "ab.md"];
  assert.deepEqual(resolveEntry("*", "index_toc.md", pages, true), ["a.md", "a[x.md", "ab.md"]);
  assert.deepEqual(resolveEntry("**", "index_toc.md", pages, true), ["a.md", "a[x.md", "ab.md", "guide/index.md", "sub/b.md"]);
  assert.deepEqual(resolveEntry("a[*", "index_toc.md", pages, true), ["a[x.md"]);
  assert.deepEqual(resolveEntry("a[bc]", "index_toc.md", pages, true), ["ab.md"]);
  assert.equal(globPattern("a[!b]").test("a/"), false);
  assert.equal(globPattern("(.+").test("(.+"), true);
});

test("a format spec Python reads differently from JavaScript, or one JavaScript cannot do", () => {
  assert.equal(pyFormat(1234567, ".3g"), "1.23e+06");
  assert.equal(pyFormat(1e20, "g"), "1e+20");
  assert.equal(pyFormat(0.0001234, "g"), "0.0001234");
  assert.equal(pyFormat(0.00001234, "g"), "1.234e-05");
  assert.equal(pyFormat(1.5, ".3g"), "1.5");
  assert.equal(pyFormat(1.5, "#.3g"), "1.50");
  assert.equal(pyFormat(1234.5, ".2"), "1.2e+03");
  assert.equal(pyFormat(12, ".3"), "12.0");
  assert.equal(pyFormat(1234567, ","), "1,234,567.0", "a float keeps its .0");
  assert.equal(pyFormat(1234567, ",", true), "1,234,567", "an integer does not");
  assert.equal(pyFormat(1e16, ""), "1e+16");
  assert.equal(pyFormat(5, ".2", true), undefined, "Python allows no precision on an integer");
  assert.equal(pyFormat(1.5, ".200f"), undefined, "past what JavaScript formats: the text instead");
  assert.equal(glueText({ x: { text: "1.5" } }, "x:.200f"), "1.5");
  assert.equal(glueText({ n: { text: "1234567" } }, "n:,"), "1,234,567");
});
