"""Send transactions and read the alerts they raise. Names and numbers are invented."""
from redthreadrisk import RedThread

rt = RedThread()

rt.tm.upsert_customer({"customer_id": "CUST-77", "name": "Imaginary Kirana Stores", "type": "company",
                       "country": "IN", "risk_level": "medium"})
for i in range(5):
    r = rt.tm.send_transaction({
        "transaction_id": f"TXN-77-{i}", "timestamp": f"2026-12-0{i + 1}T10:00:00+05:30", "amount": 49_500,
        "currency": "INR", "direction": "in", "type": "deposit", "channel": "cash", "customer_id": "CUST-77",
    }, idempotency_key=f"TXN-77-{i}")
    print(r.get("decision"), r.get("explanation", ""))

for a in rt.tm.list_alerts(status="open", customer_id="CUST-77")["items"]:
    print(a["rule_name"], a["severity"], a["explanation"])
