# Unit tests for zim_db's tokenising: nothing identifying leaves the DB tool. Columns are tokenised by the table they
# really come from (so an alias doesn't help), id-shaped values anywhere become tokens, catalogue values stay readable,
# and the tool refuses to run outside a tokenising run.
import pytest

from app.services import zim_db
from app.services.pii_vault import current_vault

SUB = "0f6b2a1c-1111-4c2d-9e3f-123456789abc"


def run(fake_db, sql, columns, rows, sources=None):
    fake_db.user_sql, fake_db.columns, fake_db.rows, fake_db.sources = sql, columns, rows, sources or {}
    return zim_db.run(sql)["rows"]


def test_identifying_source_columns_are_tokens_even_when_aliased(fake_db):
    rows = run(fake_db, "SELECT u.uuid AS who, a.name AS company, x FROM ...", ["who", "company", "n"],
               [(SUB, "Acme Ltd", 3)], {0: ("Users", "uuid"), 1: ("Accounts", "name")})
    assert rows == [{"who": "<ID_1>", "company": "<NAME_1>", "n": 3}]
    assert fake_db.vault.detokenise("<ID_1> <NAME_1>") == f"{SUB} Acme Ltd"  # the answer can still reveal them


def test_ids_inside_free_text_are_tokens(fake_db):
    rows = run(fake_db, "SELECT note", ["note"], [(f"buyer {SUB} paid cus_Ab12Cd34Ef56Gh order order_AbCdEf1234567890xyzAB",)])
    assert rows == [{"note": "buyer <ID_1> paid <ID_2> order <ID_3>"}]


def test_names_and_codes_are_tokens_by_column_name_too(fake_db):
    rows = run(fake_db, "SELECT code, uuid", ["code", "uuid"], [("PROMO50", SUB)])
    assert rows == [{"code": "<ID_1>", "uuid": "<ID_2>"}]


def test_catalogue_values_stay_readable(fake_db):
    rows = run(fake_db, "SELECT ...", ["destination", "publicId", "status"], [("France", "plan_AbCdEf1234567890xyz", "IN_BASKET")],
               {0: ("Destinations", "name"), 1: ("Plans", "publicId")})
    assert rows == [{"destination": "France", "publicId": "plan_AbCdEf1234567890xyz", "status": "IN_BASKET"}]


def test_emails_and_phones_in_text_are_tokens(fake_db):
    rows = run(fake_db, "SELECT r", ["r"], [("mail a@b.com or call +44 7700 900123",)])
    assert "a@b.com" not in rows[0]["r"] and "7700" not in rows[0]["r"]


def test_refuses_to_run_outside_a_tokenising_run(fake_db):
    token = current_vault.set(None)
    try:
        with pytest.raises(zim_db.ZimDbError, match="tokenises PII"):
            zim_db.run("SELECT 1")
    finally:
        current_vault.reset(token)
    assert fake_db.statements == []  # never connected


def test_catalogue_with_personal_values_is_refused(catalogue):
    import json

    from app.services import zim_db_semantic as sem
    data = json.loads(catalogue.read_text())
    data["tables"][0]["meaning"] += f" e.g. user {SUB}"
    catalogue.write_text(json.dumps(data))
    with pytest.raises(sem.CatalogueError, match="meanings only"):
        sem.load_catalogue()
