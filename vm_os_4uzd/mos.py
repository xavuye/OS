from real_machine import RealMachine, PAGE_SIZE, DISK_BLOCKS, is_word
from virtual_machine import VirtualMachine, classify
from loader import parse_package, split_package
from disk_catalog import DiskCatalog, DATA_START, CATALOG_ENTRIES, STATE_LOAD
from kernel import Kernel, Call


MOS_END = "MOS pabaiga"
FLASH = "Prijungta flash atmintine"
FRAGMENT = "Uzduotis supervizorineje atmintyje"
CHECKED = "Patikrinta uzduotis"
DISK_JOB = "Uzduotis diske"
LOAD_PACKAGE = "Pakrovimo paketas"
FROM_LOADER = "Is Loader"
INTERRUPT = "Pertraukimas"
FROM_INTERRUPT = "Is Interrupt"
LINE = "Eilute atmintyje"
NONEXISTENT = "Neegzistuojantis"
USER_MEM = "Vartotojo atmintis"
DISK_MEM = "Isorine atmintis"
CATALOG_ENTRY = "Disko katalogo irasas"
CHANNEL = "Kanalo irenginys"

PERMANENT = (
    ("ReadFromFlash", 50),
    ("JCL", 55),
    ("JobToDisk", 10),
    ("MainProc", 65),
    ("Loader", 75),
    ("Interrupt", 90),
    ("PrintLine", 70),
)


class MOS:
    """Multiprogramine paketine OS: procesai, resursai ir disko failu sistema."""

    def __init__(self, seed=42, quantum=30):
        self.rm = RealMachine(seed=seed)
        self.catalog = DiskCatalog(self.rm)
        self.kernel = Kernel(self.rm, quantum=quantum, catalog=self.catalog, seed=seed)
        self.quantum = quantum
        self.registered_ids = set()
        self.disk_jobs = {}
        self.vm_processes = {}
        self.snapshots = {}
        self.next_fork_num = 9001
        self.start_stop = self.kernel.boot(self._start_stop)

    # --- sasajos komandos ---

    def step(self):
        return self.kernel.step()

    def boot_system(self, limit=5000):
        """Vykdo paleidimo primityvus, kol nebera parengtu procesu."""
        for _ in range(limit):
            if self.kernel.current is None and not self.kernel.ready:
                return
            self.kernel.step()

    def run_all(self):
        yield from self.kernel.run_all()

    def connect_flash(self, text, source="flash"):
        self.kernel.release_external(FLASH, {"text": text, "source": source})

    def shutdown(self):
        self.kernel.release_external(MOS_END)

    def kill_vm(self, vm_id):
        process = None
        for candidate in self.kernel.processes.values():
            if candidate.vm is not None and candidate.vm.id == vm_id:
                process = candidate
                break
        if process is None:
            return f"Nera vykdomos VM {vm_id}"
        self.kernel.release_external(INTERRUPT, {"event": "KILL", "vm_process": process})
        return f"VM {vm_id}: issiustas KILL pertraukimas"

    def set_quantum(self, value):
        if type(value) is not int or value < 1:
            raise ValueError("Kvantas turi buti teigiamas")
        self.quantum = value
        self.rm.timer_quantum = value
        for process in self.kernel.processes.values():
            if process.vm is not None and process.vm.state == "READY":
                process.vm.ti = value
        if self.kernel.current_vm() is not None:
            self.rm.ti = value

    def add_flash_block(self, words):
        block = list(words)
        if len(block) > PAGE_SIZE:
            raise ValueError("Flash blokas turi ne daugiau kaip 16 zodziu")
        for word in block:
            if not is_word(word):
                raise ValueError("Flash zodis turi buti 32 bitu skaicius arba 1-4 simboliai")
        block.extend([0] * (PAGE_SIZE - len(block)))
        self.rm.flash.append(block)
        return len(self.rm.flash) - 1

    def _mark_disk_used(self, blocks):
        for block in blocks:
            if block in self.rm.disk_free:
                self.rm.disk_free.remove(block)

    def _mark_disk_free(self, blocks):
        for block in blocks:
            if block not in self.rm.disk_free:
                self.rm.disk_free.append(block)
        self.rm.disk_free.sort()

    def _mark_user_used(self, blocks):
        for block in blocks:
            if block in self.rm.free_blocks:
                self.rm.free_blocks.remove(block)
            self.rm.memory[block] = [0] * PAGE_SIZE

    def _mark_user_free(self, blocks):
        for block in blocks:
            self.rm.memory[block] = [0] * PAGE_SIZE
            if block not in self.rm.free_blocks:
                self.rm.free_blocks.append(block)
        self.rm.free_blocks.sort()

    # --- proceso programos ---

    def _start_stop(self, process):
        yield Call("create_resource", name=USER_MEM, rtype="static",
                   elements=list(range(64)), policy="random")
        yield Call("create_resource", name=DISK_MEM, rtype="static",
                   elements=list(range(DATA_START, DISK_BLOCKS)))
        yield Call("create_resource", name=CATALOG_ENTRY, rtype="static",
                   elements=list(range(CATALOG_ENTRIES)))
        yield Call("create_resource", name=CHANNEL, rtype="static", elements=[0])
        for name in (MOS_END, FLASH, FRAGMENT, CHECKED, DISK_JOB, LOAD_PACKAGE,
                     FROM_LOADER, INTERRUPT, FROM_INTERRUPT, LINE, NONEXISTENT):
            yield Call("create_resource", name=name, rtype="dynamic")
        yield Call("format_disk")
        programs = {
            "ReadFromFlash": self._read_from_flash,
            "JCL": self._jcl,
            "JobToDisk": self._job_to_disk,
            "MainProc": self._main_proc,
            "Loader": self._loader,
            "Interrupt": self._interrupt,
            "PrintLine": self._print_line,
        }
        for name, priority in PERMANENT:
            yield Call("create_process", parent=process, name=name, priority=priority,
                       program=programs[name])
        yield Call("request", resource=MOS_END)
        self.kernel.msg("MOS: operatorius paleido sistemos isjungima")
        for child in list(process.children):
            yield Call("destroy_process", target=child)
        for resource in list(process.created_resources):
            yield Call("destroy_resource", target=resource)

    def _read_from_flash(self, process):
        while True:
            message = yield Call("request", resource=FLASH)
            data = message.get("data") or {}
            text = data.get("text", "")
            source = data.get("source", "flash")
            fragments = split_package(text)
            if not fragments:
                yield Call("release", resource=LINE,
                           data={"text": "KLAIDA: prijungta tuscia flash atmintine"})
                continue
            for number, fragment in enumerate(fragments, 1):
                yield Call("release", resource=FRAGMENT,
                           data={"text": fragment, "source": source, "seq": number})

    def _jcl(self, process):
        while True:
            message = yield Call("request", resource=FRAGMENT)
            data = message["data"]
            jobs, errors = parse_package(data["text"])
            for error in errors:
                yield Call("release", resource=LINE,
                           data={"text": f"KLAIDA ({data['source']} #{data['seq']}): {error}"})
            for job in jobs:
                if job.job_id in self.registered_ids:
                    yield Call("release", resource=LINE,
                               data={"text": f"KLAIDA: uzduotis {job.job_id}: ID jau egzistuoja"})
                    continue
                self.registered_ids.add(job.job_id)
                yield Call("release", resource=CHECKED, data={"job": job})

    def _job_to_disk(self, process):
        while True:
            message = yield Call("request", resource=CHECKED)
            job = message["data"]["job"]
            entries = yield Call("request", resource=CATALOG_ENTRY)
            entry = entries[0]
            blocks = yield Call("request", resource=DISK_MEM, count=job.pages)
            self._mark_disk_used(blocks)
            channel = yield Call("request", resource=CHANNEL)
            error = None
            try:
                self.catalog.write_job(entry, job, blocks)
            except Exception as exc:
                error = str(exc)
            yield Call("release", resource=CHANNEL, element=channel[0])
            if error is not None:
                self._mark_disk_free(blocks)
                yield Call("release", resource=DISK_MEM, elements=blocks)
                yield Call("release", resource=CATALOG_ENTRY, element=entry)
                self.registered_ids.discard(job.job_id)
                yield Call("release", resource=LINE,
                           data={"text": f"KLAIDA: uzduotis {job.job_id} neirasyta: {error}"})
                continue
            yield Call("disown", resource=DISK_MEM, elements=blocks)
            yield Call("disown", resource=CATALOG_ENTRY, elements=[entry])
            self.disk_jobs[job.job_id] = job
            yield Call("release", resource=DISK_JOB,
                       data={"type": "new", "entry": entry, "job_id": job.job_id})
            yield Call("give_cpu")

    def _main_proc(self, process):
        while True:
            message = yield Call("request", resource=DISK_JOB)
            data = message["data"]
            kind = data.get("type")
            if kind == "new":
                job_id = data["job_id"]
                yield Call("create_process", parent=process,
                           name=f"JobGovernor {job_id}", priority=80,
                           program=self._job_governor, transferred=[message])
            elif kind == "fork":
                vm = data["vm"]
                yield Call("create_process", parent=process,
                           name=f"JobGovernor {vm.id}", priority=80,
                           program=self._job_governor, transferred=[message])
            elif kind == "end":
                governor = data.get("governor")
                if governor is not None:
                    yield Call("destroy_process", target=governor)

    def _loader(self, process):
        while True:
            message = yield Call("request", resource=LOAD_PACKAGE)
            data = message["data"]
            sender = message["sender"]
            channel = yield Call("request", resource=CHANNEL)
            error = None
            try:
                for disk_block, user_block in zip(data["disk_blocks"], data["user_blocks"]):
                    self.rm.xchg("DISK", disk_block, "USER", user_block,
                                 vm_id=data["vm_id"])
            except Exception as exc:
                error = str(exc)
            yield Call("release", resource=CHANNEL, element=channel[0])
            if error is not None:
                yield Call("release", resource=LINE,
                           data={"text": f"KLAIDA: nepavyko ikelti VM {data['vm_id']}: {error}"})
            yield Call("release", resource=FROM_LOADER,
                       data={"entry": data["entry"], "error": error},
                       receiver=sender.id)

    def _interrupt(self, process):
        while True:
            message = yield Call("request", resource=INTERRUPT)
            data = dict(message.get("data") or {})
            vm_process = data.get("vm_process")
            if vm_process is None or vm_process.vm is None:
                self.kernel.msg("Interrupt: pranesimas be VM, praleista")
                continue
            governor = vm_process.parent
            if governor is None:
                self.kernel.msg("Interrupt: VM neturi JobGovernor, praleista")
                continue
            event = data.get("event")
            if event is None:
                if data.get("pi"):
                    event = "PI"
                elif data.get("si") in (1, 2, 3, 4):
                    event = {1: "GD", 2: "PD", 3: "FORK", 4: "HALT"}[data["si"]]
                elif data.get("ti", 0) <= 0:
                    event = "TIMER"
                else:
                    event = "TIMER"
            data["event"] = event
            data["vm_id"] = vm_process.vm.id
            yield Call("release", resource=FROM_INTERRUPT, data=data,
                       receiver=governor.id)

    def _print_line(self, process):
        while True:
            message = yield Call("request", resource=LINE)
            text = str((message.get("data") or {}).get("text", ""))
            channel = yield Call("request", resource=CHANNEL)
            for number, block in enumerate(self._pack_text(text)):
                self.rm.supervisor_memory[0] = block
                self.rm.xchg("SUP", 0, "PRINTER", number, vm_id="OS")
            yield Call("release", resource=CHANNEL, element=channel[0])

    @staticmethod
    def _pack_text(text):
        words = [text[i:i + 4] for i in range(0, len(text), 4)]
        if not words:
            words = [" "]
        blocks = []
        for start in range(0, len(words), PAGE_SIZE):
            block = words[start:start + PAGE_SIZE]
            block.extend([0] * (PAGE_SIZE - len(block)))
            blocks.append(block)
        return blocks

    def _virtual_machine(self, process):
        vm = process.vm
        while True:
            outcome = yield Call("vm_run")
            interrupt = outcome.get("interrupt") if outcome else None
            if interrupt is None:
                continue
            yield Call("release", resource=INTERRUPT, data={
                "vm_process": process,
                "vm_id": vm.id,
                "event": None,
                "pi": interrupt["pi"],
                "si": interrupt["si"],
                "ti": interrupt["ti"],
                "instr": interrupt["instr"],
                "page": interrupt["page"],
                "real": interrupt["real"],
            })

    def _job_governor(self, process):
        message = process.transferred[0]
        data = message["data"]
        if data.get("type") == "new":
            yield from self._prepare_new_job(process, data)
        else:
            vm = data["vm"]
            blocks = data["blocks"]
            yield from self._serve_vm(process, vm, list(blocks))

    def _prepare_new_job(self, process, data):
        entry_index = data["entry"]
        job_id = data["job_id"]
        channel = yield Call("request", resource=CHANNEL)
        entry = None
        blocks = None
        error = None
        try:
            entry = self.catalog.read_entry(entry_index)
            if entry is None:
                raise ValueError("katalogo irasas tuscias")
            if entry["id"] != job_id:
                raise ValueError("katalogo iraso ID nesutampa")
            blocks = self.catalog.read_chain(entry["first"], entry["pages"])
        except Exception as exc:
            error = str(exc)
        yield Call("release", resource=CHANNEL, element=channel[0])
        if error is not None:
            if blocks:
                self._mark_disk_free(blocks)
                yield Call("release", resource=DISK_MEM, elements=blocks)
            yield Call("release", resource=CATALOG_ENTRY, element=entry_index)
            self.disk_jobs.pop(job_id, None)
            yield from self._abort_governor(process, job_id, error)
            return

        user_blocks = yield Call("request", resource=USER_MEM,
                                  count=entry["pages"] + 1)
        self._mark_user_used(user_blocks)
        self._write_page_table(user_blocks[0], user_blocks[1:])

        channel = yield Call("request", resource=CHANNEL)
        try:
            self.catalog.set_state(entry_index, STATE_LOAD)
        except Exception as exc:
            error = str(exc)
        yield Call("release", resource=CHANNEL, element=channel[0])
        if error is not None:
            self._mark_user_free(user_blocks)
            yield Call("release", resource=USER_MEM, elements=user_blocks)
            self._mark_disk_free(blocks)
            yield Call("release", resource=DISK_MEM, elements=blocks)
            yield Call("release", resource=CATALOG_ENTRY, element=entry_index)
            self.disk_jobs.pop(job_id, None)
            yield from self._abort_governor(process, job_id, error)
            return

        yield Call("release", resource=LOAD_PACKAGE, data={
            "sender": process,
            "entry": entry_index,
            "disk_blocks": blocks,
            "user_blocks": user_blocks[1:],
            "vm_id": job_id,
        })
        loaded = yield Call("request", resource=FROM_LOADER, receiver=process.id)
        load_error = (loaded.get("data") or {}).get("error")

        channel = yield Call("request", resource=CHANNEL)
        try:
            self.catalog.delete_job(entry_index, blocks)
        except Exception as exc:
            error = str(exc)
        yield Call("release", resource=CHANNEL, element=channel[0])
        if error is not None:
            self._mark_user_free(user_blocks)
            yield Call("release", resource=USER_MEM, elements=user_blocks)
            self._mark_disk_free(blocks)
            yield Call("release", resource=DISK_MEM, elements=blocks)
            yield Call("release", resource=CATALOG_ENTRY, element=entry_index)
            self.disk_jobs.pop(job_id, None)
            yield from self._abort_governor(process, job_id, error)
            return
        self._mark_disk_free(blocks)
        yield Call("release", resource=DISK_MEM, elements=blocks)
        yield Call("release", resource=CATALOG_ENTRY, element=entry_index)
        self.disk_jobs.pop(job_id, None)
        if load_error is not None:
            self._mark_user_free(user_blocks)
            yield Call("release", resource=USER_MEM, elements=user_blocks)
            yield from self._abort_governor(process, job_id, load_error)
            return

        vm = VirtualMachine(job_id, entry["pages"])
        vm.pt_block = user_blocks[0]
        vm.owned_blocks = list(user_blocks)
        vm.code_start = entry["codeseg"]
        vm.code_addrs = set(range(entry["codeseg"], entry["codeseg"] + entry["codelen"]))
        vm.data_start = entry["dataseg"]
        vm.data_count = entry["datacnt"]
        vm.pc = entry["codeseg"]
        vm.ti = self.quantum
        vm_process = yield Call("create_process", parent=process,
                                 name=f"VirtualMachine {job_id}", priority=10,
                                 program=self._virtual_machine, vm=vm)
        self.vm_processes[job_id] = vm_process
        yield from self._serve_vm(process, vm, list(user_blocks))

    def _abort_governor(self, process, job_id, error):
        self.registered_ids.discard(job_id)
        yield Call("release", resource=LINE,
                   data={"text": f"OS: uzduotis {job_id} baigta be VM: {error}"})
        yield Call("release", resource=DISK_JOB,
                   data={"type": "end", "governor": process})
        yield Call("request", resource=NONEXISTENT)

    def _serve_vm(self, process, vm, user_blocks):
        vm_process = self.vm_processes.get(vm.id)
        if vm_process is None:
            vm_process = yield Call("create_process", parent=process,
                                     name=f"VirtualMachine {vm.id}", priority=10,
                                     program=self._virtual_machine, vm=vm)
            self.vm_processes[vm.id] = vm_process
        while True:
            message = yield Call("request", resource=FROM_INTERRUPT,
                                  receiver=process.id)
            data = dict(message["data"])
            yield Call("stop_process", target=vm_process)
            if data.get("ti", 1) <= 0 or data.get("event") == "TIMER":
                vm.ti = self.quantum
            event = data.get("event")
            if event == "TIMER":
                yield Call("activate_process", target=vm_process)
                continue
            if event == "KILL":
                yield from self._finish(process, vm, user_blocks,
                                        f"OS: VM {vm.id} nutraukta operatoriaus (KILL)")
                return
            if event == "PI":
                detail = data.get("error") or f"PI={data.get('pi')} instrukcija {data.get('instr')}"
                yield from self._finish(process, vm, user_blocks,
                                        f"OS: VM {vm.id} baige darba su klaida: {detail}")
                return
            if event == "HALT":
                yield from self._finish(process, vm, user_blocks,
                                        f"OS: VM {vm.id} baige darba: HALT AX={vm.ax} BX={vm.bx}")
                return
            if event in ("GD", "PD"):
                ok, error = yield from self._service_io(process, vm, data)
                if not ok:
                    yield from self._finish(process, vm, user_blocks, error)
                    return
                yield Call("activate_process", target=vm_process)
                continue
            if event == "FORK":
                yield from self._fork_vm(process, vm)
                yield Call("activate_process", target=vm_process)
                continue
            yield Call("activate_process", target=vm_process)

    def _service_io(self, process, vm, data):
        event = data.get("event")
        op, page = classify(data.get("instr"))
        if op != event or page is None:
            return False, f"OS: VM {vm.id} {event}: nepavyko perskaityti komandos"
        if event == "GD" and any(addr // PAGE_SIZE == page for addr in vm.code_addrs):
            return False, f"OS: VM {vm.id} PI=3 bandymas perrasyti programos koda"
        channel = yield Call("request", resource=CHANNEL)
        error = None
        try:
            mapped = self.rm.translate(page * PAGE_SIZE, vm.ptr)
            if mapped is None:
                raise ValueError("neteisingas virtualus adresas")
            real = mapped[0]
            if event == "GD":
                if not self.rm.flash:
                    vm.ax = -1
                    self.kernel.msg(f"VM {vm.id} GD{page:X}0: flash tuscias, AX=-1")
                else:
                    self.rm.xchg("FLASH", 0, "USER", real, vm_id=vm.id)
                    self.rm.flash.pop(0)
            else:
                self.rm.xchg("USER", real, "PRINTER", page, vm_id=vm.id)
        except Exception as exc:
            error = str(exc)
        yield Call("release", resource=CHANNEL, element=channel[0])
        if error is not None:
            return False, f"OS: VM {vm.id} {event}: {error}"
        return True, ""

    def _fork_vm(self, process, vm):
        blocks = yield Call("try_request", resource=USER_MEM,
                              count=vm.pages_needed + 1)
        if blocks is None:
            vm.ax = -1
            self.kernel.msg(f"VM {vm.id} FORK: nepakanka atminties, AX=-1")
            return
        self._mark_user_used(blocks)
        child_id = self._free_fork_id()
        if child_id is None:
            self._mark_user_free(blocks)
            yield Call("release", resource=USER_MEM, elements=blocks)
            vm.ax = -1
            self.kernel.msg(f"VM {vm.id} FORK: nera laisvo ID, AX=-1")
            return

        channel = yield Call("request", resource=CHANNEL)
        error = None
        try:
            sources = []
            for page in range(vm.pages_needed):
                mapped = self.rm.translate(page * PAGE_SIZE, vm.ptr)
                if mapped is None:
                    raise ValueError("neteisinga tevo puslapiu lentele")
                sources.append(mapped[0])
            for source, destination in zip(sources, blocks[1:]):
                self.rm.xchg("USER", source, "USER", destination, vm_id=vm.id)
            self.rm.memory[blocks[0]] = list(blocks[1:]) + [-1] * (PAGE_SIZE - len(blocks[1:]))
        except Exception as exc:
            error = str(exc)
        yield Call("release", resource=CHANNEL, element=channel[0])
        if error is not None:
            self._mark_user_free(blocks)
            yield Call("release", resource=USER_MEM, elements=blocks)
            vm.ax = -1
            self.kernel.msg(f"VM {vm.id} FORK: {error}, AX=-1")
            return

        child = VirtualMachine(child_id, vm.pages_needed)
        child.pt_block = blocks[0]
        child.owned_blocks = list(blocks)
        child.ax = 0
        child.bx = vm.bx
        child.pc = vm.pc
        child.zf, child.sf, child.of = vm.zf, vm.sf, vm.of
        child.code_start = vm.code_start
        child.code_addrs = set(vm.code_addrs)
        child.data_start = vm.data_start
        child.data_count = vm.data_count
        child.ti = vm.ti
        yield Call("disown", resource=USER_MEM, elements=blocks)
        vm.ax = int(child_id)
        self.next_fork_num = int(child_id) + 1
        yield Call("release", resource=DISK_JOB, data={
            "type": "fork",
            "vm": child,
            "blocks": list(blocks),
            "job_id": child_id,
        })
        self.kernel.msg(f"FORK: tevas {vm.id} AX={child_id}, vaikas {child_id} AX=0")

    def _finish(self, process, vm, user_blocks, text):
        vm.state = "HALTED"
        vm.error = text
        self._snapshot(vm)
        vm.pt_block = None
        vm.owned_blocks = []
        self._mark_user_free(user_blocks)
        yield Call("release", resource=USER_MEM, elements=list(user_blocks))
        yield Call("release", resource=LINE, data={"text": text})
        yield Call("release", resource=DISK_JOB,
                   data={"type": "end", "governor": process})
        self.vm_processes.pop(vm.id, None)
        self.registered_ids.discard(vm.id)
        self.kernel.msg(text)
        yield Call("request", resource=NONEXISTENT)

    def _snapshot(self, vm):
        table = []
        pages = {}
        for page in range(vm.pages_needed):
            mapped = self.rm.translate(page * PAGE_SIZE, vm.ptr)
            if mapped is None:
                table.append(None)
                continue
            real = mapped[0]
            table.append(real)
            pages[page] = list(self.rm.memory[real])
        vm.final_page_table = table
        vm.final_pages = pages
        self.snapshots[vm.id] = vm

    def _write_page_table(self, pt_block, page_blocks):
        if len(page_blocks) > PAGE_SIZE:
            raise ValueError("Puslapiu lentele netelpa i bloka")
        if type(pt_block) is not int or not 0 <= pt_block < self.rm.user_blocks:
            raise ValueError("Neteisingas puslapiu lenteles blokas")
        self.rm.memory[pt_block] = list(page_blocks) + [-1] * (PAGE_SIZE - len(page_blocks))

    def _free_fork_id(self):
        used = {process.vm.id for process in self.kernel.processes.values()
                if process.vm is not None}
        used |= set(self.registered_ids)
        used |= set(self.disk_jobs)
        for offset in range(999):
            number = 9001 + ((self.next_fork_num - 9001 + offset) % 999)
            candidate = f"{number:04d}"
            if candidate not in used:
                self.next_fork_num = number + 1
                if self.next_fork_num > 9999:
                    self.next_fork_num = 9001
                return candidate
        return None

    # --- lenteles sasajai ---

    def process_rows(self):
        return self.kernel.process_rows()

    def resource_rows(self):
        return self.kernel.resource_rows()

    def journal_entries(self):
        return tuple(self.kernel.log[-80:])

    def vm_ids(self):
        ids = set(self.snapshots)
        for process in self.kernel.processes.values():
            if process.vm is not None:
                ids.add(process.vm.id)
        return sorted(ids)

    def _live_vm(self, vm_id=None):
        for process in self.kernel.processes.values():
            if (process.vm is not None and process.vm.state == "READY"
                    and (vm_id is None or process.vm.id == vm_id)):
                return process.vm
        return None

    def vm_memory_rows(self, vm_id=None):
        live = self._live_vm(vm_id)
        vm = live
        if vm is None:
            vm = self.snapshots.get(vm_id) if vm_id is not None else None
        if vm is None:
            return "Nera VM", []
        if live is not None and vm.pt_block is not None:
            table = []
            rows = []
            for page in range(vm.pages_needed):
                mapped = self.rm.translate(page * PAGE_SIZE, vm.ptr)
                real = mapped[0] if mapped else None
                table.append(real)
                words = list(self.rm.memory[real]) if real is not None else ["-"] * PAGE_SIZE
                rows.append((page, real, words))
            return f"VM {vm.id} atmintis (VP -> RB)", rows
        if vm.final_pages:
            rows = []
            for page, words in sorted(vm.final_pages.items()):
                block = (vm.final_page_table[page]
                         if vm.final_page_table and page < len(vm.final_page_table)
                         else None)
                rows.append((page, block, list(words)))
            return f"VM {vm.id}: paskutine atminties kopija", rows
        return f"VM {vm.id}: atmintis atlaisvinta", []

    def page_table_text(self, vm_id=None):
        live = self._live_vm(vm_id)
        vm = live
        if vm is None:
            vm = self.snapshots.get(vm_id) if vm_id is not None else None
        if vm is None:
            return "Nera VM"
        if live is not None and vm.pt_block is not None:
            table = []
            for page in range(vm.pages_needed):
                mapped = self.rm.translate(page * PAGE_SIZE, vm.ptr)
                table.append(mapped[0] if mapped else None)
            title = f"PT RB{vm.pt_block}"
        else:
            table = vm.final_page_table or []
            title = "Paskutine PT kopija"
        mapping = ", ".join(f"VP{page:X}->RB{block}"
                             for page, block in enumerate(table) if block is not None)
        return f"{title}: {mapping}"

    def rm_memory_rows(self):
        owners = {}
        for process in self.kernel.processes.values():
            vm = process.vm
            if vm is None:
                continue
            if vm.pt_block is not None:
                owners[vm.pt_block] = f"PT {vm.id}"
            for block in vm.owned_blocks:
                owners.setdefault(block, f"VM {vm.id}")
        return [(block, owners.get(block, "-"), list(self.rm.memory[block]))
                for block in range(self.rm.user_blocks)]

    def block_owner(self, block):
        if not 0 <= block < self.rm.user_blocks:
            return "-"
        for process in self.kernel.processes.values():
            vm = process.vm
            if vm is None:
                continue
            if vm.pt_block == block:
                return f"PT {vm.id}"
            if block in vm.owned_blocks:
                return f"VM {vm.id}"
        return "-"

    def printer_output(self):
        rows = []
        for entry in self.rm.printer:
            data = entry["data"]
            if entry["vm"] == "OS":
                text = "".join(word for word in data if isinstance(word, str)).rstrip()
                rows.append({"vm": "OS", "page": entry["page"], "text": text, "data": data})
            else:
                rows.append({"vm": entry["vm"], "page": entry["page"], "text": "",
                             "data": data})
        return rows

    def timing_status(self):
        vm = self.kernel.current_vm()
        return {
            "vm": vm.id if vm else None,
            "AX": self.rm.ax if vm else "-",
            "BX": self.rm.bx if vm else "-",
            "PC": self.rm.pc if vm else "-",
            "TI": self.rm.ti,
            "PI": self.rm.pi,
            "SI": self.rm.si,
            "MODE": self.rm.mode,
            "PTR": self.rm.ptr,
            "current_process": self.kernel.current.name if self.kernel.current else "-",
        }

    def job_status(self):
        disk = {}
        for row in self.catalog.catalog_rows():
            entry, job_id, pages, first, state, codelen = row
            if job_id != "-":
                disk[job_id] = {"entry": entry, "pages": pages, "first": first,
                                "state": state, "codelen": codelen}
        vms = {}
        for process in self.kernel.processes.values():
            if process.vm is not None:
                vm = process.vm
                vms[vm.id] = {"state": process.state, "pages": vm.pages_needed,
                               "PC": vm.pc, "AX": vm.ax}
        return {"disk": disk, "vms": vms, "snapshots": sorted(self.snapshots)}
