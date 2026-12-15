"""Built-in plant care knowledge. General guidance only: real needs vary with
light, pot, soil, season and climate, so these are starting points."""
from datetime import date, timedelta

# water: typical days between waterings for a medium pot indoors
SPECIES = {
    "money_plant": dict(name="Money plant (Pothos)", water=7, light="Bright, indirect light; tolerates low light", humidity="Average", pets_toxic=True,
        tips=["Water when the top 2–3 cm of soil is dry.", "Trim long vines to keep it full.", "Yellow leaves often point to too much water."]),
    "peace_lily": dict(name="Peace lily", water=6, light="Medium to low indirect light", humidity="Likes humid air", pets_toxic=True,
        tips=["Keep soil lightly moist, never soggy.", "It droops clearly when thirsty and recovers quickly after watering.", "Brown tips can mean dry air or tap-water minerals."]),
    "aloe_vera": dict(name="Aloe vera", water=18, light="Bright light, some direct sun", humidity="Low", pets_toxic=True,
        tips=["Let the soil dry out completely between waterings.", "Use a pot with drainage holes and gritty soil.", "Soft, mushy leaves usually mean overwatering."]),
    "snake_plant": dict(name="Snake plant", water=18, light="Low to bright indirect light", humidity="Low", pets_toxic=True,
        tips=["Water sparingly, especially in winter.", "Wrinkled leaves suggest thirst; mushy base suggests rot."]),
    "zz_plant": dict(name="ZZ plant", water=18, light="Low to bright indirect light", humidity="Low", pets_toxic=True,
        tips=["Stores water in its rhizomes, so err on the dry side.", "Yellowing stems are most often caused by overwatering."]),
    "spider_plant": dict(name="Spider plant", water=7, light="Bright, indirect light", humidity="Average", pets_toxic=False,
        tips=["Brown tips are common with fluoride or minerals in tap water.", "Plantlets can be rooted in water or soil."]),
    "monstera": dict(name="Monstera", water=8, light="Bright, indirect light", humidity="Average to high", pets_toxic=True,
        tips=["Water when the top 5 cm of soil is dry.", "Provide a moss pole for larger, split leaves."]),
    "rubber_plant": dict(name="Rubber plant", water=8, light="Bright, indirect light", humidity="Average", pets_toxic=True,
        tips=["Wipe leaves occasionally so they can absorb light.", "Dropping lower leaves can mean overwatering or a cold draft."]),
    "fiddle_leaf": dict(name="Fiddle-leaf fig", water=7, light="Bright, indirect light", humidity="Average to high", pets_toxic=True,
        tips=["Dislikes being moved; keep conditions steady.", "Brown spots on leaf edges often follow overwatering or drafts."]),
    "jade": dict(name="Jade plant", water=16, light="Bright light, some direct sun", humidity="Low", pets_toxic=True,
        tips=["Water deeply but infrequently.", "Wrinkled leaves mean it is thirsty."]),
    "cactus": dict(name="Cactus", water=21, light="Full sun to bright light", humidity="Low", pets_toxic=False,
        tips=["Water deeply, then let the soil dry fully.", "Reduce watering in winter."]),
    "succulent": dict(name="Succulent (echeveria, haworthia…)", water=14, light="Bright light", humidity="Low", pets_toxic=False,
        tips=["Stretching toward the light means it needs more light.", "Never let it sit in water."]),
    "orchid": dict(name="Orchid (Phalaenopsis)", water=7, light="Bright, indirect light", humidity="Average to high", pets_toxic=False,
        tips=["Water when the bark is dry and roots look silvery.", "Do not let water collect in the crown."]),
    "tulsi": dict(name="Tulsi (holy basil)", water=3, light="Full sun, 4–6 hours", humidity="Average", pets_toxic=False,
        tips=["Pinch flower buds to keep leaves coming.", "Keep soil evenly moist, not waterlogged."]),
    "herbs": dict(name="Herbs (mint, basil…)", water=3, light="Bright light, several hours of sun", humidity="Average", pets_toxic=False,
        tips=["Harvest often to encourage bushy growth.", "Mint spreads fast; give it its own pot."]),
    "boston_fern": dict(name="Boston fern", water=4, light="Bright, indirect light", humidity="High", pets_toxic=False,
        tips=["Keep soil evenly moist.", "Mist or use a pebble tray in dry rooms."]),
    "areca_palm": dict(name="Areca palm", water=6, light="Bright, indirect light", humidity="Average to high", pets_toxic=False,
        tips=["Brown tips usually mean dry air or inconsistent watering."]),
    "aglaonema": dict(name="Chinese evergreen", water=8, light="Low to medium light", humidity="Average", pets_toxic=True,
        tips=["Very forgiving; water when the top few centimetres are dry."]),
    "dracaena": dict(name="Dracaena", water=10, light="Medium to bright indirect light", humidity="Average", pets_toxic=True,
        tips=["Sensitive to fluoride; use filtered or rain water if tips brown."]),
    "philodendron": dict(name="Philodendron", water=7, light="Bright, indirect light", humidity="Average", pets_toxic=True,
        tips=["Let the top of the soil dry between waterings."]),
    "ivy": dict(name="English ivy", water=7, light="Bright, indirect light", humidity="Average to high", pets_toxic=True,
        tips=["Spider mites like dry air; check leaf undersides."]),
    "african_violet": dict(name="African violet", water=5, light="Bright, indirect light", humidity="Average", pets_toxic=False,
        tips=["Water from the bottom and keep leaves dry."]),
    "hibiscus": dict(name="Hibiscus", water=3, light="Full sun", humidity="Average", pets_toxic=True,
        tips=["Thirsty in summer; check soil daily in hot weather."]),
    "other": dict(name="Other / not sure", water=7, light="Check the plant tag or look up your species", humidity="Varies", pets_toxic=None,
        tips=["Check the top 2–3 cm of soil before watering.", "Set your own watering interval once you learn how fast the pot dries."]),
}

POT_FACTOR = {"Small": 0.85, "Medium": 1.0, "Large": 1.2}


def species(key):
    return SPECIES.get(key) or SPECIES["other"]


def species_choices():
    items = [(k, v["name"]) for k, v in SPECIES.items() if k != "other"]
    items.sort(key=lambda kv: kv[1].lower())
    items.append(("other", SPECIES["other"]["name"]))
    return items


def recommended_interval(key, pot="Medium"):
    base = species(key)["water"]
    return max(1, round(base * POT_FACTOR.get(pot, 1.0)))


# ---- scheduling -----------------------------------------------------------
def schedule(plant, today=None):
    """Next watering date for a plant row (dict)."""
    today = today or date.today()
    rec = recommended_interval(plant["species_key"], plant["pot_size"])
    interval = plant["water_every"] or rec
    base_str = plant["last_watered"] or str(plant["added_at"])[:10]
    base = date.fromisoformat(base_str)
    due = base + timedelta(days=interval)
    left = (due - today).days
    if left < 0:
        status = "overdue"
    elif left == 0:
        status = "today"
    elif left <= 2:
        status = "soon"
    else:
        status = "ok"
    return {"interval": interval, "recommended": rec, "due": due, "days_left": left, "status": status}


def schedule_text(s):
    left = s["days_left"]
    if left < 0:
        return f"Overdue by {-left} day{'s' if left != -1 else ''}"
    if left == 0:
        return "Water today"
    if left == 1:
        return "Water tomorrow"
    return f"Water in {left} days"


# ---- vacation planning ----------------------------------------------------
def vacation_plan(key, days, pot, interval_override, depart, last_watered=None):
    sp = species(key)
    interval = interval_override or recommended_interval(key, pot)
    ratio = days / interval
    succulent = interval >= 14
    if ratio <= 0.8:
        level, method = "Low risk", "Water thoroughly just before you leave"
        aid = False
    elif ratio <= 1.5:
        level, method = "Moderate risk", ("Water deeply before leaving; no aid needed for a drought-tolerant plant"
                                           if succulent else "Self-watering aid (cotton wick or watering spikes)")
        aid = not succulent
    elif ratio <= 3:
        level, method = "High risk", ("Deep watering plus a check by a helper halfway through"
                                       if succulent else "Wick or self-watering system plus a helper check halfway through")
        aid = not succulent
    else:
        level, method = "Very high risk", "Ask a trusted person to water it. DIY setups will not cover this long"
        aid = False

    steps = []
    if aid:
        steps.append("Set up a cotton wick: one end in a clean water container, the other buried 5–8 cm in the soil. Test it for 24–48 hours before you leave.")
    if succulent:
        steps.append("Skip wicks and trays for this plant. Constant moisture can rot succulent roots. Water deeply once, then let it dry.")
    steps += [
        "Check the soil before you start. Do not begin with soil that is already waterlogged.",
        "Move the plant away from hot windows and drafts, but keep it in bright light it is used to.",
        "Remove dead leaves and check the undersides of leaves for pests.",
    ]
    if sp["humidity"].lower().startswith(("high", "likes")):
        steps.append("This plant likes humid air. Group it with other plants or place it on a tray of damp pebbles.")
    if ratio > 1.5:
        steps.append("Arrange a trusted person to check the soil and water if needed. No DIY method guarantees the right amount of water over a long trip.")

    timeline = []
    if aid:
        timeline.append((depart - timedelta(days=3), "Set up and test the wick or watering spikes"))
    timeline.append((depart - timedelta(days=2), "Check for pests and remove dead leaves"))
    timeline.append((depart - timedelta(days=1), "Water thoroughly and let excess drain away"))
    timeline.append((depart, "Move out of direct afternoon sun and leave"))
    if ratio > 1.5:
        timeline.append((depart + timedelta(days=days // 2), "Helper checks soil and tops up the water source"))
    timeline.append((depart + timedelta(days=days), "Back home: check the soil before watering, then resume your routine"))
    return {
        "plant_name": sp["name"], "days": days, "pot": pot, "interval": interval,
        "ratio": round(ratio, 1), "level": level, "method": method, "steps": steps,
        "timeline": [(d.isoformat(), t) for d, t in timeline],
        "depart": depart.isoformat(), "last_watered": last_watered or "",
        "note": "Water demand depends on species, pot, soil, temperature and light. Treat this as a starting plan, not a guaranteed water volume.",
    }


# ---- watering review ------------------------------------------------------
def review_watering(species_key, pot, your_interval):
    rec = recommended_interval(species_key, pot)
    ratio = your_interval / rec
    if ratio < 0.6:
        verdict, tone = "You may be watering too often", "warn"
        advice = (f"{species(species_key)['name']} usually needs water about every {rec} days in a {pot.lower()} pot. "
                  f"Watering every {your_interval} can keep roots wet. Check that the soil has dried in the top few centimetres, and that the pot drains.")
    elif ratio > 1.6:
        verdict, tone = "You may be watering too rarely", "warn"
        advice = (f"{species(species_key)['name']} usually needs water about every {rec} days in a {pot.lower()} pot. "
                  f"Every {your_interval} days may leave it dry for long stretches. Look for drooping, crispy edges or soil pulling away from the pot.")
    else:
        verdict, tone = "Your routine is in a sensible range", "good"
        advice = (f"Every {your_interval} days is close to the usual {rec} days for this plant. "
                  "Keep checking the soil, because season, light and pot size change how fast it dries.")
    return {"recommended": rec, "verdict": verdict, "tone": tone, "advice": advice}


SYMPTOMS = [
    dict(title="Yellow leaves", causes=["Overwatering or poor drainage (most common)", "Too little light", "Nutrient shortage in old soil", "Normal ageing of the lowest leaves"],
         check="Feel the soil 5 cm down and check that the pot has drainage holes. If it is wet, let it dry and water less often."),
    dict(title="Brown, crispy tips or edges", causes=["Dry air", "Underwatering or uneven watering", "Minerals or fluoride in tap water", "Fertilizer build-up"],
         check="Check the soil moisture and your watering rhythm. Try filtered or rain water and flush the pot with plain water."),
    dict(title="Drooping or wilting", causes=["Thirst", "Overwatering (rotten roots cannot take up water)", "Heat stress or a cold draft"],
         check="If the soil is dry, water thoroughly. If it is soggy, stop watering and check the roots for dark, mushy sections."),
    dict(title="Brown or black spots", causes=["Fungal or bacterial leaf spot from wet leaves", "Sunburn on leaves moved into strong sun", "Pests"],
         check="Remove badly affected leaves, water the soil not the leaves, and improve airflow."),
    dict(title="Leggy, stretched growth", causes=["Not enough light"],
         check="Move closer to a bright window and rotate the pot every week or two."),
    dict(title="Sticky leaves, tiny insects, fine webbing", causes=["Aphids, scale, mealybugs or spider mites"],
         check="Isolate the plant, wipe leaves with a damp cloth and treat with insecticidal soap, repeating weekly."),
    dict(title="Mushy stem or base", causes=["Root or stem rot from overwatering"],
         check="Unpot, cut away black or soft roots, repot in fresh dry mix and water lightly. Severe rot may mean taking cuttings."),
    dict(title="No new growth", causes=["Low light or winter dormancy", "Root-bound pot", "Low nutrients"],
         check="Check roots coming out of the drainage holes. In spring, repot or feed lightly if the plant is actively growing."),
]

TIPS = [
    ("Let the soil speak.", "Before watering, push a finger 3–5 cm into the soil. A dry surface does not always mean the whole pot is dry."),
    ("Drain it properly.", "After watering, let the excess run out and empty the saucer. Roots sitting in water cannot breathe."),
    ("Rotate your plants.", "Turn each pot a quarter turn every week so all sides get light and growth stays even."),
    ("Wipe the dust off.", "Dusty leaves absorb less light. A damp cloth every few weeks helps your plant work better."),
    ("Look under the leaves.", "Pests hide on leaf undersides. A quick look each week catches them early."),
    ("Water less in winter.", "Most houseplants grow slowly in cold, dim months and need water less often."),
    ("Group thirsty plants.", "Plants with similar water needs are easier to look after when they share a spot."),
    ("Use room-temperature water.", "Very cold water can shock roots. Let tap water sit for an hour first."),
    ("Check the pot size.", "A pot much too big keeps soil wet for too long. Go up one size at a time."),
    ("Take a photo monthly.", "A scan in similar light each month shows slow changes you would not notice day to day."),
    ("Feed lightly.", "During spring and summer growth, a diluted fertilizer every month or so is plenty."),
    ("Prune yellow leaves.", "Removing dead leaves lets the plant put energy into healthy growth."),
]


def tip_for(today=None):
    today = today or date.today()
    return TIPS[today.toordinal() % len(TIPS)]
