#!/usr/bin/env python3
"""
ai_scanner_ui.py - หน้า UI ตรวจร่องรอยการใช้ AI จากไฟล์ .xlsx และ .zip
ต้องวางไฟล์นี้ไว้โฟลเดอร์เดียวกับ ai_usage_scanner.py (ใช้เฉพาะ standard library)

วิธีใช้:
    python ai_scanner_ui.py                 # เปิดหน้าต่าง UI
    python ai_scanner_ui.py --cli a.xlsx b.zip -o report.txt   # โหมดบรรทัดคำสั่ง (ไม่ใช้ UI)
"""

import argparse
import datetime as dt
import os
import shutil
import sys
import tempfile
import threading
import zipfile

import ai_usage_scanner as scanner

ALLOWED_EXT = {".xlsx", ".xlsm", ".zip"}
MAX_ZIP_FILES = 20000
MAX_ZIP_TOTAL = 1024 * 1024 * 1024      # 1 GB หลังแตกไฟล์
MAX_FILE_BYTES = 50 * 1024 * 1024


# ------------------------------------------------------------ แกนหลัก (ไม่ผูกกับ UI)
def safe_extract(zip_path, dest):
    """แตก zip อย่างปลอดภัย: กัน path ทะลุโฟลเดอร์ (zip-slip), จำกัดจำนวน/ขนาดไฟล์"""
    dest_real = os.path.realpath(dest)
    skipped = 0
    with zipfile.ZipFile(zip_path) as z:
        infos = z.infolist()
        if len(infos) > MAX_ZIP_FILES:
            raise ValueError(f"zip มีไฟล์มากเกินไป ({len(infos)} > {MAX_ZIP_FILES})")
        if sum(i.file_size for i in infos) > MAX_ZIP_TOTAL:
            raise ValueError("zip ใหญ่เกินกำหนดเมื่อแตกไฟล์ (เกิน 1 GB)")
        for info in infos:
            target = os.path.realpath(os.path.join(dest_real, info.filename))
            if target != dest_real and not target.startswith(dest_real + os.sep):
                skipped += 1
                continue
            if info.is_dir():
                os.makedirs(target, exist_ok=True)
                continue
            if info.flag_bits & 0x1:      # ไฟล์ถูกเข้ารหัส
                skipped += 1
                continue
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with z.open(info) as src, open(target, "wb") as out:
                shutil.copyfileobj(src, out)
    return skipped


def analyze(paths, progress=None):
    """ตรวจไฟล์ที่เลือก คืน (ข้อความรายงาน, จำนวนข้อบ่งชี้)"""
    all_findings, total_scanned, notes = [], 0, []
    name_of = {}  # path จริง -> ชื่อที่แสดงในรายงาน

    for src in paths:
        base = os.path.basename(src)
        ext = os.path.splitext(src)[1].lower()
        if ext not in ALLOWED_EXT:
            notes.append(f"ข้าม {base}: รองรับเฉพาะ .xlsx / .xlsm / .zip")
            continue
        if progress:
            progress(f"กำลังตรวจ {base} ...")
        try:
            if ext == ".zip":
                tmp = tempfile.mkdtemp(prefix="ai_scan_")
                try:
                    skipped = safe_extract(src, tmp)
                    if skipped:
                        notes.append(f"{base}: ข้าม {skipped} รายการ (path อันตราย/ไฟล์เข้ารหัส)")
                    n, fs = scanner.scan_dir(tmp, MAX_FILE_BYTES)
                    for f in fs:
                        name_of[f.path] = f"{base} > {os.path.relpath(f.path, tmp)}"
                finally:
                    shutil.rmtree(tmp, ignore_errors=True)
            else:
                fs = []
                n = 1
                scanner.scan_file(src, MAX_FILE_BYTES, fs)
                for f in fs:
                    name_of[f.path] = base
            total_scanned += n
            all_findings.extend(fs)
        except zipfile.BadZipFile:
            notes.append(f"{base}: ไฟล์เสียหรือไม่ใช่ไฟล์ {ext} ที่ถูกต้อง")
        except (ValueError, OSError, RuntimeError) as e:
            notes.append(f"{base}: ตรวจไม่สำเร็จ ({e})")

    source = ", ".join(os.path.basename(p) for p in paths) or "-"
    text = scanner.build_report_text(source, total_scanned, all_findings,
                                     rel=lambda p: name_of.get(p, p))
    stamp = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    text += f"\nสร้างรายงานเมื่อ: {stamp}"
    if notes:
        text += "\n\nข้อสังเกตระหว่างตรวจ:\n" + "\n".join(f"  - {x}" for x in notes)
    return text, len(all_findings)


# ------------------------------------------------------------ UI (tkinter)
def run_ui():
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk
    from tkinter.scrolledtext import ScrolledText

    root = tk.Tk()
    root.title("AI Scanner — ตรวจร่องรอยการใช้ AI ในไฟล์ Excel / Zip")
    root.geometry("860x620")
    root.minsize(640, 480)

    state = {"paths": [], "report": ""}

    top = ttk.Frame(root, padding=10)
    top.pack(fill="x")
    ttk.Label(top, text="1) เลือกไฟล์ (.xlsx หรือ .zip) เลือกได้หลายไฟล์", font=("", 11, "bold")).pack(anchor="w")

    row = ttk.Frame(top)
    row.pack(fill="x", pady=6)
    btn_pick = ttk.Button(row, text="เลือกไฟล์...")
    btn_pick.pack(side="left")
    lbl_files = ttk.Label(row, text="ยังไม่ได้เลือกไฟล์", foreground="#666", wraplength=640)
    lbl_files.pack(side="left", padx=10)

    row2 = ttk.Frame(top)
    row2.pack(fill="x")
    ttk.Label(row2, text="2)", font=("", 11, "bold")).pack(side="left")
    btn_scan = ttk.Button(row2, text="ตรวจสอบ", state="disabled")
    btn_scan.pack(side="left", padx=6)
    btn_save = ttk.Button(row2, text="3) บันทึกรายงานเป็น .txt", state="disabled")
    btn_save.pack(side="left", padx=6)
    bar = ttk.Progressbar(row2, mode="indeterminate", length=160)
    bar.pack(side="right")

    status = tk.StringVar(value="พร้อมใช้งาน")
    ttk.Label(root, textvariable=status, padding=(10, 0)).pack(anchor="w")

    out = ScrolledText(root, wrap="word", font=("Consolas", 10), state="disabled")
    out.pack(fill="both", expand=True, padx=10, pady=10)

    def show(text):
        out.config(state="normal")
        out.delete("1.0", "end")
        out.insert("1.0", text)
        out.config(state="disabled")

    def pick():
        files = filedialog.askopenfilenames(
            title="เลือกไฟล์ที่จะตรวจ",
            filetypes=[("Excel / Zip", "*.xlsx *.xlsm *.zip"), ("ทุกไฟล์", "*.*")])
        if not files:
            return
        state["paths"] = list(files)
        names = ", ".join(os.path.basename(f) for f in files)
        lbl_files.config(text=names if len(names) < 200 else names[:200] + " ...", foreground="#000")
        btn_scan.config(state="normal")
        btn_save.config(state="disabled")
        status.set(f"เลือกแล้ว {len(files)} ไฟล์ — กด 'ตรวจสอบ'")

    def finish(text, n):
        bar.stop()
        btn_pick.config(state="normal")
        btn_scan.config(state="normal")
        state["report"] = text
        show(text)
        btn_save.config(state="normal")
        status.set(f"เสร็จสิ้น — พบข้อบ่งชี้ {n} จุด" if n else "เสร็จสิ้น — ไม่พบร่องรอย AI")

    def fail(e):
        bar.stop()
        btn_pick.config(state="normal")
        btn_scan.config(state="normal")
        status.set("เกิดข้อผิดพลาด")
        messagebox.showerror("ตรวจไม่สำเร็จ", str(e))

    def scan():
        if not state["paths"]:
            return
        btn_pick.config(state="disabled")
        btn_scan.config(state="disabled")
        btn_save.config(state="disabled")
        bar.start(12)
        status.set("กำลังตรวจสอบ ...")

        def work():
            try:
                text, n = analyze(state["paths"], progress=lambda m: root.after(0, status.set, m))
                root.after(0, finish, text, n)
            except Exception as e:  # noqa: BLE001 - แสดงให้ผู้ใช้เห็นแทนที่จะเงียบ
                root.after(0, fail, e)

        threading.Thread(target=work, daemon=True).start()

    def save():
        default = "ai_report_" + dt.datetime.now().strftime("%Y%m%d_%H%M") + ".txt"
        path = filedialog.asksaveasfilename(
            title="บันทึกรายงาน", defaultextension=".txt", initialfile=default,
            filetypes=[("Text file", "*.txt")])
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8-sig") as f:   # utf-8-sig ให้ Notepad แสดงภาษาไทยถูก
                f.write(state["report"])
            status.set(f"บันทึกแล้ว: {path}")
        except OSError as e:
            messagebox.showerror("บันทึกไม่สำเร็จ", str(e))

    btn_pick.config(command=pick)
    btn_scan.config(command=scan)
    btn_save.config(command=save)
    show("เลือกไฟล์ .xlsx หรือ .zip แล้วกด 'ตรวจสอบ'\n\nรายงานจะแสดงเฉพาะส่วนที่พบร่องรอย AI "
         "พร้อมตำแหน่ง (ชีต/เซลล์/บรรทัด) และข้อความที่พบ แล้วบันทึกเป็นไฟล์ .txt ได้")
    root.mainloop()


# ------------------------------------------------------------ CLI
def main():
    ap = argparse.ArgumentParser(description="AI Scanner (UI หรือ CLI)")
    ap.add_argument("--cli", nargs="+", metavar="FILE", help="ตรวจไฟล์โดยไม่เปิด UI")
    ap.add_argument("-o", "--output", help="บันทึกรายงานเป็นไฟล์ .txt (ใช้กับ --cli)")
    args = ap.parse_args()

    if args.cli:
        text, _ = analyze(args.cli)
        if args.output:
            with open(args.output, "w", encoding="utf-8-sig") as f:
                f.write(text)
            print(f"บันทึกรายงาน: {args.output}")
        else:
            print(text)
        return
    try:
        run_ui()
    except Exception as e:  # tkinter ไม่ได้ติดตั้ง หรือไม่มีจอแสดงผล
        sys.exit(f"เปิด UI ไม่ได้ ({e})\nลองโหมด CLI: python ai_scanner_ui.py --cli ไฟล์.xlsx -o report.txt")


if __name__ == "__main__":
    main()
