"""HWAoI Launcher window: build from your own game files, graphics presets with Auto, settings, mods, play.

Run from a compiler bundle: python\\python.exe -m launcher  (or source checkout: python -m launcher --bundle <bundle>).
"""
import argparse
import json
import os
import queue
import subprocess
import sys
import threading
from pathlib import Path

import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from tkinter.scrolledtext import ScrolledText

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from launcher import core, hardware, presets  # noqa: E402
from launcher.settings import SETTINGS, TABS, BY_KEY  # noqa: E402

TITLE = 'HWAoI Launcher'
OUTPUT_NAME = 'HWAoI-Game'
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)


def user_config_path():
    base = Path(os.environ.get('APPDATA') or Path.home() / '.config')
    return base / 'HWAoI-Launcher' / 'launcher.json'


def load_user_config():
    try:
        return json.loads(user_config_path().read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def save_user_config(data):
    path = user_config_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=2), encoding='utf-8')
    except OSError:
        pass


class SettingRow:
    """One setting: a label and a combobox (choices) or spinbox/entry (numbers, text)."""

    def __init__(self, parent, row, setting, on_change):
        self.setting = setting
        self.var = tk.StringVar()
        ttk.Label(parent, text=setting.label).grid(row=row, column=0, sticky='w', padx=(0, 14), pady=4)
        if setting.choices:
            self.to_text = {c: setting.labels.get(c, c) for c in setting.choices}
            self.from_text = {v: k for k, v in self.to_text.items()}
            self.widget = ttk.Combobox(parent, textvariable=self.var, values=list(self.to_text.values()),
                                       state='readonly', width=24)
            self.widget.bind('<<ComboboxSelected>>', lambda _e: on_change())
        else:
            self.to_text, self.from_text = {}, {}
            if setting.low is not None:
                self.widget = ttk.Spinbox(parent, textvariable=self.var, from_=setting.low, to=setting.high, width=24,
                                          command=on_change)
            else:
                self.widget = ttk.Entry(parent, textvariable=self.var, width=26)
            self.widget.bind('<KeyRelease>', lambda _e: on_change())
        self.widget.grid(row=row, column=1, sticky='w')
        note = setting.help + ('' if setting.restart else ('  ' if setting.help else '') + '(Applies while playing.)')
        if setting.help or not setting.restart:
            ttk.Label(parent, text=note, style='Sub.TLabel', wraplength=430).grid(row=row, column=2, sticky='w',
                                                                                  padx=(14, 0))

    def get(self):
        text = self.var.get().strip()
        return self.from_text.get(text, text)

    def set(self, value):
        self.var.set(self.to_text.get(value, value))


class Launcher:
    def __init__(self, root, bundle, hw=None):
        self.root, self.bundle = root, bundle
        self.hw = hw if hw is not None else hardware.detect()
        self.process = None
        self.events = queue.Queue()
        self.loading = False
        self.output = None
        self.state = core.LauncherState()
        config = load_user_config()
        self.nup, self.update_nup, self.dlc_nup = tk.StringVar(), tk.StringVar(), tk.StringVar()
        self.out_var = tk.StringVar(value=config.get('output', ''))
        self.status = tk.StringVar()
        self.preset = tk.StringVar(value=presets.LABELS['auto'])
        self.experimental = tk.BooleanVar(value=False)
        self.high_fps = tk.BooleanVar(value=True)
        self.notes = tk.StringVar()
        self.dirty = False

        root.title(TITLE)
        root.geometry('1000x760')
        root.minsize(900, 680)
        style = ttk.Style(root)
        style.theme_use('vista' if 'vista' in style.theme_names() else 'clam')
        style.configure('Title.TLabel', font=('Segoe UI', 20, 'bold'))
        style.configure('Sub.TLabel', foreground='#525963')
        style.configure('Warn.TLabel', foreground='#9a3d00')

        top = ttk.Frame(root, padding=(20, 16, 20, 6))
        top.pack(fill='x')
        ttk.Label(top, text=TITLE, style='Title.TLabel').pack(anchor='w')
        ttk.Label(top, text='Hyrule Warriors: Age of Imprisonment, built natively on this PC from your own game files.',
                  style='Sub.TLabel').pack(anchor='w', pady=(2, 0))
        ttk.Label(top, text='This PC: ' + self.hw.summary(), style='Sub.TLabel').pack(anchor='w', pady=(4, 0))

        self.tabs = ttk.Notebook(root)
        self.tabs.pack(fill='both', expand=True, padx=20, pady=8)
        self.build_play_tab()
        self.rows = {}
        self.build_graphics_tab()
        for tab in TABS:
            if tab != 'Graphics':
                self.build_settings_tab(tab)
        self.build_mods_tab()

        bottom = ttk.Frame(root, padding=(20, 0, 20, 14))
        bottom.pack(fill='x')
        ttk.Label(bottom, textvariable=self.status, wraplength=700).pack(side='left')
        self.save_button = ttk.Button(bottom, text='Save settings', command=self.save_settings)
        self.save_button.pack(side='right')
        self.play_button = ttk.Button(bottom, text='Play', command=self.play)
        self.play_button.pack(side='right', padx=8)

        root.protocol('WM_DELETE_WINDOW', self.close)
        root.after(100, self.poll)
        if self.out_var.get():
            self.open_output(self.out_var.get())
        else:
            self.refresh()

    # ---- tabs

    def build_play_tab(self):
        tab = ttk.Frame(self.tabs, padding=16)
        self.tabs.add(tab, text='Game')
        tab.columnconfigure(1, weight=1)
        tab.rowconfigure(9, weight=1)
        self.inputs = []
        for row, label, var, pick in ((0, 'Game file (.nup)', self.nup, self.pick_nup),
                                      (1, 'Update file (.nup, optional)', self.update_nup, self.pick_update),
                                      (2, 'DLC file (.nup, optional)', self.dlc_nup, self.pick_dlc),
                                      (3, 'Game folder', self.out_var, self.pick_output)):
            ttk.Label(tab, text=label).grid(row=row, column=0, sticky='w', padx=(0, 12), pady=5)
            entry = ttk.Entry(tab, textvariable=var)
            entry.grid(row=row, column=1, sticky='ew')
            button = ttk.Button(tab, text='Browse...', command=pick)
            button.grid(row=row, column=2, padx=(8, 0))
            self.inputs += [entry, button]
        ttk.Label(tab, style='Sub.TLabel', wraplength=900, text=
                  'Only the exact game build the compiler supports is accepted (update 196608). Your game files stay on '
                  'this PC; nothing is uploaded. Allow 20 GB of free space. The first build takes a while.').grid(
                      row=4, column=0, columnspan=3, sticky='w', pady=(4, 8))
        ttk.Checkbutton(tab, text='Build with 90 / 120 FPS support (those rates still speed up the whole game)',
                        variable=self.high_fps).grid(row=5, column=0, columnspan=3, sticky='w')
        actions = ttk.Frame(tab)
        actions.grid(row=6, column=0, columnspan=3, sticky='w', pady=10)
        self.build_button = ttk.Button(actions, text='Build / update', command=self.build)
        self.build_button.pack(side='left')
        self.cancel_button = ttk.Button(actions, text='Cancel', command=self.cancel, state='disabled')
        self.cancel_button.pack(side='left', padx=8)
        self.build_status = tk.StringVar()
        ttk.Label(tab, textvariable=self.build_status).grid(row=7, column=0, columnspan=3, sticky='w')
        self.log = ScrolledText(tab, height=12, font=('Consolas', 9), state='disabled', background='#f5f6f8',
                                relief='flat')
        self.log.grid(row=9, column=0, columnspan=3, sticky='nsew', pady=(8, 0))

    def build_graphics_tab(self):
        tab = ttk.Frame(self.tabs, padding=16)
        self.tabs.add(tab, text='Graphics')
        head = ttk.Frame(tab)
        head.grid(row=0, column=0, columnspan=3, sticky='w')
        ttk.Label(head, text='Preset').pack(side='left', padx=(0, 14))
        values = [presets.LABELS[n] for n in presets.NAMES] + ['Custom']
        self.preset_box = ttk.Combobox(head, textvariable=self.preset, values=values, state='readonly', width=12)
        self.preset_box.pack(side='left')
        self.preset_box.bind('<<ComboboxSelected>>', lambda _e: self.preset_chosen())
        ttk.Checkbutton(head, text='Allow experimental resolutions (1440p, 4K)', variable=self.experimental,
                        command=self.preset_chosen).pack(side='left', padx=16)
        ttk.Label(tab, textvariable=self.notes, style='Sub.TLabel', wraplength=900, justify='left').grid(
            row=1, column=0, columnspan=3, sticky='w', pady=(8, 12))
        self.add_rows(tab, 'Graphics', 2)

    def build_settings_tab(self, name):
        tab = ttk.Frame(self.tabs, padding=16)
        self.tabs.add(tab, text=name)
        self.add_rows(tab, name, 0)

    def add_rows(self, tab, name, first):
        for i, setting in enumerate(s for s in SETTINGS if s.tab == name):
            self.rows[setting.key] = SettingRow(tab, first + i, setting, self.setting_changed)

    def build_mods_tab(self):
        tab = ttk.Frame(self.tabs, padding=16)
        self.tabs.add(tab, text='Mods')
        tab.columnconfigure(0, weight=1)
        tab.rowconfigure(1, weight=1)
        ttk.Label(tab, style='Sub.TLabel', wraplength=900, text=
                  'Put each RomFS mod in its own folder inside the game folder\'s "mods" folder (either <mod>\\romfs\\... '
                  'or the files directly). Mods lower in the list win when two change the same file. They are merged '
                  'when you press Play.').grid(row=0, column=0, columnspan=2, sticky='w', pady=(0, 8))
        self.mod_list = tk.Listbox(tab, height=14, activestyle='none', font=('Segoe UI', 10))
        self.mod_list.grid(row=1, column=0, sticky='nsew')
        side = ttk.Frame(tab)
        side.grid(row=1, column=1, sticky='n', padx=(10, 0))
        for text, command in (('Enable / disable', self.toggle_mod), ('Move up', lambda: self.move_mod(-1)),
                              ('Move down', lambda: self.move_mod(1)), ('Open mods folder', self.open_mods),
                              ('Refresh', self.refresh_mods)):
            ttk.Button(side, text=text, command=command, width=18).pack(pady=3)
        self.mod_note = tk.StringVar()
        ttk.Label(tab, textvariable=self.mod_note, style='Sub.TLabel', wraplength=900).grid(
            row=2, column=0, columnspan=2, sticky='w', pady=(8, 0))

    # ---- output folder and settings

    def pick_file(self, var, title):
        value = filedialog.askopenfilename(title=title, filetypes=[('NUP game package', '*.nup')])
        if value:
            var.set(value)

    def pick_nup(self):
        self.pick_file(self.nup, 'Select your game NUP')

    def pick_update(self):
        self.pick_file(self.update_nup, 'Select the update NUP (optional)')

    def pick_dlc(self):
        self.pick_file(self.dlc_nup, 'Select the DLC NUP (optional)')

    def pick_output(self):
        parent = filedialog.askdirectory(title='Select your game folder, or where a new one should go')
        if parent:
            folder = Path(parent)
            if not (folder / core.COMPILER_STATE).is_file():
                folder = folder / OUTPUT_NAME
            self.open_output(folder)

    def open_output(self, folder):
        self.output = core.Output(folder)
        self.out_var.set(str(folder))
        self.state = core.LauncherState.load(folder)
        self.experimental.set(self.state.allow_experimental)
        self.high_fps.set(self.state.allow_high_fps)
        build = self.output.build_state() or {}
        if build and not self.nup.get():
            self.nup.set(build.get('nup', ''))
            self.update_nup.set(build.get('update_nup') or '')
            self.dlc_nup.set(build.get('dlc_nup') or '')
        save_user_config({'output': str(folder)})
        self.refresh()

    def built(self):
        return self.output is not None and self.output.status()[0] == 'ready'

    def refresh(self):
        """Reload settings, preset, mods and button states from the folder."""
        self.loading = True
        values = self.output.settings() if self.output else {s.key: s.default for s in SETTINGS}
        for key, row in self.rows.items():
            row.set(values[key])
        self.update_preset_label(values)
        self.loading = False
        self.dirty = False
        self.refresh_mods()
        state, text = self.output.status() if self.output else ('none', 'Choose a game folder on the Game tab.')
        self.build_status.set(text)
        ready = state == 'ready'
        self.play_button.configure(state='normal' if ready and not self.process else 'disabled')
        self.save_button.configure(state='normal' if ready else 'disabled')
        self.status.set('' if ready else 'Build the game first; settings can be saved once a build exists.')

    def update_preset_label(self, values):
        name = self.state.preset
        rec = presets.recommend(name, self.hw, self.experimental.get()) if name in presets.NAMES else None
        if rec and core.matches_preset(values, rec):
            self.preset.set(presets.LABELS[name])
        else:
            self.preset.set('Custom')
        self.show_notes(rec if rec and name == 'auto' else presets.auto(self.hw, self.experimental.get()),
                        name == 'auto')

    def show_notes(self, auto_rec, chosen):
        lead = (f'Auto picked {presets.LABELS[auto_rec.preset]} for this PC:' if chosen
                else f'Auto would pick {presets.LABELS[auto_rec.preset]} for this PC:')
        text = lead + '\n  • ' + '\n  • '.join(auto_rec.notes)
        if auto_rec.blocking:
            text = auto_rec.blocking + '\n\n' + text
        self.notes.set(text)

    def preset_chosen(self):
        label = self.preset.get()
        names = {v: k for k, v in presets.LABELS.items()}
        self.state.allow_experimental = self.experimental.get()
        if label not in names:
            return
        rec = presets.recommend(names[label], self.hw, self.experimental.get())
        self.loading = True
        for key, value in rec.values.items():
            if key in self.rows:
                self.rows[key].set(value)
        self.loading = False
        self.state.preset = names[label]
        self.show_notes(presets.auto(self.hw, self.experimental.get()), names[label] == 'auto')
        self.mark_dirty()

    def setting_changed(self):
        if self.loading:
            return
        self.state.preset = 'custom'
        self.preset.set('Custom')
        self.mark_dirty()

    def mark_dirty(self):
        self.dirty = True
        if self.built():
            self.status.set('Unsaved changes.')

    def collect(self):
        values = {key: row.get() for key, row in self.rows.items()}
        if self.state.preset in presets.NAMES:   # keys a preset sets that have no row of their own (LAZY_HEAP is one)
            rec = presets.recommend(self.state.preset, self.hw, self.experimental.get())
            for key, value in rec.values.items():
                values.setdefault(key, value)
        return values

    def save_settings(self, quiet=False):
        if not self.built():
            return False
        try:
            self.output.save_settings(self.collect())
        except ValueError as error:
            messagebox.showerror('Check the setting', str(error))
            return False
        self.state.allow_experimental = self.experimental.get()
        self.state.allow_high_fps = self.high_fps.get()
        self.state.save(self.output.folder)
        self.dirty = False
        if not quiet:
            self.status.set('Settings saved.')
        return True

    # ---- mods

    def refresh_mods(self):
        self.mod_list.delete(0, 'end')
        if not self.output:
            self.mod_note.set('')
            return
        from launcher import mods as modlib
        found = modlib.discover(self.output.mods_dir, self.state.mod_list())
        self.state.set_mod_list(found)
        for mod in found:
            self.mod_list.insert('end', ('[on]   ' if mod.enabled else '[off]  ') + mod.name)
        self.mod_note.set(f'{sum(m.enabled for m in found)} of {len(found)} mods on.' if found else
                          'No mods found.')

    def selected_mod(self):
        sel = self.mod_list.curselection()
        return sel[0] if sel else None

    def toggle_mod(self):
        i = self.selected_mod()
        if i is not None:
            self.state.mods[i]['enabled'] = not self.state.mods[i]['enabled']
            self.after_mod_change(i)

    def move_mod(self, step):
        i = self.selected_mod()
        if i is None or not 0 <= i + step < len(self.state.mods):
            return
        mods = self.state.mods
        mods[i], mods[i + step] = mods[i + step], mods[i]
        self.after_mod_change(i + step)

    def after_mod_change(self, select):
        if self.output:
            self.state.save(self.output.folder)
        self.refresh_mods()
        self.mod_list.selection_set(select)

    def open_mods(self):
        if not self.built():   # the compiler refuses a new output folder that already has files in it
            messagebox.showinfo(TITLE, 'Build the game first; the mods folder is made inside the game folder.')
            return
        self.output.mods_dir.mkdir(parents=True, exist_ok=True)
        if os.name == 'nt':
            os.startfile(self.output.mods_dir)  # noqa: S606 - opens the user's own folder in Explorer
        else:
            subprocess.Popen(['xdg-open', str(self.output.mods_dir)])

    # ---- build and play

    def busy(self, on):
        for widget in self.inputs:
            widget.configure(state='disabled' if on else 'normal')
        self.build_button.configure(state='disabled' if on else 'normal')
        self.cancel_button.configure(state='normal' if on else 'disabled')
        if on:
            self.play_button.configure(state='disabled')

    def append(self, text):
        self.log.configure(state='normal')
        self.log.insert('end', text)
        if int(self.log.index('end-1c').split('.')[0]) > 1400:
            self.log.delete('1.0', '400.0')
        self.log.see('end')
        self.log.configure(state='disabled')

    def start(self, kind, command):
        try:
            self.process = subprocess.Popen(command, cwd=self.bundle, stdout=subprocess.PIPE,
                                            stderr=subprocess.STDOUT, text=True, encoding='utf-8', errors='replace',
                                            creationflags=NO_WINDOW)
        except OSError as error:
            messagebox.showerror('Cannot start', str(error))
            return
        self.busy(True)
        proc = self.process

        def reader():
            for line in proc.stdout:
                self.events.put(('line', line))
            proc.stdout.close()
            self.events.put(('done', (proc.wait(), kind)))
        threading.Thread(target=reader, daemon=True).start()

    def build(self):
        nup = self.nup.get().strip()
        try:
            if not nup or not Path(nup).is_file():
                raise ValueError('Choose your game NUP first.')
            if not self.out_var.get().strip():
                raise ValueError('Choose a game folder first.')
            for name, var in (('Update', self.update_nup), ('DLC', self.dlc_nup)):
                value = var.get().strip()
                if value and not Path(value).is_file():
                    raise ValueError(f'The {name} file does not exist.')
                if value and Path(value).resolve() == Path(nup).resolve():
                    raise ValueError(f'The {name} file is the game file itself; leave it empty.')
        except ValueError as error:
            messagebox.showerror('Check your selection', str(error))
            return
        if self.output is None or Path(self.out_var.get()) != self.output.folder:
            self.open_output(self.out_var.get())
        self.state.allow_high_fps = self.high_fps.get()
        command = core.build_command(self.bundle, self.output.folder, nup, self.update_nup.get().strip() or None,
                                     self.dlc_nup.get().strip() or None, state=self.state)
        self.build_status.set('Building on this PC...')
        self.tabs.select(0)
        self.start('build', command)

    def play(self):
        if not self.built():
            return
        if self.dirty and not self.save_settings(quiet=True):
            return
        try:
            count, conflicts = self.output.apply_mods(self.state)
        except (OSError, RuntimeError) as error:
            messagebox.showerror('Mods', f'The mods could not be prepared: {error}')
            return
        self.state.save(self.output.folder)
        if conflicts:
            self.append(f'Mods: {len(conflicts)} files are in more than one mod; the lowest mod in the list wins.\n')
        self.status.set(f'Starting the game{f" with {count} mod files" if count else ""}...')
        self.start('launch', core.launch_command(self.bundle, self.output.folder))

    def poll(self):
        for _ in range(150):
            try:
                kind, value = self.events.get_nowait()
            except queue.Empty:
                break
            if kind == 'line':
                self.append(value)
                if value.startswith('[') and '/6]' in value:
                    self.build_status.set(value.strip())
            else:
                code, action = value
                self.process = None
                self.busy(False)
                if action == 'build' and code == 0:
                    self.apply_first_preset()
                self.refresh()
                if action == 'build':
                    self.build_status.set('Build complete.' if code == 0 else
                                          'Build stopped. See the log; build again to resume.')
                else:
                    self.status.set('Game closed.' if code == 0 else 'The game stopped with an error; see the log.')
        self.root.after(100, self.poll)

    def apply_first_preset(self):
        """After the first successful build, write the chosen preset (Auto by default) once."""
        if self.output.ini_path.is_file() and (self.output.folder / core.LAUNCHER_STATE).is_file():
            return
        if self.state.preset in presets.NAMES:
            core.apply_recommendation(self.output.folder,
                                      presets.recommend(self.state.preset, self.hw, self.experimental.get()))
        self.state.save(self.output.folder)

    def cancel(self):
        if self.process and self.process.poll() is None:
            if os.name == 'nt':
                subprocess.run(['taskkill', '/T', '/F', '/PID', str(self.process.pid)], capture_output=True,
                               creationflags=NO_WINDOW)
            else:
                self.process.terminate()
            self.build_status.set('Cancelled. Build again in the same folder to resume.')

    def close(self):
        if self.process and self.process.poll() is None:
            if not messagebox.askyesno(TITLE, 'A build or the game is still running. Stop it and close?'):
                return
            self.cancel()
        self.root.destroy()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bundle', type=Path, default=Path(__file__).resolve().parents[2],
                        help='the compiler bundle folder (holds python/ and source/)')
    parser.add_argument('--selftest', action='store_true', help='open, check the layout, close')
    args = parser.parse_args()
    if os.name == 'nt':
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    root = tk.Tk()
    app = Launcher(root, args.bundle.resolve())
    if args.selftest:
        root.update()
        root.update_idletasks()
        root.update()
        assert app.preset.get() in [presets.LABELS[n] for n in presets.NAMES] + ['Custom']
        assert set(app.rows) == {s.key for s in SETTINGS}
        for widget in (app.play_button, app.save_button, app.build_button):
            assert widget.winfo_ismapped() or widget.winfo_manager()
        root.destroy()
        return
    root.mainloop()


if __name__ == '__main__':
    main()
