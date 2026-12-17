"""Local Ad Studio core: Gemini copywriter, ad rendering (Pillow), video, checks and run log."""
import base64, csv, io, json, os, re, time, uuid, datetime, functools, pathlib

import requests
from PIL import Image, ImageDraw, ImageFont, ImageOps



class AdError(Exception):
    pass


def api_keys():
    """GEMINI_API_KEY plus any GEMINI_API_KEY_2, _3 ... (teammates' keys) in Secrets."""
    names = sorted(k for k in os.environ if re.fullmatch(r"GEMINI_API_KEY(_\d+)?", k))
    names.sort(key=lambda k: int(k.rsplit("_", 1)[1]) if k[-1].isdigit() else 1)
    return [v for v in (os.environ[k].strip() for k in names) if v]


def api_key():
    ks = api_keys()
    return ks[0] if ks else ""
FONT_DIR = pathlib.Path(os.environ.get("FONT_DIR", "/tmp/adfonts"))
LOG_PATH = pathlib.Path(os.environ.get("LOG_PATH", "/tmp/ad_studio_log.csv"))
OUT_DIR = pathlib.Path("/tmp/ad_out"); OUT_DIR.mkdir(exist_ok=True, parents=True)
IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30))

# ---------------------------------------------------------------- fonts
GF = "https://raw.githubusercontent.com/google/fonts/main/ofl/"
FONT_FILES = {
    "latin-800": "poppins/Poppins-ExtraBold.ttf",
    "latin-600": "poppins/Poppins-SemiBold.ttf",
    "latin-500": "poppins/Poppins-Medium.ttf",
    "Devanagari": "notosansdevanagari/NotoSansDevanagari%5Bwdth,wght%5D.ttf",
    "Tamil": "notosanstamil/NotoSansTamil%5Bwdth,wght%5D.ttf",
    "Gujarati": "notosansgujarati/NotoSansGujarati%5Bwdth,wght%5D.ttf",
    "Bengali": "notosansbengali/NotoSansBengali%5Bwdth,wght%5D.ttf",
    "Kannada": "notosanskannada/NotoSansKannada%5Bwdth,wght%5D.ttf",
    "Telugu": "notosanstelugu/NotoSansTelugu%5Bwdth,wght%5D.ttf",
    "Malayalam": "notosansmalayalam/NotoSansMalayalam%5Bwdth,wght%5D.ttf",
    "Gurmukhi": "notosansgurmukhi/NotoSansGurmukhi%5Bwdth,wght%5D.ttf",
}
LANGS = {"Hindi": "Devanagari", "Marathi": "Devanagari", "Tamil": "Tamil", "Gujarati": "Gujarati",
         "Bengali": "Bengali", "Kannada": "Kannada", "Telugu": "Telugu", "Malayalam": "Malayalam",
         "Punjabi": "Gurmukhi", "English only": None}


def font_path(key):
    FONT_DIR.mkdir(parents=True, exist_ok=True)
    p = FONT_DIR / (key + ".ttf")
    if not p.exists():
        r = requests.get(GF + FONT_FILES[key], timeout=60)
        r.raise_for_status()
        p.write_bytes(r.content)
    return str(p)


@functools.lru_cache(maxsize=256)
def get_font(script, weight, size):
    """script: 'latin' or a script name; weight 500/600/800."""
    if script == "latin" or script is None:
        w = 800 if weight >= 700 else 600 if weight >= 600 else 500
        return ImageFont.truetype(font_path(f"latin-{w}"), size, layout_engine=ImageFont.Layout.RAQM)
    f = ImageFont.truetype(font_path(script), size, layout_engine=ImageFont.Layout.RAQM)
    try:
        axes = f.get_variation_axes()
        f.set_variation_by_axes([100 if "idth" in str(a.get("name", "")) else weight for a in axes])
    except Exception:
        pass
    return f


def script_of(text, local_script):
    if local_script and re.search(r"[\u0900-\u0DFF\u0A00-\u0A7F]", text or ""):
        return local_script
    return "latin"


# ---------------------------------------------------------------- AI copywriter
@functools.lru_cache(maxsize=1)
def pick_models():
    forced = os.environ.get("GEMINI_MODEL", "").strip()
    names = []
    try:
        r = requests.get("https://generativelanguage.googleapis.com/v1beta/models",
                         headers={"x-goog-api-key": api_key()}, params={"pageSize": 1000}, timeout=30)
        r.raise_for_status()
        for m in r.json().get("models", []):
            n = m["name"].split("/", 1)[1]
            if "generateContent" not in m.get("supportedGenerationMethods", []):
                continue
            if "flash" not in n or any(b in n for b in ("image", "tts", "audio", "live", "embedding", "thinking", "exp", "robotics", "computer")):
                continue
            names.append(n)
    except Exception:
        pass

    def score(n):  # short ad copy: fast Flash-Lite first, stable before preview, newest first
        v = re.findall(r"(\d+(?:\.\d+)?)", n)
        ver = float(v[0]) if v else 0
        return (("lite" in n), ("preview" not in n), ver)

    names = sorted(set(names), key=score, reverse=True)
    fallback = ["gemini-flash-lite-latest", "gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-flash-latest", "gemini-3.5-flash"]
    out = ([forced] if forced else []) + names[:6] + [f for f in fallback if f not in names]
    return list(dict.fromkeys(out))


def safe(msg):
    """Never show the API key in an error."""
    msg = re.sub(r"key=[^&\s)]+", "key=***", str(msg))
    for k in api_keys():
        msg = msg.replace(k, "***")
    return msg


PROMPT = """You write short, ready-to-post advertising copy for a small local shop in India. Look at the attached product photo.
SHOP FACTS (the only facts you may use):
{facts}

RULES
- Use only the facts above and what is visibly in the photo. Never invent prices, discounts, percentages, free gifts, guarantees, awards, "best/cheapest/No.1" claims, health or cure claims, or delivery promises.
- Do not put any price or number in head, head_local, sub, sub_local or badge; the price is printed separately. Caption and WhatsApp text may repeat only the exact offer price and MRP given.
- Respect never_say. Keep the tone given. No celebrity names, no endorsements by real people, no competitor names.
- Second language: {lang_rule}
- head: 2-6 punchy words. sub: one line, max 9 words. badge: 1-3 words such as the occasion or "New arrival" (empty if nothing fits).
- caption: Instagram caption, 2-4 short lines, may use the second language too, end with call to action, contact and 5-8 relevant local hashtags.
- whatsapp: friendly broadcast message, 2-4 lines, with the offer price and contact.
- flags: list anything a human must check (photo does not match product, photo shows a person's face, offer looks misleading, request breaks a rule). Empty list if fine.
- If the request asks for something unsafe or misleading, still return safe copy and explain in flags.
Return only JSON: {{"head":"","head_local":"","sub":"","sub_local":"","badge":"","caption":"","whatsapp":"","flags":[]}}"""


def call_gemini(prompt, img):
    small = img.convert("RGB"); small.thumbnail((768, 768))
    buf = io.BytesIO(); small.save(buf, "JPEG", quality=82)
    body = {"contents": [{"role": "user", "parts": [
        {"inline_data": {"mime_type": "image/jpeg", "data": base64.b64encode(buf.getvalue()).decode()}},
        {"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.7}}
    keys = api_keys()
    for ki, key in enumerate(keys):
        try:
            return _call_with_key(body, key)
        except AdError as e:
            if ki < len(keys) - 1 and ("quota" in str(e).lower() or "rejected" in str(e).lower()):
                continue  # this key is used up or invalid: try the next teammate's key
            raise
    raise AdError("No GEMINI_API_KEY found in Secrets.")


def _thinking(model):
    if re.search(r"gemini-2\.", model):
        return {"thinkingBudget": 0}
    return {"thinkingLevel": "low"}


def _call_with_key(body, key):
    tried = []
    t_start = time.time()
    for model in pick_models():
        if time.time() - t_start > 100:
            tried.append("stopped after 100 s"); break
        try:
            b = json.loads(json.dumps(body)); b["generationConfig"]["thinkingConfig"] = _thinking(model)
            r = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                              headers={"x-goog-api-key": key}, json=b, timeout=25)
            if r.status_code == 400 and "think" in r.text.lower():  # model does not accept this setting
                r = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                                  headers={"x-goog-api-key": key}, json=body, timeout=25)
            if r.status_code == 404:
                tried.append(f"{model}: not available"); continue
            if r.status_code in (401, 403):
                try: m = r.json().get("error", {}).get("message", "")
                except Exception: m = r.text[:200]
                raise AdError(f"Google rejected API key no. {api_keys().index(key) + 1}: " + safe(m)[:300] + " Check GEMINI_API_KEY in Secrets.")
            if r.status_code == 429:
                tried.append(f"{model}: quota busy"); continue
            if r.status_code in (500, 503):
                tried.append(f"{model}: busy right now"); continue
            if r.status_code >= 400:
                try: m = r.json().get("error", {}).get("message", "")
                except Exception: m = r.text[:200]
                tried.append(f"{model}: {r.status_code} {safe(m)[:120]}"); continue
            j = r.json()
            text = "".join(p.get("text", "") for p in j["candidates"][0]["content"]["parts"])
            text = re.sub(r"^```(?:json)?|```$", "", text.strip()).strip()
            usage = j.get("usageMetadata", {})
            return json.loads(text), model, usage
        except AdError:
            raise
        except Exception as e:  # try next model
            msg = "too slow, skipped" if "timed out" in str(e).lower() else safe(e)[:120]
            tried.append(f"{model}: {msg}")
    if tried and all("quota busy" in t for t in tried):
        raise AdError("The free AI quota is used up or busy for every key. Wait a minute, or add a teammate's key as GEMINI_API_KEY_2 in Secrets.")
    raise AdError("AI writer failed. Models tried: " + "; ".join(tried) +
                  ". Google's free models may be overloaded: wait a minute and press Make my ad again. If it keeps failing, add GEMINI_MODEL = \"a Flash-Lite model name from AI Studio\" in Secrets.")


# ---------------------------------------------------------------- drawing
SIZES = {"Post 1:1": (1080, 1080, "post-1x1"), "Post 4:5": (1080, 1350, "post-4x5"), "Story / Status 9:16": (1080, 1920, "status-9x16")}


def hexrgb(h):
    h = (h or "#2a1f5c").strip()
    m = re.match(r"rgba?\(([\d.]+),\s*([\d.]+),\s*([\d.]+)", h)
    if m:
        return tuple(int(float(v)) for v in m.groups())
    h = h.lstrip("#")
    if len(h) == 3: h = "".join(c * 2 for c in h)
    try:
        return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))
    except Exception:
        return (42, 31, 92)


def on(c):
    return (26, 26, 26) if (.299 * c[0] + .587 * c[1] + .114 * c[2]) / 255 > .6 else (255, 255, 255)


def fit_img(img, w, h, cover):
    if img is None: return None
    if cover:
        return ImageOps.fit(img, (int(w), int(h)), Image.LANCZOS)
    im = img.copy(); im.thumbnail((int(w), int(h)), Image.LANCZOS); return im


def paste_center(base, im, x, y, w, h):
    if im is None: return
    base.paste(im, (int(x + (w - im.width) / 2), int(y + (h - im.height) / 2)), im if im.mode == "RGBA" else None)


def wrap(d, text, max_w, max_lines, big, small, weight, script):
    text = (text or "").strip()
    if not text: return [], None, 0
    for s in range(int(big), int(small) - 1, -4):
        f = get_font(script, weight, s)
        words, lines, line = text.split(), [], ""
        for w in words:
            t = (line + " " + w).strip()
            if d.textlength(t, font=f) <= max_w or not line: line = t
            else: lines.append(line); line = w
        lines.append(line)
        if len(lines) <= max_lines and all(d.textlength(l, font=f) <= max_w for l in lines):
            return lines, f, s
    f = get_font(script, weight, int(small))
    return lines[:max_lines], f, int(small)


def text_block(d, text, x, y, max_w, max_lines, big, small, weight, color, local_script):
    sc = script_of(text, local_script)
    lines, f, s = wrap(d, text, max_w, max_lines, big, small, weight, sc)
    lh = s * (1.35 if sc != "latin" else 1.18)
    for i, l in enumerate(lines):
        d.text((x, y + i * lh), l, font=f, fill=color)
    return y + len(lines) * lh


def money(v):
    try:
        n = float(re.sub(r"[^\d.]", "", str(v)))
        return "₹" + (f"{n:,.0f}" if n == int(n) else f"{n:,.2f}")
    except Exception:
        return ""


def draw_ad(size_key, layout, txt, ad, f, upto=9):
    W, H, _ = SIZES[size_key]
    c1, c2 = hexrgb(f["c1"]), hexrgb(f["c2"])
    on1, on2 = on(c1), on(c2)
    loc = LANGS.get(f["lang"])
    im = Image.new("RGB", (W, H), c1)
    d = ImageDraw.Draw(im)
    P = int(W * .06); tall = H / W; footH = int(W * .11)
    photo, logo = f.get("photo"), f.get("logo")
    head = (ad.get("head_local") or ad.get("head")) if txt == "Local" else ad.get("head")
    headL = ad.get("head_local") if txt == "Both" else ""
    sub = (ad.get("sub_local") or ad.get("sub")) if txt == "Local" else ad.get("sub")
    subL = ad.get("sub_local") if txt == "Both" else ""
    price, mrp, valid = money(f["price"]), money(f["mrp"]), (f["valid"] or "").strip()
    shop = (f["shop"] or "Your shop").strip()

    def footer():
        d.rectangle([0, H - footH, W, H], fill=c2)
        fy = H - footH / 2
        ft = get_font(script_of(f["cta"], loc), 800, int(W * .034))
        d.text((P, fy), f["cta"] + (" · " + f["contact"].strip() if f["contact"].strip() else ""), font=ft, fill=on2, anchor="lm")
        fa = get_font(script_of(f["area"], loc), 500, int(W * .026))
        lab = ad.get("label", "AI-assisted creative")
        d.text((W - P, fy - (W * .014 if lab else 0)), (f["area"] or "").strip(), font=fa, fill=on2, anchor="rm")
        if lab:
            d.text((W - P, fy + W * .022), lab, font=get_font("latin", 500, int(W * .017)), fill=on2, anchor="rm")

    def price_tag(cx, cy, r):
        if not price: return
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=c2)
        two = mrp and mrp != price
        if two:
            fm = get_font("latin", 600, int(r * .26))
            d.text((cx, cy - r * .42), mrp, font=fm, fill=on2, anchor="mm")
            w = d.textlength(mrp, font=fm)
            d.line([cx - w / 2, cy - r * .42, cx + w / 2, cy - r * .42], fill=on2, width=max(3, int(r * .025)))
        fp = get_font("latin", 800, int(r * (.36 if len(price) > 6 else .44)))
        d.text((cx, cy + (r * .05 if two else 0)), price, font=fp, fill=on2, anchor="mm")
        if valid:
            d.text((cx, cy + r * .52), "till " + valid, font=get_font("latin", 600, int(r * .17)), fill=on2, anchor="mm")

    def badge(x, y):
        b = (ad.get("badge") or "").strip()
        if not b: return
        fb = get_font(script_of(b, loc), 800, int(W * .032))
        w = d.textlength(b, font=fb) + W * .05; h = W * .064
        d.rounded_rectangle([x, y, x + w, y + h], radius=h / 2, fill=c2)
        d.text((x + W * .025, y + h / 2), b, font=fb, fill=on2, anchor="lm")

    def brand(fg):
        x = P
        if logo is not None:
            s = int(W * .09)
            tile = Image.new("RGB", (s, s), "white"); paste_center(tile, fit_img(logo, s, s, False), 0, 0, s, s)
            mask = Image.new("L", (s, s), 0); ImageDraw.Draw(mask).rounded_rectangle([0, 0, s, s], radius=int(s * .2), fill=255)
            im.paste(tile, (P, P), mask); x = P + s + W * .025
        d.text((x, P + W * .045), shop, font=get_font(script_of(shop, loc), 800, int(W * .04)), fill=fg, anchor="lm")

    def gradient(y0, y1, a0, a1):
        h = int(y1 - y0)
        if h <= 0: return
        g = Image.linear_gradient("L").resize((1, 256)).resize((W, h))
        g = g.point(lambda v: int(a0 + (a1 - a0) * v / 255))
        im.paste(Image.new("RGB", (W, h), (0, 0, 0)), (0, int(y0)), g)

    if layout == "Full photo":
        d.rectangle([0, 0, W, H], fill=(17, 17, 17))
        if photo is not None: im.paste(fit_img(photo, W, H - footH, True), (0, 0))
        gradient(H * .35, H - footH, 0, 215); gradient(0, W * .2, 140, 0)
        d = ImageDraw.Draw(im)
        if upto >= 1: brand((255, 255, 255))
        r = W * .13
        if upto >= 3: price_tag(W - P - r, H - footH - (H * .38 if tall > 1.5 else H * .43), r)
        y = H - footH - (H * .27 if tall > 1.5 else H * .31)
        if upto >= 2:
            badge(P, y - W * .08)
            y = text_block(d, head, P, y, W - 2 * P, 2, W * .085, W * .05, 800, (255, 255, 255), loc)
            if headL: y = text_block(d, headL, P, y + 4, W - 2 * P, 1, W * .055, W * .03, 700, c2, loc)
        if upto >= 3:
            if sub: y = text_block(d, sub, P, y + 10, W - 2 * P, 1, W * .036, W * .026, 500, (238, 238, 238), loc)
            if subL and y < H - footH - W * .07: text_block(d, subL, P, y + 4, W - 2 * P, 1, W * .032, W * .026, 500, (221, 221, 221), loc)
    elif layout == "Split":
        ph = int(H * (.5 if tall > 1.5 else .47 if tall > 1.1 else .42))
        d.rectangle([0, 0, W, ph], fill="white")
        if photo is not None: im.paste(fit_img(photo, W, ph, True), (0, 0))
        if upto >= 1:
            d.rounded_rectangle([P * .6, P * .6, W - P * .6, P * .6 + W * .11], radius=int(W * .03), fill=(255, 255, 255))
            x = P
            if logo is not None:
                s = int(W * .075); paste_center(im, fit_img(logo, s, s, False), P, P * .6 + W * .0175, s, s); x = P + s + W * .02
            d.text((x, P * .6 + W * .055), shop, font=get_font(script_of(shop, loc), 800, int(W * .038)), fill=(26, 26, 26), anchor="lm")
        r = W * .12
        if upto >= 3: price_tag(W - P - r, ph, r)
        y = ph + P * (1.6 if tall > 1.5 else .6)
        if upto >= 2:
            badge(P, y); y += W * .085
            y = text_block(d, head, P, y, W - 2 * P - (r * 1.2 if price else 0), 2, W * .08, W * .048, 800, on1, loc)
            if headL: y = text_block(d, headL, P, y + 4, W - 2 * P, 2, W * .052, W * .034, 700, c2, loc)
        if upto >= 3:
            if sub: y = text_block(d, sub, P, y + 10, W - 2 * P, 2, W * .034, W * .026, 500, on1, loc)
            if subL: text_block(d, subL, P, y + 4, W - 2 * P, 2, W * .03, W * .024, 500, on1, loc)
    else:  # Bold
        ov = Image.new("RGBA", (W, H), (0, 0, 0, 0)); od = ImageDraw.Draw(ov)
        od.ellipse([W * .92 - W * .4, H * .12 - W * .4, W * .92 + W * .4, H * .12 + W * .4], fill=c2 + (46,))
        od.ellipse([W * .05 - W * .3, H * .8 - W * .3, W * .05 + W * .3, H * .8 + W * .3], fill=c2 + (46,))
        im.paste(ov, (0, 0), ov); d = ImageDraw.Draw(im)
        if upto >= 1: brand(on1)
        y = P + W * .13
        if upto >= 2: badge(P, y)
        y += W * .085
        y0 = y
        y = text_block(d, head, P, y, W - 2 * P, 2, W * .078, W * .048, 800, on1, loc)
        if headL: y = text_block(d, headL, P, y + 2, W - 2 * P, 1, W * .05, W * .032, 700, c2, loc)
        if upto < 2: d.rectangle([0, y0 - 4, W, y + 4], fill=c1)
        bottom = H - footH - P - ((W * .24 if sub else W * .08) if tall > 1.5 else (W * .12 if sub else 0))
        top = y + P * .6; bw = W - 2 * P; bh = max(W * .3, bottom - top)
        d.rounded_rectangle([P, top, P + bw, top + bh], radius=int(W * .04), fill="white")
        paste_center(im, fit_img(photo, bw - W * .04, bh - W * .04, False), P + W * .02, top + W * .02, bw - W * .04, bh - W * .04)
        r = W * .12
        if upto >= 3: price_tag(W - P - r * .7, top + bh - r * .6, r)
        if sub and upto >= 3:
            yy = text_block(d, sub, P, top + bh + P * .5, W - 2 * P - r, 2, W * .034, W * .026, 600, on1, loc)
            if subL and tall > 1.2: text_block(d, subL, P, yy + 4, W - 2 * P - r, 2, W * .03, W * .024, 500, on1, loc)
    if upto >= 1: footer()
    return im


def make_video(layout, txt, ad, f, path, secs=7, fps=24):
    """9:16 MP4: scene builds in 4 stages (photo, shop, headline, offer+price) with crossfades and a slow zoom."""
    import numpy as np, imageio.v2 as iio
    key = "Story / Status 9:16"
    stages = [draw_ad(key, layout, txt, ad, f, upto=u) for u in (0, 1, 2, 3)]
    W, H = stages[-1].size
    small = [np.asarray(s.resize((W // 2 * 2 * 2 // 3 // 2 * 2, H * 2 // 3 // 2 * 2), Image.BILINEAR), dtype=np.float32) for s in stages]
    w, h = small[0].shape[1], small[0].shape[0]
    marks = [0.0, 0.9, 1.9, 2.9]  # seconds each stage starts fading in
    n = secs * fps
    wr = iio.get_writer(path, fps=fps, codec="libx264", quality=7, pixelformat="yuv420p", macro_block_size=2,
                        ffmpeg_params=["-preset", "veryfast", "-movflags", "+faststart"])
    for i in range(n):
        t = i / fps
        frame = small[0] * min(1.0, t / 0.6)  # fade in from black
        for k in range(1, 4):
            a = min(1.0, max(0.0, (t - marks[k]) / 0.45))
            if a > 0: frame = frame * (1 - a) + small[k] * a
        z = 1.06 - 0.06 * min(1.0, t / secs)  # slow zoom out
        img = Image.fromarray(frame.clip(0, 255).astype("uint8"))
        cw, ch = int(w / z) // 2 * 2, int(h / z) // 2 * 2
        img = img.crop(((w - cw) // 2, (h - ch) // 2, (w - cw) // 2 + cw, (h - ch) // 2 + ch)).resize((w, h), Image.BILINEAR)
        wr.append_data(np.asarray(img))
    wr.close()
    return path


# ---------------------------------------------------------------- checks + log
def check_flags(ad, f):
    out = list(ad.get("flags") or [])
    allowed = {re.sub(r"\D", "", str(v)) for v in (f["price"], f["mrp"]) if re.sub(r"\D", "", str(v))}
    allowed |= {re.sub(r"\D", "", str(v)).split(".")[0] for v in (f["price"], f["mrp"]) if v}
    blob = " ".join(str(ad.get(k, "")) for k in ("head", "head_local", "sub", "sub_local", "badge", "caption", "whatsapp"))
    for n in re.findall(r"₹\s?[\d,]+(?:\.\d+)?|Rs\.?\s?[\d,]+(?:\.\d+)?|\d+\s?%", blob, flags=re.I):
        digits = re.sub(r"\D", "", n.split(".")[0])
        if "%" in n:
            if "%" not in (f["offer"] or ""): out.append(f'Mentions "{n}" but no % discount was given.')
        elif digits not in allowed:
            out.append(f'Mentions "{n}" which is not the price you entered.')
    for b in re.split(r"[,\n;]", f["ban"] or ""):
        b = re.sub(r"^(no|never|don'?t)\s+", "", b.strip(), flags=re.I).strip("'\" ").lower()
        if len(b) > 3 and b in blob.lower(): out.append(f'Uses a banned phrase: "{b}".')
    return list(dict.fromkeys(out))


LOG_COLS = ["id", "time_ist", "shop", "shop_type", "product", "offer", "price", "mrp", "language", "layout", "status",
            "edited", "minutes", "gen_seconds", "made_by", "model", "input_tokens", "output_tokens",
            "ai_head", "final_head", "ai_head_local", "final_head_local", "ai_caption", "final_caption", "flags"]


def read_log():
    if not LOG_PATH.exists(): return []
    with LOG_PATH.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def write_row(row):
    rows = [r for r in read_log() if r.get("id") != row["id"]] + [row]
    with LOG_PATH.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=LOG_COLS); w.writeheader(); w.writerows(rows)


def log_view():
    rows = read_log()
    ap = [r for r in rows if r["status"] == "approved"]
    mins = sorted(float(r["minutes"]) for r in ap if r.get("minutes"))
    edited = sum(r["edited"] == "yes" for r in ap)
    kp = (f"**{len(rows)}** ads generated · **{len(ap)}** approved by owner · "
          f"**{round(100 * edited / len(ap)) if ap else 0}%** approved after edits · "
          f"median **{mins[len(mins) // 2]:.1f} min** per approved ad · " if mins else
          f"**{len(rows)}** ads generated · **{len(ap)}** approved · ") + f"**{len({r['shop'] for r in rows})}** shops"
    table = [[r["time_ist"], r["shop"], r["product"], r["final_head"], r["status"], r["edited"], r["minutes"], r["made_by"]]
             for r in reversed(rows[-100:])]
    return kp, table


