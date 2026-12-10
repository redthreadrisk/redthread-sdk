"""Search a name, then screen a company and its director and save the case report. Names are invented."""
from redthreadrisk import PaymentRequiredError, RedThread, is_locked

rt = RedThread()  # REDTHREAD_API_KEY=rt_test_... (sandbox) or rt_live_...

res = rt.search("Imaginary Exports Pvt Ltd", type="company", country="IN")
if is_locked(res):
    # No search allowance: strength and counts only. Unlock from the dashboard to see names and sources.
    print(f"{res['counts']['strong']} strong / {res['counts']['possible']} possible matches (locked)")
else:
    for hit in res["results"]:
        print(f"{hit['match']}: {hit['name']} on {hit['list']['name']} (for review)")

try:
    case = rt.cases.create({
        "subject": {"name": "Imaginary Exports Pvt Ltd", "type": "company", "country": "IN"},
        "related": [{"name": "Asha Placeholder", "type": "person", "role": "director"}],
        "reference": "ONB-0001",
    })
except PaymentRequiredError as e:
    raise SystemExit(f"Not in your plan: {e.message} {e.upgrade_url}")

print(f"Case {case['id']}: {case['status']}")
for party in case["parties"]:
    for hit in party["hits"]:
        print(f"  {party['name']}: {hit['match']} match with {hit['name']} on {hit['list']['name']}")

with open(f"{case['id']}.pdf", "wb") as fh:
    fh.write(rt.cases.report_pdf(case["id"]))
