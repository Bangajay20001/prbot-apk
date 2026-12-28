import os, sys, json, re, traceback
from pathlib import Path

JWT_RE = re.compile(r"eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{5,}")

def _bind(files_dir):
    import prsocial_tumbal as bot
    bot.HERE = Path(files_dir)
    bot.PROFILES_DIR = Path(files_dir) / "profiles"
    bot.ACTIVE_PROFILE_FILE = bot.PROFILES_DIR / "active.txt"
    Path(files_dir).mkdir(parents=True, exist_ok=True)
    return bot

def _clean(s):
    return (s or "").strip().strip('"').strip("'").strip()

def _parse_paste(ig_cookie, pr_token):
    """Pecah tempelan gabungan: JWT eyJ... -> token pr.social,
    pasangan sessionid=... -> cookie IG. Nilai tidak pernah di-log."""
    cookie, token = _clean(ig_cookie), _clean(pr_token)
    for src in (cookie, token):
        m = JWT_RE.search(src or "")
        if m and not JWT_RE.fullmatch(token or ""):
            token = m.group(0)
    if token and "sessionid=" in token and "sessionid=" not in cookie:
        cookie, token = token, (JWT_RE.search(token).group(0)
                                 if JWT_RE.search(token) else "")
    cookie = JWT_RE.sub("", cookie)
    cookie = re.sub(r"(?:^|;)\s*token=\s*(?=;|$)", ";", cookie)
    cookie = re.sub(r"\s+", "", cookie).strip(";")
    token = re.sub(r"\s+", "", token).strip(";")
    if token.startswith("token="):
        token = token[6:]
    return cookie, token

def _missing(cfg):
    miss = []
    if not (cfg.get("PR_TOKEN") or cfg.get("PR_COOKIE")):
        miss.append("Token pr.social belum diisi")
    if not cfg.get("IG_COOKIE"):
        miss.append("Cookie IG belum diisi")
    if not cfg.get("IG_USERNAME"):
        miss.append("Username IG belum diisi")
    return miss

def setup_config(files_dir, ig_cookie, pr_token, ig_username):
    bot = _bind(files_dir)
    cookie, token = _parse_paste(ig_cookie, pr_token)
    p = bot.config_file()  # v1.3: profil aktif, bukan selalu utama
    p.parent.mkdir(parents=True, exist_ok=True)
    cfg = {}
    if p.exists():
        try:
            cfg = json.loads(p.read_text())
        except Exception:
            cfg = {}
    old_cookie = str(cfg.get("IG_COOKIE") or "")
    old_user = str(cfg.get("IG_USERNAME") or "")
    # v3.1: TikTok dihapus total, kunci lama dibuang dari config.
    cfg.pop("TIKTOK_COOKIE", None); cfg.pop("TIKTOK_USERNAME", None)
    if cookie:
        cfg["IG_COOKIE"] = cookie
    if token:
        cfg["PR_TOKEN"] = token
    if _clean(ig_username):
        cfg["IG_USERNAME"] = _clean(ig_username).lstrip("@")
    p.write_text(json.dumps(cfg))
    os.chmod(p, 0o600)
    bot._config_cache = None  # FIX v1.2: jangan baca cache basi
    # v3.1: cookie/username IG berubah = tanda suspend lama
    # diarsipkan (sama kayak Termux, dulu APK ketinggalan).
    if (cookie and cookie != old_cookie) or \
            (_clean(ig_username) and
             _clean(ig_username).lstrip("@").lower() !=
             old_user.lstrip("@").lower()):
        try:
            st = bot.load_state()
            bot._archive_suspended(
                st, "cookie/username IG diganti lewat Setup APK")
        except Exception:
            pass
    fresh = bot.load_config()
    miss = _missing(fresh)
    if miss:
        return "Tersimpan, tapi kurang: " + "; ".join(miss)
    return "Setup lengkap tersimpan"

def setup_pr(files_dir, pr_token):
    """Langkah 1: token pr.social saja, terpisah dari cookie IG."""
    cookie, token = _parse_paste("", pr_token)
    if not token:
        bot=_bind(files_dir); bot._config_cache=None
        if bot.load_config().get("PR_TOKEN") or bot.load_config().get("PR_COOKIE"):
            return "Token pr.social lama tetap dipakai (kolom kosong)"
        return "Token pr.social kosong, tempel tokennya dulu"
    if len(token) < 20:
        return "Format token pr.social tidak valid (terlalu pendek), tidak disimpan"
    r = setup_config(files_dir, "", token, "")
    return "Token pr.social tersimpan. " + ("Lanjut langkah 2 cookie IG" if "kurang" in r else "Setup lengkap")

def setup_ig(files_dir, ig_cookie, ig_username):
    """Langkah 2: cookie + username IG saja, terpisah dari token."""
    cookie, _ = _parse_paste(ig_cookie, "")
    if cookie and "sessionid=" not in cookie:
        return "Format cookie IG tidak valid (sessionid= tidak ada), tidak disimpan"
    if not cookie and not _clean(ig_username):
        bot=_bind(files_dir); bot._config_cache=None
        if bot.load_config().get("IG_COOKIE"):
            return "Cookie IG lama tetap dipakai (kolom kosong)"
        return "Cookie IG kosong, tempel cookie-nya dulu"
    r = setup_config(files_dir, cookie, "", ig_username)
    what = "Cookie IG tersimpan. " if cookie else "Username IG tersimpan (cookie lama tetap). "
    return what + ("Masih kurang: " + r.split("kurang:")[-1].strip() if "kurang" in r else "Setup lengkap, tinggal CEK SESI / START")

def validate_config(files_dir):
    bot = _bind(files_dir)
    bot._config_cache = None
    miss = _missing(bot.load_config())
    st = bot.load_state()
    if not st.get("pr_enabled", True):
        miss.append("Token pr.social NONAKTIF (nyalakan toggle di Dashboard)")
    if not st.get("ig_enabled", True):
        miss.append("Cookie IG NONAKTIF (nyalakan toggle di Dashboard)")
    if bot._suspended_info():
        miss.append("Tanda suspend aktif: verifikasi ulang saat "
                    "START, kalau belum pulih pindah profil sehat")
    return json.dumps({"missing": miss})

def dashboard_json(files_dir, force=False):
    bot = _bind(files_dir)
    bot._config_cache = None
    cfg = bot.load_config()
    out = {"missing": _missing(cfg), "username": cfg.get("IG_USERNAME", ""),
           "balance": None, "wd_target": 0.10, "paid": None,
           "review": None, "gagal": None, "total": None,
           "sukses_pct": None, "budget_follow": None,
           "budget_like": None, "freeze": "", "error": "",
           "profile": bot.active_profile(), "pr_username": "",
           "total_earned": None, "freeze_beku": None,
           "freeze_siap": None, "freeze_next": "",
           "session": "", "auto_wd": False, "suspended": False,
           "hari_ini": None, "progress": None, "unknown": None,
           "sumber": "", "sinkron": "", "truncated": False,
           "wd_status": "", "wd_detail": {}, "pr_enabled": True, "ig_enabled": True,
           "hari_ini_reward": None, "kemarin_reward": None,
           "pct_vs_kemarin": None, "pending_review_usd": None,
           "total_ditarik": None, "jumlah_wd": None,
           "paused": (Path(files_dir) / "pause.flag").exists()}
    try:
        _st0 = bot.load_state()
        out["pr_enabled"] = bool(_st0.get("pr_enabled", True))
        out["ig_enabled"] = bool(_st0.get("ig_enabled", True))
    except Exception:
        pass
    try:
        st = bot.load_state()
        bf = bot._action_budget(st, "follow")
        bl = bot._action_budget(st, "like")
        out["budget_follow"] = f"{bf['used']}/{bf['cap']}"
        out["budget_like"] = f"{bl['used']}/{bl['cap']}"
        out["budget_follow_cap"] = bf["cap"]
        out["budget_like_cap"] = bl["cap"]
        out["budget_follow_reset"] = int(bf.get("reset_in") or 0)
        out["budget_like_reset"] = int(bl.get("reset_in") or 0)
    except Exception:
        pass
    try:
        out["freeze"] = bot._freeze_line()
        fz = bot._freeze_estimate()
        out["freeze_beku"] = round(fz["beku"], 4)
        out["freeze_siap"] = round(fz["siap"], 4)
        out["freeze_next"] = (bot._fmt_wib(fz["next_ready"])
                              if fz["next_ready"] else "-")
    except Exception:
        pass
    try:
        out["session"] = bot._session_status_line()
        out["auto_wd"] = bool(bot._wd_config()["enabled"])
        out["wd_status"] = bot._wd_status_line()
        out["wd_detail"] = bot._wd_detail()
        out["suspended"] = bool(bot._suspended_info())
    except Exception:
        pass
    try:
        ls = bot._ledger_stats()
        tot = ls["sukses"] + ls["gagal"]
        if tot:
            out["sukses_pct"] = round(100 * ls["sukses"] / tot)
        out["hari_ini_reward"] = round(ls.get("reward_hari") or 0, 4)
        out["kemarin_reward"] = round(ls.get("reward_kemarin") or 0, 4)
        if ls.get("reward_kemarin"):
            out["pct_vs_kemarin"] = round(
                100 * ((ls["reward_hari"] or 0)
                       - ls["reward_kemarin"]) / ls["reward_kemarin"])
        out["total_ditarik"] = round(ls.get("total_ditarik") or 0, 4)
        out["jumlah_wd"] = int(ls.get("jumlah_wd") or 0)
        out["_ledger_reward"] = ls.get("reward") or 0
    except Exception:
        pass
    if not out["missing"] or (cfg.get("PR_TOKEN") or cfg.get("PR_COOKIE")):
        try:
            sy=_sync(files_dir,force=bool(force))
            out["balance"]=sy.get("balance"); out["pr_username"]=sy.get("pr_username") or ""
            out["total_earned"]=sy.get("total_earned")
            _pend=bot._pending_estimasi(out.pop("_ledger_reward",0),out["total_earned"])
            out["pending_review_usd"]=round(_pend,4) if _pend is not None else None
            out["paid"]=sy.get("paid"); out["review"]=sy.get("review")
            out["gagal"]=sy.get("gagal"); out["total"]=sy.get("total")
            out["hari_ini"]=sy.get("hari_ini"); out["progress"]=sy.get("progress")
            out["unknown"]=sy.get("unknown"); out["sumber"]=sy.get("sumber") or "server"
            out["sinkron"]=sy.get("sinkron") or ""
            out["truncated"]=bool(sy.get("truncated"))
            out["selisih"]=sy.get("selisih"); out["ledger_total"]=sy.get("ledger_total")
            out["via_bot"]=sy.get("via_bot")
            if sy.get("error"): out["error"]="server gagal, tampil cache sinkron terakhir"
            if out["paid"] is not None and out["gagal"] is not None:
                _d=int(out["paid"])+int(out["gagal"])
                if _d: out["sukses_pct"]=round(100*int(out["paid"])/_d)
        except Exception as e:
            out["error"]=f"cek server gagal: {type(e).__name__}"
    out.pop("_ledger_reward", None)
    return json.dumps(out)

def run_bot(files_dir, jeda_min, jeda_max, mode,
            brutal=True, tanpa_like=False, manasin=True, auto_wd=True):
    bot = _bind(files_dir)
    bot.STOP_FILE = Path(files_dir) / "stop.flag"
    bot.PAUSE_FILE = Path(files_dir) / "pause.flag"
    try:
        bot.STOP_FILE.unlink()
    except Exception:
        pass
    bot._config_cache = None  # FIX v1.2: baca config fresh tiap START
    miss = _missing(bot.load_config())
    _st = bot.load_state()
    if not _st.get("pr_enabled", True):
        miss.append("Token pr.social NONAKTIF (nyalakan di dashboard)")
    if not _st.get("ig_enabled", True):
        miss.append("Cookie IG NONAKTIF (nyalakan di dashboard)")
    if miss:
        print("ERROR setup belum lengkap: " + "; ".join(miss), flush=True)
        _write_status(files_dir, "berhenti", "; ".join(miss))
        return 2
    _write_status(files_dir, "jalan", "")
    os.chdir(files_dir)
    try:
        st = bot.load_state()
        st["brutal_awet"] = bool(brutal)
        st["tanpa_like"] = bool(tanpa_like)
        st["manasin"] = bool(manasin)
        st["auto_jeda"] = [int(jeda_min), int(jeda_max)]
        bot.save_state(st)
        bot._save_wd_config(WD_ENABLED=bool(auto_wd))
        bot._config_cache = None
    except Exception:
        print(traceback.format_exc(), flush=True)
    class Args:
        pass
    a = Args()
    a.max = 0
    a.jeda = (int(jeda_min), int(jeda_max))
    a.action = "all"
    a.tanpa_manasin = not manasin
    a.tanpa_brutal_awet = not brutal
    a.tanpa_like = bool(tanpa_like)
    a.action_mode = mode
    a.live_settings = True  # v3.2 setting live dari state
    a.istirahat_gagal = False
    try:
        rc = bot.cmd_auto(a)
        _write_status(files_dir, "berhenti", "selesai")
        return rc
    except KeyboardInterrupt:
        _write_status(files_dir, "berhenti", "STOP bersih")
        return 0
    except SystemExit as e:
        print(f"ERROR: {e}", flush=True)
        _write_status(files_dir, "berhenti", str(e))
        return 2
    except Exception as e:
        bot._write_crash(e)
        _write_status(files_dir, "berhenti", f"error {type(e).__name__}, lihat log")
        return 1

def _write_status(files_dir, state, detail=""):
    try:
        import datetime as _dt
        (Path(files_dir)/"bot_status.json").write_text(json.dumps(
            {"state": state, "detail": detail,
             "at": _dt.datetime.now().strftime("%H:%M:%S"),
             "ts": int(_dt.datetime.now().timestamp())}))
    except Exception:
        pass

def bot_status(files_dir):
    try:
        return (Path(files_dir)/"bot_status.json").read_text()
    except Exception:
        return json.dumps({"state":"berhenti","detail":"","at":""})

# ---------- v1.3: semua tombol preview berfungsi ----------
def request_stop(files_dir):
    Path(files_dir).mkdir(parents=True, exist_ok=True)
    (Path(files_dir) / "stop.flag").write_text("stop")
    return "STOP diminta, bot berhenti bersih (tugas aktif dibatalkan terverifikasi)"

def profiles_json(files_dir):
    bot = _bind(files_dir)
    bot._config_cache = None
    aktif = bot.active_profile()
    rows = []
    for name in bot.list_profiles():
        cfg = {}
        try:
            cfg = json.loads(bot.config_file(name).read_text())
        except Exception:
            cfg = {}
        susp = bool(bot._suspended_info(bot._profile_state(name)))
        miss = _missing(cfg)
        rows.append({"name": name, "active": name == aktif,
                     "username": cfg.get("IG_USERNAME", ""),
                     "config": bot.config_file(name).exists(),
                     "suspended": susp, "missing": miss,
                     "status": "SUSPEND" if susp else
                     ("Config lengkap" if not miss else "Belum setup")})
    return json.dumps({"active": aktif, "profiles": rows})

def switch_profile_bridge(files_dir, name):
    bot = _bind(files_dir)
    name = bot._clean_profile_name(name)
    if not name:
        return "Nama profil tidak valid"
    if name not in bot.list_profiles():
        return f"Profil '{name}' belum ada, pakai + Tambah Profil"
    bot.switch_profile(name)
    return f"Profil aktif: {name} (jalan bergantian, jangan barengan)"

def add_profile(files_dir, name):
    bot = _bind(files_dir)
    name = bot._clean_profile_name(name)
    if not name:
        return "Nama profil tidak valid"
    if name in bot.list_profiles():
        return f"Profil '{name}' sudah ada (tidak langsung aktif, pakai tombol Pindah)"
    # buat file config kosong biar profil muncul di daftar
    p = bot.config_file(name)
    p.parent.mkdir(parents=True, exist_ok=True)
    if not p.exists():
        p.write_text("{}")
        os.chmod(p, 0o600)
    bot._config_cache = None
    return f"Profil baru '{name}' dibuat, belum aktif. Pindah ke profil itu lalu isi Setup"

def reset_suspend(files_dir, name=""):
    bot = _bind(files_dir)
    name = bot._clean_profile_name(name) or bot.active_profile()
    st = bot._profile_state(name)
    if st.pop("ig_suspended", None):
        # v3.1: tulis domain suspend saja, domain lain utuh.
        d = bot._runs_dir(name); d.mkdir(parents=True, exist_ok=True)
        dom = {k: v for k, v in st.items()
               if bot._state_domain(k) == "suspend"}
        (d/"state-suspend.json").write_text(json.dumps(dom))
        return f"Tanda SUSPEND profil {name} direset (hanya sesudah appeal berhasil)"
    return f"Profil {name} tidak bertanda SUSPEND"

def delete_profile(files_dir, name):
    bot = _bind(files_dir)
    name = bot._clean_profile_name(name)
    if not name or name == bot.DEFAULT_PROFILE:
        return "Profil utama tidak bisa dihapus"
    if name == bot.active_profile():
        return "Profil aktif tidak bisa dihapus, pindah dulu"
    p = bot.config_file(name)
    if p.exists():
        p.unlink()
    bot._config_cache = None
    return f"Profil {name} dihapus"

def rename_profile(files_dir, old, new):
    bot = _bind(files_dir)
    old = bot._clean_profile_name(old); new = bot._clean_profile_name(new)
    if not old or not new or old == bot.DEFAULT_PROFILE:
        return "Nama tidak valid / profil utama tidak bisa diganti"
    if new in bot.list_profiles():
        return f"Profil '{new}' sudah ada"
    p = bot.config_file(old)
    if not p.exists():
        return f"Profil '{old}' belum ada"
    p.rename(bot.config_file(new))
    if bot.active_profile() == old:
        bot.switch_profile(new)
    bot._config_cache = None
    return f"Profil {old} diganti jadi {new}"

def check_session(files_dir):
    bot = _bind(files_dir)
    bot._config_cache = None
    miss = _missing(bot.load_config())
    if miss:
        return "Kurang: " + "; ".join(miss)
    try:
        status, msg = bot.cookie_health_check()
        return f"[{status}] {msg}"
    except Exception as e:
        return f"Cek sesi gagal: {type(e).__name__}: {e}"

def settings_json(files_dir):
    bot = _bind(files_dir)
    bot._config_cache = None
    st = bot.load_state()
    return json.dumps({
        "brutal": bool(st.get("brutal_awet", True)),
        "tanpa_like": bool(st.get("tanpa_like", False)),
        "manasin": bool(st.get("manasin", True)),
        "auto_wd": bool(bot._wd_config()["enabled"]),
        "mode": bot.action_mode(st),
        "pr_enabled": bool(st.get("pr_enabled", True)),
        "ig_enabled": bool(st.get("ig_enabled", True)),
        "speed": int(st.get("apk_speed", 1)),
        "jeda": list(st.get("auto_jeda") or [15, 30]),
        "username": bot.load_config().get("IG_USERNAME",""),
        "has_token": bool(bot.load_config().get("PR_TOKEN") or bot.load_config().get("PR_COOKIE")),
        "has_cookie": bool(bot.load_config().get("IG_COOKIE")),
        "profile": bot.active_profile()})

SPEED_PRESETS = [(5, 15), (15, 30), (45, 90), (120, 240)]

def save_settings(files_dir, brutal, tanpa_like, manasin, auto_wd,
                  mode, speed, pr_enabled=True, ig_enabled=True,
                  jeda_min=0, jeda_max=0):
    bot = _bind(files_dir)
    bot._config_cache = None
    st = bot.load_state()
    st["brutal_awet"] = bool(brutal)
    st["tanpa_like"] = bool(tanpa_like)
    st["manasin"] = bool(manasin)
    st["apk_speed"] = int(speed)
    # v3.2: jeda ditulis ke state auto_jeda, dibaca LIVE tiap
    # putaran loop (berlaku tugas berikutnya, tanpa STOP).
    if int(jeda_min or 0) >= 5 and int(jeda_max or 0) >= int(jeda_min):
        st["auto_jeda"] = [int(jeda_min), int(jeda_max)]
    elif 0 <= int(speed) < len(SPEED_PRESETS):
        st["auto_jeda"] = list(SPEED_PRESETS[int(speed)])
    st["pr_enabled"] = bool(pr_enabled)
    st["ig_enabled"] = bool(ig_enabled)
    bot.save_state(st)
    bot._set_action_mode(mode, st)
    bot._save_wd_config(WD_ENABLED=bool(auto_wd))
    bot._config_cache = None
    return "Pengaturan tersimpan, berlaku tugas berikutnya"

def withdraw_info(files_dir):
    bot = _bind(files_dir); bot._config_cache = None
    cfg = bot._wd_config(); addr = cfg.get("address") or ""
    masked = (addr[:6]+"…"+addr[-4:]) if len(addr)>12 else (addr or "alamat tersimpan di pr.social")
    thr = bot._wd_effective_threshold(cfg, cfg["method"])
    bal = None
    try:
        _, me = bot.PrWeb().me()
        bal = float((me.get("user") or me).get("balance") or 0)
    except Exception:
        pass
    ready = bot._wd_ready(bal) if bal is not None else {
        "siap": None, "beku": None, "next_ready_wib": ""}
    # v2.6: status WD server dicek segar DULU — paid cocok
    # membersihkan cooldown basi, can_withdraw ikut vonis server.
    try:
        srv = bot.check_wd_status(bot.PrWeb(), force=True)
    except Exception:
        srv = {}
    det = bot._wd_detail()
    can = bool(bal is not None and bal >= thr and not det["blocked"]
               and not det["cooldown_until"] and not srv.get("hold"))
    if det["blocked"]:
        reason = "Diblokir: " + det["blocked"]
    elif srv.get("hold"):
        reason = str(srv.get("detail") or
                     "WD pending di server, tahan submit baru")
    elif det["cooldown_until"]:
        reason = f"Cooldown jeda pendek, coba lagi {det['cooldown_wib']} WIB (status server: {det['server_status']})"
    elif bal is None:
        reason = "Saldo server belum kebaca"
    elif bal < thr:
        reason = f"Saldo total ${bal:.4f} di bawah ambang ${thr:.2f} (estimasi beku ${ready['beku'] or 0:.4f} info saja)"
    else:
        reason = ("Siap withdraw (server yang vonis freeze; "
                  "estimasi beku info saja). Auto-WD belum "
                  "terbukti live, WD manual Wallet jalur pasti")
    return json.dumps({"method": cfg["method"], "address": masked,
                       "threshold": thr, "balance": bal,
                       "siap": ready["siap"], "beku": ready["beku"],
                       "next_ready": ready["next_ready_wib"],
                       "can_withdraw": can, "reason": reason,
                       "wd_detail": det, "wd_server": srv,
                       "auto_wd": bool(cfg["enabled"])})

def reset_wd(files_dir):
    bot = _bind(files_dir); bot._config_cache = None
    return bot.reset_wd_block()

def wd_check_now(files_dir):
    """Tombol CEK STATUS WD SEKARANG: paksa cek server segar
    (lewati cache 60 detik + jadwal cek ulang), hasil langsung
    tampil di kartu STATUS WD SERVER."""
    bot = _bind(files_dir); bot._config_cache = None
    try:
        srv = bot.check_wd_status(bot.PrWeb(), force=True)
    except Exception as e:
        srv = {"status": "BELUM TERDETEKSI",
               "detail": f"cek server gagal: {type(e).__name__}: {e}"}
    return json.dumps({"wd_server": srv,
                       "wd_detail": bot._wd_detail()})

def withdraw_now(files_dir):
    bot = _bind(files_dir)
    bot._config_cache = None
    miss = _missing(bot.load_config())
    if miss:
        return "Kurang: " + "; ".join(miss)
    try:
        pr = bot.PrWeb()
        _, me = pr.me()
        user = me.get("user") or me
        bal = float(user.get("balance") or 0)
        cfg = bot._wd_config()
        thr = bot._wd_effective_threshold(cfg, cfg["method"])
        if bal < thr:
            return (f"Saldo ${bal:.4f} di bawah ambang WD "
                    f"${thr:.2f}, belum bisa withdraw")
        ready = bot._wd_ready(bal)  # info saja, bukan gerbang (v2.4 samakan Termux)
        # tombol manual = niat eksplisit: aktifkan lalu submit
        # lewat jalur auto-WD yang sama (lock/pending/cooldown aman)
        was = bool(cfg["enabled"])
        bot._save_wd_config(WD_ENABLED=True)
        bot._config_cache = None
        try:
            hasil = bot.maybe_auto_withdraw(pr, bal, force_check=True)
        finally:
            if not was:  # manual tidak menyalakan Auto-WD permanen
                bot._save_wd_config(WD_ENABLED=False)
                bot._config_cache = None
        pesan = {
            "submitted": "Withdraw TERKIRIM, menunggu paid",
            "pending": "WD masih pending di server, tahan submit baru, cek ulang 5 menit",
            "below": "Saldo di bawah ambang, belum submit",
            "frozen": "Siap WD belum cukup, sisanya beku freeze",
            "cooldown": "Cooldown jeda pendek sesudah gagal/ditolak (status server sudah dicek)",
            "blocked": "Diblokir (2FA/email/alamat), selesaikan manual di dashboard pr.social",
            "no_method": "Metode payout belum ada, atur dulu di pr.social",
            "failed": "Submit gagal",
            "unknown": "Status WD belum terdeteksi di server, tahan anti dobel, cek ulang 5-30 menit",
            "off": "Auto-WD mati",
        }.get(hasil, f"Hasil withdraw: {hasil}")
        det = bot._wd_detail()
        if hasil in ("failed", "blocked", "unknown", "cooldown",
                     "pending", "frozen") and det["last_detail"]:
            pesan += f" — {det['last_detail']}"
            if det["retry_wib"]:
                pesan += f". Coba lagi {det['retry_wib']} WIB"
        return pesan
    except SystemExit as e:
        return f"Withdraw gagal: {e}"
    except Exception as e:
        return f"Withdraw gagal: {type(e).__name__}: {e}"

# ---------- v2.0: fitur zip PR-SOCIAL-Minimal-UI (data nyata) ----------
def pause_worker(files_dir):
    Path(files_dir).mkdir(parents=True, exist_ok=True)
    (Path(files_dir) / "pause.flag").write_text("pause")
    return ("Worker PAUSE: tugas berjalan diselesaikan dulu, "
            "grind dijeda, service tetap hidup")

def resume_worker(files_dir):
    try:
        (Path(files_dir) / "pause.flag").unlink()
    except Exception:
        pass
    return "Worker RESUME: grind lanjut"

def _ledger_rows(bot, limit=300):
    rows = []
    try:
        lines = bot.ledger_file().read_text(
            encoding="utf-8", errors="replace").splitlines()
    except Exception:
        lines = []
    for line in lines[-limit:]:
        try:
            e = json.loads(line)
        except Exception:
            continue
        if isinstance(e, dict):
            rows.append(e)
    return rows

def _history_row(e):
    ev = str(e.get("event") or "")
    tid = e.get("task_id") or e.get("order_id") or "-"
    user = e.get("username") or e.get("target") or ""
    act = e.get("action") or ("follow" if "follow" in ev else
                              "like" if "like" in ev else "")
    if ev in ("web_checked", "web_proof_submitted", "checked"):
        status, jenis = "Pending review", (act or "tugas")
        aktivitas = f"Tugas {tid} terkirim verifikasi"
    elif ev == "auto_wd_submitted":
        status, jenis = "Berhasil", "withdraw"
        aktivitas = "Withdraw terkirim"
    elif ev in ("auto_wd_failed", "auto_wd_blocked_2fa"):
        status, jenis = "Gagal", "withdraw"
        aktivitas = "Withdraw gagal/diblokir"
    elif ev == "ig_suspended":
        status, jenis = "Gagal", "akun"
        aktivitas = "Akun IG terdeteksi SUSPEND"
    elif ev in ("web_action_failed", "web_check_unresolved",
                "action_failed", "ig_blocked", "web_ig_blocked",
                "get_order_error", "web_start_failed",
                "web_lookup_429", "web_proof_failed"):
        status, jenis = "Gagal", (act or "tugas")
        aktivitas = f"Tugas {tid} gagal ({ev})"
    else:
        status, jenis = "Info", (act or "sistem")
        aktivitas = ev or "aktivitas"
    if user:
        aktivitas += f" @{str(user).lstrip('@')}"
    rew = e.get("reward")
    if rew is None:
        rew = e.get("amount")
    return {"aktivitas": aktivitas, "jenis": jenis,
            "waktu": str(e.get("ts") or ""), "status": status,
            "reward": float(rew or 0), "task_id": tid,
            "username": str(user), "event": ev}

def history_json(files_dir, status_filter="semua", query=""):
    bot = _bind(files_dir); bot._config_cache = None
    sy = _sync(files_dir, force=False)
    rows = list(sy.get("rows") or [])  # server, terbaru di atas
    f = str(status_filter or "semua").lower()
    q = str(query or "").lower()
    out = []
    for r in rows:
        if f == "berhasil" and r["status"] != "Berhasil":
            continue
        if f == "pending" and r["status"] not in ("Pending review", "Proses"):
            continue
        if f == "gagal" and r["status"] != "Gagal":
            continue
        if q and q not in (r["aktivitas"] + " " + r["jenis"] + " "
                           + str(r["task_id"]) + " "
                           + r["username"]).lower():
            continue
        out.append(r)
    ls = bot._ledger_stats()
    return json.dumps({
        "rows": out, "total": len(out), "truncated": False,
        "sumber": sy.get("sumber") or "server",
        "sinkron": sy.get("sinkron") or "",
        "selisih": sy.get("selisih"), "ledger_total": sy.get("ledger_total"),
        "via_bot": sy.get("via_bot"), "server_total": sy.get("total"),
        "paid": sy.get("paid"), "review": sy.get("review"),
        "gagal": sy.get("gagal"), "progress": sy.get("progress"),
        "unknown": sy.get("unknown"), "truncated": sy.get("truncated"),
        "total_ditarik": round(ls.get("total_ditarik") or 0, 4),
        "jumlah_wd": int(ls.get("jumlah_wd") or 0)})

def export_csv(files_dir):
    """CSV riwayat beneran dari ledger; Java menulis ke Download
    + share. Return JSON {filename, csv, rows}."""
    import csv as _csv, io as _io, datetime as _dt
    data = json.loads(history_json(files_dir, "semua", ""))
    buf = _io.StringIO(); w = _csv.writer(buf)
    w.writerow(["aktivitas", "jenis", "waktu", "status", "reward",
                "task_id", "username"])
    for r in data["rows"]:
        w.writerow([r["aktivitas"], r["jenis"], r["waktu"],
                    r["status"], r["reward"], r["task_id"],
                    r["username"]])
    name = "prbot-riwayat-" + _dt.datetime.now().strftime(
        "%Y%m%d-%H%M%S") + ".csv"
    return json.dumps({"filename": name, "csv": buf.getvalue(),
                       "rows": len(data["rows"])})

def queue_json(files_dir, action_filter="semua", query=""):
    """Antrean Task Center: tugas IG nyata dari server, read-only.
    Bot yang ambil sesuai mode (slot rebutan, ambil manual rawan
    hangus). Filter Semua/Follow/Like/Pending + search."""
    bot = _bind(files_dir); bot._config_cache = None
    cfg = bot.load_config()
    if not (cfg.get("PR_TOKEN") or cfg.get("PR_COOKIE")):
        return json.dumps({"tasks": [], "counts": {},
                           "error": "Token pr.social belum diisi "
                                    "(Saldo & Akun, Langkah 1)"})
    try:
        status, tasks, counts = bot._fetch_available(bot.PrWeb())
    except SystemExit as e:
        return json.dumps({"tasks": [], "counts": {},
                           "error": str(e)})
    except Exception as e:
        return json.dumps({"tasks": [], "counts": {},
                           "error": f"ambil antrean gagal: "
                                    f"{type(e).__name__}"})
    f = str(action_filter or "semua").lower()
    q = str(query or "").lower()
    if f == "pending":
        # v3.2: filter Pending beneran (dulu lompat tab Riwayat):
        # tugas pending review/proses dari riwayat server.
        sy = _sync(files_dir, force=False)
        rows = [r for r in (sy.get("rows") or [])
                if r["status"] in ("Pending review", "Proses")]
        out = [{"id": r["task_id"], "action": r["jenis"],
                "username": r["username"], "reward": r["reward"],
                "url": "", "status": r["status"]}
               for r in rows
               if not q or q in (str(r["task_id"]) + " "
                                 + r["username"]).lower()]
        return json.dumps({"tasks": out[:100], "counts": counts or {},
                           "meta": {}, "meta_text": "",
                           "total": len(out), "http": status,
                           "error": ""})
    out = []
    for t in tasks:
        act = str(t.get("action") or t.get("type") or "").lower()
        if "follow" in act:
            act = "follow"
        elif "like" in act:
            act = "like"
        user = str(t.get("username") or t.get("target_username")
                   or t.get("target") or "")
        row = {"id": t.get("id"), "action": act or "tugas",
               "username": user,
               "reward": bot._reward(t),
               "url": bot._task_url(t),
               "status": "Tersedia"}
        if f in ("follow", "like") and row["action"] != f:
            continue
        if q and q not in (str(row["id"]) + " " + user + " "
                           + row["action"]).lower():
            continue
        out.append(row)
    _meta = dict(getattr(bot, "_LAST_TASK_META", {}) or {})
    return json.dumps({"tasks": out[:100], "counts": counts or {},
                       "meta": _meta,
                       "meta_text": bot._task_meta_text(_meta)
                       if _meta else "",
                       "total": len(out), "http": status,
                       "error": "" if status == 200 else
                       f"server HTTP {status}"})

def alerts_json(files_dir):
    """Pusat alert: crash/suspend/cooldown/WD/pause/sesi."""
    bot = _bind(files_dir); bot._config_cache = None
    alerts = []
    try:
        crash = Path(files_dir) / "crash.log"
        if crash.exists() and crash.stat().st_size:
            tail = crash.read_text(
                encoding="utf-8", errors="replace")[-2000:]
            last = [x for x in tail.splitlines() if x.strip()]
            alerts.append({"level": "error", "title": "Crash terakhir",
                           "detail": last[-1][:200] if last else ""})
    except Exception:
        pass
    try:
        susp = bot._suspended_info()
        if susp:
            alerts.append({"level": "error",
                           "title": "Akun IG SUSPEND",
                           "detail": str(susp.get("reason") or "")[:200]})
    except Exception:
        pass
    if (Path(files_dir) / "pause.flag").exists():
        alerts.append({"level": "warn", "title": "Worker PAUSE",
                       "detail": "Grind dijeda, tekan Resume"})
    try:
        wd = bot._wd_status_line()
        if any(k in wd for k in ("cooldown", "pending", "diblokir",
                                 "gagal", "tidak tahu")):
            alerts.append({"level": "warn", "title": "Auto-WD",
                           "detail": wd})
        st = bot.load_state()
        pend = st.get("wd_pending")
        if isinstance(pend, dict) and pend.get("amount") is not None:
            alerts.append({"level": "info", "title": "WD pending",
                           "detail": f"${float(pend['amount']):.4f} "
                                     "terkirim, menunggu paid"})
    except Exception:
        pass
    try:
        sess = bot._session_status_line()
        if sess and not any(k in sess.lower()
                            for k in ("sehat", "hidup", "ok")):
            alerts.append({"level": "warn", "title": "Sesi IG",
                           "detail": sess[:200]})
    except Exception:
        pass
    miss = _missing(bot.load_config())
    if miss:
        alerts.append({"level": "warn", "title": "Setup belum lengkap",
                       "detail": "; ".join(miss)})
    return json.dumps({"alerts": alerts, "count": len(alerts)})

def worker_json(files_dir, running=False, notif=True, battery=True):
    """Worker Monitor komponen status asli (bukan Ready palsu)."""
    import time as _time
    bot = _bind(files_dir); bot._config_cache = None
    bot.PAUSE_FILE = Path(files_dir) / "pause.flag"
    paused = bot._pause_requested()
    ws = {}
    try:
        ws = json.loads((bot._runs_dir() / "worker.json").read_text())
    except Exception:
        ws = {}
    try:
        status = json.loads(bot_status(files_dir))
    except Exception:
        status = {}
    ls = bot._ledger_stats()
    rows = _ledger_rows(bot, limit=100)
    last_ok = next((e for e in reversed(rows)
                    if str(e.get("event")) in bot._LEDGER_OK), None)
    started = ws.get("started_ts")
    uptime = int(_time.time() - started) if started and running else 0
    st = bot.load_state()
    try:
        bf = bot._action_budget(st, "follow")
        bl = bot._action_budget(st, "like")
        budget = f"follow {bf['used']}/{bf['cap']} • like {bl['used']}/{bl['cap']}"
    except Exception:
        budget = "-"
    comps = [
        {"name": "Perangkat / service background",
         "status": "Paused" if paused and running else
                   "Running" if running else "Berhenti",
         "detail": status.get("detail") or
                   ("aktivitas terakhir " + status.get("at", "-")
                    if status.get("at") else "belum jalan")},
        {"name": "Task dispatcher (antrean)",
         "status": "Ready" if not _missing(bot.load_config())
                   else "Setup kurang",
         "detail": "budget " + budget},
        {"name": "Verification api-check",
         "status": "Ready" if last_ok else "Belum ada bukti",
         "detail": ("terakhir " + str(last_ok.get("ts") or "")[:19]
                    if last_ok else "belum ada tugas terkirim")},
        {"name": "Report / Auto-WD",
         "status": "ON" if bot._wd_config()["enabled"] else "OFF",
         "detail": bot._wd_status_line()},
        {"name": "Izin background",
         "status": "Ready" if (notif and battery) else "Perlu izin",
         "detail": f"notifikasi {'aktif' if notif else 'MATI'} • "
                   f"battery {'tidak dibatasi' if battery else 'DIBATASI'}"},
    ]
    return json.dumps({
        "running": bool(running), "paused": paused,
        "state": "Paused" if paused and running else
                 "Running" if running else "Berhenti",
        "sukses_sesi": ws.get("sukses_sesi", 0),
        "gagal_sesi": ws.get("gagal_sesi", 0),
        "reward_sesi": ws.get("reward_sesi", 0),
        "percobaan": ws.get("percobaan", 0),
        "uptime_s": uptime, "started_ts": started,
        "last_outcome": ws.get("last_outcome", ""),
        "profile": bot.active_profile(),
        "sukses_total": ls.get("sukses", 0),
        "gagal_total": ls.get("gagal", 0),
        "components": comps})

# ---------- v2.1 SyncEngine: satu sumber Dashboard+Riwayat+Saldo ----------
def _wib_now():
    import datetime as _dt
    return _dt.datetime.now(_dt.timezone(_dt.timedelta(hours=7)))

def _deep_get(item, keys):
    nodes=[item]+[item[k] for k in ("task","assignment","meta","detail","order","target") if isinstance(item.get(k),dict)]
    for n in nodes:
        for k in keys:
            v=n.get(k)
            if v not in (None,""): return v
    return None

def _server_row(bot,item,ledger_ids):
    tid=_deep_get(item,("id","task_id","order_id","assignment_id"))
    st=bot._task_status_text(item)
    if st in bot._PAID_STATUS: status="Berhasil"
    elif st in bot._REVIEW_STATUS: status="Pending review"
    elif st in bot._GAGAL_STATUS: status="Gagal"
    elif st in ("in_progress","active","started","ongoing","sedang_dikerjakan"): status="Proses"
    else: status="Unknown"
    act=str(_deep_get(item,("action","type","task_type","kind")) or "").lower()
    act="follow" if "follow" in act else "like" if "like" in act else (act or "tugas")
    user=str(_deep_get(item,("username","target_username","target","account")) or "")
    if isinstance(user,dict): user=str(user.get("username") or "")
    rew=_deep_get(item,("reward","amount","price","earned","payout"))
    try: rew=float(rew or 0)
    except Exception: rew=0.0
    waktu=str(_deep_get(item,("created_at","updated_at","completed_at","checked_at","submitted_at","date","ts","timestamp")) or "")
    via="via bot" if str(tid) in ledger_ids else "manual/lama"
    label={"Berhasil":"berhasil (paid)","Pending review":"menunggu review","Gagal":"gagal","Proses":"sedang proses","Unknown":f"status tak dikenal ({st or '?'})"}[status]
    return {"aktivitas":f"Tugas {tid} {label}"+(f" @{user.lstrip('@')}" if user else "")+f" • {via}",
            "jenis":act,"waktu":waktu,"status":status,"reward":rew,
            "task_id":tid,"username":user,"event":st,"via":via}

def _sync(files_dir,force=False):
    """Satu fetch server dipakai semua tab. Cache 10dtk/profile,
    force bypass. Server gagal -> cache berlabel, lalu ledger."""
    import time as _time
    bot=_bind(files_dir); bot._config_cache=None
    profile=bot.active_profile()
    cache_p=Path(files_dir)/f"sync_cache_{profile}.json"
    if not force:
        try:
            c=json.loads(cache_p.read_text())
            if _time.time()-float(c.get("_ts") or 0)<10: return c
        except Exception: pass
    cfg=bot.load_config()
    ledger_ids=set(); ledger_rows=_ledger_rows(bot,limit=5000)
    for e in ledger_rows:
        tid=e.get("task_id") or e.get("order_id")
        if tid is not None: ledger_ids.add(str(tid))
    if cfg.get("PR_TOKEN") or cfg.get("PR_COOKIE"):
        try:
            pr=bot.PrWeb(); _,me=pr.me(); user=me.get("user") or me
            total_earned=None
            try:
                _,summ=pr.summary(timeout=8); total_earned=bot._total_earned(summ)
            except Exception: pass
            _,hist=pr.history(limit=2000,timeout=15)
            items=bot._extract_history_items(hist)
            rows=[]; seen=set()
            for it in items:
                tid=_deep_get(it,("id","task_id","order_id","assignment_id"))
                if tid is not None:
                    if str(tid) in seen: continue
                    seen.add(str(tid))
                rows.append(_server_row(bot,it,ledger_ids))
            counts={"paid":0,"review":0,"gagal":0,"progress":0,"unknown":0}
            for r in rows:
                counts[{"Berhasil":"paid","Pending review":"review","Gagal":"gagal","Proses":"progress"}.get(r["status"],"unknown")]+=1
            today=_wib_now().date(); hari=0
            for it in items:
                try:
                    if bot._task_local_date(it)==today: hari+=1
                except Exception: pass
            out={"sumber":"server","sinkron":_wib_now().strftime("%H:%M:%S"),
                 "balance":float(user.get("balance") or 0),
                 "pr_username":user.get("username") or "",
                 "total_earned":total_earned,"rows":rows,
                 "total":len(rows),"hari_ini":hari,
                 "truncated":len(items)>=2000,
                 "ledger_total":len(ledger_ids),
                 "selisih":len(rows)-len(ledger_ids),
                 "via_bot":sum(1 for r in rows if r["via"]=="via bot"),
                 "_ts":_time.time(),"profile":profile,**counts}
            assert counts["paid"]+counts["review"]+counts["gagal"]+counts["progress"]+counts["unknown"]==out["total"]
            try: cache_p.write_text(json.dumps(out))
            except Exception: pass
            return out
        except Exception as e:
            try:
                c=json.loads(cache_p.read_text())
                c["sumber"]="cache — server gagal"; c["error"]=type(e).__name__
                return c
            except Exception: pass
    # fallback ledger berlabel jujur
    rows=[_history_row(e) for e in ledger_rows]; rows.reverse()
    counts={"paid":0,"review":0,"gagal":0,"progress":0,"unknown":0}
    for r in rows:
        counts[{"Berhasil":"paid","Pending review":"review","Gagal":"gagal"}.get(r["status"],"unknown")]+=1
        r["via"]="via bot"
    return {"sumber":"ledger lokal (estimasi)","sinkron":_wib_now().strftime("%H:%M:%S"),
            "balance":None,"pr_username":"","total_earned":None,"rows":rows,
            "total":len(rows),"hari_ini":None,"truncated":False,
            "ledger_total":len(ledger_ids),"selisih":0,"via_bot":len(rows),
            "_ts":_time.time(),"profile":profile,**counts}

def sync_json(files_dir,force=True):
    s=_sync(files_dir,force=bool(force))
    return json.dumps({k:v for k,v in s.items() if k!="rows"})


# ---------- v3.2: fitur menu Termux di APK (fungsi core sama) ----------
def _capture(fn):
    """Jalankan fungsi core, tangkap print/log buat dialog APK.
    Log tetap masuk bot.log lewat stdout service."""
    import contextlib, io
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            rc = fn()
    except SystemExit as e:
        rc = 2
        buf.write(f"\n{e}\n")
    except Exception as e:
        rc = 1
        buf.write(f"\nGagal: {type(e).__name__}: {e}\n")
    txt = buf.getvalue()
    txt = re.sub(r"\x1b\[[0-9;]*m", "", txt)
    lines = [x.rstrip() for x in txt.splitlines() if x.strip()]
    return rc, "\n".join(lines[-40:]) or "(tidak ada keluaran)"

def _args_for(bot, max_n=0):
    import types
    st = bot.load_state()
    jeda = st.get("auto_jeda") or [15, 30]
    return types.SimpleNamespace(
        mode="auto", action=bot._mode_action_want(bot.action_mode()),
        action_mode=bot.action_mode(), max=max_n,
        jeda=(int(jeda[0]), int(jeda[1])),
        tanpa_like=bool(st.get("tanpa_like")),
        tanpa_brutal_awet=not bool(st.get("brutal_awet", True)),
        tanpa_manasin=not bool(st.get("manasin", True)),
        live_settings=True, istirahat_gagal=False)

def run_one_bridge(files_dir):
    """Menu 3 Termux: jalankan 1 tugas (fungsi core sama)."""
    bot = _bind(files_dir); bot._config_cache = None
    bot.STOP_FILE = Path(files_dir) / "stop.flag"
    bot.PAUSE_FILE = Path(files_dir) / "pause.flag"
    try:
        bot.STOP_FILE.unlink()
    except Exception:
        pass
    miss = _missing(bot.load_config())
    if miss:
        return "Kurang: " + "; ".join(miss)
    os.chdir(files_dir)
    rc, txt = _capture(lambda: bot.cmd_run_one_web(_args_for(bot, 1)))
    return f"1 tugas selesai (rc={rc})\n{txt}"

def run_loop_bridge(files_dir, max_n=5):
    """Menu 4 Termux: loop maks 5 tugas."""
    bot = _bind(files_dir); bot._config_cache = None
    bot.STOP_FILE = Path(files_dir) / "stop.flag"
    bot.PAUSE_FILE = Path(files_dir) / "pause.flag"
    try:
        bot.STOP_FILE.unlink()
    except Exception:
        pass
    miss = _missing(bot.load_config())
    if miss:
        return "Kurang: " + "; ".join(miss)
    os.chdir(files_dir)
    n = max(1, min(5, int(max_n or 5)))
    rc, txt = _capture(lambda: bot.cmd_run_loop(_args_for(bot, n)))
    return f"Loop {n} tugas selesai (rc={rc})\n{txt}"

def dry_run_bridge(files_dir):
    """Menu 9 Termux: dry-run, tanpa network aksi."""
    bot = _bind(files_dir); bot._config_cache = None
    rc, txt = _capture(lambda: bot.cmd_dry_run(None))
    return f"Dry-run (rc={rc})\n{txt}"

def logout_bridge(files_dir):
    """Menu 12 Termux: hapus config lokal profil aktif."""
    bot = _bind(files_dir); bot._config_cache = None
    rc, txt = _capture(lambda: bot.cmd_logout())
    bot._config_cache = None
    return txt

def info_akun_bridge(files_dir):
    """Menu 18 Termux: suspend + freeze + budget + tugas max.
    Tanpa prompt RESET interaktif (reset ada di kartu profil)."""
    bot = _bind(files_dir); bot._config_cache = None
    import types
    rc, txt = _capture(lambda: bot.cmd_info_akun(
        types.SimpleNamespace(reset_suspend=False)))
    return txt
