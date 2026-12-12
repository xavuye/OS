import os
import signal
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from mos import MOS
from disk_catalog import FAT_BLOCKS


HELP = """Komandos:
 load <failas>        prijungti flash atmintine su uzduociu paketu
 step [n]             vykdyti n branduolio zingsniu
 run                  vykdyti iki pabaigos (Ctrl+C - pauze)
 procs                procesu lentele
 res                  resursu lentele
 vms                  vykdomu VM sarasas
 vm <ID>              VM atmintis (VP -> RB)
 regs                 aktyvios VM registrai
 pt <ID>              puslapiu lentele
 rm <blokas>          vienas RM naudotojo atminties blokas
 rmall                visa RM naudotojo atmintis
 disk                 disko katalogas ir FAT
 printer              spausdintuvo turinys
 kill <ID>            nutraukti vykdoma VM
 timer <n>            nustatyti kvanta
 flash_add <a,b,..>   prideti flash bloka
 flash_file <failas>  prideti flash bloka is failo
 log                  branduolio zurnalas
 shutdown             MOS pabaiga (sisteminis isjungimas)
 help                 si pagalba
 quit                 iseiti"""


def parse_num(text):
    try:
        return int(text, 0)
    except ValueError:
        pass
    try:
        return int(text, 16)
    except ValueError:
        return None


def parse_word(token):
    value = parse_num(token)
    return token if value is None else value


def boot(mos):
    mos.boot_system()


def show_step(mos, result):
    if result.get("done"):
        print(result.get("msg"))
        return
    if result.get("call") == "PABAIGA":
        print(f"[{result['step']}] {result['process']} baige darba")
        return
    print(f"[{result['step']}] {result.get('process')}: {result.get('call')} "
          f"-> dabar {result.get('current')} (MODE={result.get('mode')})")


def fmt_processes(mos):
    print(f"{'':2} {'ID':>4} {'Procesas':22} {'Prior.':>6} {'Busena':24} "
          f"{'Laukia':34} {'Vaikai':>6} {'Res.':>5} {'Elem.':>5}")
    for mark, pid, name, priority, state, waiting, children, resources, owned in mos.process_rows():
        print(f"{mark:2} {pid:>4} {name:22} {priority:>6} {state:24} "
              f"{waiting:34} {children:>6} {resources:>5} {owned:>5}")


def fmt_resources(mos):
    print(f"{'Resursas':34} {'Tipas':8} {'Laisvi':>7} {'Talpa':>6}  Laukia")
    for name, kind, free, capacity, waiting in mos.resource_rows():
        print(f"{name:34} {kind:8} {free:>7} {str(capacity):>6}  {waiting}")


def fmt_regs(mos):
    status = mos.timing_status()
    print(f"Procesas: {status['current_process']}  MODE={status['MODE']}  "
          f"PTR={status['PTR']:08X}")
    print(f"VM={status['vm'] or '-'}  AX={status['AX']} BX={status['BX']} "
          f"PC={status['PC'] if status['PC'] == '-' else format(status['PC'], '02X')}  "
          f"PI={status['PI']} SI={status['SI']} TI={status['TI']}")
    print(f"Laisvi RM={len(mos.rm.free_blocks)}/{mos.rm.user_blocks}  "
          f"Disko={len(mos.rm.disk_free)}/{len(mos.rm.disk)}  "
          f"Flash={len(mos.rm.flash)}  Spausdintuvas={len(mos.rm.printer)}")


def run_package(mos):
    paused = False

    def request_pause(_signum, _frame):
        nonlocal paused
        paused = True

    previous = signal.signal(signal.SIGINT, request_pause)
    try:
        while mos.kernel.processes:
            result = mos.step()
            if result.get("done"):
                print(result.get("msg"))
                return
            if result.get("call") in ("request", "release", "create_process",
                                      "destroy_process", "stop_process",
                                      "activate_process", "FORK"):
                show_step(mos, result)
            if paused:
                print("Vykdymas pristabdytas (Ctrl+C).")
                return
    finally:
        signal.signal(signal.SIGINT, previous)


def main():
    mos = MOS(seed=42)
    boot(mos)
    print("Multiprogramine paketine OS (procesai + resursai + FAT). Rasykite help.")
    while True:
        try:
            command = input(f"[{mos.kernel.current.name if mos.kernel.current else '-'}]> ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not command:
            continue
        parts = command.split()
        name = parts[0].lower()
        try:
            if name in ("quit", "exit"):
                break
            elif name == "help":
                print(HELP)
            elif name == "load" and len(parts) == 2:
                with open(parts[1], "r", encoding="utf-8") as handle:
                    mos.connect_flash(handle.read(), os.path.basename(parts[1]))
                print(f"Flash prijungta: {parts[1]}")
            elif name == "step":
                count = int(parts[1]) if len(parts) > 1 else 1
                for _ in range(count):
                    result = mos.step()
                    show_step(mos, result)
                    if result.get("done") or not mos.kernel.processes:
                        break
            elif name == "run":
                run_package(mos)
            elif name == "procs":
                fmt_processes(mos)
            elif name == "res":
                fmt_resources(mos)
            elif name == "vms":
                jobs = mos.job_status()
                print("Diske:", ", ".join(jobs["disk"]) or "-")
                print("Vykdomos VM:", ", ".join(jobs["vms"]) or "-")
                print("Uzbaigtos (kopijos):", ", ".join(jobs["snapshots"]) or "-")
            elif name == "vm" and len(parts) == 2:
                title, rows = mos.vm_memory_rows(parts[1])
                print(title)
                for page, real, words in rows:
                    real_text = f"RB{real}" if real is not None else "RB-"
                    print(f"VP{page:X}->{real_text}: " + " | ".join(str(word) for word in words))
            elif name == "regs":
                fmt_regs(mos)
            elif name == "pt" and len(parts) == 2:
                print(mos.page_table_text(parts[1]))
            elif name == "rm" and len(parts) == 2:
                block = int(parts[1])
                if not 0 <= block < mos.rm.user_blocks:
                    print("Blokas uz ribu")
                else:
                    print(f"RB{block} [{mos.block_owner(block)}]: " +
                          " | ".join(str(word) for word in mos.rm.memory[block]))
            elif name == "rmall":
                for block, owner, words in mos.rm_memory_rows():
                    print(f"RB{block:02} [{owner}]: " + " | ".join(str(word) for word in words))
            elif name == "disk":
                print("Katalogas:")
                for row in mos.catalog.catalog_rows():
                    entry, job_id, pages, first, state, codelen = row
                    print(f"  #{entry:02} ID={job_id:4} PAGES={str(pages):4} "
                          f"FIRST={str(first):4} STATE={str(state):4} CODELEN={codelen}")
                fat = mos.catalog.fat_values()
                for block in range(FAT_BLOCKS):
                    chunk = fat[block * 16:(block + 1) * 16]
                    print(f"  FAT{block}: " + " ".join(str(value) for value in chunk))
            elif name == "printer":
                for row in mos.printer_output():
                    if row["vm"] == "OS":
                        print(row["text"])
                    else:
                        print(f"VM{row['vm']} p{row['page']}: " +
                              " ".join(str(word) for word in row["data"]))
            elif name == "kill" and len(parts) == 2:
                print(mos.kill_vm(parts[1]))
            elif name == "timer" and len(parts) == 2:
                mos.set_quantum(int(parts[1]))
                print(f"Kvantas {parts[1]}")
            elif name == "flash_add" and len(parts) >= 2:
                rest = command[len("flash_add"):].strip()
                number = mos.add_flash_block(parse_word(token.strip())
                                             for token in rest.split(","))
                print(f"Pridetas flash blokas #{number}")
            elif name == "flash_file" and len(parts) == 2:
                with open(parts[1], "r", encoding="utf-8") as handle:
                    words = handle.read().replace(",", " ").split()
                number = mos.add_flash_block(parse_word(token) for token in words)
                print(f"Pridetas flash blokas #{number} is {parts[1]}")
            elif name == "log":
                for line in mos.journal_entries():
                    print(line)
            elif name == "shutdown":
                mos.shutdown()
                print("Paleistas MOS pabaiga")
            else:
                print("Nezinoma komanda. Rasykite help.")
        except (ValueError, OSError) as exc:
            print(f"Klaida: {exc}")


if __name__ == "__main__":
    main()
