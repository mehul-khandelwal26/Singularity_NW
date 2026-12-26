"""Reviewed issuer terms. Dates and supporting documents are in portfolio_evidence.csv."""
from decimal import Decimal

from .entitlements import Leg, Rights, Scheme

SALE = "pooled sale, net proceeds, amount unknown"
WHOLE = "whole shares for whole eligible holdings"
IGNORE = "ignore fraction for basic allocation"
PENDING = "review fraction settlement"

# A later call applies to holders of the partly paid line on its own record date.
CALL = dict(isin="IN9397D01014", notice="2025-12-18", record="2026-02-06",
            opens="2026-03-02", closes="2026-03-16", amount=Decimal("401.25"),
            suspension="2026-02-06", conversion_approval="2026-03-18")

SCHEMES = (
    Scheme("BHARTIARTL", "INE397D01024", "rights", "2021-09-28", "2021-09-22",
           "air_terms", "air_notice air_terms air_allot air_listing air_call air_stop air_conversion",
           (Leg("partly paid", "AIRTELPP", "IN9397D01014", "1:14", IGNORE,
                "2021-11-02", "2021-10-28"),),
           "Warm-up only. No assumed position. Check payment and separate conversion approval.",
           ex="2021-09-27", allotment="2021-10-27",
           rights=Rights("AIRTEL-RE", "INE397D20024", "2021-10-05", "2021-10-14",
                         "2021-10-21", Decimal(5), Decimal(530), Decimal("133.75"))),
    Scheme("MINDTREE", "INE018I01017", "merger", "2022-11-24", "2022-11-14",
           "mind", "mind mind_issue mind_stop",
           (Leg("LTI ordinary", "LTI", "INE214T01019", "73:100", SALE, "2022-12-05"),),
           "Existing LTI lots survive. Check delivery and fractional proceeds separately.",
           effective="2022-11-14", allotment="2022-11-25", suspension="2022-11-23"),
    Scheme("INOXLEISUR", "INE312H01016", "merger", "2023-02-17", "2022-03-27",
           "inox_issue", "inox_ratio inox_effect inox_issue inox_stop",
           (Leg("PVR ordinary", "PVR", "INE191H01014", "3:10", PENDING),),
           "Outside predecessor. No award for holding PVR. Check new lot admission and fractions.",
           effective="2023-02-06", allotment="2023-02-22", suspension="2023-02-17"),
    Scheme("RELIANCE", "INE002A01018", "demerger", "2023-07-20", "2023-07-08",
           "ril", "ril jio jio_listing jio_credit ril_open",
           (Leg("financial services", "JIOFIN", "INE758E01017", "1:1", WHOLE,
                "2023-08-21", "2023-08-10"),),
           "Credited shares frozen pending listing. Interim value open.",
           ex="2023-07-20", effective="2023-07-01", allotment="2023-08-10"),
    Scheme("TATACOFFEE", "INE493A01027", "restructuring", "2024-01-15", "2023-12-28",
           "coffee", "coffee_effect coffee coffee_sale coffee_stop",
           (Leg("plantation", "TATACONSUM", "INE192A01025", "1:22", SALE, leg_id="plantation_transfer"),
            Leg("amalgamation", "TATACONSUM", "INE192A01025", "14:55", SALE, leg_id="coffee_merger")),
           "Outside holders only. Keep both trust fractions separate until settlement is reconciled.",
           effective="2024-01-01", allotment="2024-01-19", suspension="2024-01-15"),
    Scheme("TATACONSUM", "INE192A01025", "rights", "2024-07-27", "2024-07-23",
           "consumer", "consumer consumer_application consumer_issue",
           (Leg("ordinary", "TATACONSUM", "INE192A01025", "1:26", IGNORE),),
           "Only if successor shares were actually held. Verify allocation and settlement.",
           ex="2024-07-26", allotment="2024-08-23",
           rights=Rights("TATACON-RE", "INE192A20017", "2024-08-05", "2024-08-12",
                         "2024-08-19", Decimal(1), Decimal(817), Decimal(818))),
    Scheme("TATAMTRDVR", "IN9155A01020", "conversion", "2024-09-01", "2024-08-19",
           "dvr_effect", "dvr dvr_effect dvr_sale dvr_stop",
           (Leg("ordinary", "TATAMOTORS", "INE155A01022", "7:10", SALE),),
           "Only A ordinary shares convert. Trust sales for tax can reduce the net delivery.",
           effective="2024-09-01", suspension="2024-08-30"),
    Scheme("TV18BRDCST", "INE886H01027", "merger", "2024-10-16", "2024-10-04",
           "tv", "tv tv_stop tv_issue tv_sale",
           (Leg("Network18 ordinary", "NETWORK18", "INE870H01013", "100:172", SALE),),
           "Check new lot admission and net proceeds. Do not use the E18 exchange ratio.",
           effective="2024-10-03", allotment="2024-10-25", suspension="2024-10-16"),
    Scheme("TATAMOTORS", "INE155A01022", "demerger", "2025-10-14", "2025-10-01",
           "tata", "tata tmcv tata_open",
           (Leg("commercial vehicles", "TMCV", "INE1TAE01010", "1:1", WHOLE, "2025-11-12"),),
           "Passenger line continues as TMPV. Verify credit and interim value of the new line.",
           ex="2025-10-14", effective="2025-10-01", allotment="2025-10-15"),
    Scheme("VEDL", "INE205A01025", "demerger", "2026-05-01", "2026-04-20",
           "ved", "ved ved_list aluminium power oil iron ved_open",
           (Leg("aluminium", "VAML", "INE1CDF01017", "1:1", WHOLE, "2026-06-15", leg_id="aluminium"),
            Leg("merchant power", "VEDPOWER", "INE694L01019", "1:1", WHOLE, "2026-06-15", leg_id="power"),
            Leg("oil and gas", "VOGL", "INE704J01044", "1:1", WHOLE, "2026-06-15", leg_id="oil_gas"),
            Leg("iron and steel", "VISL", "INE1CLE01013", "1:1", WHOLE, "2026-06-15", leg_id="iron_steel")),
           "Track four credits and interim valuations separately. TSPL became Vedanta Power and MEL became VOGL.",
           ex="2026-04-30", effective="2026-05-01", allotment="2026-05-04"),
)
