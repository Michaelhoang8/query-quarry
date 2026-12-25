import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { INDEXES, explain, pages, trace, turned, used } from "../pages/read.js";

const data = JSON.parse(readFileSync(new URL("../pages/recorded.json", import.meta.url), "utf8"));
const mixes = Object.keys(data.adding);

test("the short form unpacks to the number of pages that were read", () => {
  for (const t of data.traces) {
    const list = pages(t.at);
    assert.equal(list.length, t.read);
    assert.ok(list.every((p, i) => p < data.pages && (!i || p > list[i - 1])));
  }
});

test("every page belongs to the book or to one index, and only the ones you have get opened", () => {
  const owner = new Map();
  for (const [name, short] of Object.entries(data.owner)) for (const p of pages(short)) assert.ok(!owner.has(p)), owner.set(p, name);
  for (const mix of mixes)
    for (const question of Object.keys(data.runs))
      for (const p of pages(trace(data, question, mix).at)) {
        const name = owner.get(p);
        const at = INDEXES.findIndex(([k]) => k === name);
        assert.ok(name === "permits" || mix[at] === "1", `${question} ${mix} opened ${name}`);
      }
});

test("without an index it reads the whole book, and Christmas Day always does", () => {
  const book = pages(data.owner.permits).length;
  for (const question of Object.keys(data.runs)) assert.equal(trace(data, question, "00000").read, book);
  for (const mix of mixes) assert.equal(trace(data, "xmas", mix).read, book);
});

test("there’s an explanation for every plan SQLite picked", () => {
  for (const mix of mixes)
    for (const question of Object.keys(data.runs)) {
      const { plan } = trace(data, question, mix);
      assert.equal(typeof explain(question, plan, mix), "string");
      const index = used(plan);
      if (index) assert.equal(mix[INDEXES.findIndex(([k]) => k === index)], "1");
    }
});

test("all five indexes more than halve the reading, and make adding permits over 50 times more work", () => {
  assert.ok(turned(data, "11111") < turned(data, "00000") / 2);
  assert.ok(data.adding["11111"] > data.adding["00000"] * 50);
});
