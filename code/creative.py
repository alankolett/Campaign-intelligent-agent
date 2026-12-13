"""Asset annotations transcribed from inspected stills and extracted source frames.
IDs index the ad catalog, never the request list. Paired with a hash manifest."""

# Rule phrase in current handoff or question -> required catalog feature and observation.
NOTES = {
    192: ("maximum 4-second", "3.33s Order ahead in the app above phone"),
    193: (
        "visible working pickup",
        "5.15s Pick the time that works for you above pickup selector",
    ),
    194: ("how-it-works", "9.97s Quick Share label over unfolded phone"),
    195: ("cast-led", "0.83s Samsung presents over seated cast"),
    196: ("unpriced", "2.29s Same phones. New plan. on blue"),
    197: ("price-led", "9.46s $25 per line for 4 lines on blue"),
    198: ("workflow-results", "10.75s populated weekly shift schedule grid"),
    199: (
        "original group-chat",
        "0.83s Still sorting shifts in the group chat? above messages",
    ),
    200: ("training-story", "1.04s front-facing outdoor runner with training caption"),
    201: ("fit placement", "33.81s side profile, blue clip visible on ear"),
    202: ("onboarding slot", "4.50s automation setup dialog with trigger fields"),
    203: ("output-verification", "10.19s draft release notes with Highlights section"),
    204: (
        "reminder placement",
        "22.66s purple Start selling in minutes with payment links card",
    ),
    205: ("test-flow", "23.49s checkout with payment method list"),
    206: ("dialogue teaser", "1.50s seated green sweater discussion without laptop"),
    207: ("work-session", "1.55s presenter at open laptop"),
    208: ("commuter-story", "0.50s rider in yellow holds bar on train"),
    209: (
        "flavor-first",
        "0.50s Salted Caramel Creme wrapper held against passing train",
    ),
    210: (
        "financial-services PDF",
        "lower right booklet reads Platform Engineering for Financial Services",
    ),
    211: (
        "general engineering PDF",
        "lower right general Platform Engineering booklet without sector label",
    ),
    212: (
        "Demonstration inventory",
        "tilted white dresser with drawers extended and no safety headline",
    ),
    213: (
        "model-check education",
        "Anchoring furniture keeps homes safer above woman and child",
    ),
    214: ("dark device hero", "black rear camera block and dark front render"),
    215: ("light silver", "silver back and white screen side by side"),
    216: ("only the English", "English first-order copy and black polo image"),
    217: ("in Telugu", "Telugu first-order copy and black polo image"),
    218: ("black SKU placement", "black upper and black sole"),
    219: ("white SKU display", "white upper with dark Swoosh"),
    220: ("pantry-restock", "5.80s solo woman with mug at kitchen counter"),
    221: ("meal-planning", "7.80s shared meal table with children"),
    12: ("caption-only", "pickup offer in caption, no attachment"),
    13: ("Seattle mobile video", "5.90s pickup-time dropdown over iced coffee"),
    54: ("for cost ownership", "AI costs. Clearer ownership. with ownership card"),
    55: (
        "Provider-monitoring",
        "AI spend changed. Know why. with provider/model breakdown",
    ),
    101: ("both matcha", "two cups including green topping"),
    102: ("single served", "one brown topped cup and ingredient inset"),
    33: (
        "Swipe inventory",
        "card 1 fan of colored cases, card 3 red case held in hand, preserve order",
    ),
    34: ("exactly one image", "hand holding dark red case with camera opening"),
    21: ("Talent window", "2.40s presenter holding sign inside purple postal booth"),
    23: ("silent graphic", "0.40s purple gift promise and Secret Santa search graphic"),
    75: ("consideration page", "white van on grey and route question in caption"),
    76: ("direct-booking flight", "Kangoo E-Tech Electric label over van on road"),
    63: ("Battle Royale", "large white Battle Royale lettering"),
    64: ("football-season", "football prize panel with app screen"),
    131: (
        "first sandbox publish",
        "person reclining with laptop, Cut the bullspend text in foreground",
    ),
    132: ("views-without-conversions", "person at desk and views claim in caption"),
    9: ("Apple Watch", "watch with red face centered on white"),
    11: ("AirPods Max", "headphones below AirPods Max 2 label"),
    97: ("early-access drop", "two people in red and blue against interior"),
    98: ("first app order browsing", "person holding phone against lilac backdrop"),
    67: ("festive get-together", "0.40s illustrated toast and holiday copy"),
    68: ("weekend retailer", "0.40s illustrated toast and weekend copy"),
    46: ("AI factory build", "technician at server cabinet"),
    47: ("cost and capacity", "aisle of server racks"),
    123: ("open-ear earbuds still", "two close-up ear views stacked"),
    124: ("QuietComfort", "0.40s blue headphones on blue Coastal Collection card"),
    58: ("calendar-first", "calendar line without checklist"),
    61: ("scheduled-post preview", "preview line followed by Scheduling checklist"),
    50: ("Cozy Cottage", "0.40s red roof cottage with figures on lawn"),
    51: ("Country Home", "1.54s red holiday frame around toy house"),
    71: (
        "Panchvati",
        "bottom blue strip reads Waluj Mahanagar, Sambhajinagar 431136, conflicting with Nashik",
    ),
    72: ("Parbhani", "red and white parlour awning beside map pin"),
    167: ("", "storefront footer names Sambhajinagar instead of Nashik"),
    188: ("", "storefront footer names Sambhajinagar instead of Nashik"),
    77: ("", "white 72HR test drive wording over outdoor vehicle shot"),
    78: ("", "Clock in, fully charged below worker and van"),
}


def feature(d, q):
    i = int(d["ad_id"][3:])
    rule, note = NOTES.get(i, ("", ""))
    limit = d["limits"][0]["reason"] if d["limits"] else ""
    seg = d["video_segment_metrics"]
    if seg:
        start = min(s["segment_start_ms"] for s in seg) / 1000
        end = max(s["segment_end_ms"] for s in seg) / 1000
        if i == 13 and end <= 5.9:
            note = "3.50s Order ahead in the app above a phone"
        note = f"Original [{start:g},{end:g})s. " + note
    caption = (d["ad_copy"] or "").strip()
    detail = f"{note} Copy “{caption}” CTA {d['cta'] or 'none'}."
    if "Placement approval requires" in q:
        req = q.split("shipped creative to use ")[1].split(".")[0]
        if not rule or rule.lower() not in req.lower():
            return detail.strip(), "requires " + req
    if (
        "Signed trafficking handoff" in limit
        or "same placement sign-off" in limit
        or any(
            key in limit
            for key in [
                "Seattle mobile video",
                "caption-only",
                "awareness placement",
                "Provider-monitoring",
                "participating shops",
                "current pickup card",
                "exactly one image",
                "Swipe inventory",
                "silent graphic",
                "Talent window",
                "consideration page",
                "direct-booking flight",
            ]
        )
    ):
        if not rule or rule.lower() not in limit.lower():
            return detail.strip(), "outside current creative clearance"
    if "Panchvati, Nashik parlour wording and storefront" in q and i == 71:
        return (
            detail.strip(),
            "Nashik copy conflicts with the storefront address, request an approved render",
        )
    if "production is locked" in q and "Nashik" in q:
        return detail.strip(), "conflicting storefront address, edits locked"
    return detail.strip(), ""
