"""Local Ad Studio (Streamlit Community Cloud).
Product photo + offer -> ready-to-post Instagram / WhatsApp Status ads and a short video.
AI copy: Google Gemini, using the owner's key from Streamlit secrets (GEMINI_API_KEY). Visitors need no login.
"""
import datetime, hashlib, io, json, os, re, time, uuid

import streamlit as st
from PIL import Image, ImageOps

st.set_page_config(page_title="Local Ad Studio", page_icon="🛍️", layout="wide")

try:  # secrets -> env before importing the core (GEMINI_API_KEY, GEMINI_API_KEY_2, ..., GEMINI_MODEL)
    for k in st.secrets:
        if str(k).startswith("GEMINI_"):
            os.environ[str(k)] = str(st.secrets[k])
except Exception:
    pass

import adcore as core

ss = st.session_state
for k, v in {"run": None, "t0": None, "photo_id": None, "approved_sig": None, "files": None}.items():
    ss.setdefault(k, v)

st.markdown("""
<style>
.hero{background:#2a1f5c;color:#fff8ec;border-radius:18px;padding:20px 24px;margin-bottom:8px}
.hero h1{color:#fff8ec;font-size:38px;margin:0;padding:0}.hero h1 span{color:#f2a516}
.hero p{color:#d9d0ff;margin:6px 0 0}
</style>
<div class="hero"><h1>Local <span>Ad Studio</span></h1>
<p>Product photo + offer → ready-to-post Instagram &amp; WhatsApp Status ads (and a short video) in English and one Indian language.
Nothing is posted until the shop owner approves.</p></div>
""", unsafe_allow_html=True)

if not core.api_key():
    st.error("The owner has not added GEMINI_API_KEY in the app's Secrets yet (Manage app → Settings → Secrets).")


def load_img(up, mode):
    if up is None:
        return None
    img = ImageOps.exif_transpose(Image.open(up))
    img.thumbnail((1600, 1600))
    return img.convert(mode)


left, right = st.columns([4, 6], gap="large")

with left:
    with st.expander("1 · Shop profile", expanded=True):
        a, b = st.columns(2)
        shop = a.text_input("Shop name", placeholder="Sharma Hardware", key="shop")
        stype = b.text_input("Type of shop", placeholder="Hardware store", key="stype")
        a, b = st.columns(2)
        area = a.text_input("Area / city", placeholder="Andheri West, Mumbai", key="area")
        contact = b.text_input("Phone or Instagram", placeholder="98xxxxxx10", key="contact")
        a, b, c = st.columns([2, 1, 1])
        lang = a.selectbox("Second language", list(core.LANGS), index=0, key="lang")
        c1 = b.color_picker("Main colour", "#2A1F5C", key="c1")
        c2 = c.color_picker("Accent colour", "#F2A516", key="c2")
        tone = st.text_input("Tone of voice", placeholder="Friendly, local, trustworthy", key="tone")
        ban = st.text_area("Never say (banned claims)", placeholder="No 'cheapest in Mumbai', no medical cure claims", height=70, key="ban")
        logo_up = st.file_uploader("Logo (optional)", type=["png", "jpg", "jpeg", "webp"], key="logo_up")

    with st.expander("2 · This ad", expanded=True):
        photo_up = st.file_uploader("Product photo", type=["png", "jpg", "jpeg", "webp"], key="photo_up")
        if photo_up is not None:
            if ss.photo_id != photo_up.file_id:
                ss.photo_id = photo_up.file_id
                ss.t0 = time.time()
            st.image(photo_up, width=180)
        product = st.text_input("Product / service", placeholder="Asian Paints Tractor Emulsion 10L", key="product")
        offer = st.text_area("Offer (in your words)", placeholder="Diwali offer, free brush with every 10L tin", height=70, key="offer")
        a, b = st.columns(2)
        price = a.text_input("Offer price ₹", placeholder="2499", key="price")
        mrp = b.text_input("MRP / old price ₹", placeholder="2850", key="mrp")
        a, b = st.columns(2)
        valid = a.text_input("Valid till", placeholder="20 Dec", key="valid")
        cta = b.selectbox("Call to action", ["Call now", "Visit store", "WhatsApp us", "DM to order", "Book now"], key="cta")
        op = st.text_input("Made by (team member)", placeholder="Your name", key="op")
        go = st.button("Make my ad", type="primary", use_container_width=True)
        st.caption("Copy is written by Google Gemini from your facts only. Prices on the ad come from the boxes above, never from the AI.")

f = {"shop": shop, "stype": stype, "area": area, "contact": contact, "lang": lang, "c1": c1, "c2": c2, "tone": tone,
     "ban": ban, "logo": load_img(logo_up, "RGBA"), "photo": load_img(photo_up, "RGB"), "product": product, "offer": offer,
     "price": price, "mrp": mrp, "valid": valid, "cta": cta, "op": op}

EDIT_KEYS = ["head", "head_local", "sub", "sub_local", "badge", "caption", "whatsapp"]

if go:
    if not core.api_key():
        st.toast("Add GEMINI_API_KEY in Secrets first.")
    elif f["photo"] is None:
        left.error("Upload a product photo first.")
    elif not shop.strip() or not product.strip():
        left.error("Add the shop name and the product.")
    else:
        lang_rule = ("none; set head_local and sub_local to empty strings" if lang == "English only" else
                     f"{lang}, in its native script, natural everyday wording a local customer would use (not a stiff literal translation)")
        facts = json.dumps({"shop": shop, "type": stype, "area": area, "contact": contact, "tone": tone, "never_say": ban,
                            "product": product, "offer": offer, "offer_price": price, "mrp": mrp, "valid_till": valid,
                            "call_to_action": cta}, ensure_ascii=False)
        t = time.time()
        try:
            with st.spinner("Writing your ad… (10–20 seconds)"):
                r, model, usage = core.call_gemini(core.PROMPT.format(facts=facts, lang_rule=lang_rule), f["photo"])
            ai = {k: str(r.get(k, "") or "") for k in EDIT_KEYS}
            ai["flags"] = [str(x) for x in (r.get("flags") or [])]
            ss.run = {"id": uuid.uuid4().hex[:10], "ai": ai, "gen_seconds": round(time.time() - t), "model": model,
                      "in_tok": usage.get("promptTokenCount", ""), "out_tok": usage.get("candidatesTokenCount", ""), "decided": None}
            for k in EDIT_KEYS:
                ss["e_" + k] = ai[k]
            ss.e_label = True
            ss.approved_sig = None; ss.files = None
            st.rerun()
        except core.AdError as e:
            left.error(str(e))

with right:
    st.subheader("3 · Preview, edit, approve")
    run = ss.run
    if not run:
        st.info("Fill in the shop once, upload a product photo, add the offer and press **Make my ad**. Your ad appears here.")
    else:
        a, b, c = st.columns(3)
        size = a.radio("Size", list(core.SIZES), horizontal=False, key="size")
        layout = b.radio("Layout", ["Bold", "Full photo", "Split"], key="layout")
        txt = c.radio("Text", ["Both", "English", "Local"], key="txt")

        with st.expander("Edit the words", expanded=False):
            a, b = st.columns(2)
            a.text_input("Headline (English)", key="e_head"); b.text_input("Headline (local)", key="e_head_local")
            a.text_input("Line 2 (English)", key="e_sub"); b.text_input("Line 2 (local)", key="e_sub_local")
            a.text_input("Badge", key="e_badge"); b.checkbox('Show "AI-assisted creative" label', key="e_label")
            st.text_area("Instagram caption", key="e_caption", height=110)
            st.text_area("WhatsApp message", key="e_whatsapp", height=90)

        ad = {k: ss["e_" + k] for k in EDIT_KEYS}
        ad["flags"] = run["ai"]["flags"]
        ad["label"] = "AI-assisted creative" if ss.e_label else ""
        flags = core.check_flags(ad, f)
        sig_src = json.dumps({**{k: v for k, v in f.items() if k not in ("photo", "logo")}, "ad": ad, "layout": layout, "txt": txt,
                              "photo": ss.photo_id, "logo": getattr(logo_up, "file_id", None)}, ensure_ascii=False, default=str)
        sig = hashlib.md5(sig_src.encode()).hexdigest()

        img = core.draw_ad(size, layout, txt, ad, f)
        st.image(img, use_container_width=True if size != "Story / Status 9:16" else False,
                 width=None if size != "Story / Status 9:16" else 420)
        if flags:
            st.warning("**Check before approving:**\n" + "\n".join(f"- {x}" for x in flags))
        else:
            st.success("No problems found by the automatic checks.")

        approved_now = ss.approved_sig == sig
        if approved_now:
            st.markdown("**✅ Approved by owner and logged.** Download, post, then screenshot the live post for the evidence folder.")
        elif run.get("decided") == "rejected":
            st.markdown("**Rejected and logged.** Change the offer or photo and press Make my ad again.")
        else:
            st.markdown(f"**Draft — waiting for owner approval.** Written in {run['gen_seconds']}s by {run['model']}.")

        def log(status):
            ai = run["ai"]
            edited = any((ai.get(k) or "") != (ad.get(k) or "") for k in EDIT_KEYS)
            row = {"id": run["id"], "time_ist": datetime.datetime.now(core.IST).strftime("%d %b %Y %H:%M"), "shop": shop,
                   "shop_type": stype, "product": product, "offer": offer, "price": price, "mrp": mrp, "language": lang,
                   "layout": layout, "status": status, "edited": "yes" if edited else "no",
                   "minutes": f"{(time.time() - ss.t0) / 60:.1f}" if ss.t0 else "", "gen_seconds": run["gen_seconds"],
                   "made_by": op, "model": run["model"], "input_tokens": run["in_tok"], "output_tokens": run["out_tok"],
                   "ai_head": ai.get("head"), "final_head": ad["head"], "ai_head_local": ai.get("head_local"),
                   "final_head_local": ad["head_local"], "ai_caption": ai.get("caption"), "final_caption": ad["caption"],
                   "flags": " | ".join(flags)}
            core.write_row(row)

        a, b = st.columns(2)
        if a.button("Owner approves", type="primary", use_container_width=True, disabled=approved_now):
            log("approved"); run["decided"] = "approved"; ss.approved_sig = sig
            with st.spinner("Preparing images and video…"):
                files = []
                base = re.sub(r"[^\w-]+", "-", f"{shop}-{product}").strip("-")[:50] or "ad"
                for k, (_, _, suffix) in core.SIZES.items():
                    buf = io.BytesIO(); core.draw_ad(k, layout, txt, ad, f).save(buf, "PNG")
                    files.append((f"{base}-{suffix}.png", buf.getvalue(), "image/png"))
                vp = str(core.OUT_DIR / f"{run['id']}.mp4")
                core.make_video(layout, txt, ad, f, vp)
                files.append((f"{base}-reel-9x16.mp4", open(vp, "rb").read(), "video/mp4"))
                files.append((f"{base}-captions.txt",
                              f"INSTAGRAM CAPTION\n{ad['caption']}\n\nWHATSAPP MESSAGE\n{ad['whatsapp']}\n".encode("utf-8"), "text/plain"))
                ss.files = files
            ss.t0 = None
            st.rerun()
        if b.button("Reject", use_container_width=True, disabled=approved_now):
            log("rejected"); run["decided"] = "rejected"; ss.approved_sig = None; ss.files = None; ss.t0 = time.time()
            st.rerun()

        if approved_now and ss.files:
            st.markdown("**Downloads** (unlocked after approval)")
            cols = st.columns(3)
            labels = ["Post 1:1 (PNG)", "Post 4:5 (PNG)", "Story / Status 9:16 (PNG)", "Reel / Status video (MP4)", "Captions (TXT)"]
            for i, (name, data, mime) in enumerate(ss.files):
                cols[i % 3].download_button(labels[i] if i < len(labels) else name, data, file_name=name, mime=mime,
                                            use_container_width=True, key=f"dl{i}")
            vid = [d for n, d, m in ss.files if m == "video/mp4"]
            if vid:
                st.video(vid[0])
        elif run.get("decided") != "rejected":
            st.caption("Downloads unlock only after the owner approves. Changing anything after approval needs a fresh approval.")

st.divider()
st.subheader("Run log: your evidence folder")
st.caption("Every ad is logged: what went in, what the AI wrote, what the owner changed, approve/reject and minutes taken. "
           "Download the CSV after each shop visit; the free server can restart.")
rows = core.read_log()
ap = [r for r in rows if r["status"] == "approved"]
mins = sorted(float(r["minutes"]) for r in ap if r.get("minutes"))
m1, m2, m3, m4, m5 = st.columns(5)
m1.metric("Ads generated", len(rows)); m2.metric("Approved by owner", len(ap))
m3.metric("Approved after edits", f"{round(100 * sum(r['edited'] == 'yes' for r in ap) / len(ap)) if ap else 0}%")
m4.metric("Median min / approved ad", f"{mins[len(mins) // 2]:.1f}" if mins else "–"); m5.metric("Shops", len({r["shop"] for r in rows}))
if rows:
    st.dataframe([{"When (IST)": r["time_ist"], "Shop": r["shop"], "Product": r["product"], "Headline used": r["final_head"],
                   "Status": r["status"], "Edited": r["edited"], "Min": r["minutes"], "By": r["made_by"]} for r in reversed(rows)],
                 use_container_width=True, hide_index=True)
    st.download_button("Download log CSV", core.LOG_PATH.read_bytes(), file_name="ad-studio-run-log.csv", mime="text/csv")
else:
    st.caption("No runs yet.")
