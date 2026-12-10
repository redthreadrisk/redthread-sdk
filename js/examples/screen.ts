// Search a name, then screen a company and its director and save the case report. Names are invented.
// Run with REDTHREAD_API_KEY set (an rt_test_ key uses the sandbox).
import { writeFileSync } from "node:fs";
import { isLocked, PaymentRequiredError, RedThread } from "../src/index.js";

const rt = new RedThread(); // reads REDTHREAD_API_KEY

const res = await rt.search({ name: "Imaginary Exports Pvt Ltd", type: "company", country: "IN" });
if (isLocked(res)) {
  // No search allowance: strength and counts only. Unlock from the dashboard to see names and sources.
  console.log(`${res.counts.strong} strong / ${res.counts.possible} possible matches (locked)`);
} else {
  for (const hit of res.results) console.log(`${hit.match}: ${hit.name} on ${hit.list?.name} (for review)`);
}

try {
  const kase = await rt.cases.create({
    subject: { name: "Imaginary Exports Pvt Ltd", type: "company", country: "IN" },
    related: [{ name: "Asha Placeholder", type: "person", role: "director" }],
    reference: "ONB-0001",
  });
  console.log(`Case ${kase.id}: ${kase.status}`);
  writeFileSync(`${kase.id}.pdf`, Buffer.from(await rt.cases.reportPdf(kase.id)));
} catch (e) {
  if (e instanceof PaymentRequiredError) console.log(`Not in your plan: ${e.message} ${e.upgradeUrl}`);
  else throw e;
}
