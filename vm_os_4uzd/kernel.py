import random


RUNNING = "vykdomas"
READY = "pasiruoses"
BLOCKED = "blokuotas"
READY_STOPPED = "pasiruoses sustabdytas"
BLOCKED_STOPPED = "blokuotas sustabdytas"


class Call:
    """Proceso programos kreipinys i branduolio primityva."""

    __slots__ = ("kind", "kwargs")

    def __init__(self, kind, **kwargs):
        self.kind = kind
        self.kwargs = kwargs

    def __repr__(self):
        return f"Call({self.kind})"


class Process:
    def __init__(self, pid, name, priority, program, parent=None, transferred=None, vm=None):
        self.id = pid
        self.name = name
        self.priority = priority
        self.state = READY
        self.parent = parent
        self.children = []
        self.created_resources = []
        self.owned = []
        self.transferred = list(transferred or [])
        self.waiting_resource = None
        self.request_count = 0
        self.request_receiver = None
        self.result = None
        self.vm = vm
        self.error = ""
        self.yielded = False
        self.started = False
        self.finished = False
        self.gen = program(self)

    def resume(self):
        if self.finished:
            return Call("end")
        try:
            if not self.started:
                self.started = True
                return next(self.gen)
            return self.gen.send(self.result)
        except StopIteration:
            self.finished = True
            return Call("end")


class Resource:
    def __init__(self, name, kind, creator=None, elements=None, policy="fifo"):
        if kind not in ("static", "dynamic"):
            raise ValueError(f"Neteisinga resurso rūšis: {kind}")
        self.name = name
        self.kind = kind
        self.creator = creator
        self.elements = list(elements or [])
        self.capacity = len(self.elements) if kind == "static" else None
        self.waiting = []
        self.policy = policy

    def take(self, count, rnd):
        if count < 0 or count > len(self.elements):
            raise ValueError("Nepakanka resurso elementu")
        if self.policy == "random" and count < len(self.elements):
            chosen = rnd.sample(self.elements, count)
        else:
            chosen = self.elements[:count]
        for element in chosen:
            self.elements.remove(element)
        return chosen

    def matches(self, message, proc, receiver):
        if not isinstance(message, dict):
            return False
        if receiver is not None:
            return message.get("receiver") == receiver
        return message.get("receiver") in (None, proc.id)


class Kernel:
    """MOS branduolys: procesu ir resursu aprasai, primityvai ir planuotojas."""

    def __init__(self, rm, quantum=30, catalog=None, seed=42):
        self.rm = rm
        self.quantum = quantum
        self.rm.timer_quantum = quantum
        self.rm.ti = quantum
        self.catalog = catalog
        self.rnd = random.Random(seed)
        self.processes = {}
        self.resources = {}
        self.ready = []
        self.current = None
        self.next_pid = 1
        self.steps = 0
        self.log = []
        self.finished = False

    # --- zurnalas ---

    def msg(self, text):
        self.log.append(f"[{self.steps:05d}] {text}")
        if len(self.log) > 1000:
            self.log = self.log[-1000:]

    # --- proceso ir resurso aprasai ---

    def boot(self, program, name="StartStop", priority=99):
        process = self._new_process(name, priority, program)
        self._insert_ready(process, at_start=False)
        self.msg(f"Paleistas {name} (ID {process.id}, prioritetas {priority})")
        return process

    def _new_process(self, name, priority, program, parent=None, transferred=None, vm=None):
        if type(priority) is not int or not 1 <= priority <= 100:
            raise ValueError("Proceso prioritetas turi buti 1-100")
        pid = self.next_pid
        self.next_pid += 1
        process = Process(pid, name, priority, program, parent, transferred, vm)
        self.processes[pid] = process
        if parent is not None:
            parent.children.append(process)
        self._insert_ready(process, at_start=False)
        self.msg(f"Sukurtas procesas {name} (ID {pid}, tėvas {parent.name if parent else '-'})")
        return process

    def _switch_to(self, process):
        previous = self.current
        if previous is process:
            if process is not None:
                process.state = RUNNING
            return
        if (previous is not None and previous.vm is not None
                and self.rm.mode == "USER"):
            previous.vm.save_from_rm(self.rm)
        self.current = process
        if process is None:
            self.rm.mode = "SUPERVISOR"
            return
        process.state = RUNNING
        if process.vm is not None:
            process.vm.load_to_rm(self.rm)
            self.rm.mode = "USER"
        else:
            self.rm.mode = "SUPERVISOR"
            self.rm.pi = 0
            self.rm.si = 0

    def _insert_ready(self, process, at_start=False):
        if process.state in (READY_STOPPED, BLOCKED, BLOCKED_STOPPED):
            return
        self.ready = [p for p in self.ready if p is not process]
        index = 0
        if at_start:
            while index < len(self.ready) and self.ready[index].priority > process.priority:
                index += 1
        else:
            while index < len(self.ready) and self.ready[index].priority >= process.priority:
                index += 1
        self.ready.insert(index, process)

    def _remove_ready(self, process):
        self.ready = [p for p in self.ready if p is not process]

    def _schedule(self, gave_cpu=False):
        current = self.current
        if current is not None and current.state == RUNNING:
            current.state = READY
            self._insert_ready(current, at_start=not gave_cpu)
        if not self.ready:
            self._switch_to(None)
            return
        following = self.ready.pop(0)
        self._switch_to(following)

    def _block(self, process, resource, count, receiver):
        process.state = BLOCKED
        process.waiting_resource = resource
        process.request_count = count
        process.request_receiver = receiver
        process.result = None
        resource.waiting.append(process)
        self._remove_ready(process)
        self.msg(f"Procesas {process.name} blokuotas, laukia '{resource.name}'")

    def _wake(self, process, resource):
        if process in resource.waiting:
            resource.waiting.remove(process)
        process.waiting_resource = None
        process.request_count = 0
        process.request_receiver = None
        if process.state == BLOCKED:
            process.state = READY
            self._insert_ready(process, at_start=False)
        elif process.state == BLOCKED_STOPPED:
            process.state = READY_STOPPED
        self.msg(f"Procesas {process.name} atblokuotas po '{resource.name}'")

    def _allocate(self, resource):
        for process in list(resource.waiting):
            if process.waiting_resource is not resource:
                continue
            if process.state not in (BLOCKED, BLOCKED_STOPPED):
                resource.waiting.remove(process)
                continue
            if resource.kind == "static":
                count = process.request_count
                if len(resource.elements) >= count:
                    chosen = resource.take(count, self.rnd)
                    process.owned.extend((resource, element) for element in chosen)
                    process.result = chosen
                    self._wake(process, resource)
            else:
                receiver = process.request_receiver
                for message in list(resource.elements):
                    if resource.matches(message, process, receiver):
                        resource.elements.remove(message)
                        process.result = message
                        self._wake(process, resource)
                        break

    # --- proceso primityvai ---

    def _prim_create_process(self, process, name, priority, program, parent=None,
                             transferred=None, vm=None):
        parent = parent or process
        child = self._new_process(name, priority, program, parent, transferred, vm)
        process.result = child
        return child

    def _destroy_process(self, process):
        if process is None or process.id not in self.processes:
            return
        for child in list(process.children):
            self._destroy_process(child)
        for resource in list(process.created_resources):
            self._destroy_resource(resource)
        touched = []
        for resource, element in list(process.owned):
            process.owned.remove((resource, element))
            if resource.name in self.resources:
                resource.elements.append(element)
                touched.append(resource)
        for resource in self.resources.values():
            if resource.kind == "dynamic":
                resource.elements = [
                    message for message in resource.elements
                    if not (isinstance(message, dict) and message.get("receiver") == process.id)
                ]
        if process.parent is not None and process in process.parent.children:
            process.parent.children.remove(process)
        self._remove_ready(process)
        if process.waiting_resource is not None:
            if process in process.waiting_resource.waiting:
                process.waiting_resource.waiting.remove(process)
            process.waiting_resource = None
        if self.current is process:
            self.current = None
            self.rm.mode = "SUPERVISOR"
        try:
            process.gen.close()
        except Exception:
            pass
        process.finished = True
        self.processes.pop(process.id, None)
        for resource in touched:
            self._allocate(resource)
        self.msg(f"Panaikintas procesas {process.name} (ID {process.id})")

    def _prim_destroy_process(self, process, target=None):
        target = target or process
        if target is process:
            self._destroy_process(process)
            return None
        self._destroy_process(target)
        process.result = True
        return True

    def _prim_stop_process(self, process, target):
        if target.state == RUNNING:
            target.state = READY_STOPPED
            if self.current is target:
                self.current = None
                self.rm.mode = "SUPERVISOR"
        elif target.state == READY:
            target.state = READY_STOPPED
            self._remove_ready(target)
        elif target.state == BLOCKED:
            target.state = BLOCKED_STOPPED
        self.msg(f"Sustabdytas procesas {target.name} ({target.state})")
        process.result = target.state
        return target.state

    def _prim_activate_process(self, process, target):
        if target.state == READY_STOPPED:
            target.state = READY
            self._insert_ready(target, at_start=False)
        elif target.state == BLOCKED_STOPPED:
            target.state = BLOCKED
        self.msg(f"Aktyvuotas procesas {target.name} ({target.state})")
        process.result = target.state
        return target.state

    def _prim_give_cpu(self, process):
        process.yielded = True
        process.result = True
        self.msg(f"Procesas {process.name} atidave procesoriu")
        return True

    # --- resurso primityvai ---

    def _prim_create_resource(self, process, name, rtype, elements=None, policy="fifo"):
        if name in self.resources:
            raise ValueError(f"Resursas '{name}' jau egzistuoja")
        resource = Resource(name, rtype, process, elements, policy)
        self.resources[name] = resource
        if process is not None:
            process.created_resources.append(resource)
        self.msg(f"Sukurtas resursas '{name}' ({rtype}, elementu {len(resource.elements)})")
        process.result = resource
        return resource

    def _destroy_resource(self, resource):
        if resource.name not in self.resources:
            return
        for process in list(resource.waiting):
            if process.waiting_resource is resource:
                process.waiting_resource = None
                process.result = None
                if process.state == BLOCKED:
                    process.state = READY
                    self._insert_ready(process, at_start=False)
                elif process.state == BLOCKED_STOPPED:
                    process.state = READY_STOPPED
            resource.waiting.remove(process)
        creator = resource.creator
        if creator is not None and resource in creator.created_resources:
            creator.created_resources.remove(resource)
        del self.resources[resource.name]
        self.msg(f"Panaikintas resursas '{resource.name}'")

    def _prim_destroy_resource(self, process, target=None, name=None):
        resource = target or self.resources.get(name)
        if resource is None:
            raise ValueError(f"Nera resurso '{target or name}'")
        self._destroy_resource(resource)
        process.result = True
        return True

    def _prim_request(self, process, resource, count=1, receiver=None):
        res = self.resources.get(resource)
        if res is None:
            raise ValueError(f"Nera resurso '{resource}'")
        if res.kind == "static":
            if type(count) is not int or count < 1:
                raise ValueError("Prašomas kiekis turi buti teigiamas")
            if len(res.elements) >= count:
                chosen = res.take(count, self.rnd)
                process.owned.extend((res, element) for element in chosen)
                self.msg(f"Procesas {process.name} gavo {count} x '{res.name}'")
                process.result = chosen
                return chosen
            self._block(process, res, count, receiver)
            return None
        for message in list(res.elements):
            if res.matches(message, process, receiver):
                res.elements.remove(message)
                self.msg(f"Procesas {process.name} gavo pranesima is '{res.name}'")
                process.result = message
                return message
        self._block(process, res, 1, receiver)
        return None

    def _prim_try_request(self, process, resource, count=1):
        res = self.resources.get(resource)
        if res is None:
            raise ValueError(f"Nera resurso '{resource}'")
        if res.kind != "static" or count < 1:
            raise ValueError("Netinkamas netrukciantis prašymas")
        if len(res.elements) < count:
            process.result = None
            return None
        chosen = res.take(count, self.rnd)
        process.owned.extend((res, element) for element in chosen)
        process.result = chosen
        self.msg(f"Procesas {process.name} netrukdydamas gavo {count} x '{res.name}'")
        return chosen

    def _prim_disown(self, process, resource, elements):
        """Nuima elementus nuo proceso, bet negrazina ju i resurso laisva sarasa.

        Naudojama, kai disko blokai perduodami ne procesui, o uzduociai diske.
        """
        res = self.resources.get(resource)
        if res is None:
            raise ValueError(f"Nera resurso '{resource}'")
        for element in list(elements):
            if (res, element) in process.owned:
                process.owned.remove((res, element))
        process.result = True
        return True

    def _prim_release(self, process, resource, element=None, elements=None, data=None,
                      receiver=None):
        res = self.resources.get(resource)
        if res is None:
            raise ValueError(f"Nera resurso '{resource}'")
        if res.kind == "static":
            values = list(elements) if elements is not None else [element]
            for value in values:
                if value is None:
                    continue
                if (res, value) in process.owned:
                    process.owned.remove((res, value))
                res.elements.append(value)
            self.msg(f"Procesas {process.name} atlaisvino '{res.name}' ({len(values)})")
        else:
            message = {"sender": process, "receiver": receiver,
                       "data": data if data is not None else element}
            res.elements.append(message)
            self.msg(f"Procesas {process.name} išsiunte pranesima '{res.name}'")
        self._allocate(res)
        process.result = True
        return True

    def release_external(self, resource, data=None, receiver=None):
        """Sasajos (operatoriaus) ivykis: atlaisvina resursa be proceso primityvo."""
        res = self.resources.get(resource)
        if res is None:
            raise ValueError(f"Nera resurso '{resource}'")
        if res.kind == "static":
            raise ValueError("Sasaja gali atlaisvinti tik dinamini resursa")
        res.elements.append({"sender": None, "receiver": receiver, "data": data})
        self._allocate(res)
        self.msg(f"Sasaja išsiunte pranesima '{res.name}'")

    # --- VM vykdymas ---

    def _prim_vm_run(self, process):
        vm = process.vm
        if vm is None:
            raise ValueError("Procesas neturi VM apraso")
        if self.current is not process or self.rm.mode != "USER":
            raise PermissionError("VM komanda galima vykdyti tik aktyviam VM USER rezimu")
        info = vm.step(self.rm)
        interrupt = None
        if self.rm.pi or self.rm.si or self.rm.ti <= 0:
            payload = {
                "pi": self.rm.pi,
                "si": self.rm.si,
                "ti": self.rm.ti,
                "instr": info.get("instr"),
                "page": info.get("page"),
                "real": info.get("real"),
            }
            vm.save_from_rm(self.rm)
            self.rm.pi = self.rm.si = 0
            interrupt = payload
        process.result = {"info": info, "interrupt": interrupt}
        return process.result

    def _prim_end_process(self, process):
        process.finished = True
        process.result = None
        return None

    def _prim_format_disk(self, process):
        if self.catalog is None:
            raise ValueError("Nera disko katalogo")
        self.catalog.format()
        self.msg("Diskas suformatuotas (FAT 0-7, katalogas 8-15, duomenys 16-127)")
        process.result = True
        return True

    # --- vienas branduolio zingsnis ---

    def _execute(self, process, call):
        handler = getattr(self, "_prim_" + call.kind, None)
        if handler is None:
            raise ValueError(f"Nezinomas primityvas: {call.kind}")
        return handler(process, **call.kwargs)

    @staticmethod
    def _call_summary(call):
        parts = []
        for key in ("name", "resource", "priority", "count"):
            if key in call.kwargs:
                parts.append(f"{key}={call.kwargs[key]}")
        if "elements" in call.kwargs and isinstance(call.kwargs["elements"], list):
            parts.append(f"elements={len(call.kwargs['elements'])}")
        elif "element" in call.kwargs and call.kwargs["element"] is not None:
            parts.append(f"element={call.kwargs['element']}")
        if "target" in call.kwargs:
            target = call.kwargs["target"]
            parts.append(f"target={target.name if hasattr(target, 'name') else target}")
        if "vm" in call.kwargs and call.kwargs["vm"] is not None:
            parts.append(f"vm={call.kwargs['vm'].id}")
        return " ".join(parts)

    def step(self):
        if self.current is None:
            self._schedule()
        process = self.current
        if process is None:
            return {"step": self.steps, "done": True, "msg": "Nera parengtu procesu",
                    "process": None, "call": None, "current": None}
        process.state = RUNNING
        try:
            call = process.resume()
        except Exception as exc:
            process.error = str(exc)
            self.msg(f"Proceso {process.name} klaida: {exc}")
            self._destroy_process(process)
            self._schedule()
            self.steps += 1
            return {"step": self.steps - 1, "done": False, "process": process.name,
                    "call": "KLAIDA", "error": str(exc), "current": None}
        if call.kind == "end":
            self.msg(f"Procesas {process.name} baige darba")
            self._destroy_process(process)
            self._schedule()
            self.steps += 1
            return {"step": self.steps - 1, "done": False, "process": process.name,
                    "call": "PABAIGA", "current": self.current.name if self.current else None}
        self.steps += 1
        summary = self._call_summary(call)
        self.msg(f"{process.name}: {call.kind}" + (f" {summary}" if summary else ""))
        try:
            self._execute(process, call)
        except Exception as exc:
            process.error = str(exc)
            self.msg(f"Primityvo klaida ({process.name}): {exc}")
            raise
        gave_cpu = process.yielded
        process.yielded = False
        self._schedule(gave_cpu=gave_cpu)
        return {
            "step": self.steps - 1,
            "done": False,
            "process": process.name,
            "pid": process.id,
            "call": call.kind,
            "args": call.kwargs,
            "current": self.current.name if self.current else None,
            "mode": self.rm.mode,
        }

    def run_all(self):
        while True:
            result = self.step()
            yield result
            if result.get("done") or not self.processes:
                return

    # --- lenteles sasajai ---

    def process_rows(self):
        rows = []
        for process in self.processes.values():
            waiting = process.waiting_resource.name if process.waiting_resource else "-"
            current = "*" if process is self.current else " "
            rows.append((current, process.id, process.name, process.priority,
                         process.state, waiting, len(process.children),
                         len(process.created_resources), len(process.owned)))
        return rows

    def resource_rows(self):
        rows = []
        for resource in self.resources.values():
            free = len(resource.elements)
            capacity = resource.capacity if resource.capacity is not None else "-"
            waiting = ", ".join(process.name for process in resource.waiting) or "-"
            rows.append((resource.name, resource.kind, free, capacity, waiting))
        return rows

    def current_vm(self):
        if self.current is not None and self.current.vm is not None:
            return self.current.vm
        return None
