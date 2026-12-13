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
    command = [str(python), "-u", "cian_import.py", "--auto", str(pages)]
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


def main():
    window = tk.Tk()
    window.title("CityPriceMap  /  Импорт")
    window.geometry("650x530")
    window.minsize(550, 480)
    frame = ttk.Frame(window, padding=22)
    frame.pack(fill="both", expand=True)
    ttk.Label(frame, text="Автосбор из Циана", font=("Segoe UI", 19, "bold")).pack(anchor="w")
    ttk.Label(frame, text="Москва  ·  Продажа квартир  ·  Сохранение после каждой страницы").pack(anchor="w")
    bar = ttk.Frame(frame)
    bar.pack(fill="x", pady=15)
    ttk.Label(bar, text="Лимит страниц").pack(side="left")
    pages = ttk.Combobox(bar, values=list(range(1, 11)), width=4, state="readonly")
    pages.current(1)
    pages.pack(side="left", padx=8)
    ttk.Label(frame, text="Ссылка на выдачу с фильтрами (пусто — вся Москва)").pack(anchor="w")
    url = ttk.Entry(frame)
    url.pack(fill="x", pady=(5, 12))
    status = tk.StringVar(value="Готов к запуску")
    ttk.Label(frame, textvariable=status, font=("Segoe UI", 11, "bold")).pack(anchor="w")
    log = tk.Text(frame, height=10, wrap="word", bg="#11243b", fg="#eef6ff",
                  font=("Consolas", 10), state="disabled", padx=12, pady=10)
    log.pack(fill="both", expand=True, pady=9)
    ttk.Label(frame, text="Для остановки закройте окно сбора Edge. Уже записанные страницы сохранятся.",
              wraplength=500).pack(anchor="w")
    ttk.Button(frame, text="Последний сбор на карте  ↗", command=lambda: webbrowser.open(MAP)).pack(
        anchor="w", pady=(12, 0))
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
