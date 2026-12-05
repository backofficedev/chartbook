// Run with `npm test`.
import assert from "node:assert/strict";
import { test } from "node:test";
import { globPattern, glued, glueText, groupOf, navOrder, pageTitle, resolveEntry, toctreeEntries, type NavGroup } from "../src/sitePages.ts";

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

test("a glued value is pasted as the writer formatted it, in Python, for each spec the notebook asks for", () => {
  const glue = {
    stock_list: { text: "'Apple, Microsoft, Disney'", formats: { "": "Apple, Microsoft, Disney" } },
    example_vol: { text: "0.296784255683741", formats: { ".0%": "30%", " .2f": " 0.30" } },
    sample_start: { text: "1990" },
    "a:b": { text: "colon" },
  };
  assert.equal(glueText(glue, "stock_list"), "Apple, Microsoft, Disney");
  assert.equal(glueText(glue, "example_vol:.0%"), "30%");
  assert.equal(glueText(glue, "example_vol: .2f"), " 0.30", "the spec as written: its space is a sign's");
  assert.equal(glueText(glue, "sample_start"), "1990");
  assert.equal(glueText(glue, "stock_list:.1f"), "Apple, Microsoft, Disney", "a spec the writer could not apply leaves the text");
  assert.equal(glueText(glue, "a:b"), "colon", "a name may hold a colon");
  assert.equal(glueText(glue, "nothing"), undefined);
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


test("a toctree lists as Sphinx lists it: a glob skips what an entry before it named, a titled entry is no pattern", () => {
  const pages = ["intro.md", "a.md", "b.md"];
  const found = (entries: { title?: string; target: string }[]) => toctreeEntries(entries, "index_toc.md", pages, true).flatMap((e) => e.found);
  assert.deepEqual(found([{ target: "intro" }, { target: "*" }]), ["intro.md", "a.md", "b.md"]);
  assert.deepEqual(found([{ target: "*" }, { target: "intro" }]), ["a.md", "b.md", "intro.md", "intro.md"], "an entry after the glob is still listed");
  assert.deepEqual(found([{ title: "All", target: "*" }]), []);
});

test("a heading of markers only falls back to the file's name", () => {
  assert.equal(pageTitle("a/my_page.md", "# _"), "my page");
});
