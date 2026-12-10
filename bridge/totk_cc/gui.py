"""Interface graphique du streamer (tkinter, livré avec Python : aucune installation en plus sous Windows).

Sous Linux, il faut parfois le paquet système python3-tk. Sans lui (ou sans écran), le lanceur retombe sur la page web.
Toute la logique d'affichage est dans gui_model.py ; ce fichier ne fait que poser des widgets et envoyer des commandes.
"""
import queue
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from . import __version__
from . import gui_model as M


class GuiUnavailable(Exception):
    pass


def sync_tree(tree, rows):
    """Met à jour un tableau sans perdre la sélection : rows = [(iid, valeurs, étiquette)]."""
    wanted = [r[0] for r in rows]
    existing = set(tree.get_children())
    for iid in existing - set(wanted):
        tree.delete(iid)
    for iid, values, tag in rows:
        tags = (tag,) if tag else ()
        if iid in existing:
            tree.item(iid, values=values, tags=tags)
        else:
            tree.insert("", "end", iid=iid, values=values, tags=tags)
    if list(tree.get_children()) != wanted:
        tree.set_children("", *wanted)


def make_tree(parent, columns, height=8):
    """columns = [(id, titre, largeur, ancrage)]. Retourne (cadre, tableau)."""
    frame = ttk.Frame(parent)
    tree = ttk.Treeview(frame, columns=[c[0] for c in columns], show="headings", height=height, selectmode="browse")
    for cid, title, width, anchor in columns:
        tree.heading(cid, text=title)
        tree.column(cid, width=width, anchor=anchor, stretch=(anchor == "w"))
    bar = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
    tree.configure(yscrollcommand=bar.set)
    tree.pack(side="left", fill="both", expand=True)
    bar.pack(side="right", fill="y")
    tree.tag_configure("bad", foreground="#b3362f")
    tree.tag_configure("warn", foreground="#b07a00")
    tree.tag_configure("unstable", foreground="#b07a00")
    tree.tag_configure("planned", foreground="#8a8a8a")
    return frame, tree


class MainWindow:
    def __init__(self, root, runner):
        self.root, self.runner = root, runner
        self.snap = None
        self.inbox = queue.Queue()
        self.hist_index, self.effect_index = {}, {}
        self._settings_loaded = False
        self._banner_shown = False
        self._seen_chat = self._seen_log = 0.0
        self.pills = {}
        root.title(f"TOTK Crowd Control {__version__}")
        root.geometry("1120x740")
        root.minsize(940, 620)
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        self._build()
        root.after(300, self.tick)

    # ---------------------------------------------------------------------------------------
    # Construction
    # ---------------------------------------------------------------------------------------
    def _build(self):
        top = ttk.Frame(self.root, padding=(10, 8))
        top.pack(fill="x")
        self.master_button = tk.Button(top, text="Crowd Control : …", font=("TkDefaultFont", 11, "bold"), fg="white",
                                       bg="#777777", activeforeground="white", padx=16, pady=6, command=self.toggle_master)
        self.master_button.pack(side="left")
        self.pill_frame = ttk.Frame(top)
        self.pill_frame.pack(side="left", padx=14)
        self.banner = tk.Label(self.root, text="", anchor="w", bg="#f3e3bf", fg="#4a3300", padx=10, pady=4)
        self.status = ttk.Label(self.root, text="", anchor="w", padding=(10, 2))
        self.status.pack(side="bottom", fill="x")
        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack(fill="both", expand=True, padx=8, pady=6)
        self._build_dashboard()
        self._build_history()
        self._build_rewards()
        self._build_viewers()
        self._build_settings()
        self._build_tools()

    def _build_dashboard(self):
        tab = ttk.Frame(self.notebook, padding=8)
        self.notebook.add(tab, text="Tableau de bord")
        left = ttk.Frame(tab)
        left.pack(side="left", fill="both", expand=True)
        ttk.Label(left, text="Effets en cours", font=("TkDefaultFont", 10, "bold")).pack(anchor="w")
        f, self.active_tree = make_tree(left, [("name", "Effet", 260, "w"), ("who", "Spectateur", 140, "w"), ("left", "Reste", 70, "center")], 7)
        f.pack(fill="both", expand=True, pady=(2, 10))
        ttk.Label(left, text="File d'attente", font=("TkDefaultFont", 10, "bold")).pack(anchor="w")
        f, self.queue_tree = make_tree(left, [("n", "N°", 40, "center"), ("name", "Effet", 260, "w"), ("who", "Spectateur", 140, "w")], 6)
        f.pack(fill="both", expand=True, pady=(2, 0))
        right = ttk.Frame(tab)
        right.pack(side="left", fill="both", expand=True, padx=(12, 0))
        ttk.Label(right, text="Chat Twitch", font=("TkDefaultFont", 10, "bold")).pack(anchor="w")
        self.chat_text = self._text(right, 9)
        ttk.Label(right, text="Journal", font=("TkDefaultFont", 10, "bold")).pack(anchor="w", pady=(10, 0))
        self.log_text = self._text(right, 12)

    @staticmethod
    def _text(parent, height):
        frame = ttk.Frame(parent)
        frame.pack(fill="both", expand=True, pady=(2, 0))
        text = tk.Text(frame, height=height, wrap="word", state="disabled", relief="flat", borderwidth=1)
        bar = ttk.Scrollbar(frame, orient="vertical", command=text.yview)
        text.configure(yscrollcommand=bar.set)
        text.pack(side="left", fill="both", expand=True)
        bar.pack(side="right", fill="y")
        text.tag_configure("warn", foreground="#b07a00")
        text.tag_configure("error", foreground="#b3362f")
        return text

    def _build_history(self):
        tab = ttk.Frame(self.notebook, padding=8)
        self.notebook.add(tab, text="Historique")
        bar = ttk.Frame(tab)
        bar.pack(fill="x", pady=(0, 6))
        self.hist_filter = tk.StringVar()
        ttk.Entry(bar, textvariable=self.hist_filter, width=28).pack(side="left")
        ttk.Label(bar, text="  filtre").pack(side="left")
        self.refund_button = ttk.Button(bar, text="Rembourser", command=self.refund_selected, state="disabled")
        self.refund_button.pack(side="right")
        ttk.Button(bar, text="Exporter en CSV", command=self.export_history).pack(side="right", padx=6)
        self.block_hist_button = ttk.Button(bar, text="Bloquer ce spectateur", command=self.block_from_history, state="disabled")
        self.block_hist_button.pack(side="right")
        cols = [("time", "Heure", 70, "center"), ("who", "Spectateur", 140, "w"), ("name", "Action", 230, "w"),
                ("cost", "Points", 60, "center"), ("status", "État", 300, "w"), ("refund", "Remboursement", 130, "center")]
        f, self.hist_tree = make_tree(tab, cols, 18)
        f.pack(fill="both", expand=True)
        self.hist_tree.bind("<<TreeviewSelect>>", lambda e: self.update_history_buttons())
        self.hist_detail = ttk.Label(tab, text="", wraplength=1000, padding=(0, 6))
        self.hist_detail.pack(fill="x")
        ttk.Label(tab, text="Rembourser rend les points au spectateur et arrête l'effet s'il est encore actif. Twitch ne le permet que "
                            "pendant la « fenêtre de remboursement » (réglable) : ensuite la demande est validée.",
                  wraplength=1000, foreground="#666666").pack(fill="x")

    def _build_rewards(self):
        tab = ttk.Frame(self.notebook, padding=8)
        self.notebook.add(tab, text="Récompenses")
        bar = ttk.Frame(tab)
        bar.pack(fill="x", pady=(0, 6))
        self.reward_filter = tk.StringVar()
        ttk.Entry(bar, textvariable=self.reward_filter, width=28).pack(side="left")
        ttk.Label(bar, text="  filtre").pack(side="left")
        ttk.Button(bar, text="Tester", command=self.test_selected).pack(side="right")
        ttk.Button(bar, text="Valider / dévalider", command=lambda: self.toggle_selected("verify")).pack(side="right", padx=6)
        ttk.Button(bar, text="Activer / désactiver", command=lambda: self.toggle_selected("toggle")).pack(side="right")
        cols = [("on", "Activé", 60, "center"), ("ver", "Validé", 60, "center"), ("name", "Récompense", 250, "w"), ("cost", "Coût", 60, "center"),
                ("dur", "Durée", 80, "center"), ("risk", "Risque", 70, "center"), ("stab", "Stabilité", 100, "center"),
                ("tw", "Twitch", 60, "center"), ("cat", "Catégorie", 140, "w")]
        f, self.rewards_tree = make_tree(tab, cols, 20)
        f.pack(fill="both", expand=True)
        self.rewards_tree.bind("<Double-1>", self.on_reward_double_click)
        self.rewards_tree.bind("<<TreeviewSelect>>", lambda e: self.update_reward_info())
        self.reward_info = ttk.Label(tab, text="", wraplength=1000, padding=(0, 6))
        self.reward_info.pack(fill="x")
        ttk.Label(tab, text="Double-clic sur « Activé » ou « Validé » pour changer. Seuls les effets activés ET validés deviennent des "
                            "récompenses Twitch. Tester ne passe pas par Twitch.", wraplength=1000, foreground="#666666").pack(fill="x")

    def _build_viewers(self):
        tab = ttk.Frame(self.notebook, padding=8)
        self.notebook.add(tab, text="Spectateurs")
        left = ttk.LabelFrame(tab, text="Spectateurs bloqués", padding=8)
        left.pack(side="left", fill="both", expand=True)
        ttk.Label(left, text="Un spectateur bloqué ne peut plus rien déclencher : chaque récompense qu'il achète est remboursée "
                             "automatiquement, sans aucun effet dans le jeu.", wraplength=460).pack(anchor="w")
        row = ttk.Frame(left)
        row.pack(fill="x", pady=8)
        self.block_login = tk.StringVar()
        ttk.Entry(row, textvariable=self.block_login, width=26).pack(side="left")
        ttk.Button(row, text="Bloquer", command=self.block_typed).pack(side="left", padx=6)
        self.cancel_active = tk.BooleanVar(value=True)
        ttk.Checkbutton(left, text="Annuler et rembourser aussi ses actions en cours", variable=self.cancel_active).pack(anchor="w")
        cols = [("login", "Pseudo Twitch", 170, "w"), ("note", "Note", 160, "w"), ("since", "Depuis", 90, "center")]
        f, self.blocked_tree = make_tree(left, cols, 12)
        f.pack(fill="both", expand=True, pady=8)
        ttk.Button(left, text="Débloquer la sélection", command=self.unblock_selected).pack(anchor="e")
        right = ttk.LabelFrame(tab, text="Activité (cette installation)", padding=8)
        right.pack(side="left", fill="both", expand=True, padx=(12, 0))
        cols = [("user", "Spectateur", 170, "w"), ("actions", "Actions", 70, "center"), ("points", "Points", 80, "center")]
        f, self.stats_tree = make_tree(right, cols, 16)
        f.pack(fill="both", expand=True)

    def _build_settings(self):
        tab = ttk.Frame(self.notebook, padding=12)
        self.notebook.add(tab, text="Réglages")
        self.settings_vars = {}
        grid = ttk.Frame(tab)
        grid.pack(anchor="w")
        text_fields = [("switch.host", "Adresse IP de la Switch"), ("switch.port", "Port"), ("switch.token", "Jeton (identique à celui du sysmodule)")]
        for i, (key, label) in enumerate(text_fields):
            ttk.Label(grid, text=label).grid(row=i, column=0, sticky="w", pady=3, padx=(0, 12))
            var = tk.StringVar()
            self.settings_vars[key] = var
            ttk.Entry(grid, textvariable=var, width=26, show="•" if key.endswith("token") else "").grid(row=i, column=1, sticky="w")
        ttk.Label(grid, text="Mode").grid(row=3, column=0, sticky="w", pady=3)
        var = tk.StringVar()
        self.settings_vars["switch.mode"] = var
        ttk.Combobox(grid, textvariable=var, values=["", "native", "botbase"], state="readonly", width=12).grid(row=3, column=1, sticky="w")
        ttk.Label(grid, text="(vide = automatique : sysmodule sur 6500, sys-botbase sur 6000)", foreground="#666666").grid(row=3, column=2, sticky="w", padx=8)
        emu = ttk.LabelFrame(tab, text="Émulateur (Yuzu)", padding=8)
        emu.pack(anchor="w", fill="x", pady=(10, 0))
        for i, (key, label, width) in enumerate([("emulator.gdb_host", "Adresse du stub GDB", 18), ("emulator.gdb_port", "Port du stub GDB", 8)]):
            ttk.Label(emu, text=label).grid(row=i, column=0, sticky="w", pady=2, padx=(0, 12))
            var = tk.StringVar()
            self.settings_vars[key] = var
            ttk.Entry(emu, textvariable=var, width=width).grid(row=i, column=1, sticky="w")
        for i, (key, label, values) in enumerate([("emulator.pad_layout", "Disposition des boutons", ["position", "label"]),
                                                   ("emulator.pad_backend", "Manette virtuelle", ["auto", "uinput", "vigem", "none"])], start=2):
            ttk.Label(emu, text=label).grid(row=i, column=0, sticky="w", pady=2, padx=(0, 12))
            var = tk.StringVar()
            self.settings_vars[key] = var
            ttk.Combobox(emu, textvariable=var, values=values, state="readonly", width=12).grid(row=i, column=1, sticky="w")
        self.passthrough_var, self.invalidate_var = tk.BooleanVar(), tk.BooleanVar()
        ttk.Checkbutton(emu, text="Relayer ma vraie manette dans la manette virtuelle", variable=self.passthrough_var).grid(row=4, column=0, columnspan=2, sticky="w")
        ttk.Checkbutton(emu, text="Vider le cache du recompilateur après chaque patch de code", variable=self.invalidate_var).grid(row=5, column=0, columnspan=2, sticky="w")
        ttk.Label(emu, text="Manette et relais : effectifs au prochain lancement.", foreground="#666666").grid(row=6, column=0, columnspan=2, sticky="w")
        numeric = [("safety.global_cooldown", "Délai global entre deux effets (s)"), ("safety.user_cooldown", "Délai entre deux effets d'un même spectateur (s, 0 = aucun)"),
                   ("safety.max_queue", "Taille maximale de la file"), ("safety.max_queue_per_user", "Demandes en attente par spectateur"),
                   ("safety.max_active", "Effets limités dans le temps simultanés"), ("safety.refund_window_seconds", "Fenêtre de remboursement (s, 0 = valider tout de suite)")]
        for i, (key, label) in enumerate(numeric, start=4):
            ttk.Label(grid, text=label).grid(row=i, column=0, sticky="w", pady=3, padx=(0, 12))
            var = tk.StringVar()
            self.settings_vars[key] = var
            ttk.Entry(grid, textvariable=var, width=10).grid(row=i, column=1, sticky="w")
        self.unstable_var, self.verified_var = tk.BooleanVar(), tk.BooleanVar()
        ttk.Checkbutton(tab, text="Désactiver les commandes instables (recommandé)", variable=self.unstable_var).pack(anchor="w", pady=(14, 0))
        ttk.Checkbutton(tab, text="N'accepter que les effets validés par le streamer (recommandé)", variable=self.verified_var).pack(anchor="w")
        ttk.Button(tab, text="Appliquer et enregistrer", command=self.apply_settings).pack(anchor="w", pady=14)
        ttk.Label(tab, text="Changer l'adresse, le port, le jeton ou le mode reconnecte la console. Les réglages sont enregistrés dans config.json.",
                  foreground="#666666", wraplength=900).pack(anchor="w")

    def _build_tools(self):
        tab = ttk.Frame(self.notebook, padding=12)
        self.notebook.add(tab, text="Outils")
        box = ttk.LabelFrame(tab, text="Calibration de la gravité", padding=10)
        box.pack(fill="x")
        ttk.Label(box, text="Valeur lue en direct (vitesse verticale supposée de Link). Positive en montée, négative en chute : "
                            "sinon, ne validez pas les effets de gravité.", wraplength=900).pack(anchor="w")
        row = ttk.Frame(box)
        row.pack(fill="x", pady=6)
        self.calib_value = ttk.Label(row, text="–", font=("TkDefaultFont", 22, "bold"), width=10)
        self.calib_value.pack(side="left")
        self.calib_button = ttk.Button(row, text="Démarrer la lecture", command=self.toggle_calibration)
        self.calib_button.pack(side="left", padx=12)
        self.calib_info = ttk.Label(box, text="", foreground="#666666")
        self.calib_info.pack(anchor="w")
        act = ttk.LabelFrame(tab, text="Maintenance", padding=10)
        act.pack(fill="x", pady=12)
        ttk.Button(act, text="Réparer le jeu (annuler tout patch resté actif)", command=lambda: self.send({"cmd": "restore_all"})).pack(side="left")
        ttk.Button(act, text="Synchroniser les récompenses Twitch", command=lambda: self.send({"cmd": "sync_rewards"})).pack(side="left", padx=10)
        self.about = ttk.Label(tab, text="", foreground="#666666", justify="left")
        self.about.pack(anchor="w", pady=6)

    # ---------------------------------------------------------------------------------------
    # Envoi de commandes et boucle d'affichage
    # ---------------------------------------------------------------------------------------
    def send(self, msg):
        fut = self.runner.call(msg)
        fut.add_done_callback(self.inbox.put)           # le résultat est traité par le thread de l'interface

    def set_status(self, text):
        self.status.configure(text=text)

    def tick(self):
        try:
            while True:
                fut = self.inbox.get_nowait()
                try:
                    exc = fut.exception()
                except Exception as e:                  # annulé
                    exc = e
                if exc:
                    self.set_status(f"Refusé : {exc}")
                    messagebox.showwarning("Action impossible", str(exc))
        except queue.Empty:
            pass
        try:
            snap = self.runner.latest
            if snap:
                self.snap = snap
                self.apply(snap)
        except Exception as exc:                        # une erreur d'affichage ne doit jamais figer la fenêtre
            self.set_status(f"Erreur d'affichage : {exc}")
        self.root.after(500, self.tick)

    def apply(self, snap):
        self._apply_header(snap)
        now = snap["server_time"]
        sync_tree(self.active_tree, M.active_rows(snap["engine"], now))
        sync_tree(self.queue_tree, M.queue_rows(snap["engine"]))
        self._append(self.chat_text, snap["chat"], "_seen_chat", lambda c: f"{M.fmt_time(c['ts'])}  {c['user']} : {c['text']}\n")
        self._append(self.log_text, snap["log"], "_seen_log", lambda l: f"{M.fmt_time(l['ts'])}  {l['msg']}\n")
        if "history" in snap:
            self.hist_index = {str(e["id"]): e for e in snap["history"]}
            sync_tree(self.hist_tree, M.history_rows(snap["history"], now, self.hist_filter.get()))
            self.update_history_buttons()
            sync_tree(self.blocked_tree, M.blocked_rows(snap["blocked"]))
            sync_tree(self.stats_tree, M.stats_rows(snap["user_stats"]))
            if not self._settings_loaded:
                self._load_settings(snap["settings"])
        self.effect_index = {e["id"]: e for e in snap["effects"]}
        sync_tree(self.rewards_tree, M.effect_rows(snap["effects"], self.reward_filter.get()))
        c = snap["engine"]["calibration"]
        self.calib_value.configure(text="–" if c["value"] is None else f"{c['value']:.2f}")
        self.calib_button.configure(text="Arrêter la lecture" if c["on"] else "Démarrer la lecture")
        self.calib_info.configure(text=(("Lecture impossible : " + c["error"]) if c.get("error") else f"Adresse {c['addr']}") if c["on"] else "")
        self.about.configure(text=f"Pont {snap['version']}   |   sysmodule : {snap.get('link_version') or 'non connecté'}   |   "
                                  f"jeu ciblé : {snap['game']['version']} (build {snap['game']['build_id_prefix']})")

    def _apply_header(self, snap):
        pills = M.status_pills(snap)
        for i, (text, level) in enumerate(pills):
            lab = self.pills.get(i)
            if lab is None:
                lab = tk.Label(self.pill_frame, padx=8, pady=2, fg="white")
                lab.pack(side="left", padx=3)
                self.pills[i] = lab
            lab.configure(text=text, bg=M.STATUS_COLORS[level])
        for i in range(len(pills), len(self.pills)):
            self.pills[i].pack_forget()
        on = snap["master"]
        self.master_button.configure(text="Crowd Control : ACTIVÉ\n(cliquer pour désactiver)" if on else "Crowd Control : DÉSACTIVÉ\n(cliquer pour activer)",
                                     bg="#1b7f5c" if on else "#b3362f", activebackground="#166548" if on else "#8e2a24")
        msg = M.banner(snap)
        self.banner.configure(text=msg)
        if msg and not self._banner_shown:
            self.banner.pack(fill="x", before=self.notebook)
        elif not msg and self._banner_shown:
            self.banner.pack_forget()
        self._banner_shown = bool(msg)

    def _append(self, widget, items, attr, fmt):
        seen = getattr(self, attr)
        fresh = [i for i in items if i["ts"] > seen]
        if not fresh:
            return
        widget.configure(state="normal")
        for it in fresh:
            widget.insert("end", fmt(it), tuple(t for t in (it.get("level", ""),) if t))
        widget.configure(state="disabled")
        widget.see("end")
        setattr(self, attr, max(i["ts"] for i in fresh))

    # ---------------------------------------------------------------------------------------
    # Actions
    # ---------------------------------------------------------------------------------------
    def toggle_master(self):
        if not self.snap:
            return
        self.send({"cmd": "master", "value": not self.snap["master"]})

    def selected(self, tree):
        sel = tree.selection()
        return sel[0] if sel else None

    def update_history_buttons(self):
        e = self.hist_index.get(self.selected(self.hist_tree) or "")
        self.refund_button.configure(state="normal" if e and e.get("refundable") else "disabled")
        self.block_hist_button.configure(state="normal" if e and e.get("user_key") else "disabled")
        self.hist_detail.configure(text=(f"{e['user']} — {e['name']} — {e['status']}" + (f" : {e['detail']}" if e["detail"] else "")) if e else "")

    def refund_selected(self):
        e = self.hist_index.get(self.selected(self.hist_tree) or "")
        if not e:
            messagebox.showinfo("Rembourser", "Sélectionnez d'abord une ligne de l'historique.")
            return
        if messagebox.askyesno("Rembourser", f"Rendre {e['cost']} points à {e['user']} pour « {e['name']} » ?\nL'effet sera arrêté s'il est encore actif."):
            self.send({"cmd": "refund", "entry": e["id"]})

    def block_from_history(self):
        e = self.hist_index.get(self.selected(self.hist_tree) or "")
        if e and e.get("user_key") and messagebox.askyesno("Bloquer", f"Bloquer {e['user']} ?\nSes actions en cours seront annulées et remboursées."):
            self.send({"cmd": "block_user", "login": e["user_key"], "cancel_active": True})

    def export_history(self):
        path = filedialog.asksaveasfilename(defaultextension=".csv", filetypes=[("Tableur CSV", "*.csv")], initialfile="historique-crowd-control.csv")
        if path:
            self.send({"cmd": "export_history", "path": path})

    def on_reward_double_click(self, event):
        iid = self.rewards_tree.identify_row(event.y)
        col = self.rewards_tree.identify_column(event.x)
        e = self.effect_index.get(iid)
        if not e or e["planned"] or col not in ("#1", "#2"):
            return
        key = "enabled" if col == "#1" else "verified"
        self.send({"cmd": "toggle" if col == "#1" else "verify", "effect": iid, "value": not e[key]})

    def toggle_selected(self, cmd):
        iid = self.selected(self.rewards_tree)
        e = self.effect_index.get(iid or "")
        if not e or e["planned"]:
            messagebox.showinfo("Récompenses", "Sélectionnez d'abord un effet implémenté.")
            return
        self.send({"cmd": cmd, "effect": iid, "value": not e["enabled" if cmd == "toggle" else "verified"]})

    def test_selected(self):
        iid = self.selected(self.rewards_tree)
        if not iid:
            messagebox.showinfo("Récompenses", "Sélectionnez d'abord un effet.")
            return
        self.send({"cmd": "trigger", "effect": iid})

    def update_reward_info(self):
        e = self.effect_index.get(self.selected(self.rewards_tree) or "")
        if not e:
            self.reward_info.configure(text="")
            return
        extra = f"   ⚠ Instable : {e['unstable_reason']}" if e["unstable"] else ""
        self.reward_info.configure(text=f"{e['description']}{extra}")

    def block_typed(self):
        login = self.block_login.get().strip()
        if not login:
            return
        self.send({"cmd": "block_user", "login": login, "cancel_active": self.cancel_active.get()})
        self.block_login.set("")

    def unblock_selected(self):
        login = self.selected(self.blocked_tree)
        if login:
            self.send({"cmd": "unblock_user", "login": login})

    def toggle_calibration(self):
        if self.snap:
            self.send({"cmd": "calibrate", "value": not self.snap["engine"]["calibration"]["on"]})

    def _load_settings(self, settings):
        for key, var in self.settings_vars.items():
            var.set("" if settings.get(key) is None else str(settings[key]))
        self.passthrough_var.set(bool(settings.get("emulator.passthrough")))
        self.invalidate_var.set(bool(settings.get("emulator.invalidate_code")))
        self.unstable_var.set(bool(settings.get("safety.disable_unstable")))
        self.verified_var.set(bool(settings.get("safety.require_verified")))
        self._settings_loaded = True

    def apply_settings(self):
        values = {}
        for key, var in self.settings_vars.items():
            raw = var.get().strip()
            if key in ("switch.host", "switch.token", "switch.mode"):
                values[key] = raw
            elif key in ("emulator.gdb_host", "emulator.pad_layout", "emulator.pad_backend"):
                values[key] = raw
            elif key in ("switch.port", "emulator.gdb_port", "safety.max_queue", "safety.max_queue_per_user", "safety.max_active", "safety.refund_window_seconds"):
                n = M.parse_number(raw, int)
                if n is None:
                    messagebox.showerror("Réglages", f"Nombre entier attendu pour : {key}")
                    return
                values[key] = n
            else:
                n = M.parse_number(raw, float)
                if n is None:
                    messagebox.showerror("Réglages", f"Nombre attendu pour : {key}")
                    return
                values[key] = n
        values["emulator.passthrough"] = self.passthrough_var.get()
        values["emulator.invalidate_code"] = self.invalidate_var.get()
        values["safety.disable_unstable"] = self.unstable_var.get()
        values["safety.require_verified"] = self.verified_var.get()
        self.send({"cmd": "set_settings", "values": values})
        self._settings_loaded = False                   # on relit les valeurs acceptées
        self.set_status("Réglages envoyés")

    def on_close(self):
        self.set_status("Arrêt en cours : remise en ordre du jeu…")
        self.root.update_idletasks()
        try:
            self.runner.stop()
        finally:
            self.root.destroy()


def run(runner):
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        raise GuiUnavailable(str(exc)) from exc
    MainWindow(root, runner)
    root.mainloop()
    return 0
