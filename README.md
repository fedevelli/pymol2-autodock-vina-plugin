# PyMOL AutoDock / Vina Plugin (PyQt & Vina 1.2+ Edition)

**Version:** `2.3.0_pyqt_vina12`  
**Adapted & Modernized by:** **Federico Iacovelli**  
**Original Plugin by:** **Daniel Seeliger** (2009–2015) — *J. Comput.-Aided Mol. Des.* 24:417–422 (2010)  
**License:** GNU Lesser General Public License v2.1 or later (LGPL-2.1+)

---

## 1. Overview

This repository provides a modernized, drop-in single-file PyMOL plugin ([`autodock.py`](autodock.py)) originally created by **Daniel Seeliger** and adapted by **Federico Iacovelli** for full compatibility with:

- **Python 3** (tested on Python `3.10` and `3.13`)
- **PyMOL 2.x and 3.x** (tested on PyMOL `3.1.6.1`) via PyMOL's native `pymol.Qt` abstraction layer (PyQt5 / PyQt6 / PySide2 / PySide6)
- **AutoDock Vina 1.1.2 and 1.2.x** (including `vinardo` and `ad4` scoring functions, live log streaming, and removal of deprecated `--log` / `log =` options)
- **AutoDock 4 / AutoGrid 4**
- **ADFRsuite 1.0** and **MGLTools 1.5.x** (`AutoDockTools/Utilities24` scripts) on Windows, macOS, and Linux

---

## 2. Technical Report: Architecture & Key Changes

### 2.1 Migration from Python 2 & Tkinter/Pmw to Python 3 & PyQt
The original plugin (v2.2.0, 2015) targeted Python 2.7 and legacy `Tkinter`/`Pmw` megawidgets, which caused syntax errors, `StringVar()` initialization failures before root creation, `Pmw.NoteBook` crashes on filenames containing underscores (`_`), and visual glitches under PyMOL 2/3's Qt GUI.

Key engineering updates implemented in [`autodock.py`](autodock.py):
- **Pure `pymol.Qt` UI (`Autodock(QtWidgets.QDialog)`)**: completely removed `Tkinter` and `Pmw` dependencies. Uses `pymol.Qt` (`QtCore`, `QtGui`, `QtWidgets`) with Qt5/Qt6 enum compatibility constants (`_ALIGN_LEFT`, `_ALIGN_CENTER`, `_KEY_RETURN`, `_SELECT_ROWS`, etc.) and `QLocale.c()` on all numeric spinboxes so decimal points (`.`) are preserved regardless of OS locale.
- **Isolated Self-Contained Styling**: opens as a top-level modeless dialog (`parent=None`, `WA_QuitOnClose=False`) with a dedicated dark stylesheet (`#ADPluginDialog`), preventing PyMOL's internal main-window QSS (`pymol_gui_rework.sty`) from overriding button borders, radio indicators, group boxes, and labels.
- **Modern Plugin Registration**: registers through `pymol.plugins.addmenuitemqt('Autodock/Vina', run_plugin_gui)` (with fallback to `app.menuBar.addmenuitem`) and exposes `__init_plugin__` and `__author__`/`__version__` metadata for PyMOL's Plugin Manager.
- **Python 3 Standard Library & Data Handling**:
  - Replaced Python 2 constructs (`print >>fp`, `has_key`, `xrange`, `apply`, `cmp` sorting, `os.error` tuple indexing, `next()` iterator protocol).
  - Replaced `from numpy import *` with `from numpy import average` to avoid shadowing built-in functions.
  - Added UTF-8 safe decoding in `getstatusoutput()` and file I/O (`encoding='utf-8', errors='replace'`), safe backup rotation using `os.path.dirname` + `os.replace`, and integer division (`// 2`) in `ADGridMap.read()`.

### 2.2 AutoDock Vina 1.2+ Execution & Output Parsing
- **Removed Deprecated `log = ...` Config Entry**: AutoDock Vina 1.2.x removed the `--log` / `log =` option (`unrecognised option '--log'`). Configuration files (`*.vina_config.txt`) now omit `log = ...`.
- **Live Subprocess Log Streaming (`Thread_run`)**: executes Vina (and AutoDock4/AutoGrid4) with `subprocess.Popen(..., stdout=subprocess.PIPE, stderr=subprocess.STDOUT)` and `CREATE_NO_WINDOW` on Windows, streaming output line-by-line via a thread-safe `Lock` + `QTimer` into both `<ligand>.vina.log` and the **Docking -> Log** panel, and automatically populating the output `.docked.pdbqt` path in **View Poses** upon success.
- **Vina 1.2+ Controls & Result Parsing**:
  - Added **Exhaustiveness** (`1–256`, default `8`) and **Vina Scoring** (`vina`, `vinardo`, `ad4`) selectors in the **Docking** tab.
  - Updated `ADModel` regex (`_VINA_REMARK_RE`) to parse `REMARK VINA RESULT:`, `REMARK VINARDO RESULT:`, and `REMARK AD4 RESULT:`, added fallback parsing for single-pose PDBQT files without `MODEL`/`ENDMDL`, and sanitized PyMOL object names (`_sanitize_pymol_name`).

### 2.3 ADFRsuite / MGLTools & Cross-Platform Path Handling
- **Automatic Python 2 Interpreter Discovery (`_find_mgltools_python`)**: walks up from the configured `AutoDockTools/Utilities24` path to locate the bundled interpreter (`python.exe` on Windows, `bin/pythonsh` / `bin/python2.7` on Unix) or honors `ADPLUGIN_PYTHON`.
- **Subprocess Environment Isolation (`_build_subproc_env`)**: strips PyMOL's `PYTHONHOME`, `PYTHONPATH`, and `PYTHONUTF8` when launching an external Python interpreter and prepends its directory to `PATH`, preventing DLL/stdlib conflicts on Windows.
- **Safe Argument Lists & Working Directory Handling**: passes argument lists (`shell=False`) so paths containing spaces (e.g., `C:\Program Files (x86)\...`) work cleanly. `prepare_ligand4.py` is executed in the ligand file's directory using `-l <basename>` to prevent `MolKit.Read` path failures.
- **Built-in PDBQT-to-PDB Fallback (`_convert_pdbqt_to_pdb`)**: allows **Receptor -> Load** to load `.pdbqt` receptors even when using **ADFRsuite 1.0** (which does not ship `pdbqt_to_pdb.py`).
- **Non-Destructive Ligand Directory Import (`import_ligands`)**: clicking **Ligands -> Import** scans `.pdb`, `.mol2`, and `.pdbqt` files into **Ligand List** only, without automatically converting or populating **Prepared Ligands** / **Docking -> Ligands** until the user clicks **Generate Ligand ->** or **Generate All**.
- **Writable Config Directory Fallback**: stores `pymol_autodock_plugin.conf` in `<PYMOL_PATH or HOME>/.ADplugin`, automatically falling back to `os.path.expanduser('~')/.ADplugin` if `PYMOL_PATH`/`HOME` is unset or read-only.

---

## 3. Compatibility & Requirements

| Component | Supported Versions | Notes |
| :--- | :--- | :--- |
| **PyMOL** | 2.x, 3.x (tested on 3.1.6.1) | Uses `pymol.Qt` (PyQt5 / PyQt6 / PySide2 / PySide6) |
| **Python** | 3.7 – 3.13+ (tested on 3.10.18, 3.13.5) | Embedded inside PyMOL |
| **AutoDock Vina** | 1.1.2, 1.2.x (1.2.0 – 1.2.7+) | `vinardo` / `ad4` scoring requires Vina 1.2+ |
| **AutoDock / AutoGrid** | AutoDock 4.2.x / AutoGrid 4.2.x | Optional (only required for AD4 grid/docking runs) |
| **Preparation Scripts** | ADFRsuite 1.0 or MGLTools 1.5.x | Needed to convert `.pdb`/`.mol2` to `.pdbqt` |
| **OS** | Windows, Linux, macOS | Tested on Windows 10/11 |

---

## 4. Installation Instructions

### Step 1: Download the Plugin
1. Download `autodock.py` directly (use **Raw** download on GitHub — do **not** save the HTML webpage via browser *Save Page As...*):
   ```bash
   git clone https://github.com/<your-username>/<your-repo>.git
   ```
   Or download `autodock.py` from the repository's **Raw** link / Releases page.

### Step 2: Install in PyMOL
1. Open **PyMOL**.
2. Go to the top menu: **Plugin -> Plugin Manager**.
3. Switch to the **Install New Plugin** tab.
4. Under **Install from local file**, click **Choose file...** and select `autodock.py`.
5. Confirm installation (select the user plugin directory or PyMOL startup directory when prompted).
6. **Restart PyMOL** completely.
7. Launch the plugin from **Plugin -> Autodock/Vina**.

> **Upgrading from an older version?**  
> If an earlier version of `autodock.py` was already installed, reinstall the new `autodock.py` via **Plugin Manager** (or overwrite the existing copy inside your PyMOL `pmg_tk/startup/` or user plugin directory) and restart PyMOL.

### Step 3: Install External Docking Tools (Prerequisites)
- **AutoDock Vina**: download Vina 1.2.x (or 1.1.2) from [ccsb-scripps/AutoDock-Vina](https://github.com/ccsb-scripps/AutoDock-Vina/releases) or install via conda (`conda install -c conda-forge vina`).
- **Ligand/Receptor Preparation (`Utilities24`)**: install **ADFRsuite 1.0** or **MGLTools 1.5.7** (note: `prepare_flexreceptor4.py`, `prepare_gpf4.py`, and `prepare_dpf4.py` are provided by MGLTools; ADFRsuite includes `prepare_receptor4.py` and `prepare_ligand4.py`).
- *(Optional)* **AutoDock 4 / AutoGrid 4**: download `autodock4` and `autogrid4` binaries if you plan to run AutoDock4 docking or visualize `.map` grid files.

---

## 5. First-Time Configuration

Open **Plugin -> Autodock/Vina** and configure the **Configuration** tab:

1. **AutoDockTools**: select the `Utilities24` folder, for example:
   - Windows (ADFRsuite): `C:/Program Files (x86)/ADFRsuite-1.0/Lib/site-packages/AutoDockTools/Utilities24`
   - Windows (MGLTools): `C:/Program Files (x86)/MGLTools-1.5.7/Lib/site-packages/AutoDockTools/Utilities24`
   - Linux/macOS: `/path/to/mgltools/MGLToolsPckgs/AutoDockTools/Utilities24`
2. **vina executable**: select `vina.exe` (Windows) or `vina` (Linux/macOS).
3. *(Optional)* **autogrid4 executable** / **autodock4 executable**: select binaries if using AutoDock 4.
4. **Working Directory**: choose a writable folder for generated `.pdb`, `.pdbqt`, `.vina_config.txt`, `.vina.log`, and `.docked.pdbqt` files.
5. Click **Save Plugin Configuration File** to persist settings to `~/.ADplugin/pymol_autodock_plugin.conf`.

### Optional Environment Variables
| Variable | Purpose |
| :--- | :--- |
| `ADPLUGIN_PYTHON` | Explicit path to the Python interpreter used for `Utilities24` scripts |
| `ADPLUGIN_PATH` | Override `PATH` for plugin subprocesses |
| `ADPLUGIN_PYTHONHOME` / `ADPLUGIN_PYTHONPATH` | Override `PYTHONHOME` / `PYTHONPATH` for plugin subprocesses |
| `ADPLUGIN_FONT` | Log/status monospace font and size (e.g., `"Consolas 10"` or `"Courier 11"`) |
| `ADPLUGIN_NO_OUTPUT_REDIRECT` | If set, disables live output streaming to the UI log panel |

---

## 6. Typical Docking Workflow

1. **Load Structure** in PyMOL (e.g., `fetch 1OKC` or open a local `.pdb` file).
2. **Grid Settings**: select the binding site or reference ligand in `Selection:` (or enter `X/Y/Z` coordinates), adjust spacing and grid points, and click **Show Box** to preview the search box in PyMOL.
3. **Receptor**: select your receptor object/selection and click **Generate Receptor ->** (or load a pre-prepared `.pdbqt` via **Receptor -> Load**). Optionally define flexible residues.
4. **Ligands**: click a PyMOL selection in the left list (or select a folder and click **Import**), then click **Generate Ligand ->** (or **Generate All**) to prepare `.pdbqt` ligands.
5. **Docking**: choose receptor, ligand (or `All`), `# Poses`, `Exhaustiveness`, and `Vina Scoring`, then click **Run Vina** (or **Run AutoGrid** followed by **Run AutoDock**).
6. **Analysis**:
   - **View Poses**: load `.docked.pdbqt` or `.dlg` results and inspect individual poses in PyMOL.
   - **Score/Rank**: view ranked binding affinities (kcal/mol) and export tables as `.dat`, `.csv`, or multi-model `.pdb`.
   - **Grid Maps**: load AutoGrid `.map` files and display `isosurface` / `isomesh` contours.

---

## 7. Credits & License

- **Original AutoDock/Vina Plugin**: Copyright (C) 2009–2015 **Daniel Seeliger** (`dseelig@gwdg.de`).  
  Reference: Seeliger, D., de Groot, B. L. *Ligand docking and binding site analysis with PyMOL and Autodock/Vina.* J. Comput.-Aided Mol. Des. **24**, 417–422 (2010).
- **PyQt / Python 3 / PyMOL 2–3 / Vina 1.2+ Adaptation**: **Federico Iacovelli**.
- Distributed under the terms of the **GNU Lesser General Public License (LGPL v2.1+)**, preserving all original copyright notices.
