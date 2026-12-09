# Meeting Notes to Action Items (PY-091)

Streamlit + Gemini app that turns messy meeting notes into a summary, decisions and an action-item table.

## Features
1. Paste text or upload a file (.txt / .md / .vtt / .srt)
2. Gemini extracts summary, decisions and action items (owner + due date) as JSON
3. Editable table (add / delete / change rows)
4. Download as CSV and Markdown note
5. Save past meetings (SQLite) and search them
6. Level-up: download `.ics` calendar reminders for due dates

## Run
```bash
pip install -r requirements.txt
# get a free key at https://aistudio.google.com/apikey
export GEMINI_API_KEY="your-key"      # Windows PowerShell: $env:GEMINI_API_KEY="your-key"
streamlit run app.py
```
You can also paste the key in the sidebar instead of using the env variable.
