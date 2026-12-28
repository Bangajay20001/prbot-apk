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
    if cookie:
        cfg["IG_COOKIE"] = cookie
    if token:
        cfg["PR_TOKEN"] = token
    if _clean(ig_username):
        cfg["IG_USERNAME"] = _clean(ig_username).lstrip("@")
    p.write_text(json.dumps(cfg))
    os.chmod(p, 0o600)
    bot._config_cache = None  # FIX v1.2: jangan baca cache basi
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
        miss.append("Akun IG profil ini SUSPEND (pindah profil sehat)")
    return json.dumps({"missing": miss})

def dashboard_json(files_dir):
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
           "wd_status": "", "pr_enabled": True, "ig_enabled": True}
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
        out["suspended"] = bool(bot._suspended_info())
    except Exception:
        pass
    try:
        ls = bot._ledger_stats()
        tot = ls["sukses"] + ls["gagal"]
        if tot:
            out["sukses_pct"] = round(100 * ls["sukses"] / tot)
    except Exception:
        pass
    if not out["missing"] or (cfg.get("PR_TOKEN") or cfg.get("PR_COOKIE")):
        try:
            pr = bot.PrWeb()
            _, me = pr.me()
            user = me.get("user") or me
            out["balance"] = float(user.get("balance") or 0)
            out["pr_username"] = user.get("username") or ""
            try:
                _, summ = pr.summary()
                out["total_earned"] = bot._total_earned(summ)
            except Exception:
                pass
            stats = bot._today_task_stats(force=True) or {}
            out["paid"] = stats.get("paid")
            out["review"] = stats.get("review")
            out["gagal"] = stats.get("gagal")
            out["total"] = stats.get("total_all", stats.get("total"))
            out["hari_ini"] = stats.get("total")
            out["progress"] = stats.get("progress")
            out["sumber"] = stats.get("sumber") or "server"
            import datetime as _dt
            out["sinkron"] = _dt.datetime.now(
                _dt.timezone(_dt.timedelta(hours=7))).strftime("%H:%M:%S")
            if None not in (out["total"], out["paid"]):
                out["unknown"] = max(0, int(out["total"]) - int(out["paid"])
                    - int(out["review"] or 0) - int(out["gagal"] or 0)
                    - int(out["progress"] or 0))
            out["truncated"] = bool(out["total"] and int(out["total"]) >= 2000)
            if out["paid"] is not None and out["gagal"] is not None:
                _d = int(out["paid"]) + int(out["gagal"])
                if _d:
                    out["sukses_pct"] = round(100 * int(out["paid"]) / _d)
        except SystemExit as e:
            out["error"] = str(e)
        except Exception as e:
            out["error"] = f"cek server gagal: {type(e).__name__}"
    return json.dumps(out)

def run_bot(files_dir, jeda_min, jeda_max, mode,
            brutal=True, tanpa_like=False, manasin=True, auto_wd=True):
    bot = _bind(files_dir)
    bot.STOP_FILE = Path(files_dir) / "stop.flag"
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
                     ("Sehat" if not miss else "Belum setup")})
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
        d = bot._runs_dir(name); d.mkdir(parents=True, exist_ok=True)
        (d/"state.json").write_text(json.dumps(st))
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
        "username": bot.load_config().get("IG_USERNAME",""),
        "has_token": bool(bot.load_config().get("PR_TOKEN") or bot.load_config().get("PR_COOKIE")),
        "has_cookie": bool(bot.load_config().get("IG_COOKIE")),
        "profile": bot.active_profile()})

def save_settings(files_dir, brutal, tanpa_like, manasin, auto_wd,
                  mode, speed, pr_enabled=True, ig_enabled=True):
    bot = _bind(files_dir)
    bot._config_cache = None
    st = bot.load_state()
    st["brutal_awet"] = bool(brutal)
    st["tanpa_like"] = bool(tanpa_like)
    st["manasin"] = bool(manasin)
    st["apk_speed"] = int(speed)
    st["pr_enabled"] = bool(pr_enabled)
    st["ig_enabled"] = bool(ig_enabled)
    bot.save_state(st)
    bot._set_action_mode(mode, st)
    bot._save_wd_config(WD_ENABLED=bool(auto_wd))
    bot._config_cache = None
    return "Pengaturan tersimpan"

def withdraw_info(files_dir):
    bot = _bind(files_dir); bot._config_cache = None
    cfg = bot._wd_config(); addr = cfg.get("address") or ""
    masked = (addr[:6]+"…"+addr[-4:]) if len(addr)>12 else (addr or "alamat tersimpan di pr.social")
    return json.dumps({"method": cfg["method"], "address": masked,
                       "threshold": bot._wd_effective_threshold(cfg, cfg["method"]),
                       "auto_wd": bool(cfg["enabled"])})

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
        # tombol manual = niat eksplisit: aktifkan lalu submit
        # lewat jalur auto-WD yang sama (lock/pending/cooldown aman)
        was = bool(cfg["enabled"])
        bot._save_wd_config(WD_ENABLED=True)
        bot._config_cache = None
        try:
            hasil = bot.maybe_auto_withdraw(pr, bal)
        finally:
            if not was:  # manual tidak menyalakan Auto-WD permanen
                bot._save_wd_config(WD_ENABLED=False)
                bot._config_cache = None
        pesan = {
            "submitted": "Withdraw TERKIRIM, menunggu paid",
            "pending": "WD pending di server, tahan submit baru",
            "below": "Saldo di bawah ambang, belum submit",
            "cooldown": "Cooldown sesudah submit/gagal, coba lagi nanti",
            "blocked": "Diblokir (2FA/email/alamat), selesaikan manual di dashboard pr.social",
            "no_method": "Metode payout belum ada, atur dulu di pr.social",
            "failed": "Submit gagal, cooldown aktif (lihat log)",
            "unknown": "Status submit tidak tahu, tahan anti dobel",
            "off": "Auto-WD mati",
        }.get(hasil, f"Hasil withdraw: {hasil}")
        return pesan
    except SystemExit as e:
        return f"Withdraw gagal: {e}"
    except Exception as e:
        return f"Withdraw gagal: {type(e).__name__}: {e}"
