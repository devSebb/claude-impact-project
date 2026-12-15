// All page text goes through textContent, never innerHTML, so pasted notices can't inject markup.
const $ = (id) => document.getElementById(id);
const FIELDS = ["date", "donor", "amount", "purpose", "reference"];
const SAMPLE = "Dec 10, 2026. Juniper Circle gave $250 for volunteer training. Gift reference DEMO-017.";
let current = null;

async function api(path, body) {
  const opts = body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
  const r = await fetch(path, opts);
  return { status: r.status, data: await r.json() };
}

function el(tag, text, cls) {
  const e = document.createElement(tag);
  if (text !== undefined) e.textContent = text;
  if (cls) e.className = cls;
  return e;
}

function note(target, text, kind) {
  $(target).replaceChildren(text ? el("div", text, "note " + kind) : "");
}

const usd = (a) => "$" + Number(a).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

function showParsed(p) {
  current = p;
  $("review").classList.remove("hidden");
  $("source").textContent = p.source + (p.vol_ref ? "\nVolunteer ID: " + p.vol_ref : "");
  FIELDS.forEach((k) => ($("f-" + k).value = p.row[k]));
  $("f-thanks").value = p.thank_you;
  $("polishInfo").textContent = "";
  note("approveNote", "");
  note("missing", p.missing.length ? "Not found in the notice: " + p.missing.join(", ") + ". Fill them in from the notice." : "", "warn");
  note("dupNote", p.duplicate ? `Possible duplicate of ${p.duplicate.matches} (${p.duplicate.reason}). Approving will flag it for review, not add it.` : "", "warn");
}

function render(state) {
  if (state.error) return $("inboxList").replaceChildren(el("div", state.error, "note warn"));
  $("total").textContent = usd(state.total);
  $("gifts").replaceChildren(...state.gifts.map((g) => {
    const tr = el("tr");
    [g.id, g.date, g.vol_ref ? `${g.donor} (${g.vol_ref})` : g.donor, usd(g.amount), g.purpose || "(none stated)", g.reference].forEach((v) => tr.append(el("td", v)));
    return tr;
  }));
  $("drafts").replaceChildren(...(state.gifts.length ? state.gifts.map((g) => {
    const box = el("div");
    box.append(el("label", `${g.id}: ${g.donor}, ${usd(g.amount)}`));
    const ta = el("textarea"); ta.value = g.thank_you; ta.style.minHeight = "160px";
    const save = el("button", "Save draft", "quiet");
    const msg = el("span", "", "muted");
    save.onclick = async () => {
      const r = await api(`/api/gifts/${g.id}/thank-you`, { thank_you: ta.value });
      msg.textContent = r.status === 200 ? " Saved." : " Not saved.";
    };
    box.append(ta, save, msg);
    return box;
  }) : [el("p", "None yet.", "muted")]));
  $("flags").replaceChildren(...(state.flags.length ? state.flags.map((f) =>
    el("div", `${f.at}: ${f.row.donor}, ${usd(f.row.amount)}, ${f.row.reference} matches ${f.matches} (${f.reason}). Not added.`, "note warn"))
    : [el("p", "Nothing flagged.", "muted")]));
  $("polish").classList.toggle("hidden", !state.claude);
}

$("sample").onclick = () => { $("notice").value = SAMPLE; };

$("parse").onclick = async () => {
  const r = await api("/api/parse", { text: $("notice").value });
  if (r.status !== 200) return $("inboxList").replaceChildren(el("div", r.data.error, "note warn"));
  showParsed(r.data);
};

$("approve").onclick = async () => {
  const row = Object.fromEntries(FIELDS.map((k) => [k, $("f-" + k).value]));
  const r = await api("/api/approve", { row, source: current ? current.source : "", thank_you: $("f-thanks").value });
  if (!r.data.state) return note("approveNote", r.data.error, "warn");
  if (r.status === 201) note("approveNote", `Saved as ${r.data.result.id}.`, "ok");
  else if (r.status === 409) note("approveNote", `Duplicate: matches ${r.data.result.matches} (${r.data.result.reason}). Not added; flagged for review below.`, "warn");
  else note("approveNote", "Missing: " + r.data.result.missing.join(", "), "warn");
  render(r.data.state);
};

$("polish").onclick = async () => {
  const row = Object.fromEntries(FIELDS.map((k) => [k, $("f-" + k).value]));
  const r = await api("/api/polish", { row, thank_you: $("f-thanks").value });
  if (r.data.error) return note("approveNote", r.data.error, "warn");
  $("f-thanks").value = r.data.thank_you;
  const i = r.data.info;
  $("polishInfo").textContent = i.used === "template" ? "Kept the template: " + i.reason
    : `${i.used}: ${i.input_tokens} in, ${i.output_tokens} out tokens, about $${i.cost_usd.toFixed(6)}`;
};

$("reset").onclick = async () => {
  if (!confirm("Remove every approved gift and flag?")) return;
  render((await api("/api/reset", {})).data);
};

$("inbox").onclick = async () => {
  const r = await api("/api/inbox", { mock_url: $("mock").value });
  if (r.status !== 200) return $("inboxList").replaceChildren(el("div", r.data.error, "note warn"));
  const items = r.data.notices.map((n) => {
    const b = el("button", `${n.message_id}: ${n.subject}`, "quiet");
    b.onclick = () => { $("notice").value = n.source; $("parse").click(); };
    return b;
  });
  $("inboxList").replaceChildren(el("p", `As of ${r.data.as_of} (scenario clock): ${items.length} gift notice(s).`, "muted"), ...items);
};

$("checkPack").onclick = async () => {
  const r = (await api("/api/check-csv", {})).data;
  if (r.error) return $("csvResult").replaceChildren(el("div", r.error, "note warn"));
  const out = [el("p", `${r.rows} rows. Total of all rows ${usd(r.total_all_rows)}; without repeats ${usd(r.total_without_duplicates)}.`)];
  r.duplicates.forEach((d) => out.push(el("div", `Line ${d.line}: ${d.donor}, ${usd(d.amount)}, ${d.date}, ${d.reference}: ${d.reason}`, "note warn")));
  $("csvResult").replaceChildren(...out);
};

api("/api/state").then((r) => render(r.data));
