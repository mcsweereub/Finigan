"""The default category taxonomy, built-in UK merchant keywords and bank category hints.

Groups are what the charts colour by (one fixed palette slot each, in stacking order), so a
group is never repainted when a filter hides another one. Categories inside a group share its
colour. `kind` decides what a category counts as:
  income   money coming in (salary, refunds of income-type, interest)
  spend    money going out that counts as spending
  saving   money set aside outside the tracked accounts (savings, investments, pensions)
  transfer money moving between your own accounts (excluded from every total)
"""

from __future__ import annotations

import re

# (group, palette slot). Slots follow the validated categorical order (blue, orange, aqua,
# yellow, magenta, green, violet); spending groups take 0-4 in the order they stack.
GROUPS: list[tuple[str, int | None]] = [
    ("Bills", 0),
    ("Everyday", 1),
    ("Lifestyle", 2),
    ("Travel", 3),
    ("Finance", 4),
    ("Income", 5),
    ("Savings", 6),
    ("Transfers", None),
    ("Other", None),
]
GROUP_SLOT = dict(GROUPS)
GROUP_ORDER = [g for g, _ in GROUPS]

# name, group, kind, description (the description is what an LLM sees when categorising)
DEFAULT_CATEGORIES: list[tuple[str, str, str, str]] = [
    ("Salary", "Income", "income", "wages, salary, payroll"),
    ("Other income", "Income", "income", "side income, sales, benefits, money received from people"),
    ("Interest", "Income", "income", "interest and cashback paid by a bank"),
    ("Refunds", "Income", "income", "refunds that aren't for a specific spending category"),
    ("Rent & mortgage", "Bills", "spend", "rent, mortgage payments, letting agents"),
    ("Council tax", "Bills", "spend", "council tax"),
    ("Energy", "Bills", "spend", "gas and electricity suppliers"),
    ("Water", "Bills", "spend", "water companies"),
    ("Broadband & phone", "Bills", "spend", "internet, mobile phone, landline, TV licence"),
    ("Insurance", "Bills", "spend", "home, car, life, travel, pet insurance"),
    ("Subscriptions", "Bills", "spend", "streaming, software, apps, memberships billed regularly"),
    ("Loans & credit", "Bills", "spend", "loan repayments, finance agreements, BNPL"),
    ("Groceries", "Everyday", "spend", "supermarkets, food shopping"),
    ("Transport", "Everyday", "spend", "trains, buses, tube, taxis, parking, tolls"),
    ("Fuel & car", "Everyday", "spend", "petrol stations, car servicing, MOT, EV charging"),
    ("Health", "Everyday", "spend", "pharmacy, dentist, optician, prescriptions, doctors"),
    ("Personal care", "Everyday", "spend", "hairdresser, barber, toiletries, cosmetics"),
    ("Household", "Everyday", "spend", "DIY, furniture, home goods, cleaning, repairs"),
    ("Eating out", "Lifestyle", "spend", "restaurants, pubs, bars"),
    ("Takeaway", "Lifestyle", "spend", "food delivery and takeaways"),
    ("Coffee & snacks", "Lifestyle", "spend", "cafes, coffee shops, bakeries, meal deals"),
    ("Entertainment", "Lifestyle", "spend", "cinema, gigs, events, games, books, music"),
    ("Shopping", "Lifestyle", "spend", "general retail, online shopping, electronics"),
    ("Clothing", "Lifestyle", "spend", "clothes, shoes, accessories"),
    ("Gifts & charity", "Lifestyle", "spend", "presents, donations, charities"),
    ("Fitness & hobbies", "Lifestyle", "spend", "gym, sports, classes, hobby supplies"),
    ("Flights", "Travel", "spend", "airlines"),
    ("Accommodation", "Travel", "spend", "hotels, hostels, Airbnb, booking sites"),
    ("Holiday spending", "Travel", "spend", "spending abroad, travel money, activities on trips"),
    ("Fees & charges", "Finance", "spend", "bank fees, overdraft charges, foreign transaction fees, fines"),
    ("Cash", "Finance", "spend", "ATM withdrawals"),
    ("Tax", "Finance", "spend", "HMRC, self assessment"),
    ("Savings", "Savings", "saving", "money moved into savings, ISAs, pots outside the tracked accounts"),
    ("Investments", "Savings", "saving", "brokers, pensions, investment platforms, crypto"),
    ("Transfer", "Transfers", "transfer", "money moved between your own accounts"),
    ("Credit card payment", "Transfers", "transfer", "paying off your own credit card"),
    ("Uncategorised", "Other", "spend", "not sure"),
]

UNCATEGORISED = "Uncategorised"

# Built-in keyword rules: (regex on the normalised description, category). First match wins, so
# more specific patterns come first (Uber Eats before Uber). Word boundaries keep "BP" from
# matching inside other words.
_BUILTIN: list[tuple[str, str]] = [
    (r"\buber ?eats\b|\bdeliveroo\b|\bjust ?eat\b|\bdomino'?s\b|\bpapa john|\bpizza hut del", "Takeaway"),
    (r"\bamex\b.*payment|payment received.*thank|\bcredit card payment\b|\bbarclaycard\b.*payment|\bcapital one\b.*payment|\bmbna\b.*payment", "Credit card payment"),
    (r"\bsalary\b|\bpayroll\b|\bwages\b", "Salary"),
    (r"\binterest\b(?!.*charge)|\bcashback\b", "Interest"),
    (r"\bcouncil tax\b|\bcouncil\b.*\bctax\b|\blbo\b|\brbk\b", "Council tax"),
    (r"\bhmrc\b|\bself assessment\b", "Tax"),
    # New Zealand (Kiwibank / Akahu)
    (r"\bcountdown\b|\bwoolworths\b|\bnew world\b|\bpak ?n ?save\b|\bpaknsave\b|\bfour square\b|\bfreshchoice\b|\bsupervalue\b", "Groceries"),
    (r"\bz energy\b|\bmobil\b|\bcaltex\b|\bgull\b|\bnpd\b|\bwaitomo\b|\bbp connect\b", "Fuel & car"),
    (r"\bat hop\b|\bauckland transport\b|\bsnapper\b|\bmetlink\b|\bkiwirail\b|\bintercity\b|\bbee card\b", "Transport"),
    (r"\bspark nz\b|\bspark new zealand\b|\bone nz\b|\b2degrees\b|\bskinny\b|\bvoyager\b|\borcon\b|\bslingshot\b", "Broadband & phone"),
    (r"\bmercury\b|\bgenesis energy\b|\bcontact energy\b|\bmeridian\b|\btrustpower\b|\bnova energy\b|\belectric kiwi\b|\bflick electric\b|\bpowershop\b", "Energy"),
    (r"\bthe warehouse\b|\bwarehouse stationery\b|\bnoel leeming\b|\bharvey norman\b|\bkmart\b|\bfarmers\b|\bbriscoes\b|\bjb hi-?fi\b", "Shopping"),
    (r"\bbunnings\b|\bmitre ?10\b|\bplacemakers\b", "Household"),
    (r"\bair new zealand\b|\bair nz\b|\bjetstar\b|\bqantas\b", "Flights"),
    (r"\bchemist warehouse\b|\bunichem\b|\blife pharmacy\b", "Health"),
    (r"\bkiwisaver\b|\bsharesies\b|\bsimplicity\b", "Investments"),
    (r"\binland revenue\b", "Tax"),
    (r"\btesco\b|\bsainsbury|\basda\b|\bmorrisons\b|\baldi\b|\blidl\b|\bwaitrose\b|\bco-?op\b|\bocado\b|\biceland\b|\bm&s simply food\b|\bm ?& ?s food\b|\bspar\b|\bbudgens\b|\bwhole foods\b", "Groceries"),
    (r"\btfl\b|\btransport for london\b|\btrainline\b|\bnational rail\b|\bgwr\b|\bavanti\b|\blner\b|\bsouthern rail|\bsouthwestern|\bsouth western railway|\bthameslink\b|\bc2c\b|\bgreater anglia\b|\belizabeth line\b|\buber\b|\bbolt\b|\baddison lee\b|\bfree ?now\b|\bringgo\b|\bpaybyphone\b|\bndp\b|\bnational express\b|\bmegabus\b|\blime\b.*ride|\bsantander cycles\b", "Transport"),
    (r"\bshell\b|\bbp\b|\besso\b|\btexaco\b|\bjet petrol\b|\bgulf\b|\bpodpoint\b|\bpod point\b|\bionity\b|\bkwik fit\b|\bhalfords\b", "Fuel & car"),
    (r"\bnetflix\b|\bspotify\b|\bdisney ?plus\b|\bdisney\+|\bamazon prime\b|\bprime video\b|\bapple\.com/bill\b|\bapple services\b|\bitunes\b|\byoutube premium\b|\bgoogle one\b|\bgoogle storage\b|\bmicrosoft 365\b|\bxbox game pass\b|\bplaystation plus\b|\bnow tv\b|\baudible\b|\bpatreon\b|\bchatgpt\b|\bopenai\b|\banthropic\b|\bclaude\.ai\b|\bdropbox\b|\badobe\b|\bicloud\b", "Subscriptions"),
    (r"\btv licen[cs]e\b|\bbt group\b|\bbt broadband\b|\bsky digital\b|\bsky uk\b|\bvirgin media\b|\bvodafone\b|\bee limited\b|\b(?:^| )ee\b|\bo2\b|\bthree\.co\b|\bh3g\b|\bgiffgaff\b|\bhyperoptic\b|\bcommunityfibre\b|\bplusnet\b|\btalktalk\b|\bsmarty\b|\blebara\b|\bid mobile\b|\bvoxi\b", "Broadband & phone"),
    (r"\boctopus energy\b|\bbritish gas\b|\bedf\b|\be\.?on\b|\bovo\b|\bscottish power\b|\bso energy\b|\boutfox\b|\butility warehouse\b", "Energy"),
    (r"\bthames water\b|\baffinity water\b|\bsevern trent\b|\banglian water\b|\byorkshire water\b|\bunited utilities\b|\bsouthern water\b|\bwessex water\b|\bsouth east water\b|\bwater\b.*\bdd\b", "Water"),
    (r"\baviva\b|\bdirect line\b|\badmiral\b|\blv=|\bliverpool victoria\b|\bchurchill\b|\baxa\b|\bvitality\b|\blegal ?& ?general\b|\bhastings\b|\bmore th[ae]n\b|\bpetplan\b|\binsurance\b", "Insurance"),
    (r"\bklarna\b|\bclearpay\b|\blaybuy\b|\bpaypal pay in 3\b|\bzopa\b.*loan|\bloan\b", "Loans & credit"),
    (r"\bboots\b|\bsuperdrug\b|\blloyds pharmacy\b|\bpharmacy\b|\bdental\b|\bdentist\b|\bspecsavers\b|\bvision express\b|\bbupa\b|\bnhs\b", "Health"),
    (r"\bbarber|\bhair\b|\bsalon\b|\bnails\b|\blush\b", "Personal care"),
    (r"\bikea\b|\bb ?& ?q\b|\bwickes\b|\bscrewfix\b|\btoolstation\b|\bdunelm\b|\bhabitat\b|\bwilko\b|\bthe range\b|\bhomebase\b|\bjohn lewis\b|\bargos\b", "Household"),
    (r"\bpret\b|\bcosta\b|\bstarbucks\b|\bcaffe? nero\b|\bgreggs\b|\bblack sheep coffee\b|\bgail'?s\b|\bleon\b|\bwhsmith\b|\bcoffee\b|\bcafe\b|\bbakery\b", "Coffee & snacks"),
    (r"\bnando'?s\b|\bwagamama\b|\bdishoom\b|\bwetherspoon\b|\bjd wetherspoon\b|\bpizza express\b|\bfranco manca\b|\bhonest burgers\b|\bfive guys\b|\bmcdonald'?s\b|\bkfc\b|\bburger king\b|\bbyron\b|\bpho\b|\bitsu\b|\bwasabi\b|\byo! ?sushi\b|\bpub\b|\btavern\b|\barms\b|\binn\b|\brestaurant\b|\bbar & grill\b|\bkitchen\b|\bbrewdog\b|\btaproom\b", "Eating out"),
    (r"\bodeon\b|\bvue\b|\bcineworld\b|\bpicturehouse\b|\bcurzon\b|\bticketmaster\b|\bsee tickets\b|\bdice\.fm\b|\beventbrite\b|\bsteam\b|\bnintendo\b|\bplaystation store\b|\bwaterstones\b|\bkindle\b", "Entertainment"),
    (r"\bamazon\b|\bamzn\b|\bebay\b|\betsy\b|\bcurrys\b|\bapple store\b|\btk ?maxx\b|\bprimark\b|\bmarks ?& ?spencer\b|\bm ?& ?s\b|\bselfridges\b|\bliberty\b", "Shopping"),
    (r"\bzara\b|\bh ?& ?m\b|\buniqlo\b|\bnext\b(?! ?day)|\basos\b|\bjd sports\b|\bsports direct\b|\bnike\b|\badidas\b|\bfat face\b|\bseasalt\b|\bboden\b|\bcos\b|\bmango\b|\bschuh\b|\bclarks\b", "Clothing"),
    (r"\bpuregym\b|\bthe gym\b|\bgym ?group\b|\bdavid lloyd\b|\bnuffield\b|\bvirgin active\b|\bbetter\b.*leisure|\bfitness first\b|\bclasspass\b|\bstrava\b|\bdecathlon\b|\bparkrun\b", "Fitness & hobbies"),
    (r"\bjustgiving\b|\bgofundme\b|\boxfam\b|\bbritish heart\b|\bcancer research\b|\bmacmillan\b|\bunicef\b|\bcharity\b", "Gifts & charity"),
    (r"\bryanair\b|\beasyjet\b|\bbritish airways\b|\bba\.com\b|\bwizz\b|\bjet2\b|\bvirgin atlantic\b|\btui\b.*fl|\bnorwegian\b|\bvueling\b|\bklm\b|\blufthansa\b|\bair france\b|\bemirates\b|\bqatar\b|\baer lingus\b|\btransavia\b|\bloganair\b", "Flights"),
    (r"\bairbnb\b|\bbooking\.com\b|\bhotels\.com\b|\bexpedia\b|\bpremier inn\b|\btravelodge\b|\bhilton\b|\bmarriott\b|\bihg\b|\bholiday inn\b|\bhostelworld\b|\bvrbo\b|\bhotel\b|\bhostel\b", "Accommodation"),
    (r"\bnon-?sterling\b|\bforeign\b.*\bfee\b|\boverdraft\b|\bunpaid\b.*\bfee\b|\blate payment\b|\bpenalty\b|\bpcn\b|\bmonthly fee\b|\baccount fee\b", "Fees & charges"),
    (r"\batm\b|\bcash withdrawal\b|\bcash machine\b|\blink\b.*cash|\bcashpoint\b", "Cash"),
    (r"\bvanguard\b|\btrading ?212\b|\bhargreaves\b|\baj bell\b|\bfreetrade\b|\bnutmeg\b|\bmoneybox\b|\bcoinbase\b|\bpension\b|\bwealthify\b|\binteractive investor\b", "Investments"),
    (r"\bpremium bonds\b|\bns ?& ?i\b|\bisa\b|\bsavings\b|\bsaver\b|\bchip\b|\bplum\b", "Savings"),
    (r"\brent\b|\bmortgage\b|\bletting\b|\bopenrent\b|\bfoxtons\b", "Rent & mortgage"),
]
BUILTIN_RULES: list[tuple[re.Pattern[str], str]] = [(re.compile(p, re.I), c) for p, c in _BUILTIN]

# Bank-provided categories (Monzo, Starling, Revolut CSV exports) -> ours. Used only as a hint
# after rules and memory have had their say.
BANK_CATEGORY_HINTS: dict[str, str | None] = {
    "groceries": "Groceries",
    # Akahu (NZ) category names
    "supermarkets and grocery stores": "Groceries",
    "cafes and restaurants": "Eating out",
    "takeaway food": "Takeaway",
    "fuel stations": "Fuel & car",
    "public transport": "Transport",
    "taxis and rideshare": "Transport",
    "pharmacies": "Health",
    "electricity": "Energy",
    "telecommunications": "Broadband & phone",
    "airlines": "Flights",
    "accommodation": "Accommodation",
    "atms": "Cash",
    "eating_out": "Eating out",
    "eating out": "Eating out",
    "restaurants": "Eating out",
    "takeaway": "Takeaway",
    "transport": "Transport",
    "bills": "Subscriptions",
    "entertainment": "Entertainment",
    "shopping": "Shopping",
    "holidays": "Holiday spending",
    "travel": "Holiday spending",
    "personal_care": "Personal care",
    "personal care": "Personal care",
    "health": "Health",
    "gifts": "Gifts & charity",
    "charity": "Gifts & charity",
    "cash": "Cash",
    "general": None,
    "income": "Other income",
    "salary": "Salary",
    "savings": "Savings",
    "family": None,
    "expenses": None,
    "fuel": "Fuel & car",
    "lifestyle": "Shopping",
    "household": "Household",
}


def builtin_category(text: str) -> str | None:
    for rx, cat in BUILTIN_RULES:
        if rx.search(text):
            return cat
    return None


def bank_hint(value: str | None) -> str | None:
    if not value:
        return None
    return BANK_CATEGORY_HINTS.get(value.strip().lower())
