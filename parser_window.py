"""Desktop launcher for the same bounded import as cian_import.py --auto."""
from pathlib import Path
import os
from queue import Empty, Queue
import subprocess
import sys
from threading import Thread
import tkinter as tk
from tkinter import messagebox, ttk
import webbrowser

ROOT = Path(__file__).resolve().parent
MAP = "http://127.0.0.1:5000/map?feed=latest"


def run_import(pages, url, messages):
    python = Path(sys.executable)
    if python.name.lower() == "pythonw.exe":
        python = python.with_name("python.exe")
    options = {"Все страницы": ["--all-pages"], "По кругу": ["--continuous"]}
    command = [str(python), "-u", "cian_import.py", *options.get(pages, ["--auto", str(pages)])]
    if url:
        command += ["--start-url", url]
    try:
        with subprocess.Popen(command, cwd=ROOT, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, encoding="utf-8", errors="replace",
                              env=dict(os.environ, PYTHONIOENCODING="utf-8"),
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as proc:
            for line in proc.stdout:
                messages.put(line)
            messages.put(proc.wait())
    except OSError as exc:
        messages.put(str(exc))
        messages.put(1)


def windows_shortcut(event):
    # Windows virtual keys stay the same when V and A produce Cyrillic letters.
    action = {0x56: "<<Paste>>", 0x41: "<<SelectAll>>"}.get(event.keycode)
    if action:
        event.widget.event_generate(action)
        return "break"


def create_url_field(parent):
    row = ttk.Frame(parent)
    row.pack(fill="x", pady=(5, 12))
    entry = ttk.Entry(row, exportselection=False)
    entry.pack(side="left", fill="x", expand=True)

    def paste(_event=None):
        try:
            value = entry.clipboard_get().strip()
        except tk.TclError:
            value = ""
        if not value:
            messagebox.showinfo("Вставка ссылки", "Сначала скопируйте ссылку в браузере.",
                                parent=entry.winfo_toplevel())
            return "break"
        entry.delete(0, "end")
        entry.insert(0, value)
        entry.icursor("end")
        entry.xview_moveto(0)
        entry.focus_set()
        return "break"

    def select_all():
        entry.focus_set()
        entry.selection_range(0, "end")
        entry.icursor("end")
        return "break"

    if entry.tk.call("tk", "windowingsystem") == "win32":
        entry.bind("<Control-KeyPress>", windows_shortcut)
    entry.bind("<<SelectAll>>", lambda event: select_all())
    entry.bind("<<Paste>>", paste)
    entry.bind("<Shift-Insert>", paste)
    menu = tk.Menu(entry, tearoff=False)
    menu.add_command(label="Вставить ссылку", command=paste)
    menu.add_command(label="Выделить всё", command=select_all)
    menu.add_command(label="Копировать", command=lambda: entry.event_generate("<<Copy>>"))
    menu.add_command(label="Очистить", command=lambda: entry.delete(0, "end"))
    entry.bind("<Button-3>", lambda event: menu.tk_popup(event.x_root, event.y_root))
    ttk.Button(row, text="Вставить", command=paste).pack(side="left", padx=(8, 0))
    return entry


def main():
    window = tk.Tk()
    window.title("CityPriceMap  /  Импорт")
    window.geometry("680x570")
    window.minsize(550, 480)
    frame = ttk.Frame(window, padding=22)
    frame.pack(fill="both", expand=True)
    ttk.Label(frame, text="Автосбор из Циана", font=("Segoe UI", 19, "bold")).pack(anchor="w")
    ttk.Label(frame, text="Квартиры  ·  Продажа и аренда  ·  Сохранение после каждой страницы").pack(anchor="w")
    bar = ttk.Frame(frame)
    bar.pack(fill="x", pady=15)
    ttk.Label(bar, text="Режим / лимит").pack(side="left")
    pages = ttk.Combobox(bar, values=[*range(1, 11), "Все страницы", "По кругу"], width=15, state="readonly")
    pages.current(1)
    pages.pack(side="left", padx=8)
    ttk.Label(frame, text="По кругу — все страницы, затем пауза 30 минут и новый обход.").pack(anchor="w")
    ttk.Label(frame, text="Ссылка на выдачу с фильтрами (пусто — вся Москва)").pack(anchor="w")
    url = create_url_field(frame)
    status = tk.StringVar(value="Готов к запуску")
    ttk.Label(frame, textvariable=status, font=("Segoe UI", 11, "bold")).pack(anchor="w")
    log = tk.Text(frame, height=10, wrap="word", bg="#11243b", fg="#eef6ff",
                  font=("Consolas", 10), state="disabled", padx=12, pady=10)
    log.pack(fill="both", expand=True, pady=9)
    ttk.Label(frame, text="Для остановки закройте окно сбора Edge. Уже записанные страницы сохранятся.",
              wraplength=500).pack(anchor="w")
    links = ttk.Frame(frame)
    links.pack(anchor="w", pady=(12, 0))
    ttk.Button(links, text="Продажи Москвы на карте ↗", command=lambda: webbrowser.open(MAP)).pack(side="left")
    ttk.Button(links, text="Аренда и регионы ↗",
               command=lambda: webbrowser.open("http://127.0.0.1:5000/catalog")).pack(side="left", padx=8)
    messages = Queue()

    def poll():
        try:
            while True:
                result = messages.get_nowait()
                if isinstance(result, int):
                    status.set("Сбор завершён" if result == 0 else "Сбор прерван · подробности в журнале")
                    start.state(["!disabled"])
                    return
                log.configure(state="normal")
                log.insert("end", result)
                if int(log.index("end-1c").split(".")[0]) > 2000:
                    log.delete("1.0", "501.0")
                log.see("end")
                log.configure(state="disabled")
        except Empty:
            window.after(150, poll)

    def launch():
        start.state(["disabled"])
        status.set("Идёт сбор · следите за журналом")
        log.configure(state="normal")
        log.delete("1.0", "end")
        log.configure(state="disabled")
        Thread(target=run_import, args=(pages.get(), url.get().strip(), messages), daemon=True).start()
        poll()

    start = ttk.Button(bar, text="Начать сбор", command=launch)
    start.pack(side="right")

    def close():
        if start.instate(["disabled"]):
            messagebox.showinfo("Идёт сбор", "Сначала закройте окно сбора Edge или дождитесь окончания.")
        else:
            window.destroy()

    window.protocol("WM_DELETE_WINDOW", close)
    window.mainloop()


if __name__ == "__main__":
    main()
