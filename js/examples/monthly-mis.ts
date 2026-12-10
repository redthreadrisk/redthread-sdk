// Pull last month's compliance MIS for a board pack.
import { RedThread } from "../src/index.js";

const rt = new RedThread(); // reads REDTHREAD_API_KEY
const m = await rt.reporting.mis({ since: "2026-11-01", until: "2026-11-30", granularity: "week" });
console.log(m.explanation);
console.log("Hit rate:", m.screening.hit_rate_pct, "%; false positives:", m.decisions.false_positive_rate_pct, "%");
