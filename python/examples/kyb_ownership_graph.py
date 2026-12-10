"""KYB: register a company, describe who owns it, find the beneficial owners and screen the graph.
Names are invented."""
from redthreadrisk import RedThread

rt = RedThread()

cust = rt.risk.upsert_customer({
    "external_id": "KYB-1001", "name": "Invented Holdings Pvt Ltd", "type": "entity", "country": "IN",
    "parties": [{"name": "Meera Fictional", "role": "director", "type": "individual"}],
})
cid = cust["id"]

# Holding company owns 80% of the customer; a person owns 50% of the holding company -> 40% effective.
g = rt.risk.add_ownership_edge(cid, {"owner": {"name": "Placeholder Parent LLP", "type": "entity"},
                                     "owned": "root", "relation": "shareholder", "pct": 80})
parent = next(n for n in g["nodes"] if n["name"] == "Placeholder Parent LLP")
g = rt.risk.add_ownership_edge(cid, {"owner": {"name": "Ravi Example", "type": "person"},
                                     "owned": {"node_id": parent["id"]}, "pct": 50})
print(g["explanation"])
for u in g["ubos"]:
    print(f"UBO: {u['name']} ({u['effective_pct']}% effective, {u['basis']})")

# One search per node; possible PEP / sanctions matches raise the customer's risk score.
s = rt.risk.screen_ownership(cid)
print(f"Screened {s['screened']} node(s); customer risk now {s['customer_risk']['band']}")
