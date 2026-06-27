# Nitro Control

Control complet al ventilatoarelor și termicii pentru **Acer Nitro AN515-57** pe **Ubuntu**, cu **curbă automată pe temperatură** și o aplicație grafică simplă.

Setezi o curbă (ex. la 60°C → 50%, la 80°C → 100%), închizi aplicația, dai reboot — un daemon din fundal reglează singur fanii după temperatură. Nimic manual.

Construit peste driverul kernel [Linuwu-Sense](https://github.com/PXDiv/Div-Linuwu-Sense), cu daemon și GUI proprii în Python (fără dependențe grele).

---

## Ce face

- **Curbă automată pe temperatură** — definești puncte (temperatură → viteză), iar daemon-ul interpolează și reglează fanii live, după cea mai mare temperatură dintre CPU și GPU
- **Editor de curbă vizual** — tragi punctele cu mouse-ul, dublu-click șterge un punct
- **Gauge-uri circulare animate** pentru temperaturile CPU / GPU
- **Trei moduri**: Auto (BIOS) · Manual (slidere) · Curbă (automat)
- **Profil termic**: Quiet / Balanced / Performance / Turbo (cât suportă firmware-ul)
- **Opțiuni sistem**: limită încărcare baterie (80%), încărcare USB cu laptopul oprit, LCD Override, animație+sunet la pornire
- **Persistență totală** — totul se păstrează după închidere și după reboot

---

## Cum funcționează (arhitectură)

```
┌─────────────────┐     scrie      ┌──────────────────────┐
│  Aplicația GUI  │ ─────────────▶ │ /etc/nitro-control/  │
│ (user normal)   │   config.json  │     config.json      │
└─────────────────┘                └──────────┬───────────┘
                                               │ citește la fiecare 2s
                                               ▼
                                    ┌──────────────────────┐   scrie   ┌──────────┐
                                    │  nitro_daemon (root) │ ────────▶ │ fan_speed│
                                    │  systemd, la boot    │           │  (sysfs) │
                                    └──────────────────────┘           └──────────┘
```

Daemon-ul e singurul care scrie viteza ventilatoarelor. Aplicația doar editează configurația — de aceea totul persistă automat, fără scripturi de pornire.

---

## Cerințe

- Acer Nitro **AN515-57** (sau alt Nitro/Predator suportat de Linuwu-Sense)
- Ubuntu (testat pe 22.04 / 24.04) cu acces sudo
- Conexiune la internet la prima instalare (compilează driverul)

---

## Instalare

```bash
git clone https://github.com/<user>/nitro-control.git
cd nitro-control
chmod +x install.sh
sudo ./install.sh
```

Atât. Scriptul face tot cap-coadă: dependințe → driver → boot → daemon → aplicație.

După instalare, deschide **Nitro Control** din meniul de aplicații.

> **După un reset / reinstalare de sistem:** clonezi din nou repo-ul și rulezi `sudo ./install.sh`. Gata, ai totul înapoi.

---

## Utilizare

### Curbă pe temperatură (recomandat)
1. În aplicație, alege modul **Curbă**.
2. Trage punctele pe grafic: axa X = temperatură (°C), axa Y = viteză (%).
3. Adaugă puncte cu **+ Punct**, șterge cu **dublu-click** pe un punct.
4. Markerul live îți arată unde te afli pe curbă în timp real.

Daemon-ul aplică automat: sub primul punct păstrează acea viteză, peste ultimul la fel, între ele interpolează liniar.

### Celelalte moduri
| Mod | Ce face |
|---|---|
| **Auto** | BIOS-ul gestionează fanii |
| **Manual** | Slidere fixe CPU / GPU + buton Max |
| **Curbă** | Reglare automată după temperatură |

Temperatura CPU se colorează: **verde** sub 60°C, **galben** 60–80°C, **roșu** peste 80°C.

---

## Configurare manuală (opțional)

Curba și modul se țin în `/etc/nitro-control/config.json`. O poți edita direct:

```json
{
  "mode": "curve",
  "manual": { "cpu": 50, "gpu": 50 },
  "curve": [
    { "temp": 50, "speed": 0 },
    { "temp": 60, "speed": 40 },
    { "temp": 70, "speed": 65 },
    { "temp": 80, "speed": 85 },
    { "temp": 90, "speed": 100 }
  ],
  "poll": 2
}
```

`poll` = secunde între citiri. Daemon-ul preia modificările automat, fără restart.

---

## Dezinstalare

```bash
sudo ./uninstall.sh
```

Elimină driverul, daemon-ul, configurarea și aplicația, revenind la `acer_wmi` standard.

---

## Depanare

**Compilarea driverului eșuează** → lipsesc headerele de kernel: `sudo apt install linux-headers-$(uname -r)`, apoi din nou `sudo ./install.sh`.

**Aplicația zice „Driver neîncărcat"** → `lsmod | grep linuwu`; dacă lipsește: `sudo modprobe linuwu_sense nitro_v4=1`.

**Curba nu reglează fanii** → verifică daemon-ul: `systemctl status nitro-curve.service` și `journalctl -u nitro-curve -n 30`.

**Nu apare RPM-ul real** → pe unele unități AN515-57 driverul nu expune turația; aplicația afișează viteza aplicată (%). Temperaturile rămân reale.

**După update de kernel fanii nu mai răspund** → `sudo ./install.sh` (recompilează driverul).

**Iluminarea tastaturii** → pe modelele single-color (roșu, on/off), driverul preia controlul EC și backlight-ul rămâne stins cât e încărcat. Aprinderea se face prin firmware (tasta Fn), nu prin aplicație.

---

## Structura repo-ului

```
nitro-control/
├── install.sh            # instalare cap-coadă
├── uninstall.sh          # dezinstalare curată
├── nitro_control.py      # aplicația GUI
├── nitro_daemon.py       # daemon-ul (curbă/manual/auto)
├── config.default.json   # configurația implicită
├── systemd/
│   └── nitro-curve.service
└── assets/icon.svg
```

---

## Credite

- Driver kernel: [Linuwu-Sense](https://github.com/0x7375646F/Linuwu-Sense) și fork-ul [Div-Linuwu-Sense (PXDiv)](https://github.com/PXDiv/Div-Linuwu-Sense)
- GUI alternativ: [DAMX — Div Acer Manager Max](https://github.com/PXDiv/Div-Acer-Manager-Max)

## Licență

MIT (aplicație + daemon). Driverul Linuwu-Sense e licențiat GPL-3.0 separat.

> Modificarea controlului termic se face pe propria răspundere. Curba implicită e conservatoare; dacă o cobori mult, monitorizează temperaturile.
