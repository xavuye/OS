from real_machine import PAGE_SIZE, DISK_BLOCKS


FAT_START = 0
FAT_BLOCKS = 8
CATALOG_START = 8
CATALOG_BLOCKS = 8
DATA_START = 16
CATALOG_ENTRIES = 16
ENTRY_WORDS = 8

STATE_DISK = "DISK"
STATE_LOAD = "LOAD"

SUP_PAGE_BUFFER = 0
SUP_CATALOG_BUFFER = 1


class DiskCatalog:
    """Kietojo disko failu sistema: FAT (blokai 0-7) ir katalogas (8-15).

    FAT saugo po viena zodi kiekvienam disko blokui (128 zodziai):
    kito tos pacios uzduoties bloko numeris, -1 - grandines pabaiga,
    0 - blokas nenaudojamas. Katalogo irasas - 8 zodziai (2 irasai bloke).
    Katalogas ir FAT keiciami tik SUPERVISOR rezimu per kanalo irengini.
    """

    def __init__(self, rm):
        self._rm = rm

    def _require_supervisor(self):
        if self._rm.mode != "SUPERVISOR":
            raise PermissionError("Disko katalogas prieinamas tik SUPERVISOR rezimu")

    @staticmethod
    def _validate_index(index):
        if type(index) is not int or not 0 <= index < CATALOG_ENTRIES:
            raise ValueError(f"Neteisingas katalogo iraso numeris: {index}")

    @staticmethod
    def _validate_block(block):
        if type(block) is not int or not DATA_START <= block < DISK_BLOCKS:
            raise ValueError(f"Neteisingas disko blokas: {block}")

    def _read_block(self, block, buffer=SUP_CATALOG_BUFFER):
        self._require_supervisor()
        self._rm.channel.configure("DISK", block, "SUP", buffer)
        self._rm.channel.xchg()
        return list(self._rm.supervisor_memory[buffer])

    def _write_block(self, block, words, buffer=SUP_CATALOG_BUFFER):
        self._require_supervisor()
        self._rm.supervisor_memory[buffer] = list(words)
        self._rm.channel.configure("SUP", buffer, "DISK", block)
        self._rm.channel.xchg()
        self._rm.supervisor_memory[buffer] = [0] * PAGE_SIZE

    def _read_words(self, block, offset, count):
        words = self._read_block(block)
        return words[offset:offset + count]

    def _write_words(self, block, offset, values):
        words = self._read_block(block)
        words[offset:offset + len(values)] = list(values)
        self._write_block(block, words)

    def _fat_location(self, block):
        if type(block) is not int or not 0 <= block < DISK_BLOCKS:
            raise ValueError(f"Neteisingas FAT blokas: {block}")
        return block // PAGE_SIZE, block % PAGE_SIZE

    def fat_get(self, block):
        fat_block, word = self._fat_location(block)
        return self._read_words(FAT_START + fat_block, word, 1)[0]

    def fat_set(self, block, next_block):
        if type(next_block) is not int or not -1 <= next_block < DISK_BLOCKS:
            raise ValueError(f"Neteisinga FAT grandines nuoroda: {next_block}")
        fat_block, word = self._fat_location(block)
        self._write_words(FAT_START + fat_block, word, [next_block])

    def format(self):
        """Išvalo blokus 0-15 ir pašalina juos iš RM laisvų blokų sąrašo."""
        self._require_supervisor()
        for block in range(DATA_START):
            self._rm.disk[block] = [0] * PAGE_SIZE
            if block in self._rm.disk_free:
                self._rm.disk_free.remove(block)
        for block in range(DATA_START, DISK_BLOCKS):
            if block not in self._rm.disk_free:
                self._rm.disk_free.append(block)
        self._rm.disk_free.sort()

    def read_entry(self, index):
        self._validate_index(index)
        block = CATALOG_START + index // 2
        offset = (index % 2) * ENTRY_WORDS
        words = self._read_words(block, offset, ENTRY_WORDS)
        job_id = words[0]
        if job_id in ("", 0, None):
            return None
        if type(job_id) is int:
            job_id = f"{job_id:04d}"
        return {
            "entry": index,
            "id": job_id,
            "pages": words[1],
            "first": words[2],
            "state": words[3],
            "codeseg": words[4],
            "codelen": words[5],
            "dataseg": words[6],
            "datacnt": words[7],
        }

    def write_entry(self, index, entry):
        self._validate_index(index)
        job_id = entry.get("id", 0)
        values = [
            job_id,
            int(entry.get("pages", 0)),
            int(entry.get("first", 0)),
            entry.get("state", STATE_DISK),
            int(entry.get("codeseg", 0)),
            int(entry.get("codelen", 0)),
            int(entry.get("dataseg", 0)),
            int(entry.get("datacnt", 0)),
        ]
        block = CATALOG_START + index // 2
        offset = (index % 2) * ENTRY_WORDS
        self._write_words(block, offset, values)

    def clear_entry(self, index):
        self.write_entry(index, {
            "id": 0, "pages": 0, "first": 0, "state": 0,
            "codeseg": 0, "codelen": 0, "dataseg": 0, "datacnt": 0,
        })

    def set_state(self, index, state):
        if state not in (STATE_DISK, STATE_LOAD):
            raise ValueError(f"Neteisinga uzduoties busena: {state}")
        entry = self.read_entry(index)
        if entry is None:
            raise ValueError(f"Nera katalogo iraso {index}")
        entry["state"] = state
        self.write_entry(index, entry)

    def read_chain(self, first, pages):
        self._validate_block(first)
        chain = []
        block = first
        seen = set()
        while block != -1:
            if block in seen or not DATA_START <= block < DISK_BLOCKS:
                raise ValueError("Sugadinta FAT grandine")
            seen.add(block)
            chain.append(block)
            block = self.fat_get(block)
            if len(chain) > pages:
                raise ValueError("FAT grandine ilgesne uz PAGES")
        if len(chain) != pages:
            raise ValueError(f"FAT grandine turi {len(chain)} blokus, tiketasi {pages}")
        return chain

    @staticmethod
    def _images(job):
        images = [[0] * PAGE_SIZE for _ in range(job.pages)]
        for k, word in enumerate(job.data_words):
            va = job.data_addr + k
            page, offset = divmod(va, PAGE_SIZE)
            if 0 <= page < job.pages:
                images[page][offset] = word
        for k, instruction in enumerate(job.code):
            va = job.code_addr + k
            page, offset = divmod(va, PAGE_SIZE)
            if 0 <= page < job.pages:
                images[page][offset] = instruction
        return images

    def write_job(self, entry_index, job, blocks):
        self._validate_index(entry_index)
        if len(blocks) != job.pages:
            raise ValueError("Neteisingas disko bloku skaicius")
        for block in blocks:
            self._validate_block(block)
        images = self._images(job)
        try:
            for image, block in zip(images, blocks):
                self._write_block(block, image, buffer=SUP_PAGE_BUFFER)
            for position, block in enumerate(blocks):
                following = blocks[position + 1] if position + 1 < len(blocks) else -1
                self.fat_set(block, following)
            self.write_entry(entry_index, {
                "id": job.job_id,
                "pages": job.pages,
                "first": blocks[0],
                "state": STATE_DISK,
                "codeseg": job.code_addr,
                "codelen": len(job.code),
                "dataseg": job.data_addr,
                "datacnt": len(job.data_words),
            })
        except Exception:
            self.clear_entry(entry_index)
            for block in blocks:
                self.fat_set(block, 0)
            raise
        job.disk_blocks = list(blocks)
        return self.read_entry(entry_index)

    def read_job(self, entry_index):
        entry = self.read_entry(entry_index)
        if entry is None:
            return None
        blocks = self.read_chain(entry["first"], entry["pages"])
        entry["blocks"] = blocks
        return entry

    def delete_job(self, entry_index, blocks):
        self._validate_index(entry_index)
        for block in blocks:
            self._validate_block(block)
            self._write_block(block, [0] * PAGE_SIZE, buffer=SUP_PAGE_BUFFER)
            self.fat_set(block, 0)
        self.clear_entry(entry_index)

    def catalog_rows(self):
        rows = []
        for index in range(CATALOG_ENTRIES):
            entry = self._read_entry_direct(index)
            if entry is None:
                rows.append((index, "-", "-", "-", "-", "-"))
            else:
                rows.append((index, entry["id"], entry["pages"], entry["first"],
                             entry["state"], entry["codelen"]))
        return rows

    def _read_entry_direct(self, index):
        block = CATALOG_START + index // 2
        offset = (index % 2) * ENTRY_WORDS
        words = self._rm.disk[block][offset:offset + ENTRY_WORDS]
        job_id = words[0]
        if job_id in ("", 0, None):
            return None
        if type(job_id) is int:
            job_id = f"{job_id:04d}"
        return {"entry": index, "id": job_id, "pages": words[1], "first": words[2],
                "state": words[3], "codeseg": words[4], "codelen": words[5],
                "dataseg": words[6], "datacnt": words[7]}

    def fat_values(self):
        return [word for block in range(FAT_BLOCKS)
                for word in self._rm.disk[FAT_START + block]]

    def disk_rows(self):
        rows = []
        for block in range(DISK_BLOCKS):
            words = self._rm.disk[block]
            if block < DATA_START:
                area = "FAT" if block < CATALOG_START else "KATALOGAS"
            else:
                area = "DUOMENYS"
            rows.append((block, area, " ".join(str(w) for w in words)))
        return rows
