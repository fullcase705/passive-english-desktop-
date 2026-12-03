"""Passive English desktop tutor for Windows. Python 3.10+ and Tkinter."""
from __future__ import annotations

import json
import os
import re
import sqlite3
import threading
import time
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta
import tkinter as tk
from tkinter import messagebox, ttk

try:
    import pyperclip
except ImportError:
    pyperclip = None

APP_NAME = "English, quietly"
DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "english_quietly.sqlite3")
POLL_MS = 1300
MAX_CLIPBOARD_CHARS = 1800


class Store:
    def __init__(self, path: str = DB_PATH):
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS words (
                id INTEGER PRIMARY KEY,
                term TEXT NOT NULL UNIQUE COLLATE NOCASE,
                meaning TEXT NOT NULL,
                example TEXT NOT NULL DEFAULT '',
                due TEXT NOT NULL,
                interval_days INTEGER NOT NULL DEFAULT 0,
                repetitions INTEGER NOT NULL DEFAULT 0,
                created TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        """)
        self.db.commit()

    def setting(self, key: str, default: str = "") -> str:
        row = self.db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return row[0] if row else default

    def set_setting(self, key: str, value: str) -> None:
        self.db.execute("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))
        self.db.commit()

    def save_word(self, term: str, meaning: str, example: str) -> None:
        today = date.today().isoformat()
        self.db.execute("""INSERT INTO words(term,meaning,example,due,created) VALUES(?,?,?,?,?)
            ON CONFLICT(term) DO UPDATE SET meaning=excluded.meaning, example=excluded.example""",
            (term.strip(), meaning.strip(), example.strip(), today, today))
        self.db.commit()

    def due_words(self):
        return self.db.execute("SELECT * FROM words WHERE due<=? ORDER BY due,term", (date.today().isoformat(),)).fetchall()

    def all_words(self):
        return self.db.execute("SELECT * FROM words ORDER BY term COLLATE NOCASE").fetchall()

    def grade(self, word_id: int, remembered: bool) -> None:
        row = self.db.execute("SELECT interval_days,repetitions FROM words WHERE id=?", (word_id,)).fetchone()
        if not row:
            return
        if remembered:
            reps = row["repetitions"] + 1
            interval = 1 if reps == 1 else 3 if reps == 2 else max(4, round(row["interval_days"] * 2.2))
        else:
            reps, interval = 0, 0
        due = (date.today() + timedelta(days=interval)).isoformat()
        self.db.execute("UPDATE words SET repetitions=?,interval_days=?,due=? WHERE id=?", (reps, interval, due, word_id))
        self.db.commit()

    def close(self):
        self.db.close()


def parse_json_response(text: str):
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.I)
    start, end = text.find("{"), text.rfind("}")
    if start >= 0 and end > start:
        text = text[start:end + 1]
    data = json.loads(text)
    items = data.get("items", []) if isinstance(data, dict) else data
    return [x for x in items if isinstance(x, dict) and x.get("term")][:5]


class TutorApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.store = Store()
        self.root.title(APP_NAME)
        self.root.geometry("820x680")
        self.root.minsize(680, 560)
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.last_clipboard = ""
        self.capturing = False
        self.busy = False
        self.current_review = None
        self.results = []
        self._build_ui()
        self.root.after(POLL_MS, self._poll_clipboard)
        self.refresh_review()

    def _build_ui(self):
        style = ttk.Style()
        try:
            style.theme_use("vista")
        except tk.TclError:
            pass
        outer = ttk.Frame(self.root, padding=18)
        outer.pack(fill="both", expand=True)
        ttk.Label(outer, text="Learn English as you go", font=("Segoe UI", 20, "bold")).pack(anchor="w")
        ttk.Label(outer, text="Copy a sentence while you work. Nothing is sent anywhere unless you choose Analyze.", wraplength=760).pack(anchor="w", pady=(4, 14))

        capture = ttk.LabelFrame(outer, text="Clipboard learning", padding=12)
        capture.pack(fill="x", pady=(0, 12))
        self.capture_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(capture, text="Watch clipboard (local only; starts off)", variable=self.capture_var, command=self.toggle_capture).pack(anchor="w")
        self.clip_status = ttk.Label(capture, text="Clipboard watching is off.")
        self.clip_status.pack(anchor="w", pady=(5, 6))
        self.clip_text = tk.Text(capture, height=3, wrap="word", font=("Segoe UI", 10))
        self.clip_text.pack(fill="x")
        self.clip_text.insert("1.0", "Enable watching, then copy an English sentence from any app.")
        self.clip_text.configure(state="disabled")
        actions = ttk.Frame(capture)
        actions.pack(fill="x", pady=(8, 0))
        ttk.Button(actions, text="Analyze copied text", command=self.analyze).pack(side="left")
        ttk.Button(actions, text="Paste manually", command=self.paste_manual).pack(side="left", padx=8)
        ttk.Label(actions, text="Clipboard content remains on this PC until you analyze it.").pack(side="right")

        settings = ttk.LabelFrame(outer, text="AI service (optional)", padding=12)
        settings.pack(fill="x", pady=(0, 12))
        ttk.Label(settings, text="Chat completions URL").grid(row=0, column=0, sticky="w")
        self.url_var = tk.StringVar(value=self.store.setting("api_url"))
        ttk.Entry(settings, textvariable=self.url_var).grid(row=0, column=1, sticky="ew", padx=8, pady=3)
        ttk.Label(settings, text="Model").grid(row=1, column=0, sticky="w")
        self.model_var = tk.StringVar(value=self.store.setting("model"))
        ttk.Entry(settings, textvariable=self.model_var).grid(row=1, column=1, sticky="ew", padx=8, pady=3)
        ttk.Label(settings, text="API key (kept in memory only)").grid(row=2, column=0, sticky="w")
        self.key_var = tk.StringVar(value=os.environ.get("OPENAI_API_KEY", ""))
        ttk.Entry(settings, textvariable=self.key_var, show="•").grid(row=2, column=1, sticky="ew", padx=8, pady=3)
        settings.columnconfigure(1, weight=1)
        ttk.Button(settings, text="Save URL/model", command=self.save_settings).grid(row=3, column=1, sticky="e", padx=8, pady=(4, 0))
        ttk.Label(settings, text="Use a provider's OpenAI-compatible endpoint. Check its current docs; no provider URL is assumed.", wraplength=740).grid(row=4, column=0, columnspan=2, sticky="w", pady=(5, 0))

        lower = ttk.Panedwindow(outer, orient="horizontal")
        lower.pack(fill="both", expand=True)
        learn = ttk.LabelFrame(lower, text="Vocabulary from this text", padding=10)
        review = ttk.LabelFrame(lower, text="Review due today", padding=10)
        lower.add(learn, weight=3)
        lower.add(review, weight=2)
        self.result_list = tk.Listbox(learn, height=8, font=("Segoe UI", 10), activestyle="dotbox")
        self.result_list.pack(fill="both", expand=True)
        self.result_list.bind("<<ListboxSelect>>", self.show_result)
        self.detail = tk.Text(learn, height=5, wrap="word", font=("Segoe UI", 10), state="disabled")
        self.detail.pack(fill="x", pady=(8, 0))
        self.save_button = ttk.Button(learn, text="Save selected word", command=self.save_selected, state="disabled")
        self.save_button.pack(anchor="e", pady=(6, 0))
        self.review_label = ttk.Label(review, text="No words due. Add vocabulary to build your review list.", wraplength=250, justify="left")
        self.review_label.pack(fill="x", pady=(4, 10))
        self.review_word = ttk.Label(review, text="", font=("Segoe UI", 16, "bold"), wraplength=250)
        self.review_word.pack(anchor="w", pady=5)
        self.review_meaning = ttk.Label(review, text="", wraplength=250, justify="left")
        self.review_meaning.pack(anchor="w", pady=4)
        self.review_example = ttk.Label(review, text="", wraplength=250, justify="left")
        self.review_example.pack(anchor="w", pady=4)
        self.review_buttons = ttk.Frame(review)
        self.review_buttons.pack(anchor="w", pady=8)
        self.again_button = ttk.Button(self.review_buttons, text="Again", command=lambda: self.grade(False))
        self.again_button.pack(side="left", padx=(0, 6))
        self.remember_button = ttk.Button(self.review_buttons, text="Remembered", command=lambda: self.grade(True))
        self.remember_button.pack(side="left")
        ttk.Button(review, text="Refresh reviews", command=self.refresh_review).pack(anchor="w", pady=(5, 0))
        self.status = ttk.Label(outer, text="Ready · vocabulary is stored locally in SQLite.", foreground="#555")
        self.status.pack(anchor="w", pady=(10, 0))

    def toggle_capture(self):
        self.capturing = self.capture_var.get()
        if self.capturing and pyperclip is None:
            self.capturing = False
            self.capture_var.set(False)
            messagebox.showerror("Missing dependency", "Install dependencies with: python -m pip install -r requirements.txt")
            return
        self.clip_status.configure(text="Watching clipboard locally. Copy a sentence to load it." if self.capturing else "Clipboard watching is off.")
        if self.capturing and pyperclip:
            try:
                self.last_clipboard = pyperclip.paste()
            except Exception:
                self.last_clipboard = ""

    def _poll_clipboard(self):
        if self.capturing and pyperclip:
            try:
                value = pyperclip.paste()
                if value != self.last_clipboard:
                    self.last_clipboard = value
                    if value and len(value.strip()) >= 12 and len(value) <= MAX_CLIPBOARD_CHARS and re.search(r"[A-Za-z]{3,}", value):
                        self.set_clip_text(value.strip())
                        self.clip_status.configure(text="New copied text loaded locally. Click Analyze to send it to your configured AI service.")
            except Exception:
                pass
        self.root.after(POLL_MS, self._poll_clipboard)

    def set_clip_text(self, text: str):
        self.clip_text.configure(state="normal")
        self.clip_text.delete("1.0", "end")
        self.clip_text.insert("1.0", text[:MAX_CLIPBOARD_CHARS])
        self.clip_text.configure(state="disabled")

    def paste_manual(self):
        if pyperclip is None:
            messagebox.showinfo("Clipboard", "Install dependencies first, or paste text into the text box after enabling a clipboard package.")
            return
        try:
            text = pyperclip.paste().strip()
            if not text:
                messagebox.showinfo("Clipboard", "The clipboard is empty.")
                return
            self.set_clip_text(text[:MAX_CLIPBOARD_CHARS])
        except Exception as exc:
            messagebox.showerror("Clipboard", str(exc))

    def save_settings(self):
        self.store.set_setting("api_url", self.url_var.get().strip())
        self.store.set_setting("model", self.model_var.get().strip())
        self.status.configure(text="AI URL and model saved locally; API key will not be saved.")

    def analyze(self):
        text = self.clip_text.get("1.0", "end").strip()
        if not text or text.startswith("Enable watching,"):
            messagebox.showinfo("Nothing to analyze", "Copy or paste an English sentence first.")
            return
        url, model, key = self.url_var.get().strip(), self.model_var.get().strip(), self.key_var.get().strip()
        if not url or not model:
            messagebox.showinfo("Configure AI", "Enter your provider's OpenAI-compatible chat completions URL and model. This app does not guess the provider endpoint.")
            return
        if not url.startswith("https://"):
            messagebox.showwarning("Secure endpoint required", "For privacy, configure an HTTPS endpoint.")
            return
        if self.busy:
            return
        self.busy = True
        self.status.configure(text="Analyzing selected text…")
        threading.Thread(target=self._request_analysis, args=(url, model, key, text), daemon=True).start()

    def _request_analysis(self, url: str, model: str, key: str, text: str):
        prompt = "For a Spanish-speaking English learner, find up to 5 useful words or short expressions in the provided English text. Return ONLY valid JSON: {\"items\":[{\"term\":\"...\",\"meaning\":\"brief Spanish meaning\",\"example\":\"short natural English example\"}]}. Do not include very basic words. Text: " + text
        payload = json.dumps({"model": model, "messages": [{"role": "user", "content": prompt}], "temperature": 0.2}).encode("utf-8")
        request = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json", **({"Authorization": "Bearer " + key} if key else {})}, method="POST")
        try:
            with urllib.request.urlopen(request, timeout=35) as response:
                data = json.loads(response.read().decode("utf-8"))
            content = data["choices"][0]["message"]["content"]
            items = parse_json_response(content)
            self.root.after(0, self._analysis_done, items, None)
        except (urllib.error.URLError, TimeoutError, KeyError, ValueError, IndexError, json.JSONDecodeError) as exc:
            self.root.after(0, self._analysis_done, [], str(exc))
        except Exception as exc:
            self.root.after(0, self._analysis_done, [], str(exc))

    def _analysis_done(self, items, error):
        self.busy = False
        self.results = items
        self.result_list.delete(0, "end")
        self.save_button.configure(state="disabled")
        self._set_detail("")
        if error:
            self.status.configure(text="Analysis failed.")
            messagebox.showerror("AI request failed", f"{error}\n\nCheck the endpoint, model, API key, and provider limits.")
            return
        for item in items:
            self.result_list.insert("end", f"{item.get('term', '')} — {item.get('meaning', '')}")
        self.status.configure(text=f"Found {len(items)} useful expression(s). Select one to inspect and save it.")
        if not items:
            self.status.configure(text="No vocabulary returned. Try a longer English sentence or check the provider's response format.")

    def _set_detail(self, text: str):
        self.detail.configure(state="normal")
        self.detail.delete("1.0", "end")
        self.detail.insert("1.0", text)
        self.detail.configure(state="disabled")

    def show_result(self, _event=None):
        selection = self.result_list.curselection()
        if not selection:
            return
        item = self.results[selection[0]]
        self._set_detail(f"{item.get('term', '')}\nMeaning: {item.get('meaning', '')}\nExample: {item.get('example', '')}")
        self.save_button.configure(state="normal")

    def save_selected(self):
        selection = self.result_list.curselection()
        if not selection:
            return
        item = self.results[selection[0]]
        self.store.save_word(item.get("term", ""), item.get("meaning", ""), item.get("example", ""))
        self.status.configure(text=f"Saved '{item.get('term')}' locally for spaced review.")
        self.refresh_review()

    def refresh_review(self):
        due = self.store.due_words()
        self.current_review = due[0] if due else None
        if not self.current_review:
            self.review_label.configure(text=f"No words due. {len(self.store.all_words())} word(s) saved in your local library.")
            self.review_word.configure(text="")
            self.review_meaning.configure(text="")
            self.review_example.configure(text="")
            self.again_button.configure(state="disabled")
            self.remember_button.configure(state="disabled")
            return
        row = self.current_review
        self.review_label.configure(text=f"{len(due)} word(s) due · try recalling the meaning before revealing it:")
        self.review_word.configure(text=row["term"])
        self.review_meaning.configure(text="Meaning: " + row["meaning"])
        self.review_example.configure(text="Example: " + row["example"] if row["example"] else "")
        self.again_button.configure(state="normal")
        self.remember_button.configure(state="normal")

    def grade(self, remembered: bool):
        if self.current_review:
            self.store.grade(self.current_review["id"], remembered)
            self.refresh_review()

    def close(self):
        self.store.close()
        self.root.destroy()


def main():
    root = tk.Tk()
    TutorApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
