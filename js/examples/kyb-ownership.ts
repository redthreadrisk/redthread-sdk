// KYB: describe who owns a company, find the beneficial owners and screen the graph. Names are invented.
import { RedThread } from "../src/index.js";

const rt = new RedThread(); // reads REDTHREAD_API_KEY

const cust = await rt.risk.upsertCustomer({
  external_id: "KYB-1001", name: "Invented Holdings Pvt Ltd", type: "entity", country: "IN",
  parties: [{ name: "Meera Fictional", role: "director", type: "individual" }],
});
let g = await rt.risk.addOwnershipEdge(cust.id, {
  owner: { name: "Placeholder Parent LLP", type: "entity" }, owned: "root", relation: "shareholder", pct: 80,
});
const parent = g.nodes.find((n: any) => n.name === "Placeholder Parent LLP");
g = await rt.risk.addOwnershipEdge(cust.id, {
  owner: { name: "Ravi Example", type: "person" }, owned: { node_id: parent.id }, pct: 50,
});
console.log(g.explanation);
for (const u of g.ubos) console.log(`UBO: ${u.name} (${u.effective_pct}% effective, ${u.basis})`);

const s = await rt.risk.screenOwnership(cust.id);
console.log(`Screened ${s.screened} node(s); customer risk now ${s.customer_risk.band}`);
