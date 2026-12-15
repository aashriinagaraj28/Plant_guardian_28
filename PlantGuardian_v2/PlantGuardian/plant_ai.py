"""Leaf-colour analysis (v2).

Honest scope: this is image analysis, not a trained disease classifier. It looks at
the colours visible on foliage and reports what it can see, plus how trustworthy the
photo is. It cannot diagnose diseases or tell species apart.

Improvements over v1:
  * HSV colour classes (green / yellow / brown) instead of raw RGB averages
  * brown only counts when it touches foliage, so soil, pots and tables are ignored
  * rejects photos with no visible plant instead of scoring them
  * checks lighting and sharpness and reports a confidence level
  * produces a colour map so the person can see what was counted
"""
import numpy as np
from PIL import Image, ImageFilter

ANALYSIS_SIZE = 480


def _dilate(mask, size):
    img = Image.fromarray((mask * 255).astype("uint8"))
    return np.asarray(img.filter(ImageFilter.MaxFilter(size))) > 0


def _label(score):
    if score >= 70:
        return "Looks healthy", "Low"
    if score >= 50:
        return "Some stress visible", "Medium"
    return "Needs attention", "High"


def analyze_image(path, map_path=None):
    """Return a result dict. status is 'ok' or 'no_plant'. Raises ValueError for unreadable files."""
    try:
        img = Image.open(path).convert("RGB")
    except Exception as exc:
        raise ValueError("Could not read that image.") from exc
    img.thumbnail((ANALYSIS_SIZE, ANALYSIS_SIZE))

    hsv = np.asarray(img.convert("HSV")).astype("float32")
    hue = hsv[..., 0] * 360.0 / 255.0
    sat = hsv[..., 1] / 255.0
    val = hsv[..., 2] / 255.0

    colorful = (sat >= 0.20) & (val >= 0.15)
    green = colorful & (hue >= 65) & (hue <= 170)
    yellow = colorful & (hue >= 36) & (hue < 65) & (val >= 0.45)
    foliage = green | yellow
    brownish = (hue >= 8) & (hue < 42) & (sat >= 0.25) & (val >= 0.12) & (val < 0.75)
    brown = brownish & _dilate(foliage, 15) & ~foliage

    n = float(hue.size)
    fg, fy, fb = green.sum() / n, yellow.sum() / n, brown.sum() / n
    leaf_total = fg + fy + fb

    # Lighting and sharpness
    gray = val
    sharp = float(np.abs(np.diff(gray, axis=1)).mean() + np.abs(np.diff(gray, axis=0)).mean())
    brightness = float(val.mean())
    blown = float(((val > 0.95) & (sat < 0.10)).mean())
    quality = []
    if brightness < 0.25:
        quality.append("The photo is quite dark. Colours may look duller than they are.")
    if blown > 0.25:
        quality.append("Part of the photo is overexposed (very bright white areas).")
    if sharp < 0.012:
        quality.append("The photo looks blurry or very flat. A sharper close-up gives a better reading.")

    result = {"brightness": round(brightness, 2), "quality": quality}

    if fg + fy < 0.03:
        result.update(status="no_plant",
                      message="No clear leaves found. Move closer so the plant fills most of the frame, use daylight, and avoid busy backgrounds.")
        return result

    gs, ys, bs = fg / leaf_total, fy / leaf_total, fb / leaf_total
    score = int(round(max(10, min(97, 100 * (gs + 0.3 * ys) - 120 * bs))))
    label, risk = _label(score)

    if leaf_total < 0.15:
        quality.append("The plant fills only a small part of the photo. Get closer for a more reliable score.")
    penalties = len(quality)
    confidence = "High" if penalties == 0 else "Medium" if penalties == 1 else "Low"

    observations, steps = [], []
    if ys >= 0.25:
        observations.append(("Significant yellowing", f"About {ys*100:.0f}% of the leaf area looks yellow. Common causes are overwatering, poor drainage, low light or a nutrient shortage.", "warn"))
        steps += ["Push a finger 3–5 cm into the soil. If it is wet, hold off watering until it dries.",
                  "Make sure the pot has drainage holes and is not sitting in water.",
                  "Move to brighter indirect light if the plant is far from a window."]
    elif ys >= 0.10:
        observations.append(("Some yellowing", f"About {ys*100:.0f}% of the leaf area looks yellow. A few yellow older leaves can be normal ageing.", "note"))
        steps.append("Remove fully yellow leaves and watch whether more follow over the next two weeks.")
    if bs >= 0.10:
        observations.append(("Brown or dry patches on leaves", f"About {bs*100:.0f}% of the area around the leaves looks brown. Possible causes are dry air, underwatering, sun scorch or fertilizer build-up.", "warn"))
        steps += ["Check whether the soil is bone dry or the room air is very dry.",
                  "Trim brown tips with clean scissors and keep the natural leaf shape.",
                  "Avoid strong afternoon sun directly on the leaves."]
    elif bs >= 0.04:
        observations.append(("A little brown at leaf edges", f"About {bs*100:.0f}% of the area looks brown, which is often minor.", "note"))
    if gs >= 0.85 and ys < 0.10 and bs < 0.04:
        observations.append(("Strong green colour", "Most of the visible foliage is a healthy green with little yellow or brown.", "good"))
        steps.append("Keep your current routine and keep checking the soil before you water.")
    if not observations:
        observations.append(("Mostly green with mild colour variation", "Nothing stands out strongly in the leaf colours.", "good"))
        steps.append("Keep watching over a few weeks and compare with a new scan in similar light.")
    steps.append("Scan again in 2–4 weeks in similar lighting to see the trend.")

    result.update(
        status="ok", score=score, label=label, risk=risk, confidence=confidence,
        ratios={"green": round(gs * 100), "yellow": round(ys * 100), "brown": round(bs * 100)},
        coverage=round(leaf_total * 100),
        observations=[{"title": t, "detail": d, "level": l} for t, d, l in observations],
        steps=steps,
    )

    if map_path:
        base = np.asarray(img).astype("float32") * 0.45 + 255 * 0.55 * 0.35
        overlay = base.copy()
        for mask, color in ((green, (46, 160, 84)), (yellow, (245, 196, 40)), (brown, (150, 85, 45))):
            overlay[mask] = overlay[mask] * 0.25 + np.array(color, dtype="float32") * 0.75
        Image.fromarray(np.clip(overlay, 0, 255).astype("uint8")).save(map_path, "JPEG", quality=82)
    return result


def compare_scores(before, after):
    delta = after["score"] - before["score"]
    notes = []
    if delta >= 7:
        status, summary = "Improving", "Visible leaf colour looks healthier than before."
    elif delta <= -7:
        status, summary = "Getting worse", "More yellow or brown shows than before. Review watering, light and pests."
    else:
        status, summary = "No big change", "The leaf colours look similar to the earlier photo."
    if abs(before["brightness"] - after["brightness"]) > 0.18:
        notes.append("The two photos have noticeably different lighting, so the comparison is less reliable.")
    return {"delta": delta, "status": status, "summary": summary, "notes": notes}
