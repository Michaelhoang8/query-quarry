const $ = (id) => document.getElementById(id),
  calm = matchMedia("(prefers-reduced-motion:reduce)").matches,
  say = (n) => n.toLocaleString("en-US");
let question = "summer",
  mix = "00000",
  timer;
const owner = Object.fromEntries(Object.entries(DATA.owner).map(([k, v]) => [k, pages(v)]));
const names = { permits: "The book", ...Object.fromEntries(INDEXES.map(([k, v]) => [k, v])) };

$("questions").innerHTML = Object.entries(DATA.questions).map(([k, q]) => `<button data-k="${k}"><span>${q.text}</span><small></small></button>`).join("");
$("indexes").innerHTML = INDEXES.map(([k, name]) => `<button data-k="${k}"><span>${name}</span><i></i></button>`).join("");
for (const b of $("questions").children) b.onclick = () => ((question = b.dataset.k), draw());
for (const [i, b] of [...$("indexes").children].entries()) b.onclick = () => ((mix = [...mix].map((x, j) => (i === j ? (x === "1" ? "0" : "1") : x)).join("")), draw());

function draw() {
  clearInterval(timer);
  const t = trace(DATA, question, mix),
    opened = new Set(pages(t.at)),
    q = DATA.questions[question],
    parts = ["permits", ...INDEXES.filter((_, i) => mix[i] === "1").map(([k]) => k)];
  for (const b of $("questions").children) {
    b.setAttribute("aria-pressed", b.dataset.k === question);
    b.querySelector("small").textContent = say(trace(DATA, b.dataset.k, mix).read);
  }
  [...$("indexes").children].forEach((b, i) => b.setAttribute("aria-pressed", mix[i] === "1"));
  $("says").textContent = `${t.read === 1 ? "page" : "pages"} to find ${q.rows === 1 ? "the answer" : `${say(q.rows)} answers`}. ${t.ms < 0.1 ? "Less than a tenth of a" : t.ms.toFixed(t.ms < 10 ? 1 : 0)} ${t.ms < 0.1 ? "millisecond" : "milliseconds"}.`;
  $("why").textContent = explain(question, t.plan, mix);
  $("sql").textContent = `${q.sql.replace(/ (from|where|and|order by|group by) /g, "\n$1 ").trim()};\n\n-- ${t.plan.replace("; ", "\n-- ")}`;
  $("book").innerHTML = parts.map((p) => `<div class="part"><h3>${names[p]}<span>${say(owner[p].filter((x) => opened.has(x)).length)} of ${say(owner[p].length)} pages</span></h3><canvas role="img" data-p="${p}" aria-label="${names[p]}"></canvas></div>`).join("");
  const boards = [...$("book").querySelectorAll("canvas")].map((canvas) => board(canvas, owner[canvas.dataset.p], opened));
  const order = boards.flatMap((b) => b.lit.map((k) => [b, k]));
  // The index gets read first, then the book.
  order.sort((a, b) => (a[0].name === "permits") - (b[0].name === "permits"));
  let done = 0;
  const step = (n) => {
    for (; done < n && done < order.length; done++) order[done][0].light(order[done][1]);
    $("count").textContent = say(Math.min(done, order.length) === order.length ? t.read : done);
  };
  if (calm) step(order.length);
  else {
    const began = performance.now(),
      long = 350 + 460 * Math.log10(t.read);
    step(1);
    timer = setInterval(() => {
      const k = Math.min(1, (performance.now() - began) / long);
      step(Math.ceil(order.length * k));
      if (k === 1) clearInterval(timer);
    }, 30);
  }
  price();
  chart();
}

function board(canvas, list, opened) {
  const dpr = Math.min(2, devicePixelRatio || 1),
    css = canvas.parentElement.clientWidth,
    cell = Math.max(3, Math.floor(css / 210)),
    across = Math.floor(css / cell),
    down = Math.ceil(list.length / across),
    pen = canvas.getContext("2d");
  canvas.width = across * cell * dpr;
  canvas.height = down * cell * dpr;
  canvas.style.width = across * cell + "px";
  pen.scale(dpr, dpr);
  pen.fillStyle = "#17171c";
  pen.fillRect(0, 0, across * cell, down * cell);
  pen.fillStyle = "#55555f";
  const gap = cell > 4 ? 1.5 : 1,
    box = (i) => pen.fillRect((i % across) * cell, Math.floor(i / across) * cell, cell - gap, cell - gap);
  for (let i = 0; i < list.length; i++) box(i);
  pen.fillStyle = "#17171c";
  const rest = list.length % across;
  if (rest) {
    pen.fillStyle = "#fff";
    pen.fillRect(rest * cell - gap, (down - 1) * cell, across * cell, cell);
  }
  const few = list.filter((x) => opened.has(x)).length < 400,
    lit = [];
  list.forEach((x, i) => opened.has(x) && lit.push(i));
  return {
    name: canvas.dataset.p,
    lit,
    light(i) {
      pen.fillStyle = "#c8ff00";
      // A single page out of thousands would be invisible, so a few pages get drawn a little bigger.
      if (few) pen.fillRect((i % across) * cell - 2, Math.floor(i / across) * cell - 2, cell + 3, cell + 3);
      else box(i);
    },
  };
}

function price() {
  const extra = INDEXES.reduce((n, [k], i) => n + (mix[i] === "1" ? owner[k].length : 0), 0),
    work = DATA.adding[mix],
    none = DATA.adding["00000"];
  $("price").innerHTML = extra ? `Yours ${mix.replace(/0/g, "").length === 1 ? "makes" : "make"} the book <b>${say(extra)} pages</b> longer. Adding 1,000 new permits now means rewriting <b>${say(work)} pages</b>. Without any index it’s ${none}.` : `Right now you have none. Adding 1,000 new permits means rewriting just <b>${none} pages</b>.`;
}

function chart() {
  const W = 700,
    H = 430,
    mixes = Object.keys(DATA.adding),
    most = turned(DATA, "00000"),
    high = Math.max(...Object.values(DATA.adding)),
    x = (m) => 78 + ((W - 110) * turned(DATA, m)) / most,
    y = (m) => H - 62 - ((H - 92) * DATA.adding[m]) / high,
    label = (m) => INDEXES.filter((_, i) => m[i] === "1").map(([, n]) => n.toLowerCase()).join(", ") || "no index";
  $("chart").innerHTML = `<svg viewBox="0 0 ${W} ${H}" width="100%"><path d="M78 20V${H - 62}H${W - 20}" fill="none" stroke="#fff" stroke-width="2"/>
<text x="78" y="${H - 38}">0</text><text x="${W - 32}" y="${H - 38}" text-anchor="end">${say(most)}</text><text x="${(W + 60) / 2}" y="${H - 10}" text-anchor="middle">Pages turned for all six questions</text>
<text x="68" y="${y("11111") + 5}" text-anchor="end">${say(high)}</text><text x="68" y="${H - 62}" text-anchor="end">0</text><text transform="translate(22 ${H / 2 - 20}) rotate(-90)" text-anchor="middle">Pages rewritten for 1,000 new permits</text>
${mixes.map((m) => `<circle data-m="${m}" cx="${x(m)}" cy="${y(m)}" r="${m === mix ? 13 : 8}" fill="${m === mix ? "#c8ff00" : "#17171c"}" stroke="${m === mix ? "#fff" : "#c8ff00"}" stroke-width="3" tabindex="0" role="button" aria-label="${label(m)}"><title>${label(m)}: ${say(turned(DATA, m))} turned, ${say(DATA.adding[m])} rewritten</title></circle>`).join("")}</svg>`;
  const yours = $("chart").querySelector(`[data-m="${mix}"]`);
  yours.parentNode.append(yours);
  for (const c of $("chart").querySelectorAll("circle")) {
    c.onclick = () => ((mix = c.dataset.m), draw());
    c.onkeydown = (e) => (e.key === "Enter" || e.key === " ") && (e.preventDefault(), c.onclick());
  }
}
let width = innerWidth;
addEventListener("resize", () => innerWidth !== width && ((width = innerWidth), draw()));
draw();
