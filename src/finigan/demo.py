"""Made-up demo data: 14 months of a plausible London budget across three accounts, written as real
statement files (a paid in / paid out CSV, a credit card CSV with purchases as positive amounts, an
OFX savings statement) and imported through the normal importers. Demo data is labelled in the UI
and removed with `clear()`."""

from __future__ import annotations

import random
from datetime import date, timedelta

from .ingest import import_statement
from .recurring import add_months
from .store import Store, now

DEMO = "Demo"
BUDGETS = {"Groceries": 32000, "Eating out": 15000, "Takeaway": 7000, "Coffee & snacks": 4500, "Transport": 14000,
           "Shopping": 15000, "Clothing": 6000, "Entertainment": 6000, "Energy": 12000, "Subscriptions": 4000}


def _money(p: int) -> str:
    return f"{p / 100:.2f}"


def generate(end: date | None = None, months: int = 14, seed: int = 7) -> dict[str, list[tuple[date, int, str]]]:
    rnd = random.Random(seed)
    end = end or date.today() - timedelta(days=1)
    start = add_months(end.replace(day=1), -(months - 1))
    cur: list[tuple[date, int, str]] = []
    card: list[tuple[date, int, str]] = []
    sav: list[tuple[date, int, str]] = []
    d = start
    card_month_total: dict[str, int] = {}

    def on(day: int, m: date) -> date | None:
        try:
            x = m.replace(day=day)
        except ValueError:
            x = add_months(m, 1).replace(day=1) - timedelta(days=1)
        return x if start <= x <= end else None

    m = start
    while m <= end:
        winter = m.month in (11, 12, 1, 2, 3)
        fixed = [
            (25, 340000 + (60000 if m.month == 3 else 0), "ACME ANALYTICS LTD SALARY", "BGC"),
            (1, -125000, "J SMITH LETTINGS RENT", "SO"),
            (5, -(rnd.randint(11000, 14500) if winter else rnd.randint(7000, 9500)), "OCTOPUS ENERGY", "DD"),
            (12, -3800, "THAMES WATER", "DD"),
            (15, -3000, "HYPEROPTIC LTD", "DD"),
            (20, -1800, "VODAFONE LTD", "DD"),
            (9, -1099, "NETFLIX.COM", "DEB"),
            (14, -1199, "SPOTIFY UK", "DEB"),
            (3, -299, "APPLE.COM/BILL", "DEB"),
            (2, -2699, "PUREGYM LTD", "DD"),
            (1, -1404, "TV LICENCE MBP", "DD"),
            (26, -40000, "TRANSFER TO SAVINGS", "TFR"),
        ]
        if m.month not in (2, 3):
            fixed.append((1, -14800, "LBO HACKNEY CTAX", "DD"))
        if m.month == 8:
            fixed.append((11, -54000, "AVIVA INSURANCE", "DD"))
        for day, amt, desc, typ in fixed:
            if (x := on(day, m)) is not None:
                cur.append((x, amt, f"{typ} {desc}"))
                if desc == "TRANSFER TO SAVINGS":
                    sav.append((x, -amt, "TRANSFER FROM CURRENT ACCOUNT"))
        if (x := on(28, m)) is not None:
            sav.append((x, rnd.randint(900, 1600), "INTEREST PAID"))
        m = add_months(m, 1)

    shops = ["TESCO STORES", "SAINSBURYS S/MKTS", "LIDL GB", "TESCO EXPRESS", "WAITROSE"]
    coffee = ["PRET A MANGER", "COSTA COFFEE", "GAILS BAKERY", "BLACK SHEEP COFFEE"]
    eat = ["DISHOOM SHOREDITCH", "NANDOS", "THE CROWN PUB", "FRANCO MANCA", "WAGAMAMA", "HONEST BURGERS"]
    friends = ["A JONES", "S PATEL", "M OBRIEN", "K NOWAK"]
    while d <= end:
        wd = d.weekday()
        if wd < 5 and rnd.random() < 0.85:
            cur.append((d, -rnd.choice([280, 280, 290, 560, 810]), "CARD PAYMENT TO TFL TRAVEL CH"))
        if rnd.random() < 0.3:
            cur.append((d, -rnd.randint(1200, 8800), f"CARD PAYMENT TO {rnd.choice(shops)} {rnd.randint(1000, 9999)}"))
        if wd < 5 and rnd.random() < 0.45:
            cur.append((d, -rnd.randint(290, 690), f"CARD PAYMENT TO {rnd.choice(coffee)}"))
        if wd >= 4 and rnd.random() < 0.42:
            card.append((d, rnd.randint(1800, 7400), rnd.choice(eat)))
        if rnd.random() < 0.09:
            cur.append((d, -rnd.randint(1700, 3600), "CARD PAYMENT TO DELIVEROO"))
        if rnd.random() < 0.06:
            card.append((d, rnd.randint(800, 9500), rnd.choice(["AMAZON.CO.UK*2K4LP9", "AMZNMKTPLACE*AB12CD", "JOHN LEWIS", "ARGOS LTD"])))
        if rnd.random() < 0.025:
            card.append((d, rnd.randint(2500, 8900), rnd.choice(["UNIQLO", "ZARA", "COS", "SCHUH"])))
        if rnd.random() < 0.03:
            card.append((d, rnd.randint(1100, 4800), rnd.choice(["ODEON CINEMAS", "TICKETMASTER UK", "WATERSTONES"])))
        if rnd.random() < 0.02:
            cur.append((d, -rnd.choice([2000, 3000, 5000]), "LNK ATM CASH WITHDRAWAL"))
        if rnd.random() < 0.025:
            amt = rnd.randint(1000, 6000)
            out = rnd.random() < 0.7
            rnd.random()  # keeps the rest of the seeded sequence as it was
            cur.append((d, -amt if out else amt, f"FASTER PAYMENT {'TO' if out else 'FROM'} {rnd.choice(friends)}"))
        if rnd.random() < 0.02:
            cur.append((d, -rnd.randint(600, 2400), rnd.choice(["CARD PAYMENT TO BOOTS", "CARD PAYMENT TO SUPERDROME HAIR", "CARD PAYMENT TO IKEA"])))
        d += timedelta(days=1)

    # A spring city break and a summer holiday on the card.
    for when, items in ((date(end.year if end.month >= 5 else end.year - 1, 4, 18), [("RYANAIR", 18800), ("AIRBNB", 42000), ("LISBOA RESTAURANTE NON-STERLING", 6300)]),
                        (date(end.year if end.month >= 9 else end.year - 1, 8, 2), [("BRITISH AIRWAYS", 61200), ("BOOKING.COM HOTEL", 88000), ("NON-STERLING TRANSACTION FEE", 1450)])):
        for i, (desc, amt) in enumerate(items):
            x = when + timedelta(days=i * 3)
            if start <= x <= end:
                card.append((x, amt, desc))

    # Pay the card in full each month (paired as a credit card payment).
    for x, amt, _ in card:
        k = x.isoformat()[:7]
        card_month_total[k] = card_month_total.get(k, 0) + amt
    m = start
    while m <= end:
        k = m.isoformat()[:7]
        pay = card_month_total.get(k, 0)
        if pay and (x := on(18, add_months(m, 1))) is not None:
            cur.append((x, -pay, "DD AMERICAN EXPRESS"))
            card.append((x, -pay, "PAYMENT RECEIVED - THANK YOU"))
        m = add_months(m, 1)
    for lst in (cur, card, sav):
        lst.sort(key=lambda r: r[0])
    return {"current": cur, "card": card, "savings": sav}


def current_csv(rows: list[tuple[date, int, str]], opening: int = 240000) -> str:
    out = ["Statement for: Demo current account", "", "Date,Transaction type,Description,Paid out,Paid in,Balance"]
    bal = opening
    for d, amt, desc in rows:
        bal += amt
        typ = desc.split(" ")[0] if desc.split(" ")[0] in ("DD", "SO", "BGC", "DEB", "TFR") else "Card"
        out.append(f"{d.strftime('%d/%m/%Y')},{typ},\"{desc}\",{_money(-amt) if amt < 0 else ''},{_money(amt) if amt > 0 else ''},{_money(bal)}")
    return "\n".join(out) + "\n"


def card_csv(rows: list[tuple[date, int, str]]) -> str:
    out = ["Date,Description,Amount"]
    for d, amt, desc in rows:
        out.append(f"{d.strftime('%d/%m/%Y')},\"{desc}\",{_money(amt)}")
    return "\n".join(out) + "\n"


def savings_ofx(rows: list[tuple[date, int, str]], opening: int = 250000) -> str:
    bal = opening + sum(a for _, a, _ in rows)
    tx = "".join(
        f"<STMTTRN><TRNTYPE>{'INT' if 'INTEREST' in desc else 'XFER'}<DTPOSTED>{d.strftime('%Y%m%d')}<TRNAMT>{_money(a)}"
        f"<FITID>DEMO{i:05d}<NAME>{desc}</STMTTRN>\n"
        for i, (d, a, desc) in enumerate(rows)
    )
    last = rows[-1][0].strftime("%Y%m%d") if rows else date.today().strftime("%Y%m%d")
    return ("OFXHEADER:100\nDATA:OFXSGML\n\n<OFX><BANKMSGSRSV1><STMTTRNRS><STMTRS><CURDEF>GBP"
            "<BANKACCTFROM><ACCTID>99990000<ACCTTYPE>SAVINGS</BANKACCTFROM><BANKTRANLIST>\n"
            f"{tx}</BANKTRANLIST><LEDGERBAL><BALAMT>{_money(bal)}<DTASOF>{last}</LEDGERBAL></STMTRS></STMTTRNRS></BANKMSGSRSV1></OFX>\n")


def load(store: Store, end: date | None = None) -> dict[str, int]:
    if store.has_demo():
        return {"added": 0}
    data = generate(end)
    ids = {}
    for key, name, kind in (("current", "Demo current account", "current"), ("card", "Demo credit card", "credit"),
                            ("savings", "Demo easy-access saver", "savings")):
        ids[key] = store.x("INSERT INTO accounts(name, institution, kind, created_at) VALUES (?,?,?,?)",
                           (name, DEMO, kind, now()))
    added = 0
    added += import_statement(store, ids["current"], "demo-current.csv", current_csv(data["current"]), demo=True)["added"]
    added += import_statement(store, ids["card"], "demo-card.csv", card_csv(data["card"]), demo=True)["added"]
    added += import_statement(store, ids["savings"], "demo-savings.ofx", savings_ofx(data["savings"]), demo=True)["added"]
    last = max(r[0] for r in data["current"])
    with store.lock:
        for name, p in BUDGETS.items():
            store.db.execute("UPDATE categories SET budget_p = COALESCE(budget_p, ?) WHERE name = ?", (p, name))
        trip_cat = store.category_id("Holiday spending")
        for name, kind, target, months, saved, cat in (
            ("Lisbon long weekend", "trip", 90000, 5, 30000, trip_cat),
            ("Japan, autumn 2027", "trip", 350000, 11, 40000, trip_cat),
            ("Car insurance renewal", "sinking", 55000, 8, 20000, store.category_id("Insurance")),
            ("Emergency fund", "emergency", 600000, None, 250000, None),
        ):
            target_date = add_months(last, months).isoformat() if months else None
            gid = store.db.execute(
                "INSERT INTO goals(name, kind, target_p, target_date, start_date, priority, category_id, demo, created_at) "
                "VALUES (?,?,?,?,?,?,?,1,?)",
                (name, kind, target, target_date, add_months(last, -3).isoformat(), 2 if kind == "emergency" else 3, cat, now()),
            ).lastrowid
            store.db.execute("INSERT INTO goal_contributions(goal_id, date, amount_p, note) VALUES (?,?,?,?)",
                             (gid, add_months(last, -1).isoformat(), saved, "demo"))
        store.db.commit()
    return {"added": added}


def clear(store: Store) -> dict[str, int]:
    with store.lock:
        n = store.db.execute("DELETE FROM accounts WHERE institution = ?", (DEMO,)).rowcount
        store.db.execute("DELETE FROM goals WHERE demo = 1")
        for name, p in BUDGETS.items():
            store.db.execute("UPDATE categories SET budget_p = NULL WHERE name = ? AND budget_p = ?", (name, p))
        store.db.execute("DELETE FROM merchant_memory WHERE merchant_key NOT IN (SELECT merchant_key FROM transactions)")
        store.db.commit()
    return {"accounts_removed": n}
