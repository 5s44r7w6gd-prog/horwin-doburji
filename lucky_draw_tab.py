"""
Lucky Draw tab for the Horwin Doburji ERP (Streamlit).

Shows every CR1 lucky-draw entry from horwindoburji.com/lucky-draw, with the
payment screenshot, so staff can verify or reject it, add walk-in entries,
export to Excel and pick the winner.

Setup
1. Put this file next to app.py.
2. In Streamlit Cloud > your app > Settings > Secrets, add:
       SUPABASE_URL = "https://xxxx.supabase.co"
       SUPABASE_SERVICE_KEY = "the sb_secret_... key (or legacy service_role key). Secret: never put it on the website"
3. In app.py:
       from lucky_draw_tab import render_lucky_draw
   and call render_lucky_draw(current_user_name) where your other tabs are drawn,
   for example as a new "Lucky Draw" item in the sidebar menu.
"""
import io
import secrets
from datetime import datetime, timezone, timedelta

import pandas as pd
import requests
import streamlit as st

PKT = timezone(timedelta(hours=5))
CLOSES_AT = datetime(2026, 12, 15, 23, 59, 59, tzinfo=PKT)
ENTRY_FEE = 1000
TABLE = "lucky_draw_entries"


def _cfg():
    url = st.secrets.get("SUPABASE_URL", "").rstrip("/")
    key = st.secrets.get("SUPABASE_SERVICE_KEY", "")
    if not url or not key:
        st.error("Lucky Draw is not connected yet. Add SUPABASE_URL and SUPABASE_SERVICE_KEY in the app's Secrets.")
        st.stop()
    h = {"apikey": key, "Content-Type": "application/json"}
    if not key.startswith("sb_"):  # old-style JWT keys also go in Authorization
        h["Authorization"] = f"Bearer {key}"
    return url, h


def _get_entries():
    url, h = _cfg()
    r = requests.get(f"{url}/rest/v1/{TABLE}?select=*&order=id.desc", headers=h, timeout=20)
    r.raise_for_status()
    return r.json()


def _update(entry_id, fields):
    url, h = _cfg()
    r = requests.patch(f"{url}/rest/v1/{TABLE}?id=eq.{entry_id}", headers=h, json=fields, timeout=20)
    r.raise_for_status()


def _add_walk_in(fields):
    url, h = _cfg()
    r = requests.post(f"{url}/rest/v1/{TABLE}", headers={**h, "Prefer": "return=representation"}, json=fields, timeout=20)
    if r.status_code == 409:
        raise ValueError("This CNIC already has an entry.")
    r.raise_for_status()
    return r.json()[0]["ticket"]


@st.cache_data(ttl=3000, show_spinner=False)
def _screenshot_url(path):
    url, h = _cfg()
    r = requests.post(f"{url}/storage/v1/object/sign/proofs/{path}", headers=h, json={"expiresIn": 3600}, timeout=20)
    if not r.ok:
        return None
    return f"{url}/storage/v1{r.json()['signedURL']}"


def _now():
    return datetime.now(PKT)


def render_lucky_draw(user_name="staff"):
    st.header("🏍️ CR1 Lucky Draw")

    left = CLOSES_AT - _now()
    if left.total_seconds() > 0:
        st.caption(f"Entries close 15 Dec 2026, 11:59 PM — {left.days} days {left.seconds // 3600} hours left")
    else:
        st.caption("Entries are closed.")

    if st.button("🔄 Refresh"):
        st.cache_data.clear()

    try:
        rows = _get_entries()
    except Exception as e:  # network or key problem
        st.error(f"Could not load entries: {e}")
        return

    df = pd.DataFrame(rows)
    total = len(df)
    verified = int((df["status"] == "verified").sum()) if total else 0
    pending = int((df["status"] == "pending").sum()) if total else 0
    rejected = int((df["status"] == "rejected").sum()) if total else 0

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("All entries", total)
    c2.metric("Waiting to check", pending)
    c3.metric("Verified", verified)
    c4.metric("Money received", f"Rs {verified * ENTRY_FEE:,}")

    tab_check, tab_add, tab_list, tab_winner = st.tabs(["✅ Check entries", "➕ Walk-in entry", "📋 All entries", "🏆 Pick winner"])

    # ---- Check entries -------------------------------------------------
    with tab_check:
        show = st.radio("Show", ["Waiting", "Verified", "Rejected", "All"], horizontal=True)
        want = {"Waiting": ["pending"], "Verified": ["verified"], "Rejected": ["rejected"], "All": ["pending", "verified", "rejected"]}[show]
        items = [r for r in rows if r["status"] in want]
        if not items:
            st.info("Nothing here.")
        for r in items:
            badge = {"pending": "🟡", "verified": "🟢", "rejected": "🔴"}[r["status"]]
            with st.expander(f"{badge} {r['ticket']} — {r['full_name']} — {r['phone']}"):
                a, b = st.columns([1, 1])
                with a:
                    st.write(f"**CNIC:** {r['cnic']}")
                    st.write(f"**Phone:** {r['phone']}")
                    st.write(f"**Address:** {r['address']}")
                    st.write(f"**TikTok / Insta:** {r.get('social_handle') or '—'}")
                    st.write(f"**Came from:** {r['source']} · {pd.to_datetime(r['created_at']).tz_convert(PKT):%d %b %Y %I:%M %p}")
                    if r.get("reject_reason"):
                        st.write(f"**Reject reason:** {r['reject_reason']}")
                    wa = "92" + r["phone"][1:] if r["phone"].startswith("0") else r["phone"]
                    st.link_button("💬 WhatsApp customer", f"https://wa.me/{wa}")
                with b:
                    if r.get("proof_path"):
                        link = _screenshot_url(r["proof_path"])
                        if link:
                            st.image(link, caption="Payment screenshot", use_container_width=True)
                        else:
                            st.warning("Screenshot could not be opened.")
                    else:
                        st.caption("No screenshot (walk-in entry).")

                pay = st.checkbox("Payment received in Meezan account", value=r["payment_verified"], key=f"p{r['id']}")
                fol = st.checkbox("Follows checked on TikTok / Instagram", value=r["follow_verified"], key=f"f{r['id']}")
                x, y = st.columns(2)
                if x.button("✅ Verify entry", key=f"v{r['id']}", disabled=not (pay and fol), use_container_width=True):
                    _update(r["id"], {"status": "verified", "payment_verified": True, "follow_verified": True,
                                      "reject_reason": None, "verified_by": user_name, "verified_at": _now().isoformat()})
                    st.success("Verified."); st.rerun()
                reason = y.text_input("Reason (if rejecting)", key=f"rr{r['id']}", placeholder="e.g. payment not received")
                if y.button("❌ Reject", key=f"x{r['id']}", use_container_width=True):
                    _update(r["id"], {"status": "rejected", "payment_verified": pay, "follow_verified": fol,
                                      "reject_reason": reason or "Not given", "verified_by": user_name, "verified_at": _now().isoformat()})
                    st.warning("Rejected."); st.rerun()

    # ---- Walk-in entry ---------------------------------------------------
    with tab_add:
        st.caption("For customers who pay at the showroom. The entry is verified straight away.")
        with st.form("walkin", clear_on_submit=True):
            name = st.text_input("Full name")
            phone = st.text_input("Phone (03XXXXXXXXX)")
            cnic = st.text_input("CNIC (12345-1234567-1)")
            addr = st.text_area("Address")
            handle = st.text_input("TikTok / Instagram username (optional)")
            ok = st.form_submit_button("Save entry")
        if ok:
            digits = "".join(ch for ch in cnic if ch.isdigit())
            ph = "".join(ch for ch in phone if ch.isdigit())
            if len(name.strip()) < 3 or len(addr.strip()) < 8 or len(digits) != 13 or not (len(ph) == 11 and ph.startswith("03")):
                st.error("Please fill name, a valid phone, all 13 CNIC digits and the address.")
            else:
                try:
                    t = _add_walk_in({"full_name": name.strip(), "phone": ph, "cnic": f"{digits[:5]}-{digits[5:12]}-{digits[12]}",
                                      "address": addr.strip(), "social_handle": handle.strip() or None, "followed": True,
                                      "source": "showroom", "status": "verified", "payment_verified": True,
                                      "follow_verified": True, "verified_by": user_name, "verified_at": _now().isoformat()})
                    st.success(f"Saved. Ticket number: {t}")
                except ValueError as e:
                    st.error(str(e))

    # ---- All entries + Excel --------------------------------------------
    with tab_list:
        if total:
            cols = ["ticket", "full_name", "phone", "cnic", "address", "social_handle", "source", "status",
                    "payment_verified", "follow_verified", "reject_reason", "verified_by", "created_at", "is_winner"]
            view = df[cols].copy()
            view["created_at"] = pd.to_datetime(view["created_at"]).dt.tz_convert(PKT).dt.strftime("%d-%m-%Y %I:%M %p")
            st.dataframe(view, use_container_width=True, hide_index=True)
            buf = io.BytesIO()
            with pd.ExcelWriter(buf, engine="openpyxl") as xw:
                view.to_excel(xw, index=False, sheet_name="Lucky Draw")
            st.download_button("⬇️ Download Excel", buf.getvalue(), f"CR1_Lucky_Draw_{_now():%Y-%m-%d}.xlsx")
        else:
            st.info("No entries yet.")

    # ---- Pick winner -----------------------------------------------------
    with tab_winner:
        winners = [r for r in rows if r["is_winner"]]
        if winners:
            w = winners[0]
            st.success(f"🏆 Winner: **{w['full_name']}** — {w['ticket']} — {w['phone']}")
            st.caption(f"Picked on {pd.to_datetime(w['won_at']).tz_convert(PKT):%d %b %Y %I:%M %p}")
        else:
            pool = [r for r in rows if r["status"] == "verified"]
            st.write(f"Only **verified** entries go into the draw: **{len(pool)}** entries.")
            if pending:
                st.warning(f"{pending} entries are still waiting to be checked. Check them first so nobody is left out.")
            if _now() < CLOSES_AT:
                st.info("You can pick the winner after entries close (15 Dec 2026, 11:59 PM).")
            else:
                sure = st.checkbox("I am ready. Pick the winner now (this can only be done once).")
                if st.button("🎲 Pick winner", disabled=not (sure and pool), type="primary"):
                    w = secrets.choice(pool)  # fair random pick
                    _update(w["id"], {"is_winner": True, "won_at": _now().isoformat()})
                    st.balloons(); st.rerun()
