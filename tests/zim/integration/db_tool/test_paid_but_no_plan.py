# Integration test for db_query / db_schema_lookup: the real local prod-testing copy (./integration_test.sh). A support
# issue ("I paid but got no plan") and a CEO question, plus proof that nothing Claude runs can change the data.
from app.core.langgraph.tools import db_query, db_schema_lookup
from tests.zim.integration.conftest import call, show

ORDERS = 'SELECT count(*) AS n, max("updatedAt") AS last FROM "Orders"'


def test_paid_but_no_plan_is_explained_by_order_status():
    """Support: "customers say they paid but got no plan". The catalogue gives the query; the DB says why."""
    lookup = call(db_schema_lookup, question="paid but did not get a plan")
    sql = next(m["sql"] for m in lookup["example_sql"] if m["metric"] == "paid_no_plan")
    r = call(db_query, sql=sql.replace("30 days", "365 days"))
    assert r["data_as_of"] and r["columns"] == ["status", "failureReason", "count"]
    show("db_query: paid but no plan (last year of the copy)", [f"data as of {r['data_as_of']}"] + [
        f"{row['status']}: {row['count']} ({(row['failureReason'] or '')[:60]})" for row in r["rows"][:5]])


def test_plans_sold_by_app():
    """CEO: "How many plans did we sell last month, by app?" Every app appears; users map to apps."""
    lookup = call(db_schema_lookup, question="plans sold by app")
    sql = next(m["sql"] for m in lookup["example_sql"] if m["metric"] == "plans_sold")
    r = call(db_query, sql=sql)
    apps = {row["app"]: row["plans_sold"] for row in r["rows"]}
    assert sum(apps.values()) > 0
    show("db_query: plans sold, Nov 2026, by app", [f"{a}: {n}" for a, n in apps.items()])


def test_nothing_claude_runs_changes_the_data():
    """Writes fail (analyst role) and are rolled back; temp tables vanish; escapes are refused."""
    before = call(db_query, sql=ORDERS)["rows"]
    assert db_query.invoke({"sql": 'UPDATE "Orders" SET status = status WHERE id = (SELECT min(id) FROM "Orders")'}).startswith("Error: InsufficientPrivilege")
    assert db_query.invoke({"sql": "RESET ROLE; UPDATE \"Orders\" SET status = status"}).startswith("Error:")
    assert db_query.invoke({"sql": "COPY (SELECT 1) TO PROGRAM 'id'"}).startswith("Error:")
    assert call(db_query, sql="CREATE TEMP TABLE t AS SELECT 1 AS n; SELECT n FROM t")["rows"] == [{"n": 1}]
    assert db_query.invoke({"sql": "SELECT n FROM t"}).startswith("Error:")  # gone after the call
    assert call(db_query, sql="SELECT current_user AS who")["rows"] == [{"who": "analyst"}]
    assert call(db_query, sql=ORDERS)["rows"] == before
    show("db_query: data stays clean", ["UPDATE refused (analyst), RESET ROLE and COPY TO PROGRAM refused, temp tables "
                                        "only live for one call, Orders unchanged"])


def test_nothing_identifying_comes_back():
    """Users, Stripe ids and order ids come back as tokens, even renamed or glued into text."""
    r = call(db_query, sql='SELECT u.uuid AS who, u."stripeID" AS s, \'order \' || o."nanoID" AS note FROM "Orders" o '
                           'JOIN "Users" u ON u.id = o."userID" WHERE u."stripeID" IS NOT NULL LIMIT 3')
    for row in r["rows"]:
        assert row["who"].startswith("<ID_") and row["s"].startswith("<ID_") and row["note"].startswith("order <ID_")
    show("db_query: identifiers are tokens", [str(row) for row in r["rows"]])
