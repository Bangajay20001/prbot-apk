
import os, sys, json, threading, traceback
from pathlib import Path
_stop=False
def setup_config(files_dir, ig_cookie, pr_token, ig_username):
    import prsocial_tumbal as bot
    bot.HERE=Path(files_dir); bot.PROFILES_DIR=Path(files_dir)/"profiles"; bot.ACTIVE_PROFILE_FILE=bot.PROFILES_DIR/"active.txt"
    Path(files_dir).mkdir(parents=True,exist_ok=True)
    cfg={}
    p=Path(files_dir)/"prsocial_config.json"
    if p.exists():
        try: cfg=json.loads(p.read_text())
        except Exception: cfg={}
    if ig_cookie.strip(): cfg["IG_COOKIE"]=ig_cookie.strip()
    if pr_token.strip(): cfg["PR_TOKEN"]=pr_token.strip()
    if ig_username.strip(): cfg["IG_USERNAME"]=ig_username.strip().lstrip("@")
    p.write_text(json.dumps(cfg)); os.chmod(p,0o600)
    return "config tersimpan"
def run_bot(files_dir, jeda_min, jeda_max, mode):
    global _stop; _stop=False
    import prsocial_tumbal as bot
    bot.HERE=Path(files_dir); bot.PROFILES_DIR=Path(files_dir)/"profiles"; bot.ACTIVE_PROFILE_FILE=bot.PROFILES_DIR/"active.txt"
    os.chdir(files_dir)
    class Args: pass
    a=Args(); a.max=0; a.jeda=(int(jeda_min),int(jeda_max)); a.action="all"
    a.tanpa_manasin=False; a.tanpa_brutal_awet=False; a.tanpa_like=False
    a.action_mode=mode
    a.istirahat_gagal=False
    # attribute names used by bot (check both spellings via defaults)
    try:
        return bot.cmd_auto(a)
    except KeyboardInterrupt:
        return 0
    except Exception:
        print(traceback.format_exc(), flush=True); return 1
