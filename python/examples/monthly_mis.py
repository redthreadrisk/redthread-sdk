"""Pull last month's compliance MIS for a board pack."""
from redthreadrisk import RedThread

rt = RedThread()
m = rt.reporting.mis(since="2026-11-01", until="2026-11-30", granularity="week")
print(m["explanation"])
print("Hit rate:", m["screening"]["hit_rate_pct"], "%")
print("False-positive rate:", m["decisions"]["false_positive_rate_pct"], "%")
print("SLA met:", m.get("sla", {}).get("within_sla_pct"), "%")
for p in m["series"]["points"]:
    print(p["bucket"], p.get("searches", 0) + p.get("cases", 0), "screenings")
