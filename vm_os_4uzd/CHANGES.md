# CHANGES – kas pridėta nuo pradinės versijos

Šis failas aprašo pakeitimus, padarytus realizuojant visą laboratorinio darbo projektą.
Pradinė versija buvo supaprastintas tiesioginio valdymo modelis (`ControlProgram`),
o dabartinė pagrindinė OS – pilna procesinė MOS su branduoliu, resursais ir FAT failų sistema.
**PDF ataskaita (`Lab_2_1_ataskaita.pdf`) nekeista.**

## 1. Santrauka

| Sritis | Pradinė versija | Dabartinė versija |
|---|---|---|
| OS modelis | `ControlProgram` tiesioginis valdymas | procesai + resursai + branduolio primityvai |
| Procesai | nebuvo procesų abstrakcijos | 10 procesų rūšių, 15 resursų, prioritetinis planuotojas |
| Diskas | blokų masyvas be failų sistemos | FAT 0–7, katalogas 8–15, duomenys 16–127, STATE=DISK/LOAD |
| Paketas | visas tekstas parse'inamas iš karto | ReadFromFlash skaido į `$JOB … $END`, JCL tikrina po fragmentą |
| Vykdymas | `VM_step` ciklas | vienas branduolio primityvas = vienas Step; VM komanda – `vm_run` primityvas |
| GUI | registrai, žurnalas, VM/RM atmintis | procesų/resursų lentelės, žurnalas, VM/RM atmintis, katalogas, FAT, spausdintuvas |
| CLI | senos `ControlProgram` komandos | naujos proceso modelio komandos |
| Testai | 49 (47 emuliatoriaus + 2 GUI) | 70 (47 emuliatoriaus + 21 MOS + 2 GUI) |
| Dokumentacija | README apie pradinę versiją | README papildytas 8 skyriumi, pridėtas CHANGES.md |

## 2. Nauji failai

### `vm_os_new/kernel.py`
- `Call` – proceso programos kreipinys į branduolio primityvą.
- `Process` – ID, vardas, prioritetas, būsena, tėvas/vaikai, sukurti resursai, turimi elementai,
  perduoti elementai, laukiamas resursas, primityvo rezultatas, generatorinė aplinka.
- `Resource` – statinis/dinaminis, laisvi elementai, laukiančių procesų eilė, atsitiktinė
  arba FIFO atranka, pranešimų gavėjo filtravimas.
- `Kernel` – visi proceso primityvai (kurti, naikinti, stabdyti, aktyvuoti, atiduoti procesorių),
  resurso primityvai (kurti, naikinti, prašyti, atlaisvinti), netrukdantis `try_request`,
  `disown`, `vm_run`, `format_disk`; paskirstytojas; prioritetinis planuotojas;
  VM konteksto įkėlimas/išsaugojimas; procesų ir resursų lentelės.

### `vm_os_new/mos.py`
- `MOS` klasė, sujungianti branduolį, RM, VM ir disko katalogą.
- 10 procesų programų:
  - StartStop (99),
  - Interrupt (90),
  - JobGovernor (80),
  - Loader (75),
  - PrintLine (70),
  - MainProc (65),
  - JCL (55),
  - ReadFromFlash (50),
  - JobToDisk (10),
  - VirtualMachine (10).
- 15 resursų:
  - statiniai: Vartotojo atmintis (64), Išorinė atmintis (112), Disko katalogo įrašas (16),
    Kanalo įrenginys (1);
  - dinaminiai: MOS pabaiga, Prijungta flash atmintinė, Užduotis supervizorinėje atmintyje,
    Patikrinta užduotis, Užduotis diske, Pakrovimo paketas, Iš Loader, Pertraukimas,
    Iš Interrupt, Eilutė atmintyje, Neegzistuojantis.
- Užduoties kelias: flash → ReadFromFlash → JCL → JobToDisk → MainProc → JobGovernor
  → Loader → VirtualMachine → Interrupt → JobGovernor → PrintLine.
- Atminties trūkumas: JobGovernor blokuojasi vienu prašymu `PAGES+1`, užduotis lieka
  diske, o paskirstytojas ją atblokuoja, kai atsilaisvina blokai.
- JobGovernor aptarnauja TIMER, GD, PD, FORK, HALT, PI ir KILL; GD/PD puslapį nuskaito
  iš komandos operando; GD saugo programos kodą nuo perrašymo; FORK sukuria vaiką 9001–9999.
- Baigta VM išsaugoma kaip paskutinė atminties kopija; resursai grąžinami; JobGovernor
  laukia „Neegzistuojantis“ ir yra naikinamas MainProc.
- Operatoriaus komandos: flash prijungimas, KILL, MOS pabaiga, kvanto keitimas,
  flash blokų pridėjimas.

### `vm_os_new/disk_catalog.py`
- Disko formatavimas: blokai 0–15 išvalomi ir pašalinami iš laisvų blokų.
- FAT: blokai 0–7, po vieną žodį 128 blokams; `-1` – grandinės pabaiga, `0` – laisvas.
- Katalogas: blokai 8–15, 16 įrašų po 8 žodžius (ID, PAGES, FIRST, STATE, CODESEG,
  CODELEN, DATASEG, DATACNT).
- Duomenys: blokai 16–127.
- `write_job`, `read_entry`, `read_chain`, `delete_job`, `set_state`, `catalog_rows`,
  `fat_values`, `disk_rows`.
- Failo/FAT keitimas vyksta per kanalo įrenginį SUPERVISOR režimu; katalogui/FAT naudojamas
  supervizorinės atminties buferis 1, puslapiams – buferis 0.

### `tests/test_mos.py`
21 naujas testas:
- paleidimas: visi resursai/procesai, kanalo teisės, netęstinis blokų išdėstymas;
- paketas: sėkmingas vykdymas, sintaksės klaida, pasikartojantis ID, atminties eilė;
- PI=1, PI=4, PI=5;
- FORK: tėvas/vaikas, kopijuota atmintis, GD per flash, FORK be atminties, GD į kodą;
- Round Robin, KILL;
- FAT/katalogo roundtrip, katalogo įrašai diske, VM atminties kopija;
- `split_package` fragmentai.

### `vm_os_new/programs/paketas_demo.txt`
Keturi faktorialai (1000–1003) ir FORK užduotis (2000). Demonstruoja multiprogramiškumą,
JCL/JobToDisk/MainProc/JobGovernor grandinę, FORK ir spausdintuvą.

### `vm_os_new/programs/paketas_memory.txt`
Penkios užduotys po PAGES=15 (kiekviena užima 16 blokų). Į 64 blokus telpa keturios VM,
penktoji lieka diske ir įkeliama, kai atsilaisvina atmintis.

### `vm_os_new/programs/paketas_kill.txt`
Amžinas ciklas 0777 – operatoriaus KILL demonstracija.

### `CHANGES.md`
Šis failas.

## 3. Pakeisti failai

### `vm_os_new/real_machine.py`
- Pridėtas antras supervizorinės atminties blokas:
  - blokas 0 – JobToDisk puslapiams ir PrintLine/spausdintuvui;
  - blokas 1 – katalogo ir FAT buferiui.
- Kiti RM parametrai nepakeisti: 64 naudotojo blokai, 128 disko blokai, registrai,
  kanalas, flash, spausdintuvas.

### `vm_os_new/virtual_machine.py`
- Pridėtas `TIMER_QUANTUM` importas ir `ti` laukas VM deskriptoriuje.
- `load_to_rm` įkelia `ti`, `save_from_rm` išsaugo `ti`.
- Tai leidžia kiekvienai VM turėti savo kvantą ir teisingai jį išsaugoti per konteksto
  perjungimą. Seni `ControlProgram` testai išlieka suderinami.

### `vm_os_new/loader.py`
- Pridėtas `split_package(text)`, kuris padalija flash turinį į `$JOB … $END` fragmentus.
- Tekstas už užduoties ribų taip pat grąžinamas kaip fragmentas, kad JCL praneštų klaidą.
- `parse_package` patikrinimai nepakeisti.

### `vm_os_new/gui.py`
- Perrašyta naujam procesiniam branduoliui.
- Rodo:
  - procesų lentelę (ID, vardas, prioritetas, būsena, laukiamas resursas, vaikai,
    sukurti resursai, turimi elementai) ir aktyvų procesą;
  - resursų lentelę (tipas, laisvi, talpa, laukiantys procesai);
  - branduolio žurnalą;
  - VM atmintį (VP→RB ir žodžiai), RM atmintį (savininkai), katalogą ir FAT;
  - spausdintuvą.
- Valdymas: Load paketas, Step, Run/Pause, Flash+, Kill VM, kvanto keitimas, MOS pabaiga.
- Sistema paleidžiama automatiškai (StartStop sukuria resursus ir procesus).

### `vm_os_new/cli.py`
- Perrašyta naujam modeliui.
- Komandos: `load`, `step`, `run`, `procs`, `res`, `vms`, `vm`, `regs`, `pt`, `rm`,
  `rmall`, `disk`, `printer`, `kill`, `timer`, `flash_add`, `flash_file`, `log`,
  `shutdown`, `help`, `quit`.
- `run` sustoja, kai nebeliko parengtų procesų, ir pristabdomas Ctrl+C.

### `tests/test_emulator.py`
- Paketo katalogas pakeistas iš `vm_os` į `vm_os_new`, kad testai veiktų dabartiniame
  projekto kataloge.
- Testų turinys nekeistas – tai senojo `ControlProgram` ir RM/VM regresija.

### `tests/test_gui.py`
- Perrašytas naujai GUI: tikrinama, kad paleidus sistemą procesų lentelėje yra 8 procesai,
  resursų – 15, kataloge – 16 įrašų, RM – 64 blokai; įkėlus paketą ir palaukus HALT,
  spausdintuve atsiranda rezultatas, o VM yra sąraše.

### `README.md`
- Išsaugotas originalus išsamus pradinės versijos aprašymas.
- Pridėtas įžanginis naujos versijos paaiškinimas ir 8 skyrius
  „Papildymas: pilna procesinė MOS realizacija“.
- Nuoroda į šį `CHANGES.md`.
- PDF ataskaita nekeista.

## 4. Ką galima parodyti atsiskaityme

1. **Procesų lentelę ir būsenas** – po Step matosi, kaip StartStop kuria resursus/procesus,
   kaip procesai blokuojasi ir atsiblokuoja.
2. **Prioritetinį planuotoją** – JobGovernor (80) aptarnauja VM (10) pertraukimus,
   Interrupt (90) eina pirmas, JobToDisk (10) po kiekvienos užduoties atiduoda procesorių.
3. **Resursų paskirstytoją** – atminties eilė su `paketas_memory.txt`: 4 VM telpa, 5-oji
   laukia diske; kai VM baigia, ji įkeliama automatiškai.
4. **FAT ir katalogą** – po Load paketo kataloge matomi ID, PAGES, FIRST, STATE=DISK;
   įkėlus VM, įrašas išvalomas, o blokai grąžinami.
5. **FORK** – `paketas_demo.txt` arba `prog3_fork_io.txt`: tėvas gauna AX=9001, vaikas AX=0,
   abi VM turi savo puslapių lenteles ir atmintį.
6. **GD/PD per kanalą** – `Flash+` blokas, tada GD perskaito flash, PD atspausdina puslapį.
7. **PI** – 13! duoda PI=4; `prog5_pi_demo.txt` – PI=5; GD į kodo puslapį – PI=3.
8. **KILL** – `paketas_kill.txt` amžinas ciklas nutraukiamas operatoriaus KILL.
9. **MOS pabaigą** – StartStop sunaikina visus procesus ir resursus.
10. **Testus** – 70 testų, įskaitant GUI ir procesinį modelį.

## 5. Sąmoningi sprendimai ir nukrypimai

- **`vm_run` primityvas:** kiekviena VM komanda vykdoma kaip atskiras branduolio primityvas,
  kad Step režime būtų matoma kiekviena komanda, o ne tik pertraukimai. Tai atitinka
  reikalavimą demonstruoti žingsnius per branduolio primityvus.
- **FAT paliktas:** projektas realizuotas pagal ataskaitą, įskaitant FAT ir katalogą.
  Jei ataskaitoje FAT dalis bus šalinama, `disk_catalog.py` galima supaprastinti
  nekeičiant procesų modelio.
- **`control_program.py` paliktas:** tai senas tiesioginio valdymo variklis, naudojamas
  47 emuliatoriaus regresiniams testams. Pagrindinė OS yra `kernel.py` + `mos.py`;
  GUI ir CLI jos nebekviečia.
- **Pranešimų turinys:** kai kurie resursų pranešimai turi papildomų laukų (pvz., job_id,
  klaidos tekstas), reikalingų GUI ir diagnostikai. Projekto esmė ir procesų/resursų
  modelis nekeisti.
- **Ataskaita nekeista:** PDF paliktas toks, koks buvo. README papildytas tik nauja
  informacija, o pradinė dalis išsaugota.

## 6. Patikros rezultatai

- `python -B -m unittest discover -s tests -v` → **70 testų, OK** (su pilnu Python ir tkinter).
- `pyflakes` visiems `vm_os_new/*.py` ir `tests/*.py` – jokių pranešimų.
- Realiai paleisti:
  - `paketas_demo.txt` – 5!–8! = 120, 720, 5040, 40320; FORK vaikas 9001;
  - `paketas_memory.txt` – visos 5 VM įvykdytos, atmintis ir diskas atlaisvinti;
  - `paketas_kill.txt` – KILL nutraukė 0777, resursai grąžinti;
  - CLI `load` → `run` → `printer` – rezultatas ir OS pranešimas.
