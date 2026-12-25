// The recording, and what it means in plain words. A mix is five digits, one for each index: 01000 is just the second one.

export const INDEXES = [
  ["number", "By permit number"],
  ["area", "By neighbourhood"],
  ["area_date", "By neighbourhood, then date"],
  ["date", "By date"],
  ["cost", "By cost"],
];

/** Undo the short form: gap to the next run of pages, how long the run is, and so on. */
export function pages(short) {
  const out = [];
  for (let i = 0, at = 0; i < short.length; i += 2) {
    at += short[i];
    for (let k = 0; k < short[i + 1]; k++) out.push(at + k);
  }
  return out;
}

export const trace = (data, question, mix) => data.traces[data.runs[question][mix]];
export const turned = (data, mix) => Object.keys(data.runs).reduce((sum, q) => sum + trace(data, q, mix).read, 0);

/** Which index the plan used, if any. */
export const used = (plan) => plan.match(/INDEX by_(\w+)/)?.[1] ?? null;

export function explain(question, plan, mix) {
  const index = used(plan);
  if (!index) {
    if (question === "xmas") return mix[3] === "1" || mix[2] === "1" ? "The list of dates starts with the year, so it can’t jump to every December 25. It reads the whole book." : "Nothing in the book is sorted by day of the year, so it reads all of it.";
    if (question === "top") return "It reads every permit in the book, then sorts them to find ten.";
    return "None of your indexes can help with this one, so it reads the whole book.".replace("None of your indexes can", mix === "00000" ? "There’s no index to" : "None of your indexes can");
  }
  return {
    one: "The index says which page it’s on. A few pages to find that out, and one more to read it.",
    top: "This list is already sorted by cost. It starts at the expensive end and stops after ten.",
    years: "The index has every date in it, so it reads just the index and never opens the book.",
    total: "The index finds Beltline right away. But those permits are scattered all through the book, so it still has a lot of pages to open.",
    summer: {
      area_date: "The index takes it straight to Beltline, and then straight to that summer.",
      date: "The index takes it to that summer, and it checks every permit from then to see if it’s in Beltline.",
      area: "The index finds everything ever built in Beltline, and it has to open each one to check the date.",
    }[index],
  }[question];
}
