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
    p = Path(files_dir) / "prsocial_config.json"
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

def validate_config(files_dir):
    bot = _bind(files_dir)
    bot._config_cache = None
    return json.dumps({"missing": _missing(bot.load_config())})

def dashboard_json(files_dir):
    bot = _bind(files_dir)
    bot._config_cache = None
    cfg = bot.load_config()
    out = {"missing": _missing(cfg), "username": cfg.get("IG_USERNAME", ""),
           "balance": None, "wd_target": 0.10, "paid": None,
           "review": None, "gagal": None, "total": None,
           "sukses_pct": None, "budget_follow": None,
           "budget_like": None, "freeze": "", "error": ""}
    try:
        st = bot.load_state()
        bf = bot._action_budget(st, "follow")
        bl = bot._action_budget(st, "like")
        out["budget_follow"] = f"{bf['used']}/{bf['cap']}"
        out["budget_like"] = f"{bl['used']}/{bl['cap']}"
    except Exception:
        pass
    try:
        out["freeze"] = bot._freeze_line()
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
            stats = bot._today_task_stats(force=True) or {}
            out["paid"] = stats.get("paid")
            out["review"] = stats.get("review")
            out["gagal"] = stats.get("gagal")
            out["total"] = stats.get("total_all", stats.get("total"))
        except SystemExit as e:
            out["error"] = str(e)
        except Exception as e:
            out["error"] = f"cek server gagal: {type(e).__name__}"
    return json.dumps(out)

def run_bot(files_dir, jeda_min, jeda_max, mode,
            brutal=True, tanpa_like=False, manasin=True, auto_wd=True):
    bot = _bind(files_dir)
    bot._config_cache = None  # FIX v1.2: baca config fresh tiap START
    miss = _missing(bot.load_config())
    if miss:
        print("ERROR setup belum lengkap: " + "; ".join(miss), flush=True)
        return 2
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
        return bot.cmd_auto(a)
    except KeyboardInterrupt:
        return 0
    except SystemExit as e:
        print(f"ERROR: {e}", flush=True)
        return 2
    except Exception:
        print(traceback.format_exc(), flush=True)
        return 1
