// Run with `npm test`.
import assert from "node:assert/strict";
import { test } from "node:test";
import { glued, glueText, groupOf, navOrder, pageTitle, pyFormat, resolveEntry, type NavGroup } from "../src/sitePages.ts";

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
