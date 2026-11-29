"""HTTP API, persistence across restarts and sample data."""
from fastapi.testclient import TestClient

from .conftest import rid


def post_txn(client, **kw):
    body = {"client_request_id": rid(), "allow_new_customer": True, "source": "voice", **kw}
    return client.post("/api/transactions", json=body)


def test_health(client):
    r = client.get("/api/health")
    assert r.status_code == 200 and r.json()["status"] == "ok"


def test_full_voice_flow(client):
    r = client.post("/api/interpret", json={"text": "Ramesh took 250 rupees worth of groceries on credit."})
    data = r.json()
    assert data["kind"] == "transaction" and data["status"] == "ready"
    draft = data["draft"]
    assert (draft["type"], draft["amount_paise"], draft["customer_name"]) == ("credit", 25000, "Ramesh")
    assert draft["is_new_customer"] is True
    # Interpreting does not save
    assert client.get("/api/transactions").json()["transactions"] == []

    r = post_txn(client, type="credit", amount_paise=25000, customer_name="Ramesh",
                 transcript=data["transcript"], description=draft["description"])
    assert r.status_code == 201
    assert r.json()["customer_balance_paise"] == 25000

    r = post_txn(client, type="repayment", method="cash", amount_paise=10000, customer_name="Ramesh",
                 allow_new_customer=False)
    assert r.status_code == 201 and r.json()["customer_balance_paise"] == 15000

    dash = client.get("/api/dashboard").json()
    assert dash["total_outstanding_paise"] == 15000
    assert dash["today"]["cash_received_paise"] == 10000
    assert len(dash["recent"]) == 2

    a = client.post("/api/interpret", json={"text": "How much does Ramesh owe me?"}).json()
    assert a["kind"] == "answer" and a["customer"]["balance_paise"] == 15000


def test_duplicate_post_returns_existing(client):
    body = {"client_request_id": "dup-request-1", "type": "sale", "method": "upi", "amount_paise": 5000}
    r1 = client.post("/api/transactions", json=body)
    r2 = client.post("/api/transactions", json=body)
    assert r1.status_code == 201 and r2.status_code == 200
    assert r2.json()["duplicate"] is True
    assert r1.json()["transaction"]["id"] == r2.json()["transaction"]["id"]
    assert len(client.get("/api/transactions").json()["transactions"]) == 1


def test_validation_errors(client):
    assert post_txn(client, type="credit", amount_paise=-5, customer_name="X").status_code == 422
    assert post_txn(client, type="credit", amount_paise=1.5, customer_name="Ramesh").status_code == 422
    assert post_txn(client, type="loan", amount_paise=100, customer_name="Ramesh").status_code == 422
    assert post_txn(client, type="repayment", amount_paise=100, customer_name="Ramesh").status_code == 422
    r = post_txn(client, type="credit", amount_paise=100, customer_name="Ghost", allow_new_customer=False)
    assert r.status_code == 404 and r.json()["error"] == "customer_not_found"
    assert client.post("/api/transactions", json={"type": "sale", "method": "cash", "amount_paise": 100}).status_code == 422
    assert client.post("/api/interpret", json={"text": "   "}).status_code == 422


def test_void_endpoint(client):
    t = post_txn(client, type="credit", amount_paise=25000, customer_name="Ramesh").json()["transaction"]
    r = client.post(f"/api/transactions/{t['id']}/void", json={"reason": "Entered twice"})
    assert r.status_code == 200 and r.json()["customer_balance_paise"] == 0
    assert client.post(f"/api/transactions/{t['id']}/void", json={}).status_code == 409
    assert client.post("/api/transactions/9999/void", json={}).status_code == 404


def test_customer_endpoints(client):
    post_txn(client, type="credit", amount_paise=25000, customer_name="Ramesh")
    post_txn(client, type="credit", amount_paise=5000, customer_name="Anil")
    cs = client.get("/api/customers").json()
    assert [c["name"] for c in cs["customers"]] == ["Ramesh", "Anil"]
    assert cs["total_outstanding_paise"] == 30000
    detail = client.get(f"/api/customers/{cs['customers'][0]['id']}").json()
    assert detail["customer"]["balance_paise"] == 25000 and len(detail["entries"]) == 1
    assert client.get("/api/customers/999").status_code == 404


def test_data_persists_across_restart(db_file):
    from app.main import app

    with TestClient(app) as c:
        post_txn(c, type="credit", amount_paise=12345, customer_name="Lakshmi")
    with TestClient(app) as c:  # new process lifecycle, same database file
        cs = c.get("/api/customers").json()["customers"]
        assert cs[0]["name"] == "Lakshmi" and cs[0]["balance_paise"] == 12345
    assert db_file.exists()


def test_sample_data_seeded_once_and_labelled(db_file, monkeypatch):
    monkeypatch.setenv("SEED_DEMO_DATA", "true")
    from app.main import app

    with TestClient(app) as c:
        dash = c.get("/api/dashboard").json()
        assert dash["has_sample_data"] is True
        assert dash["total_outstanding_paise"] == 165000  # Ramesh 550 + Lakshmi 700 + Suresh 250 + Anil 150
        txns = c.get("/api/transactions").json()["transactions"]
        assert txns and all(t["is_sample"] and t["source"] == "sample" for t in txns)
        # clearing to an empty book is respected on next start (no re-seed)
        assert c.post("/api/demo/reset", json={"mode": "empty"}).status_code == 200
    with TestClient(app) as c:
        assert c.get("/api/transactions").json()["transactions"] == []
        r = c.post("/api/demo/reset", json={"mode": "sample"}).json()
        assert r["sample_transactions"] == 10
        # user entries are never marked as sample
        t = post_txn(c, type="sale", method="cash", amount_paise=100).json()["transaction"]
        assert t["is_sample"] is False


def test_unknown_api_route_is_json_404(client):
    assert client.get("/api/nope").status_code == 404
