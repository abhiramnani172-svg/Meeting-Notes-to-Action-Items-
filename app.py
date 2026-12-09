"""Meeting Notes to Action Items - Streamlit + Gemini."""
import csv
import io
import json
import os
import re
import sqlite3
import uuid
from datetime import date, datetime, timedelta

import pandas as pd
import streamlit as st
from google import genai

DB_PATH = "meetings.db"
DEFAULT_MODEL = "gemini-2.5-flash"

st.set_page_config(page_title="Meeting Notes → Action Items", page_icon="📝", layout="wide")


# ---------------------------------------------------------------- database
def db():
    conn = sqlite3.connect(DB_PATH)
    conn.execute(
        """CREATE TABLE IF NOT EXISTS meetings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT, created_at TEXT, transcript TEXT,
            summary TEXT, decisions TEXT, actions TEXT)"""
    )
    return conn


def save_meeting(m):
    with db() as conn:
        conn.execute(
            "INSERT INTO meetings (title, created_at, transcript, summary, decisions, actions) "
            "VALUES (?,?,?,?,?,?)",
            (m["title"], datetime.now().strftime("%Y-%m-%d %H:%M"), m["transcript"],
             m["summary"], json.dumps(m["decisions"]), json.dumps(m["actions"])),
        )


def search_meetings(q=""):
    with db() as conn:
        if q.strip():
            like = f"%{q.strip()}%"
            rows = conn.execute(
                "SELECT id,title,created_at,transcript,summary,decisions,actions FROM meetings "
                "WHERE title LIKE ? OR transcript LIKE ? OR summary LIKE ? OR decisions LIKE ? "
                "OR actions LIKE ? ORDER BY id DESC", (like,) * 5).fetchall()
        else:
            rows = conn.execute(
                "SELECT id,title,created_at,transcript,summary,decisions,actions "
                "FROM meetings ORDER BY id DESC").fetchall()
    return [
        dict(id=r[0], title=r[1], created_at=r[2], transcript=r[3], summary=r[4],
             decisions=json.loads(r[5]), actions=json.loads(r[6]))
        for r in rows
    ]


def delete_meeting(mid):
    with db() as conn:
        conn.execute("DELETE FROM meetings WHERE id=?", (mid,))


# ------------------------------------------------------------------ Gemini
PROMPT = """You are an expert meeting assistant. Today's date is {today}.
Read the meeting notes/transcript below and return ONLY valid JSON with this exact shape:
{{
  "title": "short meeting title",
  "summary": "3-6 sentence summary",
  "decisions": ["decision 1", "decision 2"],
  "action_items": [
    {{"task": "what must be done", "owner": "person name or Unassigned", "due_date": "YYYY-MM-DD or empty string"}}
  ]
}}
Rules: resolve relative dates ("next Friday") using today's date; if no due date is stated use "";
if no owner is stated use "Unassigned"; do not invent items that are not in the notes.

MEETING NOTES:
\"\"\"
{text}
\"\"\"
"""


def extract_json(text):
    text = text.strip()
    text = re.sub(r"^```(?:json)?|```$", "", text, flags=re.MULTILINE).strip()
    return json.loads(text)


def analyze(text, api_key, model):
    client = genai.Client(api_key=api_key)
    resp = client.models.generate_content(
        model=model,
        contents=PROMPT.format(today=date.today().isoformat(), text=text),
        config={"response_mime_type": "application/json"},
    )
    data = extract_json(resp.text)
    return {
        "title": data.get("title", "Untitled meeting"),
        "summary": data.get("summary", ""),
        "decisions": [str(d) for d in data.get("decisions", [])],
        "actions": [
            {"task": a.get("task", ""), "owner": a.get("owner", "Unassigned"),
             "due_date": a.get("due_date", "") or ""}
            for a in data.get("action_items", [])
        ],
        "transcript": text,
    }


# ----------------------------------------------------------------- exports
def actions_to_df(actions):
    df = pd.DataFrame(actions or [], columns=["task", "owner", "due_date"])
    df["due_date"] = pd.to_datetime(df["due_date"], errors="coerce")
    return df.rename(columns={"task": "Task", "owner": "Owner", "due_date": "Due Date"})


def df_to_actions(df):
    out = []
    for _, r in df.iterrows():
        task = str(r.get("Task") or "").strip()
        if not task or task.lower() == "nan":
            continue
        owner = str(r.get("Owner") or "").strip()
        due = r.get("Due Date")
        due = pd.to_datetime(due).date().isoformat() if pd.notna(due) else ""
        out.append({"task": task, "owner": owner if owner and owner != "nan" else "Unassigned",
                    "due_date": due})
    return out


def to_csv(actions):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Task", "Owner", "Due Date"])
    for a in actions:
        w.writerow([a["task"], a["owner"], a["due_date"]])
    return buf.getvalue()


def to_markdown(m):
    lines = [f"# {m['title']}", "", "## Summary", m["summary"], "", "## Decisions"]
    lines += [f"- {d}" for d in m["decisions"]] or ["- None recorded"]
    lines += ["", "## Action Items", "", "| Task | Owner | Due Date |", "|---|---|---|"]
    for a in m["actions"]:
        lines.append(f"| {a['task']} | {a['owner']} | {a['due_date'] or '-'} |")
    lines += ["", "## Checklist"]
    for a in m["actions"]:
        due = f", due {a['due_date']}" if a["due_date"] else ""
        lines.append(f"- [ ] {a['task']} (@{a['owner']}{due})")
    return "\n".join(lines) + "\n"


def ics_escape(s):
    return str(s).replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def to_ics(m):
    stamp = datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Meeting Notes to Action Items//EN",
             "CALSCALE:GREGORIAN"]
    for a in m["actions"]:
        if not a["due_date"]:
            continue
        try:
            d = date.fromisoformat(a["due_date"])
        except ValueError:
            continue
        lines += [
            "BEGIN:VEVENT",
            f"UID:{uuid.uuid4()}@meeting-notes",
            f"DTSTAMP:{stamp}",
            f"DTSTART;VALUE=DATE:{d:%Y%m%d}",
            f"DTEND;VALUE=DATE:{d + timedelta(days=1):%Y%m%d}",
            f"SUMMARY:{ics_escape('Due: ' + a['task'])}",
            f"DESCRIPTION:{ics_escape('Owner: ' + a['owner'] + ' | Meeting: ' + m['title'])}",
            "BEGIN:VALARM", "ACTION:DISPLAY", f"DESCRIPTION:{ics_escape(a['task'])}",
            "TRIGGER:-P1D", "END:VALARM",
            "END:VEVENT",
        ]
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"


def slug(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-") or "meeting"


# ---------------------------------------------------------------------- UI
st.title("📝 Meeting Notes → Action Items")
st.caption("Turn a messy transcript into a clean summary, decisions and a task list.")

with st.sidebar:
    st.header("Settings")
    api_key = st.text_input("Gemini API key", type="password",
                            value=os.getenv("GEMINI_API_KEY", ""),
                            help="Free key: https://aistudio.google.com/apikey")
    model = st.text_input("Model", value=DEFAULT_MODEL)
    st.markdown("[Get a free key](https://aistudio.google.com/apikey)")

if "result" not in st.session_state:
    st.session_state.result = None
    st.session_state.ver = 0

tab_new, tab_past = st.tabs(["➕ New meeting", "🗂️ Past meetings"])

# ---- New meeting
with tab_new:
    c1, c2 = st.columns(2)
    with c1:
        pasted = st.text_area("Paste meeting notes / transcript", height=220,
                              placeholder="e.g. Ravi will send the budget by Friday. We decided to launch on 15th...")
    with c2:
        up = st.file_uploader("...or upload a file", type=["txt", "md", "vtt", "srt"])
        if up:
            st.success(f"Loaded {up.name}")

    if st.button("✨ Extract with Gemini", type="primary"):
        text = up.read().decode("utf-8", errors="ignore") if up else pasted
        if not text.strip():
            st.warning("Please paste some notes or upload a file.")
        elif not api_key:
            st.warning("Add your Gemini API key in the sidebar.")
        else:
            with st.spinner("Gemini is reading your notes..."):
                try:
                    st.session_state.result = analyze(text, api_key, model)
                    st.session_state.ver += 1
                except Exception as e:
                    st.error(f"Could not process the notes: {e}")

    m = st.session_state.result
    if m:
        v = st.session_state.ver
        st.divider()
        m["title"] = st.text_input("Title", m["title"], key=f"t{v}")
        m["summary"] = st.text_area("Summary", m["summary"], height=140, key=f"s{v}")
        dec_text = st.text_area("Decisions (one per line)", "\n".join(m["decisions"]),
                                height=120, key=f"d{v}")
        m["decisions"] = [x.strip() for x in dec_text.splitlines() if x.strip()]

        st.subheader("Action items (editable)")
        edited = st.data_editor(
            actions_to_df(m["actions"]), num_rows="dynamic", use_container_width=True,
            key=f"e{v}",
            column_config={
                "Task": st.column_config.TextColumn(required=True, width="large"),
                "Owner": st.column_config.TextColumn(),
                "Due Date": st.column_config.DateColumn(format="YYYY-MM-DD"),
            },
        )
        m["actions"] = df_to_actions(edited)

        b1, b2, b3, b4 = st.columns(4)
        b1.download_button("⬇️ CSV", to_csv(m["actions"]), f"{slug(m['title'])}.csv", "text/csv")
        b2.download_button("⬇️ Markdown", to_markdown(m), f"{slug(m['title'])}.md", "text/markdown")
        ics = to_ics(m)
        b3.download_button("📅 .ics reminders", ics, f"{slug(m['title'])}.ics", "text/calendar",
                           disabled="BEGIN:VEVENT" not in ics)
        if b4.button("💾 Save meeting"):
            save_meeting(m)
            st.success("Saved! Find it under 'Past meetings'.")

# ---- Past meetings
with tab_past:
    q = st.text_input("🔍 Search past meetings (title, notes, tasks, owners...)")
    meetings = search_meetings(q)
    st.caption(f"{len(meetings)} meeting(s)")
    for pm in meetings:
        with st.expander(f"{pm['title']}  ·  {pm['created_at']}"):
            st.markdown(f"**Summary:** {pm['summary']}")
            if pm["decisions"]:
                st.markdown("**Decisions:**\n" + "\n".join(f"- {d}" for d in pm["decisions"]))
            st.dataframe(actions_to_df(pm["actions"]).assign(
                **{"Due Date": lambda d: d["Due Date"].dt.strftime("%Y-%m-%d").fillna("")}),
                use_container_width=True, hide_index=True)
            c1, c2, c3, c4 = st.columns(4)
            c1.download_button("CSV", to_csv(pm["actions"]), f"{slug(pm['title'])}.csv",
                               "text/csv", key=f"c{pm['id']}")
            c2.download_button("Markdown", to_markdown(pm), f"{slug(pm['title'])}.md",
                               "text/markdown", key=f"m{pm['id']}")
            ics = to_ics(pm)
            c3.download_button(".ics", ics, f"{slug(pm['title'])}.ics", "text/calendar",
                               key=f"i{pm['id']}", disabled="BEGIN:VEVENT" not in ics)
            if c4.button("🗑️ Delete", key=f"x{pm['id']}"):
                delete_meeting(pm["id"])
                st.rerun()
