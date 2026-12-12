import os
import sys
import tkinter as tk
from tkinter import ttk, filedialog, simpledialog, messagebox

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from mos import MOS
from disk_catalog import FAT_BLOCKS


def parse_num(text):
    try:
        return int(text, 0)
    except ValueError:
        pass
    try:
        return int(text, 16)
    except ValueError:
        return None


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Multiprogramine paketine OS: procesai, resursai, FAT")
        width = min(1350, self.winfo_screenwidth() - 40)
        height = min(860, self.winfo_screenheight() - 110)
        self.geometry(f"{width}x{height}+10+10")
        self.minsize(980, 620)
        self.osys = MOS(seed=42)
        self.run_callback = None
        self.build()
        self.boot_system()
        self.refresh()

    def boot_system(self):
        """Vykdo paleidimo primityvus, kol sistema lieka be parengtu procesu."""
        self.osys.boot_system()
        self.log("Sistema paleista: suformatuotas diskas, sukurti procesai ir resursai.")

    def make_table(self, parent, columns, height=10):
        frame = ttk.Frame(parent)
        tree = ttk.Treeview(frame, columns=[name for name, _ in columns],
                            show="headings", height=height)
        for name, width in columns:
            tree.heading(name, text=name)
            tree.column(name, width=width, minwidth=min(width, 40),
                        anchor="w" if width > 80 else "center", stretch=width > 80)
        scroll = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=scroll.set)
        tree.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        tree.tag_configure("current", background="#fff3a8")
        tree.tag_configure("active", background="#dff5df")
        tree.tag_configure("pt", background="#e6e6e6")
        return frame, tree

    def make_memory_table(self, parent):
        columns = [("VP/RB", 55), ("Blokas", 55)] + [(f"{i:X}", 42) for i in range(16)]
        return self.make_table(parent, columns, height=14)

    def build(self):
        top = ttk.Frame(self)
        top.pack(fill="x", padx=6, pady=4)
        ttk.Button(top, text="Load paketas", command=self.on_load).pack(side="left")
        ttk.Button(top, text="Step", command=self.on_step).pack(side="left", padx=4)
        self.run_button = ttk.Button(top, text="Run", command=self.on_run)
        self.run_button.pack(side="left")
        ttk.Button(top, text="Flash+", command=self.on_flash).pack(side="left", padx=4)
        self.killvar = tk.StringVar()
        self.killcombo = ttk.Combobox(top, textvariable=self.killvar, width=8)
        self.killcombo.pack(side="left", padx=4)
        ttk.Button(top, text="Kill VM", command=self.on_kill).pack(side="left")
        ttk.Label(top, text="Kvantas:").pack(side="left", padx=(8, 2))
        self.timer_var = tk.StringVar(value=str(self.osys.quantum))
        ttk.Entry(top, textvariable=self.timer_var, width=5).pack(side="left")
        ttk.Button(top, text="Set", command=self.on_timer).pack(side="left", padx=4)
        ttk.Button(top, text="MOS pabaiga", command=self.on_shutdown).pack(side="left", padx=4)

        self.status = tk.Text(self, height=7, width=1, wrap="none")
        self.status.pack(fill="x", padx=6, pady=3)
        self.status.configure(state="disabled")

        middle = ttk.Panedwindow(self, orient="horizontal")
        middle.pack(fill="both", expand=True, padx=6, pady=3)
        left = ttk.Frame(middle)
        middle.add(left, weight=3)
        ttk.Label(left, text="Procesai").pack(anchor="w")
        frame, self.proc_tree = self.make_table(left, [
            ("C", 20), ("ID", 45), ("Procesas", 150), ("Prior.", 45),
            ("Busena", 125), ("Laukia resurso", 180), ("Vaikai", 45),
            ("Sukurta resursu", 60), ("Elementai", 55),
        ], height=8)
        frame.pack(fill="both", expand=True)

        right = ttk.Frame(middle)
        middle.add(right, weight=2)
        ttk.Label(right, text="Resursai").pack(anchor="w")
        frame, self.res_tree = self.make_table(right, [
            ("Resursas", 210), ("Tipas", 65), ("Laisvi", 48),
            ("Talpa", 45), ("Laukia procesai", 160),
        ], height=8)
        frame.pack(fill="both", expand=True)

        tabs = ttk.Notebook(self)
        tabs.pack(fill="both", expand=True, padx=6, pady=3)
        journal_tab = ttk.Frame(tabs)
        tabs.add(journal_tab, text="Branduolio zurnalas")
        self.journal = tk.Text(journal_tab, height=12, wrap="none")
        scroll = ttk.Scrollbar(journal_tab, orient="vertical", command=self.journal.yview)
        self.journal.configure(yscrollcommand=scroll.set)
        self.journal.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")

        vm_tab = ttk.Frame(tabs)
        tabs.add(vm_tab, text="VM atmintis")
        vm_top = ttk.Frame(vm_tab)
        vm_top.pack(fill="x")
        ttk.Label(vm_top, text="VM:").pack(side="left")
        self.vmvar = tk.StringVar()
        self.vmcombo = ttk.Combobox(vm_top, textvariable=self.vmvar, width=10)
        self.vmcombo.pack(side="left", padx=4)
        self.vmcombo.bind("<<ComboboxSelected>>", lambda event: self.refresh_vm())
        ttk.Button(vm_top, text="Rodyti", command=self.refresh_vm).pack(side="left")
        self.vmtitle = ttk.Label(vm_top, text="")
        self.vmtitle.pack(side="left", padx=8)
        frame, self.vm_tree = self.make_memory_table(vm_tab)
        frame.pack(fill="both", expand=True)

        rm_tab = ttk.Frame(tabs)
        tabs.add(rm_tab, text="RM atmintis")
        frame, self.rm_tree = self.make_memory_table(rm_tab)
        frame.pack(fill="both", expand=True)

        disk_tab = ttk.Frame(tabs)
        tabs.add(disk_tab, text="Diskas: FAT ir katalogas")
        disk_top = ttk.Frame(disk_tab)
        disk_top.pack(fill="both", expand=True)
        ttk.Label(disk_top, text="Katalogas").pack(anchor="w")
        frame, self.catalog_tree = self.make_table(disk_top, [
            ("#", 40), ("ID", 60), ("PAGES", 60), ("FIRST", 60),
            ("STATE", 60), ("CODELEN", 70),
        ], height=16)
        frame.pack(fill="x", expand=False)
        ttk.Label(disk_top, text="FAT (blokas: kito bloko numeris)").pack(anchor="w", pady=(6, 0))
        self.fat_text = tk.Text(disk_top, height=8, wrap="none")
        self.fat_text.pack(fill="both", expand=True)
        self.tabs = tabs

        printer_tab = ttk.Frame(tabs)
        tabs.add(printer_tab, text="Spausdintuvas")
        self.printer_text = tk.Text(printer_tab, height=12, wrap="none")
        self.printer_text.pack(fill="both", expand=True)

        ttk.Label(self, text="Geltona - vykdomas/aktyvus procesas, zalia - VM blokai, "
                             "pilka - puslapiu lentele. Step vykdo viena branduolio primityva."
                  ).pack(side="bottom", anchor="w", padx=6)

    def log(self, text):
        self.osys.kernel.msg("Sasaja: " + str(text))
        self.journal.insert("end", str(text) + "\n")
        self.journal.see("end")

    def refresh(self):
        status = self.osys.timing_status()
        lines = [
            f"Procesas: {status['current_process']}   MODE={status['MODE']}   "
            f"PTR={status['PTR']:08X}",
            f"Aktyvi VM: {status['vm'] or '-'}   AX={status['AX']} BX={status['BX']} "
            f"PC={status['PC'] if status['PC'] == '-' else format(status['PC'], '02X')}   "
            f"PI={status['PI']} SI={status['SI']} TI={status['TI']}",
            f"Laisvi RM blokai: {len(self.osys.rm.free_blocks)}/{self.osys.rm.user_blocks}   "
            f"Laisvi disko blokai: {len(self.osys.rm.disk_free)}/{len(self.osys.rm.disk)}   "
            f"Flash blokai: {len(self.osys.rm.flash)}   Spausdintuvas: {len(self.osys.rm.printer)}",
        ]
        if status["vm"]:
            lines.append(self.osys.page_table_text(status["vm"]))
        self.status.configure(state="normal")
        self.status.delete("1.0", "end")
        self.status.insert("end", "\n".join(lines))
        self.status.configure(state="disabled")

        self.proc_tree.delete(*self.proc_tree.get_children())
        for row in self.osys.process_rows():
            mark, pid, name, priority, state, waiting, children, resources, owned = row
            tags = ("current",) if mark.strip() else ()
            self.proc_tree.insert("", "end", values=(mark, pid, name, priority, state,
                                                     waiting, children, resources, owned),
                                  tags=tags)

        self.res_tree.delete(*self.res_tree.get_children())
        for row in self.osys.resource_rows():
            self.res_tree.insert("", "end", values=row)

        live = sorted(self.osys.job_status()["vms"])
        self.killcombo["values"] = live
        if self.killvar.get() not in live:
            self.killvar.set(live[-1] if live else "")

        vm_ids = self.osys.vm_ids()
        self.vmcombo["values"] = vm_ids
        if self.vmvar.get() not in vm_ids:
            self.vmvar.set(vm_ids[-1] if vm_ids else "")
        self.refresh_vm()
        self.refresh_rm()
        self.refresh_disk()
        self.refresh_printer()

        entries = self.osys.journal_entries()
        self.journal.delete("1.0", "end")
        for line in entries:
            self.journal.insert("end", line + "\n")
        self.journal.see("end")

    def refresh_vm(self):
        vm_id = self.vmvar.get() or None
        title, rows = self.osys.vm_memory_rows(vm_id)
        self.vmtitle.configure(text=title)
        self.vm_tree.delete(*self.vm_tree.get_children())
        live = self.osys._live_vm(vm_id) is not None
        for page, real, words in rows:
            values = [f"{page:X}", real if real is not None else "-"] + [str(w) for w in words]
            tags = ("pt",) if page == 0 and live else ()
            self.vm_tree.insert("", "end", values=values, tags=tags)

    def refresh_rm(self):
        self.rm_tree.delete(*self.rm_tree.get_children())
        for block, owner, words in self.osys.rm_memory_rows():
            values = [str(block), owner] + [str(w) for w in words]
            if owner.startswith("PT"):
                tags = ("pt",)
            elif owner.startswith("VM"):
                tags = ("active",)
            else:
                tags = ()
            self.rm_tree.insert("", "end", values=values, tags=tags)

    def refresh_disk(self):
        self.catalog_tree.delete(*self.catalog_tree.get_children())
        for row in self.osys.catalog.catalog_rows():
            self.catalog_tree.insert("", "end", values=row)
        fat = self.osys.catalog.fat_values()
        self.fat_text.delete("1.0", "end")
        lines = []
        for block in range(FAT_BLOCKS):
            chunk = fat[block * 16:(block + 1) * 16]
            lines.append(f"FAT{block}: " + " ".join(str(value) for value in chunk))
        self.fat_text.insert("end", "\n".join(lines))

    def refresh_printer(self):
        self.printer_text.delete("1.0", "end")
        for row in self.osys.printer_output():
            if row["vm"] == "OS":
                self.printer_text.insert("end", f"{row['text']}\n")
            else:
                data = " ".join(str(word) for word in row["data"])
                self.printer_text.insert("end", f"VM{row['vm']} p{row['page']}: {data}\n")

    def on_load(self):
        self.stop_run()
        path = filedialog.askopenfilename(filetypes=[("Tekstas", "*.txt"), ("Visi", "*.*")])
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8") as handle:
                text = handle.read()
            self.osys.connect_flash(text, os.path.basename(path))
        except (OSError, ValueError) as exc:
            messagebox.showerror("Klaida", str(exc))
            return
        self.log(f"Prijungta flash atmintine: {os.path.basename(path)}")
        self.refresh()

    def on_step(self):
        self.stop_run()
        try:
            result = self.osys.step()
        except Exception as exc:
            messagebox.showerror("Klaida", str(exc))
            self.log(f"KLAIDA: {exc}")
            self.refresh()
            return
        if result.get("done"):
            self.log(result.get("msg"))
        self.refresh()

    def on_run(self):
        if self.run_callback is not None:
            self.stop_run()
            return
        self.run_button.configure(text="Pause")
        self.run_callback = self.after(1, self.run_tick)

    def run_tick(self):
        self.run_callback = None
        try:
            result = self.osys.step()
        except Exception as exc:
            messagebox.showerror("Klaida", str(exc))
            self.log(f"KLAIDA: {exc}")
            self.stop_run()
            self.refresh()
            return
        self.refresh()
        if result.get("done") or not self.osys.kernel.processes:
            self.log(result.get("msg", "Visi procesai baigtas"))
            self.stop_run()
        else:
            self.run_callback = self.after(1, self.run_tick)

    def stop_run(self):
        if self.run_callback is not None:
            self.after_cancel(self.run_callback)
            self.run_callback = None
        self.run_button.configure(text="Run")

    def on_flash(self):
        self.stop_run()
        text = simpledialog.askstring("Flash", "16 reiksmiu kableliais:")
        if not text:
            return
        values = []
        for token in text.split(","):
            token = token.strip()
            number = parse_num(token)
            values.append(number if number is not None else token)
        try:
            number = self.osys.add_flash_block(values)
        except ValueError as exc:
            messagebox.showerror("Klaida", str(exc))
            return
        self.log(f"Pridetas flash blokas #{number}")
        self.refresh()

    def on_kill(self):
        self.stop_run()
        vm_id = self.killvar.get().strip()
        if not vm_id:
            return
        self.log(self.osys.kill_vm(vm_id))
        self.refresh()

    def on_timer(self):
        try:
            value = int(self.timer_var.get())
            self.osys.set_quantum(value)
        except ValueError as exc:
            messagebox.showerror("Klaida", str(exc))
            return
        self.log(f"Kvantas pakeistas i {value}")
        self.refresh()

    def on_shutdown(self):
        self.stop_run()
        try:
            self.osys.shutdown()
        except ValueError as exc:
            messagebox.showerror("Klaida", str(exc))
            return
        self.log("Operatorius paleido MOS pabaiga")
        self.refresh()

    def destroy(self):
        self.stop_run()
        super().destroy()


if __name__ == "__main__":
    App().mainloop()
