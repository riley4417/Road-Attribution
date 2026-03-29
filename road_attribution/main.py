"""
main.py
Road Centerline Attribution Tool — Desktop GUI
Attributes road centerlines (road name, address ranges, speed limit) from address point data.
"""

import os
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

import geopandas as gpd
import pandas as pd
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk
from matplotlib.figure import Figure
from matplotlib.lines import Line2D

from attribution_engine import attribute_centerlines
from chatbot import AttributeAnalyst


# ---------------------------------------------------------------------------
# Dialogs
# ---------------------------------------------------------------------------

class FieldMappingDialog(tk.Toplevel):
    """Configure which address-point fields to use for name and house number."""

    def __init__(self, parent, fields, current=None):
        super().__init__(parent)
        self.title("Configure Address Point Fields")
        self.resizable(False, False)
        self.result = None

        current = current or {}
        padding = {"padx": 8, "pady": 4}

        frm = ttk.Frame(self, padding=15)
        frm.pack(fill=tk.BOTH, expand=True)

        ttk.Label(frm, text="Map Address Point Fields",
                  font=("TkDefaultFont", 10, "bold")).grid(
            row=0, column=0, columnspan=2, pady=(0, 12))

        # Street name field
        ttk.Label(frm, text="Street Name Field:").grid(row=1, column=0, sticky=tk.E, **padding)
        self._name_var = tk.StringVar(value=current.get("name_field", ""))
        name_cb = ttk.Combobox(frm, textvariable=self._name_var, values=fields, width=26, state="readonly")
        name_cb.grid(row=1, column=1, sticky=tk.W, **padding)
        if not self._name_var.get():
            for f in fields:
                if any(k in f.upper() for k in ("STREET", "STNAME", "ST_NAME", "ROAD", "NAME")):
                    self._name_var.set(f)
                    break

        # House number field
        ttk.Label(frm, text="House Number Field:").grid(row=2, column=0, sticky=tk.E, **padding)
        self._num_var = tk.StringVar(value=current.get("number_field", ""))
        num_cb = ttk.Combobox(frm, textvariable=self._num_var, values=fields, width=26, state="readonly")
        num_cb.grid(row=2, column=1, sticky=tk.W, **padding)
        if not self._num_var.get():
            for f in fields:
                if any(k in f.upper() for k in ("ADDNUM", "ADDR_NUM", "HOUSE", "NUMBER", "HOUSENUM")):
                    self._num_var.set(f)
                    break

        # Buffer distance
        ttk.Label(frm, text="Search Buffer\n(map units):").grid(row=3, column=0, sticky=tk.E, **padding)
        self._buf_var = tk.StringVar(value=str(current.get("buffer_dist", 50)))
        ttk.Entry(frm, textvariable=self._buf_var, width=10).grid(row=3, column=1, sticky=tk.W, **padding)

        ttk.Label(frm, text="Tip: use feet or meters matching your data's CRS.",
                  foreground="gray").grid(row=4, column=0, columnspan=2, pady=(0, 10))

        btns = ttk.Frame(frm)
        btns.grid(row=5, column=0, columnspan=2)
        ttk.Button(btns, text="OK", command=self._ok, width=10).pack(side=tk.LEFT, padx=5)
        ttk.Button(btns, text="Cancel", command=self.destroy, width=10).pack(side=tk.LEFT, padx=5)

        self.grab_set()
        self.wait_window()

    def _ok(self):
        if not self._name_var.get() or not self._num_var.get():
            messagebox.showwarning("Missing Fields", "Select both name and number fields.", parent=self)
            return
        try:
            buf = float(self._buf_var.get())
            if buf <= 0:
                raise ValueError
        except ValueError:
            messagebox.showwarning("Invalid Buffer", "Buffer must be a positive number.", parent=self)
            return
        self.result = {
            "name_field": self._name_var.get(),
            "number_field": self._num_var.get(),
            "buffer_dist": buf,
        }
        self.destroy()


class SpeedRulesDialog(tk.Toplevel):
    """Configure keyword-based speed limit rules and the road-type source field."""

    DEFAULT_RULES = [
        ("HIGHWAY", 55), ("HWY", 55), ("FREEWAY", 65),
        ("ARTERIAL", 45), ("COLLECTOR", 35),
        ("LOCAL", 25), ("RESIDENTIAL", 25), ("ALLEY", 15),
    ]

    def __init__(self, parent, road_fields, current=None):
        super().__init__(parent)
        self.title("Speed Limit Rules")
        self.geometry("460x420")
        self.result = None
        current = current or {}

        frm = ttk.Frame(self, padding=12)
        frm.pack(fill=tk.BOTH, expand=True)

        ttk.Label(frm, text="Speed Limit Configuration",
                  font=("TkDefaultFont", 10, "bold")).pack()

        # Road type field chooser
        tf = ttk.LabelFrame(frm, text="Road Classification Field (from centerlines)", padding=6)
        tf.pack(fill=tk.X, pady=(8, 4))
        self._type_field_var = tk.StringVar(value=current.get("road_type_field") or "(none)")
        ttk.Combobox(tf, textvariable=self._type_field_var,
                     values=["(none)"] + road_fields, width=30, state="readonly").pack()

        # Rules list
        rf = ttk.LabelFrame(frm, text="Keyword → Speed (mph)  — matched case-insensitively", padding=6)
        rf.pack(fill=tk.BOTH, expand=True, pady=4)

        canvas = tk.Canvas(rf, borderwidth=0, highlightthickness=0)
        scroll = ttk.Scrollbar(rf, orient=tk.VERTICAL, command=canvas.yview)
        canvas.configure(yscrollcommand=scroll.set)
        scroll.pack(side=tk.RIGHT, fill=tk.Y)
        canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        self._inner = ttk.Frame(canvas)
        canvas.create_window((0, 0), window=self._inner, anchor="nw")
        self._inner.bind("<Configure>", lambda e: canvas.configure(
            scrollregion=canvas.bbox("all")))

        self._rows = []
        init_rules = current.get("speed_rules") or {}
        if init_rules:
            for kw, sp in init_rules.items():
                self._add_row(kw, str(sp))
        else:
            for kw, sp in self.DEFAULT_RULES:
                self._add_row(kw, str(sp))

        ttk.Button(rf, text="+ Add Rule", command=self._add_row).pack(pady=3)

        btns = ttk.Frame(frm)
        btns.pack()
        ttk.Button(btns, text="OK", command=self._ok, width=10).pack(side=tk.LEFT, padx=5)
        ttk.Button(btns, text="Cancel", command=self.destroy, width=10).pack(side=tk.LEFT, padx=5)

        self.grab_set()
        self.wait_window()

    def _add_row(self, kw="", sp=""):
        row = ttk.Frame(self._inner)
        row.pack(fill=tk.X, pady=1)
        kw_v = tk.StringVar(value=kw)
        sp_v = tk.StringVar(value=sp)
        ttk.Entry(row, textvariable=kw_v, width=18).pack(side=tk.LEFT, padx=2)
        ttk.Entry(row, textvariable=sp_v, width=6).pack(side=tk.LEFT, padx=2)
        ttk.Button(row, text="✕", width=2,
                   command=lambda r=row: (r.destroy(), self._rows.remove((r, kw_v, sp_v)))
                   ).pack(side=tk.LEFT)
        self._rows.append((row, kw_v, sp_v))

    def _ok(self):
        rules = {}
        for row, kw_v, sp_v in self._rows:
            if not row.winfo_exists():
                continue
            kw = kw_v.get().strip()
            sp = sp_v.get().strip()
            if kw and sp:
                try:
                    rules[kw] = int(sp)
                except ValueError:
                    pass
        tf = self._type_field_var.get()
        self.result = {
            "speed_rules": rules,
            "road_type_field": None if tf == "(none)" else tf,
        }
        self.destroy()


# ---------------------------------------------------------------------------
# Edit panel
# ---------------------------------------------------------------------------

class EditPanel(ttk.LabelFrame):
    """Inline editor for a single selected road segment's attributes."""

    FIELDS = [
        ("Road Name:", "ROAD_NAME", "str"),
        ("From Left:", "FROM_L", "int"),
        ("To Left:", "TO_L", "int"),
        ("From Right:", "FROM_R", "int"),
        ("To Right:", "TO_R", "int"),
        ("Speed Limit:", "SPEED_LIM", "int"),
    ]

    def __init__(self, parent, on_save):
        super().__init__(parent, text="Edit Selected Segment", padding=10)
        self._on_save = on_save
        self._idx = None
        self._vars = {}
        self._build()

    def _build(self):
        for i, (label, key, _) in enumerate(self.FIELDS):
            ttk.Label(self, text=label, width=13, anchor=tk.E).grid(
                row=i, column=0, sticky=tk.E, pady=2, padx=(0, 4))
            var = tk.StringVar()
            ttk.Entry(self, textvariable=var, width=22).grid(
                row=i, column=1, sticky=tk.W, pady=2)
            self._vars[key] = var

        save_btn = ttk.Button(self, text="Save Changes", command=self._save)
        save_btn.grid(row=len(self.FIELDS), column=0, columnspan=2, pady=(10, 0))

    def load(self, idx, row_data):
        self._idx = idx
        for _, key, _ in self.FIELDS:
            val = row_data.get(key, "")
            self._vars[key].set("" if pd.isna(val) or val is None else str(val))

    def clear(self):
        self._idx = None
        for var in self._vars.values():
            var.set("")

    def _save(self):
        if self._idx is None:
            return
        data = {}
        for _, key, dtype in self.FIELDS:
            raw = self._vars[key].get().strip()
            if raw == "":
                data[key] = pd.NA
            elif dtype == "int":
                try:
                    data[key] = int(raw)
                except ValueError:
                    data[key] = pd.NA
            else:
                data[key] = raw
        self._on_save(self._idx, data)


# ---------------------------------------------------------------------------
# Chat panel
# ---------------------------------------------------------------------------

class ChatPanel(ttk.LabelFrame):
    """AI-powered analyst that can summarize the attribute table and spot data issues."""

    _QUICK = [
        ("Summarize",    "Summarize the attribute data: total segments, how many are named, address range coverage, and speed limit coverage."),
        ("Find Empty",   "List all segments with empty or missing attributes. Group results by which field(s) are blank and include the segment IDs."),
        ("Duplicates",   "Identify any duplicate or repeated road names. Group by name and list the segment IDs under each group."),
    ]

    def __init__(self, parent, analyst: AttributeAnalyst):
        super().__init__(parent, text="AI Analyst  (Claude Opus)", padding=6)
        self._analyst = analyst
        self._streaming = False
        self._build()
        self._system("AI Analyst ready — load data and run attribution, then ask questions here.")

    # ------------------------------------------------------------------
    # Build UI
    # ------------------------------------------------------------------

    def _build(self):
        # ── Chat display ──────────────────────────────────────────────
        txt_frm = ttk.Frame(self)
        txt_frm.pack(fill=tk.BOTH, expand=True)

        self._text = tk.Text(
            txt_frm, wrap=tk.WORD, state=tk.DISABLED,
            height=9, font=("TkDefaultFont", 9),
            relief=tk.FLAT, background="#f8f8f8", cursor="arrow",
        )
        sb = ttk.Scrollbar(txt_frm, command=self._text.yview)
        self._text.configure(yscrollcommand=sb.set)
        sb.pack(side=tk.RIGHT, fill=tk.Y)
        self._text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        self._text.tag_configure("user",      foreground="#1555a8", font=("TkDefaultFont", 9, "bold"))
        self._text.tag_configure("assistant", foreground="#111111", font=("TkDefaultFont", 9))
        self._text.tag_configure("label",     foreground="#444444", font=("TkDefaultFont", 9, "bold"))
        self._text.tag_configure("system",    foreground="#888888", font=("TkDefaultFont", 8, "italic"))
        self._text.tag_configure("error",     foreground="#bb2222", font=("TkDefaultFont", 9))

        # ── Quick-action buttons ──────────────────────────────────────
        btn_row = ttk.Frame(self)
        btn_row.pack(fill=tk.X, pady=(5, 2))
        for label, prompt in self._QUICK:
            ttk.Button(btn_row, text=label, width=11,
                       command=lambda p=prompt: self._send(p)).pack(side=tk.LEFT, padx=2)
        ttk.Button(btn_row, text="Clear Chat",
                   command=self._clear).pack(side=tk.RIGHT, padx=2)

        # ── Text input ────────────────────────────────────────────────
        inp_row = ttk.Frame(self)
        inp_row.pack(fill=tk.X, pady=(0, 2))

        self._input_var = tk.StringVar()
        self._entry = ttk.Entry(inp_row, textvariable=self._input_var)
        self._entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 4))
        self._entry.bind("<Return>", lambda _: self._send(self._input_var.get()))

        self._send_btn = ttk.Button(inp_row, text="Send", width=7,
                                    command=lambda: self._send(self._input_var.get()))
        self._send_btn.pack(side=tk.RIGHT)

    # ------------------------------------------------------------------
    # Public
    # ------------------------------------------------------------------

    def notify_data_changed(self, gdf):
        """Call whenever the attributed GeoDataFrame is updated."""
        self._analyst.set_data(gdf)
        self._clear(keep_welcome=False)
        if gdf is not None:
            n = len(gdf)
            self._system(f"Data updated — {n} segments loaded. Ready for analysis.")

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _append(self, text: str, tag: str = ""):
        self._text.configure(state=tk.NORMAL)
        self._text.insert(tk.END, text, tag)
        self._text.see(tk.END)
        self._text.configure(state=tk.DISABLED)

    def _system(self, msg: str):
        self._append(f"{msg}\n", "system")

    def _send(self, text: str):
        text = text.strip()
        if not text or self._streaming:
            return
        self._input_var.set("")
        self._streaming = True
        self._send_btn.configure(state=tk.DISABLED)

        self._append("\nYou: ", "user")
        self._append(f"{text}\n", "user")
        self._append("Claude: ", "label")

        def on_token(t):
            self.after(0, lambda: self._append(t, "assistant"))

        def on_done():
            def _finish():
                self._append("\n")
                self._streaming = False
                self._send_btn.configure(state=tk.NORMAL)
            self.after(0, _finish)

        def on_error(msg):
            def _show():
                self._append(f"\n[Error: {msg}]\n", "error")
                self._streaming = False
                self._send_btn.configure(state=tk.NORMAL)
            self.after(0, _show)

        self._analyst.ask(text, on_token=on_token, on_done=on_done, on_error=on_error)

    def _clear(self, keep_welcome: bool = True):
        self._text.configure(state=tk.NORMAL)
        self._text.delete("1.0", tk.END)
        self._text.configure(state=tk.DISABLED)
        self._analyst.clear_history()
        if keep_welcome:
            self._system("Chat cleared. Ask me about your road data.")


# ---------------------------------------------------------------------------
# Main application
# ---------------------------------------------------------------------------

class App(tk.Tk):

    def __init__(self):
        super().__init__()
        self.title("Road Centerline Attribution Tool")
        self.geometry("1280x780")
        self.minsize(960, 640)

        self._centerlines: gpd.GeoDataFrame | None = None
        self._addresses: gpd.GeoDataFrame | None = None
        self._attributed: gpd.GeoDataFrame | None = None
        self._cl_path: str | None = None
        self._field_cfg: dict | None = None
        self._speed_cfg: dict | None = None
        self._selected_idx: int | None = None
        self._analyst = AttributeAnalyst()

        self._build_menu()
        self._build_toolbar()
        self._build_body()
        self._build_statusbar()
        self._set_status("Ready — load a centerlines shapefile to begin.")

    # -----------------------------------------------------------------------
    # UI construction
    # -----------------------------------------------------------------------

    def _build_menu(self):
        bar = tk.Menu(self)

        fm = tk.Menu(bar, tearoff=0)
        fm.add_command(label="Load Centerlines…", accelerator="Ctrl+O", command=self._load_centerlines)
        fm.add_command(label="Load Address Points…", command=self._load_addresses)
        fm.add_separator()
        fm.add_command(label="Save Output Shapefile…", accelerator="Ctrl+S", command=self._save_output)
        fm.add_separator()
        fm.add_command(label="Exit", command=self.quit)
        bar.add_cascade(label="File", menu=fm)

        tm = tk.Menu(bar, tearoff=0)
        tm.add_command(label="Configure Address Fields…", command=self._configure_fields)
        tm.add_command(label="Configure Speed Limit Rules…", command=self._configure_speed)
        tm.add_separator()
        tm.add_command(label="Run Attribution", accelerator="F5", command=self._run_attribution)
        tm.add_separator()
        tm.add_command(label="Zoom to Roads", command=self._zoom_to_roads)
        tm.add_command(label="Clear Selection", command=self._clear_selection)
        bar.add_cascade(label="Tools", menu=tm)

        hm = tk.Menu(bar, tearoff=0)
        hm.add_command(label="Workflow Guide", command=self._show_help)
        hm.add_command(label="About", command=self._show_about)
        bar.add_cascade(label="Help", menu=hm)

        self.config(menu=bar)
        self.bind("<Control-o>", lambda _: self._load_centerlines())
        self.bind("<Control-s>", lambda _: self._save_output())
        self.bind("<F5>", lambda _: self._run_attribution())

    def _build_toolbar(self):
        tb = ttk.Frame(self, relief=tk.GROOVE, padding=2)
        tb.pack(side=tk.TOP, fill=tk.X)

        def btn(text, cmd, tip=""):
            b = ttk.Button(tb, text=text, command=cmd)
            b.pack(side=tk.LEFT, padx=2, pady=2)
            return b

        btn("Load Roads", self._load_centerlines)
        btn("Load Addr Pts", self._load_addresses)
        ttk.Separator(tb, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y, padx=4, pady=2)
        btn("Config Fields", self._configure_fields)
        btn("Config Speed", self._configure_speed)
        ttk.Separator(tb, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y, padx=4, pady=2)
        self._run_btn = btn("▶  Run Attribution", self._run_attribution)
        ttk.Separator(tb, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y, padx=4, pady=2)
        btn("Save Output", self._save_output)

        # Right-side layer badges
        self._roads_lbl = ttk.Label(tb, text="Roads: —", foreground="gray")
        self._roads_lbl.pack(side=tk.RIGHT, padx=8)
        self._addr_lbl = ttk.Label(tb, text="Addr Pts: —", foreground="gray")
        self._addr_lbl.pack(side=tk.RIGHT, padx=8)

    def _build_body(self):
        pw = ttk.PanedWindow(self, orient=tk.HORIZONTAL)
        pw.pack(fill=tk.BOTH, expand=True, padx=4, pady=(2, 0))

        # --- Map pane ---
        map_frm = ttk.LabelFrame(pw, text="Map View", padding=2)
        pw.add(map_frm, weight=3)

        self._fig = Figure(figsize=(7, 6), dpi=96)
        self._ax = self._fig.add_subplot(111)
        self._ax.set_aspect("equal")
        self._ax.tick_params(labelsize=6)
        self._fig.tight_layout(pad=1.5)

        self._canvas = FigureCanvasTkAgg(self._fig, master=map_frm)
        self._canvas.draw()
        self._canvas.get_tk_widget().pack(fill=tk.BOTH, expand=True)
        NavigationToolbar2Tk(self._canvas, map_frm).update()

        # --- Right pane: table + editor (top) | AI chat (bottom) ---
        right = ttk.Frame(pw)
        pw.add(right, weight=2)

        right_pw = ttk.PanedWindow(right, orient=tk.VERTICAL)
        right_pw.pack(fill=tk.BOTH, expand=True)

        # ── Upper: attribute table + edit panel ──────────────────────
        upper = ttk.Frame(right_pw)
        right_pw.add(upper, weight=3)

        tbl_frm = ttk.LabelFrame(upper, text="Attributed Segments", padding=2)
        tbl_frm.pack(fill=tk.BOTH, expand=True)

        cols = ("ID", "Road Name", "From L", "To L", "From R", "To R", "Speed")
        widths = (40, 145, 55, 55, 55, 55, 50)
        self._tree = ttk.Treeview(tbl_frm, columns=cols, show="headings", height=10,
                                  selectmode="browse")
        for col, w in zip(cols, widths):
            self._tree.heading(col, text=col,
                               command=lambda c=col: self._sort_by(c))
            self._tree.column(col, width=w, minwidth=30, stretch=(col == "Road Name"))

        vsb = ttk.Scrollbar(tbl_frm, orient=tk.VERTICAL, command=self._tree.yview)
        self._tree.configure(yscrollcommand=vsb.set)
        self._tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        vsb.pack(side=tk.RIGHT, fill=tk.Y)

        self._tree.tag_configure("attributed", foreground="#155a15")
        self._tree.tag_configure("unattributed", foreground="#888888")
        self._tree.bind("<<TreeviewSelect>>", self._on_table_select)

        self._edit = EditPanel(upper, on_save=self._on_save_segment)
        self._edit.pack(fill=tk.X, padx=2, pady=4)

        # ── Lower: AI chat panel ──────────────────────────────────────
        lower = ttk.Frame(right_pw)
        right_pw.add(lower, weight=2)

        self._chat = ChatPanel(lower, self._analyst)
        self._chat.pack(fill=tk.BOTH, expand=True)

    def _build_statusbar(self):
        self._status_var = tk.StringVar()
        ttk.Label(self, textvariable=self._status_var, relief=tk.SUNKEN,
                  anchor=tk.W, padding=(6, 2)).pack(side=tk.BOTTOM, fill=tk.X)

    # -----------------------------------------------------------------------
    # Status
    # -----------------------------------------------------------------------

    def _set_status(self, msg: str):
        self._status_var.set(msg)
        self.update_idletasks()

    # -----------------------------------------------------------------------
    # File operations
    # -----------------------------------------------------------------------

    def _load_centerlines(self):
        path = filedialog.askopenfilename(
            title="Load Road Centerlines Shapefile",
            filetypes=[("Shapefile", "*.shp"), ("All Files", "*.*")])
        if not path:
            return
        try:
            gdf = gpd.read_file(path)
            if gdf.empty:
                messagebox.showwarning("Empty File", "Shapefile contains no features.")
                return
            self._centerlines = gdf
            self._cl_path = path
            # Bootstrap attributed copy with output columns
            self._attributed = gdf.copy()
            for col in ("ROAD_NAME", "FROM_L", "TO_L", "FROM_R", "TO_R", "SPEED_LIM"):
                if col not in self._attributed.columns:
                    self._attributed[col] = pd.NA

            n = len(gdf)
            crs = str(gdf.crs) if gdf.crs else "unknown CRS"
            self._roads_lbl.config(text=f"Roads: {n}", foreground="#1a6b1a")
            self._set_status(f"Loaded {n} road segments — {os.path.basename(path)}  [{crs}]")
            self._refresh_map()
            self._refresh_table()
            self._chat.notify_data_changed(self._attributed)
        except Exception as exc:
            messagebox.showerror("Load Error", f"Could not load centerlines:\n{exc}")

    def _load_addresses(self):
        path = filedialog.askopenfilename(
            title="Load Address Points Shapefile",
            filetypes=[("Shapefile", "*.shp"), ("All Files", "*.*")])
        if not path:
            return
        try:
            gdf = gpd.read_file(path)
            if gdf.empty:
                messagebox.showwarning("Empty File", "Shapefile contains no features.")
                return
            self._addresses = gdf
            n = len(gdf)
            self._addr_lbl.config(text=f"Addr Pts: {n}", foreground="#1a6b1a")
            self._set_status(f"Loaded {n} address points — {os.path.basename(path)}")
            self._refresh_map()
        except Exception as exc:
            messagebox.showerror("Load Error", f"Could not load address points:\n{exc}")

    def _save_output(self):
        if self._attributed is None:
            messagebox.showinfo("Nothing to Save", "Run attribution first.")
            return
        default = ""
        if self._cl_path:
            base = os.path.splitext(os.path.basename(self._cl_path))[0]
            default = f"{base}_attributed.shp"
        path = filedialog.asksaveasfilename(
            title="Save Attributed Shapefile",
            defaultextension=".shp",
            initialfile=default,
            filetypes=[("Shapefile", "*.shp"), ("GeoJSON", "*.geojson"), ("All Files", "*.*")])
        if not path:
            return
        try:
            out = self._attributed.copy()
            if path.lower().endswith(".shp"):
                # Shapefile column names limited to 10 characters
                rename = {c: c[:10] for c in out.columns if c != "geometry" and len(c) > 10}
                if rename:
                    out = out.rename(columns=rename)
            out.to_file(path)
            self._set_status(f"Saved → {path}")
            messagebox.showinfo("Saved", f"Output written to:\n{path}")
        except Exception as exc:
            messagebox.showerror("Save Error", f"Could not save file:\n{exc}")

    # -----------------------------------------------------------------------
    # Configuration
    # -----------------------------------------------------------------------

    def _configure_fields(self):
        if self._addresses is None:
            messagebox.showinfo("No Address Data", "Load an address points shapefile first.")
            return
        fields = [c for c in self._addresses.columns if c != "geometry"]
        dlg = FieldMappingDialog(self, fields, current=self._field_cfg)
        if dlg.result:
            self._field_cfg = dlg.result
            self._set_status(
                f"Fields set — name: {dlg.result['name_field']}, "
                f"number: {dlg.result['number_field']}, "
                f"buffer: {dlg.result['buffer_dist']} map units")

    def _configure_speed(self):
        road_fields = (
            [c for c in self._centerlines.columns if c != "geometry"]
            if self._centerlines is not None else []
        )
        dlg = SpeedRulesDialog(self, road_fields, current=self._speed_cfg)
        if dlg.result:
            self._speed_cfg = dlg.result
            n = len(dlg.result.get("speed_rules", {}))
            field = dlg.result.get("road_type_field") or "none"
            self._set_status(f"Speed rules set — {n} rules, road-type field: {field}")

    # -----------------------------------------------------------------------
    # Attribution
    # -----------------------------------------------------------------------

    def _run_attribution(self):
        if self._centerlines is None:
            messagebox.showinfo("No Roads", "Load a centerlines shapefile first.")
            return
        if self._addresses is None:
            messagebox.showinfo("No Address Data", "Load an address points shapefile first.")
            return
        if self._field_cfg is None:
            self._configure_fields()
            if self._field_cfg is None:
                return

        self._run_btn.config(state=tk.DISABLED)
        self._set_status("Running attribution…")

        def worker():
            try:
                speed_rules = None
                road_type_field = None
                if self._speed_cfg:
                    speed_rules = self._speed_cfg.get("speed_rules") or None
                    road_type_field = self._speed_cfg.get("road_type_field")

                total = len(self._centerlines)

                def progress(cur, tot):
                    pct = int(cur / tot * 100) if tot else 100
                    self.after(0, lambda: self._set_status(
                        f"Attributing… {cur}/{tot}  ({pct}%)"))

                result = attribute_centerlines(
                    self._centerlines,
                    self._addresses,
                    name_field=self._field_cfg["name_field"],
                    number_field=self._field_cfg["number_field"],
                    buffer_dist=self._field_cfg["buffer_dist"],
                    speed_rules=speed_rules,
                    road_type_field=road_type_field,
                    progress_callback=progress,
                )
                self.after(0, lambda: self._attribution_done(result))
            except Exception as exc:
                self.after(0, lambda: self._attribution_error(str(exc)))

        threading.Thread(target=worker, daemon=True).start()

    def _attribution_done(self, result):
        self._attributed = result
        named = int((result["ROAD_NAME"].notna() & (result["ROAD_NAME"] != "")).sum())
        with_addr = int(
            (result["FROM_L"].notna() | result["FROM_R"].notna()).sum())
        with_speed = int(result["SPEED_LIM"].notna().sum())
        self._set_status(
            f"Done — {named}/{len(result)} segments named, "
            f"{with_addr} with address ranges, "
            f"{with_speed} with speed limits.")
        self._run_btn.config(state=tk.NORMAL)
        self._refresh_map()
        self._refresh_table()
        self._chat.notify_data_changed(result)

    def _attribution_error(self, msg):
        self._run_btn.config(state=tk.NORMAL)
        self._set_status("Attribution failed — see error dialog.")
        messagebox.showerror("Attribution Error", f"Attribution failed:\n{msg}")

    # -----------------------------------------------------------------------
    # Map
    # -----------------------------------------------------------------------

    def _refresh_map(self):
        ax = self._ax
        ax.clear()
        legend = []

        gdf = self._attributed if self._attributed is not None else self._centerlines

        if gdf is not None:
            has_attr = "ROAD_NAME" in gdf.columns
            if has_attr:
                mask = gdf["ROAD_NAME"].notna() & (gdf["ROAD_NAME"].astype(str).str.strip() != "")
                named = gdf[mask]
                unnamed = gdf[~mask]
                if not unnamed.empty:
                    unnamed.plot(ax=ax, color="#aaaaaa", linewidth=1.0, zorder=2)
                    legend.append(Line2D([0], [0], color="#aaaaaa", lw=2, label="Unattributed"))
                if not named.empty:
                    named.plot(ax=ax, color="#1a6fb5", linewidth=1.8, zorder=3)
                    legend.append(Line2D([0], [0], color="#1a6fb5", lw=2, label="Attributed"))
            else:
                gdf.plot(ax=ax, color="#1a6fb5", linewidth=1.5, zorder=2)
                legend.append(Line2D([0], [0], color="#1a6fb5", lw=2, label="Roads"))

        if self._addresses is not None:
            self._addresses.plot(ax=ax, color="#e05c2a", markersize=2.5, alpha=0.55, zorder=1)
            legend.append(Line2D([0], [0], marker="o", color="w",
                                 markerfacecolor="#e05c2a", markersize=5, label="Address Points"))

        # Highlight selected
        if self._selected_idx is not None and self._attributed is not None:
            try:
                sel = self._attributed.loc[[self._selected_idx]]
                sel.plot(ax=ax, color="#f5c518", linewidth=4, zorder=10)
            except KeyError:
                pass

        if legend:
            ax.legend(handles=legend, loc="upper right", fontsize=7, framealpha=0.8)

        ax.set_aspect("equal")
        ax.tick_params(labelsize=6)
        self._fig.tight_layout(pad=1.5)
        self._canvas.draw()

    def _zoom_to_roads(self):
        gdf = self._attributed if self._attributed is not None else self._centerlines
        if gdf is None:
            return
        b = gdf.total_bounds  # (minx, miny, maxx, maxy)
        pad_x = (b[2] - b[0]) * 0.04
        pad_y = (b[3] - b[1]) * 0.04
        self._ax.set_xlim(b[0] - pad_x, b[2] + pad_x)
        self._ax.set_ylim(b[1] - pad_y, b[3] + pad_y)
        self._canvas.draw()

    # -----------------------------------------------------------------------
    # Table
    # -----------------------------------------------------------------------

    def _refresh_table(self):
        self._tree.delete(*self._tree.get_children())
        if self._attributed is None:
            return
        for idx, row in self._attributed.iterrows():
            def _v(k):
                v = row.get(k, "")
                return "" if pd.isna(v) or v is None else str(v)
            tag = "attributed" if _v("ROAD_NAME").strip() else "unattributed"
            self._tree.insert("", tk.END, iid=str(idx),
                               values=(idx, _v("ROAD_NAME"), _v("FROM_L"), _v("TO_L"),
                                       _v("FROM_R"), _v("TO_R"), _v("SPEED_LIM")),
                               tags=(tag,))

    def _sort_by(self, col_label):
        col_map = {
            "ID": None, "Road Name": "ROAD_NAME",
            "From L": "FROM_L", "To L": "TO_L",
            "From R": "FROM_R", "To R": "TO_R", "Speed": "SPEED_LIM",
        }
        col = col_map.get(col_label)
        if col is None or self._attributed is None:
            return
        # Toggle sort direction
        attr = f"_sort_asc_{col}"
        asc = getattr(self, attr, True)
        setattr(self, attr, not asc)
        self._attributed = self._attributed.sort_values(
            col, ascending=asc, na_position="last")
        self._refresh_table()

    def _on_table_select(self, _event=None):
        sel = self._tree.selection()
        if not sel:
            return
        idx = int(sel[0])
        self._select_segment(idx)

    def _select_segment(self, idx):
        self._selected_idx = idx
        row = self._attributed.loc[idx]
        self._edit.load(idx, row.to_dict())
        self._tree.selection_set(str(idx))
        self._tree.see(str(idx))
        self._refresh_map()
        name = row.get("ROAD_NAME", "") or "(unnamed)"
        self._set_status(f"Selected segment {idx}: {name}")

    def _clear_selection(self):
        self._selected_idx = None
        self._edit.clear()
        self._tree.selection_remove(*self._tree.selection())
        self._refresh_map()
        self._set_status("Selection cleared.")

    # -----------------------------------------------------------------------
    # Segment editing
    # -----------------------------------------------------------------------

    def _on_save_segment(self, idx, data):
        if self._attributed is None:
            return
        for col, val in data.items():
            self._attributed.at[idx, col] = val

        # Refresh just the one table row
        def _v(k):
            v = data.get(k, "")
            return "" if pd.isna(v) or v is None else str(v)

        tag = "attributed" if _v("ROAD_NAME").strip() else "unattributed"
        self._tree.item(str(idx),
                        values=(idx, _v("ROAD_NAME"), _v("FROM_L"), _v("TO_L"),
                                _v("FROM_R"), _v("TO_R"), _v("SPEED_LIM")),
                        tags=(tag,))
        self._refresh_map()
        self._set_status(f"Saved changes to segment {idx}.")

    # -----------------------------------------------------------------------
    # Help / About
    # -----------------------------------------------------------------------

    def _show_help(self):
        messagebox.showinfo("Workflow Guide",
            "1.  File → Load Centerlines  (road line shapefile)\n"
            "2.  File → Load Address Points  (point shapefile)\n"
            "3.  Tools → Configure Address Fields\n"
            "       Map your 'Street Name' and 'House Number' columns\n"
            "       Set a buffer distance matching your data's units\n"
            "       (feet for State Plane, metres for UTM)\n"
            "4.  Tools → Configure Speed Limit Rules  (optional)\n"
            "       Choose the road-classification column on your\n"
            "       centerlines, then map keywords → speeds\n"
            "5.  Tools → Run Attribution  (or press F5)\n"
            "6.  Click any row in the table to select and edit it\n"
            "7.  File → Save Output Shapefile when done\n\n"
            "Output columns added:\n"
            "  ROAD_NAME, FROM_L, TO_L, FROM_R, TO_R, SPEED_LIM")

    def _show_about(self):
        messagebox.showinfo("About",
            "Road Centerline Attribution Tool\n"
            "Version 1.0\n\n"
            "Attributes road centerline shapefiles from address\n"
            "point data. Derives road name, L/R address ranges,\n"
            "and speed limits automatically.\n\n"
            "Stack: Python · GeoPandas · Shapely · Matplotlib · Tkinter")


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    app = App()
    app.mainloop()
