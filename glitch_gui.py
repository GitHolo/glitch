import ctypes
import os
import queue
import random
import re
import threading
import time
import tkinter as tk
from datetime import datetime
from tkinter import filedialog, messagebox, ttk

import numpy as np
from PIL import Image, ImageTk

import glitch

BG = '#0e1017'
PANEL = '#161925'
CARD = '#1d2233'
HOVER = '#252c42'
BORDER = '#2d354d'
TEXT = '#e5e9f0'
MUTED = '#94a3b8'
CYAN = '#22d3ee'
PINK = '#f43f5e'

IMG_EXTS = ('.png', '.jpg', '.jpeg', '.bmp', '.webp', '.jfif')


class Tooltip:
    def __init__(self, widget, get_text, delay=80):
        self.widget = widget
        self.get_text = get_text
        self.delay = delay
        self.after_id = None
        self.win = None

        widget.bind('<Enter>', self._enter, add='+')
        widget.bind('<Leave>', self._leave, add='+')
        widget.bind('<Unmap>', self._leave, add='+')
        widget.bind('<Destroy>', self._leave, add='+')
        widget.bind('<ButtonPress-1>', self._click, add='+')

    def _enter(self, _e=None):
        self._cancel()
        self.after_id = self.widget.after(self.delay, self.show)

    def _leave(self, _e=None):
        self._cancel()
        self.hide()

    def _click(self, _e=None):
        self._cancel()
        self.hide() if self.win else self.show()

    def _cancel(self):
        if self.after_id is not None:
            try:
                self.widget.after_cancel(self.after_id)
            except Exception:
                pass
            self.after_id = None

    def show(self):
        if self.win:
            return
        msg = self.get_text() if callable(self.get_text) else str(self.get_text)
        if not msg:
            return

        w = tk.Toplevel(self.widget)
        w.wm_overrideredirect(True)
        try:
            w.attributes('-topmost', True)
        except Exception:
            pass
        w.configure(bg=CYAN)

        box = tk.Frame(w, bg='#0b0f19', padx=12, pady=10)
        box.pack(padx=1, pady=1)
        tk.Label(box, text=msg, justify='left', anchor='w', wraplength=420, bg='#0b0f19', fg=TEXT, font=('Segoe UI', 9)).pack()

        w.update_idletasks()
        tw, th = w.winfo_reqwidth(), w.winfo_reqheight()
        sw, sh = w.winfo_screenwidth(), w.winfo_screenheight()

        x = self.widget.winfo_rootx() + self.widget.winfo_width() + 10
        y = self.widget.winfo_rooty() - 6
        if x + tw > sw - 12:
            x = max(12, self.widget.winfo_rootx() - tw - 10)
        if y + th > sh - 16:
            y = max(12, sh - th - 16)

        w.geometry(f'+{x}+{y}')
        self.win = w

    def hide(self):
        if self.win:
            try:
                self.win.destroy()
            except Exception:
                pass
            self.win = None


class GlitchApp:
    def __init__(self, root, initial_input=None):
        self.root = root
        self.root.title('glitch studio')
        self.root.geometry('1320x840')
        self.root.minsize(1020, 680)
        self.root.configure(bg=BG)

        self.input_var = tk.StringVar(value=initial_input or glitch.INPUT_IMAGE)
        self.preset_var = tk.StringVar(value='meltdown')
        self.seed_var = tk.StringVar(value='' if glitch.SEED is None else str(glitch.SEED))
        self.auto_var = tk.BooleanVar(value=True)
        self.fast_var = tk.BooleanVar(value=True)
        self.view_var = tk.StringVar(value='glitched')
        self.tab_var = tk.StringVar(value='preview')
        self.lookup_cmp_var = tk.BooleanVar(value=False)

        self.core_var = tk.DoubleVar(value=float(glitch.CORE_PRESERVE))
        self.enabled = {}
        self.strengths = {}
        self.val_labels = {}

        for name in glitch.EFFECT_INFO:
            val = float(glitch.SELECTED_EFFECTS.get(name, 0.0))
            on = val > 0.0
            self.enabled[name] = tk.BooleanVar(value=on)
            self.strengths[name] = tk.DoubleVar(value=val if on else 0.50)

        self.src_cache = None
        self.src_key = None
        self.orig_pil = None
        self.glitched_pil = None
        self.lookup_pil = None
        self.lookup_path = None
        self.photo_ref = None
        self.seq = 0
        self.debounce_id = None
        self.lock = threading.Lock()
        self.q = queue.Queue()
        self.loading_preset = False
        self.lookup_items = []

        self._style()
        self._build_ui()

        self.root.bind('<Control-s>', lambda _e: self.save_out())
        self.root.bind('<Control-S>', lambda _e: self.save_out())
        self.root.bind('<F5>', lambda _e: self.render_soon(now=True))

        self.refresh_inputs()
        self.refresh_outputs()
        self.poll_queue()
        self.load_src()

    def _style(self):
        s = ttk.Style()
        try:
            s.theme_use('clam')
        except Exception:
            pass
        s.configure('Dark.TCombobox', fieldbackground=CARD, background=CARD, foreground=TEXT, arrowcolor=CYAN, bordercolor=BORDER)
        s.map('Dark.TCombobox', fieldbackground=[('readonly', CARD)], foreground=[('readonly', TEXT)], selectbackground=[('readonly', HOVER)], selectforeground=[('readonly', TEXT)])

    def _btn(self, parent, text, cmd, bg=CARD, fg=TEXT, bold=False, padx=10, pady=4):
        return tk.Button(
            parent, text=text, command=cmd, bg=bg, fg=fg,
            activebackground=HOVER, activeforeground='#ffffff',
            relief='flat', bd=0, padx=padx, pady=pady, cursor='hand2',
            font=('Segoe UI', 9, 'bold' if bold else 'normal'),
        )

    def _info_icon(self, parent, key):
        lbl = tk.Label(
            parent, text='i', width=2, bg='#1e293b', fg=CYAN,
            font=('Segoe UI', 9, 'bold'), cursor='question_arrow',
            highlightthickness=1, highlightbackground=CYAN,
        )
        lbl.bind('<Enter>', lambda _e: lbl.configure(bg=CYAN, fg='#0b0f19'), add='+')
        lbl.bind('<Leave>', lambda _e: lbl.configure(bg='#1e293b', fg=CYAN), add='+')
        Tooltip(lbl, lambda k=key: glitch.EFFECT_DETAILS.get(k, glitch.EFFECT_INFO.get(k, '')))
        return lbl

    def _build_ui(self):
        # top bar
        top = tk.Frame(self.root, bg=PANEL, highlightthickness=1, highlightbackground=BORDER)
        top.pack(fill='x', padx=10, pady=(10, 6))

        tk.Label(top, text='input:', bg=PANEL, fg=MUTED, font=('Segoe UI', 9, 'bold')).pack(side='left', padx=(10, 4), pady=8)
        self.in_combo = ttk.Combobox(top, textvariable=self.input_var, width=22, style='Dark.TCombobox')
        self.in_combo.pack(side='left', padx=2, pady=8)
        self.in_combo.bind('<<ComboboxSelected>>', lambda _e: self.load_src())
        self.in_combo.bind('<Return>', lambda _e: self.load_src())
        self._btn(top, 'browse...', self.browse).pack(side='left', padx=(4, 12), pady=8)

        tk.Label(top, text='preset:', bg=PANEL, fg=MUTED, font=('Segoe UI', 9, 'bold')).pack(side='left', padx=(4, 4))
        self.preset_combo = ttk.Combobox(top, textvariable=self.preset_var, values=list(glitch.PRESETS.keys()), state='readonly', width=13, style='Dark.TCombobox')
        self.preset_combo.pack(side='left', padx=2)
        self.preset_combo.bind('<<ComboboxSelected>>', lambda _e: self.apply_preset(self.preset_var.get()))

        tk.Label(top, text='seed:', bg=PANEL, fg=MUTED, font=('Segoe UI', 9, 'bold')).pack(side='left', padx=(14, 4))
        seed_box = tk.Entry(top, textvariable=self.seed_var, width=8, bg=CARD, fg=TEXT, insertbackground=CYAN, relief='flat', highlightthickness=1, highlightbackground=BORDER, font=('Consolas', 9))
        seed_box.pack(side='left', padx=2)
        seed_box.bind('<Return>', lambda _e: self.render_soon(now=True))
        self._btn(top, 'reroll', self.reroll_seed).pack(side='left', padx=(4, 12))

        self._btn(top, 'save output (ctrl+s)', self.save_out, bg='#0891b2', fg='#ffffff', bold=True).pack(side='right', padx=(6, 10), pady=8)
        self._btn(top, 'lookup outputs', lambda: self.show_tab('lookup'), fg=CYAN).pack(side='right', padx=4, pady=8)

        # main split
        body = tk.Frame(self.root, bg=BG)
        body.pack(fill='both', expand=True, padx=10, pady=(0, 6))

        left = tk.Frame(body, bg=PANEL, width=490, highlightthickness=1, highlightbackground=BORDER)
        left.pack(side='left', fill='y', padx=(0, 8))
        left.pack_propagate(False)
        self._build_controls(left)

        right = tk.Frame(body, bg=PANEL, highlightthickness=1, highlightbackground=BORDER)
        right.pack(side='right', fill='both', expand=True)
        self._build_right(right)

        self.status_var = tk.StringVar(value='ready')
        tk.Label(self.root, textvariable=self.status_var, anchor='w', bg=PANEL, fg=MUTED, padx=12, pady=5, font=('Consolas', 9), highlightthickness=1, highlightbackground=BORDER).pack(fill='x', padx=10, pady=(0, 10))

    def _build_controls(self, parent):
        hdr = tk.Frame(parent, bg=PANEL)
        hdr.pack(fill='x', padx=12, pady=(10, 6))
        tk.Label(hdr, text='effects & strengths', bg=PANEL, fg=CYAN, font=('Segoe UI', 10, 'bold')).pack(side='left')
        tk.Label(hdr, text='hover [i] to see how it works', bg=PANEL, fg=MUTED, font=('Segoe UI', 8)).pack(side='right')

        # core preserve pinned at top
        core_card = tk.Frame(parent, bg=CARD, highlightthickness=1, highlightbackground=CYAN, padx=10, pady=8)
        core_card.pack(fill='x', padx=10, pady=(0, 8))

        ctop = tk.Frame(core_card, bg=CARD)
        ctop.pack(fill='x')
        tk.Label(ctop, text='core preserve', bg=CARD, fg='#ffffff', font=('Segoe UI', 9, 'bold')).pack(side='left')
        self.core_lbl = tk.Label(ctop, text=f'{self.core_var.get():.2f}', bg=CARD, fg=CYAN, font=('Consolas', 9, 'bold'))
        self.core_lbl.pack(side='right', padx=(6, 0))
        self._info_icon(ctop, 'core_preserve').pack(side='right', padx=(4, 4))

        tk.Scale(
            core_card, from_=0.0, to=1.0, resolution=0.01, orient='horizontal',
            variable=self.core_var, showvalue=False, bg=CARD, fg=CYAN,
            troughcolor='#0f1320', activebackground=CYAN, highlightthickness=0, bd=0,
            sliderlength=16, command=self._on_core,
        ).pack(fill='x', pady=(4, 0))

        # scrollable effects list
        wrap = tk.Frame(parent, bg=PANEL)
        wrap.pack(fill='both', expand=True, padx=10, pady=(0, 6))
        canvas = tk.Canvas(wrap, bg=PANEL, highlightthickness=0, bd=0)
        sb = ttk.Scrollbar(wrap, orient='vertical', command=canvas.yview)
        self.fx_frame = tk.Frame(canvas, bg=PANEL)

        self.fx_frame.bind('<Configure>', lambda _e: canvas.configure(scrollregion=canvas.bbox('all')))
        wid = canvas.create_window((0, 0), window=self.fx_frame, anchor='nw')
        canvas.bind('<Configure>', lambda e: canvas.itemconfigure(wid, width=e.width))
        canvas.configure(yscrollcommand=sb.set)
        canvas.pack(side='left', fill='both', expand=True)
        sb.pack(side='right', fill='y')

        scroll = lambda e: canvas.yview_scroll(int(-1 * (e.delta / 120)), 'units')
        canvas.bind('<Enter>', lambda _e: canvas.bind_all('<MouseWheel>', scroll))
        canvas.bind('<Leave>', lambda _e: canvas.unbind_all('<MouseWheel>'))

        for name in glitch.EFFECT_INFO:
            self._make_row(self.fx_frame, name)

        foot = tk.Frame(parent, bg=PANEL)
        foot.pack(fill='x', padx=10, pady=(2, 10))
        self._btn(foot, 'randomize', self.randomize, fg=CYAN).pack(side='left', padx=(0, 6))
        self._btn(foot, 'clear', self.clear_effects, fg=PINK).pack(side='left', padx=(0, 6))
        self._btn(foot, 'copy config', self.copy_cfg).pack(side='right')

    def _make_row(self, parent, name):
        is_orig = (name == 'pixel_sort')
        row = tk.Frame(parent, bg=CARD, highlightthickness=1, highlightbackground='#3b2f4a' if is_orig else BORDER, padx=8, pady=6)
        row.pack(fill='x', pady=3)

        top = tk.Frame(row, bg=CARD)
        top.pack(fill='x')

        tk.Checkbutton(
            top, text=name, variable=self.enabled[name], command=self._on_toggle,
            bg=CARD, fg=TEXT, activebackground=CARD, activeforeground=CYAN,
            selectcolor='#0f1320', highlightthickness=0, bd=0, cursor='hand2', font=('Consolas', 9, 'bold'),
        ).pack(side='left')

        if is_orig:
            tk.Label(top, text='ORIGINAL', bg='#4c1d95', fg='#ddd6fe', padx=5, pady=1, font=('Segoe UI', 7, 'bold')).pack(side='left', padx=(6, 0))

        on = self.enabled[name].get()
        lbl = tk.Label(top, text=f'{self.strengths[name].get():.2f}' if on else 'OFF', width=4, anchor='e', bg=CARD, fg=CYAN if on else MUTED, font=('Consolas', 9, 'bold'))
        lbl.pack(side='right', padx=(4, 0))
        self.val_labels[name] = lbl
        self._info_icon(top, name).pack(side='right', padx=(6, 4))

        tk.Scale(
            row, from_=0.0, to=1.5, resolution=0.01, orient='horizontal',
            variable=self.strengths[name], showvalue=False, bg=CARD, fg=CYAN,
            troughcolor='#0f1320', activebackground=CYAN, highlightthickness=0, bd=0,
            sliderlength=15, command=lambda val, n=name: self._on_slide(n, val),
        ).pack(fill='x', pady=(2, 0))

    def _build_right(self, parent):
        bar = tk.Frame(parent, bg=PANEL, highlightthickness=1, highlightbackground=BORDER)
        bar.pack(fill='x')

        self.tab_prev_btn = self._btn(bar, 'live preview', lambda: self.show_tab('preview'), bg=CYAN, fg='#0b0f19', bold=True)
        self.tab_prev_btn.pack(side='left', padx=(8, 4), pady=6)

        self.tab_look_btn = self._btn(bar, 'output lookup', lambda: self.show_tab('lookup'))
        self.tab_look_btn.pack(side='left', padx=4, pady=6)

        self.prev_bar = tk.Frame(bar, bg=PANEL)
        self.prev_bar.pack(side='right', padx=8, pady=4)

        for mode, label in [('glitched', 'glitched'), ('original', 'original'), ('compare', 'split')]:
            tk.Radiobutton(
                self.prev_bar, text=label, value=mode, variable=self.view_var, command=self.draw_preview,
                bg=PANEL, fg=TEXT, activebackground=PANEL, activeforeground=CYAN, selectcolor='#0f1320',
                indicatoron=False, padx=8, pady=3, bd=0, cursor='hand2', font=('Segoe UI', 8, 'bold'),
            ).pack(side='left', padx=2)

        tk.Checkbutton(self.prev_bar, text='auto', variable=self.auto_var, bg=PANEL, fg=MUTED, activebackground=PANEL, selectcolor='#0f1320', highlightthickness=0, font=('Segoe UI', 8)).pack(side='left', padx=(8, 2))
        tk.Checkbutton(self.prev_bar, text='fast (<=900px)', variable=self.fast_var, command=self.load_src, bg=PANEL, fg=MUTED, activebackground=PANEL, selectcolor='#0f1320', highlightthickness=0, font=('Segoe UI', 8)).pack(side='left', padx=(2, 6))
        self._btn(self.prev_bar, 'render', lambda: self.render_soon(now=True), fg=CYAN, padx=8, pady=3).pack(side='left')

        self.content = tk.Frame(parent, bg='#0a0c12')
        self.content.pack(fill='both', expand=True)

        # output lookup sidebar (hidden until tab clicked)
        self.lookup_panel = tk.Frame(self.content, bg=PANEL, width=275, highlightthickness=1, highlightbackground=BORDER)

        ltop = tk.Frame(self.lookup_panel, bg=PANEL)
        ltop.pack(fill='x', padx=8, pady=(8, 4))
        tk.Label(ltop, text='saved outputs', bg=PANEL, fg=CYAN, font=('Segoe UI', 9, 'bold')).pack(side='left')
        self._btn(ltop, 'refresh', self.refresh_outputs, padx=7, pady=2).pack(side='right')

        lwrap = tk.Frame(self.lookup_panel, bg=PANEL)
        lwrap.pack(fill='both', expand=True, padx=8, pady=4)
        self.out_list = tk.Listbox(lwrap, bg='#0d1018', fg=TEXT, selectbackground='#0891b2', selectforeground='#ffffff', highlightthickness=1, highlightbackground=BORDER, bd=0, font=('Consolas', 9))
        lsb = ttk.Scrollbar(lwrap, orient='vertical', command=self.out_list.yview)
        self.out_list.configure(yscrollcommand=lsb.set)
        self.out_list.pack(side='left', fill='both', expand=True)
        lsb.pack(side='right', fill='y')
        self.out_list.bind('<<ListboxSelect>>', self._on_pick_output)

        self.lookup_meta = tk.StringVar(value='pick an output to view')
        tk.Label(self.lookup_panel, textvariable=self.lookup_meta, justify='left', wraplength=250, bg=PANEL, fg=MUTED, font=('Consolas', 8)).pack(fill='x', padx=8, pady=(2, 6))

        tk.Checkbutton(self.lookup_panel, text='compare vs input', variable=self.lookup_cmp_var, command=self.draw_preview, bg=PANEL, fg=TEXT, activebackground=PANEL, selectcolor='#0f1320', highlightthickness=0, font=('Segoe UI', 8)).pack(anchor='w', padx=8, pady=(0, 6))

        lbtns = tk.Frame(self.lookup_panel, bg=PANEL)
        lbtns.pack(fill='x', padx=8, pady=(0, 8))
        self._btn(lbtns, 'use as input (re-glitch)', self.use_as_input, bg='#0891b2', fg='#ffffff', bold=True).pack(fill='x', pady=2)
        self._btn(lbtns, 'open file', self.open_output).pack(fill='x', pady=2)
        self._btn(lbtns, 'open outputs folder', self.open_folder).pack(fill='x', pady=2)

        self.canvas = tk.Canvas(self.content, bg='#0a0c12', highlightthickness=0, bd=0)
        self.canvas.pack(side='right', fill='both', expand=True)
        self.canvas.bind('<Configure>', lambda _e: self.draw_preview())

    # --- controls / callbacks ---

    def refresh_inputs(self):
        imgs = sorted(f for f in os.listdir('.') if os.path.isfile(f) and os.path.splitext(f)[1].lower() in IMG_EXTS)
        self.in_combo['values'] = imgs

    def browse(self):
        p = filedialog.askopenfilename(title='pick image', initialdir=os.getcwd(), filetypes=[('images', '*.png *.jpg *.jpeg *.bmp *.webp *.jfif'), ('all', '*.*')])
        if p:
            try:
                rel = os.path.relpath(p, os.getcwd())
                if not rel.startswith('..'):
                    p = rel
            except Exception:
                pass
            self.input_var.set(p)
            self.load_src()

    def _on_core(self, val):
        self.core_lbl.configure(text=f'{float(val):.2f}')
        if self.loading_preset:
            return
        self.preset_var.set('custom')
        if self.auto_var.get():
            self.render_soon()

    def _on_slide(self, name, val):
        if self.loading_preset:
            self._set_val_lbl(name)
            return
        if float(val) > 0.0 and not self.enabled[name].get():
            self.enabled[name].set(True)
        self._set_val_lbl(name)
        self.preset_var.set('custom')
        if self.auto_var.get():
            self.render_soon()

    def _on_toggle(self):
        if self.loading_preset:
            return
        for name in glitch.EFFECT_INFO:
            if self.enabled[name].get() and self.strengths[name].get() <= 0.0:
                self.strengths[name].set(0.55)
            self._set_val_lbl(name)
        self.preset_var.set('custom')
        if self.auto_var.get():
            self.render_soon(now=True)

    def _set_val_lbl(self, name):
        on = self.enabled[name].get() and self.strengths[name].get() > 0.0
        self.val_labels[name].configure(text=f'{self.strengths[name].get():.2f}' if on else 'OFF', fg=CYAN if on else MUTED)

    def apply_preset(self, name):
        if name not in glitch.PRESETS:
            return
        cfg = glitch.PRESETS[name]
        self.loading_preset = True
        self.preset_var.set(name)
        self.core_var.set(cfg['core'])
        self.core_lbl.configure(text=f"{cfg['core']:.2f}")
        eff = cfg['effects']
        for k in glitch.EFFECT_INFO:
            if eff.get(k, 0) > 0:
                self.enabled[k].set(True)
                self.strengths[k].set(eff[k])
            else:
                self.enabled[k].set(False)
            self._set_val_lbl(k)
        # release on idle so queued Scale commands from .set() don't flip preset back to 'custom'
        self.root.after_idle(lambda: setattr(self, 'loading_preset', False))
        self.render_soon(now=True)

    def randomize(self):
        self.loading_preset = True
        picked = random.sample(list(glitch.EFFECT_INFO.keys()), k=random.randint(3, 6))
        for k in glitch.EFFECT_INFO:
            if k in picked:
                self.enabled[k].set(True)
                self.strengths[k].set(round(random.uniform(0.35, 0.95), 2))
            else:
                self.enabled[k].set(False)
            self._set_val_lbl(k)
        self.core_var.set(round(random.uniform(0.45, 0.72), 2))
        self.core_lbl.configure(text=f'{self.core_var.get():.2f}')
        self.preset_var.set('custom')
        self.root.after_idle(lambda: setattr(self, 'loading_preset', False))
        self.render_soon(now=True)

    def clear_effects(self):
        self.loading_preset = True
        for k in glitch.EFFECT_INFO:
            self.enabled[k].set(False)
            self._set_val_lbl(k)
        self.preset_var.set('custom')
        self.root.after_idle(lambda: setattr(self, 'loading_preset', False))
        self.render_soon(now=True)

    def reroll_seed(self):
        self.seed_var.set(str(random.randint(1, 999999)))
        self.render_soon(now=True)

    def _get_effects(self):
        out = {}
        for k in glitch.EFFECT_INFO:
            if self.enabled[k].get():
                v = round(float(self.strengths[k].get()), 2)
                if v > 0.0:
                    out[k] = v
        return out

    def _get_seed(self):
        raw = self.seed_var.get().strip()
        if not raw:
            return None
        try:
            return int(raw)
        except ValueError:
            return abs(hash(raw)) % (2**31)

    def copy_cfg(self):
        txt = f"CORE_PRESERVE = {round(float(self.core_var.get()), 2)}\nSELECTED_EFFECTS = {self._get_effects()}"
        self.root.clipboard_clear()
        self.root.clipboard_append(txt)
        self.status_var.set('copied config to clipboard')

    # --- rendering ---

    def load_src(self):
        p = self.input_var.get().strip()
        if not p or not os.path.exists(p):
            self.status_var.set(f"can't find '{p}'")
            return
        cap = 900 if self.fast_var.get() else None
        key = (os.path.abspath(p), cap, os.path.getmtime(p))
        try:
            if key != self.src_key:
                self.status_var.set(f"loading '{p}'...")
                self.root.update_idletasks()
                src = glitch.load_image(p, max_size=cap)
                self.src_cache = src
                self.src_key = key
                if src['has_alpha']:
                    self.orig_pil = Image.fromarray(np.dstack([src['rgb'], src['alpha']]), mode='RGBA')
                else:
                    self.orig_pil = Image.fromarray(src['rgb'], mode='RGB')
        except Exception as e:
            self.status_var.set(f'error: {e}')
            return
        self.render_soon(now=True)

    def render_soon(self, now=False):
        if self.debounce_id is not None:
            try:
                self.root.after_cancel(self.debounce_id)
            except Exception:
                pass
            self.debounce_id = None
        if now:
            self._start_render()
        else:
            # small delay so dragging a slider doesn't spam renders
            self.debounce_id = self.root.after(95, self._start_render)

    def poll_queue(self):
        latest = None
        while True:
            try:
                latest = self.q.get_nowait()
            except queue.Empty:
                break

        if latest is not None:
            seq, img, used, dt, core, err = latest
            if seq == self.seq:
                if err:
                    self.status_var.set(f'render error: {err}')
                else:
                    self.glitched_pil = img
                    if self.tab_var.get() == 'preview':
                        self.draw_preview()
                    self.status_var.set(f"preview {img.width}x{img.height} ({dt:.2f}s) | {', '.join(used) or 'none'} | core={core:.2f}")

        try:
            if self.root.winfo_exists():
                self.root.after(25, self.poll_queue)
        except tk.TclError:
            pass

    def _start_render(self):
        self.debounce_id = None
        if self.src_cache is None:
            self.load_src()
            return

        self.seq += 1
        seq = self.seq
        src = self.src_cache
        eff = self._get_effects()
        core = float(self.core_var.get())
        seed = self._get_seed()
        self.status_var.set('rendering...')

        def _work():
            t0 = time.perf_counter()
            with self.lock:
                if seq != self.seq:
                    return
                try:
                    img, used = glitch.run_glitch(src, effects=eff, core=core, seed=seed)
                    self.q.put((seq, img, used, time.perf_counter() - t0, core, None))
                except Exception as e:
                    self.q.put((seq, None, None, 0.0, core, e))

        threading.Thread(target=_work, daemon=True).start()

    # --- saving & output lookup ---

    def save_out(self):
        p = self.input_var.get().strip()
        if not p or not os.path.exists(p):
            messagebox.showerror('error', f"can't find '{p}'")
            return
        self.status_var.set('saving full res...')
        self.root.update_idletasks()
        try:
            out = glitch.glitch_file(
                p, glitch.OUTPUT_IMAGE,
                effects=self._get_effects(),
                core=float(self.core_var.get()),
                out_dir=glitch.ARCHIVE_DIR,
                seed=self._get_seed(),
            )
            self.refresh_outputs()
            self.status_var.set(f"saved '{out}' (old output moved to '{glitch.ARCHIVE_DIR}/')")
        except Exception as e:
            messagebox.showerror('save failed', str(e))
            self.status_var.set(f'save failed: {e}')

    def show_tab(self, tab):
        self.tab_var.set(tab)
        if tab == 'preview':
            self.lookup_panel.pack_forget()
            self.prev_bar.pack(side='right', padx=8, pady=4)
            self.tab_prev_btn.configure(bg=CYAN, fg='#0b0f19', font=('Segoe UI', 9, 'bold'))
            self.tab_look_btn.configure(bg=CARD, fg=TEXT, font=('Segoe UI', 9, 'normal'))
        else:
            self.prev_bar.pack_forget()
            self.lookup_panel.pack(side='left', fill='y')
            self.tab_look_btn.configure(bg=CYAN, fg='#0b0f19', font=('Segoe UI', 9, 'bold'))
            self.tab_prev_btn.configure(bg=CARD, fg=TEXT, font=('Segoe UI', 9, 'normal'))
            self.refresh_outputs(pick_first=True)
        self.draw_preview()

    def refresh_outputs(self, pick_first=False):
        items = []
        if os.path.exists(glitch.OUTPUT_IMAGE):
            items.append((f'[latest] {glitch.OUTPUT_IMAGE}', glitch.OUTPUT_IMAGE))

        if os.path.isdir(glitch.ARCHIVE_DIR):
            files = [
                f for f in os.listdir(glitch.ARCHIVE_DIR)
                if os.path.isfile(os.path.join(glitch.ARCHIVE_DIR, f)) and os.path.splitext(f)[1].lower() in IMG_EXTS
            ]
            # newest oldN.png first
            files.sort(key=lambda fn: (0, -int(m.group(1))) if (m := re.search(r'(\d+)', fn)) else (1, fn))
            for fn in files:
                items.append((f'outputs/{fn}', os.path.join(glitch.ARCHIVE_DIR, fn)))

        prev = self.lookup_path
        self.lookup_items = items
        self.out_list.delete(0, tk.END)
        for label, _ in items:
            self.out_list.insert(tk.END, label)

        if not items:
            self.lookup_meta.set('nothing saved yet')
            self.lookup_pil = None
            self.lookup_path = None
            return

        idx = next((i for i, (_, p) in enumerate(items) if p == prev), 0)
        if pick_first or prev:
            self.out_list.selection_clear(0, tk.END)
            self.out_list.selection_set(idx)
            self._load_output(idx)

    def _on_pick_output(self, _e=None):
        sel = self.out_list.curselection()
        if sel:
            self._load_output(int(sel[0]))

    def _load_output(self, idx):
        if idx < 0 or idx >= len(self.lookup_items):
            return
        _, path = self.lookup_items[idx]
        try:
            with Image.open(path) as im:
                loaded = im.convert('RGBA') if im.mode == 'RGBA' else im.convert('RGB')
            st = os.stat(path)
            self.lookup_pil = loaded
            self.lookup_path = path
            self.lookup_meta.set(f"{path}\n{loaded.width}x{loaded.height} | {st.st_size / 1024:.1f} kb\n{datetime.fromtimestamp(st.st_mtime).strftime('%Y-%m-%d %H:%M:%S')}")
            self.draw_preview()
        except Exception as e:
            self.lookup_meta.set(f'error: {e}')

    def use_as_input(self):
        if self.lookup_path and os.path.exists(self.lookup_path):
            self.input_var.set(self.lookup_path)
            self.show_tab('preview')
            self.load_src()

    def open_output(self):
        if self.lookup_path and os.path.exists(self.lookup_path):
            os.startfile(os.path.abspath(self.lookup_path))

    def open_folder(self):
        os.makedirs(glitch.ARCHIVE_DIR, exist_ok=True)
        os.startfile(os.path.abspath(glitch.ARCHIVE_DIR))

    # --- canvas drawing ---

    def draw_preview(self):
        cw, ch = self.canvas.winfo_width(), self.canvas.winfo_height()
        if cw < 20 or ch < 20:
            return
        self.canvas.delete('all')

        if self.tab_var.get() == 'lookup':
            if self.lookup_pil is None:
                self.canvas.create_text(cw // 2, ch // 2, text='pick an output on the left', fill=MUTED, font=('Segoe UI', 11))
                return
            if self.lookup_cmp_var.get() and self.orig_pil is not None:
                self._draw_split(cw, ch, self.orig_pil, self.lookup_pil, 'input', os.path.basename(self.lookup_path or 'output'))
            else:
                self._draw_one(cw, ch, self.lookup_pil)
            return

        mode = self.view_var.get()
        if mode == 'original':
            if self.orig_pil:
                self._draw_one(cw, ch, self.orig_pil)
        elif mode == 'compare':
            if self.orig_pil and self.glitched_pil:
                self._draw_split(cw, ch, self.orig_pil, self.glitched_pil, 'original', 'glitched')
            elif self.orig_pil:
                self._draw_one(cw, ch, self.orig_pil)
        else:
            img = self.glitched_pil or self.orig_pil
            if img:
                self._draw_one(cw, ch, img)

    def _fit(self, img, mw, mh):
        scale = min(mw / max(img.width, 1), mh / max(img.height, 1))
        nw, nh = max(1, int(img.width * scale)), max(1, int(img.height * scale))
        return img.resize((nw, nh), Image.Resampling.NEAREST if scale > 2.0 else Image.Resampling.LANCZOS)

    def _draw_one(self, cw, ch, img):
        self.photo_ref = ImageTk.PhotoImage(self._fit(img, max(10, cw - 24), max(10, ch - 24)))
        self.canvas.create_image(cw // 2, ch // 2, image=self.photo_ref, anchor='center')

    def _draw_split(self, cw, ch, left, right, t1, t2):
        hw, mh = max(10, (cw - 36) // 2), max(10, ch - 48)
        f1, f2 = self._fit(left, hw, mh), self._fit(right, hw, mh)
        w, h = f1.width + f2.width + 16, max(f1.height, f2.height)

        combo = Image.new('RGBA', (w, h), (10, 12, 18, 255))
        combo.paste(f1.convert('RGBA'), (0, (h - f1.height) // 2))
        combo.paste(f2.convert('RGBA'), (f1.width + 16, (h - f2.height) // 2))

        self.photo_ref = ImageTk.PhotoImage(combo)
        cx, cy = cw // 2, ch // 2 + 8
        self.canvas.create_image(cx, cy, image=self.photo_ref, anchor='center')
        ty = max(14, cy - h // 2 - 14)
        self.canvas.create_text(cx - w // 2 + f1.width // 2, ty, text=t1, fill=MUTED, font=('Segoe UI', 9, 'bold'))
        self.canvas.create_text(cx + w // 2 - f2.width // 2, ty, text=t2, fill=CYAN, font=('Segoe UI', 9, 'bold'))


def launch_gui(initial_input=None):
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    root = tk.Tk()
    GlitchApp(root, initial_input=initial_input)
    root.mainloop()


if __name__ == '__main__':
    launch_gui()
