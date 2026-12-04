# Autodock/Vina plugin  Copyright Notice
# ============================
#
# The Autodock/Vina plugin source code is copyrighted, but you can freely use and
# copy it as long as you don't change or remove any of the copyright
# notices.
#
# ----------------------------------------------------------------------
# Autodock/Vina plugin is Copyright (C) 2009 by Daniel Seeliger
#
#                        All Rights Reserved
#
# Permission to use, copy, modify, distribute, and distribute modified
# versions of this software and its documentation for any purpose and
# without fee is hereby granted, provided that the above copyright
# notice appear in all copies and that both the copyright notice and
# this permission notice appear in supporting documentation, and that
# the name of Daniel Seeliger not be used in advertising or publicity
# pertaining to distribution of the software without specific, written
# prior permission.
#
# DANIEL SEELIGER DISCLAIMS ALL WARRANTIES WITH REGARD TO THIS
# SOFTWARE, INCLUDING ALL IMPLIED WARRANTIES OF MERCHANTABILITY AND
# FITNESS.  IN NO EVENT SHALL DANIEL SEELIGER BE LIABLE FOR ANY
# SPECIAL, INDIRECT OR CONSEQUENTIAL DAMAGES OR ANY DAMAGES WHATSOEVER
# RESULTING FROM LOSS OF USE, DATA OR PROFITS, WHETHER IN AN ACTION OF
# CONTRACT, NEGLIGENCE OR OTHER TORTIOUS ACTION, ARISING OUT OF OR IN
# CONNECTION WITH THE USE OR PERFORMANCE OF THIS SOFTWARE.
# ----------------------------------------------------------------------
# Author: Federico Iacovelli (adapted from the original plugin by Daniel Seeliger)
# Version: 2.3.0_pyqt_vina12
# ----------------------------------------------------------------------

"""PyMOL AutoDock/Vina Plugin — adapted for Python 3, PyQt, PyMOL 2/3, and AutoDock Vina 1.2+ by Federico Iacovelli (based on the original plugin by Daniel Seeliger)."""

#================================================================
import datetime
import fnmatch
import math
import os
import platform
import re
import shutil
import subprocess
import sys
from glob import glob
from os import stat
from os.path import abspath
from stat import ST_SIZE
from threading import Lock, Thread
from time import sleep, time

from numpy import average
from pymol import cmd, selector, stored
from pymol.cgo import BEGIN, COLOR, CYLINDER, END, LINEWIDTH, LINE_STRIP, SPHERE, VERTEX, cyl_text
from pymol.Qt import QtCore, QtGui, QtWidgets
from pymol.vfont import plain

__author__ = "Federico Iacovelli (adapted from the original plugin by Daniel Seeliger)"
__version__ = "2.3.0_pyqt_vina12"

#=============================================================================
#
#     QT5 / QT6 COMPATIBILITY CONSTANTS
#

_Qt = QtCore.Qt
_ALIGN_LEFT = getattr(_Qt, 'AlignLeft', None) or _Qt.AlignmentFlag.AlignLeft
_ALIGN_CENTER = getattr(_Qt, 'AlignCenter', None) or _Qt.AlignmentFlag.AlignCenter
_KEY_RETURN = getattr(_Qt, 'Key_Return', None) or _Qt.Key.Key_Return
_KEY_ENTER = getattr(_Qt, 'Key_Enter', None) or _Qt.Key.Key_Enter
_WA_QUIT_ON_CLOSE = getattr(_Qt, 'WA_QuitOnClose', None) or _Qt.WidgetAttribute.WA_QuitOnClose
_MATCH_EXACTLY = getattr(_Qt, 'MatchExactly', None) or _Qt.MatchFlag.MatchExactly
_SELECT_ROWS = (
    getattr(QtWidgets.QAbstractItemView, 'SelectRows', None)
    or QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows
)
_SINGLE_SELECTION = (
    getattr(QtWidgets.QAbstractItemView, 'SingleSelection', None)
    or QtWidgets.QAbstractItemView.SelectionMode.SingleSelection
)
_NO_EDIT_TRIGGERS = (
    getattr(QtWidgets.QAbstractItemView, 'NoEditTriggers', None)
    or QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers
)
_RESIZE_STRETCH = (
    getattr(QtWidgets.QHeaderView, 'Stretch', None)
    or QtWidgets.QHeaderView.ResizeMode.Stretch
)
_RESIZE_TO_CONTENTS = (
    getattr(QtWidgets.QHeaderView, 'ResizeToContents', None)
    or QtWidgets.QHeaderView.ResizeMode.ResizeToContents
)
_C_LOCALE = QtCore.QLocale.c()
_CREATE_NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0) if sys.platform.startswith('win') else 0


#=============================================================================
#
#     INITIALISE PLUGIN
#

if 'ADPLUGIN_PATH' in os.environ:
    os.environ['PATH'] = os.environ['ADPLUGIN_PATH']
if 'ADPLUGIN_PYTHONHOME' in os.environ:
    os.environ['PYTHONHOME'] = os.environ['ADPLUGIN_PYTHONHOME']
if 'ADPLUGIN_PYTHONPATH' in os.environ:
    os.environ['PYTHONPATH'] = os.environ['ADPLUGIN_PYTHONPATH']

if 'ADPLUGIN_FONT' in os.environ:
    adplugin_font_list = os.environ['ADPLUGIN_FONT'].split()
    adplugin_font_name = adplugin_font_list[0] if len(adplugin_font_list) >= 1 else "Consolas"
    try:
        adplugin_font_size = int(adplugin_font_list[1]) if len(adplugin_font_list) >= 2 else 10
    except ValueError:
        adplugin_font_size = 10
else:
    adplugin_font_name = "Consolas" if sys.platform.startswith('win') else "Courier"
    adplugin_font_size = 10

if adplugin_font_size < 4 or adplugin_font_size > 36:
    print("'%d' not an acceptable font size, changing to 10" % adplugin_font_size)
    adplugin_font_size = 10
adplugin_font = (adplugin_font_name, adplugin_font_size)


def _build_subproc_env(command=None):
    cur_env = dict(os.environ.copy())
    # If running an external Python interpreter (e.g. MGLTools / ADFRsuite Python 2.7),
    # isolate it from PyMOL's Python 3 environment variables and DLL search path.
    if isinstance(command, (list, tuple)) and command:
        exe = str(command[0])
        exe_dir = os.path.dirname(os.path.abspath(exe)) if os.path.isfile(exe) else ''
        if exe_dir:
            cur_env['PATH'] = exe_dir + os.pathsep + cur_env.get('PATH', '')
        if 'python' in os.path.basename(exe).lower():
            cur_env.pop('PYTHONHOME', None)
            cur_env.pop('PYTHONPATH', None)
            cur_env.pop('PYTHONUTF8', None)
    if 'ADPLUGIN_PATH' in os.environ:
        cur_env['PATH'] = os.environ['ADPLUGIN_PATH']
    if 'ADPLUGIN_PYTHONHOME' in os.environ:
        cur_env['PYTHONHOME'] = os.environ['ADPLUGIN_PYTHONHOME']
    if 'ADPLUGIN_PYTHONPATH' in os.environ:
        cur_env['PYTHONPATH'] = os.environ['ADPLUGIN_PYTHONPATH']
    return cur_env


def _find_mgltools_python(tools_path):
    """Locate MGLTools / ADFRsuite bundled Python interpreter for running Python 2 ADT scripts."""
    if 'ADPLUGIN_PYTHON' in os.environ and os.path.isfile(os.environ['ADPLUGIN_PYTHON']):
        return os.environ['ADPLUGIN_PYTHON']
    if not tools_path:
        return None
    cur = os.path.abspath(tools_path)
    for _ in range(6):
        if sys.platform.startswith('win'):
            for rel in ('python.exe', os.path.join('bin', 'python.exe')):
                cand = os.path.join(cur, rel)
                if os.path.isfile(cand):
                    return cand
        else:
            for rel in (
                os.path.join('bin', 'pythonsh'),
                os.path.join('bin', 'python2.7'),
                os.path.join('bin', 'python'),
            ):
                cand = os.path.join(cur, rel)
                if os.path.isfile(cand):
                    return cand
        parent = os.path.dirname(cur)
        if parent == cur:
            break
        cur = parent
    return None


def _convert_pdbqt_to_pdb(pdbqt_path, pdb_path):
    """Built-in pure-Python PDBQT -> PDB converter (fallback when pdbqt_to_pdb.py is unavailable)."""
    with open(pdbqt_path, 'r', encoding='utf-8', errors='replace') as fin, \
            open(pdb_path, 'w', encoding='utf-8') as fout:
        for line in fin:
            if line.startswith(('ATOM  ', 'HETATM')):
                fout.write(line[:66].rstrip() + '\n')
            elif line.startswith(('TER', 'ENDMDL', 'MODEL')):
                fout.write(line)
        fout.write('END\n')


def getstatusoutput(command, cwd=None):
    """Return (status, output) of executing command in a shell or directly as arg list."""
    cur_env = _build_subproc_env(command)
    sts = 0
    output = ""
    use_shell = isinstance(command, str)
    kwargs = {
        'shell': use_shell,
        'env': cur_env,
        'stderr': subprocess.STDOUT,
        'stdin': subprocess.DEVNULL,
    }
    if cwd and os.path.isdir(cwd):
        kwargs['cwd'] = cwd
    if _CREATE_NO_WINDOW:
        kwargs['creationflags'] = _CREATE_NO_WINDOW
    try:
        raw_output = subprocess.check_output(command, **kwargs)
        output = raw_output.decode('utf-8', errors='replace') if isinstance(raw_output, bytes) else raw_output
    except subprocess.CalledProcessError as e:
        sts = e.returncode if e.returncode else 256
        raw_err = e.output
        if isinstance(raw_err, bytes):
            output = raw_err.decode('utf-8', errors='replace')
        elif raw_err is not None:
            output = str(raw_err)
        print("getstatusoutput failed (rc=%s)" % sts)
        print(output)
    except OSError as e:
        sts = 256
        output = str(e)
        print("getstatusoutput failed")
        print(output)
    return sts, output


def _sanitize_pymol_name(name):
    """Return a PyMOL-safe object name without triggering invalid-character warnings."""
    cleaned = name.replace('::', '_').replace(' ', '_')
    cleaned = re.sub(r'[^A-Za-z0-9_.\-]', '_', cleaned)
    return cleaned or 'pose'


_plugin_dialog = None


def run_plugin_gui(app=None):
    """Launch or focus the PyQt Autodock/Vina plugin dialog."""
    global _plugin_dialog
    if _plugin_dialog is None:
        # Use parent=None so PyMOL's internal main-window QSS never bleeds into the plugin dialog.
        _plugin_dialog = Autodock(parent=None)
    _plugin_dialog.show()
    _plugin_dialog.raise_()
    _plugin_dialog.activateWindow()
    return _plugin_dialog


def __init_plugin__(app=None):
    """Register the plugin in PyMOL's Plugin menu."""
    try:
        from pymol.plugins import addmenuitemqt
        addmenuitemqt('Autodock/Vina', run_plugin_gui)
    except Exception:
        if app is None:
            from pymol import plugins
            app = plugins.get_pmgapp()
        if app is not None and hasattr(app, 'menuBar'):
            app.menuBar.addmenuitem(
                'Plugin',
                'command',
                'Launch Autodock',
                label='Autodock/Vina',
                command=lambda s=app: run_plugin_gui(s),
            )
    cmd.set("retain_order")  # keep atom ordering


__init__ = __init_plugin__


#=============================================================================
#
#     SOME BASIC THINGIES
#

_transfer_lock = Lock()
transfer_status = {
    'log': "",
    'line_count': 0,
    'old_line_count': 0,
}

intro_text = """PyMOL Autodock/Vina Plugin (PyQt / Python 3 / PyMOL 2 & 3 / AutoDock Vina 1.2+ Edition)
Author of this adapted version: Federico Iacovelli
Original plugin Copyright (C) 2009 -- 2015 by Daniel Seeliger, All Rights Reserved.
No warranty. You may redistribute this plugin under the terms of the LGPL.

This version has been adapted and modernized by Federico Iacovelli starting from the original PyMOL Autodock/Vina Plugin by Daniel Seeliger, with full credit to the original author. You can set up a complete docking run from the very beginning, perform docking runs with AutoDock4 or AutoDock Vina (1.1.2 and 1.2.x) from within PyMOL, and load results directly into the viewer.

To get this plugin to work properly you should have MGLTools or ADFRsuite installed and tell the plugin on this page where to find the scripts (usually in .../Lib/site-packages/AutoDockTools/Utilities24/). Additionally, tell the plugin where to find the autogrid4, autodock4, and vina executables. Press "Save Plugin Configuration File" so this information is remembered next time you use the plugin.

Basic workflow (left to right):
Load Structure -> Grid Settings -> Receptor -> Ligands -> Docking -> View Poses / Score/Rank / Grid Maps.

LGPL NOTICES: This plugin is free software; you can redistribute it and/or modify it under the terms of the GNU Lesser General Public License as published by the Free Software Foundation; either version 2.1 of the License, or (at your option) any later version.

Original Reference: D. Seeliger & B. L. de Groot, J. Comput.-Aided Mol. Des. 24:417-422 (2010)
"""

receptor_prep_text = (
    'Here you can define receptors from PyMOL selections and setup docking runs with flexible sidechains. '
    'Pick a selection from the left list and press "Generate Receptor ->" to prepare the protein for docking. '
    'You can also load an existing .pdbqt receptor directly using the "Load" button above.\n'
)

ligand_prep_text = (
    'On this page you can prepare ligands for docking. Click a PyMOL selection in the left list to save it '
    'as a .pdb file into the middle list, then click "Generate Ligand ->" to create the .pdbqt file. '
    'Alternatively, choose a directory containing .pdb, .mol2 or .pdbqt ligands and click "Import".\n'
)

docking_text = (
    'Select a receptor, whether to use flexible sidechains, one ligand (or All), number of poses, and '
    '(for Vina) exhaustiveness and scoring function. For AutoDock4, run AutoGrid before AutoDock. '
    'For AutoDock Vina (1.1.2 or 1.2.x), press "Run Vina" directly. Live output is streamed below.\n'
)

transfer_docking_text = {
    'log': docking_text,
    'line_count': 0,
    'old_line_count': 0,
    'last_pose_file': '',
}

pdb_format = "%6s%5d %-4s%1s%3s%2s%4d %11.3f %7.3f %7.3f %5.2f %5.2f"

# get a temporary file directory
if not sys.platform.startswith('win'):
    home = os.environ.get('HOME') or os.path.expanduser('~')
else:
    home = os.environ.get('PYMOL_PATH') or os.path.expanduser('~')

if not home or not os.path.isdir(home) or not os.access(home, os.W_OK):
    home = os.path.expanduser('~')

tmp_dir = os.path.join(home, '.ADplugin')
if not os.path.isdir(tmp_dir):
    try:
        os.mkdir(tmp_dir)
        print("Created temporary files directory:  %s" % tmp_dir)
    except OSError:
        tmp_dir = os.path.join(os.path.expanduser('~'), '.ADplugin')
        os.makedirs(tmp_dir, exist_ok=True)
        print("Created temporary files directory:  %s" % tmp_dir)

default_settings = {
    "grid_spacing": 0.375,
    "n_points_X": 60,
    "n_points_Y": 60,
    "n_points_Z": 60,
    "grid_center_selection": '(all)',
    "grid_center_X": 0.0,
    "grid_center_Y": 0.0,
    "grid_center_Z": 0.0,
    "dx": 1.0,
    "dy": 1.0,
    "dz": 1.0,
    "box_cylinder_size": 0.2,
    "box_mesh_line_width": 1.0,
    "box_mesh_grid_size": 1.0,
    "box_file_name": 'box.dat',
    "gpf_file_name": 'grid.gpf',
    "config_file_name": 'config.txt',
    "rank_dat_file_name": 'scores.dat',
    "rank_csv_file_name": 'scores.csv',
    "rank_pose_file_name": 'poses.pdb',
    "dlg_input_file": 'docked.pdbqt',
    "map_input_file": 'receptor.C.map',
    "map_threshold": 5.0,
}

BOX_AS_BOX = 0
BOX_AS_WIREBOX = 1
GRID_CENTER_FROM_SELECTION = 0
GRID_CENTER_FROM_COORDINATES = 1


def _push_status(msg):
    with _transfer_lock:
        transfer_status['log'] = msg
        transfer_status['line_count'] += 1


def _push_docking_log(text, pose_file=None):
    with _transfer_lock:
        transfer_docking_text['log'] += text
        transfer_docking_text['line_count'] += 1
        if pose_file:
            transfer_docking_text['last_pose_file'] = pose_file


#==========================================================================
#
#    THREAD CLASSES FOR SPAWNING DOCKING JOBS (LIVE STREAMING)
#

class Thread_run(Thread):
    """Run an external docking command in a background thread with live log streaming."""

    def __init__(
        self,
        command,
        previous=None,
        status_line=None,
        log_text=None,
        outlog=None,
        cwd=None,
        logfile=None,
        label=None,
        expected_out=None,
    ):
        Thread.__init__(self, daemon=True)
        self.command = command
        self.status = -1
        self.previous = previous
        self.status_line = status_line
        self.log_text = log_text
        self.outlog = outlog
        self.cwd = cwd
        self.logfile = logfile
        self.label = label or "Job"
        self.expected_out = expected_out

    def run(self):
        if self.previous:
            self.previous.join()

        cmd_display = (
            self.command
            if isinstance(self.command, str)
            else ' '.join('"%s"' % a if (' ' in str(a) or '\t' in str(a)) else str(a) for a in self.command)
        )
        print("Starting run of:", cmd_display)
        _push_status(self.log_text or ("Running %s..." % self.label))
        _push_docking_log("\n>>> Running: %s\n" % cmd_display)

        cur_env = _build_subproc_env(self.command)
        use_shell = isinstance(self.command, str)
        kwargs = {
            'shell': use_shell,
            'env': cur_env,
            'stdout': subprocess.PIPE,
            'stderr': subprocess.STDOUT,
            'stdin': subprocess.DEVNULL,
        }
        if self.cwd and os.path.isdir(self.cwd):
            kwargs['cwd'] = self.cwd
        if _CREATE_NO_WINDOW:
            kwargs['creationflags'] = _CREATE_NO_WINDOW

        collected = []
        log_fp = None
        try:
            if self.logfile:
                log_fp = open(self.logfile, 'w', encoding='utf-8', errors='replace')
            proc = subprocess.Popen(self.command, **kwargs)
            if proc.stdout is not None:
                for raw_line in iter(proc.stdout.readline, b''):
                    line = raw_line.decode('utf-8', errors='replace')
                    collected.append(line)
                    print(line, end='')
                    if log_fp is not None:
                        log_fp.write(line)
                        log_fp.flush()
                    if 'ADPLUGIN_NO_OUTPUT_REDIRECT' not in os.environ:
                        _push_docking_log(line)
                        stripped = line.strip()
                        if stripped:
                            _push_status(stripped)
            proc.wait()
            self.status = proc.returncode
        except OSError as e:
            self.status = 256
            err_msg = "Failed to launch process: %s\n" % e
            collected.append(err_msg)
            if log_fp is not None:
                log_fp.write(err_msg)
            _push_docking_log(err_msg)
        finally:
            if log_fp is not None:
                log_fp.close()

        full_output = ''.join(collected)
        if self.outlog is not None:
            self.outlog['log'] = full_output

        if self.status == 0:
            if self.expected_out and os.path.isfile(self.expected_out):
                _push_docking_log("\n>>> Finished %s successfully -> %s\n" % (self.label, self.expected_out), pose_file=self.expected_out)
                _push_status("Done! Output saved to %s" % os.path.basename(self.expected_out))
            else:
                _push_docking_log("\n>>> Finished %s (exit code 0)\n" % self.label)
                _push_status("Done! (%s)" % self.label)
        else:
            _push_docking_log("\n>>> ERROR: %s failed with exit code %d\n" % (self.label, self.status))
            _push_status("ERROR: %s failed (exit code %d) - see Docking Log" % (self.label, self.status))


class Thread_log(Thread):
    """File-tailing log thread (kept for AutoGrid4/AutoDock4 .glg/.dlg files written to disk)."""

    def __init__(self, logfile, mythread, timeout):
        Thread.__init__(self, daemon=True)
        self.logfile = logfile.replace("\\", "/")
        self.mythread = mythread
        self.timeout = timeout

    def run(self):
        if 'ADPLUGIN_NO_OUTPUT_REDIRECT' in os.environ:
            _push_docking_log('LOG FILE OUTPUT NOT REDIRECTED\n')
            return
        seconds = 0
        readcount = 0
        while self.mythread.is_alive() and seconds < self.timeout:
            sleep(2)
            seconds += 2
            if os.path.isfile(self.logfile) and os.path.getsize(self.logfile) > readcount:
                with open(self.logfile, 'r', encoding='utf-8', errors='replace') as f:
                    f.seek(readcount, 0)
                    chunk = f.read()
                    readcount = f.tell()
                if chunk:
                    _push_docking_log(chunk)
                    last_lines = [l.strip() for l in chunk.splitlines() if l.strip()]
                    if last_lines:
                        _push_status(last_lines[-1])
            else:
                _push_status('Running for %d seconds...' % seconds)
        sleep(1)
        if os.path.isfile(self.logfile) and os.path.getsize(self.logfile) > readcount:
            with open(self.logfile, 'r', encoding='utf-8', errors='replace') as f:
                f.seek(readcount, 0)
                chunk = f.read()
            if chunk:
                _push_docking_log(chunk)


#==========================================================================
#
#    CLASSES FOR HANDLING AUTODOCK FILES
#

_VINA_REMARK_RE = re.compile(r'REMARK\s+(?:VINA|VINARDO|AD4)\s+RESULT:\s*([-+]?\d*\.?\d+)')


class ADModel:
    """STORAGE CLASS FOR DOCKED LIGANDS"""

    def __init__(self, lst=None):
        self.atomlines = []
        self.energy = 0.0
        self.name = ''
        self.poseN = 0
        self.info = ''
        self.lst = []
        self.num = 0
        self.as_string = ''
        if lst is not None:
            self.from_list(lst)

    def from_list(self, lst):
        self.lst = lst
        for line in lst:
            self.info += line
            if line.startswith('ATOM') or line.startswith('HETATM'):
                self.atomlines.append(line)
                self.as_string += 'ATOM  ' + line[6:66].rstrip() + '\n'
            elif line.startswith('USER'):
                if 'Free Energy of Binding' in line and '=' in line:
                    try:
                        entr = line.split('=')[1]
                        self.energy = float(entr.split()[0])
                    except (IndexError, ValueError):
                        pass
            elif line.startswith('REMARK'):
                m = _VINA_REMARK_RE.search(line)
                if m:
                    try:
                        self.energy = float(m.group(1))
                    except ValueError:
                        pass

    def as_pdb_string(self):
        return self.as_string

    def info_string(self):
        return self.info


class ADGridMap:
    """CLASS FOR HANDLING AUTODOCK GRID MAP FILES"""

    def __init__(self, fp=None, name='map'):
        self.name = ''
        self.npts = [0, 0, 0]
        self.n = [0, 0, 0]
        self.center = [0.0, 0.0, 0.0]
        self.origin = [0.0, 0.0, 0.0]
        self.nelem = 0
        self.spacing = 0.0
        self.values = []
        self.datafile = ''
        self.molecule = ''
        self.paramfile = ''
        self.precision = 0.0001
        if fp is not None:
            self.read(fp, name)

    def read(self, fp, name='map'):
        self.name = name
        for i in range(6):
            line = fp.readline()
            if i == 0:
                self.paramfile = line.split()[1]
            elif i == 1:
                self.datafile = line.split()[1]
            elif i == 2:
                self.molecule = line.split()[1]
            elif i == 3:
                self.spacing = float(line.split()[1])
            elif i == 4:
                self.npts = [int(x) for x in line.split()[1:]]
            elif i == 5:
                self.center = [float(x) for x in line.split()[1:]]
        for i in range(3):
            self.n[i] = self.npts[i] + 1
        self.nelem = self.n[0] * self.n[1] * self.n[2]
        i = 0
        while i < self.nelem:
            val = float(fp.readline())
            self.values.append(val)
            i += 1
        for i in range(3):
            self.origin[i] = self.center[i] - (self.npts[i] // 2) * self.spacing

    def meta(self):
        return (
            'GRID_PARAMETER_FILE %s\n' % self.paramfile
            + 'GRID_DATA_FILE %s\n' % self.datafile
            + 'MACROMOLECULE %s\n' % self.molecule
            + 'SPACING %4.3f\n' % self.spacing
            + 'NELEMENTS %d %d %d\n' % (self.npts[0], self.npts[1], self.npts[2])
            + 'CENTER %5.3f %5.3f %5.3f\n' % (self.center[0], self.center[1], self.center[2])
        )

    def write(self, fp):
        print('GRID_PARAMETER_FILE %s' % self.paramfile, file=fp)
        print('GRID_DATA_FILE %s' % self.datafile, file=fp)
        print('MACROMOLECULE %s' % self.molecule, file=fp)
        print('SPACING %4.3f' % self.spacing, file=fp)
        print('NELEMENTS %d %d %d' % (self.npts[0], self.npts[1], self.npts[2]), file=fp)
        print('CENTER %5.3f %5.3f %5.3f' % (self.center[0], self.center[1], self.center[2]), file=fp)
        for x in self.values:
            if abs(x) < self.precision:
                print('0.', file=fp)
            else:
                print('%.3f' % x, file=fp)

    def writeDX(self, fname):
        nx, ny, nz = self.n[0], self.n[1], self.n[2]
        ori = self.origin
        spacing = self.spacing
        vals = self.values

        with open(fname, 'w', encoding='utf-8') as fp:
            print('#==================================', file=fp)
            print('# AutoGrid Map File: %s' % self.name, file=fp)
            print('# Receptor File Name: %s' % self.molecule, file=fp)
            print('#==================================', file=fp)
            print('object 1 class gridpositions counts %d %d %d' % (nx, ny, nz), file=fp)
            print('origin %12.5E %12.5E %12.5E' % (ori[0], ori[1], ori[2]), file=fp)
            print('delta %12.5E %12.5E %12.5E' % (spacing, 0, 0), file=fp)
            print('delta %12.5E %12.5E %12.5E' % (0, spacing, 0), file=fp)
            print('delta %12.5E %12.5E %12.5E' % (0, 0, spacing), file=fp)
            print('object 2 class gridconnections counts %d %d %d' % (nx, ny, nz), file=fp)
            print('object 3 class array type double rank 0 items %d data follows' % len(vals), file=fp)
            for k in range(nz):
                col = 0
                for j in range(ny):
                    for i in range(nx):
                        fp.write(" %12.5E" % vals[i * ny * nz + j * nz + k])
                        col += 1
                        if col == 3:
                            print(file=fp)
                            col = 0
            print('attribute "dep" string "positions"', file=fp)
            print('object "regular positions regular connections" class field', file=fp)
            print('component "positions" value 1', file=fp)
            print('component "connections" value 2', file=fp)
            print('component "data" value 3', file=fp)


#==========================================================================
#
#    CLASSES FOR INTERNAL HANDLING OF RECEPTORS AND LIGANDS
#

class Receptor:
    """CONTAINS ALL INFORMATION ABOUT A DEFINED RECEPTOR"""

    def __init__(self):
        self.selection = ''
        self.pdb_file = ''
        self.receptor_pdbqt = ''
        self.receptor_rigid = ''
        self.receptor_flexible = ''
        self.flexible_residues = {}
        self.resi_dic = {}

    def flex_res_string(self):
        flex_res_str = ''
        spacer = os.path.basename(self.receptor_pdbqt)[:-6]
        for key, val in self.flexible_residues.items():
            lst = [resname + str(idx) for idx, resname in val]
            s = ':' + key + ':' + '_'.join(lst)
            print("adding '" + spacer + s + "' to flex_res_str")
            flex_res_str += spacer + s
            spacer = ',' + os.path.basename(self.receptor_pdbqt)[:-6]
        return flex_res_str

    def info(self):
        return (
            '#===============================================\n'
            + ' > Receptor                 : "%s"\n' % self.selection
            + ' > Generated from pdb file  : "%s"\n' % self.pdb_file
            + ' > Receptor file            : "%s"\n' % self.receptor_pdbqt
            + ' > Receptor rigid           : "%s"\n' % self.receptor_rigid
            + ' > Receptor flexible        : "%s"\n' % self.receptor_flexible
            + '#===============================================\n'
        )


class Ligand:
    """CONTAINS ALL INFORMATION ABOUT A LIGAND"""

    def __init__(self):
        self.name = ''
        self.selection = ''
        self.input_file = ''
        self.ligand_pdbqt = ''
        self.outfile_poses = ''
        self.outfile_log = ''
        self.vina_conf = ''

    def info(self):
        return (
            '#=============================================\n'
            + ' > Ligand                  : %s\n' % self.name
            + ' > Generated from file     : %s\n' % self.input_file
            + ' > Ligand pdbqt file       : %s\n' % self.ligand_pdbqt
            + ' > Poses output file       : %s\n' % self.outfile_poses
            + '#=============================================\n'
        )


#==========================================================================
#
#    TAIL UTILITY CLASS
#

class Tail:
    """The Tail monitor object."""

    def __init__(self, path, only_new=False, min_sleep=1, sleep_interval=1, max_sleep=60):
        self.path = abspath(path)
        self.f = open(self.path, "r", encoding='utf-8', errors='replace')
        self.min_sleep = min_sleep * 1.0
        self.sleep_interval = sleep_interval * 1.0
        self.max_sleep = max_sleep * 1.0
        if only_new:
            file_len = stat(path)[ST_SIZE]
            self.f.seek(file_len)
        self.pos = self.f.tell()
        self.last_read = time()
        self.queue = []
        self.window = []

    def _recompute_rate(self, n, start, stop):
        self.window.append((n, start, stop))
        purge_idx = -1
        tot_n = 0
        tot_start = stop
        tot_stop = start
        for i, record in enumerate(self.window):
            (i_n, i_start, i_stop) = record
            if i_stop < start - self.max_sleep:
                purge_idx = i
            else:
                tot_n += i_n
                if i_start < tot_start:
                    tot_start = i_start
                if i_stop > tot_stop:
                    tot_stop = i_stop
        if purge_idx >= 0:
            self.window = self.window[purge_idx + 1:]
        if tot_n > 0:
            self.sleep_interval = (tot_stop - tot_start) / tot_n
            if self.sleep_interval > self.max_sleep:
                self.sleep_interval = self.max_sleep
            if self.sleep_interval < self.min_sleep:
                self.sleep_interval = self.min_sleep

    def _fill_cache(self):
        old_len = len(self.queue)
        line = self.f.readline()
        while line != "":
            self.queue.append(line)
            line = self.f.readline()
        num_read = len(self.queue) - old_len
        if num_read > 0:
            self.pos = self.f.tell()
            now = time()
            self._recompute_rate(num_read, self.last_read, now)
            self.last_read = now
        return num_read

    def _dequeue(self):
        if len(self.queue) > 0:
            line = self.queue[0]
            self.queue = self.queue[1:]
            return line
        return None

    def _reset(self):
        self.f.close()
        self.f = open(self.path, "r", encoding='utf-8', errors='replace')
        self.pos = self.f.tell()
        self.last_read = time()

    def nextline(self):
        line = self._dequeue()
        if line:
            return line
        if self._fill_cache() > 0:
            return self._dequeue()
        while True:
            sleep(self.sleep_interval)
            if self._fill_cache() > 0:
                return self._dequeue()
            now = time()
            if now - self.last_read > self.max_sleep:
                if stat(self.path)[ST_SIZE] < self.pos:
                    self._reset()
                    if self._fill_cache() > 0:
                        return self._dequeue()

    def close(self):
        if self.f is not None:
            self.f.close()
            self.f = None
        self.queue = []
        self.window = []

    def __iter__(self):
        return self

    def __next__(self):
        return self.nextline()


#==========================================================================
#
#    SELF-CONTAINED PYQT STYLESHEET (IMMUNE TO PYMOL MAIN-WINDOW QSS BLEED)
#

_PLUGIN_STYLESHEET = """
QDialog#ADPluginDialog {
    background-color: #2b2b2b;
    color: #e8e8e8;
    font-size: 12px;
}
QDialog#ADPluginDialog QWidget {
    color: #e8e8e8;
    font-weight: normal;
}
QDialog#ADPluginDialog QLabel {
    color: #e8e8e8;
    background-color: transparent;
    font-weight: normal;
    font-size: 12px;
}
QDialog#ADPluginDialog QLabel#adTitleBanner {
    background-color: #1b365d;
    color: #ffffff;
    font-weight: bold;
    font-size: 13px;
    padding: 7px 10px;
    border-radius: 4px;
}
QDialog#ADPluginDialog QLabel#adStatusBar {
    background-color: #141414;
    color: #ffd740;
    border: 1px solid #444444;
    border-radius: 3px;
    padding: 5px 8px;
    font-family: '%(font_name)s', monospace;
    font-size: %(font_size)dpt;
}
QDialog#ADPluginDialog QLabel#adInfoPill {
    color: #90caf9;
    font-weight: bold;
    padding: 2px 4px;
}
QDialog#ADPluginDialog QTabWidget::pane {
    border: 1px solid #4f4f4f;
    background-color: #2f2f2f;
    border-radius: 3px;
    top: -1px;
}
QDialog#ADPluginDialog QTabBar::tab {
    background-color: #3a3a3a;
    color: #cccccc;
    border: 1px solid #4f4f4f;
    border-bottom: none;
    border-top-left-radius: 4px;
    border-top-right-radius: 4px;
    padding: 6px 14px;
    margin-right: 2px;
    font-weight: normal;
}
QDialog#ADPluginDialog QTabBar::tab:hover {
    background-color: #464646;
    color: #ffffff;
}
QDialog#ADPluginDialog QTabBar::tab:selected {
    background-color: #2f2f2f;
    color: #ffffff;
    border-top: 2px solid #82b1ff;
    border-bottom: 1px solid #2f2f2f;
}
QDialog#ADPluginDialog QGroupBox {
    background-color: #353535;
    border: 1px solid #555555;
    border-radius: 4px;
    margin-top: 14px;
    padding: 10px 8px 8px 8px;
    font-weight: bold;
    color: #82b1ff;
}
QDialog#ADPluginDialog QGroupBox::title {
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 10px;
    top: 2px;
    padding: 0 6px;
    background-color: #353535;
    color: #82b1ff;
}
QDialog#ADPluginDialog QPushButton {
    background-color: #464646;
    color: #f0f0f0;
    border: 1px solid #686868;
    border-radius: 4px;
    padding: 5px 12px;
    font-size: 12px;
    font-weight: normal;
    min-height: 20px;
}
QDialog#ADPluginDialog QPushButton:hover {
    background-color: #555555;
    border: 1px solid #82b1ff;
    color: #ffffff;
}
QDialog#ADPluginDialog QPushButton:pressed {
    background-color: #3a3a3a;
}
QDialog#ADPluginDialog QPushButton:disabled {
    background-color: #333333;
    color: #777777;
    border: 1px solid #444444;
}
QDialog#ADPluginDialog QPushButton#adPrimaryBtn {
    background-color: #1f5c99;
    border: 1px solid #3a7ec2;
    color: #ffffff;
    font-weight: bold;
}
QDialog#ADPluginDialog QPushButton#adPrimaryBtn:hover {
    background-color: #2770b8;
    border: 1px solid #82b1ff;
}
QDialog#ADPluginDialog QLineEdit,
QDialog#ADPluginDialog QSpinBox,
QDialog#ADPluginDialog QDoubleSpinBox,
QDialog#ADPluginDialog QComboBox {
    background-color: #1e1e1e;
    color: #f0f0f0;
    border: 1px solid #5c5c5c;
    border-radius: 3px;
    padding: 3px 6px;
    min-height: 22px;
    selection-background-color: #2962ff;
    selection-color: #ffffff;
}
QDialog#ADPluginDialog QLineEdit:focus,
QDialog#ADPluginDialog QSpinBox:focus,
QDialog#ADPluginDialog QDoubleSpinBox:focus,
QDialog#ADPluginDialog QComboBox:focus {
    border: 1px solid #82b1ff;
}
QDialog#ADPluginDialog QComboBox QAbstractItemView {
    background-color: #1e1e1e;
    color: #f0f0f0;
    selection-background-color: #2962ff;
    selection-color: #ffffff;
    border: 1px solid #5c5c5c;
}
QDialog#ADPluginDialog QListWidget,
QDialog#ADPluginDialog QTableWidget {
    background-color: #1e1e1e;
    alternate-background-color: #252525;
    color: #f0f0f0;
    border: 1px solid #555555;
    border-radius: 3px;
    gridline-color: #3d3d3d;
    selection-background-color: #2962ff;
    selection-color: #ffffff;
}
QDialog#ADPluginDialog QHeaderView::section {
    background-color: #3c3c3c;
    color: #f0f0f0;
    padding: 5px;
    border: 1px solid #555555;
    font-weight: bold;
}
QDialog#ADPluginDialog QRadioButton,
QDialog#ADPluginDialog QCheckBox {
    background-color: transparent;
    color: #e8e8e8;
    spacing: 6px;
    padding: 2px 0px;
}
QDialog#ADPluginDialog QRadioButton::indicator {
    width: 14px;
    height: 14px;
    border-radius: 7px;
    border: 1px solid #888888;
    background-color: #1e1e1e;
}
QDialog#ADPluginDialog QRadioButton::indicator:checked {
    background-color: #4caf50;
    border: 2px solid #a5d6a7;
}
QDialog#ADPluginDialog QCheckBox::indicator {
    width: 14px;
    height: 14px;
    border-radius: 3px;
    border: 1px solid #888888;
    background-color: #1e1e1e;
}
QDialog#ADPluginDialog QCheckBox::indicator:checked {
    background-color: #2979ff;
    border: 1px solid #82b1ff;
}
QDialog#ADPluginDialog QPlainTextEdit#adLogBox {
    background-color: #101010;
    color: #69f0ae;
    border: 1px solid #4f4f4f;
    border-radius: 3px;
    font-family: '%(font_name)s', monospace;
    font-size: %(font_size)dpt;
}
""" % {'font_name': adplugin_font[0], 'font_size': adplugin_font[1]}


#==========================================================================
#
#    PYQT HELPER WIDGETS
#

def _make_log_box(initial_text="", min_height=150):
    box = QtWidgets.QPlainTextEdit()
    box.setObjectName("adLogBox")
    box.setReadOnly(True)
    box.setMinimumHeight(min_height)
    if initial_text:
        box.setPlainText(initial_text)
    return box


def _append_log(box, text):
    if not text:
        return
    end_op = QtGui.QTextCursor.MoveOperation.End if hasattr(QtGui.QTextCursor, 'MoveOperation') else QtGui.QTextCursor.End
    box.moveCursor(end_op)
    box.insertPlainText(text)
    sb = box.verticalScrollBar()
    sb.setValue(sb.maximum())


def _make_double_spin(decimals=2, minimum=-10000.0, maximum=10000.0, step=1.0, value=0.0):
    spin = QtWidgets.QDoubleSpinBox()
    spin.setLocale(_C_LOCALE)
    spin.setDecimals(decimals)
    spin.setRange(minimum, maximum)
    spin.setSingleStep(step)
    spin.setValue(float(value))
    return spin


def _make_int_spin(minimum=1, maximum=500, step=1, value=60):
    spin = QtWidgets.QSpinBox()
    spin.setLocale(_C_LOCALE)
    spin.setRange(minimum, maximum)
    spin.setSingleStep(step)
    spin.setValue(int(value))
    return spin


class ScoreTable(QtWidgets.QTableWidget):
    """PyQt table widget for displaying docking pose rankings and scores."""

    FIELDS = ("Rank", "Ligand", "Pose #", "Score (kcal/mol)")

    def __init__(self, parent=None):
        super().__init__(0, len(self.FIELDS), parent)
        self.setHorizontalHeaderLabels(list(self.FIELDS))
        self.setSelectionBehavior(_SELECT_ROWS)
        self.setSelectionMode(_SINGLE_SELECTION)
        self.setEditTriggers(_NO_EDIT_TRIGGERS)
        self.verticalHeader().setVisible(False)
        self.setAlternatingRowColors(True)
        header = self.horizontalHeader()
        header.setSectionResizeMode(0, _RESIZE_TO_CONTENTS)
        header.setSectionResizeMode(1, _RESIZE_STRETCH)
        header.setSectionResizeMode(2, _RESIZE_TO_CONTENTS)
        header.setSectionResizeMode(3, _RESIZE_TO_CONTENTS)

    def clearTable(self):
        self.setRowCount(0)

    def resetTable(self):
        self.setRowCount(0)

    def updateView(self, ligand_list):
        self.setRowCount(len(ligand_list))
        for i, ligand in enumerate(ligand_list):
            self.setItem(i, 0, QtWidgets.QTableWidgetItem(str(i + 1)))
            self.setItem(i, 1, QtWidgets.QTableWidgetItem(str(ligand.name)))
            self.setItem(i, 2, QtWidgets.QTableWidgetItem(str(ligand.poseN)))
            self.setItem(i, 3, QtWidgets.QTableWidgetItem("%.3f" % ligand.energy))


#==========================================================================
#
#    THE MAJOR PLUGIN DIALOG (PYQT)
#

class Autodock(QtWidgets.QDialog):
    """PyQt implementation of the PyMOL AutoDock/Vina Plugin."""

    def __init__(self, app=None, parent=None):
        super().__init__(parent)
        self.setObjectName("ADPluginDialog")
        self.setAttribute(_WA_QUIT_ON_CLOSE, False)
        self.setWindowTitle('PyMOL Autodock/Vina Plugin')
        self.resize(820, 840)
        self.setStyleSheet(_PLUGIN_STYLESHEET)

        # Internal state
        self.receptor_dic = {}
        self.ligand_dic = {}
        self.all_ligands = []
        self.best_ligand_list = []
        self.pose_viewer_ligand_dic = {}
        self.pose_viewer_ligand_pages = {}
        self.map_pages = {}
        self.map_dic = {}
        self.map_meta = {}
        self.map_threshold = {}
        self.box_color = [1.0, 1.0, 1.0]
        self.map_color = [1.0, 0.0, 0.0]
        self.box_is_on_display = False
        self.box_size = []
        self.current_thread = None
        self.config_settings = {}
        self.ligand_display_mode = {
            'lines': True,
            'sticks': False,
            'spheres': False,
            'surface': False,
            'mesh': False,
        }

        main_layout = QtWidgets.QVBoxLayout(self)
        main_layout.setContentsMargins(8, 8, 8, 8)
        main_layout.setSpacing(8)

        # Title banner
        self.title_label = QtWidgets.QLabel(
            'PyMOL Autodock/Vina Plugin -- Adapted by Federico Iacovelli (original plugin by Daniel Seeliger)'
        )
        self.title_label.setObjectName("adTitleBanner")
        self.title_label.setAlignment(_ALIGN_CENTER)
        main_layout.addWidget(self.title_label)

        # Notebook (Tabs)
        self.notebook = QtWidgets.QTabWidget()
        main_layout.addWidget(self.notebook, 1)

        self._build_configuration_page()
        self._build_grid_page()
        self._build_receptor_page()
        self._build_ligand_page()
        self._build_docking_page()
        self._build_pose_viewer_page()
        self._build_rank_page()
        self._build_map_viewer_page()

        # Status bar
        self.status_line = QtWidgets.QLabel("")
        self.status_line.setObjectName("adStatusBar")
        main_layout.addWidget(self.status_line)

        # Bottom Exit button
        btn_row = QtWidgets.QHBoxLayout()
        btn_row.addStretch(1)
        self.exit_button = QtWidgets.QPushButton("Exit")
        self.exit_button.setMinimumWidth(100)
        self.exit_button.clicked.connect(self.hide)
        btn_row.addWidget(self.exit_button)
        btn_row.addStretch(1)
        main_layout.addLayout(btn_row)

        # Load persisted configuration
        self.read_plugin_config_file()
        self._update_box_size_label()

        # Timer for transferring log/status updates from worker threads
        self._transfer_timer = QtCore.QTimer(self)
        self._transfer_timer.timeout.connect(self.proc_transfers)
        self._transfer_timer.start(300)

        self.set_status("Ready..... (version: %s)" % __version__)

    def set_status(self, message):
        self.status_line.setText(str(message))

    def keyPressEvent(self, event):
        if event.key() in (_KEY_RETURN, _KEY_ENTER):
            current_tab = self.notebook.tabText(self.notebook.currentIndex())
            if current_tab == 'Grid Settings':
                self.show_box()
                return
            elif current_tab == 'View Poses':
                self.load_ligand_file()
                return
        super().keyPressEvent(event)

    def proc_transfers(self):
        status_msg = None
        docking_log = None
        last_pose = None
        with _transfer_lock:
            if transfer_status['line_count'] != transfer_status['old_line_count']:
                status_msg = transfer_status['log']
                transfer_status['old_line_count'] = transfer_status['line_count']
            if transfer_docking_text['line_count'] != transfer_docking_text['old_line_count']:
                docking_log = transfer_docking_text['log']
                transfer_docking_text['old_line_count'] = transfer_docking_text['line_count']
            if transfer_docking_text.get('last_pose_file'):
                last_pose = transfer_docking_text['last_pose_file']
                transfer_docking_text['last_pose_file'] = ''

        if status_msg is not None:
            self.set_status(status_msg)
        if docking_log is not None:
            self.docking_page_log_text.setPlainText(docking_log)
            sb = self.docking_page_log_text.verticalScrollBar()
            sb.setValue(sb.maximum())
        if last_pose:
            self.pose_file_location.setText(last_pose)

    #------------------------------------------------------------------
    # Helper UI builders
    #------------------------------------------------------------------

    def _browse_file_into(self, line_edit, title, file_filter="All Files (*)", save=False):
        start_dir = os.path.dirname(line_edit.text()) if line_edit.text() else self.work_dir()
        if not start_dir or not os.path.isdir(start_dir):
            start_dir = os.getcwd()
        if save:
            path, _ = QtWidgets.QFileDialog.getSaveFileName(self, title, start_dir, file_filter)
        else:
            path, _ = QtWidgets.QFileDialog.getOpenFileName(self, title, start_dir, file_filter)
        if path:
            line_edit.setText(os.path.normpath(path))
        return path

    def _browse_dir_into(self, line_edit, title):
        start_dir = line_edit.text() if line_edit.text() and os.path.isdir(line_edit.text()) else os.getcwd()
        path = QtWidgets.QFileDialog.getExistingDirectory(self, title, start_dir)
        if path:
            line_edit.setText(os.path.normpath(path))
        return path

    def _make_path_row(self, label_text, default_value, browse_callback):
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(6)
        btn = QtWidgets.QPushButton(label_text)
        btn.setMinimumWidth(160)
        btn.clicked.connect(browse_callback)
        edit = QtWidgets.QLineEdit(default_value)
        row.addWidget(btn)
        row.addWidget(edit, 1)
        return row, edit

    #------------------------------------------------------------------
    # TAB 1: CONFIGURATION
    #------------------------------------------------------------------

    def _build_configuration_page(self):
        page = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(page)
        layout.setSpacing(8)

        notes_group = QtWidgets.QGroupBox("General Notes")
        notes_layout = QtWidgets.QVBoxLayout(notes_group)
        self.text_field = _make_log_box(intro_text.strip(), min_height=200)
        notes_layout.addWidget(self.text_field)
        layout.addWidget(notes_group, 1)

        paths_group = QtWidgets.QGroupBox("Scripts and Program Paths")
        paths_layout = QtWidgets.QVBoxLayout(paths_group)
        paths_layout.setSpacing(6)

        row, self.autodock_tools_location = self._make_path_row(
            "AutoDockTools:", "",
            lambda: self._browse_dir_into(self.autodock_tools_location, "Select AutoDockTools Utilities24 Directory"),
        )
        paths_layout.addLayout(row)

        row, self.autogrid_location = self._make_path_row(
            "autogrid4 executable:", "",
            lambda: self._browse_file_into(self.autogrid_location, "Select autogrid4 Executable"),
        )
        paths_layout.addLayout(row)

        row, self.autodock_location = self._make_path_row(
            "autodock4 executable:", "",
            lambda: self._browse_file_into(self.autodock_location, "Select autodock4 Executable"),
        )
        paths_layout.addLayout(row)

        row, self.vina_location = self._make_path_row(
            "vina executable:", "",
            lambda: self._browse_file_into(self.vina_location, "Select vina Executable"),
        )
        paths_layout.addLayout(row)

        row, self.work_path_location = self._make_path_row(
            "Working Directory:", tmp_dir,
            lambda: self._browse_dir_into(self.work_path_location, "Select Working Directory"),
        )
        paths_layout.addLayout(row)

        layout.addWidget(paths_group)

        save_row = QtWidgets.QHBoxLayout()
        save_row.addStretch(1)
        save_btn = QtWidgets.QPushButton("Save Plugin Configuration File")
        save_btn.setObjectName("adPrimaryBtn")
        save_btn.clicked.connect(self.save_plugin_config_file)
        save_row.addWidget(save_btn)
        save_row.addStretch(1)
        layout.addLayout(save_row)

        self.notebook.addTab(page, "Configuration")

    #------------------------------------------------------------------
    # TAB 2: GRID SETTINGS
    #------------------------------------------------------------------

    def _build_grid_page(self):
        page = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(page)
        layout.setSpacing(8)

        # Grid Definition
        grid_group = QtWidgets.QGroupBox("Grid Definition")
        grid_h = QtWidgets.QHBoxLayout(grid_group)
        grid_h.setSpacing(10)

        # Left: Parameters
        params_group = QtWidgets.QGroupBox("Parameters")
        params_form = QtWidgets.QFormLayout(params_group)
        params_form.setSpacing(6)

        self.grid_spacing_spin = _make_double_spin(3, 0.001, 10.0, 0.005, default_settings['grid_spacing'])
        self.grid_spacing_spin.valueChanged.connect(self._on_grid_spacing_changed)
        params_form.addRow("Spacing (Å):", self.grid_spacing_spin)

        self.n_points_X_spin = _make_int_spin(1, 500, 1, default_settings['n_points_X'])
        self.n_points_X_spin.valueChanged.connect(self._on_n_points_changed)
        params_form.addRow("X-points:", self.n_points_X_spin)

        self.n_points_Y_spin = _make_int_spin(1, 500, 1, default_settings['n_points_Y'])
        self.n_points_Y_spin.valueChanged.connect(self._on_n_points_changed)
        params_form.addRow("Y-points:", self.n_points_Y_spin)

        self.n_points_Z_spin = _make_int_spin(1, 500, 1, default_settings['n_points_Z'])
        self.n_points_Z_spin.valueChanged.connect(self._on_n_points_changed)
        params_form.addRow("Z-points:", self.n_points_Z_spin)

        self.box_size_label = QtWidgets.QLabel("")
        self.box_size_label.setObjectName("adInfoPill")
        params_form.addRow("Box (Å):", self.box_size_label)

        grid_h.addWidget(params_group, 1)

        # Middle: Box buttons
        box_btns = QtWidgets.QVBoxLayout()
        box_btns.setSpacing(6)
        box_btns.addSpacing(14)
        show_box_btn = QtWidgets.QPushButton("Show Box")
        show_box_btn.setObjectName("adPrimaryBtn")
        show_box_btn.clicked.connect(self.show_box)
        hide_box_btn = QtWidgets.QPushButton("Hide Box")
        hide_box_btn.clicked.connect(self.hide_box)
        color_box_btn = QtWidgets.QPushButton("Change Box Color")
        color_box_btn.clicked.connect(self.change_box_color)
        box_btns.addWidget(show_box_btn)
        box_btns.addWidget(hide_box_btn)
        box_btns.addWidget(color_box_btn)
        box_btns.addStretch(1)
        grid_h.addLayout(box_btns)

        # Right: Display Options
        disp_group = QtWidgets.QGroupBox("Display Options")
        disp_v = QtWidgets.QVBoxLayout(disp_group)
        disp_v.setSpacing(6)

        self.box_mode_cylinder_radio = QtWidgets.QRadioButton("Cylindric Box")
        self.box_mode_cylinder_radio.setChecked(True)
        disp_v.addWidget(self.box_mode_cylinder_radio)

        cyl_form = QtWidgets.QFormLayout()
        self.box_cylinder_size_spin = _make_double_spin(2, 0.01, 5.0, 0.1, default_settings['box_cylinder_size'])
        self.box_cylinder_size_spin.valueChanged.connect(self._on_box_style_changed)
        cyl_form.addRow("Size:", self.box_cylinder_size_spin)
        disp_v.addLayout(cyl_form)

        self.box_mode_wire_radio = QtWidgets.QRadioButton("Wired Box")
        disp_v.addWidget(self.box_mode_wire_radio)

        wire_form = QtWidgets.QFormLayout()
        self.box_line_width_spin = _make_double_spin(2, 0.1, 10.0, 0.1, default_settings['box_mesh_line_width'])
        self.box_line_width_spin.valueChanged.connect(self._on_box_style_changed)
        wire_form.addRow("Line Width:", self.box_line_width_spin)

        self.box_mesh_grid_spin = _make_double_spin(2, 0.1, 20.0, 0.1, default_settings['box_mesh_grid_size'])
        self.box_mesh_grid_spin.valueChanged.connect(self._on_box_style_changed)
        wire_form.addRow("Grid Size:", self.box_mesh_grid_spin)
        disp_v.addLayout(wire_form)

        grid_h.addWidget(disp_group, 1)
        layout.addWidget(grid_group)

        # Grid Center
        center_group = QtWidgets.QGroupBox("Grid Center")
        center_v = QtWidgets.QVBoxLayout(center_group)
        center_v.setSpacing(6)

        self.grid_center_sel_radio = QtWidgets.QRadioButton("Calculate Grid Center by Selection")
        self.grid_center_sel_radio.setChecked(True)
        center_v.addWidget(self.grid_center_sel_radio)

        sel_row = QtWidgets.QHBoxLayout()
        sel_row.addWidget(QtWidgets.QLabel("Selection:"))
        self.grid_center_selection_entry = QtWidgets.QLineEdit(default_settings['grid_center_selection'])
        self.grid_center_selection_entry.returnPressed.connect(self.grid_center_from_selection_changed)
        sel_row.addWidget(self.grid_center_selection_entry, 1)
        center_v.addLayout(sel_row)

        self.grid_center_coord_radio = QtWidgets.QRadioButton("Grid Center Coordinates")
        center_v.addWidget(self.grid_center_coord_radio)

        coords_row = QtWidgets.QHBoxLayout()
        self.grid_center_spins = []
        for axis, key in (('X:', 'grid_center_X'), ('Y:', 'grid_center_Y'), ('Z:', 'grid_center_Z')):
            coords_row.addWidget(QtWidgets.QLabel(axis))
            spin = _make_double_spin(2, -10000.0, 10000.0, 1.0, default_settings[key])
            spin.valueChanged.connect(self._on_grid_center_spin_changed)
            self.grid_center_spins.append(spin)
            coords_row.addWidget(spin)

        sel_bs_btn = QtWidgets.QPushButton("Select binding site")
        sel_bs_btn.clicked.connect(self.select_atoms_within_binding_site)
        coords_row.addWidget(sel_bs_btn)
        center_v.addLayout(coords_row)

        layout.addWidget(center_group)

        # GPF File
        gpf_group = QtWidgets.QGroupBox("GPF File")
        gpf_row = QtWidgets.QHBoxLayout(gpf_group)
        gpf_browse = QtWidgets.QPushButton("Autodock GPF File:")
        self.gpf_file_location = QtWidgets.QLineEdit(default_settings['gpf_file_name'])
        gpf_browse.clicked.connect(
            lambda: self._browse_file_into(
                self.gpf_file_location, "Choose AutoDock GPF File", "Grid Parameter File (*.gpf);;All Files (*)", save=True
            )
        )
        gpf_load = QtWidgets.QPushButton("Load")
        gpf_load.clicked.connect(self.load_gpf_file)
        gpf_save = QtWidgets.QPushButton("Save")
        gpf_save.clicked.connect(self.save_gpf_file)
        gpf_row.addWidget(gpf_browse)
        gpf_row.addWidget(self.gpf_file_location, 1)
        gpf_row.addWidget(gpf_load)
        gpf_row.addWidget(gpf_save)
        layout.addWidget(gpf_group)

        # Vina Config File
        cfg_group = QtWidgets.QGroupBox("Config File")
        cfg_row = QtWidgets.QHBoxLayout(cfg_group)
        cfg_browse = QtWidgets.QPushButton("VINA config File:")
        self.config_file_location = QtWidgets.QLineEdit(default_settings['config_file_name'])
        cfg_browse.clicked.connect(
            lambda: self._browse_file_into(
                self.config_file_location, "Choose Vina Config File", "Vina Config File (*.txt);;All Files (*)", save=True
            )
        )
        cfg_load = QtWidgets.QPushButton("Load")
        cfg_load.clicked.connect(self.load_config_file)
        cfg_save = QtWidgets.QPushButton("Save")
        cfg_save.clicked.connect(self.save_config_file)
        cfg_row.addWidget(cfg_browse)
        cfg_row.addWidget(self.config_file_location, 1)
        cfg_row.addWidget(cfg_load)
        cfg_row.addWidget(cfg_save)
        layout.addWidget(cfg_group)

        layout.addStretch(1)
        self.notebook.addTab(page, "Grid Settings")

    #------------------------------------------------------------------
    # TAB 3: RECEPTOR
    #------------------------------------------------------------------

    def _build_receptor_page(self):
        page = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(page)
        layout.setSpacing(8)

        top_group = QtWidgets.QGroupBox("Selections")
        top_row = QtWidgets.QHBoxLayout(top_group)
        imp_btn = QtWidgets.QPushButton("Import Selections")
        imp_btn.clicked.connect(self.import_selections)
        rec_browse = QtWidgets.QPushButton("Receptor:")
        self.receptor_pdbqt_location = QtWidgets.QLineEdit("")
        rec_browse.clicked.connect(
            lambda: self._browse_file_into(
                self.receptor_pdbqt_location, "Select Receptor PDBQT", "PDBQT File (*.pdbqt);;All Files (*)"
            )
        )
        rec_load = QtWidgets.QPushButton("Load")
        rec_load.clicked.connect(self.load_receptor_pdbqt)
        top_row.addWidget(imp_btn)
        top_row.addWidget(rec_browse)
        top_row.addWidget(self.receptor_pdbqt_location, 1)
        top_row.addWidget(rec_load)
        layout.addWidget(top_group)

        center_group = QtWidgets.QGroupBox("Receptor Preparation")
        center_h = QtWidgets.QHBoxLayout(center_group)
        center_h.setSpacing(8)

        # PyMOL Selections
        sel_col = QtWidgets.QVBoxLayout()
        sel_col.addWidget(QtWidgets.QLabel("PyMOL Selections"))
        self.selection_list = QtWidgets.QListWidget()
        self.selection_list.addItems(self._get_pymol_selections())
        sel_col.addWidget(self.selection_list)
        center_h.addLayout(sel_col, 1)

        # Action buttons
        btn_col = QtWidgets.QVBoxLayout()
        btn_col.setSpacing(6)
        btn_col.addSpacing(20)
        for label, slot in (
            ("Generate Receptor ->", self.generate_receptor),
            ("Select as Flexible ->", self.select_flexible_residues),
            ("Remove Receptor", self.remove_receptor),
            ("Remove Flexible", self.remove_flexible_residues),
            ("Remove All", self.remove_all_receptors),
        ):
            b = QtWidgets.QPushButton(label)
            b.clicked.connect(slot)
            btn_col.addWidget(b)
        btn_col.addStretch(1)
        center_h.addLayout(btn_col)

        # Receptors
        rec_col = QtWidgets.QVBoxLayout()
        rec_col.addWidget(QtWidgets.QLabel("Receptors"))
        self.receptor_list = QtWidgets.QListWidget()
        self.receptor_list.currentTextChanged.connect(self._on_receptor_selected)
        rec_col.addWidget(self.receptor_list)
        center_h.addLayout(rec_col, 1)

        # Flexible Residues
        flex_col = QtWidgets.QVBoxLayout()
        flex_col.addWidget(QtWidgets.QLabel("Flexible Residues"))
        self.flexible_residues_list = QtWidgets.QListWidget()
        flex_col.addWidget(self.flexible_residues_list)
        center_h.addLayout(flex_col, 1)

        layout.addWidget(center_group, 1)

        log_group = QtWidgets.QGroupBox("Log")
        log_layout = QtWidgets.QVBoxLayout(log_group)
        self.receptor_page_log_text = _make_log_box(receptor_prep_text, min_height=160)
        log_layout.addWidget(self.receptor_page_log_text)
        layout.addWidget(log_group, 1)

        self.notebook.addTab(page, "Receptor")

    #------------------------------------------------------------------
    # TAB 4: LIGANDS
    #------------------------------------------------------------------

    def _build_ligand_page(self):
        page = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(page)
        layout.setSpacing(8)

        top_group = QtWidgets.QGroupBox("Selections")
        top_row = QtWidgets.QHBoxLayout(top_group)
        imp_sel_btn = QtWidgets.QPushButton("Import Selections")
        imp_sel_btn.clicked.connect(self.import_selections)
        lig_browse = QtWidgets.QPushButton("Ligands:")
        self.ligand_dir_location = QtWidgets.QLineEdit("")
        lig_browse.clicked.connect(
            lambda: self._browse_dir_into(self.ligand_dir_location, "Select Ligands Directory")
        )
        lig_imp = QtWidgets.QPushButton("Import")
        lig_imp.clicked.connect(self.import_ligands)
        top_row.addWidget(imp_sel_btn)
        top_row.addWidget(lig_browse)
        top_row.addWidget(self.ligand_dir_location, 1)
        top_row.addWidget(lig_imp)
        layout.addWidget(top_group)

        center_group = QtWidgets.QGroupBox("Ligand Preparation")
        center_h = QtWidgets.QHBoxLayout(center_group)
        center_h.setSpacing(8)

        # PyMOL Selections
        lsel_col = QtWidgets.QVBoxLayout()
        lsel_col.addWidget(QtWidgets.QLabel("PyMOL Selections"))
        self.ligand_selection_list = QtWidgets.QListWidget()
        self.ligand_selection_list.addItems(self._get_pymol_selections())
        self.ligand_selection_list.itemClicked.connect(lambda item: self.save_as_ligand_pdb(item.text()))
        lsel_col.addWidget(self.ligand_selection_list)
        center_h.addLayout(lsel_col, 1)

        # Ligand List
        llist_col = QtWidgets.QVBoxLayout()
        llist_col.addWidget(QtWidgets.QLabel("Ligand List"))
        self.ligand_list = QtWidgets.QListWidget()
        self.ligand_list.itemClicked.connect(lambda item: self.ligand_info(item.text()))
        llist_col.addWidget(self.ligand_list)
        center_h.addLayout(llist_col, 1)

        # Action buttons
        btn_col = QtWidgets.QVBoxLayout()
        btn_col.setSpacing(6)
        btn_col.addSpacing(20)
        for label, slot in (
            ("Generate Ligand ->", self.generate_ligand),
            ("Remove Ligand", self.remove_ligand),
            ("Display Ligand", self.display_ligand),
            ("Generate All", self.generate_all_ligands),
            ("Remove All", self.remove_all_ligands),
        ):
            b = QtWidgets.QPushButton(label)
            b.clicked.connect(slot)
            btn_col.addWidget(b)
        btn_col.addStretch(1)
        center_h.addLayout(btn_col)

        # Prepared Ligands
        lpdbqt_col = QtWidgets.QVBoxLayout()
        lpdbqt_col.addWidget(QtWidgets.QLabel("Prepared Ligands"))
        self.ligand_pdbqt_list = QtWidgets.QListWidget()
        self.ligand_pdbqt_list.itemClicked.connect(lambda item: self.ligand_info(item.text()))
        lpdbqt_col.addWidget(self.ligand_pdbqt_list)
        center_h.addLayout(lpdbqt_col, 1)

        layout.addWidget(center_group, 1)

        log_group = QtWidgets.QGroupBox("Log")
        log_layout = QtWidgets.QVBoxLayout(log_group)
        self.ligand_page_log_text = _make_log_box(ligand_prep_text, min_height=160)
        log_layout.addWidget(self.ligand_page_log_text)
        layout.addWidget(log_group, 1)

        self.notebook.addTab(page, "Ligands")

    #------------------------------------------------------------------
    # TAB 5: DOCKING
    #------------------------------------------------------------------

    def _build_docking_page(self):
        page = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(page)
        layout.setSpacing(8)

        top_group = QtWidgets.QGroupBox("Docking Parameters")
        top_grid = QtWidgets.QGridLayout(top_group)
        top_grid.setSpacing(8)

        top_grid.addWidget(QtWidgets.QLabel("Receptor"), 0, 0)
        self.docking_receptor_rigid_list = QtWidgets.QComboBox()
        top_grid.addWidget(self.docking_receptor_rigid_list, 1, 0)

        top_grid.addWidget(QtWidgets.QLabel("Flexible sidechains"), 0, 1)
        self.docking_receptor_flexible_list = QtWidgets.QComboBox()
        self.docking_receptor_flexible_list.addItems(['No', 'Yes'])
        top_grid.addWidget(self.docking_receptor_flexible_list, 1, 1)

        top_grid.addWidget(QtWidgets.QLabel("Ligands"), 0, 2)
        self.docking_ligand_list = QtWidgets.QComboBox()
        self.docking_ligand_list.addItem('All')
        top_grid.addWidget(self.docking_ligand_list, 1, 2)

        top_grid.addWidget(QtWidgets.QLabel("# Poses"), 0, 3)
        self.docking_nposes_list = QtWidgets.QComboBox()
        self.docking_nposes_list.addItems([str(i) for i in range(1, 101)])
        self.docking_nposes_list.setCurrentIndex(9)  # default 10
        top_grid.addWidget(self.docking_nposes_list, 1, 3)

        top_grid.addWidget(QtWidgets.QLabel("Exhaustiveness"), 0, 4)
        self.vina_exhaustiveness_spin = _make_int_spin(1, 256, 1, 8)
        top_grid.addWidget(self.vina_exhaustiveness_spin, 1, 4)

        top_grid.addWidget(QtWidgets.QLabel("Vina Scoring"), 0, 5)
        self.vina_scoring_combo = QtWidgets.QComboBox()
        self.vina_scoring_combo.addItems(['vina (default)', 'vinardo (Vina 1.2+)', 'ad4 (Vina 1.2+)'])
        top_grid.addWidget(self.vina_scoring_combo, 1, 5)

        layout.addWidget(top_group)

        ad_group = QtWidgets.QGroupBox("AutoDock 4")
        ad_row = QtWidgets.QHBoxLayout(ad_group)
        ad_row.setSpacing(8)
        for label, slot in (
            ("Run AutoGrid", self.run_autogrid),
            ("Run AutoDock", self.run_autodock),
            ("Write AutoDock Input File(s)", self.write_autodock_input_files),
        ):
            b = QtWidgets.QPushButton(label)
            b.clicked.connect(slot)
            ad_row.addWidget(b)
        layout.addWidget(ad_group)

        vina_group = QtWidgets.QGroupBox("AutoDock Vina (1.1.2 / 1.2.x)")
        vina_row = QtWidgets.QHBoxLayout(vina_group)
        vina_row.setSpacing(8)
        run_vina_btn = QtWidgets.QPushButton("Run Vina")
        run_vina_btn.setObjectName("adPrimaryBtn")
        run_vina_btn.clicked.connect(lambda: self.run_vina(write_only=False))
        write_vina_btn = QtWidgets.QPushButton("Write Vina Input File(s)")
        write_vina_btn.clicked.connect(self.write_vina_input_files)
        vina_row.addWidget(run_vina_btn)
        vina_row.addWidget(write_vina_btn)
        layout.addWidget(vina_group)

        log_group = QtWidgets.QGroupBox("Log")
        log_layout = QtWidgets.QVBoxLayout(log_group)
        self.docking_page_log_text = _make_log_box(transfer_docking_text['log'], min_height=260)
        log_layout.addWidget(self.docking_page_log_text)
        layout.addWidget(log_group, 1)

        self.notebook.addTab(page, "Docking")

    #------------------------------------------------------------------
    # TAB 6: VIEW POSES
    #------------------------------------------------------------------

    def _build_pose_viewer_page(self):
        page = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(page)
        layout.setSpacing(8)

        top_group = QtWidgets.QGroupBox("File")
        top_row = QtWidgets.QHBoxLayout(top_group)
        browse_btn = QtWidgets.QPushButton("Browse:")
        self.pose_file_location = QtWidgets.QLineEdit(default_settings['dlg_input_file'])
        browse_btn.clicked.connect(
            lambda: self._browse_file_into(
                self.pose_file_location, "Select Docked Poses File",
                "Docking Files (*.pdbqt *.dlg);;PDBQT File (*.pdbqt);;DLG File (*.dlg);;All Files (*)"
            )
        )
        load_btn = QtWidgets.QPushButton("Load")
        load_btn.setObjectName("adPrimaryBtn")
        load_btn.clicked.connect(lambda: self.load_ligand_file(update=True))
        load_all_btn = QtWidgets.QPushButton("Load All")
        load_all_btn.clicked.connect(self.load_all_ligand_files)
        top_row.addWidget(browse_btn)
        top_row.addWidget(self.pose_file_location, 1)
        top_row.addWidget(load_btn)
        top_row.addWidget(load_all_btn)
        layout.addWidget(top_group)

        poses_group = QtWidgets.QGroupBox("Poses")
        poses_layout = QtWidgets.QVBoxLayout(poses_group)
        self.pose_viewer_notebook = QtWidgets.QTabWidget()
        poses_layout.addWidget(self.pose_viewer_notebook)
        layout.addWidget(poses_group, 1)

        disp_group = QtWidgets.QGroupBox("Display Options")
        disp_v = QtWidgets.QVBoxLayout(disp_group)

        modes_row = QtWidgets.QHBoxLayout()
        modes_row.addWidget(QtWidgets.QLabel("Display mode:"))
        self.ligand_display_checkboxes = {}
        for entry in ('lines', 'sticks', 'spheres', 'surface', 'mesh'):
            cb = QtWidgets.QCheckBox(entry)
            cb.setChecked(self.ligand_display_mode[entry])
            cb.toggled.connect(lambda checked, name=entry: self.ligand_display_mode_changed(name, checked))
            self.ligand_display_checkboxes[entry] = cb
            modes_row.addWidget(cb)
        modes_row.addStretch(1)
        disp_v.addLayout(modes_row)

        action_row = QtWidgets.QHBoxLayout()
        self.pose_show_selected_radio = QtWidgets.QRadioButton("Show Selected")
        self.pose_show_selected_radio.setChecked(True)
        self.pose_hide_selected_radio = QtWidgets.QRadioButton("Hide Selected")
        action_row.addWidget(self.pose_show_selected_radio)
        action_row.addWidget(self.pose_hide_selected_radio)
        action_row.addStretch(1)
        disp_v.addLayout(action_row)

        layout.addWidget(disp_group)
        self.notebook.addTab(page, "View Poses")

    #------------------------------------------------------------------
    # TAB 7: SCORE / RANK
    #------------------------------------------------------------------

    def _build_rank_page(self):
        page = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(page)
        layout.setSpacing(8)

        self.score_table = ScoreTable()
        layout.addWidget(self.score_table, 1)

        radio_row = QtWidgets.QHBoxLayout()
        self.rank_show_all_radio = QtWidgets.QRadioButton("Show All Poses")
        self.rank_show_all_radio.setChecked(True)
        self.rank_show_best_radio = QtWidgets.QRadioButton("Show Only Best Pose")
        self.rank_show_all_radio.toggled.connect(lambda checked: checked and self.update_score_table('Show All Poses'))
        self.rank_show_best_radio.toggled.connect(lambda checked: checked and self.update_score_table('Show Only Best Pose'))
        radio_row.addStretch(1)
        radio_row.addWidget(self.rank_show_all_radio)
        radio_row.addSpacing(16)
        radio_row.addWidget(self.rank_show_best_radio)
        radio_row.addStretch(1)
        layout.addLayout(radio_row)

        # Export DAT
        dat_group = QtWidgets.QGroupBox("Export scores as data file")
        dat_row = QtWidgets.QHBoxLayout(dat_group)
        dat_browse = QtWidgets.QPushButton("Filename:")
        self.rank_dat_file_location = QtWidgets.QLineEdit(default_settings['rank_dat_file_name'])
        dat_browse.clicked.connect(
            lambda: self._browse_file_into(
                self.rank_dat_file_location, "Export Scores DAT", "Data File (*.dat);;All Files (*)", save=True
            )
        )
        dat_export = QtWidgets.QPushButton("Export")
        dat_export.clicked.connect(self.export_score_dat_file)
        dat_row.addWidget(dat_browse)
        dat_row.addWidget(self.rank_dat_file_location, 1)
        dat_row.addWidget(dat_export)
        layout.addWidget(dat_group)

        # Export CSV
        csv_group = QtWidgets.QGroupBox("Export scores as CSV file")
        csv_row = QtWidgets.QHBoxLayout(csv_group)
        csv_browse = QtWidgets.QPushButton("Filename:")
        self.rank_csv_file_location = QtWidgets.QLineEdit(default_settings['rank_csv_file_name'])
        csv_browse.clicked.connect(
            lambda: self._browse_file_into(
                self.rank_csv_file_location, "Export Scores CSV", "CSV File (*.csv);;All Files (*)", save=True
            )
        )
        csv_export = QtWidgets.QPushButton("Export")
        csv_export.clicked.connect(self.export_score_csv_file)
        csv_row.addWidget(csv_browse)
        csv_row.addWidget(self.rank_csv_file_location, 1)
        csv_row.addWidget(csv_export)
        layout.addWidget(csv_group)

        # Export PDB
        pdb_group = QtWidgets.QGroupBox("Export poses as PDB file")
        pdb_row = QtWidgets.QHBoxLayout(pdb_group)
        pdb_browse = QtWidgets.QPushButton("Filename:")
        self.rank_pose_file_location = QtWidgets.QLineEdit(default_settings['rank_pose_file_name'])
        pdb_browse.clicked.connect(
            lambda: self._browse_file_into(
                self.rank_pose_file_location, "Export Poses PDB", "PDB File (*.pdb);;All Files (*)", save=True
            )
        )
        pdb_export = QtWidgets.QPushButton("Export")
        pdb_export.clicked.connect(self.export_score_pose_file)
        pdb_row.addWidget(pdb_browse)
        pdb_row.addWidget(self.rank_pose_file_location, 1)
        pdb_row.addWidget(pdb_export)
        layout.addWidget(pdb_group)

        self.notebook.addTab(page, "Score/Rank")

    #------------------------------------------------------------------
    # TAB 8: GRID MAPS
    #------------------------------------------------------------------

    def _build_map_viewer_page(self):
        page = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(page)
        layout.setSpacing(8)

        top_group = QtWidgets.QGroupBox("Grid Map")
        top_row = QtWidgets.QHBoxLayout(top_group)
        browse_btn = QtWidgets.QPushButton("Browse:")
        self.map_file_location = QtWidgets.QLineEdit(default_settings['map_input_file'])
        browse_btn.clicked.connect(
            lambda: self._browse_file_into(
                self.map_file_location, "Select AutoDock Grid Map", "AutoDock Map File (*.map);;All Files (*)"
            )
        )
        load_btn = QtWidgets.QPushButton("Load")
        load_btn.setObjectName("adPrimaryBtn")
        load_btn.clicked.connect(self.load_grid_map)
        top_row.addWidget(browse_btn)
        top_row.addWidget(self.map_file_location, 1)
        top_row.addWidget(load_btn)
        layout.addWidget(top_group)

        maps_group = QtWidgets.QGroupBox("Maps")
        maps_layout = QtWidgets.QVBoxLayout(maps_group)
        self.map_viewer_notebook = QtWidgets.QTabWidget()
        maps_layout.addWidget(self.map_viewer_notebook)
        layout.addWidget(maps_group, 1)

        self.notebook.addTab(page, "Grid Maps")

    #------------------------------------------------------------------
    # GRID SETTINGS FUNCTIONS
    #------------------------------------------------------------------

    def _update_box_size_label(self):
        sp = self.grid_spacing_spin.value()
        sx = self.n_points_X_spin.value() * sp
        sy = self.n_points_Y_spin.value() * sp
        sz = self.n_points_Z_spin.value() * sp
        self.box_size_label.setText("%.2f x %.2f x %.2f" % (sx, sy, sz))

    def _on_grid_spacing_changed(self, _val):
        self._update_box_size_label()
        if self.box_is_on_display:
            self.grid_center_coord_radio.setChecked(True)
            self.show_box()

    def _on_n_points_changed(self, _val):
        self._update_box_size_label()
        if self.box_is_on_display:
            self.grid_center_coord_radio.setChecked(True)
            self.show_box()

    def _on_box_style_changed(self, _val):
        if self.box_is_on_display:
            self.grid_center_coord_radio.setChecked(True)
            self.show_box()

    def _on_grid_center_spin_changed(self, _val):
        if self.box_is_on_display:
            self.grid_center_coord_radio.setChecked(True)
            self.show_box()

    def calculate_grid_center(self):
        if self.grid_center_sel_radio.isChecked():
            sel = self.grid_center_selection_entry.text().strip()
            if sel:
                stored.xyz = []
                cmd.iterate_state(1, sel, "stored.xyz.append([x,y,z])")
                if stored.xyz:
                    xx = float(average([a[0] for a in stored.xyz]))
                    yy = float(average([a[1] for a in stored.xyz]))
                    zz = float(average([a[2] for a in stored.xyz]))
                    for spin, val in zip(self.grid_center_spins, (xx, yy, zz)):
                        spin.blockSignals(True)
                        spin.setValue(round(val, 2))
                        spin.blockSignals(False)
            else:
                self.grid_center_coord_radio.setChecked(True)

    def grid_center_from_selection_changed(self):
        self.grid_center_sel_radio.setChecked(True)
        self.show_box()
        self.grid_center_selection_entry.clear()

    def select_atoms_within_binding_site(self):
        if not hasattr(self, 'box_coords'):
            self.calculate_box()
        m = cmd.get_model("polymer")
        xmin, xmax = self.box_coords[0]
        ymin, ymax = self.box_coords[1]
        zmin, zmax = self.box_coords[2]
        lst = [
            a for a in m.atom
            if xmin <= a.coord[0] <= xmax
            and ymin <= a.coord[1] <= ymax
            and zmin <= a.coord[2] <= zmax
        ]
        by_id = [a.id for a in lst]
        if len(by_id) > 0:
            cmd.select("binding_site", "ID %d" % by_id[0])
            for idx in by_id[1:]:
                cmd.select("binding_site", "binding_site or ID %d" % idx)
            self.set_status("Selector 'binding_site' created with %d atoms" % len(by_id))
            self.import_selections()

    def show_box(self):
        self.calculate_grid_center()
        self.show_crisscross()
        self.calculate_box()

    def hide_box(self):
        cmd.delete("box")
        cmd.delete("wirebox")
        cmd.delete("grid_center")
        self.box_is_on_display = False

    def change_box_color(self):
        init = QtGui.QColor.fromRgbF(*self.box_color)
        color = QtWidgets.QColorDialog.getColor(init, self, "Choose box color")
        if color.isValid():
            self.box_color = [color.red() / 255.0, color.green() / 255.0, color.blue() / 255.0]
        self.show_box()

    def load_gpf_file(self):
        filename = self.gpf_file_location.text().strip()
        fp = self.fileopen(filename, 'r')
        if not fp:
            return
        with fp:
            lst = [line.strip() for line in fp if line.strip()]
        for line in lst:
            entr = line.split()
            if entr[0] == 'npts' and len(entr) >= 4:
                self.n_points_X_spin.blockSignals(True)
                self.n_points_Y_spin.blockSignals(True)
                self.n_points_Z_spin.blockSignals(True)
                self.n_points_X_spin.setValue(int(float(entr[1])))
                self.n_points_Y_spin.setValue(int(float(entr[2])))
                self.n_points_Z_spin.setValue(int(float(entr[3])))
                self.n_points_X_spin.blockSignals(False)
                self.n_points_Y_spin.blockSignals(False)
                self.n_points_Z_spin.blockSignals(False)
            elif entr[0] == 'spacing' and len(entr) >= 2:
                self.grid_spacing_spin.blockSignals(True)
                self.grid_spacing_spin.setValue(float(entr[1]))
                self.grid_spacing_spin.blockSignals(False)
            elif entr[0] == 'gridcenter' and len(entr) >= 4 and entr[1] != 'auto':
                for spin, v in zip(self.grid_center_spins, entr[1:4]):
                    spin.blockSignals(True)
                    spin.setValue(float(v))
                    spin.blockSignals(False)
        self._update_box_size_label()
        self.set_status('Reading box info from %s' % filename)
        self.grid_center_coord_radio.setChecked(True)
        self.calculate_box()

    def save_gpf_file(self):
        filename = self.gpf_file_location.text().strip()
        fp = self.fileopen(filename, 'w')
        if not fp:
            return
        with fp:
            print('npts %d %d %d' % (
                int(self.n_points_X_spin.value()),
                int(self.n_points_Y_spin.value()),
                int(self.n_points_Z_spin.value()),
            ), file=fp)
            print('spacing %5.3f' % self.grid_spacing_spin.value(), file=fp)
            print('gridcenter  %8.3f %8.3f %8.3f' % (
                self.grid_center_spins[0].value(),
                self.grid_center_spins[1].value(),
                self.grid_center_spins[2].value(),
            ), file=fp)
        self.set_status('Wrote box info to %s' % filename)

    def load_config_file(self):
        filename = self.config_file_location.text().strip()
        fp = self.fileopen(filename, 'r')
        if not fp:
            return
        spacing = self.grid_spacing_spin.value()
        with fp:
            lst = [line.strip() for line in fp if line.strip() and not line.strip().startswith('#')]
        for line in lst:
            if '=' not in line:
                continue
            key, val = [x.strip() for x in line.split('=', 1)]
            try:
                if key == 'center_x':
                    self.grid_center_spins[0].blockSignals(True)
                    self.grid_center_spins[0].setValue(float(val))
                    self.grid_center_spins[0].blockSignals(False)
                elif key == 'center_y':
                    self.grid_center_spins[1].blockSignals(True)
                    self.grid_center_spins[1].setValue(float(val))
                    self.grid_center_spins[1].blockSignals(False)
                elif key == 'center_z':
                    self.grid_center_spins[2].blockSignals(True)
                    self.grid_center_spins[2].setValue(float(val))
                    self.grid_center_spins[2].blockSignals(False)
                elif key == 'size_x':
                    self.n_points_X_spin.blockSignals(True)
                    self.n_points_X_spin.setValue(max(1, int(round(float(val) / spacing))))
                    self.n_points_X_spin.blockSignals(False)
                elif key == 'size_y':
                    self.n_points_Y_spin.blockSignals(True)
                    self.n_points_Y_spin.setValue(max(1, int(round(float(val) / spacing))))
                    self.n_points_Y_spin.blockSignals(False)
                elif key == 'size_z':
                    self.n_points_Z_spin.blockSignals(True)
                    self.n_points_Z_spin.setValue(max(1, int(round(float(val) / spacing))))
                    self.n_points_Z_spin.blockSignals(False)
            except ValueError:
                pass
        self._update_box_size_label()
        self.set_status('Reading box info from %s' % filename)
        self.grid_center_coord_radio.setChecked(True)
        self.calculate_box()

    def save_config_file(self):
        filename = self.config_file_location.text().strip()
        fp = self.fileopen(filename, 'w')
        if not fp:
            return
        spacing = self.grid_spacing_spin.value()
        size_x = self.n_points_X_spin.value() * spacing
        size_y = self.n_points_Y_spin.value() * spacing
        size_z = self.n_points_Z_spin.value() * spacing
        with fp:
            print("size_x = %6.2f" % size_x, file=fp)
            print("size_y = %6.2f" % size_y, file=fp)
            print("size_z = %6.2f" % size_z, file=fp)
            print("center_x = %6.2f" % self.grid_center_spins[0].value(), file=fp)
            print("center_y = %6.2f" % self.grid_center_spins[1].value(), file=fp)
            print("center_z = %6.2f" % self.grid_center_spins[2].value(), file=fp)
        self.set_status('Wrote box info to %s' % filename)

    def show_crisscross(self):
        center = [s.value() for s in self.grid_center_spins]
        cmd.delete("grid_center")
        self.crisscross(center[0], center[1], center[2], 0.5, "grid_center")

    def crisscross(self, x, y, z, d, name="crisscross"):
        obj = [
            LINEWIDTH, 3,
            BEGIN, LINE_STRIP,
            VERTEX, float(x - d), float(y), float(z),
            VERTEX, float(x + d), float(y), float(z),
            END,
            BEGIN, LINE_STRIP,
            VERTEX, float(x), float(y - d), float(z),
            VERTEX, float(x), float(y + d), float(z),
            END,
            BEGIN, LINE_STRIP,
            VERTEX, float(x), float(y), float(z - d),
            VERTEX, float(x), float(y), float(z + d),
            END,
        ]
        view = cmd.get_view()
        cmd.load_cgo(obj, name)
        cmd.set_view(view)

    def calculate_box(self):
        x, y, z = [s.value() for s in self.grid_center_spins]
        xpts = int(self.n_points_X_spin.value())
        ypts = int(self.n_points_Y_spin.value())
        zpts = int(self.n_points_Z_spin.value())
        spacing = self.grid_spacing_spin.value()
        cylinder_size = self.box_cylinder_size_spin.value()

        size = [xpts * spacing, ypts * spacing, zpts * spacing]
        self.box_coords = [
            [x - size[0] / 2.0, x + size[0] / 2.0],
            [y - size[1] / 2.0, y + size[1] / 2.0],
            [z - size[2] / 2.0, z + size[2] / 2.0],
        ]
        cmd.delete('box')
        cmd.delete('wirebox')
        if self.box_mode_cylinder_radio.isChecked():
            self.display_box(self.box_coords, cylinder_size)
        else:
            self.display_wire_box(self.box_coords)
        self.box_is_on_display = True

    def display_box(self, box, cylinder_size):
        view = cmd.get_view()
        name = "box"
        obj = []
        color = self.box_color
        for i in range(2):
            for k in range(2):
                for j in range(2):
                    if i != 1:
                        obj.append(CYLINDER)
                        obj.extend([box[0][i], box[1][j], box[2][k]])
                        obj.extend([box[0][i + 1], box[1][j], box[2][k]])
                        obj.append(cylinder_size)
                        obj.extend(color)
                        obj.extend(color)
                        obj.append(COLOR)
                        obj.extend(color)
                        obj.append(SPHERE)
                        obj.extend([box[0][i], box[1][j], box[2][k], cylinder_size])
                    if j != 1:
                        obj.append(CYLINDER)
                        obj.extend([box[0][i], box[1][j], box[2][k]])
                        obj.extend([box[0][i], box[1][j + 1], box[2][k]])
                        obj.append(cylinder_size)
                        obj.extend(color)
                        obj.extend(color)
                        obj.append(COLOR)
                        obj.extend(color)
                        obj.append(SPHERE)
                        obj.extend([box[0][i], box[1][j + 1], box[2][k], cylinder_size])
                    if k != 1:
                        obj.append(CYLINDER)
                        obj.extend([box[0][i], box[1][j], box[2][k]])
                        obj.extend([box[0][i], box[1][j], box[2][k + 1]])
                        obj.append(cylinder_size)
                        obj.extend(color)
                        obj.extend(color)
                        obj.append(COLOR)
                        obj.extend(color)
                        obj.append(SPHERE)
                        obj.extend([box[0][i], box[1][j], box[2][k + 1], cylinder_size])
        axes = [[2.0, 0.0, 0.0], [0.0, 2.0, 0.0], [0.0, 0.0, 2.0]]
        xpos = [box[0][1] + (box[0][1] - box[0][0]) / 5.0, box[1][0], box[2][0]]
        cyl_text(obj, plain, xpos, 'X', 0.10, axes=axes)
        ypos = [box[0][0], box[1][1] + (box[1][1] - box[1][0]) / 5.0, box[2][0]]
        cyl_text(obj, plain, ypos, 'Y', 0.10, axes=axes)
        zpos = [box[0][0], box[1][0], box[2][1] + (box[2][1] - box[2][0]) / 5.0]
        cyl_text(obj, plain, zpos, 'Z', 0.10, axes=axes)
        cmd.load_cgo(obj, name)
        cmd.set_view(view)

    def display_wire_box(self, box):
        cmd.delete("wirebox")
        color = self.box_color
        view = cmd.get_view()
        spacing = self.box_mesh_grid_spin.value()
        lwidth = self.box_line_width_spin.value()
        xpts = int(round((box[0][1] - box[0][0]) / spacing)) + 1
        ypts = int(round((box[1][1] - box[1][0]) / spacing)) + 1
        zpts = int(round((box[2][1] - box[2][0]) / spacing)) + 1
        obj = []
        for i in range(xpts):
            for k in range(ypts):
                obj.extend([BEGIN, LINE_STRIP, COLOR] + list(color))
                for j in range(zpts):
                    obj.append(VERTEX)
                    obj.extend([box[0][0] + spacing * i, box[1][0] + spacing * k, box[2][0] + spacing * j])
                obj.append(END)
        for i in range(xpts):
            for j in range(zpts):
                obj.extend([BEGIN, LINE_STRIP, COLOR] + list(color))
                for k in range(ypts):
                    obj.append(VERTEX)
                    obj.extend([box[0][0] + spacing * i, box[1][0] + spacing * k, box[2][0] + spacing * j])
                obj.append(END)
        for j in range(zpts):
            for i in range(xpts):
                obj.extend([BEGIN, LINE_STRIP, COLOR] + list(color))
                for k in range(ypts):
                    obj.append(VERTEX)
                    obj.extend([box[0][0] + spacing * i, box[1][0] + spacing * k, box[2][0] + spacing * j])
                obj.append(END)
        for j in range(zpts):
            for k in range(ypts):
                obj.extend([BEGIN, LINE_STRIP, COLOR] + list(color))
                for i in range(xpts):
                    obj.append(VERTEX)
                    obj.extend([box[0][0] + spacing * i, box[1][0] + spacing * k, box[2][0] + spacing * j])
                obj.append(END)
        cmd.load_cgo(obj, "wirebox")
        cmd.set("cgo_line_width", lwidth)
        cmd.set_view(view)

    #------------------------------------------------------------------
    # CONFIGURATION & COMMAND HELPERS
    #------------------------------------------------------------------

    def work_dir(self):
        d = self.work_path_location.text().strip()
        target = os.path.normpath(d) if d else tmp_dir
        os.makedirs(target, exist_ok=True)
        return target

    def _adt_command(self, script_name, args):
        tools_path = self.autodock_tools_location.text().strip()
        util_program = os.path.join(tools_path, script_name) if tools_path else script_name
        py_exe = _find_mgltools_python(tools_path)
        if py_exe:
            return [py_exe, util_program] + list(args)
        return [util_program] + list(args)

    @staticmethod
    def _format_cmd(cmd_args):
        if isinstance(cmd_args, str):
            return cmd_args
        return ' '.join('"%s"' % a if (' ' in str(a) or '\t' in str(a)) else str(a) for a in cmd_args)

    @staticmethod
    def _resolve_executable(exe_path):
        exe_path = exe_path.strip()
        if not exe_path:
            return None
        if os.path.isfile(exe_path):
            return os.path.normpath(os.path.abspath(exe_path))
        found = shutil.which(exe_path)
        return os.path.normpath(found) if found else None

    def read_plugin_config_file(self):
        config_file_name = os.path.join(tmp_dir, "pymol_autodock_plugin.conf")
        self.config_settings = {
            'autodock_tools_path': '',
            'autogrid_exe': '',
            'autodock_exe': '',
            'vina_exe': '',
            'work_path_location': tmp_dir,
        }
        if os.path.isfile(config_file_name):
            self.set_status('Reading configuration file: %s' % config_file_name)
            fp = self.fileopen(config_file_name, 'r')
            if fp:
                with fp:
                    for line in fp:
                        stripped = line.strip()
                        if stripped and not stripped.startswith('#') and '=' in stripped:
                            key, val = stripped.split('=', 1)
                            self.config_settings[key.strip()] = val.strip()
            self.autogrid_location.setText(self.config_settings['autogrid_exe'])
            self.autodock_location.setText(self.config_settings['autodock_exe'])
            self.vina_location.setText(self.config_settings['vina_exe'])
            self.autodock_tools_location.setText(self.config_settings['autodock_tools_path'])
            self.work_path_location.setText(self.config_settings['work_path_location'] or tmp_dir)
        else:
            self.set_status('Configuration file not found')
        return self.config_settings

    def save_plugin_config_file(self):
        config_file_name = os.path.join(tmp_dir, "pymol_autodock_plugin.conf")
        fp = self.fileopen(config_file_name, 'w')
        if not fp:
            return
        self.config_settings['autogrid_exe'] = self.autogrid_location.text().strip()
        self.config_settings['autodock_exe'] = self.autodock_location.text().strip()
        self.config_settings['vina_exe'] = self.vina_location.text().strip()
        self.config_settings['autodock_tools_path'] = self.autodock_tools_location.text().strip()
        self.config_settings['work_path_location'] = self.work_path_location.text().strip()
        with fp:
            print('#========================================', file=fp)
            print('# Autodock/Vina Plugin configuration file', file=fp)
            for key, val in self.config_settings.items():
                print(key, '=', val, file=fp)
        self.set_status('Wrote configuration file %s' % config_file_name)

    def ligand_display_mode_changed(self, button_name, pressed):
        self.ligand_display_mode[button_name] = bool(pressed)
        action = 'Enabled' if pressed else 'Disabled'
        self.set_status('%s ligand display mode <%s>' % (action, button_name))

    #------------------------------------------------------------------
    # RECEPTOR FUNCTIONS
    #------------------------------------------------------------------

    @staticmethod
    def _get_pymol_selections():
        lst = list(cmd.get_names("selections")) + list(cmd.get_names())
        for skip in ('grid_center', 'box', 'wirebox'):
            while skip in lst:
                lst.remove(skip)
        return lst

    def import_selections(self):
        lst = self._get_pymol_selections()
        self.selection_list.clear()
        self.selection_list.addItems(lst)
        self.ligand_selection_list.clear()
        self.ligand_selection_list.addItems(lst)

    def _on_receptor_selected(self, sel):
        if not sel or sel not in self.receptor_dic:
            return
        receptor_object = self.receptor_dic[sel]
        lst = []
        for key, val in receptor_object.flexible_residues.items():
            for resn, resi in val:
                lst.append("%s:%4d %s" % (key, resn, resi))
        self.flexible_residues_list.clear()
        self.flexible_residues_list.addItems(lst)
        _append_log(self.receptor_page_log_text, receptor_object.info())
        idx = self.docking_receptor_rigid_list.findText(sel)
        if idx >= 0:
            self.docking_receptor_rigid_list.setCurrentIndex(idx)

    def generate_receptor(self):
        item = self.selection_list.currentItem()
        if item is None:
            self.set_status("Please select a PyMOL selection first")
            return
        sel = item.text()
        wdir = self.work_dir()
        tmp_rec_pdb = os.path.normpath(os.path.join(wdir, "receptor.%s.pdb" % sel))
        cmd.save(tmp_rec_pdb, sel)
        outfilename = os.path.normpath(os.path.join(wdir, "receptor.%s.pdbqt" % sel))
        command = self._adt_command("prepare_receptor4.py", ["-r", tmp_rec_pdb, "-o", outfilename, "-A", "checkhydrogens"])
        _append_log(self.receptor_page_log_text, "Batch: %s\n" % self._format_cmd(command))

        result, output = getstatusoutput(command, cwd=wdir)
        if result == 0 and os.path.isfile(outfilename):
            self.set_status("Successfully generated receptor file receptor.%s.pdbqt" % sel)
            _append_log(self.receptor_page_log_text, output + "\n")
            r = Receptor()
            r.selection = sel
            r.pdb_file = tmp_rec_pdb
            r.receptor_pdbqt = outfilename
            stored.list = []
            cmd.iterate(sel + ' and name ca', "stored.list.append([resi,resn])")
            for resi, resn in stored.list:
                try:
                    r.resi_dic[int(resi)] = resn
                except ValueError:
                    pass
            self.receptor_dic[sel] = r
            if not self.receptor_list.findItems(sel, _MATCH_EXACTLY):
                self.receptor_list.addItem(sel)
            self.receptor_list.setCurrentRow(self.receptor_list.count() - 1)
            if self.docking_receptor_rigid_list.findText(sel) < 0:
                self.docking_receptor_rigid_list.addItem(sel)
            self.docking_receptor_rigid_list.setCurrentIndex(self.docking_receptor_rigid_list.findText(sel))
        else:
            self.set_status("An error occurred while preparing receptor from selection %s" % sel)
            _append_log(self.receptor_page_log_text, output + "\n")

    def select_flexible_residues(self):
        sel_item = self.selection_list.currentItem()
        rec_item = self.receptor_list.currentItem()
        if sel_item is None or rec_item is None:
            self.set_status("Select both a PyMOL selection and a prepared receptor first")
            return
        sel = sel_item.text()
        rec = rec_item.text()
        stored.list = []
        cmd.iterate(sel + ' and name ca', "stored.list.append([chain, resn, resi])")
        receptor_object = self.receptor_dic[rec]
        chains = {}
        for chain, resn, resi in stored.list:
            if resn not in ('ALA', 'GLY', 'PRO'):
                chains.setdefault(chain, []).append([int(resi), resn])
        receptor_object.flexible_residues = chains

        flex_res_string = receptor_object.flex_res_string()
        receptor_filename = receptor_object.receptor_pdbqt
        rec_rigid = receptor_filename[:-6] + '.rigid.pdbqt'
        rec_flexible = receptor_filename[:-6] + '.flexible.pdbqt'
        command = self._adt_command(
            "prepare_flexreceptor4.py",
            ["-r", receptor_filename, "-s", flex_res_string, "-g", rec_rigid, "-x", rec_flexible],
        )
        _append_log(self.receptor_page_log_text, "Batch: %s\n" % self._format_cmd(command))
        result, output = getstatusoutput(command, cwd=self.work_dir())
        if result == 0 and os.path.isfile(rec_flexible):
            receptor_object.receptor_rigid = rec_rigid
            receptor_object.receptor_flexible = rec_flexible
            self.set_status("Successfully generated flexible receptor files for %s(%s)" % (rec, sel))
            _append_log(self.receptor_page_log_text, output + "\n")
            self._on_receptor_selected(rec)
            self.docking_receptor_flexible_list.setCurrentText('Yes')
        else:
            self.set_status("An error occurred while preparing flexible receptor from selection %s" % sel)
            _append_log(self.receptor_page_log_text, output + "\n")

    def load_receptor_pdbqt(self):
        fn = self.receptor_pdbqt_location.text().strip()
        if not fn or not os.path.isfile(fn):
            self.set_status("Receptor PDBQT file not found: %s" % fn)
            return
        wdir = self.work_dir()
        name = os.path.splitext(os.path.basename(fn))[0]
        outfile = os.path.normpath(os.path.join(wdir, name + '_pdb.pdb'))
        tools_path = self.autodock_tools_location.text().strip()
        pdbqt_script = os.path.join(tools_path, "pdbqt_to_pdb.py") if tools_path else ""

        if pdbqt_script and os.path.isfile(pdbqt_script):
            command = self._adt_command("pdbqt_to_pdb.py", ["-f", fn, "-o", outfile])
            _append_log(self.receptor_page_log_text, "Batch: %s\n" % self._format_cmd(command))
            result, output = getstatusoutput(command, cwd=wdir)
        else:
            try:
                _convert_pdbqt_to_pdb(fn, outfile)
                result, output = 0, "Converted %s -> %s using built-in PDBQT converter.\n" % (fn, outfile)
            except Exception as e:
                result, output = 1, "Conversion error: %s\n" % e

        if result == 0 and os.path.isfile(outfile):
            self.set_status("Loaded receptor %s" % fn)
            _append_log(self.receptor_page_log_text, output)
            cmd.load(outfile, _sanitize_pymol_name(name))
            r = Receptor()
            r.selection = name
            r.pdb_file = outfile
            r.receptor_pdbqt = os.path.normpath(os.path.abspath(fn))
            stored.list = []
            cmd.iterate(_sanitize_pymol_name(name) + ' and name ca', "stored.list.append([resi,resn])")
            for resi, resn in stored.list:
                try:
                    r.resi_dic[int(resi)] = resn
                except ValueError:
                    pass
            self.receptor_dic[name] = r
            if not self.receptor_list.findItems(name, _MATCH_EXACTLY):
                self.receptor_list.addItem(name)
            self.receptor_list.setCurrentRow(self.receptor_list.count() - 1)
            if self.docking_receptor_rigid_list.findText(name) < 0:
                self.docking_receptor_rigid_list.addItem(name)
            self.docking_receptor_rigid_list.setCurrentIndex(self.docking_receptor_rigid_list.findText(name))
        else:
            self.set_status("An error occurred while loading receptor %s" % fn)
            _append_log(self.receptor_page_log_text, output)

    def remove_receptor(self):
        row = self.receptor_list.currentRow()
        if row < 0:
            return
        rec = self.receptor_list.item(row).text()
        self.receptor_dic.pop(rec, None)
        self.receptor_list.takeItem(row)
        combo_idx = self.docking_receptor_rigid_list.findText(rec)
        if combo_idx >= 0:
            self.docking_receptor_rigid_list.removeItem(combo_idx)
        self.flexible_residues_list.clear()
        self.set_status("Removed receptor %s" % rec)

    def remove_flexible_residues(self):
        item = self.receptor_list.currentItem()
        if item is None:
            return
        rec = item.text()
        if rec not in self.receptor_dic:
            return
        rec_object = self.receptor_dic[rec]
        rec_object.flexible_residues = {}
        rec_object.receptor_rigid = ""
        rec_object.receptor_flexible = ""
        self.set_status("Removed flexible residues from receptor %s" % rec)
        self._on_receptor_selected(rec)

    def remove_all_receptors(self):
        self.receptor_dic = {}
        self.receptor_list.clear()
        self.flexible_residues_list.clear()
        self.docking_receptor_rigid_list.clear()
        self.set_status("Deleted all receptor objects")

    #------------------------------------------------------------------
    # LIGAND FUNCTIONS
    #------------------------------------------------------------------

    def save_as_ligand_pdb(self, name):
        pdb_name = os.path.normpath(os.path.join(self.work_dir(), name + '.ligand.pdb'))
        cmd.save(pdb_name, name)
        self.set_status("Saving ligand pdb file %s from selection %s" % (pdb_name, name))
        l = Ligand()
        l.input_file = pdb_name
        l.selection = name
        l.name = name
        self.ligand_dic[name] = l
        if not self.ligand_list.findItems(name, _MATCH_EXACTLY):
            self.ligand_list.addItem(name)
        items = self.ligand_list.findItems(name, _MATCH_EXACTLY)
        if items:
            self.ligand_list.setCurrentItem(items[0])

    def generate_ligand(self):
        item = self.ligand_list.currentItem()
        if item is None:
            self.set_status("Please select a ligand first")
            return
        sel = item.text()
        if sel not in self.ligand_dic:
            return
        filename = os.path.normpath(os.path.abspath(self.ligand_dic[sel].input_file))
        if not os.path.isfile(filename):
            self.set_status("Ligand input file not found: %s" % filename)
            return

        ext = os.path.splitext(filename)[1].lstrip('.').lower()
        if ext == 'pdbqt':
            outfile = filename
            result = 0
            output = "Using existing PDBQT ligand file: %s" % outfile
        else:
            wdir = self.work_dir()
            outfile = os.path.normpath(os.path.abspath(os.path.join(wdir, os.path.splitext(sel)[0] + '.pdbqt')))
            # prepare_ligand4.py strips directory from -l and reads it from CWD, so run in input file's directory!
            lig_cwd = os.path.dirname(filename)
            command = self._adt_command(
                "prepare_ligand4.py",
                ["-l", os.path.basename(filename), "-o", outfile, "-A", "checkhydrogens"],
            )
            _append_log(self.ligand_page_log_text, "Batch: %s\n" % self._format_cmd(command))
            result, output = getstatusoutput(command, cwd=lig_cwd)

        if result == 0 and os.path.isfile(outfile):
            if not self.ligand_pdbqt_list.findItems(sel, _MATCH_EXACTLY):
                self.ligand_pdbqt_list.addItem(sel)
            self.ligand_pdbqt_list.setCurrentRow(self.ligand_pdbqt_list.count() - 1)
            if self.docking_ligand_list.findText(sel) < 0:
                self.docking_ligand_list.addItem(sel)
            self.docking_ligand_list.setCurrentIndex(self.docking_ligand_list.findText(sel))
            self.set_status("Prepared ligand ready: %s" % outfile)
            _append_log(self.ligand_page_log_text, output + "\n")
            self.ligand_dic[sel].ligand_pdbqt = outfile
        else:
            self.set_status("An error occurred while preparing ligand file from %s" % sel)
            _append_log(self.ligand_page_log_text, output + "\n")

    def ligand_info(self, sel):
        if sel in self.ligand_dic and hasattr(self.ligand_dic[sel], 'info'):
            _append_log(self.ligand_page_log_text, self.ligand_dic[sel].info())

    def remove_ligand(self):
        lig = None
        if self.ligand_pdbqt_list.currentItem() is not None:
            lig = self.ligand_pdbqt_list.currentItem().text()
        elif self.ligand_list.currentItem() is not None:
            lig = self.ligand_list.currentItem().text()
        if not lig:
            return
        self.ligand_dic.pop(lig, None)
        for lw in (self.ligand_pdbqt_list, self.ligand_list):
            for idx in range(lw.count() - 1, -1, -1):
                if lw.item(idx).text() == lig:
                    lw.takeItem(idx)
        cidx = self.docking_ligand_list.findText(lig)
        if cidx >= 0:
            self.docking_ligand_list.removeItem(cidx)
        self.set_status("Removed ligand %s" % lig)

    def display_ligand(self):
        item = self.ligand_list.currentItem()
        if item is None:
            return
        lig = item.text()
        if lig not in self.ligand_dic:
            return
        ligand_input = self.ligand_dic[lig].input_file
        with open(ligand_input, 'r', encoding='utf-8', errors='replace') as fp:
            content = fp.read()
        cmd.load(ligand_input)
        _append_log(self.ligand_page_log_text, content + "\n")

    def remove_all_ligands(self):
        self.ligand_dic = {}
        self.ligand_list.clear()
        self.ligand_pdbqt_list.clear()
        self.docking_ligand_list.clear()
        self.docking_ligand_list.addItem('All')
        self.set_status("Deleted all ligand objects")

    def import_ligands(self):
        pth = self.ligand_dir_location.text().strip()
        if not pth or not os.path.isdir(pth):
            self.set_status("Please select a valid ligands directory")
            return
        lst = sorted(
            glob(os.path.join(pth, "*.pdb"))
            + glob(os.path.join(pth, "*.mol2"))
            + glob(os.path.join(pth, "*.pdbqt"))
        )
        self.ligand_dic['VS_DIR'] = os.path.normpath(os.path.abspath(pth))
        self.multiple_ligands = True

        for f in lst:
            abs_f = os.path.normpath(os.path.abspath(f))
            base = os.path.basename(abs_f)
            name, _ext = os.path.splitext(base)
            # Disambiguate if two files share the same stem (e.g. lig.pdb and lig.pdbqt)
            if name in self.ligand_dic and getattr(self.ligand_dic[name], 'input_file', '') != abs_f:
                name = base
            l = Ligand()
            l.input_file = abs_f
            l.name = name
            self.ligand_dic[name] = l
            _append_log(self.ligand_page_log_text, "Loaded ligand file %s\n" % abs_f)
            if not self.ligand_list.findItems(name, _MATCH_EXACTLY):
                self.ligand_list.addItem(name)
        self.set_status("Loaded %d ligand file(s) into Ligand List (not yet prepared for docking)" % len(lst))

    def generate_all_ligands(self):
        self.multiple_ligands = True
        for row in range(self.ligand_list.count()):
            self.ligand_list.setCurrentRow(row)
            self.generate_ligand()
        self.docking_ligand_list.setCurrentIndex(0)

    #------------------------------------------------------------------
    # DOCKING FUNCTIONS
    #------------------------------------------------------------------

    def _get_selected_receptor_files(self):
        rec = self.docking_receptor_rigid_list.currentText()
        if not rec or rec not in self.receptor_dic:
            self.set_status("Please prepare or load a receptor first")
            return None, None, None, None
        use_flex = self.docking_receptor_flexible_list.currentText()
        receptor_object = self.receptor_dic[rec]
        if use_flex == 'No':
            if not os.path.isfile(receptor_object.receptor_pdbqt):
                self.set_status("Receptor PDBQT file missing: %s" % receptor_object.receptor_pdbqt)
                return None, None, None, None
            return rec, receptor_object, os.path.normpath(os.path.abspath(receptor_object.receptor_pdbqt)), None
        if receptor_object.receptor_flexible and os.path.isfile(receptor_object.receptor_flexible):
            return (
                rec,
                receptor_object,
                os.path.normpath(os.path.abspath(receptor_object.receptor_rigid)),
                os.path.normpath(os.path.abspath(receptor_object.receptor_flexible)),
            )
        self.set_status("No flexible receptor defined! Cannot do flexible docking!")
        return None, None, None, None

    def run_autogrid(self):
        rec, receptor_object, rigid_receptor_file, flex_receptor_file = self._get_selected_receptor_files()
        if receptor_object is None:
            return
        wdir = self.work_dir()
        ligands = self.docking_ligand_list.currentText()
        if ligands == 'All':
            pth = self.ligand_dic.get('VS_DIR', wdir)
            lig_pdbqt = None
        else:
            pth = None
            lig_pdbqt = self.ligand_dic[ligands].ligand_pdbqt

        n_points_X = int(self.n_points_X_spin.value())
        n_points_Y = int(self.n_points_Y_spin.value())
        n_points_Z = int(self.n_points_Z_spin.value())
        spacing = self.grid_spacing_spin.value()
        center_X, center_Y, center_Z = [s.value() for s in self.grid_center_spins]

        _push_docking_log(
            '\n#---------------------------------------\n'
            '# SETTING UP GRID CALCULATION\n'
            + (' > RECEPTOR RIGID    : %s\n' % rigid_receptor_file)
            + (' > RECEPTOR FLEXIBLE : %s\n' % flex_receptor_file)
            + (' > LIGAND(s)         : %s\n' % ligands)
            + ((' > LIGAND VS-DIR      : %s\n' % pth) if ligands == 'All' else '')
            + (' > GRID POINTS      : %d %d %d\n' % (n_points_X, n_points_Y, n_points_Z))
            + (' > GRID CENTER      : %8.3f %8.3f %8.3f\n' % (center_X, center_Y, center_Z))
            + (' > GRID SPACING     : %8.3f \n' % spacing)
        )

        template_gpf = os.path.normpath(os.path.join(wdir, 'template.gpf'))
        outfile_gpf = os.path.normpath(os.path.join(wdir, rec + '.gpf'))
        fp = self.fileopen(template_gpf, 'w')
        if not fp:
            return
        with fp:
            print('npts %d %d %d' % (n_points_X, n_points_Y, n_points_Z), file=fp)
            print('spacing %5.3f' % spacing, file=fp)
            print('gridcenter  %8.3f %8.3f %8.3f' % (center_X, center_Y, center_Z), file=fp)

        gpf_args = ["-r", rigid_receptor_file, "-i", template_gpf, "-o", outfile_gpf]
        if flex_receptor_file is not None:
            gpf_args.extend(["-x", flex_receptor_file])
        if ligands == 'All':
            gpf_args.extend(["-d", pth])
        else:
            gpf_args.extend(["-l", lig_pdbqt])
        command = self._adt_command("prepare_gpf4.py", gpf_args)

        _push_docking_log("Batch: %s\n" % self._format_cmd(command))
        result, output = getstatusoutput(command, cwd=wdir)
        if result == 0:
            _push_status("Successfully generated AutoGrid input file")
            _push_docking_log(output + "\nRunning AutoGrid.....\n")
            autogrid = self._resolve_executable(self.autogrid_location.text())
            if not autogrid:
                QtWidgets.QMessageBox.warning(self, "AutoGrid4 not found", "Please configure the autogrid4 executable in Configuration.")
                return
            outfile_log = os.path.normpath(os.path.join(wdir, rec + '.glg'))
            receptor_object.autogrid_gpf = outfile_gpf
            receptor_object.autogrid_log = outfile_log
            command = [autogrid, "-p", outfile_gpf, "-l", outfile_log]
            try:
                if os.path.isfile(outfile_log):
                    shutil.move(outfile_log, outfile_log + '~')
            except Exception:
                sleep(0.5)
            open(outfile_log, "a").close()
            r = Thread_run(command, cwd=wdir, label="AutoGrid4")
            r.start()
            ll = Thread_log(outfile_log, r, 3600)
            ll.start()
        else:
            _push_status("An error occurred while trying to run AutoGrid")
            _push_docking_log(output + "\n")

    def run_autodock(self, write_only=False):
        rec, receptor_object, rigid_receptor_file, flex_receptor_file = self._get_selected_receptor_files()
        if receptor_object is None:
            return
        wdir = self.work_dir()
        ligands = self.docking_ligand_list.currentText()
        if ligands == 'All':
            if self.docking_ligand_list.count() <= 1:
                self.set_status("No prepared ligands available")
                return
            for idx in range(1, self.docking_ligand_list.count()):
                self.docking_ligand_list.setCurrentIndex(idx)
                self.run_autodock(write_only=write_only)
            self.docking_ligand_list.setCurrentIndex(0)
            return

        lig_pdbqt = os.path.normpath(os.path.abspath(self.ligand_dic[ligands].ligand_pdbqt))
        nposes = int(self.docking_nposes_list.currentText())

        _push_docking_log(
            '\n#---------------------------------------\n'
            '# SETTING UP AUTODOCK 4 RUN\n'
            + (' > RECEPTOR RIGID    : %s\n' % rigid_receptor_file)
            + (' > RECEPTOR FLEXIBLE : %s\n' % flex_receptor_file)
            + (' > LIGAND            : %s\n' % ligands)
            + (' > # POSES           : %d\n' % nposes)
        )

        template_dpf = os.path.normpath(os.path.join(wdir, 'template.dpf'))
        fp = self.fileopen(template_dpf, 'w')
        if not fp:
            return
        with fp:
            print('ga_run %d ' % nposes, file=fp)

        outfile_dpf = os.path.normpath(os.path.join(wdir, ligands + '.dpf'))
        dpf_args = ["-r", rigid_receptor_file, "-i", template_dpf, "-o", outfile_dpf]
        if flex_receptor_file is not None:
            dpf_args.extend(["-x", flex_receptor_file])
        else:
            dpf_args.extend(["-l", lig_pdbqt])
        command = self._adt_command("prepare_dpf4.py", dpf_args)
        _push_docking_log("Batch: %s\n" % self._format_cmd(command))
        result, output = getstatusoutput(command, cwd=wdir)
        if result == 0:
            _push_status("Wrote AutoDock input file for ligand: %s" % ligands)
            _push_docking_log(output + "\n")
            if write_only:
                return
            autodock = self._resolve_executable(self.autodock_location.text())
            if not autodock:
                QtWidgets.QMessageBox.warning(self, "AutoDock4 not found", "Please configure the autodock4 executable in Configuration.")
                return
            outfile_poses = os.path.normpath(os.path.join(wdir, ligands + '.dlg'))
            self.ligand_dic[ligands].outfile_poses = outfile_poses
            command = [autodock, "-p", outfile_dpf, "-l", outfile_poses]
            try:
                if os.path.isfile(outfile_poses):
                    shutil.move(outfile_poses, outfile_poses + '~')
            except Exception:
                sleep(0.5)
            open(outfile_poses, "a").close()
            r = Thread_run(
                command,
                previous=self.current_thread,
                log_text="Now docking ligand (AutoDock4): %s..." % ligands,
                cwd=wdir,
                label="AutoDock4 (%s)" % ligands,
                expected_out=outfile_poses,
            )
            r.start()
            self.current_thread = r
            ll = Thread_log(outfile_poses, r, 3600)
            ll.start()
        else:
            _push_status("Error while generating run input file for ligand: %s" % ligands)
            _push_docking_log(output + "\n")

    def run_vina(self, write_only=False):
        rec, receptor_object, rigid_receptor_file, flex_receptor_file = self._get_selected_receptor_files()
        if receptor_object is None:
            return
        wdir = self.work_dir()
        ligands = self.docking_ligand_list.currentText()
        if ligands == 'All':
            if self.docking_ligand_list.count() <= 1:
                self.set_status("No prepared ligands available")
                return
            for idx in range(1, self.docking_ligand_list.count()):
                self.docking_ligand_list.setCurrentIndex(idx)
                self.run_vina(write_only=write_only)
            self.docking_ligand_list.setCurrentIndex(0)
            return

        if ligands not in self.ligand_dic or not self.ligand_dic[ligands].ligand_pdbqt:
            self.set_status("Selected ligand '%s' has no prepared PDBQT file" % ligands)
            return
        lig_pdbqt = os.path.normpath(os.path.abspath(self.ligand_dic[ligands].ligand_pdbqt))
        if not os.path.isfile(lig_pdbqt):
            self.set_status("Ligand PDBQT file not found: %s" % lig_pdbqt)
            return

        spacing = self.grid_spacing_spin.value()
        size_X = self.n_points_X_spin.value() * spacing
        size_Y = self.n_points_Y_spin.value() * spacing
        size_Z = self.n_points_Z_spin.value() * spacing
        center_X, center_Y, center_Z = [s.value() for s in self.grid_center_spins]
        nposes = int(self.docking_nposes_list.currentText())
        exhaustiveness = int(self.vina_exhaustiveness_spin.value())
        scoring_choice = self.vina_scoring_combo.currentText().split()[0]

        _push_docking_log(
            '\n#---------------------------------------\n'
            '# SETTING UP VINA RUN\n'
            + (' > RECEPTOR RIGID    : %s\n' % rigid_receptor_file)
            + (' > RECEPTOR FLEXIBLE : %s\n' % flex_receptor_file)
            + (' > LIGAND            : %s\n' % lig_pdbqt)
            + (' > CENTER (X, Y, Z)  : %.3f, %.3f, %.3f\n' % (center_X, center_Y, center_Z))
            + (' > SIZE   (X, Y, Z)  : %.2f, %.2f, %.2f A\n' % (size_X, size_Y, size_Z))
            + (' > # POSES           : %d\n' % nposes)
            + (' > EXHAUSTIVENESS    : %d\n' % exhaustiveness)
            + (' > SCORING           : %s\n' % scoring_choice)
        )

        outfile_conf = os.path.normpath(os.path.join(wdir, ligands + '.vina_config.txt'))
        outfile_log = os.path.normpath(os.path.join(wdir, ligands + '.vina.log'))
        outfile_poses = os.path.normpath(os.path.join(wdir, ligands + '.docked.pdbqt'))
        self.ligand_dic[ligands].outfile_poses = outfile_poses
        self.ligand_dic[ligands].outfile_log = outfile_log
        self.ligand_dic[ligands].vina_conf = outfile_conf

        fp = self.fileopen(outfile_conf, 'w')
        if not fp:
            return
        # Note: Do NOT write "log = ..." because AutoDock Vina 1.2.x removed the --log / log option.
        # Stdout/stderr is captured live by Thread_run and written directly to outfile_log.
        with fp:
            print("receptor = %s" % rigid_receptor_file, file=fp)
            if flex_receptor_file is not None:
                print("flex = %s" % flex_receptor_file, file=fp)
            print("ligand = %s" % lig_pdbqt, file=fp)
            print("center_x = %.3f" % center_X, file=fp)
            print("center_y = %.3f" % center_Y, file=fp)
            print("center_z = %.3f" % center_Z, file=fp)
            print("size_x = %.2f" % size_X, file=fp)
            print("size_y = %.2f" % size_Y, file=fp)
            print("size_z = %.2f" % size_Z, file=fp)
            print("out = %s" % outfile_poses, file=fp)
            print("num_modes = %d" % nposes, file=fp)
            print("exhaustiveness = %d" % exhaustiveness, file=fp)
            if scoring_choice in ('vinardo', 'ad4'):
                print("scoring = %s" % scoring_choice, file=fp)

        _push_status("Wrote VINA input file for ligand: %s" % ligands)
        if write_only:
            return

        vina = self._resolve_executable(self.vina_location.text())
        if not vina:
            QtWidgets.QMessageBox.warning(
                self,
                "Vina executable not found",
                "Could not find the AutoDock Vina executable.\nPlease configure 'vina executable' in the Configuration tab.",
            )
            _push_status("ERROR: Vina executable not configured or not found")
            return

        try:
            if os.path.isfile(outfile_log):
                shutil.move(outfile_log, outfile_log + '~')
        except Exception:
            sleep(0.2)

        command = [vina, "--config", outfile_conf]
        r = Thread_run(
            command,
            previous=self.current_thread,
            log_text="Running AutoDock Vina on %s..." % ligands,
            cwd=wdir,
            logfile=outfile_log,
            label="Vina (%s)" % ligands,
            expected_out=outfile_poses,
        )
        r.start()
        self.current_thread = r

    def write_autodock_input_files(self):
        self.run_autodock(write_only=True)

    def write_vina_input_files(self):
        self.run_vina(write_only=True)

    #------------------------------------------------------------------
    # VIEW POSES & SCORE / RANK FUNCTIONS
    #------------------------------------------------------------------

    def load_ligand_file(self, update=True):
        filename = self.pose_file_location.text().strip()
        if not filename:
            return
        ext = os.path.basename(filename).split('.')[-1].lower()
        if ext == 'pdbqt':
            self.load_pdbqt(filename)
        elif ext == 'dlg':
            self.load_dlg(filename)
        if update:
            self.make_complete_ligand_list()
            self.score_table.clearTable()
            self.score_table.updateView(self.all_ligands)

    def load_all_ligand_files(self):
        lst = [
            ligand.outfile_poses
            for name, ligand in self.ligand_dic.items()
            if name != 'VS_DIR' and getattr(ligand, 'outfile_poses', '') and os.path.isfile(ligand.outfile_poses)
        ]
        for f in lst:
            self.pose_file_location.setText(f)
            self.load_ligand_file(update=False)
        self.make_complete_ligand_list()
        self.score_table.clearTable()
        self.score_table.updateView(self.all_ligands)

    def load_dlg(self, filename):
        name = '.'.join(os.path.basename(filename).split('.')[:-1])
        fp = self.fileopen(filename, 'r')
        if not fp:
            return
        with fp:
            lst = fp.readlines()
        filt = [line[8:] for line in lst if line.startswith('DOCKED:')]
        self._parse_models(name, filt)

    def load_pdbqt(self, filename):
        fp = self.fileopen(filename, 'r')
        if not fp:
            return
        with fp:
            lst = fp.readlines()
        name = '.'.join(os.path.basename(filename).split('.')[:-1])
        self._parse_models(name, lst)

    def _parse_models(self, name, lines):
        modlist = []
        for i, line in enumerate(lines):
            if line.startswith('MODEL'):
                newmod = []
                for line2 in lines[i:]:
                    if not line2.startswith('ENDMDL'):
                        newmod.append(line2)
                    else:
                        modlist.append(newmod)
                        break
        # Fallback for single-model PDBQT files without MODEL/ENDMDL records
        if not modlist and any(l.startswith(('ATOM', 'HETATM')) for l in lines):
            modlist.append(lines)

        pose_list = []
        for m in modlist:
            model = ADModel(lst=m)
            model.name = name
            pose_list.append(model)
        pose_list.sort(key=lambda a: a.energy)
        self.pose_viewer_ligand_dic[name] = {}
        for i, model in enumerate(pose_list):
            model.poseN = i + 1
            self.pose_viewer_ligand_dic[name][name + '::%d' % (i + 1)] = model
        self.update_combo(name)

    def _current_pose_name(self):
        idx = self.pose_viewer_notebook.currentIndex()
        if idx < 0:
            return None
        return self.pose_viewer_notebook.tabText(idx)

    def update_combo(self, name):
        for i in range(self.pose_viewer_notebook.count()):
            if self.pose_viewer_notebook.tabText(i) == name:
                self.pose_viewer_notebook.removeTab(i)
                break

        tab = QtWidgets.QWidget()
        tab_v = QtWidgets.QVBoxLayout(tab)

        btn_row = QtWidgets.QHBoxLayout()
        for label, slot in (
            ("Show best 10", self.show_best_poses),
            ("Show all", self.show_all_poses),
            ("Hide all", self.hide_all_poses),
            ("Delete", self.delete_ligand),
        ):
            b = QtWidgets.QPushButton(label)
            b.clicked.connect(slot)
            btn_row.addWidget(b)
        tab_v.addLayout(btn_row)

        content_h = QtWidgets.QHBoxLayout()
        pose_list = sorted(
            self.pose_viewer_ligand_dic[name].keys(),
            key=lambda a: int(a.split('::')[1]),
        )
        list_widget = QtWidgets.QListWidget()
        list_widget.addItems(pose_list)
        list_widget.setMaximumWidth(230)
        list_widget.itemClicked.connect(lambda item: self.ligand_combo_box_selected(item.text()))
        content_h.addWidget(list_widget)

        text_widget = _make_log_box("", min_height=180)
        content_h.addWidget(text_widget, 1)
        tab_v.addLayout(content_h, 1)

        idx = self.pose_viewer_notebook.addTab(tab, name)
        self.pose_viewer_notebook.setCurrentIndex(idx)
        self.pose_viewer_ligand_pages[name] = {
            'widget': tab,
            'poses': pose_list,
            'combo': list_widget,
            'text': text_widget,
        }
        _push_status('Loaded %s (%d poses)' % (name, len(pose_list)))

    def ligand_combo_box_selected(self, value):
        name = value.split('::')[0]
        pmlname = _sanitize_pymol_name(str(value))
        if self.pose_show_selected_radio.isChecked():
            view = cmd.get_view()
            ligand = self.pose_viewer_ligand_dic[name][str(value)]
            cmd.read_pdbstr(ligand.as_pdb_string(), pmlname)
            for key, val in self.ligand_display_mode.items():
                if val:
                    cmd.show(key, pmlname)
                else:
                    cmd.hide(key, pmlname)
            cmd.set_view(view)
            self.set_status('Docked Energy: %8.2f kcal/mol' % ligand.energy)
            self.pose_viewer_ligand_pages[name]['text'].setPlainText(ligand.info_string())
        else:
            cmd.delete(pmlname)
            self.pose_viewer_ligand_pages[name]['text'].clear()
            self.set_status('')

    def show_all_poses(self):
        name = self._current_pose_name()
        if not name:
            return
        for pose in self.pose_viewer_ligand_pages[name]['poses']:
            self.ligand_combo_box_selected(pose)
        self.set_status('Showing all poses %s' % name)

    def show_best_poses(self):
        name = self._current_pose_name()
        if not name:
            return
        for pose in self.pose_viewer_ligand_pages[name]['poses'][:10]:
            self.ligand_combo_box_selected(pose)
        self.set_status('Showing best 10 poses %s' % name)

    def hide_all_poses(self):
        name = self._current_pose_name()
        if not name:
            return
        cmd.delete(_sanitize_pymol_name(name) + '_*')
        self.set_status('Deleted all poses %s' % name)

    def delete_ligand(self):
        idx = self.pose_viewer_notebook.currentIndex()
        if idx < 0:
            return
        name = self.pose_viewer_notebook.tabText(idx)
        cmd.delete(_sanitize_pymol_name(name) + '_*')
        self.pose_viewer_notebook.removeTab(idx)
        self.pose_viewer_ligand_pages.pop(name, None)
        self.pose_viewer_ligand_dic.pop(name, None)
        self.set_status('Deleted %s' % name)
        how = 'Show All Poses' if self.rank_show_all_radio.isChecked() else 'Show Only Best Pose'
        self.update_score_table(how)

    def make_complete_ligand_list(self):
        self.all_ligands = []
        for val in self.pose_viewer_ligand_dic.values():
            self.all_ligands.extend(val.values())
        self.sort_complete_ligand_list()

    def sort_complete_ligand_list(self):
        self.all_ligands.sort(key=lambda a: a.energy)

    def select_best_poses(self):
        self.sort_complete_ligand_list()
        self.best_ligand_list = []
        done = set()
        for ligand in self.all_ligands:
            if ligand.name not in done:
                self.best_ligand_list.append(ligand)
                done.add(ligand.name)

    def update_score_table(self, value):
        if value == 'Show All Poses':
            self.make_complete_ligand_list()
            self.score_table.resetTable()
            self.score_table.updateView(self.all_ligands)
        elif value == 'Show Only Best Pose':
            self.select_best_poses()
            self.score_table.resetTable()
            self.score_table.updateView(self.best_ligand_list)

    def _current_export_list(self):
        if self.rank_show_best_radio.isChecked():
            self.select_best_poses()
            return self.best_ligand_list
        return self.all_ligands

    def export_score_dat_file(self):
        filename = self.rank_dat_file_location.text().strip()
        fp = self.fileopen(filename, 'w')
        if not fp:
            return
        ligand_list = self._current_export_list()
        with fp:
            print("# RANK         NAME              POSE #   SCORE", file=fp)
            for i, ligand in enumerate(ligand_list):
                print("%8d %20s %5d %8.3f" % (i + 1, ligand.name, ligand.poseN, ligand.energy), file=fp)
        self.set_status("Exported docking results to %s" % filename)

    def export_score_csv_file(self):
        filename = self.rank_csv_file_location.text().strip()
        fp = self.fileopen(filename, 'w')
        if not fp:
            return
        ligand_list = self._current_export_list()
        with fp:
            print("RANK,      NAME,       POSE,      SCORE", file=fp)
            for i, ligand in enumerate(ligand_list):
                print("%8d, %20s, %5d, %8.3f" % (i + 1, ligand.name, ligand.poseN, ligand.energy), file=fp)
        self.set_status("Exported docking results to %s" % filename)

    def export_score_pose_file(self):
        filename = self.rank_pose_file_location.text().strip()
        fp = self.fileopen(filename, 'w')
        if not fp:
            return
        ligand_list = self._current_export_list()
        with fp:
            print("TITLE      DOCKING POSES    ", file=fp)
            for i, ligand in enumerate(ligand_list):
                print("MODEL%5d" % (i + 1), file=fp)
                print("REMARK    ligand: %s" % ligand.name, file=fp)
                print("REMARK    pose #: %d" % ligand.poseN, file=fp)
                print("REMARK    energy: %8.3f" % ligand.energy, file=fp)
                print(ligand.as_string.rstrip(), file=fp)
                print("ENDMDL", file=fp)
        self.set_status("Exported docking poses to %s" % filename)

    #------------------------------------------------------------------
    # GRID MAP FUNCTIONS
    #------------------------------------------------------------------

    def _current_map_name(self):
        idx = self.map_viewer_notebook.currentIndex()
        if idx < 0:
            return None
        return self.map_viewer_notebook.tabText(idx)

    def load_grid_map(self):
        view = cmd.get_view()
        fn = self.map_file_location.text().strip()
        fp = self.fileopen(fn, 'r')
        if not fp:
            return None
        with fp:
            mp = ADGridMap(fp, fn)
        fname = os.path.basename(fn)

        self.set_status('Loading map %s' % fn)
        tmpn = os.path.join(self.work_dir(), fname + '.dx')
        mp.writeDX(tmpn)
        cmd.load(tmpn, fname)
        map_key = fname + '.5.0'
        self.map_color = [1.0, 0.0, 0.0]
        self.map_meta[fname] = mp.meta()
        self.map_dic[fname] = {
            map_key: {
                'color': list(self.map_color),
                'displ': 'isosurface',
                'thresh': 5.0,
                'meta': mp.meta(),
            }
        }
        self.map_threshold[fname] = float(default_settings["map_threshold"])
        self.display_map(fname, self.map_dic[fname][map_key])
        self.update_mapcombo(fname, self.map_dic[fname])
        self.map_pages[fname]['combo'].setCurrentRow(self.map_pages[fname]['combo'].count() - 1)
        self.set_status('Loaded Map %s' % fn)
        cmd.set_view(view)
        self.status_mapbox(map_key)

    def display_map(self, mapname, map_dic):
        view = cmd.get_view()
        surfname = mapname + '.' + ("%2.1f" % map_dic['thresh'])
        cmd.delete(surfname)
        if map_dic['displ'] == 'isosurface':
            cmd.isosurface(surfname, mapname, map_dic['thresh'])
        elif map_dic['displ'] == 'isomesh':
            cmd.isomesh(surfname, mapname, map_dic['thresh'])
        cmd.set_color("mycol_" + surfname, map_dic['color'])
        cmd.color('mycol_' + surfname, surfname)

        info = (
            '#====================================\n'
            + '# DISPLAY SETTINGS\n'
            + 'THRESHOLD: %4.2f\n' % map_dic['thresh']
            + 'COLOR    : %4.3f %4.3f %4.3f\n' % tuple(map_dic['color'])
            + 'MODE     : %s\n' % map_dic['displ']
            + '#====================================\n'
            + '# GRID MAP INFO\n'
            + self.map_meta[mapname]
        )
        self.map_meta[surfname] = info
        cmd.set_view(view)

    def create_surface(self):
        name = self._current_map_name()
        if not name:
            return
        page = self.map_pages[name]
        thresh = round(page['thresh_spin'].value(), 2)
        self.map_threshold[name] = thresh
        surfname = name + '.' + ("%2.1f" % thresh)
        cmd.delete(surfname)
        mode = 'isosurface' if page['iso_radio'].isChecked() else 'isomesh'
        self.map_dic[name][surfname] = {
            'color': list(self.map_color),
            'displ': mode,
            'thresh': thresh,
        }
        self.display_map(name, self.map_dic[name][surfname])
        self.update_mapcombo(name, self.map_dic[name], mode=mode)
        self.map_pages[name]['combo'].setCurrentRow(self.map_pages[name]['combo'].count() - 1)
        self.status_mapbox(surfname)

    def delete_surface(self):
        name = self._current_map_name()
        if not name:
            return
        page = self.map_pages[name]
        item = page['combo'].currentItem()
        if item is None:
            return
        mp = item.text()
        self.set_status("Deleting map %s" % mp)
        cmd.delete(mp)
        self.map_dic[name].pop(mp, None)
        self.update_mapcombo(name, self.map_dic[name])

    def select_map_color(self):
        init = QtGui.QColor.fromRgbF(*self.map_color)
        color = QtWidgets.QColorDialog.getColor(init, self, "Choose map color")
        if color.isValid():
            self.map_color = [color.red() / 255.0, color.green() / 255.0, color.blue() / 255.0]

    def delete_map(self):
        idx = self.map_viewer_notebook.currentIndex()
        if idx < 0:
            return
        name = self.map_viewer_notebook.tabText(idx)
        for mp in list(self.map_dic.get(name, {}).keys()):
            cmd.delete(mp)
        cmd.delete(name + '*')
        self.map_pages.pop(name, None)
        self.map_meta.pop(name, None)
        self.map_dic.pop(name, None)
        self.map_threshold.pop(name, None)
        self.map_viewer_notebook.removeTab(idx)

    def status_mapbox(self, key):
        name = self._current_map_name()
        if not name or name not in self.map_pages:
            return
        if key in self.map_meta:
            self.map_pages[name]['text'].setPlainText(self.map_meta[key])

    def update_mapcombo(self, name, map_dic, mode='isosurface'):
        for i in range(self.map_viewer_notebook.count()):
            if self.map_viewer_notebook.tabText(i) == name:
                self.map_viewer_notebook.removeTab(i)
                break

        tab = QtWidgets.QWidget()
        tab_v = QtWidgets.QVBoxLayout(tab)

        top_row = QtWidgets.QHBoxLayout()
        top_row.addWidget(QtWidgets.QLabel("Threshold:"))
        thresh_spin = _make_double_spin(2, -1000.0, 1000.0, 0.2, self.map_threshold.get(name, default_settings['map_threshold']))
        top_row.addWidget(thresh_spin)

        for label, slot in (
            ("Create Surface", self.create_surface),
            ("Delete Surface", self.delete_surface),
            ("Color", self.select_map_color),
            ("Delete Map", self.delete_map),
        ):
            b = QtWidgets.QPushButton(label)
            b.clicked.connect(slot)
            top_row.addWidget(b)
        tab_v.addLayout(top_row)

        mode_row = QtWidgets.QHBoxLayout()
        iso_radio = QtWidgets.QRadioButton("isosurface")
        mesh_radio = QtWidgets.QRadioButton("isomesh")
        iso_radio.setChecked(mode == 'isosurface')
        mesh_radio.setChecked(mode == 'isomesh')
        mode_row.addWidget(iso_radio)
        mode_row.addWidget(mesh_radio)
        mode_row.addStretch(1)
        tab_v.addLayout(mode_row)

        content_h = QtWidgets.QHBoxLayout()
        list_widget = QtWidgets.QListWidget()
        list_widget.addItems(list(self.map_dic[name].keys()))
        list_widget.setMaximumWidth(230)
        list_widget.itemClicked.connect(lambda item: self.status_mapbox(item.text()))
        content_h.addWidget(list_widget)

        text_widget = _make_log_box("", min_height=180)
        content_h.addWidget(text_widget, 1)
        tab_v.addLayout(content_h, 1)

        idx = self.map_viewer_notebook.addTab(tab, name)
        self.map_viewer_notebook.setCurrentIndex(idx)
        self.map_pages[name] = {
            'widget': tab,
            'thresh_spin': thresh_spin,
            'iso_radio': iso_radio,
            'mesh_radio': mesh_radio,
            'combo': list_widget,
            'text': text_widget,
        }

    #------------------------------------------------------------------
    # FILE OPEN HELPER WITH BACKUP
    #------------------------------------------------------------------

    def fileopen(self, filename, mode):
        dt = datetime.datetime.now()
        if mode == 'w' and os.path.isfile(filename):
            p = os.path.abspath(filename)
            b = os.path.basename(p)
            pa = os.path.dirname(p)
            tmp = b + '_' + dt.strftime("%Y-%m-%d-%S")
            fn = os.path.join(pa, tmp)
            self.set_status('Backing up %s to %s' % (b, fn))
            os.replace(filename, fn)
        try:
            if 'b' in mode:
                return open(filename, mode)
            return open(filename, mode, encoding='utf-8', errors='replace')
        except Exception:
            QtWidgets.QMessageBox.critical(self, 'Error', 'Could not open file %s' % filename)
            return None
