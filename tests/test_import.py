from __future__ import annotations

from datetime import date

import pytest

from finigan.importers import ImportError_, parse
from finigan.importers.csv_import import parse_money
from finigan.ingest import import_statement, preview


@pytest.mark.parametrize("raw,expected", [
    ("12.30", 1230), ("-12.30", -1230), ("£1,234.56", 123456), ("(5.00)", -500), ("7.10 DR", -710),
    ("7.10 CR", 710), ("", None), ("abc", None), ("+3", 300), (".5", 50), ("12.30-", -1230),
])
def test_parse_money(raw, expected):
    assert parse_money(raw) == expected


def test_paid_in_out_csv_with_preamble_and_footer():
    csv = ('"Account: 1234"\n\nDate,Description,Paid out,Paid in,Balance\n'
           '01/12/2026,TESCO STORES 123,12.50,,987.50\n02/12/2026,SALARY ACME,,2000.00,2987.50\n'
           'Total,,12.50,2000.00,\n')
    s = parse("x.csv", csv)
    assert [(r.date, r.amount_p, r.balance_p) for r in s.rows] == [
        (date(2026, 12, 1), -1250, 98750), (date(2026, 12, 2), 200000, 298750)]
    assert s.skipped == 1 and s.columns["out"] == "Paid out"


def test_monzo_style_name_description_category():
    csv = ("Transaction ID,Date,Time,Type,Name,Emoji,Category,Amount,Currency,Notes\n"
           "tx_1,2026-11-03,08:00:00,Card payment,Pret A Manger,,eating_out,-4.25,GBP,\n")
    r = parse("monzo.csv", csv).rows[0]
    assert r.amount_p == -425 and r.description.startswith("Pret A Manger") and r.bank_category == "eating_out"


def test_us_dates_only_when_proven():
    uk = parse("a.csv", "Date,Description,Amount\n03/04/2026,X,-1\n")
    assert uk.rows[0].date == date(2026, 4, 3)
    us = parse("b.csv", "Date,Description,Amount\n03/04/2026,X,-1\n12/25/2026,Y,-1\n")
    assert us.rows[1].date == date(2026, 12, 25)


def test_semicolon_and_iso_timestamps():
    s = parse("c.csv", "Completed Date;Description;Amount\n2026-11-05T10:00:00Z;Coffee;-3,00\n")
    assert s.rows[0].date == date(2026, 11, 5)


def test_ofx():
    ofx = ("OFXHEADER:100\n<OFX><BANKACCTFROM><ACCTID>12345678</BANKACCTFROM><BANKTRANLIST>"
           "<STMTTRN><TRNTYPE>DEBIT<DTPOSTED>20261101<TRNAMT>-10.00<FITID>A1<NAME>NETFLIX</STMTTRN>"
           "<STMTTRN><TRNTYPE>CREDIT<DTPOSTED>20261102120000<TRNAMT>5.5<FITID>A2<NAME>REFUND<MEMO>shop</STMTTRN>"
           "</BANKTRANLIST><LEDGERBAL><BALAMT>100.00<DTASOF>20261102</LEDGERBAL></OFX>")
    s = parse("s.ofx", ofx)
    assert s.account_hint == "5678" and [r.amount_p for r in s.rows] == [-1000, 550]
    assert s.rows[1].fitid == "A2" and s.rows[1].description == "REFUND shop" and s.rows[1].balance_p == 10000


def test_errors_are_friendly():
    with pytest.raises(ImportError_, match="header"):
        parse("x.csv", "foo,bar\n1,2\n")
    with pytest.raises(ImportError_, match="PDF"):
        parse("x.pdf", "%PDF-1.4")


def test_dedupe_keeps_identical_rows_and_skips_reimport(store, account):
    csv = "Date,Description,Amount\n01/11/2026,COSTA,-3.00\n01/11/2026,COSTA,-3.00\n"
    r = import_statement(store, account, "a.csv", csv)
    assert r["added"] == 2
    assert import_statement(store, account, "a.csv", csv)["already_imported"]
    overlap = csv + "02/11/2026,COSTA,-3.00\n"  # a later statement covering the same days
    r2 = import_statement(store, account, "b.csv", overlap)
    assert (r2["added"], r2["duplicates"]) == (1, 2)


def test_credit_card_signs_flip_automatically(store):
    from finigan.store import now

    card = store.x("INSERT INTO accounts(name, kind, created_at) VALUES ('Amex', 'credit', ?)", (now(),))
    csv = ("Date,Description,Amount\n01/11/2026,ZARA,40.00\n02/11/2026,PRET,4.00\n03/11/2026,UNIQLO,20.00\n"
           "04/11/2026,PAYMENT RECEIVED - THANK YOU,-64.00\n")
    p = preview(store, "amex.csv", csv, card)
    assert p["inverted"] and p["money_out_p"] == 6400
    r = import_statement(store, card, "amex.csv", csv)
    assert r["inverted"]
    amounts = [t["amount_p"] for t in store.q("SELECT amount_p FROM transactions ORDER BY date")]
    assert amounts == [-4000, -400, -2000, 6400]
