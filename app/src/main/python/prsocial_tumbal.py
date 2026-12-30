#!/usr/bin/env python3
"""pr.social full-API worker untuk akun TUMBAL (bukan akun utama).

Jalur resmi: PR.SOCIAL Public API (https://api.pr.social/api/v1, docs
https://api.pr.social/docs/worker). IG tasks via API dibuka untuk semua
user sejak 2026-12-17. Alur single (metode ZEE yang terbukti aman):
satu tugas per run, jeda panjang antar aksi, berhenti bersih saat
rate-limit / action-block, tidak retry membabi buta.

Kredensial TIDAK ditanam di script ini dan tidak pernah di-log.
Isi sekali lewat mode `setup` (otomatis ditawarkan saat menu/run
pertama): tersimpan di file config lokal `prsocial_config.json` di
samping script (izin 600, masuk .gitignore, JANGAN dibagikan).
Environment variable tetap menang kalau terisi:
  PRSOCIAL_API_TOKEN   token API prsa_... dari Developer area akun tumbal
  IG_USERNAME          username IG tumbal (tanpa @)
  IG_SESSIONID         cookie sessionid IG tumbal (dari sesi login sendiri)
  IG_CSRFTOKEN         cookie csrftoken IG (opsional tapi dianjurkan)
  PRSOCIAL_WEB_TOKEN   (opsional) cookie token web pr.social akun tumbal,
                       hanya untuk mode balance (API publik tidak punya
                       endpoint saldo/withdraw)

Mode:
  setup           isi/ganti kredensial sekali (config lokal, izin 600)
  logout          hapus config lokal
  menu            menu interaktif Termux (setup otomatis kalau kosong)
  health          cek API publik (tanpa token)
  login-check     validasi token API + sesi IG (read-only)
  list-tasks      daftar service IG + order tersedia
  link-account    tautkan IG_USERNAME ke API key (POST /accounts/add)
  accounts        akun terhubung + status confirm/limits IG
  run-one         ambil 1 order -> aksi IG -> verifikasi -> /check
  run-loop        loop berbatas --max N, jeda --jeda MIN-MAX detik
  auto            FULL AUTO loop tanpa batas (STOP berhenti bersih);
                  --max N opsional, --jeda MIN-MAX (default 120-240)
  balance         saldo (butuh PRSOCIAL_WEB_TOKEN; API publik: tidak ada)
  withdraw-check  info minimum/metode/hold; TIDAK submit withdraw
  auto-wd         atur auto-withdraw (metode/alamat/ambang/on-off);
                  --dry-run = tes kering, tidak submit apa pun
  profil          profil multi-akun (list/pilih/tambah nama)
  info-akun       suspend + freeze + tugas max (menu 18)
  dashboard       dashboard LIVE review/cair/sukses (menu 15;
                  --once = tampil sekali, STOP balik menu)
  dry-run         simulasi alur tanpa network aksi & tanpa ambil order

Guardrail (pelajaran 2026-12-15..17, 2 IG mati):
  - 1 tugas per run; jeda antar tugas default 120-240 detik.
    --jeda boleh diturunkan sampai minimum 5 detik (mis. 15-30
    di IP HP sendiri); di bawah 90 script memberi peringatan
    risiko flag/banned naik, tanggung jawab pengguna.
  - Hormati retry_after / flood / empty / account_limit / account_paused.
  - IG challenge / feedback_required / 401 / 403 = STOP total + cooldown
    file, tidak dicoba lagi sampai cooldown lewat / diperiksa manusia.
  - Aksi diverifikasi (following / has_liked) sebelum /check dikirim.
  - Sudah follow/like dari awal = idempoten, tetap /check (bukan gagal).
  - Comment/share tidak dikerjakan (service_not_for_software di API).
  - Proof screenshot tidak dipakai: API resmi verifikasi otomatis
    (like/follow dibayar setelah terlihat, status on_check).
  - Brutal+Awet (default ON, menu 16 / --tanpa-brutal-awet): burst
    8-12 tugas cepat lalu micro-pause 20-45 dtk, jeda lognormal,
    budget follow/like per jam, ramp akun baru, cooldown adaptif
    saat sinyal block, peringatan IP berubah (VPN). Tanpa istirahat
    panjang: total tugas/jam dijaga, pola robot rata yang dibuang.
"""
from __future__ import annotations

import argparse
import contextlib
import getpass
import glob
import hashlib
import json
import math
import random
import subprocess
import os
import re
import shutil
import textwrap
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import weakref
from datetime import datetime, timezone
from pathlib import Path

API_BASE = "https://api.pr.social/api/v1"
WEB_BASE = "https://pr.social"
IG_BASE = "https://www.instagram.com"
IG_APP_ID = "936619743392459"  # web app id publik instagram.com
HERE = Path(__file__).resolve().parent
CONFIG_KEYS = ("PR_TOKEN", "PR_COOKIE", "IG_COOKIE", "IG_USERNAME",
               "WD_ENABLED", "WD_METHOD", "WD_ADDRESS", "WD_THRESHOLD")
PROFILES_DIR = HERE / "profiles"
ACTIVE_PROFILE_FILE = PROFILES_DIR / "active.txt"
DEFAULT_PROFILE = "utama"
STOP_FILE = None  # APK: file flag tombol STOP (None di Termux)
PAUSE_FILE = None  # APK v2.0: pause.flag worker (beda dari STOP)

def _stop_requested() -> bool:
    try:
        return bool(STOP_FILE and Path(STOP_FILE).exists())
    except Exception:
        return False

def _check_stop() -> None:
    if _stop_requested():
        raise KeyboardInterrupt("STOP dari aplikasi")

def _pause_requested() -> bool:
    try:
        return bool(PAUSE_FILE and Path(PAUSE_FILE).exists())
    except Exception:
        return False

def _wait_if_paused() -> None:
    """Pause beneran v2.0: tugas berjalan diselesaikan dulu, lalu
    grind menunggu di sini (service tetap hidup) sampai Resume
    menghapus pause.flag. STOP tetap menang di tengah pause."""
    if not _pause_requested():
        return
    log("worker PAUSE: grind dijeda, service tetap hidup. "
        "Tekan Resume buat lanjut, STOP buat berhenti bersih.")
    while _pause_requested():
        _check_stop()
        time.sleep(2)
    log("worker RESUME: grind lanjut")


def _clean_profile_name(name: str) -> str:
    name = re.sub(r"[^a-z0-9_-]+", "-", str(name or "").strip().lower())
    return name.strip("-_")[:24]


def active_profile() -> str:
    try:
        name = _clean_profile_name(
            ACTIVE_PROFILE_FILE.read_text(encoding="utf-8"))
    except Exception:
        name = ""
    return name or DEFAULT_PROFILE


# v4.0 kunci identitas run: profil aktif dikunci saat run mulai.
# active.txt yang berubah di proses lain TIDAK menggeser
# config/state/ledger/log run yang sedang jalan. switch_profile
# di proses INI (menu, disengaja) melepas kunci.
_RUN_PROFILE: str | None = None


def _effective_profile(profile: str | None = None) -> str:
    if profile:
        return _clean_profile_name(profile) or DEFAULT_PROFILE
    return _RUN_PROFILE or active_profile()


def _lock_run_profile(force: bool = False) -> str:
    global _RUN_PROFILE
    if force or not _RUN_PROFILE:
        _RUN_PROFILE = active_profile()
    return _RUN_PROFILE


@contextlib.contextmanager
def _file_lock(path: Path):
    """Lock file antar-proses best-effort (fcntl/msvcrt opsional).
    Gagal ambil lock = jalan tanpa lock, bukan crash."""
    fh = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fh = open(path, "a+")
        try:
            import fcntl
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        except Exception:
            try:
                import msvcrt
                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_LOCK, 1)
            except Exception:
                pass
    except Exception:
        fh = None
    try:
        yield
    finally:
        if fh is not None:
            try:
                import fcntl
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
            except Exception:
                pass
            try:
                fh.close()
            except Exception:
                pass


def config_file(profile: str | None = None) -> Path:
    profile = _effective_profile(profile)
    if profile == DEFAULT_PROFILE:
        return HERE / "prsocial_config.json"  # config lama, tidak ditimpa
    return PROFILES_DIR / f"{profile}.json"


def _runs_dir(profile: str | None = None) -> Path:
    profile = _effective_profile(profile)
    if profile == DEFAULT_PROFILE:
        return HERE / "runs"
    return HERE / "runs" / profile


def state_file() -> Path:
    return _runs_dir() / "state.json"


def ledger_file() -> Path:
    return _runs_dir() / "ledger.jsonl"


def daily_log_file(day: str | None = None) -> Path:
    day = day or datetime.now().strftime("%Y-%m-%d")
    return _runs_dir() / "logs" / f"{day}.log"


def list_profiles() -> list:
    names = [DEFAULT_PROFILE]
    try:
        for f in sorted(PROFILES_DIR.glob("*.json")):
            n = _clean_profile_name(f.stem)
            if n and n != DEFAULT_PROFILE and n not in names:
                names.append(n)
    except Exception:
        pass
    return names
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")


# ---------- tampilan Termux (warna/banner/kotak/progress) ----------
_USE_COLOR = bool(sys.stdout.isatty() and not os.environ.get("NO_COLOR")
                  and os.environ.get("TERM", "") != "dumb")
_C = {"reset": "\033[0m", "bold": "\033[1m", "dim": "\033[2m",
      "red": "\033[31m", "green": "\033[32m", "yellow": "\033[33m",
      "cyan": "\033[36m", "magenta": "\033[35m"}
_LAST_BALANCE = ""
_LAST_TOTAL_EARNED = None  # float|None, dari summary API terakhir
_LAST_WD_RESULT = ""  # hasil maybe_auto_withdraw terakhir (kode)
_MENU_WD_LAST_CHECK = 0.0  # monotonic, throttle cek WD dari menu
_LEDGER_CACHE = {"mtime": None, "stats": None}
_MENU_STATS_CACHE = {"profile": None, "at": 0.0, "data": None}
_LAST_STATS_DEBUG = ""  # diagnostik bentuk summary/history (tanpa kredensial)


def paint(text: str, *styles: str) -> str:
    if not _USE_COLOR or not styles:
        return text
    return "".join(_C[s] for s in styles) + text + _C["reset"]


def term_cols() -> int:
    """Lebar terminal nyata (layar HP sempit ikut), dibatasi wajar."""
    try:
        return max(28, min(shutil.get_terminal_size((80, 24)).columns, 72))
    except Exception:
        return 44


def _clean(msg: str) -> str:
    """Jaring pengaman: JSON/dict mentah tidak boleh bocor ke layar.
    Detail lengkap tetap tersimpan di ledger/state, bukan di log."""
    msg = str(msg)
    brace = msg.find("{")
    if brace >= 0 and ('"' in msg[brace:] or "'" in msg[brace:]):
        msg = msg[:brace].rstrip(" =:") + " (detail di ledger)"
    msg = re.sub(r"\[[^\[\]]{80,}\]", "(detail di ledger)", msg)
    return " ".join(msg.split())


def _write_daily_log(ts: str, msg: str) -> None:
    """Log harian rapi per profil: runs/[profil/]logs/YYYY-MM-DD.log
    Teks polos tanpa warna, tanpa kredensial (msg sudah _clean)."""
    try:
        f = daily_log_file()
        f.parent.mkdir(parents=True, exist_ok=True)
        with f.open("a", encoding="utf-8") as fh:
            fh.write(f"[{ts}] {msg}\n")
    except Exception:
        pass


def _write_crash(exc: BaseException) -> None:
    """v1.9: traceback penuh ke crash.log, log cuma satu baris."""
    import traceback as _tb
    try:
        f = HERE / "crash.log"
        with f.open("a", encoding="utf-8") as fh:
            fh.write("".join(_tb.format_exception(type(exc), exc, exc.__traceback__)))
            fh.write("\n---\n")
    except Exception:
        pass
    log(f"ERROR tak terduga: {type(exc).__name__}: {exc} "
        f"(detail lengkap di crash.log, ketuk kartu ini)")

def log(msg: str) -> None:
    ts = datetime.now(timezone.utc).astimezone().strftime("%H:%M:%S")
    msg = _clean(msg)
    _write_daily_log(ts, msg)
    low = msg.lower()
    if msg.startswith("==="):
        style = ("magenta", "bold")
        msg = msg.strip("= ").strip()
    elif any(k in low for k in ("gagal", "blocked", "error", "stop",
                                "mati", "belum terverifikasi",
                                "ditolak", "belum tuntas")):
        style = ("red",)
    elif any(k in low for k in ("peringatan", "cooldown", "tunggu",
                                "habis", "istirahat", "backoff",
                                "rate-limit", "jeda", "dibatalkan",
                                "cancel")):
        style = ("yellow",)
    elif any(k in low for k in ("sukses", "terverifikasi", "terkirim",
                                "approved", "hidup", "beres", "ok",
                                "terkonfirmasi", "selesai")):
        style = ("green",)
    else:
        style = ("cyan",)
    width = max(20, term_cols() - 11)  # "[15:30:39] " = 11 kolom
    lines = textwrap.wrap(msg, width=width) or [""]
    print(f"{paint('[' + ts + ']', 'dim')} {paint(lines[0], *style)}",
          flush=True)
    for extra in lines[1:]:
        print(f"{' ' * 11}{paint(extra, *style)}", flush=True)


def box(title: str, lines, title_style=("magenta", "bold")) -> None:
    """Kotak rapi selebar terminal. lines: str atau (teks, style)."""
    cols = term_cols()
    inner = cols - 4  # "| " + teks + " |"
    print(paint("+" + "-" * (cols - 2) + "+", "cyan"))
    if title:
        for t in textwrap.wrap(title, width=inner) or [""]:
            print(paint("| ", "cyan") + paint(t.ljust(inner),
                                              *title_style)
                  + paint(" |", "cyan"))
        print(paint("+" + "-" * (cols - 2) + "+", "cyan"))
    for item in lines:
        text, style = item if isinstance(item, tuple) else (item, ())
        for t in textwrap.wrap(str(text), width=inner) or [""]:
            body = paint(t.ljust(inner), *style) if style \
                else t.ljust(inner)
            print(paint("| ", "cyan") + body + paint(" |", "cyan"))
    print(paint("+" + "-" * (cols - 2) + "+", "cyan"), flush=True)


def banner() -> None:
    cols = term_cols()
    art = [
        r"  ____   ___ _____   ____  ____",
        " | __ ) / _ \\_   _| |  _ \\|  _ \\",
        r" |  _ \| | | || |   | |_) | |_) |",
        r" | |_) | |_| || |   |  __/|  _ <",
        " |____/ \\___/ |_|   |_|   |_| \\_\\",
    ]
    if cols >= 36:
        for line in art:
            print(paint(line[:cols], "magenta", "bold"))
    else:
        print(paint("=== BOT PR ===", "magenta", "bold"))
    for t in textwrap.wrap("pr.social worker akun tumbal "
                           "(versi kita, gratis)", width=cols):
        print(paint(t, "cyan"))
    print(paint("-" * min(cols, 44), "dim"))


def money(v) -> str:
    try:
        return f"${float(v):.4f}"
    except (TypeError, ValueError):
        return "$-"


def result_text(res) -> str:
    """Ringkasan manusia dari respons API, tanpa JSON mentah."""
    if not isinstance(res, dict):
        return "respons tidak dikenal"
    parts = []
    if res.get("ok"):
        parts.append("OK")
    for key in ("status", "code"):
        if res.get(key):
            parts.append(str(res[key]))
    err = res.get("error") or res.get("message")
    if err:
        parts.append(str(err)[:90])
    return " - ".join(parts) if parts else "selesai"


def _period_line(label: str, node) -> str | None:
    if not isinstance(node, dict):
        return None
    count = node.get("count", node.get("tasks", node.get("total")))
    earned = node.get("earned", node.get("amount", node.get("reward")))
    if count is None and earned is None:
        return None
    bits = []
    if count is not None:
        bits.append(f"{count} tugas")
    if earned is not None:
        bits.append(money(earned))
    return f"{label:<12}: " + " - ".join(bits)


def summary_lines(user: dict, summ) -> list:
    """Saldo + earned + tugas per periode, bahasa manusia."""
    lines = []
    if user.get("username"):
        lines.append((f"Akun        : @{user['username']}", ("cyan",)))
    bal = user.get("balance")
    if isinstance(summ, dict) and bal is None:
        bal = summ.get("balance")
    if bal is not None:
        lines.append((f"Saldo       : {money(bal)}",
                      ("green", "bold")))
    if isinstance(summ, dict):
        total = summ.get("earned_total", summ.get("total_earned",
                                                  summ.get("earned")))
        if total is not None:
            lines.append((f"Total earned: {money(total)}", ("green",)))
        periods = summ.get("periods") or {}
        for key, label in (("today", "Hari ini"), ("week", "Minggu ini"),
                           ("month", "Bulan ini")):
            line = _period_line(label, periods.get(key)
                                or summ.get(key))
            if line:
                lines.append((line, ("cyan",)))
        scopes = summ.get("scopes") or {}
        approved = scopes.get("approved", summ.get("approved"))
        if approved is not None:
            lines.append((f"Disetujui   : {approved} tugas",
                          ("green",)))
        _st = _parse_summary_task_stats(summ)
        pending = (_st or {}).get("review")
        if pending is None:
            pending = scopes.get("pending_review",
                                 summ.get("pending_review"))
        if pending:
            lines.append((f"Pending     : {pending} tugas review",
                          ("yellow",)))
    if len(lines) <= 1:
        lines.append(("Detail saldo belum tersedia dari server.",
                      ("yellow",)))
    return lines


def balance_box(user: dict, summ=None, title: str = "SALDO") -> None:
    box(title, summary_lines(user or {}, summ))


# ---------- dashboard live review/cair/sukses (menu 15) ----------
def _fnum(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _total_earned(summ):
    if not isinstance(summ, dict):
        return None
    for k in ("earned_total", "total_earned", "earned"):
        v = _fnum(summ.get(k))
        if v is not None:
            return v
    return None


_LEDGER_OK = ("web_checked", "web_proof_submitted", "checked")
_LEDGER_FAIL = ("web_action_failed", "web_check_unresolved",
                "action_failed", "ig_blocked", "web_ig_blocked",
                "get_order_error", "web_start_failed",
                "web_lookup_429", "web_proof_failed")


def _ledger_stats() -> dict:
    """Ringkas ledger lokal profil aktif (cache per mtime file).

    sukses = api-check queued/approved terkirim (web_checked /
    web_proof_submitted / checked), reward = jumlah reward sukses.
    Ini catatan bot sendiri, bukan angka resmi server."""
    f = ledger_file()
    try:
        mtime = f.stat().st_mtime
    except OSError:
        mtime = None
    if _LEDGER_CACHE.get("key") == (str(f), mtime) and _LEDGER_CACHE["stats"]:
        return _LEDGER_CACHE["stats"]
    st = {"sukses": 0, "gagal": 0, "reward": 0.0,
          "sukses_hari": 0, "gagal_hari": 0, "reward_hari": 0.0,
          "reward_kemarin": 0.0, "sukses_kemarin": 0,
          "total_ditarik": 0.0, "jumlah_wd": 0,
          "wd_terakhir": None}
    _today_d = datetime.now(timezone.utc).astimezone().date()
    today = _today_d.isoformat()
    from datetime import timedelta as _td
    kemarin = (_today_d - _td(days=1)).isoformat()
    try:
        lines = f.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        lines = []
    seen_ok = set()
    for line in lines:
        try:
            e = json.loads(line)
        except Exception:
            continue
        if not isinstance(e, dict):
            continue
        ev = str(e.get("event") or "")
        # ts ledger UTC ISO -> tanggal lokal buat hitung "hari ini"
        hari = ""
        try:
            hari = datetime.fromisoformat(
                str(e.get("ts") or "")).astimezone().date().isoformat()
        except Exception:
            pass
        rew = _fnum(e.get("reward")) or 0.0
        tid = e.get("task_id") or e.get("order_id")
        if ev in _LEDGER_OK and tid is not None:
            if tid in seen_ok:
                continue
            seen_ok.add(tid)
        if ev in _LEDGER_FAIL and tid is not None and tid in seen_ok:
            continue
        if ev in _LEDGER_OK:
            st["sukses"] += 1
            st["reward"] += rew
            if hari == today:
                st["sukses_hari"] += 1
                st["reward_hari"] += rew
            elif hari == kemarin:
                st["sukses_kemarin"] += 1
                st["reward_kemarin"] += rew
        elif ev in _LEDGER_FAIL:
            st["gagal"] += 1
            if hari == today:
                st["gagal_hari"] += 1
        elif ev in ("auto_wd_submitted", "auto_wd_failed",
                    "auto_wd_blocked_2fa"):
            st["wd_terakhir"] = e
            if ev == "auto_wd_submitted":
                # total_ditarik: catatan bot sendiri (estimasi ledger)
                st["total_ditarik"] += _fnum(e.get("amount")) or 0.0
                st["jumlah_wd"] += 1
    _LEDGER_CACHE["key"] = (str(f), mtime)
    _LEDGER_CACHE["mtime"] = mtime
    _LEDGER_CACHE["stats"] = st
    return st


def _pending_estimasi(ledger_reward: float, total_earned):
    """Estimasi pending review $: reward sukses tercatat bot yang
    belum kelihatan cair di total earned server. Bukan angka resmi:
    tugas manual/di luar bot ikut menggeser hitungan ini."""
    if total_earned is None:
        return None
    return max(0.0, float(ledger_reward or 0) - float(total_earned))


def _find_wd_status(obj, depth: int = 0):
    """Cari status WD terakhir di respons summary/me (kalau API
    menyediakannya). Return teks singkat atau None."""
    if depth > 5:
        return None
    if isinstance(obj, dict):
        keys = " ".join(obj.keys()).lower()
        status = obj.get("status") or obj.get("state")
        amount = None
        for k in ("amount", "sum", "value"):
            amount = _fnum(obj.get(k))
            if amount is not None:
                break
        if status and amount is not None and any(
                k in keys for k in ("payout", "withdraw", "wallet")):
            return f"{money(amount)} - {status}"
        for v in obj.values():
            found = _find_wd_status(v, depth + 1)
            if found:
                return found
    elif isinstance(obj, list):
        for v in obj:
            found = _find_wd_status(v, depth + 1)
            if found:
                return found
    return None


def _wd_terakhir_text(summ=None, user=None) -> str:
    api = _find_wd_status(summ) or _find_wd_status(user)
    if api:
        return api + " (dari server)"
    st = load_state()
    pend = st.get("wd_pending")
    if isinstance(pend, dict) and pend.get("amount") is not None:
        return (f"{money(pend['amount'])} terkirim, menunggu "
                f"paid (catatan bot)")
    last = _ledger_stats().get("wd_terakhir")
    if isinstance(last, dict):
        if last.get("event") == "auto_wd_submitted":
            return (f"{money(last.get('amount'))} terkirim "
                    f"(catatan bot)")
        return "percobaan WD terakhir gagal (catatan bot)"
    return "belum ada catatan WD"


def _dashboard_mini_lines() -> list:
    """Ringkasan mini buat statistik sesi Auto: review + cair."""
    ls = _ledger_stats()
    pend = _pending_estimasi(ls["reward"], _LAST_TOTAL_EARNED)
    cair = (money(_LAST_TOTAL_EARNED)
            if _LAST_TOTAL_EARNED is not None else "belum dicek")
    pend_txt = (f"~{money(pend)} (estimasi)"
                if pend is not None else "belum dicek")
    return [
        (f"Review : {pend_txt} pending", ("yellow",)),
        (f"Cair   : {cair} total earned", ("green",)),
    ]


def _fetch_dashboard() -> dict:
    """Ambil saldo + summary (read-only). Error = data kosong +
    pesan, dashboard tetap tampil dari ledger lokal."""
    global _LAST_BALANCE, _LAST_TOTAL_EARNED
    data = {"user": {}, "summ": None, "error": ""}
    try:
        pr = PrWeb()
        _, me = pr.me()
        user = me.get("user") or me
        _, summ = pr.summary()
        data["user"] = user if isinstance(user, dict) else {}
        data["summ"] = summ if isinstance(summ, dict) else None
        _remember_server_task_stats(summ)
        if data["user"].get("balance") is not None:
            _LAST_BALANCE = money(data["user"]["balance"])
        _LAST_TOTAL_EARNED = _total_earned(data["summ"])
    except SystemExit as e:
        data["error"] = str(e)
    except Exception as e:
        data["error"] = f"{type(e).__name__}: {e}"
    data["fetched_at"] = datetime.now(timezone.utc).astimezone()
    return data


# ---------- statistik tugas hari ini (halaman utama) ----------
_PAID_STATUS = {"paid", "approved", "completed", "complete", "done",
                "success", "successful", "credited", "verified",
                "dibayar", "disetujui", "selesai", "berhasil"}
_REVIEW_STATUS = {"pending", "pending_review", "on_check", "in_review",
                  "review", "checking", "submitted", "proof_submitted",
                  "waiting", "waiting_review", "sedang_ditinjau",
                  "ditinjau", "menunggu", "menunggu_review",
                  "moderation", "in_moderation", "on_moderation",
                  "under_review", "awaiting_review", "review_pending",
                  "queued", "in_queue", "processing"}
_GAGAL_STATUS = {"rejected", "failed", "fail", "cancelled", "canceled",
                 "declined", "expired", "error", "invalid",
                 "ditolak", "gagal", "dibatalkan", "kedaluwarsa"}


def _inum(v):
    try:
        if isinstance(v, bool):
            return None
        if isinstance(v, dict):
            for k in ("count", "total", "tasks", "value", "jumlah"):
                n = _inum(v.get(k))
                if n is not None:
                    return n
            return None
        return int(float(str(v).replace(",", "").strip()))
    except Exception:
        return None


def _norm_key(k):
    return str(k).strip().lower().replace(" ", "_").replace("-", "_")


def _dict_nodes(node, depth=0):
    """Semua dict nested (DFS, root dulu), kedalaman dibatasi."""
    if not isinstance(node, dict) or depth > 6:
        return
    yield node
    for v in node.values():
        if isinstance(v, dict):
            yield from _dict_nodes(v, depth + 1)


def _count_from(node, aliases):
    """Cari count dengan prioritas ALIAS di semua node nested.

    Bug lama: alias generik di root (mis. "pending": 0 punya WD)
    menang atas alias spesifik di nested ("scopes.pending_review":
    16) karena pencarian per-node. Sekarang alias spesifik dicari
    di SEMUA node dulu, alias generik terakhir."""
    if not isinstance(node, dict):
        return None
    nodes = [{_norm_key(k): v for k, v in n.items()}
             for n in _dict_nodes(node)]
    for a in aliases:
        for norm in nodes:
            n = _inum(norm.get(a))
            if n is not None:
                return n
    return None

def _unwrap_summary(summ):
    node = summ
    for _ in range(4):
        if not isinstance(node, dict):
            return {}
        nxt = None
        for k in ("data", "summary", "result"):
            if isinstance(node.get(k), dict) and (
                    "periods" in node[k] or "scopes" in node[k]
                    or "today" in node[k] or "earned_total" in node[k]
                    or "hari_ini" in node[k]
                    or "status_counts" in node[k]):
                nxt = node[k]
                break
        if nxt is None:
            return node
        node = nxt
    return node if isinstance(node, dict) else {}


def _parse_summary_task_stats(summ) -> dict | None:
    """Statistik sinkron halaman web /my-tasks dari /tasks/my/summary.

    Endpoint summary terbukti jalan (saldo/earned/hari ini tampil),
    sedangkan history bisa beda bentuk/status sehingga dulu STATUS
    jatuh ke ledger. Kartu web: Hari ini = periods.today.count,
    Sedang ditinjau = scopes.pending_review, Ditolak = rejected,
    Dibayar = approved/paid, Semua tugas = total_all (atau jumlah
    paid+review+gagal+sedang dikerjakan). Parser menerima key
    Inggris/Indonesia dan nesting data/scopes/status_counts."""
    root = _unwrap_summary(summ)
    if not root:
        return None
    periods = root.get("periods") if isinstance(
        root.get("periods"), dict) else {}
    today_node = periods.get("today") or root.get("today") or \
        root.get("hari_ini") or {}
    total = _count_from(today_node, ("count", "tasks", "total",
                                     "jumlah", "completed", "paid",
                                     "dibayar", "approved"))
    if total is None:
        total = _count_from(root, ("today_count", "today_tasks",
                                   "tasks_today", "hari_ini_count"))
    review = _count_from(root, ("pending_review", "in_review",
                                "on_check", "under_review",
                                "awaiting_review", "review_pending",
                                "moderation", "in_moderation",
                                "on_moderation", "review", "checking",
                                "sedang_ditinjau", "ditinjau",
                                "pending_tasks", "tasks_pending",
                                "waiting_review", "pending"))
    gagal = _count_from(root, ("rejected", "ditolak", "failed",
                               "gagal", "declined", "cancelled",
                               "canceled", "dibatalkan"))
    paid = _count_from(root, ("approved", "paid", "dibayar",
                              "disetujui", "completed", "credited"))
    progress = _count_from(root, ("in_progress", "inprogress",
                                  "sedang_dikerjakan", "active",
                                  "started", "ongoing"))
    total_all = _count_from(root, ("total_all", "all_tasks",
                                   "total_tasks", "semua_tugas",
                                   "grand_total", "lifetime_tasks",
                                   "tasks_total", "semua"))
    if total_all is None:
        scopes = root.get("scopes") if isinstance(
            root.get("scopes"), dict) else {}
        total_all = _count_from(scopes, ("total", "all", "count",
                                         "jumlah"))
    if total_all is None and None not in (paid, review):
        total_all = paid + review + (gagal or 0) + (progress or 0)
    # Kartu web: Semua = Dibayar + Ditinjau + Ditolak + Dikerjakan.
    # Kalau review tidak ada/0 tapi sisa hitungan >0, sisanya itu
    # review (kasus nyata: 171 - 155 paid = 16 ditinjau, summary
    # tidak membawa key pending-nya).
    if total_all is not None and paid is not None:
        sisa = total_all - paid - (gagal or 0) - (progress or 0)
        if sisa > 0 and (review is None or review == 0):
            review = sisa
    if total is None and paid is None and review is None:
        return None
    return {"total": total if total is not None else paid,
            "review": review, "gagal": gagal,
            "paid": paid, "progress": progress,
            "total_all": total_all, "sumber": "server"}


def _remember_server_task_stats(summ) -> dict | None:
    """Simpan pengalaman akun dari server ke state profil (buat
    ramp: akun lama jangan dihukum cuma karena cookie/sesi baru)
    + prime cache STATUS supaya tidak fetch dobel."""
    data = _parse_summary_task_stats(summ)
    global _LAST_STATS_DEBUG
    _LAST_STATS_DEBUG = _stats_debug_text(summ)
    if not data:
        return None
    try:
        st = load_state()
        changed = False
        for src, dst in (("total_all", "server_total_tasks"),
                         ("paid", "server_paid_tasks")):
            v = data.get(src)
            if v is not None and int(st.get(dst) or 0) != int(v):
                st[dst] = int(v)
                changed = True
        if changed:
            st["server_stats_at"] = time.time()
            save_state(st)
    except Exception:
        pass
    _MENU_STATS_CACHE.update(profile=active_profile(),
                             at=time.monotonic(), data=data)
    return data


def _extract_history_items(data) -> list:
    """List tugas dari history, rekursif: bentuk bisa list langsung,
    {tasks:[...]}, {data:{items:[...]}}, atau pagination nested."""
    if isinstance(data, list):
        return [x for x in data if isinstance(x, dict)]
    if isinstance(data, dict):
        for k in ("tasks", "items", "history", "data", "results",
                  "records", "my_tasks", "rows"):
            v = data.get(k)
            if isinstance(v, list):
                got = [x for x in v if isinstance(x, dict)]
                if got:
                    return got
            elif isinstance(v, dict):
                got = _extract_history_items(v)
                if got:
                    return got
        # fallback: list dict mana pun yang kelihatan seperti tugas
        for v in data.values():
            if isinstance(v, list) and v and isinstance(v[0], dict) and (
                    "status" in v[0] or "state" in v[0]
                    or "created_at" in v[0]):
                return [x for x in v if isinstance(x, dict)]
            if isinstance(v, dict):
                got = _extract_history_items(v)
                if got:
                    return got
    return []


def _task_local_date(item: dict):
    # tanggal bisa nested di sub-dict (task/assignment/meta)
    nodes = [item] + [item[k] for k in ("task", "assignment", "meta",
                                        "detail")
                      if isinstance(item.get(k), dict)]
    for node in nodes:
        for k in ("created_at", "updated_at", "completed_at",
                  "checked_at", "submitted_at", "date", "ts",
                  "timestamp", "time", "tanggal", "dibuat_pada"):
            v = node.get(k)
            if v is None or v == "":
                continue
            try:
                if isinstance(v, (int, float)) or \
                        str(v).strip().replace(".", "", 1).isdigit():
                    ts = float(v)
                    if ts > 1e12:
                        ts /= 1000.0
                    return datetime.fromtimestamp(
                        ts).astimezone().date()
                return datetime.fromisoformat(
                    str(v).replace("Z", "+00:00")).astimezone().date()
            except Exception:
                continue
    return None


def _task_status_text(item: dict) -> str:
    raw = item.get("status") or item.get("state") or \
        item.get("status_label") or item.get("label") or ""
    if isinstance(raw, dict):
        raw = raw.get("name") or raw.get("label") or \
            raw.get("code") or raw.get("value") or ""
    return str(raw).strip().lower().replace(" ", "_").replace("-", "_")


def _count_history_today(items: list, today=None) -> dict | None:
    """Hitung tugas hari ini dari history server. None kalau tidak
    ada item bertanggal hari ini yang bisa dipastikan."""
    today = today or datetime.now(timezone.utc).astimezone().date()
    out = {"total": 0, "review": 0, "gagal": 0, "paid": 0,
           "total_all": len(items or []), "sumber": "server"}
    seen = set()
    dated = 0
    for item in items or []:
        if _task_local_date(item) != today:
            continue
        dated += 1
        tid = item.get("id") or item.get("task_id") or \
            item.get("order_id") or item.get("assignment_id")
        if tid is not None:
            if tid in seen:
                continue
            seen.add(tid)
        status = _task_status_text(item)
        out["total"] += 1
        if status in _PAID_STATUS:
            out["paid"] += 1
        elif status in _REVIEW_STATUS:
            out["review"] += 1
        elif status in _GAGAL_STATUS:
            out["gagal"] += 1
    return out if dated else None


def _stats_debug_text(summ=None, hist_items=None) -> str:
    """Diagnostik bentuk respons buat dashboard --debug: nama key
    + nilai status saja, TIDAK ada token/cookie/nilai pribadi."""
    bits = []
    if isinstance(summ, dict):
        bits.append("summary keys: " + ",".join(
            sorted(str(k) for k in summ.keys())[:20]))
        for name in ("scopes", "status_counts", "counts", "stats"):
            node = summ.get(name)
            if isinstance(node, dict):
                bits.append(f"{name}: " + ",".join(
                    f"{k}={v}" for k, v in list(node.items())[:12]
                    if isinstance(v, (int, float, str))
                    and len(str(v)) <= 12))
    if hist_items:
        from collections import Counter
        c = Counter(_task_status_text(x) or "?" for x in hist_items)
        bits.append("history status: " + ",".join(
            f"{k}={v}" for k, v in c.most_common(10)))
    return " | ".join(bits)[:300]


def _count_history_review(items: list) -> int:
    """Review dari history SEMUA tanggal (kartu Ditinjau web itu
    total, bukan hari ini), dedupe per id tugas."""
    seen, n = set(), 0
    for item in items or []:
        if _task_status_text(item) not in _REVIEW_STATUS:
            continue
        tid = item.get("id") or item.get("task_id") or \
            item.get("order_id") or item.get("assignment_id")
        if tid is not None:
            if tid in seen:
                continue
            seen.add(tid)
        n += 1
    return n


def _count_history_all(items: list) -> dict:
    """Review/gagal/paid/total dari history SEMUA tanggal, dedupe
    id. Kartu web Ditinjau/Ditolak/Dibayar/Semua itu total akun,
    bukan hari ini. Summary terbukti hanya membawa periods
    (review+paid tampil '-'), jadi angka status wajib dari sini."""
    out = {"review": 0, "gagal": 0, "paid": 0, "progress": 0,
           "total_all": 0}
    seen = set()
    for item in items or []:
        tid = item.get("id") or item.get("task_id") or \
            item.get("order_id") or item.get("assignment_id")
        if tid is not None:
            if tid in seen:
                continue
            seen.add(tid)
        out["total_all"] += 1
        status = _task_status_text(item)
        if status in _PAID_STATUS:
            out["paid"] += 1
        elif status in _REVIEW_STATUS:
            out["review"] += 1
        elif status in _GAGAL_STATUS:
            out["gagal"] += 1
        elif status in ("in_progress", "active", "started",
                        "ongoing", "sedang_dikerjakan"):
            out["progress"] += 1
    return out


def _today_task_stats(force: bool = False) -> dict | None:
    """Total/review/gagal/paid sinkron web /my-tasks buat STATUS.

    Sumber utama /tasks/my/summary (endpoint yang sama dengan
    saldo/earned yang terbukti tampil; kartu Hari ini/Ditinjau/
    Ditolak/Dibayar). History jadi cadangan, ledger lokal hanya
    fallback terakhir berlabel (ledger) kalau server tidak bisa
    dihubungi. Cache 45 detik per profil, dibuang setelah aksi
    menu jalan supaya balik dari Auto/loop/run angkanya refresh."""
    profile = active_profile()
    now = time.monotonic()
    if (not force and _MENU_STATS_CACHE.get("profile") == profile
            and _MENU_STATS_CACHE.get("data") is not None
            and now - float(_MENU_STATS_CACHE.get("at") or 0) < 45):
        return _MENU_STATS_CACHE["data"]
    data = None
    if env("PR_TOKEN") or env("PR_COOKIE"):
        try:
            pr = PrWeb()
            _, summ = pr.summary(timeout=5)
            data = _remember_server_task_stats(summ)
        except Exception:
            data = None
        # Summary hanya periods: review/paid/gagal bisa sama-sama
        # kosong ('-'). Wajib gabung history semua tanggal kalau
        # ada status yang hilang, atau review 0 belum konsisten.
        if data is not None and (
                data.get("review") is None
                or data.get("paid") is None
                or data.get("gagal") is None
                or (data.get("review") == 0
                    and data.get("total_all") is None)):
            try:
                _, hist = pr.history(limit=2000, timeout=8)
                items = _extract_history_items(hist)
                global _LAST_STATS_DEBUG
                _LAST_STATS_DEBUG = _stats_debug_text(summ, items)
                if items:
                    hc = _count_history_all(items)
                    merged = dict(data)
                    for k in ("review", "gagal", "paid",
                              "progress", "total_all"):
                        if merged.get(k) is None or (
                                k == "review"
                                and hc[k] > (merged.get(k) or 0)):
                            merged[k] = hc[k]
                    # total_all history bisa kepotong limit; jangan
                    # turunkan angka server yang lebih besar.
                    if (data.get("total_all") or 0) > hc["total_all"]:
                        merged["total_all"] = data["total_all"]
                    data = merged
            except Exception:
                pass
        if data is None:
            try:
                _, hist = pr.history(limit=2000, timeout=8)
                data = _count_history_today(
                    _extract_history_items(hist))
                if data:
                    try:
                        st = load_state()
                        st["server_total_tasks"] = max(
                            int(st.get("server_total_tasks") or 0),
                            int(data.get("total_all") or 0))
                        save_state(st)
                    except Exception:
                        pass
            except Exception:
                data = None
    if data is None:
        try:
            ls = _ledger_stats()
            data = {"total": ls["sukses_hari"] + ls["gagal_hari"],
                    "review": ls["sukses_hari"],
                    "gagal": ls["gagal_hari"], "paid": None,
                    "sumber": "ledger"}
        except Exception:
            data = None
    _MENU_STATS_CACHE.update(profile=profile, at=now, data=data)
    return data


def _menu_stats_lines(stats) -> list:
    def val(key):
        if not isinstance(stats, dict) or stats.get(key) is None:
            return "-"
        return str(stats[key])
    sumber = ""
    if isinstance(stats, dict) and stats.get("sumber"):
        sumber = f" ({stats['sumber']})"
    return [
        (f"{'Tugas hari ini':<16}: {val('total')}{sumber}",
         ("cyan", "bold")),
        (f"{'Review':<16}: "
         f"{val('review') if not (isinstance(stats, dict) and stats.get('review') is None) else '?'}",
         ("yellow",)),
        (f"{'Gagal':<16}: {val('gagal')}",
         ("red",) if isinstance(stats, dict) and stats.get("gagal")
         else ("cyan",)),
        (f"{'Paid':<16}: {val('paid')}", ("green", "bold")),
    ]


def _dashboard_lines(data: dict, detik_lagi: int | None = None) -> list:
    user = data.get("user") or {}
    summ = data.get("summ")
    ls = _ledger_stats()
    total_earned = _total_earned(summ)
    lines = []
    if user.get("username"):
        lines.append((f"Akun       : @{user['username']} "
                      f"(profil {active_profile()})", ("cyan",)))
    bal = user.get("balance")
    if bal is None and isinstance(summ, dict):
        bal = summ.get("balance")
    lines.append((f"Saldo      : {money(bal) if bal is not None else '-'}",
                  ("green", "bold")))
    lines.append((f"Cair       : "
                  f"{money(total_earned) if total_earned is not None else '-'}"
                  f" total earned (approved)", ("green",)))
    pend_api = None
    approved = None
    if isinstance(summ, dict):
        scopes = summ.get("scopes") or {}
        _st = _parse_summary_task_stats(summ)
        pend_api = (_st or {}).get("review")
        if pend_api is None:
            pend_api = scopes.get("pending_review",
                                  summ.get("pending_review"))
        approved = scopes.get("approved", summ.get("approved"))
    pend_est = _pending_estimasi(ls["reward"], total_earned)
    if pend_api:
        lines.append((f"Review     : {pend_api} tugas pending "
                      f"(dari server)", ("yellow", "bold")))
    if pend_est is not None:
        lines.append((f"Review $   : ~{money(pend_est)} pending "
                      f"(estimasi kasar ledger; tugas manual ikut geser)", ("yellow",)))
    else:
        lines.append(("Review $   : belum bisa diestimasi "
                      "(total earned kosong)", ("yellow",)))
    if approved is not None:
        lines.append((f"Disetujui  : {approved} tugas (server)",
                      ("green",)))
    lines.append((f"Sukses bot : {ls['sukses']} tugas, "
                  f"reward {money(ls['reward'])} (ledger)",
                  ("green",)))
    lines.append((f"Gagal bot  : {ls['gagal']} tugas (ledger)",
                  ("red",) if ls["gagal"] else ("cyan",)))
    lines.append((f"Hari ini   : sukses {ls['sukses_hari']}, "
                  f"gagal {ls['gagal_hari']}, "
                  f"reward {money(ls['reward_hari'])} (ledger)",
                  ("cyan",)))
    if isinstance(summ, dict):
        periods = summ.get("periods") or {}
        for key, label in (("today", "Hari ini"), ("week", "Minggu ini"),
                           ("month", "Bulan ini")):
            line = _period_line(label, periods.get(key) or summ.get(key))
            if line:
                lines.append((line + " (server)", ("cyan",)))
    lines.append((f"WD terakhir: {_wd_terakhir_text(summ, user)}",
                  ("magenta",)))
    fetched = data.get("fetched_at")
    if fetched is not None:
        lines.append((f"Update     : "
                      f"{fetched.strftime('%H:%M:%S')} WIB, "
                      f"cek server tiap 30 detik", ("dim",)))
    if detik_lagi is not None:
        lines.append((f"Refresh    : layar {detik_lagi} detik lagi, "
                      f"STOP balik menu", ("dim",)))
    if data.get("debug") and _LAST_STATS_DEBUG:
        lines.append((f"Debug      : {_LAST_STATS_DEBUG}", ("dim",)))
    if data.get("error"):
        lines.append((f"Server     : cek gagal, tampil ledger saja "
                      f"({str(data['error'])[:60]})", ("red",)))
    return lines


def cmd_dashboard(args=None) -> int:
    """Dashboard LIVE review/cair/sukses (menu 15).

    Redraw layar tiap 5 detik, cek balance/summary server tiap
    30 detik (read-only, tidak ambil tugas). STOP balik menu.
    --once = tampil sekali (buat tes)."""
    once = bool(getattr(args, "once", False)) if args else False
    data = _fetch_dashboard()
    if args and getattr(args, "debug", False):
        data["debug"] = True
        try:
            _today_task_stats(force=True)
        except Exception:
            pass
    if once or not sys.stdout.isatty():
        box("DASHBOARD LIVE", _dashboard_lines(data))
        return 0
    last_fetch = time.monotonic()
    try:
        while True:
            sisa = max(0, 30 - int(time.monotonic() - last_fetch))
            print("\033[H\033[2J", end="")  # bersihkan layar
            banner()
            box("DASHBOARD LIVE", _dashboard_lines(data, sisa))
            for _ in range(5):  # redraw tiap 5 detik
                time.sleep(1)
                if time.monotonic() - last_fetch >= 30:
                    data = _fetch_dashboard()
                    last_fetch = time.monotonic()
                    break
    except KeyboardInterrupt:
        print()
        log("dashboard ditutup, balik menu")
        return 0


class SessionStats:
    """Statistik sesi auto: tugas/jam, sukses%, $/jam, ETA WD."""

    def __init__(self, wd_threshold: float | None = None):
        self.start = time.monotonic()
        self.sukses = 0
        self.gagal = 0
        self.reward = 0.0
        self.balance: float | None = None
        self.wd_threshold = wd_threshold

    def record(self, ok: bool, reward: float = 0.0) -> None:
        if ok:
            self.sukses += 1
            self.reward += float(reward or 0)
        else:
            self.gagal += 1

    def elapsed(self) -> float:
        return max(0.0, time.monotonic() - self.start)

    def lines(self) -> list:
        total = self.sukses + self.gagal
        jam = self.elapsed() / 3600.0
        per_jam = total / jam if jam > 0 else 0.0
        dollar_jam = self.reward / jam if jam > 0 else 0.0
        pct = (100.0 * self.sukses / total) if total else 0.0
        menit = int(self.elapsed() // 60)
        out = [
            (f"Sesi   : {menit // 60}j{menit % 60:02d}m, "
             f"{per_jam:.1f} tugas/jam", ("cyan",)),
            (f"Sukses%: {pct:.0f}% dari {total} tugas", ("green",)),
            (f"Rate   : ${dollar_jam:.4f}/jam (estimasi)",
             ("green",)),
        ]
        if self.wd_threshold:
            if self.balance is None:
                out.append((f"ETA WD : saldo belum dicek "
                            f"(ambang ${self.wd_threshold:.2f})",
                            ("yellow",)))
            elif self.balance >= self.wd_threshold:
                out.append((f"ETA WD : ambang ${self.wd_threshold:.2f} "
                            f"sudah lewat, auto-WD yang kerja",
                            ("green", "bold")))
            elif dollar_jam > 0:
                sisa_jam = (self.wd_threshold - self.balance) / dollar_jam
                out.append((f"ETA WD : ~{sisa_jam:.1f} jam lagi ke "
                            f"${self.wd_threshold:.2f} "
                            f"(saldo ${self.balance:.4f})",
                            ("yellow",)))
            else:
                out.append(("ETA WD : belum ada reward sesi ini",
                            ("yellow",)))
        return out


def stats_box(sukses: int, gagal: int, reward: float,
              saldo: str = "", session: "SessionStats | None" = None) -> None:
    saldo = saldo or _LAST_BALANCE or "-"
    lines = [
        (f"Sukses : {sukses} tugas", ("green",)),
        (f"Gagal  : {gagal} tugas",
         ("red",) if gagal else ("cyan",)),
        (f"Reward : ${reward:.4f} (estimasi)", ("green",)),
        (f"Saldo  : {saldo}", ("yellow",)),
    ]
    if session is not None:
        lines += session.lines()
        lines += _dashboard_mini_lines()
    box("STATISTIK SESI" if session is not None else "STATISTIK", lines)


@contextlib.contextmanager
def spinner(label: str):
    """Spinner hidup di satu baris saat request/aksi berjalan."""
    if not sys.stdout.isatty():
        yield
        return
    label = label[:max(10, term_cols() - 8)]
    stop = threading.Event()

    def spin() -> None:
        frames = "|/-\\"
        i = 0
        while not stop.is_set():
            sys.stdout.write(
                f"\r{paint(frames[i % 4], 'cyan', 'bold')} "
                f"{paint(label, 'cyan')}   ")
            sys.stdout.flush()
            i += 1
            stop.wait(0.12)

    t = threading.Thread(target=spin, daemon=True)
    t.start()
    try:
        yield
    finally:
        stop.set()
        t.join(timeout=1)
        sys.stdout.write("\r" + " " * (term_cols() - 1) + "\r")
        sys.stdout.flush()


_config_cache: dict | None = None
_config_cache_profile: str | None = None
_config_last_status = "belum dicek"
_CRED_KEYS = ("PR_TOKEN", "PR_COOKIE", "IG_COOKIE", "IG_USERNAME")


def _config_backup_file() -> Path:
    return config_file().with_name(config_file().name + ".bak")


def _logout_tombstone_file() -> Path:
    return config_file().with_name(config_file().name + ".logout")


def _read_config_path(path: Path):
    """(data|None, status) ok/missing/empty/corrupt/partial.
    v4.0: dict tanpa kredensial apa pun = partial, BUKAN ok —
    save parsial tidak boleh menimpa .bak berkredensial.
    Nilai tidak pernah dicetak/di-log."""
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None, "missing"
    except Exception:
        return None, "corrupt"
    if not raw.strip():
        return None, "empty"
    try:
        data = json.loads(raw)
    except Exception:
        return None, "corrupt"
    if not isinstance(data, dict) or not data:
        return None, "empty"
    if not any(str(data.get(k) or "").strip() for k in _CRED_KEYS):
        return data, "partial"
    return data, "ok"


def _atomic_write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(
        f".cfg.{os.getpid()}.{random.randrange(1 << 30)}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        tmp.replace(path)
        try:
            os.chmod(path, 0o600)
        except Exception:
            pass
    except Exception:
        try:
            tmp.unlink()
        except Exception:
            pass
        raise


def load_config() -> dict:
    """Config lokal hasil `setup`. Rusak/kosong/hilang + backup
    .bak berkredensial = restore otomatis, KECUALI ada tombstone
    logout (v4.0: logout tidak bangkit dari .bak). Cache berkunci
    profil efektif. Nilai tidak pernah dicetak/di-log."""
    global _config_cache, _config_cache_profile, _config_last_status
    prof = _effective_profile()
    if _config_cache is not None and _config_cache_profile == prof:
        return _config_cache
    data, status = _read_config_path(config_file())
    if status == "ok":
        _config_cache = data
        _config_last_status = "ada"
    elif _logout_tombstone_file().exists():
        _config_cache = {}
        _config_last_status = "belum ada (logout)"
    else:
        bak, bak_status = _read_config_path(_config_backup_file())
        if bak_status == "ok":
            try:
                _atomic_write_json(config_file(), bak)
                _config_cache = dict(bak)
                _config_last_status = (
                    f"dipulihkan dari backup .bak "
                    f"(config {status})")
                print("Config lokal "
                      + ("belum ada" if status == "missing"
                         else "kosong/rusak/parsial")
                      + " — dipulihkan otomatis dari backup "
                        ".bak, tidak perlu setup ulang.")
            except Exception:
                _config_cache = dict(bak)
                _config_last_status = (
                    "backup .bak valid, restore file gagal")
        elif status == "partial":
            # Parsial tanpa kredensial (mis. WD saja): dipakai apa
            # adanya, tapi status jujur parsial, bukan "ada".
            _config_cache = dict(data or {})
            _config_last_status = "parsial tanpa kredensial"
        else:
            _config_cache = {}
            _config_last_status = (
                "belum ada" if status == "missing"
                else f"{status} (backup tidak ada/rusak)")
    _config_cache_profile = prof
    return _config_cache


def config_status_line() -> str:
    load_config()
    bak_ok = _read_config_path(_config_backup_file())[1] == "ok"
    if _config_last_status == "ada":
        return "ADA" + (" (backup .bak ada)" if bak_ok
                        else " (backup .bak belum ada)")
    if _config_last_status.startswith("dipulihkan"):
        return "ADA — " + _config_last_status
    if _config_last_status.startswith("belum ada"):
        return "belum ada (setup menu 11)"
    if _config_last_status.startswith("parsial"):
        return ("PARSIAL tanpa kredensial — setup menu 11 "
                "(backup berkredensial tidak ditimpa)")
    return ("RUSAK/KOSONG — " + _config_last_status
            + "; setup menu 11, jangan timpa sebelum cek")


def save_config_atomic(data: dict) -> None:
    """Tulis config profil efektif atomik + backup .bak (600),
    di bawah lock file antar-proses. Guard anti-timpa-kosong:
    save yang menghilangkan kredensial config/backup valid
    ditolak (termasuk config parsial di atas .bak berkredensial);
    file rusak tanpa backup tidak ditimpa save tanpa kredensial.
    Save sukses = setup baru, tombstone logout dicabut."""
    global _config_cache, _config_cache_profile, _config_last_status
    if not isinstance(data, dict):
        raise ValueError("config harus dict")
    with _file_lock(config_file().with_name(
            config_file().name + ".lock")):
        existing, status = _read_config_path(config_file())
        reference = existing if status == "ok" else None
        if reference is None:
            bak, bak_status = _read_config_path(
                _config_backup_file())
            reference = bak if bak_status == "ok" else None
        if reference:
            hilang = [k for k in _CRED_KEYS
                      if str(reference.get(k) or "").strip()
                      and not str(data.get(k) or "").strip()]
            # PR_TOKEN/PR_COOKIE saling menggantikan.
            if (str(reference.get("PR_TOKEN") or "").strip()
                    or str(reference.get("PR_COOKIE") or "").strip()) and \
                    (str(data.get("PR_TOKEN") or "").strip()
                     or str(data.get("PR_COOKIE") or "").strip()):
                hilang = [k for k in hilang
                          if k not in ("PR_TOKEN", "PR_COOKIE")]
            if hilang:
                raise ValueError(
                    "save config ditolak: menghilangkan "
                    + ", ".join(hilang)
                    + " dari config lengkap (guard anti-timpa-kosong)")
        elif status in ("corrupt", "empty") and not any(
                str(data.get(k) or "").strip() for k in _CRED_KEYS):
            raise ValueError(
                "save config ditolak: config lokal rusak/kosong tanpa "
                "backup, save tanpa kredensial tidak boleh menimpanya")
        _atomic_write_json(config_file(), data)
        _atomic_write_json(_config_backup_file(), data)
        try:
            _logout_tombstone_file().unlink()
        except Exception:
            pass
        _config_cache = dict(data)
        _config_cache_profile = _effective_profile()
        _config_last_status = "ada"


def _fmt_umur(ts) -> str:
    try:
        detik = max(0.0, time.time() - float(ts))
    except Exception:
        return "-"
    if detik < 3600:
        return f"{int(detik // 60)}m"
    if detik < 86400:
        return f"{detik / 3600:.1f}j"
    return f"{detik / 86400:.1f} hari"


def _session_status_line() -> str:
    cfg = load_config()
    saved = cfg.get("IG_COOKIE_SAVED_AT")
    rotated = cfg.get("IG_COOKIE_ROTATED_AT")
    parts = []
    if saved:
        parts.append(f"umur {_fmt_umur(saved)}")
    elif cfg.get("IG_COOKIE"):
        # Config lama (sebelum fitur umur sesi) tidak punya timestamp.
        # Estimasi jujur dari mtime file config — bisa lebih muda dari
        # umur cookie sebenarnya kalau config pernah ditulis ulang
        # (mis. auto-WD), makanya dilabeli ±. Setup/rotasi berikutnya
        # mencatat timestamp asli dan estimasi ini berhenti dipakai.
        try:
            mtime = config_file().stat().st_mtime
        except Exception:
            mtime = None
        if mtime:
            parts.append(f"umur ±{_fmt_umur(mtime)} "
                         f"(dari file config)")
        else:
            parts.append("umur belum tercatat")
    else:
        return "belum ada cookie (setup dulu)"
    parts.append("rotasi terakhir "
                 + (f"{_fmt_umur(rotated)} lalu" if rotated
                    else "belum ada"))
    return ", ".join(parts)


def config_complete() -> bool:
    cfg = load_config()
    has_pr = bool(os.environ.get("PR_TOKEN") or
                  os.environ.get("PR_COOKIE") or
                  cfg.get("PR_TOKEN") or cfg.get("PR_COOKIE"))
    has_ig = bool(os.environ.get("IG_COOKIE") or cfg.get("IG_COOKIE"))
    has_user = bool(os.environ.get("IG_USERNAME") or
                    cfg.get("IG_USERNAME"))
    return has_pr and has_ig and has_user


def env(name: str, required: bool = False) -> str:
    # Environment variable menang; config lokal jadi cadangan.
    v = os.environ.get(name, "").strip()
    if not v:
        v = str(load_config().get(name) or "").strip()
    if required and not v:
        sys.exit(f"ERROR: {name} belum diisi — config lokal "
                 f"{config_status_line()}. Setup menu 11 / "
                 f"`python prsocial_tumbal.py setup`, atau isi "
                 f"environment variable {name}.")
    return v


def _prompt_secret(label: str) -> str:
    import warnings
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            return getpass.getpass(label).strip()
    except Exception:
        return input(label).strip()


def cmd_setup(_args=None) -> int:
    """Setup sekali-jalan: paste kredensial, simpan config lokal 600.

    Kredensial TIDAK ditanam ke script; file config terpisah dan
    jangan dibagikan ke siapa pun."""
    global _config_cache
    print("=== Setup sekali-jalan ===")
    print("Paste kredensial akun TUMBAL. Input token/cookie tersembunyi.")
    print(f"Tersimpan lokal di {config_file().name} (izin 600). "
          "JANGAN share file itu.")
    old = {}
    if config_file().exists():
        try:
            ans = input("Config sudah ada, timpa? [y/N]: ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print()
            return 1
        if ans not in ("y", "yes"):
            print("Setup dibatalkan, config lama tetap.")
            return 0
        old = load_config()
        print("Field yang dikosongkan (Enter) memakai nilai lama.")
    old_token = str(old.get("PR_TOKEN") or old.get("PR_COOKIE") or "").strip()
    old_cookie = str(old.get("IG_COOKIE") or "").strip()
    old_user = str(old.get("IG_USERNAME") or "").strip()
    hint = " [Enter = pakai lama]"
    try:
        pr_token = _prompt_secret(
            "Token pr.social (JWT sesi)" + (hint if old_token else "") + ": ")
        ig_cookie = _prompt_secret(
            "Cookie IG penuh" + (hint if old_cookie else "") + ": ")
        ig_username = input(
            "Username IG tumbal (tanpa @)" + (hint if old_user else "")
            + ": ").strip()
    except (EOFError, KeyboardInterrupt):
        print("\nSetup dibatalkan.")
        return 1
    pr_token = pr_token or old_token
    ig_cookie = ig_cookie or old_cookie
    ig_username = ig_username or old_user
    ig_username = ig_username.lstrip("@").lower()
    if not pr_token or not ig_cookie or not ig_username:
        print("ERROR: token, cookie IG, dan username wajib terisi semua.")
        return 1
    # v3.1: TikTok dihapus total (Ajayy) — kunci TIKTOK_* lama
    # tidak dibawa ke config baru.
    data = {k: v for k, v in old.items() if k.startswith("WD_")}
    data.update({"PR_TOKEN": pr_token, "IG_COOKIE": ig_cookie,
                 "IG_USERNAME": ig_username,
                 "IG_COOKIE_SAVED_AT": time.time()})
    if ig_cookie == old_cookie and old.get("IG_COOKIE_SAVED_AT"):
        data["IG_COOKIE_SAVED_AT"] = old["IG_COOKIE_SAVED_AT"]
        if old.get("IG_COOKIE_ROTATED_AT"):
            data["IG_COOKIE_ROTATED_AT"] = old["IG_COOKIE_ROTATED_AT"]
    save_config_atomic(data)
    if ig_cookie != old_cookie or ig_username != old_user:
        if _clear_suspended():
            print("Tanda suspend profil ini dihapus (akun/cookie "
                  "baru). Tes 1 tugas dulu sebelum Auto.")
    print(f"Beres. Config tersimpan ({config_file().name}, izin 600).")
    print("Tips sesi awet: cookie dari browser yang sama, jangan "
          "logout, jangan pakai cookie yang sama di tempat lain, "
          "IP/VPN jangan loncat-loncat.")
    print("Langsung run: python prsocial_tumbal.py menu")
    return 0


def cmd_logout(_args=None, confirmed: bool = False) -> int:
    """Logout wajib konfirmasi ketik LOGOUT (APK: dialog konfirmasi
    lalu confirmed=True). v4.0 tuntas: config dipindah .bak-logout
    (pulih manual), .bak DIHAPUS, tombstone ditulis supaya
    load_config tidak restore diam-diam sesudah restart."""
    global _config_cache, _config_cache_profile, _config_last_status
    if not config_file().exists() and \
            not _config_backup_file().exists():
        print("Tidak ada config lokal.")
        return 0
    if not confirmed:
        try:
            ans = input("Logout menghapus config + backup profil "
                        "efektif. Ketik LOGOUT buat lanjut: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nLogout dibatalkan, config tetap.")
            return 1
        if ans != "LOGOUT":
            print("Logout dibatalkan, config tetap.")
            return 1
    dest = config_file().with_name(
        config_file().name + ".bak-logout")
    if config_file().exists():
        config_file().replace(dest)
        try:
            os.chmod(dest, 0o600)
        except Exception:
            pass
    try:
        _config_backup_file().unlink()
    except Exception:
        pass
    try:
        fd = os.open(_logout_tombstone_file(),
                     os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        os.write(fd, str(int(time.time())).encode())
        os.close(fd)
    except Exception:
        pass
    _config_cache = {}
    _config_cache_profile = _effective_profile()
    _config_last_status = "belum ada (logout)"
    print(f"Logout tuntas: config dipindah ke {dest.name}, backup "
          ".bak dihapus, tidak akan restore otomatis.")
    return 0


def switch_profile(name: str) -> str:
    """Ganti profil aktif (disengaja, proses ini). Kunci run +
    cache config/WD dilepas; config profil lain tidak ditimpa."""
    global _config_cache, _config_cache_profile, _RUN_PROFILE
    global _LAST_BALANCE, _LAST_TOTAL_EARNED
    global _LAST_WD_RESULT, _MENU_WD_LAST_CHECK
    name = _clean_profile_name(name) or DEFAULT_PROFILE
    PROFILES_DIR.mkdir(parents=True, exist_ok=True)
    ACTIVE_PROFILE_FILE.write_text(name + "\n", encoding="utf-8")
    _RUN_PROFILE = None
    _config_cache = None
    _config_cache_profile = None
    globals()["_config_last_status"] = "belum dicek"
    _LAST_BALANCE = ""
    _LAST_TOTAL_EARNED = None
    _LAST_WD_RESULT = ""
    _MENU_WD_LAST_CHECK = 0.0
    _MENU_STATS_CACHE.update(profile=None, at=0.0, data=None)
    _wd_cache = globals().get("_WD_SERVER_CACHE")
    if isinstance(_wd_cache, dict):
        _wd_cache.update(ts=0.0, saved=None, info=None,
                         entries=[], reachable=False, profile=None)
    return name


def cmd_profil(args=None) -> int:
    """Profil multi-akun: list / pilih / tambah config tumbal."""
    aksi = getattr(args, "aksi", None) if args else None
    nama = getattr(args, "nama", None) if args else None
    if aksi == "pilih" and nama:
        print(f"Profil aktif: {switch_profile(nama)}")
        return 0
    if aksi == "tambah" and nama:
        switch_profile(nama)
        print(f"Profil baru '{active_profile()}' aktif, setup dulu:")
        return cmd_setup()
    # interaktif / list
    aktif = active_profile()
    lines = []
    for n in list_profiles():
        ada = "config ada" if config_file(n).exists() else "belum setup"
        if _suspended_info(_profile_state(n)):
            ada += " [SUSPEND]"
        tanda = " <- aktif" if n == aktif else ""
        lines.append((f"{n}: {ada}{tanda}",
                      ("green", "bold") if n == aktif else ("cyan",)))
    box("PROFIL AKUN TUMBAL", lines)
    if not sys.stdin.isatty():
        return 0
    try:
        pilih = input("Ketik nama profil buat pindah, "
                      "'+nama' buat tambah baru, Enter batal: ").strip()
    except (EOFError, KeyboardInterrupt):
        print()
        return 0
    if not pilih:
        return 0
    if pilih.startswith("+"):
        nama_baru = _clean_profile_name(pilih[1:])
        if not nama_baru:
            print("Nama profil tidak valid.")
            return 1
        switch_profile(nama_baru)
        print(f"Profil baru '{nama_baru}' aktif, setup dulu:")
        return cmd_setup()
    nama_baru = _clean_profile_name(pilih)
    if nama_baru not in list_profiles():
        print(f"Profil '{nama_baru}' belum ada. "
              f"Pakai '+{nama_baru}' buat tambah.")
        return 1
    print(f"Profil aktif: {switch_profile(nama_baru)}")
    return 0


def ensure_setup() -> None:
    """Menu/run pertama tanpa config+env: tawarkan setup sekali."""
    load_config()  # restore .bak otomatis kalau config rusak
    if config_complete() or not sys.stdin.isatty():
        return
    print(f"Config lokal: {config_status_line()}. "
          "Setup sekali dulu (menu 11) biar langsung run.")
    cmd_setup()


# ---------------------------------------------------------------- state
# v3.1 (kasus 2026-12-29): state DIPISAH PER DOMAIN. Dulu satu
# state.json ditulis utuh dari salinan memori (39 titik save) —
# proses lain yang pegang salinan lama bisa menulis balik tanda
# suspend yang barusan di-reset. Sekarang tiap domain file sendiri
# (suspend / cooldown-budget / wd / mode) + lock, dan save hanya
# menerapkan key yang BERUBAH dari baseline load proses ini ke
# isi disk terbaru (merge-on-save): reset domain lain tidak
# ketimpa salinan basi. Migrasi state.json lama sekali jalan,
# config tidak disentuh. TikTok dihapus: key tt_*/tiktok_*/
# platform_mode lama dibuang saat migrasi/save.
_STATE_DOMAINS = ("suspend", "cooldown", "wd", "mode")
_STATE_BASELINES: dict = {}  # id(st) -> (st, baseline load-nya)
_STATE_LOCK = threading.Lock()


def _state_domain(key: str) -> str | None:
    k = str(key or "")
    if k.startswith(("tt_", "tiktok_")) or k == "platform_mode":
        return None  # TikTok dihapus v3.1, jangan disimpan lagi
    if k in ("ig_suspended", "ig_suspended_archive"):
        return "suspend"
    if k.startswith("wd_") or k in ("jumlah_wd", "total_ditarik"):
        return "wd"
    if k in ("action_mode", "tanpa_like", "manasin", "brutal_awet",
             "auto_jeda", "ig_enabled", "pr_enabled", "apk_speed"):
        return "mode"
    return "cooldown"  # budget/cooldown/tempo/stats/tugas aktif


def _domain_file(domain: str, profile: str | None = None) -> Path:
    return _runs_dir(profile) / f"state-{domain}.json"


def _read_json_file(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _read_domain_file(path: Path) -> dict:
    """Baca file domain state. v4.0 rusak TIDAK diam {}: file
    dikarantina .corrupt-<ts>, backup domain .bak dicoba restore,
    log jujur. Domain lain tidak ikut hilang."""
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    except Exception:
        raw = ""
    if raw.strip():
        try:
            data = json.loads(raw)
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    # kosong/rusak/bukan dict
    bak = path.with_name(path.name + ".bak")
    bak_data = None
    try:
        parsed = json.loads(bak.read_text(encoding="utf-8"))
        if isinstance(parsed, dict):
            bak_data = parsed
    except Exception:
        bak_data = None
    quarantine = None
    if path.exists() and raw.strip():
        quarantine = path.with_name(
            f"{path.name}.corrupt-{int(time.time())}")
        try:
            path.replace(quarantine)
        except Exception:
            quarantine = None
    if bak_data is not None:
        try:
            shutil.copyfile(bak, path)
        except Exception:
            pass
        log(f"PERINGATAN state {path.name} rusak/kosong"
            + (f", dikarantina ke {quarantine.name}"
               if quarantine else "")
            + ", dipulihkan dari backup domain .bak")
        return bak_data
    if raw.strip():
        log(f"PERINGATAN state {path.name} rusak"
            + (f", dikarantina ke {quarantine.name}"
               if quarantine else "")
            + ", backup domain tidak ada/rusak — domain ini "
              "mulai kosong, domain lain utuh")
    return {}


def _load_state_disk(profile: str | None = None) -> dict:
    """Baca gabungan domain dari disk (+ migrasi state.json lama
    sekali jalan kalau file domain belum ada)."""
    merged: dict = {}
    ada_domain = False
    for dom in _STATE_DOMAINS:
        f = _domain_file(dom, profile)
        if f.exists():
            ada_domain = True
            merged.update(_read_domain_file(f))
    legacy = _runs_dir(profile) / "state.json"
    if not ada_domain and legacy.exists():
        merged = _read_domain_file(legacy)
        if profile is None or _clean_profile_name(profile) == \
                _effective_profile():
            _write_state_domains(merged, profile)
    return {k: v for k, v in merged.items()
            if _state_domain(k) is not None}


def _write_state_domains(st: dict,
                         profile: str | None = None) -> None:
    by_dom: dict = {d: {} for d in _STATE_DOMAINS}
    for k, v in st.items():
        dom = _state_domain(k)
        if dom:
            by_dom[dom][k] = v
    for dom, data in by_dom.items():
        f = _domain_file(dom, profile)
        f.parent.mkdir(parents=True, exist_ok=True)
        tmp = f.with_name(
            f".state-{dom}.{os.getpid()}."
            f"{random.randrange(1 << 30)}.tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        tmp.replace(f)
        try:  # backup domain buat restore kalau file rusak
            shutil.copyfile(
                f, f.with_name(f.name + ".bak"))
        except Exception:
            pass


class _StateDict(dict):
    """dict state yang bisa di-weakref buat baseline registry."""


def _prune_baselines() -> None:
    for key in [k for k, v in _STATE_BASELINES.items()
                if v[0]() is None]:
        _STATE_BASELINES.pop(key, None)


def _clear_legacy_hourly_cooldown(st: dict) -> bool:
    """v4.3.1 migrasi sekali jalan: cooldown hourly_limit lama
    (handler pra-v4.3 nebak 60 menit) dibersihkan. Cooldown
    risky/IG block-challenge/suspend/getOrder TIDAK disentuh."""
    reason = str(st.get("cooldown_reason") or "")
    low = reason.lower()
    if "hourly limit" not in low and "hourly_limit" not in low:
        return False
    if any(k in low for k in ("ig block", "ig blocked", "challenge",
                              "risky", "contactpoint", "suspend",
                              "getorder")):
        return False
    left = max(0.0, float(st.get("cooldown_until", 0) or 0)
               - time.time())
    st.pop("cooldown_until", None)
    st.pop("cooldown_reason", None)
    _write_state_domains(dict(st))
    log(f"cooldown hourly_limit lama (sisa {int(left)}s) "
        "dibersihkan — handler lama, server cuma jeda 3 detik")
    return True


def load_state() -> dict:
    with _STATE_LOCK:
        st = _StateDict(_load_state_disk())
        _clear_legacy_hourly_cooldown(st)
        # Baseline PER OBJEK, dibersihkan weakref saat objek mati
        # — TIDAK FIFO evict (v4.0: eviction menghidupkan suspend
        # yang sudah di-reset lewat objek basi).
        _prune_baselines()
        _STATE_BASELINES[id(st)] = (
            weakref.ref(st), json.loads(json.dumps(st)),
            _effective_profile())
        return st


def save_state(st: dict) -> None:
    """Simpan per domain di bawah lock antar-proses. Hanya key
    yang berubah dari baseline load objek ini yang diterapkan ke
    disk terbaru profil efektif (terkunci run)."""
    with _STATE_LOCK, _file_lock(_runs_dir() / "state.lock"):
        disk = _load_state_disk()
        entry = _STATE_BASELINES.get(id(st))
        known = bool(entry and entry[0]() is st)
        if known and entry[2] != _effective_profile():
            log("PERINGATAN save_state: baseline profil "
                f"{entry[2]} != profil efektif "
                f"{_effective_profile()}, hanya beda eksplisit "
                "dari disk yang diterapkan")
            known = False
        base = entry[1] if known else dict(disk)
        for k in set(base) | set(st):
            if _state_domain(k) is None:
                continue
            if k in st and st.get(k) != base.get(k):
                disk[k] = st[k]
            elif k not in st and k in base:
                disk.pop(k, None)
        _write_state_domains(disk)
        if isinstance(st, _StateDict):
            _STATE_BASELINES[id(st)] = (
                weakref.ref(st), json.loads(json.dumps(disk)),
                _effective_profile())
        for k in list(st):
            if _state_domain(k) is None or k not in disk:
                st.pop(k, None)
        st.update(disk)
    if "_BA_CACHE" in globals():
        _BA_CACHE["val"] = None  # v4.1 toggle brutal+awet live


def ledger(entry: dict) -> None:
    ledger_file().parent.mkdir(parents=True, exist_ok=True)
    entry = {"ts": datetime.now(timezone.utc).isoformat(), **entry}
    with ledger_file().open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


# ------------------------------------------- suspend + freeze + max
# Kasus nyata 2026-12-27: profil tumbak IG kena suspend, pr.social
# start balas HTTP 402 "could not find your Instagram account".
# Dulu bot cuma log start gagal lalu coba lagi = bakar percobaan.
# Sekarang: tanda suspend dicatat per profil, tugas STOP bersih,
# disarankan pindah profil sehat / appeal. Earnings freeze 24-48j
# diestimasi dari ledger sukses bot (bukan angka resmi server).

def _profile_state(name: str) -> dict:
    return _load_state_disk(name)


def _cookie_fingerprint(cookie: str | None = None) -> str:
    """Sidik cookie IG: hash sessionid (BUKAN nilainya). Tanda
    suspend nempel ke sidik ini — cookie ganti = tanda lama
    tidak lagi ngeblokir. Nilai cookie tidak pernah disimpan."""
    raw = env("IG_COOKIE") if cookie is None else str(cookie or "")
    sid = ""
    m = re.search(r"(?:^|;\s*)sessionid=([^;]+)", raw or "")
    if m:
        sid = urllib.parse.unquote(m.group(1)).strip()
    if not sid:
        sid = env("IG_SESSIONID") if cookie is None else ""
    return hashlib.sha256(sid.encode()).hexdigest()[:16] if sid else ""


def _suspended_raw(st: dict | None = None) -> dict | None:
    st = load_state() if st is None else st
    info = st.get("ig_suspended")
    return info if isinstance(info, dict) and info.get("ts") else None


def _suspended_info(st: dict | None = None) -> dict | None:
    """Tanda suspend yang MASIH BERLAKU buat cookie sekarang.
    Tanda lama tanpa sidik (sebelum v3.1) tetap berlaku sampai
    verifikasi ulang/reset — tidak diam-diam dilepas."""
    info = _suspended_raw(st)
    if not info:
        return None
    sidik = str(info.get("cookie_fp") or "")
    if sidik and _cookie_fingerprint() and \
            sidik != _cookie_fingerprint():
        return None  # cookie berubah: tanda lama jadi arsip
    return info


def _suspend_archive_info(st: dict | None = None) -> dict | None:
    st = load_state() if st is None else st
    info = st.get("ig_suspended_archive")
    if isinstance(info, dict) and info.get("ts"):
        return info
    raw = _suspended_raw(st)
    if raw and not _suspended_info(st):
        return raw  # tanda lama, cookie sudah berubah
    return None


def _archive_suspended(st: dict, why: str) -> bool:
    info = st.pop("ig_suspended", None)
    if not info:
        return False
    if isinstance(info, dict):
        info = {**info, "archived_at": time.time(), "archived_why": why}
        st["ig_suspended_archive"] = info
    save_state(st)
    ledger({"event": "ig_suspended_archived", "detail": why})
    log("tanda suspend lama dilepas jadi arsip: " + why)
    return True


def _mark_suspended(st: dict, reason: str, source: str) -> dict:
    info = {"ts": time.time(), "reason": str(reason)[:300],
            "source": source, "profile": active_profile(),
            "username": env("IG_USERNAME").lstrip("@").lower(),
            "cookie_fp": _cookie_fingerprint()}
    st["ig_suspended"] = info
    save_state(st)
    ledger({"event": "ig_suspended", "detail": info["reason"],
            "source": source})
    return info


def _clear_suspended(st: dict | None = None) -> bool:
    st = load_state() if st is None else st
    if not st.pop("ig_suspended", None):
        return False
    save_state(st)
    ledger({"event": "ig_suspended_cleared"})
    return True


def _suspend_gate(st: dict, pr=None) -> dict | None:
    """Gate tanda suspend v3.1: verifikasi ulang DULU sebelum
    STOP. Return None = boleh jalan (tidak ada tanda / cookie
    berubah / sesi terbukti pulih), dict = masih suspend.
    Sesi sehat + username cocok + pr.social approved = tanda
    bersih sendiri. Bukti tidak cukup = tanda tetap, STOP."""
    raw = _suspended_raw(st)
    if not raw:
        return None
    if not _suspended_info(st):
        _archive_suspended(st, "cookie berubah sesudah tanda dibuat")
        return None
    # Tanda masih berlaku buat cookie ini: tanya IG + pr.social.
    try:
        ig = ig_from_cookie()
        who = _ig_health_gate(ig)
    except Exception:
        return raw  # suspend/mati/block/error: jangan paksa
    want = env("IG_USERNAME").lstrip("@").lower()
    if not who or (want and who != want):
        return raw  # sehat-tidak-tahu / beda akun: belum bukti pulih
    approved = False
    try:
        pr = pr or PrWeb()
        _, soc = pr.socials()
        for a in soc.get("accounts") or []:
            if str(a.get("platform") or "").lower() == "instagram" \
                    and str(a.get("username") or "").lstrip("@") \
                    .lower() == want \
                    and str(a.get("status") or "").lower() == "approved":
                approved = True
    except Exception:
        approved = False
    if not approved:
        return raw
    _archive_suspended(
        st, f"sesi IG @{who} hidup + pr.social approved, "
            f"akun terbukti pulih")
    log(f"IG pulih terverifikasi (@{who} hidup, pr.social "
        f"approved): tanda suspend dibersihkan, lanjut 1 tugas")
    return None


def _healthy_other_profiles() -> list:
    out = []
    for name in list_profiles():
        if name == active_profile():
            continue
        if config_file(name).exists() and \
                not _suspended_info(_profile_state(name)):
            out.append(name)
    return out


def _suspend_suggestion() -> str:
    sehat = _healthy_other_profiles()
    if sehat:
        return (f"pindah profil sehat '{sehat[0]}' lewat menu 13 "
                f"(ketik {sehat[0]}), jangan paksa profil ini")
    return ("belum ada profil sehat lain; appeal di aplikasi IG "
            "atau tambah profil tumbal baru menu 13 '+nama'")


def _is_pr_suspend_signal(status: int, err: str) -> bool:
    """Start ditolak karena IG terhubung tidak ditemukan/diblokir.
    v4.0: "target account blocked" BUKAN suspend profil sendiri."""
    low = str(err or "").lower()
    if "target" in low and "block" in low:
        return False
    if any(k in low for k in ("could not find your instagram",
                              "couldn't find your instagram",
                              "instagram account not found",
                              "your instagram account is disabled",
                              "your instagram account is suspended",
                              "account disabled",
                              "account suspended",
                              "exact username")):
        return True
    return status == 402 and "instagram" in low


_SUSPEND_STRONG = (
    "/accounts/disabled",
    "your account has been disabled",
    "your account has been suspended",
    "we suspended your account",
    "we disabled your account",
    "akun anda telah dinonaktifkan",
    "akun anda telah ditangguhkan",
    "kami menonaktifkan akun anda",
    "kami menonaktifkan akun ini",
    "kami menangguhkan akun anda",
)


def _is_ig_suspend_text(text: str) -> bool:
    """v4.0 bukti KUAT saja: frasa eksplisit akun sendiri.
    Substring disabled/suspended polos (shell/bio/target) tidak
    menandai profil sendiri suspend permanen."""
    low = str(text or "").lower()
    if "target" in low and "block" in low:
        return False
    return any(k in low for k in _SUSPEND_STRONG)


def _is_ig_suspend_data(data: dict, msg: str = "") -> bool:
    """Suspend dari JSON: status/message eksplisit, bukan blob."""
    status_v = str((data or {}).get("status") or "").lower()
    if status_v in ("disabled", "suspended", "account_disabled",
                    "account_suspended"):
        return True
    text = " ".join(str((data or {}).get(k) or "")
                    for k in ("error", "message", "title"))
    return _is_ig_suspend_text(text + " " + str(msg or ""))


def _freeze_estimate(now: float | None = None,
                     entries: list | None = None) -> dict:
    """Estimasi earnings beku dari ledger sukses bot.
    Aturan terverifikasi: earnings API IG dibekukan 24-48 jam,
    hari ini+kemarin UTC belum bisa ditarik. Model konservatif:
    sukses <48j = masih beku, >=48j = siap. Ini estimasi catatan
    bot, BUKAN saldo resmi (review server bisa beda)."""
    now = time.time() if now is None else float(now)
    if entries is None:
        entries = []
        try:
            lines = ledger_file().read_text(
                encoding="utf-8", errors="replace").splitlines()
        except OSError:
            lines = []
        seen = set()
        for line in lines:
            try:
                e = json.loads(line)
            except Exception:
                continue
            if not isinstance(e, dict) or \
                    str(e.get("event") or "") not in \
                    ("web_checked", "web_proof_submitted", "checked"):
                continue
            tid = e.get("task_id") or e.get("order_id")
            if tid is not None:
                if tid in seen:
                    continue
                seen.add(tid)
            try:
                ts = datetime.fromisoformat(
                    str(e.get("ts") or "")).timestamp()
            except Exception:
                continue
            entries.append((ts, float(e.get("reward") or 0)))
    beku = siap = 0.0
    n_beku = n_siap = 0
    next_ready = None
    for ts, rew in entries:
        if now - float(ts) < 48 * 3600:
            beku += float(rew); n_beku += 1
            ready = float(ts) + 48 * 3600
            next_ready = ready if next_ready is None else \
                min(next_ready, ready)
        else:
            siap += float(rew); n_siap += 1
    return {"beku": beku, "siap": siap, "n_beku": n_beku,
            "n_siap": n_siap, "next_ready": next_ready}


def _fmt_wib(ts: float) -> str:
    return datetime.fromtimestamp(
        ts, timezone.utc).astimezone().strftime("%d %b %H:%M")


def _freeze_line() -> str:
    f = _freeze_estimate()
    if not f["n_beku"] and not f["n_siap"]:
        return "belum ada catatan sukses bot"
    line = (f"beku ~${f['beku']:.4f} ({f['n_beku']} tugas <48j), "
            f"siap ~${f['siap']:.4f} ({f['n_siap']} tugas)")
    if f["next_ready"]:
        line += f", berikutnya siap {_fmt_wib(f['next_ready'])}"
    return line + " (estimasi ledger)"


def _wd_ready(balance: float) -> dict:
    """v2.3 WD jujur: siap-WD dari freeze ledger. Kalau ada earnings
    beku, yang boleh disubmit cuma bagian siap (min saldo total),
    bukan saldo total. Ledger kosong/tidak ada beku = siap=saldo."""
    f = _freeze_estimate()
    if f["n_beku"] or f["n_siap"]:
        siap = min(float(balance), float(f["siap"]))
    else:
        siap = float(balance)
    return {"siap": round(siap, 4), "beku": round(float(f["beku"]), 4),
            "next_ready": f["next_ready"],
            "next_ready_wib": (_fmt_wib(f["next_ready"])
                               if f["next_ready"] else "")}


def _wd_record(result: str, detail: str = "",
               retry_at: float | None = None) -> None:
    """Catat status WD terakhir biar UI bisa tampilkan penyebab +
    detail server + jam coba lagi (v2.3, bukan toast generik)."""
    try:
        st = load_state()
        st["wd_last"] = {"result": result, "detail": str(detail)[:500],
                         "ts": time.time(),
                         "retry_at": retry_at}
        if detail and result in ("failed", "blocked", "unknown"):
            st["wd_last_failure"] = str(detail)[:500]
        save_state(st)
    except Exception:
        pass


def _wd_detail() -> dict:
    """Detail WD lokal + status server terakhir yang terdeteksi
    (v2.6). Tidak fetch network di sini (dashboard sering manggil);
    status server diisi _reconcile_wd_server saat cek auto-WD /
    tombol CEK STATUS WD SEKARANG / withdraw_info."""
    st = load_state(); now = time.time()
    last = st.get("wd_last") if isinstance(st.get("wd_last"), dict) else {}
    cool = float(st.get("wd_cooldown_until") or 0)
    pend = st.get("wd_pending") if isinstance(
        st.get("wd_pending"), dict) else None
    unk = st.get("wd_unknown") if isinstance(
        st.get("wd_unknown"), dict) else None
    local = pend or unk
    srv = st.get("wd_server") if isinstance(
        st.get("wd_server"), dict) else {}
    nxt = float(srv.get("next_check_ts") or
                st.get("wd_next_check") or 0)
    submit_ts = float(srv.get("submit_ts") or
                      (local or {}).get("ts") or 0)
    return {
        "blocked": str(st.get("wd_blocked") or ""),
        "cooldown_until": cool if cool > now else 0,
        "cooldown_wib": _fmt_wib(cool) if cool > now else "",
        "cooldown_sisa_mnt": int((cool - now) // 60) if cool > now else 0,
        "pending": bool(pend),
        "unknown": bool(unk),
        "pending_amount": (local or {}).get("amount"),
        "pending_method": str((local or {}).get("method") or ""),
        "last_result": str(last.get("result") or ""),
        "last_detail": str(last.get("detail") or
                           st.get("wd_last_failure") or ""),
        "last_wib": _fmt_wib(float(last["ts"])) if last.get("ts") else "",
        "retry_wib": (_fmt_wib(float(last["retry_at"]))
                      if last.get("retry_at") else
                      (_fmt_wib(cool) if cool > now else "")),
        # v2.6 STATUS WD SERVER
        "server_status": str(srv.get("status") or "BELUM TERDETEKSI"),
        "server_matched": bool(srv.get("matched")),
        "server_amount": srv.get("amount"),
        "server_method": str(srv.get("method") or ""),
        "server_detail": str(srv.get("detail") or ""),
        "server_submit_wib": _fmt_wib(submit_ts) if submit_ts else "",
        "server_checked_wib": (_fmt_wib(float(srv["checked_ts"]))
                               if srv.get("checked_ts") else ""),
        "server_next_check_wib": (_fmt_wib(nxt)
                                  if nxt > now else ""),
        "server_next_check_ts": nxt if nxt > now else 0,
    }


def reset_wd_block() -> str:
    """Reset blokir/cooldown WD dari app (v2.3). Pending TIDAK
    dihapus (anti dobel-submit tetap)."""
    st = load_state()
    had = bool(st.get("wd_blocked") or st.get("wd_cooldown_until")
               or st.get("wd_unknown"))
    st.pop("wd_blocked", None); st.pop("wd_cooldown_until", None)
    st.pop("wd_unknown", None); st.pop("wd_next_check", None)
    st.pop("wd_check_backoff", None)
    pend = st.get("wd_pending") if isinstance(st.get("wd_pending"), dict) else None
    if pend and time.time() - float(pend.get("ts") or 0) > 3600:
        st.pop("wd_pending", None); had = True
    save_state(st)
    _wd_record("reset", "blokir/cooldown direset manual dari app")
    return ("Blokir/cooldown WD direset. Pending lokal >1 jam ikut direset manual; server pending tetap anti dobel saat submit." if had else
            "Tidak ada blokir/cooldown WD aktif.")


def _tugas_max_lines(st: dict | None = None) -> list:
    """Cara kerja tugas max, terverifikasi vs belum diketahui.
    Dipakai menu 18 + info withdraw biar tidak nebak-nebak."""
    st = load_state() if st is None else st
    bf = _action_budget(st, "follow") if "_action_budget" in globals() \
        else {"used": 0, "cap": 65, "reset_in": 0}
    bl = _action_budget(st, "like") if "_action_budget" in globals() \
        else {"used": 0, "cap": 60, "reset_in": 0}
    return [
        "TUGAS MAX cara kerjanya 3 lapis:",
        "1. pr.social (server): pace per jam per akun IG ada "
        "(docs API: jeda antar aksi + angka per jam + cap harian, "
        "setengahnya minggu pertama), tapi angka persisnya belum "
        "terverifikasi. Kalau server nolak hourly limit + "
        "retry_after, bot cooldown sesuai itu, bukan dihajar terus.",
        f"2. Bot Brutal+Awet: budget follow {bf['cap']}/jam "
        f"(budget bot sendiri, keputusan Ajayy 2026-12-28), "
        f"like {bl['cap']}/jam "
        f"(budget bot sendiri; cap like server belum "
        f"terverifikasi). Jendela bergeser 1 jam: reset bukan "
        f"di jam bulat, tapi 1 jam sesudah aksi terlama keluar "
        f"jendela (follow {bf['used']}/{bf['cap']}, reset "
        f"~{int(bf['reset_in'] // 60)} mnt; like "
        f"{bl['used']}/{bl['cap']}, reset "
        f"~{int(bl['reset_in'] // 60)} mnt). Akun/sesi baru "
        f"diramp lebih rendah, berpengalaman full.",
        "3. Instagram: tidak ada angka resmi follow/like per "
        "jam/hari yang dipublikasikan (cuma total following "
        "7.500). Jadi di bawah cap pr.social pun IG bisa "
        "feedback_required/suspend kalau pola terbaca spam; "
        "itu sebabnya budget + burst manusiawi, bukan gas rata "
        "robot tanpa jeda.",
        "Cap harian pr.social jalur cookies: belum "
        "terverifikasi angkanya. Jalur API resmi ada cap per "
        "jam/hari per akun (separuh minggu pertama, dari docs "
        "/accounts/limits) tapi angka persisnya per akun dari "
        "server, bukan konstanta publik.",
        "Praktiknya: Mix follow habis budget -> bot alih like "
        "sementara; dua-duanya habis -> tunggu reset terdekat; "
        "mode Follow/Like only tidak alih aksi, tunggu reset "
        "aksinya sendiri. Multi profil = gantian, bukan "
        "barengan (1 HP 1 IP).",
    ]


def cmd_info_akun(args=None) -> int:
    """Menu 18: status suspend + freeze tracker + tugas max.
    Reset tanda suspend hanya manual sesudah appeal/akun pulih
    (ketik RESET) atau flag --reset-suspend."""
    if getattr(args, "reset_suspend", False):
        print("Tanda suspend dihapus." if _clear_suspended()
              else "Tidak ada tanda suspend.")
        return 0
    info = _suspended_info()
    lines = []
    if info:
        lines.append((f"Akun IG: SUSPEND/diblokir sejak "
                      f"{_fmt_wib(float(info['ts']))} "
                      f"({info.get('source')})", ("red", "bold")))
        lines.append((f"Sebab: {info.get('reason')}", ("red",)))
        lines.append((f"Saran: {_suspend_suggestion()}", ("yellow",)))
        lines.append(("Earnings masa beku berisiko dikembalikan "
                      "kalau suspend permanen; yang sudah WD aman.",
                      ("yellow",)))
    elif _suspend_archive_info():
        _a = _suspend_archive_info()
        lines.append((f"Tanda suspend: arsip lama sejak "
                      f"{_fmt_wib(float(_a['ts']))} "
                      f"(cookie berubah/pulih, tidak ngeblokir)",
                      ("green",)))
    else:
        lines.append(("Akun IG: tidak ada tanda suspend tercatat",
                      ("green",)))
    lines.append((f"Freeze 24-48j: {_freeze_line()}", ("cyan",)))
    lines.append((f"Budget jam ini: {_budget_line(load_state())}",
                  ("cyan",)))
    box("STATUS AKUN + FREEZE", lines)
    for line in _tugas_max_lines():
        log(line)
    if info and sys.stdin.isatty():
        try:
            ans = input("Akun sudah pulih/appeal ACC? Ketik RESET "
                        "buat hapus tanda suspend, Enter batal: ")
        except (EOFError, KeyboardInterrupt):
            print(); return 0
        if ans.strip() == "RESET":
            _clear_suspended()
            print(paint("Tanda suspend dihapus, tes 1 tugas dulu "
                        "menu 3 sebelum Auto.", "green"))
    return 0


def cooldown_left(st: dict) -> float:
    return max(0.0, float(st.get("cooldown_until", 0)) - time.time())


def set_cooldown(st: dict, seconds: float, reason: str) -> None:
    st["cooldown_until"] = time.time() + seconds
    st["cooldown_reason"] = reason
    save_state(st)
    log(f"COOLDOWN {int(seconds)}s: {reason}")


# ---------------------------------------------------------------- http
def _set_cookies(headers) -> list:
    try:
        return list(headers.get_all("Set-Cookie") or []) if headers else []
    except Exception:
        v = headers.get("Set-Cookie") if headers else None
        return [v] if v else []


def _has_real_login_form(raw: str) -> bool:
    """v3.8 form login ASLI: tag <form> action/id login + field
    password. Substring "loginForm"/link /accounts/login di bundle
    shell/404 BUKAN bukti (regresi v3.7: topsearch 404 divonis
    cookie mati padahal menu 1 sesi sehat)."""
    low = str(raw or "").lower()
    if "password" not in low:
        return False
    for form in re.findall(r"<form\b[^>]*>", low):
        if "/accounts/login" in form or "loginform" in form:
            return True
    return False


def _is_risky_contactpoint_path(path: str) -> bool:
    """v3.9 path verifikasi titik kontak/consent IG. HANYA path
    final/redirect yang dipercaya: string-nya di body shell bisa
    cuma rute bundle (pelajaran false-positive loginLink v3.8)."""
    low = str(path or "").lower()
    return ("update_risky_contactpoint" in low
            or "/accounts/consent" in low
            or "contactpoint" in low)


def _html_diag(raw: str, final_url: str = "",
               content_type: str = "", redirects=None) -> dict:
    """v3.7 diagnostik respons non-JSON TANPA HTML mentah/nilai
    rahasia: path final (tanpa query), content-type, panjang,
    marker ada/tidak, rantai redirect (status + path tujuan).
    v3.8 marker login dipisah: loginLink (substring/link, lemah),
    loginForm (form asli + password), loginPath (path final
    /accounts/login, kuat)."""
    low = str(raw or "").lower()
    path = urllib.parse.urlparse(final_url or "").path or "/"
    markers = []
    if "loginform" in low or "/accounts/login" in low:
        markers.append("loginLink")
    if _has_real_login_form(raw):
        markers.append("loginForm")
    if path.startswith("/accounts/login"):
        markers.append("loginPath")
    if "challenge_required" in low or "checkpoint_required" in low \
            or "/challenge/" in path or "/checkpoint/" in path:
        markers.append("challenge")
    # v3.9 risky contactpoint: path final ATAU tujuan redirect.
    if _is_risky_contactpoint_path(path) or any(
            _is_risky_contactpoint_path(
                (r or {}).get("path") if isinstance(r, dict)
                else "")
            for r in (redirects or [])):
        markers.append("riskyContactpoint")
    if "feedback_required" in low \
            or "pleasewaitafewminutes" in low.replace(" ", ""):
        markers.append("feedback")
    if _is_ig_suspend_text(low) or "/accounts/disabled" in path:
        markers.append("suspend")
    if any(k in low for k in ('id="root"', "id='root'",
                              "react-root", 'id="mount',
                              "polaris")):
        markers.append("shell")
    if "dtsg" in low:
        markers.append("dtsg")
    return {"path": path,
            "content_type": str(content_type or "").split(";")[0],
            "len": len(raw or ""), "markers": markers,
            "redirects": list(redirects or [])}


def _diag_text(diag) -> str:
    d = diag if isinstance(diag, dict) else {}
    red = ",".join(f"{r.get('status')}->{r.get('path')}"
                   for r in d.get("redirects") or []) or "-"
    return (f"diag HTML: path={d.get('path') or '/'}, "
            f"ct={d.get('content_type') or '-'}, "
            f"len={d.get('len', 0)}, "
            f"marker=[{','.join(d.get('markers') or []) or '-'}], "
            f"redirect=[{red}]")


class _RecordingRedirectHandler(
        urllib.request.HTTPRedirectHandler):
    """v3.7: redirect dicatat (status + path tujuan, tanpa query),
    tidak ditelan diam-diam oleh urlopen."""

    def __init__(self):
        self.redirects = []

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        self.redirects.append({
            "status": int(code),
            "path": urllib.parse.urlparse(newurl or "").path or "/"})
        return super().redirect_request(req, fp, code, msg,
                                        headers, newurl)


def http_json(method: str, url: str, headers: dict | None = None,
              body: dict | None = None, timeout: int = 30,
              cookie_sink=None) -> tuple[int, dict]:
    data = None
    hdrs = {"User-Agent": UA, "Accept": "application/json"}
    if headers:
        hdrs.update(headers)
    if body is not None:
        if isinstance(body, (str, bytes)):
            # Body form mentah (POST web IG): Content-Type dari caller.
            data = body.encode() if isinstance(body, str) else body
        else:
            data = json.dumps(body).encode()
            hdrs["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    handler = _RecordingRedirectHandler()
    opener = urllib.request.build_opener(handler)
    try:
        with opener.open(req, timeout=timeout) as r:
            if cookie_sink:
                cookie_sink(_set_cookies(r.headers))
            raw = r.read().decode("utf-8", "replace")
            return r.status, _parse(raw, _html_diag(
                raw, r.geturl(),
                r.headers.get("Content-Type") or "",
                handler.redirects))
    except urllib.error.HTTPError as e:
        if cookie_sink:
            cookie_sink(_set_cookies(e.headers))
        raw = e.read().decode("utf-8", "replace")
        out = _parse(raw, _html_diag(
            raw, e.geturl() if hasattr(e, "geturl") else url,
            e.headers.get("Content-Type") or "" if e.headers else "",
            handler.redirects))
        ra = e.headers.get("Retry-After") if e.headers else None
        if ra and "retry_after" not in out:
            try:
                out["retry_after"] = int(ra)
            except ValueError:
                pass
        return e.code, out
    except urllib.error.URLError as e:
        return 0, {"error": "network", "detail": str(e.reason)}


def http_raw(url: str, headers: dict | None = None,
             timeout: int = 30, cookie_sink=None) -> tuple[int, str, str, str]:
    """GET mentah: (status, content_type, final_url, body)."""
    hdrs = {"User-Agent": UA}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, headers=hdrs, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            if cookie_sink:
                cookie_sink(_set_cookies(r.headers))
            return (r.status, r.headers.get("Content-Type") or "",
                    r.geturl(), r.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        if cookie_sink:
            cookie_sink(_set_cookies(e.headers))
        return (e.code, e.headers.get("Content-Type") or "" if e.headers
                else "", url, e.read().decode("utf-8", "replace"))
    except urllib.error.URLError as e:
        return 0, "", url, f"network: {e.reason}"


def _parse(raw: str, diag: dict | None = None) -> dict:
    try:
        v = json.loads(raw)
        return v if isinstance(v, dict) else {"data": v}
    except Exception:
        # v3.7: HTML mentah TIDAK disimpan (bisa memuat token);
        # cukup diagnostik aman _html_diag.
        return {"error": "bad_json_response",
                "diag": diag or _html_diag(raw)}


# ---------- v4.0 vonis respons pr.social ketat ----------
_PR_OK_CODES = {"ok", "success", "successful", "queued",
                "on_check", "approved", "completed", "submitted",
                "created", "pending", "processing"}


def _pr_error_text(res) -> str:
    if not isinstance(res, dict):
        return "respons bukan objek"
    return str(res.get("error") or res.get("message") or "")


def _pr_response_ok(status, res, allow_task: bool = False) -> bool:
    """Sukses HANYA 2xx + ok/success eksplisit true, atau (start)
    payload tugas valid. error/HTML(bad_json)/network(0)/
    success:false TIDAK pernah sukses."""
    try:
        status = int(status)
    except Exception:
        return False
    if not (200 <= status < 300) or not isinstance(res, dict):
        return False
    if res.get("error") or res.get("ok") is False or \
            res.get("success") is False:
        return False
    if res.get("ok") is True or res.get("success") is True:
        return True
    code = str(res.get("code") or res.get("status") or "").lower()
    if code in _PR_OK_CODES:
        return True
    if allow_task:
        task = res.get("task")
        if isinstance(task, dict) and (task.get("id")
                                       or task.get("url")):
            return True
        if res.get("task_id") or res.get("assignment_id"):
            return True
    return False


def _pr_not_active(status, res) -> bool:
    """NOT_ACTIVE: 2xx/404/409 + bukti teks, atau 400 + code
    NOT_ACTIVE eksplisit (bukti live server balas 400)."""
    try:
        status = int(status)
    except Exception:
        return False
    if not isinstance(res, dict):
        return False
    if str(res.get("code") or "").upper() == "NOT_ACTIVE":
        return 200 <= status < 300 or status in (400, 404, 409)
    if not (200 <= status < 300 or status in (404, 409)):
        return False
    return "no active task" in _pr_error_text(res).lower()


class PrSocial:
    """Klien API publik resmi. Error bisnis = {"error": ...} HTTP 200."""

    def __init__(self, token: str):
        if not token.startswith("prsa_"):
            sys.exit("ERROR: PRSOCIAL_API_TOKEN harus diawali prsa_ "
                     "(API key dari Developer area akun tumbal).")
        self.token = token

    def call(self, method: str, path: str, params: dict | None = None,
             body: dict | None = None) -> tuple[int, dict]:
        q = {"api_token": self.token}
        if params:
            q.update(params)
        url = f"{API_BASE}{path}?{urllib.parse.urlencode(q)}"
        return http_json(method, url, body=body)

    def health(self):
        return http_json("GET", f"{API_BASE}/health")

    def services(self):
        return self.call("GET", "/services")

    def ig_services(self, action: str | None = None) -> list[dict]:
        _, data = self.services()
        if "error" in data:
            return []
        out = [s for s in data.get("services", [])
               if s.get("platform") == "instagram"]
        if action:
            out = [s for s in out if s.get("action") == action]
        return sorted(out, key=lambda s: -(s.get("reward") or 0))

    def accounts_add(self, username: str):
        return self.call("POST", "/accounts/add",
                         body={"platform": "instagram",
                               "usernames": [username]})

    def accounts(self):
        return self.call("GET", "/accounts", {"platform": "instagram"})

    def confirm(self, username: str):
        return self.call("GET", "/accounts/confirm",
                         {"usernames": username})

    def limits(self, username: str):
        return self.call("GET", "/accounts/limits",
                         {"usernames": username})

    def get_order(self, service_id: int, username: str):
        return self.call("GET", "/getOrder",
                         {"service_id": service_id,
                          "account_identity": username})

    def check(self, order_id, username: str):
        return self.call("GET", "/check",
                         {"order_id": order_id,
                          "account_identity": username})

    def ignore(self, order_id, username: str):
        return self.call("GET", "/ignore",
                         {"order_id": order_id,
                          "account_identity": username})

    def cancel(self, order_id, username: str):
        return self.call("GET", "/cancel",
                         {"order_id": order_id,
                          "account_identity": username})


# ---------------------------------------------------------------- IG web
class IGBlocked(Exception):
    """Spam/429/feedback_required asli: STOP + cooldown."""


class IGChallenge(Exception):
    """Challenge/checkpoint: STOP, selesaikan manual di aplikasi IG."""


class IGSessionDead(Exception):
    """Cookie mati/login: setup ulang, BUKAN cooldown."""


class IGSuspended(Exception):
    """Akun IG suspend/disabled: STOP profil ini bersih, tandai,
    sarankan pindah profil/appeal. Bukan cooldown, bukan retry."""


class IGEndpointError(Exception):
    """Endpoint balas HTML/error tak dikenal: bukan vonis spam."""


class IGEndpointHtml(IGEndpointError):
    """v3.7: endpoint balas HTML shell/unknown (bukan JSON).
    Outcome endpoint_html: blacklist + rem streak, bukan gagal
    tugas biasa, bukan vonis cookie mati."""


class IGLookupRateLimit(IGEndpointError):
    """429 saat LOOKUP (user_id/profil/media info), bukan saat POST
    aksi. Bukan block akun: jangan cooldown 1 jam, coba jalur lain
    atau tugas berikutnya."""


class IGWeb:
    """Aksi IG akun tumbal sendiri via sesi web (cookie sessionid).

    Bukan bypass: memakai sesi login sah milik sendiri, satu aksi per
    run, jeda panjang. Challenge apa pun = berhenti total.

    Catatan debug 2026-12-26: /api/v1/accounts/current_user/ dan
    /api/v1/friendships/show/ sekarang redirect ke homepage HTML
    (200 text/html) walau sesi hidup, dan web_profile_info bisa 429
    dari IP datacenter. Cek sesi karena itu lewat homepage: HTML
    memuat "username":"<akun>" hanya kalau cookie hidup.
    """

    def __init__(self, username: str, sessionid: str, csrftoken: str = "",
                 full_cookie: str = "", persist: bool = False):
        self.username = username.lstrip("@").lower()
        # Cookie JAR: satu sumber kebenaran. Dulu Set-Cookie dari IG
        # dibuang total -> server rotasi sessionid/csrftoken, bot
        # tetap pakai yang lama, sesi mati tiap beberapa ratus tugas.
        self.jar: dict = {}
        for part in (full_cookie or "").split(";"):
            if "=" in part:
                k, v = part.split("=", 1)
                if k.strip():
                    self.jar[k.strip()] = v.strip()
        if sessionid:
            self.jar.setdefault("sessionid", sessionid)
        if csrftoken:
            self.jar.setdefault("csrftoken", csrftoken)
        self.sessionid = self.jar.get("sessionid", "")
        self.csrftoken = self.jar.get("csrftoken", "")
        self.persist = persist
        self.rotations = 0
        # v3.5: cache token halaman (dtsg/lsd/rollout/hsi) sesi ini.
        # Nilai token TIDAK pernah masuk log/state/disk.
        self._token_cache: dict = {}
        self._token_cache_ts = 0.0
        self._token_missing_until = 0.0
        self._last_final_url = ""
        self._last_page_status = 0
        # v3.7: hitung POST GraphQL berbalas JSON sukses (streak
        # token/endpoint hanya direset sesudah ini naik) + sidik
        # token terakhir (hash, bukan nilai) buat cek retry segar.
        self._graphql_json_ok = 0
        self._last_token_fingerprint = ""

    @property
    def full_cookie(self) -> str:
        return "; ".join(f"{k}={v}" for k, v in self.jar.items())

    @full_cookie.setter
    def full_cookie(self, value: str) -> None:
        self.jar = {}
        for part in (value or "").split(";"):
            if "=" in part:
                k, v = part.split("=", 1)
                if k.strip():
                    self.jar[k.strip()] = v.strip()
        self.sessionid = self.jar.get("sessionid", "")
        self.csrftoken = self.jar.get("csrftoken", "")

    def _absorb_set_cookies(self, set_cookies: list) -> None:
        """Serap Set-Cookie IG: update jar + simpan ke config profil
        aktif (atomik) biar rotasi sessionid/csrftoken tidak hilang.
        Nilai cookie TIDAK pernah di-log, cuma nama yang berubah."""
        changed = []
        for raw in set_cookies or []:
            first, _, attrs = str(raw).partition(";")
            if "=" not in first:
                continue
            name, value = first.split("=", 1)
            name, value = name.strip(), value.strip()
            if not name:
                continue
            low = attrs.lower()
            deleted = (not value or "max-age=0" in low.replace(" ", "")
                       or "expires=thu, 01 jan 1970" in low)
            if deleted:
                if name in self.jar:
                    del self.jar[name]
                    changed.append(name + " (dihapus server)")
                continue
            if self.jar.get(name) != value:
                self.jar[name] = value
                changed.append(name)
        if not changed:
            return
        self.sessionid = self.jar.get("sessionid", "")
        self.csrftoken = self.jar.get("csrftoken", "")
        self.rotations += 1
        if self.persist:
            try:
                data = dict(load_config())
                # Hanya tulis kalau config masih akun yang sama
                # (profil bisa saja sudah ganti di proses lain).
                if str(data.get("IG_USERNAME") or "").lower() \
                        in ("", self.username):
                    data["IG_COOKIE"] = self.full_cookie
                    data["IG_COOKIE_ROTATED_AT"] = time.time()
                    if not data.get("IG_COOKIE_SAVED_AT"):
                        data["IG_COOKIE_SAVED_AT"] = time.time()
                    save_config_atomic(data)
            except Exception as e:
                log(f"simpan rotasi cookie gagal (sesi di memori "
                    f"tetap baru): {type(e).__name__}")
                return
        # rur/cookie teknis lain berotasi TIAP request: simpan
        # diam-diam, log hanya rotasi bermakna (spam log live
        # 2026-12-27: rur tiap request menenggelamkan log aksi).
        meaningful = [c for c in changed
                      if c.split(" ")[0] in ("sessionid", "csrftoken")]
        if meaningful:
            log("sesi IG diperbarui server (" + ", ".join(meaningful)
                + ") tersimpan, sesi lanjut tanpa setup ulang")

    def _ensure_csrf(self) -> None:
        """csrftoken kosong/basi: ambil homepage sekali (Set-Cookie
        diserap jar) persis browser sebelum POST. v3.5: HTML
        homepage tidak dibuang — tokennya jadi cache cadangan."""
        if self.csrftoken:
            return
        try:
            raw = self.open_page(f"{IG_BASE}/")
            self._remember_tokens(self._page_tokens(raw))
        except (IGChallenge, IGSuspended, IGSessionDead):
            raise  # v3.9 risky/challenge jangan ditelan
        except Exception:
            pass

    def _headers(self, write: bool = False,
                 referer: str | None = None,
                 html: bool = False) -> dict:
        # Header Cookie selalu dari jar; X-CSRFToken selalu sama
        # dengan csrftoken di jar (tidak bisa divergen lagi).
        self.sessionid = self.jar.get("sessionid", self.sessionid)
        self.csrftoken = self.jar.get("csrftoken", self.csrftoken)
        cookie = self.full_cookie
        h = {"Cookie": cookie, "User-Agent": UA,
             "Accept-Language": "id-ID,id;q=0.9,en;q=0.8",
             "Referer": referer or f"{IG_BASE}/",
             "sec-ch-ua": '"Chromium";v="131", "Not_A Brand";v="24"',
             "sec-ch-ua-mobile": "?0",
             "sec-ch-ua-platform": '"Windows"',
             "sec-ch-ua-full-version-list": (
                 '"Chromium";v="131.0.6778.86", '
                 '"Not_A Brand";v="24.0.0.0"'),
             "DNT": "1"}
        if html:
            # Navigasi halaman persis browser (buka profil/postingan).
            h.update({
                "Accept": ("text/html,application/xhtml+xml,"
                           "application/xml;q=0.9,image/avif,image/webp,"
                           "*/*;q=0.8"),
                "Upgrade-Insecure-Requests": "1",
                "Sec-Fetch-Dest": "document",
                "Sec-Fetch-Mode": "navigate",
                "Sec-Fetch-Site": "same-origin",
                "Sec-Fetch-User": "?1"})
        else:
            h.update({
                "X-IG-App-ID": IG_APP_ID,
                "X-ASBD-ID": "129477", "X-IG-WWW-Claim": "0",
                "X-Requested-With": "XMLHttpRequest",
                "Accept": "*/*",
                "Sec-Fetch-Dest": "empty", "Sec-Fetch-Mode": "cors",
                "Sec-Fetch-Site": "same-origin"})
        if write:
            h["X-CSRFToken"] = self.csrftoken
            h["Origin"] = IG_BASE
            h["Content-Type"] = "application/x-www-form-urlencoded"
        return h

    def _classify(self, status: int, data: dict, path: str,
                  lookup: bool = False) -> None:
        """v4.0 urutan: network(0) error -> suspend bukti kuat ->
        risky/challenge -> login -> feedback -> 429 lookup.
        Pola please-wait cocok blob tanpa spasi."""
        if status == 0:
            raise IGEndpointError(
                f"network error IG di {path} (status=0, bukan "
                f"sukses, sesi belum tentu mati): "
                f"{_pr_error_text(data)}")
        blob = json.dumps(data).lower().replace(" ", "")
        msg = str(data.get("error") or data.get("message") or "")
        if data.get("error") == "bad_json_response":
            diag = data.get("diag") or {}
            markers = set(diag.get("markers") or [])
            dtxt = _diag_text(diag)
            if "suspend" in markers:
                raise IGSuspended(
                    f"IG akun suspend/disabled (HTML) "
                    f"status={status} di {path}; {dtxt}")
            if "riskyContactpoint" in markers:
                raise IGChallenge(
                    f"IG minta verifikasi titik kontak "
                    f"(update_risky_contactpoint) HTML "
                    f"status={status} di {path}; {dtxt} - "
                    f"selesaikan prompt verifikasi email/nomor "
                    f"di aplikasi IG, jangan setup ulang cookie")
            if "challenge" in markers:
                raise IGChallenge(
                    f"IG challenge/checkpoint HTML status={status} "
                    f"di {path}; {dtxt} - buka aplikasi IG, "
                    f"selesaikan verifikasi manual")
            # Vonis mati HANYA bukti kuat: 401, path final login,
            # form login asli di homepage (v3.8, jangan regresi).
            if status == 401 or "loginPath" in markers or (
                    "loginForm" in markers and not lookup
                    and path.split("?")[0] in ("/", "")):
                raise IGSessionDead(
                    f"cookie IG mati/login HTML status={status} "
                    f"di {path}; {dtxt} - ambil cookie baru lalu "
                    f"menu Setup")
            if "feedback" in markers:
                raise IGBlocked(
                    f"IG spam/feedback HTML status={status} "
                    f"di {path}; {dtxt}")
            if status == 429:
                if lookup:
                    raise IGLookupRateLimit(
                        f"IG lookup 429 HTML di {path} "
                        f"(bukan block aksi, tanpa cooldown "
                        f"akun); {dtxt}")
                raise IGBlocked(
                    f"IG spam/rate-limit HTML status={status} "
                    f"di {path}; {dtxt}")
            raise IGEndpointHtml(
                f"endpoint_html {path} balas HTML bukan JSON "
                f"(status={status}); {dtxt}; sesi belum tentu "
                f"mati, jangan setup ulang cookie sebelum "
                f"diagnostik ini dibaca")
        if _is_ig_suspend_data(data, msg):
            raise IGSuspended(f"IG akun suspend/disabled "
                              f"status={status} {msg}")
        if any(k in blob for k in ("update_risky_contactpoint",
                                   "risky_contactpoint",
                                   "consent_required")):
            raise IGChallenge(
                f"IG minta verifikasi titik kontak/consent "
                f"status={status} di {path} {msg} - selesaikan "
                f"prompt verifikasi email/nomor di aplikasi IG, "
                f"jangan setup ulang cookie")
        if any(k in blob for k in ("challenge_required",
                                   "checkpoint_required")):
            raise IGChallenge(f"IG challenge/checkpoint status={status} "
                              f"{msg} - buka aplikasi IG, selesaikan "
                              f"verifikasi manual")
        if status == 401 or "login_required" in blob:
            raise IGSessionDead(
                f"cookie IG mati/login_required status={status} - "
                f"ambil cookie baru lalu menu Setup")
        if any(k in blob for k in ("feedback_required",
                                   "pleasewaitafewminutes")) \
                or data.get("spam") is True:
            raise IGBlocked(f"IG spam/feedback status={status} {msg}")
        if status == 429:
            if lookup:
                raise IGLookupRateLimit(
                    f"IG lookup 429 di {path} (bukan block aksi, "
                    f"tanpa cooldown)")
            raise IGBlocked(f"IG spam/rate-limit status={status} {msg}")
        if "csrf" in blob and status in (400, 403):
            raise IGEndpointError(
                f"csrftoken basi status={status} di {path} "
                f"(refresh sesi lalu retry, bukan cookie mati)")
        if status == 403:
            raise IGBlocked(f"IG 403 di {path}: {msg} "
                            f"(cooldown, bukan vonis cookie mati)")
        if status >= 400:
            raise IGEndpointError(f"IG HTTP {status} di {path}: {msg}")

    def _call(self, method: str, path: str, write: bool = False,
              referer: str | None = None, lookup: bool = False):
        if write:
            self._ensure_csrf()
        for attempt in (0, 1):
            status, data = http_json(
                method, f"{IG_BASE}{path}",
                headers=self._headers(write, referer=referer),
                # POST web IG = form kosong, BUKAN JSON.
                body="" if write else None,
                cookie_sink=self._absorb_set_cookies)
            try:
                self._classify(status, data, path, lookup=lookup)
                return status, data
            except IGEndpointError as e:
                if attempt == 0 and "csrftoken basi" in str(e):
                    self.csrftoken = ""
                    self.jar.pop("csrftoken", None)
                    self._ensure_csrf()
                    continue
                raise

    def open_page(self, url: str) -> str:
        """GET halaman (profil/postingan) persis navigasi browser.
        Return HTML; 429 di sini = lookup rate-limit, bukan block."""
        status, _ct, final, raw = http_raw(
            url, headers=self._headers(html=True),
            cookie_sink=self._absorb_set_cookies)
        # v3.5 diagnostik: status + URL final disimpan buat
        # _page_diag (path saja yang di-log, tanpa query/nilai).
        self._last_page_status = status
        self._last_final_url = final or url
        if status == 0:
            raise IGEndpointError(
                f"network error buka halaman IG {url} "
                f"(status=0, bukan HTML sukses)")
        if "/accounts/disabled" in final or \
                _is_ig_suspend_text(raw[:4000]):
            raise IGSuspended("IG redirect/halaman akun "
                              "suspend/disabled")
        if _is_risky_contactpoint_path(
                urllib.parse.urlparse(final or "").path):
            raise IGChallenge(
                "IG redirect ke verifikasi titik kontak "
                "(update_risky_contactpoint) - selesaikan prompt "
                "verifikasi email/nomor di aplikasi IG, jangan "
                "setup ulang cookie")
        if "/challenge/" in final or "/checkpoint/" in final:
            raise IGChallenge("IG redirect ke challenge/checkpoint - "
                              "selesaikan verifikasi manual di aplikasi")
        if "/accounts/login" in final:
            raise IGSessionDead("IG redirect ke login - cookie mati, "
                                "ambil cookie baru lalu menu Setup")
        _low = str(raw or "").lower()
        if "feedback_required" in _low or \
                "pleasewaitafewminutes" in _low.replace(" ", ""):
            raise IGBlocked(
                f"IG spam/feedback halaman status={status} di {url}")
        if status == 429:
            raise IGLookupRateLimit(
                f"IG halaman 429 di {url} (lookup, tanpa cooldown)")
        if status == 401:
            raise IGSessionDead("IG halaman 401 login_required - "
                                "cookie mati, ambil cookie baru "
                                "lalu menu Setup")
        if status == 403:
            raise IGBlocked(f"IG halaman 403 di {url} (cooldown, "
                            f"bukan vonis cookie mati)")
        if status >= 400:
            raise IGEndpointError(f"IG halaman HTTP {status} di {url} "
                                  f"(sesi belum tentu mati)")
        return raw

    @staticmethod
    def _decode_ig_html(raw: str) -> str:
        r"""Normalisasi escape JSON di HTML IG (\u0022, \/, \")
        supaya pola username ketemu di varian _sharedData/config."""
        out = raw or ""
        for a, b in (("\\u0022", '"'), ("\\u0027", "'"),
                     ("\\u003c", "<"), ("\\u003e", ">"),
                     ("\\u0026", "&"), ("\\x22", '"'),
                     ("\\x27", "'"), ("\\/", "/"), ('\\"', '"')):
            out = out.replace(a, b)
        return out

    def _extract_viewer_username(self, raw: str) -> str:
        """Username viewer dari homepage, banyak pola. Urutan:
        cocok username config (paling aman) -> konteks viewer/
        current_user -> link profil sendiri. Username generik
        pertama TIDAK dipercaya kalau beda dari config: itu bisa
        akun saran, dulu bikin vonis salah. '' = tidak ketemu."""
        html = self._decode_ig_html(raw)
        me = re.escape(self.username)
        pats_me = (
            r'"username"\s*:\s*"' + me + r'"',
            r"'username'\s*:\s*'" + me + r"'",
            r'href="/' + me + r'/"',
            r'"/' + me + r'/"',
            r'>@' + me + r'<',
        )
        for pat in pats_me:
            if re.search(pat, html, re.I):
                return self.username
        # Konteks viewer: username di dekat kunci viewer/current.
        for m in re.finditer(
                r'"(?:viewer|current_user|viewer_username|'
                r'logged_in_user)"', html):
            seg = html[m.start():m.start() + 600]
            mm = re.search(r'"username"\s*:\s*"([A-Za-z0-9._]+)"',
                           seg)
            if mm:
                return mm.group(1).lower()
            mm = re.search(r'"([A-Za-z0-9._]{2,30})"', seg[20:])
            if mm and "viewer_username" in seg[:30]:
                return mm.group(1).lower()
        return ""

    def current_user(self) -> dict:
        """Cek sesi lewat homepage SEKALI. Return dict
        {username, status: ok|unknown, source}.
        KRITIS (bug 2026-12-27): homepage 200 + tidak ada tanda
        login + username tidak ketemu = SEHAT-TIDAK-TAHU, tugas
        LANJUT. Dulu ini raise endpoint error berulang dan
        ngeblokir grind padahal pembatasan sesi sudah lepas.
        Vonis mati HANYA redirect/form login/401; challenge dan
        403/429 tetap exception masing-masing."""
        status, _ct, final, raw = http_raw(
            f"{IG_BASE}/", headers=self._headers(),
            cookie_sink=self._absorb_set_cookies)
        if "/accounts/disabled" in final or \
                _is_ig_suspend_text(raw[:4000]):
            raise IGSuspended("IG redirect/halaman akun "
                              "suspend/disabled")
        if _is_risky_contactpoint_path(
                urllib.parse.urlparse(final or "").path):
            raise IGChallenge(
                "IG redirect ke verifikasi titik kontak "
                "(update_risky_contactpoint) - selesaikan prompt "
                "verifikasi email/nomor di aplikasi IG, jangan "
                "setup ulang cookie")
        if "/challenge/" in final or "/checkpoint/" in final:
            raise IGChallenge("IG redirect ke challenge/checkpoint - "
                              "selesaikan verifikasi manual di aplikasi")
        if "/accounts/login" in final:
            raise IGSessionDead("IG redirect ke login - cookie mati, "
                                "ambil cookie baru lalu menu Setup")
        if status == 429:
            raise IGBlocked("IG homepage 429 rate-limit")
        if status == 401:
            raise IGSessionDead("IG homepage 401 - cookie mati, "
                                "ambil cookie baru lalu menu Setup")
        if status == 403:
            raise IGBlocked("IG homepage 403 (cooldown, bukan "
                            "vonis cookie mati)")
        if status == 0 or status >= 500:
            raise IGEndpointError(
                f"IG homepage HTTP {status} (network/server, "
                f"sesi belum tentu mati)")
        html = self._decode_ig_html(raw)
        who = self._extract_viewer_username(raw)
        if who:
            return {"username": who, "status": "ok",
                    "source": "homepage"}
        # v3.8 substring loginForm/link login saja TIDAK cukup;
        # hanya form login asli (action login + password).
        if _has_real_login_form(html):
            raise IGSessionDead(
                "homepage IG menampilkan form login - cookie mati, "
                "ambil cookie baru lalu menu Setup")
        # Fallback ringan: halaman profil sendiri. Marker login
        # (edit profil/is_viewer) = sehat; profil publik tanpa
        # marker tetap tidak-tahu, BUKAN mati.
        try:
            prof = self._decode_ig_html(
                self.open_page(f"{IG_BASE}/{self.username}/"))
            if ("/accounts/edit" in prof or '"is_viewer":true' in prof
                    or '"is_viewer": true' in prof
                    or "editProfile" in prof):
                return {"username": self.username, "status": "ok",
                        "source": "profil"}
        except (IGSessionDead, IGChallenge, IGSuspended):
            raise
        except Exception:
            pass  # 429/403/endpoint di fallback: tetap tidak-tahu
        return {"username": "", "status": "unknown",
                "source": "homepage-200-tanpa-username",
                "ds_user_id": bool(self.jar.get("ds_user_id"))}

    _uid_cache: dict = {}
    _last_web_profile_info: float = 0.0
    WEB_PROFILE_MIN_INTERVAL = 45.0
    # Cooldown PER ENDPOINT lookup (bukan follow keseluruhan):
    # web_profile_info 429 != search/topsearch/HTML ikut mati.
    # Ajayy 2026-12-27: "rate limit mah jeda, follow kan gabisa
    # follow" - yang jeda endpoint-nya, follow tetap jalan lewat
    # jalur resolusi lain.
    _endpoint_cooldown: dict = {}
    _endpoint_last: dict = {}
    ENDPOINT_MIN_INTERVAL = {"search": 20.0, "topsearch": 20.0,
                             "web_profile_info": 45.0}
    ENDPOINT_429_COOLDOWN = 180.0

    def _endpoint_ready(self, name: str) -> bool:
        now = time.time()
        if now < self._endpoint_cooldown.get(name, 0):
            return False
        return now - self._endpoint_last.get(name, 0) >= \
            self.ENDPOINT_MIN_INTERVAL.get(name, 0)

    def _endpoint_mark(self, name: str, rate_limited: bool) -> None:
        self._endpoint_last[name] = time.time()
        if rate_limited:
            self._endpoint_cooldown[name] = \
                time.time() + self.ENDPOINT_429_COOLDOWN

    def _uid_cache_file(self):
        return _runs_dir() / "user_id_cache.json"

    _UID_TTL = 7 * 86400

    def _uid_cached(self, username: str):
        key = username.lower()
        now = time.time()
        ent = self._uid_cache.get(key)
        if ent is not None:
            uid, ts = ent if isinstance(ent, tuple) else (ent, now)
            if str(uid).isdigit() and now - float(ts or 0) < \
                    self._UID_TTL:
                return str(uid)
            self._uid_cache.pop(key, None)
            return None
        try:
            data = json.loads(
                self._uid_cache_file().read_text(encoding="utf-8"))
            if isinstance(data, dict):
                for k, v in data.items():
                    if isinstance(v, dict):  # format baru {uid,ts}
                        uid = str(v.get("uid") or "")
                        ts = float(v.get("ts") or 0)
                    else:  # format lama "user": "123" tetap terbaca
                        uid, ts = str(v), now
                    if uid.isdigit() and now - ts < self._UID_TTL:
                        self._uid_cache[str(k).lower()] = (uid, ts)
        except Exception:
            pass
        ent = self._uid_cache.get(key)
        return ent[0] if ent else None

    def _uid_remember(self, username: str, uid: str) -> None:
        if not str(uid).isdigit():
            return
        self._uid_cache[username.lower()] = (str(uid), time.time())
        try:
            f = self._uid_cache_file()
            f.parent.mkdir(parents=True, exist_ok=True)
            data = {}
            for k, v in list(self._uid_cache.items())[-500:]:
                u, ts = v if isinstance(v, tuple) else (v, time.time())
                data[k] = {"uid": str(u), "ts": float(ts)}
            f.write_text(json.dumps(data), encoding="utf-8")
        except Exception:
            pass

    def user_id(self, username: str,
                profile_html: str | None = None) -> str:
        """Resolusi user_id berantai, TANPA bergantung satu endpoint:
        cache -> HTML profil (pola dalam) -> search -> topsearch ->
        web_profile_info. Endpoint yang 429 di-cooldown SENDIRI
        (per endpoint), jalur berikutnya tetap dicoba di tugas yang
        sama - follow tidak ikut berhenti gara-gara satu endpoint
        rate-limit (keluhan Ajayy 2026-12-27). IGLookupRateLimit
        hanya dilempar kalau SEMUA jalur gagal karena 429/throttle;
        pemanggil lalu coba kandidat berikutnya dulu, backoff
        follow total hanya kalau semua kandidat gagal beruntun."""
        cached = self._uid_cached(username)
        if cached:
            return cached
        viewer = str(self.jar.get("ds_user_id") or "")
        errors = []
        rate_limited = 0
        json_empty = 0        # v3.9 jalur JSON kosong beneran
        endpoint_html = 0     # v3.9 jalur HTML/restricted
        raw = profile_html
        if raw is None:
            try:
                raw = self.open_page(f"{IG_BASE}/{username}/")
            except IGLookupRateLimit as e:
                rate_limited += 1
                errors.append(f"halaman profil: {e}")
                raw = ""
        uid = self._uid_near_username(raw, username) or \
            self._uid_deep_html(raw, username)
        if uid and uid != viewer:
            self._uid_remember(username, uid)
            return uid
        for name, fn in (("search", self._uid_via_search),
                         ("topsearch", self._uid_via_topsearch),
                         ("web_profile_info",
                          self._uid_via_web_profile_info)):
            if not self._endpoint_ready(name):
                rate_limited += 1
                errors.append(f"{name}: cooldown/throttle lokal")
                continue
            try:
                uid = fn(username)
            except IGLookupRateLimit as e:
                self._endpoint_mark(name, True)
                rate_limited += 1
                errors.append(f"{name}: {e}")
                continue
            except IGSessionDead as e:
                # v3.8 klaim mati dari endpoint lookup diverifikasi
                # sekali lewat homepage: sehat/tidak-tahu (200
                # tanpa form login asli) = downgrade endpoint
                # error + lanjut jalur berikutnya; mati beneran
                # (current_user raise) = STOP.
                try:
                    self.current_user()
                except (IGSessionDead, IGChallenge,
                        IGSuspended):
                    raise
                except Exception:
                    pass  # homepage 429/403/endpoint: bukan vonis
                self._endpoint_mark(name, True)
                errors.append(
                    f"{name}: klaim sesi mati tidak terbukti "
                    f"(homepage bukan form login), downgrade: {e}")
                continue
            except (IGChallenge, IGBlocked):
                raise
            except Exception as e:
                if isinstance(e, IGEndpointHtml) or \
                        "endpoint_html" in str(e):
                    endpoint_html += 1
                # v3.8 endpoint lookup 404 HTML di-cooldown
                # sendiri (skip sementara), jalur lain jalan.
                html404 = ("404" in str(e) and (
                    "HTML" in str(e) or "endpoint_html" in str(e)))
                self._endpoint_mark(name, html404)
                errors.append(f"{name}: {type(e).__name__}: {e}")
                continue
            self._endpoint_mark(name, False)
            if uid and str(uid) != viewer:
                self._uid_remember(username, str(uid))
                return str(uid)
            json_empty += 1
            errors.append(f"{name}: username tidak ketemu persis")
        # v3.9 vonis "tidak ditemukan/private" HANYA kalau jalur
        # JSON kosong dan tidak ada jalur restricted/429 yang
        # belum terbukti. Semua/mixed HTML = endpoint_html jujur.
        if endpoint_html:
            raise IGEndpointHtml(
                f"endpoint_html user @{username} belum bisa "
                f"diverifikasi: endpoint lookup balas "
                f"HTML/restricted, BUKAN vonis tidak "
                f"ditemukan/private ({'; '.join(errors)})")
        if rate_limited:
            raise IGLookupRateLimit(
                f"semua jalur lookup @{username} kena 429/throttle "
                f"({'; '.join(errors)})")
        raise IGEndpointError(
            f"user @{username} tidak ditemukan/private "
            f"({'; '.join(errors)})")

    def _uid_via_search(self, username: str):
        """GET /api/v1/users/search/?q= - jalur lain dari
        web_profile_info, kuota 429-nya terpisah."""
        q = urllib.parse.urlencode({"q": username, "count": "5"})
        _, data = self._call("GET", f"/api/v1/users/search/?{q}",
                             referer=f"{IG_BASE}/{username}/",
                             lookup=True)
        for u in data.get("users") or []:
            if isinstance(u, dict) and str(
                    u.get("username") or "").lower() == \
                    username.lower():
                return u.get("pk") or u.get("id")
        return None

    def _uid_via_topsearch(self, username: str):
        """GET /api/v1/fbsearch/topsearch/ - blended search web."""
        q = urllib.parse.urlencode(
            {"context": "blended", "query": username,
             "include_reel": "false"})
        _, data = self._call(
            "GET", f"/api/v1/fbsearch/topsearch/?{q}",
            referer=f"{IG_BASE}/explore/search/", lookup=True)
        for item in data.get("users") or []:
            u = item.get("user") if isinstance(item, dict) else None
            if isinstance(u, dict) and str(
                    u.get("username") or "").lower() == \
                    username.lower():
                return u.get("pk") or u.get("id")
        return None

    def _uid_via_web_profile_info(self, username: str):
        q = urllib.parse.urlencode({"username": username})
        _, data = self._call(
            "GET", f"/api/v1/users/web_profile_info/?{q}",
            referer=f"{IG_BASE}/{username}/", lookup=True)
        user = ((data.get("data") or {}).get("user") or {})
        if str(user.get("username") or username).lower() == \
                username.lower():
            return user.get("id") or user.get("pk")
        return None

    @staticmethod
    def _uid_deep_html(raw: str, username: str):
        """Pola dalam HTML profil: Relay store/__bbox/
        PolarisProfilePage, owner/user nested, og meta, kunci
        pk_id/entity_id/fbid/target_id di dekat username target.
        Semua kandidat wajib dekat anchor username (anti salah
        orang: viewer/saran)."""
        if not raw:
            return None
        html = IGWeb._decode_ig_html(raw)
        uname = re.escape(username)
        anchors = [m.start() for m in re.finditer(
            r'"username"\s*:\s*"' + uname + r'"', html, re.I)]
        anchors += [m.start() for m in re.finditer(
            r'href="/' + uname + r'/"', html, re.I)]
        anchors += [m.start() for m in re.finditer(
            r'content="[^"]*instagram://user\?username=' + uname,
            html, re.I)]
        if not anchors:
            return None
        keys = ("pk", "profile_id", "pk_id", "entity_id",
                "target_id", "fbid", "user_id", "id")
        best = None
        for key in keys:
            pat = r'"' + key + r'"\s*:\s*"?([0-9]{5,})"?'
            for mm in re.finditer(pat, html):
                dist = min(abs(mm.start() - a) for a in anchors)
                score = dist + (0 if key != "id" else 300)
                if dist <= 6000 and (best is None
                                     or score < best[0]):
                    best = (score, mm.group(1))
        for m in re.finditer(
                r'(?:PolarisProfilePage|__bbox|RelayModernEnvironment)',
                html):
            seg = html[m.start():m.start() + 8000]
            if not re.search(r'"username"\s*:\s*"' + uname + r'"',
                             seg, re.I):
                continue
            mm = re.search(
                r'"(?:pk|profile_id|pk_id|id)"\s*:\s*"?([0-9]{5,})"?',
                seg)
            if mm:
                return mm.group(1)
        return best[1] if best else None

    @staticmethod
    def _uid_near_username(raw: str, username: str):
        """Ekstraksi user_id dari HTML profil, banyak varian:
        "username" : "x" (spasi/escape), id/pk/profile_id/user_id
        string ATAU angka polos, di dekat username target.
        Bug live 2026-12-27: pola lama cuma "username":"x" persis
        + id string -> sering meleset -> fallback
        web_profile_info -> 429 beruntun, slot cancel terbakar."""
        html = IGWeb._decode_ig_html(raw or "")
        uname = re.escape(username)
        anchors = [m.start() for m in re.finditer(
            r'"username"\s*:\s*"' + uname + r'"', html, re.I)]
        anchors += [m.start() for m in re.finditer(
            r'href="/' + uname + r'/"', html, re.I)]
        if not anchors:
            return None
        best = None
        for key in ("pk", "id", "profile_id", "user_id"):
            pat = r'"' + key + r'"\s*:\s*"?(\d{5,})"?'
            for mm in re.finditer(pat, html):
                dist = min(abs(mm.start() - a) for a in anchors)
                # pk/profile_id lebih khas user; id generik
                # diberi penalti jarak biar tidak menang atas pk.
                score = dist + (0 if key in ("pk", "profile_id")
                                else 300)
                if dist <= 4000 and (best is None
                                     or score < best[0]):
                    best = (score, mm.group(1))
        return best[1] if best else None

    def friendship(self, uid: str) -> dict:
        try:
            _, data = self._call(
                "GET", f"/api/v1/friendships/show/{uid}/",
                lookup=True)
            return data
        except IGEndpointError:
            return {}  # endpoint redirect HTML; verifikasi via profil

    def _profile_flag(self, username: str, raw: str,
                      field: str) -> bool | None:
        # Flag di dekat username target dulu (halaman memuat banyak
        # user: viewer/saran); global hanya kalau satu-satunya.
        # Flag TERDEKAT ke username target (bukan pertama di
        # jendela: flag user sebelah bisa lebih dulu muncul).
        best = None
        for m in re.finditer(
                r'"username":"' + re.escape(username) + r'"', raw):
            for mm in re.finditer(
                    r'"' + field + r'":(true|false)', raw):
                dist = abs(mm.start() - m.start())
                if dist <= 2000 and (best is None or dist < best[0]):
                    best = (dist, mm.group(1) == "true")
        if best is not None:
            return best[1]
        hits = re.findall(r'"' + field + r'":(true|false)', raw)
        if len(hits) == 1:
            return hits[0] == "true"
        return None

    def profile_following(self, username: str,
                          profile_html: str | None = None) -> bool | None:
        """Fallback verifikasi follow dari HTML profil."""
        raw = profile_html
        if raw is None:
            raw = self.open_page(f"{IG_BASE}/{username}/")
        return self._profile_flag(username, raw, "followed_by_viewer")

    def profile_outgoing(self, username: str,
                         profile_html: str | None = None) -> bool | None:
        """Request follow ke akun private sudah terkirim?"""
        raw = profile_html
        if raw is None:
            raw = self.open_page(f"{IG_BASE}/{username}/")
        for field in ("has_requested_viewer", "outgoing_request",
                      "requested_by_viewer"):
            v = self._profile_flag(username, raw, field)
            if v is not None:
                return v
        return None

    # Mutasi GraphQL web IG saat ini (dari bundle Polaris sendiri,
    # 2026-12-26). Endpoint lama /api/v1/friendships/create/ di www
    # sekarang balas shell HTML 200 (SPA), bukan JSON.
    FOLLOW_DOC_ID = "30480713304862233"
    FOLLOW_FRIENDLY = "usePolarisFollowUserFollowMutation"

    # v3.5 (screenshot Ajayy 2026-12-29 09:11): parser token dulu
    # cuma satu varian persis tanpa decode/spasi, token dicek
    # sesudah start, tugas sama start->cancel berulang. Sekarang
    # multi-varian + decode, cache sesi + homepage cadangan,
    # gate sebelum start, diagnostik tanpa nilai token.
    @staticmethod
    def _valid_token(v: str) -> bool:
        v = str(v or "")
        return len(v) >= 6 and bool(
            re.fullmatch(r"[A-Za-z0-9_\-:.%+/=]+", v))

    def _page_tokens(self, raw: str) -> dict:
        html = self._decode_ig_html(raw or "")

        def grab(pats):
            for pat in pats:
                mm = re.search(pat, html)
                if mm and self._valid_token(mm.group(1)):
                    return mm.group(1)
            return ""

        dtsg = grab((
            r'"dtsg"\s*:\s*\{\s*"token"\s*:\s*"([^"]+)"',
            r"'dtsg'\s*:\s*\{\s*'token'\s*:\s*'([^']+)'",
            r'DTSGInitialData.{0,200}?"token"\s*:\s*"([^"]+)"',
            r'"(?:__)?fb_dtsg"\s*:\s*"([^"]+)"',
            r"(?:__)?fb_dtsg[\"']?\s*[:=]\s*[\"']([^\"']+)[\"']",
            r'name="(?:__)?fb_dtsg"[^>]*value="([^"]+)"',
            r'value="([^"]+)"[^>]*name="(?:__)?fb_dtsg"',
            r'"dtsg"\s*:\s*"([^"]+)"',
        ))
        lsd = grab((
            r'"LSD"\s*,\s*\[\]\s*,\s*\{\s*"token"\s*:\s*"([^"]+)"',
            r'"lsd"\s*:\s*\{\s*"token"\s*:\s*"([^"]+)"',
            r'"(?:__)?(?:fb_)?lsd"\s*:\s*"([^"]+)"',
            r"name=\"lsd\"[^>]*value=\"([^\"]+)\"",
        ))
        rollout = grab((
            r'"rollout_hash"\s*:\s*"?(\d{4,})"?',
            r'"__spin_r"\s*:\s*"?(\d{4,})"?',
        ))
        hsi = grab((r'"hsi"\s*:\s*"?(\d{4,})"?',))
        return {"dtsg": dtsg, "lsd": lsd,
                "rollout": rollout, "hsi": hsi}

    def _remember_tokens(self, tok: dict) -> None:
        if tok and tok.get("dtsg"):
            merged = dict(self._token_cache)
            for k, v in tok.items():
                if v:
                    merged[k] = v
            self._token_cache = merged
            self._token_cache_ts = time.time()
            self._token_missing_until = 0.0

    def _forget_tokens(self) -> None:
        self._token_cache = {}
        self._token_cache_ts = 0.0

    def _page_diag(self, raw: str, target: str = "") -> str:
        """Diagnostik halaman TANPA nilai token/HTML mentah:
        panjang, status, path final, marker ada/tidak."""
        html = self._decode_ig_html(raw or "")
        low = html.lower()
        path = urllib.parse.urlparse(
            self._last_final_url or "").path or "/"
        tok = self._page_tokens(raw or "")
        markers = {
            "dtsg": bool(tok["dtsg"]),
            "LSD": bool(tok["lsd"]),
            "loginLink": ("loginform" in low
                          or "/accounts/login" in low),
            "loginForm": _has_real_login_form(html),
            "challenge": ("challenge" in low
                          or "checkpoint" in low),
            "feedback": "feedback" in low,
            "target": bool(target) and target.lower() in low,
            "viewer": bool(self.username)
                      and self.username in low,
        }
        ada = ",".join(k for k, v in markers.items() if v) or "-"
        tidak = ",".join(k for k, v in markers.items()
                         if not v) or "-"
        return (f"diag halaman: {len(raw or '')} byte, "
                f"status={self._last_page_status or '-'}, "
                f"path={path}, marker ada=[{ada}] "
                f"tidak=[{tidak}]")

    def _tokens_for(self, page_html: str = "",
                    target: str = "") -> dict:
        """Token dari halaman -> cache sesi -> homepage cadangan.
        Return dict; dtsg kosong = tidak ada di mana pun (gate
        sebelum start yang memutuskan skip, bukan start->cancel).
        Homepage hanya diambil sekali per 60 detik saat kosong,
        biar kandidat beruntun tidak membanjiri request."""
        tok = self._page_tokens(page_html or "")
        if tok["dtsg"]:
            self._remember_tokens(tok)
            return tok
        if self._token_cache.get("dtsg") and \
                time.time() - self._token_cache_ts < 1800:
            merged = dict(self._token_cache)
            for k, v in tok.items():
                if v:
                    merged[k] = v
            return merged
        if time.time() < self._token_missing_until:
            return tok
        try:
            home = self.open_page(f"{IG_BASE}/")
        except (IGChallenge, IGSuspended, IGSessionDead):
            raise  # v3.9 risky/challenge jangan ditelan
        except Exception:
            home = ""
        home_tok = self._page_tokens(home)
        if home_tok["dtsg"]:
            self._remember_tokens(home_tok)
            merged = dict(home_tok)
            for k, v in tok.items():
                if v:
                    merged[k] = v
            return merged
        self._token_missing_until = time.time() + 60.0
        log("token dtsg tidak ketemu di halaman target maupun "
            "homepage cadangan; " + self._page_diag(
                page_html or home, target))
        return tok

    def _token_presence(self, tok: dict) -> dict:
        """v3.7 presence saja (ada/kosong), TANPA nilai token."""
        return {
            "dtsg": bool((tok or {}).get("dtsg")),
            "lsd": bool((tok or {}).get("lsd")),
            "av": bool(self.jar.get("ds_user_id")
                       or _cookie_value(self.full_cookie,
                                        "ds_user_id")),
            "csrftoken": bool(self.jar.get("csrftoken")
                              or self.csrftoken),
            "rollout": bool((tok or {}).get("rollout")),
            "hsi": bool((tok or {}).get("hsi")),
        }

    @staticmethod
    def _presence_text(presence: dict) -> str:
        return ",".join(f"{k}={'ada' if v else 'KOSONG'}"
                        for k, v in presence.items())

    def _gate_tokens(self, page_html: str = "",
                     target: str = "") -> tuple:
        """v3.7 gate kelengkapan SEBELUM start: dtsg+lsd+av+
        csrftoken wajib ada. Return (ok, missing, presence).
        rollout/hsi kosong = peringatan diagnostik saja."""
        tok = self._tokens_for(page_html or "", target)
        if not (self.jar.get("csrftoken") or self.csrftoken):
            self._ensure_csrf()
            merged = dict(self._token_cache)
            for k, v in tok.items():
                if v:
                    merged[k] = v
            tok = merged
        presence = self._token_presence(tok)
        missing = [k for k in ("dtsg", "lsd", "av", "csrftoken")
                   if not presence[k]]
        if not missing and not (presence["rollout"]
                                and presence["hsi"]):
            log("peringatan diagnostik token: rollout/hsi "
                "tidak lengkap, presence="
                + self._presence_text(presence))
        return (not missing), missing, presence

    def _graphql(self, doc_id: str, friendly: str, variables: dict,
                 referer: str, page_html: str) -> dict:
        tok = self._tokens_for(page_html)
        if not (self.jar.get("csrftoken") or self.csrftoken):
            self._ensure_csrf()
            merged = dict(self._token_cache)
            for k, v in tok.items():
                if v:
                    merged[k] = v
            tok = merged
        presence = self._token_presence(tok)
        missing = [k for k in ("dtsg", "lsd", "av", "csrftoken")
                   if not presence[k]]
        if missing:
            raise IGEndpointError(
                "token dtsg tidak lengkap: "
                + ",".join(missing)
                + " kosong (POST belum terkirim); presence="
                + self._presence_text(presence) + "; "
                + self._page_diag(page_html))
        self._last_token_fingerprint = hashlib.sha256(
            tok["dtsg"].encode()).hexdigest()[:12]
        jazoest = "2" + str(sum(ord(c) for c in tok["dtsg"]))
        form = {
            "av": _cookie_value(self.full_cookie, "ds_user_id"),
            "__d": "www", "__user": "0", "__a": "1", "__req": "1",
            "__hs": tok["rollout"], "dpr": "1", "__ccg": "EXCELLENT",
            "__rev": tok["rollout"], "__hsi": tok["hsi"],
            "fb_dtsg": tok["dtsg"], "jazoest": jazoest,
            "lsd": tok["lsd"], "doc_id": doc_id,
            "variables": json.dumps(variables),
            "fb_api_req_friendly_name": friendly,
            "server_timestamps": "true",
        }
        headers = self._headers(write=True, referer=referer)
        headers.update({
            "X-Instagram-AJAX": tok["rollout"],
            "X-Web-Device-Id": _cookie_value(self.full_cookie, "ig_did"),
            "X-Mid": _cookie_value(self.full_cookie, "mid"),
            "X-FB-LSD": tok["lsd"],
            "X-FB-Friendly-Name": friendly,
        })
        self._ensure_csrf()
        headers = self._headers(write=True, referer=referer)
        headers.update({
            "X-Instagram-AJAX": tok["rollout"],
            "X-Web-Device-Id": _cookie_value(self.full_cookie, "ig_did"),
            "X-Mid": _cookie_value(self.full_cookie, "mid"),
            "X-FB-LSD": tok["lsd"],
            "X-FB-Friendly-Name": friendly,
        })
        status, data = http_json(
            "POST", f"{IG_BASE}/api/graphql", headers=headers,
            body=urllib.parse.urlencode(form),
            cookie_sink=self._absorb_set_cookies)
        try:
            self._classify(status, data, "/api/graphql")
        except Exception:
            # v3.7: cache token dibuang pada SEMUA kegagalan
            # GraphQL (HTML/token/csrf/block), retry tidak boleh
            # memakai cache basi yang sama.
            self._forget_tokens()
            raise
        if data.get("errors"):
            msgs = []
            for err in data["errors"] if isinstance(
                    data["errors"], list) else [data["errors"]]:
                if isinstance(err, dict):
                    msgs.append(str(err.get("message")
                                    or err.get("summary")
                                    or err.get("description")
                                    or err.get("code") or err)[:160])
                else:
                    msgs.append(str(err)[:160])
            if any(k in "; ".join(msgs).lower() for k in
                   ("dtsg", "token", "csrf", "html")):
                self._forget_tokens()
            raise IGEndpointError(
                f"GraphQL {friendly} HTTP {status}: "
                + "; ".join(msgs))
        self._remember_tokens(tok)
        if 200 <= status < 300:
            self._graphql_json_ok += 1
        return data

    def follow(self, uid: str, username: str = "",
               profile_html: str | None = None) -> dict:
        referer = (f"{IG_BASE}/{username}/" if username
                   else f"{IG_BASE}/")
        raw = profile_html
        if raw is None:
            raw = self.open_page(referer)
        # Mutasi follow menerima target_user_id numerik; varian
        # username dicoba HANYA kalau uid tidak numerik (resolusi
        # gagal total) - server yang menilai, verifikasi sesudahnya
        # tetap wajib di pemanggil.
        variables = {"target_user_id": str(uid)} \
            if str(uid).isdigit() else {"username": username}
        try:
            data = self._graphql(
                self.FOLLOW_DOC_ID, self.FOLLOW_FRIENDLY,
                variables, referer, raw)
        except IGEndpointError:
            # v3.7: retry SEKALI hanya dengan token halaman segar
            # yang BEDA sidik dari token yang barusan gagal (cache
            # sudah dibuang _graphql). Token sama = gagal
            # deterministik, jangan bakar POST kedua.
            # Block/challenge/cookie mati tidak masuk sini (kelas
            # exception lain) dan tetap STOP total.
            if not username:
                raise
            raw = self.open_page(referer)
            fresh = self._page_tokens(raw)
            fresh_fp = hashlib.sha256(
                fresh["dtsg"].encode()).hexdigest()[:12] \
                if fresh.get("dtsg") else ""
            if not fresh_fp or \
                    fresh_fp == self._last_token_fingerprint:
                raise
            data = self._graphql(
                self.FOLLOW_DOC_ID, self.FOLLOW_FRIENDLY,
                variables, referer, raw)
        node = ((data.get("data") or {}).get("xdt_create_friendship")
                or {})
        fs = node.get("friendship_status") or {}
        return {"friendship_status": fs,
                "status": "ok" if fs.get("following")
                or fs.get("outgoing_request") else "fail"}

    @staticmethod
    def media_id_from_url(url: str) -> str:
        m = re.search(r"instagram\.com/(?:p|reel|reels|tv)/([A-Za-z0-9_-]+)",
                      url)
        if not m:
            raise RuntimeError(f"shortcode media tidak ketemu di {url}")
        code = m.group(1)
        alphabet = ("ABCDEFGHIJKLMNOPQRSTUVWXYZ"
                    "abcdefghijklmnopqrstuvwxyz0123456789-_")
        mid = 0
        for ch in code:
            mid = mid * 64 + alphabet.index(ch)
        return str(mid)

    @staticmethod
    def media_id_from_page(raw: str, url: str) -> str | None:
        """media_id dari HTML postingan: id/pk di dekat shortcode.
        Format id IG bisa "123456_789" (media_user); ambil bagian
        media. None kalau tidak ketemu (pakai decode shortcode)."""
        m = re.search(r"instagram\.com/(?:p|reel|reels|tv)/"
                      r"([A-Za-z0-9_-]+)", url or "")
        if not m or not raw:
            return None
        code = m.group(1)
        html = IGWeb._decode_ig_html(raw)
        best = None
        for cm in re.finditer(r'"code"\s*:\s*"' + re.escape(code)
                              + r'"', html):
            for pat in (r'"pk"\s*:\s*"?(\d{10,})',
                        r'"id"\s*:\s*"(\d{10,})(?:_\d+)?"',
                        r'"media_id"\s*:\s*"?(\d{10,})'):
                for mm in re.finditer(pat, html):
                    dist = abs(mm.start() - cm.start())
                    if dist <= 3000 and (best is None
                                         or dist < best[0]):
                        best = (dist, mm.group(1))
        return best[1] if best else None

    def media_info(self, media_id: str,
                   referer: str | None = None) -> dict:
        _, data = self._call("GET", f"/api/v1/media/{media_id}/info/",
                             referer=referer, lookup=True)
        items = data.get("items") or []
        item = dict(items[0]) if items else {}
        # Normalisasi varian flag like -> has_liked satu nama.
        if "has_liked" not in item:
            for k in ("viewer_has_liked", "has_viewer_liked",
                      "liked_by_viewer"):
                if k in item:
                    item["has_liked"] = bool(item[k])
                    break
        return item

    LIKE_MUTATION_PATTERNS = (
        # usePolarisLikeMediaMutation / PolarisMediaLikeMutation dll.
        r'__d\("([A-Za-z0-9_]*(?:[Ll]ike|[Ll]ove)[A-Za-z0-9_]*'
        r'Mutation)_instagramRelayOperation".{0,600}?exports="(\d+)"',
        r'"([A-Za-z0-9_]*(?:[Ll]ike|[Ll]ove)[A-Za-z0-9_]*Mutation)"'
        r'[^}]{0,300}?"(?:id|doc_id|docId)"\s*:\s*"?(\d{10,})',
        r'"(?:id|doc_id|docId)"\s*:\s*"?(\d{10,})"?[^}]{0,300}?'
        r'"name"\s*:\s*"([A-Za-z0-9_]*(?:[Ll]ike|[Ll]ove)'
        r'[A-Za-z0-9_]*Mutation)"',
    )

    @staticmethod
    def _like_mutation_score(name: str) -> int:
        """Skor mutasi MEDIA like. Bug live 2026-12-27: discovery
        ambil mutasi Like PERTAMA di bundle = usePolarisComment
        LikeMutation, padahal target tugas postingan (media).
        Comment/unlike = -1 (tidak pernah dipakai buat media)."""
        n = (name or "").lower()
        if "comment" in n or "unlike" in n or "unlove" in n:
            return -1
        score = 0
        if "media" in n:
            score += 10
        if "likemedia" in n or "medialike" in n:
            score += 10
        if "polaris" in n:
            score += 3
        if "like" in n or "love" in n:
            score += 1
        return score


    @staticmethod
    def _extract_mutation_variables(js: str, name: str) -> list:
        """Ekstrak definisi variabel Relay dari bundle JS.

        Sumber, urut kepercayaan:
        1) teks operasi: mutation NAME($media_id: ID!, ...)
        2) argumentDefinitions:[{kind:"LocalArgument",name:"x"}]
           di modul operasi yang sama (jendela sekitar nama)
        3) call-site variables:{media_id:...,tracking_token:...}
           di dekat nama mutasi.
        Return [{"name":..,"type":..,"required":bool}]. Generik:
        bisa dipakai mutasi lain, follow tidak disentuh."""
        if not js or not name:
            return []
        found = {}
        # 1) teks operasi (bisa ter-escape di string JS)
        for m in re.finditer(
                r'mutation\s+' + re.escape(name) +
                r'\s*\(([^)]{0,2000})\)', js):
            for vm in re.finditer(
                    r'\$([A-Za-z_][A-Za-z0-9_]*)\s*:\s*'
                    r'([A-Za-z_][A-Za-z0-9_\[\]!]*)', m.group(1)):
                found[vm.group(1)] = {
                    "name": vm.group(1), "type": vm.group(2),
                    "required": vm.group(2).endswith("!")}
            if found:
                return list(found.values())
        # Jendela sekitar tiap kemunculan nama mutasi
        windows = []
        for m in re.finditer(re.escape(name), js):
            windows.append(js[max(0, m.start() - 4000):
                              m.start() + 12000])
            if len(windows) >= 8:
                break
        # 2) argumentDefinitions Relay
        for w in windows:
            for am in re.finditer(
                    r'argumentDefinitions\s*:\s*\[(.{0,3000}?)\]',
                    w, re.S):
                for nm in re.finditer(
                        r'kind\s*:\s*"LocalArgument"\s*,\s*'
                        r'name\s*:\s*"([A-Za-z_][A-Za-z0-9_]*)"'
                        r'|name\s*:\s*"([A-Za-z_][A-Za-z0-9_]*)"'
                        r'\s*,\s*kind\s*:\s*"LocalArgument"',
                        am.group(1)):
                    var = nm.group(1) or nm.group(2)
                    found.setdefault(var, {"name": var, "type": "",
                                           "required": True})
            if found:
                return list(found.values())
        # 3) call-site variables:{...} dekat nama
        for w in windows:
            for vm in re.finditer(
                    r'variables\s*:\s*\{(.{0,600}?)\}', w, re.S):
                for km in re.finditer(
                        r'(?:^|[,{])\s*"?([A-Za-z_][A-Za-z0-9_]*)'
                        r'"?\s*:', vm.group(1)):
                    found.setdefault(km.group(1), {
                        "name": km.group(1), "type": "",
                        "required": True})
            if found:
                return list(found.values())
        return []

    @staticmethod
    def _tracking_token_from_page(raw: str) -> str:
        if not raw:
            return ""
        html = IGWeb._decode_ig_html(raw)
        m = re.search(r'"tracking_token"\s*:\s*"([^"]{4,})"', html)
        return m.group(1) if m else ""

    @staticmethod
    def _full_media_id_from_page(raw: str, media_id: str) -> str:
        """id penuh "media_owner" dari HTML kalau ada."""
        if not raw or not media_id:
            return ""
        html = IGWeb._decode_ig_html(raw)
        m = re.search(r'"(?:id|pk)"\s*:\s*"(' + re.escape(media_id)
                      + r'_(\d+))"', html)
        return m.group(1) if m else ""

    def _like_value_for(self, var: str, vtype: str, media_id: str,
                        full_id: str, tracking: str):
        n = var.lower()
        viewer = _cookie_value(self.full_cookie, "ds_user_id")
        if n in ("media_id", "mediaid", "media_pk", "mediapk",
                 "id", "pk", "target_id", "targetid"):
            return full_id or str(media_id)
        if "tracking" in n:
            return tracking or ""
        if n in ("container_module", "containermodule", "module",
                 "module_name", "surface"):
            return "post"
        if n in ("actor_id", "actorid", "user_id", "userid",
                 "viewer_id", "viewerid", "av"):
            return viewer
        if "client_mutation" in n:
            return str(int(time.time() * 1000))
        if n in ("is_like", "islike", "liked", "like"):
            return True
        if n == "d":
            return 0
        if "input" in n or (vtype and "Input" in vtype):
            d = {"media_id": full_id or str(media_id),
                 "container_module": "post",
                 "client_mutation_id": str(int(time.time() * 1000))}
            if tracking:
                d["tracking_token"] = tracking
            return d
        t = (vtype or "").rstrip("!")
        if t in ("Int", "Float"):
            return 0
        if t == "Boolean":
            return False
        return ""

    def _build_like_variables(self, spec: list, media_id: str,
                              full_id: str, tracking: str) -> dict:
        return {v["name"]: self._like_value_for(
            v["name"], v.get("type", ""), media_id, full_id,
            tracking) for v in spec}

    def _like_variable_variants(self, spec: list, media_id: str,
                                full_id: str,
                                tracking: str) -> list:
        """Maks 6 varian terstruktur, nama saja yang di-log."""
        mid = str(media_id)
        fid = full_id or mid
        cmid = str(int(time.time() * 1000))
        variants = []
        if spec:
            variants.append(("bundle-spec", self._build_like_variables(
                spec, mid, full_id, tracking)))
            # spec yang sama tapi media_id polos (tanpa _owner)
            if full_id:
                variants.append(("bundle-spec-plain-id",
                                 self._build_like_variables(
                                     spec, mid, "", tracking)))
        variants += [
            ("media+tracking+module",
             {"media_id": fid, "tracking_token": tracking,
              "container_module": "post"}),
            ("input-full",
             {"input": {"media_id": fid,
                        "tracking_token": tracking,
                        "container_module": "post",
                        "client_mutation_id": cmid}}),
            ("media_id-plain", {"media_id": mid}),
            ("input-plain",
             {"input": {"media_id": mid,
                        "client_mutation_id": cmid}}),
        ]
        out, seen = [], set()
        for label, variables in variants:
            key = json.dumps(variables, sort_keys=True)
            if key in seen:
                continue
            seen.add(key)
            out.append((label, variables))
            if len(out) >= 6:
                break
        return out

    @staticmethod
    def _dedupe_errors(errors: list) -> list:
        """Ringkas error berulang: pesan sama dihitung, bukan
        diulang 10x di log (tes live 2026-12-27)."""
        out, counts = [], {}
        for e in errors:
            # kunci: buang label varian/jalur di depan titik dua
            key = re.sub(r'^[^:]{0,60}:\s*', '', str(e))
            key = re.sub(r'\s+', ' ', key).strip().lower()
            if key in counts:
                counts[key][1] += 1
            else:
                counts[key] = [str(e), 1]
                out.append(key)
        return [counts[k][0] + (f" (x{counts[k][1]})"
                                if counts[k][1] > 1 else "")
                for k in out]

    def _discover_like_mutation(self, page_html: str,
                                force: bool = False):
        """Cari mutasi MEDIA-like + definisi variabelnya di bundle
        Polaris. Return (doc_id, friendly, spec). Cache
        runs/like_mutation.json; cache lama tanpa spec diabaikan
        sekali buat ekstrak variabel (tes live 2026-12-27:
        missing_required_variable_value)."""
        cache = HERE / "runs" / "like_mutation.json"
        if not force:
            try:
                c = json.loads(cache.read_text(encoding="utf-8"))
                if c.get("doc_id") and c.get("friendly") and \
                        self._like_mutation_score(c["friendly"]) >= 0 \
                        and c.get("spec"):
                    return c["doc_id"], c["friendly"], c["spec"]
                if c.get("friendly") and \
                        self._like_mutation_score(c["friendly"]) < 0:
                    self._forget_like_mutation()
            except Exception:
                pass
        srcs = sorted(set(re.findall(
            r'https://[^"\'\\ ]+\.js[^"\'\\ ]*', page_html)))
        best = None  # (score, doc, name)
        specs = {}   # name -> spec variabel dari bundle mana pun
        seen = set()
        for src in srcs:
            try:
                _st, _ct, _fin, js = http_raw(src)
            except Exception:
                continue
            for i, pat in enumerate(self.LIKE_MUTATION_PATTERNS):
                for a, b in re.findall(pat, js):
                    name, doc = (b, a) if i == 2 else (a, b)
                    if (name, doc) in seen:
                        continue
                    seen.add((name, doc))
                    score = self._like_mutation_score(name)
                    if score < 0:
                        continue
                    if best is None or score > best[0]:
                        best = (score, doc, name)
            # spec variabel: cari buat kandidat terbaik sejauh ini
            # + nama media-like apa pun yang muncul di bundle ini
            names = {best[2]} if best else set()
            names |= {n for n in re.findall(
                r'([A-Za-z0-9_]*(?:[Ll]ike|[Ll]ove)[A-Za-z0-9_]*'
                r'Mutation)', js)
                if self._like_mutation_score(n) >= 10}
            for name in names:
                if name not in specs:
                    spec = self._extract_mutation_variables(js, name)
                    if spec:
                        specs[name] = spec
            if best and best[0] >= 20 and specs.get(best[2]):
                break
        if not best:
            return None, None, []
        _score, doc, name = best
        spec = specs.get(name) or []
        try:
            cache.parent.mkdir(parents=True, exist_ok=True)
            cache.write_text(json.dumps(
                {"doc_id": doc, "friendly": name, "spec": spec}),
                encoding="utf-8")
        except Exception:
            pass
        log(f"mutasi media-like ketemu di bundle: {name}"
            + (f", variabel: "
               f"{','.join(v['name'] for v in spec)}" if spec
               else ", variabel tidak terbaca dari bundle"))
        return doc, name, spec

    def _forget_like_mutation(self) -> None:
        try:
            (HERE / "runs" / "like_mutation.json").unlink()
        except Exception:
            pass

    def like(self, media_id: str, referer: str | None = None,
             page_html: str | None = None) -> dict:
        """Like MEDIA berlapis. GraphQL DULU (REST web klasik
        terbukti 404 live 2026-12-27), variabel dari definisi
        bundle + maks 6 varian terstruktur. REST cadangan pakai
        id penuh media_owner dari halaman (atau media_ds_user).
        feedback_required/challenge/sesi mati = STOP total.
        Error diringkas per jalur, tidak diulang-ulang."""
        referer = referer or f"{IG_BASE}/"
        raw = page_html
        if raw is None:
            raw = self.open_page(referer)
        errors = []
        tracking = self._tracking_token_from_page(raw)
        full_id = self._full_media_id_from_page(raw, str(media_id))
        # 1) GraphQL media-like, varian terbatas
        spec = []
        for attempt in (0, 1):
            doc_id, friendly, spec = self._discover_like_mutation(
                raw, force=bool(attempt))
            if not doc_id:
                errors.append("graphql: mutasi media-like tidak "
                              "ketemu di bundle halaman")
                break
            answered = False
            _variants = self._like_variable_variants(
                spec, str(media_id), full_id, tracking)
            if not spec:
                # v4.0 spec kosong: maks ~3 POST total (2 GraphQL
                # + 1 REST), bukan 8+3 menembak buta satu tugas.
                _variants = _variants[:2]
            for label, variables in _variants:
                log(f"like graphql varian {label}")
                try:
                    data = self._graphql(doc_id, friendly, variables,
                                         referer, raw)
                    blob = json.dumps(data).lower().replace(" ", "")
                    if '"has_liked":true' in blob or \
                            '"viewer_has_liked":true' in blob or \
                            '"status":"ok"' in blob or \
                            '"liked":true' in blob:
                        return {"status": "ok", "via": friendly,
                                "has_liked": True}
                    errors.append(f"graphql {label}: respons "
                                  f"tanpa has_liked")
                    answered = True
                    break
                except (IGBlocked, IGChallenge, IGSessionDead,
                        IGEndpointHtml):
                    # v3.7: HTML di varian pertama = berhenti,
                    # jangan tembak 6 varian + 3 REST ke endpoint
                    # yang sedang membalas HTML.
                    raise
                except IGEndpointError as e:
                    if "token dtsg" in str(e).lower():
                        raise
                    errors.append(f"graphql {label}: {e}")
            if answered:
                break
            self._forget_like_mutation()
            if attempt == 0 and (spec or not spec):
                break  # spec bundle / cap POST spec kosong
        # 2) REST cadangan, id penuh
        viewer = _cookie_value(self.full_cookie, "ds_user_id")
        rest_id = full_id or (f"{media_id}_{viewer}"
                              if viewer else str(media_id))
        _rest_paths = (f"/api/v1/web/likes/{rest_id}/like/",
                       f"/web/likes/{rest_id}/like/",
                       f"/api/v1/media/{rest_id}/like/")
        if not spec:
            _rest_paths = _rest_paths[:1]
        for path in _rest_paths:
            try:
                status, data = self._call(
                    "POST", path, write=True, referer=referer)
                if data.get("status") == "ok":
                    return {"status": "ok", "via": path}
                errors.append(f"rest {path} HTTP {status}: "
                              f"{result_text(data)}")
            except (IGChallenge, IGSessionDead, IGEndpointHtml):
                raise
            except IGBlocked as e:
                if "feedback" in str(e) or "spam" in str(e):
                    raise
                errors.append(f"rest {path}: {e}")
            except IGEndpointError as e:
                errors.append(f"rest {path}: {e}")
        raise IGEndpointError(
            "semua jalur like gagal: "
            + " | ".join(self._dedupe_errors(errors)))

_IG_RESERVED_SEGMENTS = frozenset({
    "p", "reel", "reels", "tv", "stories", "explore", "accounts",
    "direct", "about", "legal", "privacy", "developer", "developers",
    "help", "press", "api", "oauth", "challenge", "login", "logout",
    "signup", "web", "static", "graphql", "session", "terms",
    "safety", "directory", "emails", "invites", "nametag", "archive",
    "saved", "tagged", "followers", "following", "settings",
})


def target_username_safe(url: str) -> str:
    """v3.6: username profil dari URL, TIDAK PERNAH raise.

    URL kosong / bukan instagram.com / segmen reserved (/p/, /reel/,
    /explore/, ...) = "". Pemanggil pra-start (filter blacklist,
    gate token, pre-resolve, handler, prefetch) wajib pakai ini:
    kandidat like URL-nya /p/ atau /reel/, v3.5 crash RuntimeError
    di filter sebelum start (regresi screenshot 2026-12-29 09:19).
    """
    m = re.search(r"instagram\.com/([A-Za-z0-9._]+)",
                  str(url or ""), re.IGNORECASE)
    if not m or m.group(1).lower() in _IG_RESERVED_SEGMENTS:
        return ""
    return m.group(1)


def target_username(url: str) -> str:
    target = target_username_safe(url)
    if not target:
        raise RuntimeError(f"username target tidak ketemu di {url}")
    return target


# ---------------------------------------------------------------- modes
def cmd_health(_args) -> int:
    status, data = http_json("GET", f"{API_BASE}/health")
    log(f"health API: HTTP {status}, "
        f"{'OK' if data.get('ok') else result_text(data)}")
    return 0 if data.get("ok") else 1


def make_clients():
    pr = PrSocial(env("PRSOCIAL_API_TOKEN", required=True))
    username = env("IG_USERNAME", required=True).lstrip("@").lower()
    return pr, username


def cmd_login_check(_args) -> int:
    pr, username = make_clients()
    _, svc = pr.services()
    if "error" in svc:
        log(f"token API DITOLAK: {svc.get('error')}")
        return 1
    ig_svc = [s for s in svc.get("services", [])
              if s.get("platform") == "instagram"]
    log(f"token API valid; {len(ig_svc)} service Instagram tersedia")
    _, acc = pr.accounts()
    names = [a.get("username") for a in acc.get("accounts", [])]
    log(f"akun IG terhubung ke key: {names or '(belum ada)'}")
    if username not in names:
        log(f"@{username} belum terhubung -> jalankan mode link-account")
    sessionid = env("IG_SESSIONID")
    if not sessionid:
        log("IG_SESSIONID belum diisi: sesi IG belum dicek")
        return 0
    ig = IGWeb(username, sessionid, env("IG_CSRFTOKEN"))
    try:
        user = ig.current_user()
    except (IGBlocked, IGChallenge) as e:
        log(f"sesi IG BERMASALAH: {e}")
        return 1
    who = (user.get("username") or "").lower()
    log(f"sesi IG hidup sebagai @{who or '?'}")
    if who and who != username:
        log(f"PERINGATAN: sesi IG @{who} != IG_USERNAME @{username}")
        return 1
    return 0


def cmd_list_tasks(_args) -> int:
    pr, _ = make_clients()
    rows = pr.ig_services()
    if not rows:
        log("tidak ada service Instagram (token/platform belum dibuka?)")
        return 1
    for s in rows:
        log(f"service_id={s.get('service_id')} action={s.get('action')} "
            f"reward=${s.get('reward')} available={s.get('available')} "
            f"delay={s.get('delay')}s name={s.get('name')}")
    return 0


def cmd_link_account(_args) -> int:
    pr, username = make_clients()
    _, data = pr.accounts_add(username)
    log(f"tautkan @{username}: {result_text(data)}")
    if data.get("on_site"):
        log("akun ini terhubung di profil situs (on_site): tidak bisa "
            "masuk API key. Lepas dulu di situs akun tumbal, atau pakai "
            "IG tumbal lain yang belum terhubung di situs.")
        return 1
    if data.get("taken"):
        log("akun dipegang operator/key lain (taken).")
        return 1
    return 0 if data.get("ok") else 1


def cmd_accounts(_args) -> int:
    pr, username = make_clients()
    _, acc = pr.accounts()
    names = [a.get("username") for a in acc.get("accounts", [])]
    log(f"akun terhubung: {', '.join('@' + str(n) for n in names) or '(belum ada)'}")
    _, conf = pr.confirm(username)
    for a in conf.get("accounts", []):
        log(f"confirm @{a.get('username')}: {a.get('state')}")
    _, lim = pr.limits(username)
    scalars = {k: v for k, v in lim.items()
               if isinstance(v, (int, float, str, bool))}
    log("limits: " + (", ".join(f"{k}={v}" for k, v in
                                list(scalars.items())[:6])
                      or result_text(lim)))
    return 0


_JEDA_LO: int | None = None  # diisi cmd_auto/cmd_run_loop dari --jeda


def _warn_jeda_cepat(lo: int) -> None:
    if lo < 90:
        log(f"PERINGATAN: jeda {lo}s di bawah 90 detik — risiko "
            f"flag/action-block/banned akun tumbal NAIK. Default "
            f"aman 120-240. Lanjut atas tanggung jawab pengguna.")


def _kilat() -> bool:
    """Mode Kilat: --jeda di bawah 15 dtk (preset 5-15 / CLI custom)."""
    return _JEDA_LO is not None and _JEDA_LO < 15


# v4.1 jeda skala kontinu: anchor per preset jeda-bawah.
# (lo, pre, post, api_check, antar_tugas) — interpolasi log-lo,
# tidak ada lagi tebing biner Kilat/bukan. Kilat total sleep
# 3,3-6,0 dtk; Brutal lebih lambat di SEMUA lapisan.
_WAIT_ANCHORS = [
    (5,   (0.8, 1.5), (0.3, 0.5), (2.0, 3.0),  (0.2, 1.0)),
    (15,  (2.0, 4.0), (0.8, 1.5), (2.5, 4.0),  (4.0, 8.0)),
    (30,  (3.0, 6.0), (1.0, 2.0), (3.0, 5.0),  (8.0, 15.0)),
    (45,  (5.0, 10.0), (2.0, 3.0), (5.0, 10.0), (20.0, 40.0)),
    (120, (8.0, 25.0), (5.0, 5.0), (10.0, 25.0), (120.0, 240.0)),
]


def _wait_ranges(lo: float | None = None) -> dict:
    """Rentang jeda (pre/post/api/antar) buat jeda-bawah lo.
    lo None = belum dipilih (run-one/menu) -> Aman 120."""
    lo = float(_JEDA_LO if lo is None else lo or 120)
    lo = max(5.0, lo)
    a = _WAIT_ANCHORS
    if lo <= a[0][0]:
        r = a[0][1:]
    elif lo >= a[-1][0]:
        r = a[-1][1:]
    else:
        r = a[-1][1:]
        for (x0, *r0), (x1, *r1) in zip(a, a[1:]):
            if x0 <= lo <= x1:
                f = (math.log(lo) - math.log(x0)) / \
                    (math.log(x1) - math.log(x0))
                r = tuple((u0 + (u1 - u0) * f, v0 + (v1 - v0) * f)
                          for (u0, v0), (u1, v1) in zip(r0, r1))
                break
    return dict(zip(("pre", "post", "api", "antar"), r))


def _pre_action_wait() -> float:
    """Dwell di dalam urutan IG sebelum klik follow/like.
    v4.1 skala kontinu mengikuti preset; Brutal+Awet ON dwell
    lognormal di dalam rentang preset (+scroll sesekali hanya
    preset Cepat/Aman, Kilat/Brutal tidak ditambah)."""
    lo_r, hi_r = _wait_ranges()["pre"]
    if brutal_awet_enabled():
        median = lo_r + (hi_r - lo_r) * 0.35
        dwell = random.lognormvariate(math.log(max(median, 0.1)),
                                      0.40)
        dwell = max(lo_r, min(hi_r, dwell))
        if (_JEDA_LO or 120) >= 45 and random.random() < 0.12:
            dwell += random.uniform(2, 5)
        return dwell
    return random.uniform(lo_r, hi_r)


def _post_action_wait() -> float:
    """Dwell sesudah POST follow/like, skala kontinu v4.1."""
    lo_r, hi_r = _wait_ranges()["post"]
    return random.uniform(lo_r, hi_r)


def _api_check_wait() -> float:
    """Jeda sebelum api-check v4.1: preset <=30 cukup 2-5 dtk
    (propagasi IG tidak butuh 25 dtk; belum tuntas ditutup
    retry api-check, bukan nunggu lama di depan)."""
    lo_r, hi_r = _wait_ranges()["api"]
    return random.uniform(lo_r, hi_r)


def _slot_fail_wait() -> float:
    """v4.1 jeda gagal slot/start/pre-resolve: 1-3 dtk saja,
    bukan jeda antar tugas penuh (aksi IG belum terkirim)."""
    return random.uniform(1.0, 3.0)


# v4.3 jeda server pr.social antar ambil task = 3 detik (Ajayy
# 2026-12-30). Kilat v4.1 menabraknya -> start 429 tanpa
# retry_after -> handler lama menebak cooldown 60 menit.
# Sekarang: lantai 3 dtk antar start, 429 tanpa retry_after
# tunggu 3 dtk ambil lagi, BUKAN hourly_limit/cooldown persisten.
_TASK_TAKE_GAP = 3.0
_LAST_TASK_TAKE_TS = 0.0
_PR429_STREAK = 0


def _retry_after_seconds(data) -> float | None:
    """retry_after server persis (detik/menit/header yang sudah
    digabung http_json), None kalau server tidak kirim."""
    if not isinstance(data, dict):
        return None
    for key, mult in (("retry_after_min", 60.0),
                      ("retry_after", 1.0)):
        v = data.get(key)
        try:
            f = float(v)
        except (TypeError, ValueError):
            continue
        if f > 0:
            return f * mult
    return None


def _pr429_wait(data=None) -> tuple[float, bool]:
    """(wait, dari_server) buat 429 start/fetch pr.social.
    Ada retry_after -> hormati persis. Tidak ada -> jeda server
    3 dtk; beruntun >=5x naik 10 dtk, >=7x 30 dtk."""
    global _PR429_STREAK
    ra = _retry_after_seconds(data)
    if ra is not None:
        return ra, True
    _PR429_STREAK += 1
    if _PR429_STREAK >= 7:
        return 30.0, False
    if _PR429_STREAK >= 5:
        return 10.0, False
    return _TASK_TAKE_GAP, False


def _reset_pr429() -> None:
    global _PR429_STREAK
    _PR429_STREAK = 0


# v4.6 start 403 "Your follows are being checked. Please try
# again in a few minutes" (screenshot Ajayy 2026-12-31 00:06):
# rem server pr.social khusus follow. Dulu jatuh failed generik
# jeda 1-3 dtk -> loop start follow nabrak terus, 0 sukses.
# Sekarang outcome follows_checked (bukan failed), cooldown
# follow TERPISAH persisten per profil (bukan cooldown umum,
# biar Mix tetap bisa ambil like), 3 -> 5 -> 10 menit,
# retry_after server dihormati persis, reset sesudah start
# follow sukses.
_FOLLOWS_CHECKED_WAITS = (180.0, 300.0, 600.0)


def _is_follows_checked_error(status: int, err: str) -> bool:
    low = str(err or "").lower()
    return status == 403 and "follow" in low \
        and "being checked" in low


def _follows_checked_left(st: dict) -> float:
    return max(0.0, float(st.get("follows_checked_until") or 0)
               - time.time())


def _record_follows_checked(st: dict, data=None) -> float:
    """Catat cooldown follow persisten, return wait detik.
    retry_after server dihormati persis; tanpa itu bertingkat
    3 -> 5 -> 10 menit per kena beruntun."""
    ra = _retry_after_seconds(data)
    if ra is not None:
        wait = ra
    else:
        streak = int(st.get("follows_checked_streak") or 0) + 1
        st["follows_checked_streak"] = streak
        wait = _FOLLOWS_CHECKED_WAITS[
            min(streak - 1, len(_FOLLOWS_CHECKED_WAITS) - 1)]
    st["follows_checked_until"] = time.time() + wait
    save_state(st)
    return wait


def _clear_follows_checked(st: dict) -> None:
    """Start follow sukses: streak + cooldown follow bersih."""
    if st.get("follows_checked_streak") or \
            st.get("follows_checked_until"):
        st["follows_checked_streak"] = 0
        st.pop("follows_checked_until", None)
        save_state(st)


def _enforce_task_take_gap(now: float | None = None) -> float:
    """v4.4 lantai 3 dtk HANYA sesudah start SUKSES/api-check
    (_mark_task_take di titik itu saja). Percobaan start yang
    gagal slot-taken TIDAK memperbarui timestamp: kandidat
    berikutnya langsung dicoba tanpa jeda, seperti pra-v4.3.
    Server protes 429 = handler _pr429_wait yang menahan."""
    now = time.time() if now is None else now
    if not _LAST_TASK_TAKE_TS:
        return 0.0
    wait = _TASK_TAKE_GAP - (now - _LAST_TASK_TAKE_TS)
    if wait > 0:
        _sleep_countdown(wait, "jeda server 3 detik antar ambil task")
        return wait
    return 0.0


# v4.4 blacklist ID slot-taken sesi: in-memory per profil,
# TTL 15 menit, bukan persisten (slot bisa buka lagi, sesi
# baru bersih), tidak dihitung gagal tugas/gagal beruntun.
_SLOT_TAKEN_BL: dict = {}


def _blacklist_slot_taken(task_id) -> None:
    now = time.time()
    bl = {k: v for k, v in _SLOT_TAKEN_BL.items() if v > now}
    bl[f"{active_profile()}|{task_id}"] = now + 15 * 60
    _SLOT_TAKEN_BL.clear()
    _SLOT_TAKEN_BL.update(bl)


def _slot_taken_blacklisted(task_id) -> bool:
    return float(_SLOT_TAKEN_BL.get(
        f"{active_profile()}|{task_id}") or 0) > time.time()


def _sort_candidates(tasks: list) -> list:
    """v4.4 follow dulu; di dalam aksi sama, reward selisih
    <=$0.0005 dari terbesar = bucket nyaris sama, ID terbesar
    (paling segar) duluan. Reward jauh lebih besar tetap menang."""
    out = []
    for action in ("follow", "like"):
        group = sorted(
            (t for t in tasks if _norm_action(t) == action),
            key=lambda t: -_reward(t))
        i = 0
        while i < len(group):
            top = _reward(group[i])
            j = i
            while j < len(group) and \
                    top - _reward(group[j]) <= 0.0005:
                j += 1
            out.extend(sorted(
                group[i:j],
                key=lambda t: -(int(t.get("id") or 0)
                                if str(t.get("id") or "").isdigit()
                                else 0)))
            i = j
    return out


def _mark_task_take() -> None:
    """Catat api-check sebagai titik jeda ambil task berikutnya."""
    global _LAST_TASK_TAKE_TS
    _LAST_TASK_TAKE_TS = time.time()


def min_gap() -> float:
    try:
        return max(60.0, float(os.environ.get("PRSOCIAL_MIN_GAP_SEC", 120)))
    except ValueError:
        return 120.0


def cmd_run_one(args) -> int:
    st = load_state()
    susp = _suspend_gate(st)
    if susp:
        log(f"STOP: profil {active_profile()} ditandai SUSPEND "
            f"sejak {_fmt_wib(float(susp['ts']))} "
            f"({susp.get('reason')}). Tidak ambil tugas, slot "
            f"tidak terbakar. Saran: {_suspend_suggestion()}. "
            f"Sudah appeal/pulih? menu 18 ketik RESET, atau "
            f"Setup akun/cookie baru.")
        return 4
    pr, username = make_clients()
    left = cooldown_left(st)
    if left > 0:
        log(f"masih cooldown {int(left)}s ({st.get('cooldown_reason')}); "
            f"tidak ambil tugas")
        return 2
    gap = min_gap()
    since = time.time() - float(st.get("last_action_at", 0))
    if since < gap:
        log(f"jeda antar aksi belum cukup: {int(since)}s < {int(gap)}s; "
            f"tunggu run berikutnya")
        return 2

    # pilih service: follow dibayar lebih besar; like = ujian confirm
    # untuk akun baru (docs: like pertama mengonfirmasi akun).
    _, conf = pr.confirm(username)
    conf_state = None
    for a in conf.get("accounts", []):
        if a.get("username") == username:
            conf_state = a.get("state")
    want = args.action if args.action in ("follow","like") else "follow"
    if conf_state and conf_state != "confirmed" and want == "follow":
        log(f"akun belum confirmed (state={conf_state}): tugas pertama "
            f"wajib like sebagai ujian, ganti action=like")
        want = "like"
    services = [s for s in pr.ig_services(want)
                if (s.get("available") or 0) > 0]
    if not services:
        log(f"tidak ada order {want} tersedia sekarang")
        return 2
    svc = services[0]
    log(f"ambil 1 order service_id={svc.get('service_id')} "
        f"action={want} reward~${svc.get('reward')}")
    _, data = pr.get_order(svc["service_id"], username)
    err = data.get("error")
    if err:
        ra = int(data.get("retry_after") or 60)
        log(f"ambil order gagal: {err}, coba lagi {ra} detik")
        if err in ("flood", "empty", "account_limit", "account_paused",
                   "account_not_confirmed"):
            set_cooldown(st, ra, f"getOrder {err}")
        ledger({"event": "get_order_error", "error": err,
                "action": want})
        return 2
    order = data.get("response") or {}
    order_id, url = order.get("id"), order.get("url") or ""
    action = order.get("action") or want
    log(f"order {order_id} action={action} reward=${order.get('reward')} "
        f"url={url} (TTL assignment 600s)")
    if action not in ("follow", "like"):
        log(f"action {action} tidak dikerjakan software -> /ignore")
        pr.ignore(order_id, username)
        return 2

    ig = IGWeb(username, env("IG_SESSIONID", required=True),
               env("IG_CSRFTOKEN"))
    _gql_ok_before = getattr(ig, "_graphql_json_ok", 0)
    try:
        already = False
        if action == "follow":
            target = target_username(url)
            uid = ig.user_id(target)
            before = ig.friendship(uid)
            already = bool(before.get("following"))
            if already:
                log(f"sudah follow @{target} dari awal (idempoten)")
            else:
                res = ig.follow(uid, username=target)
                time.sleep(5)
                fs = res.get("friendship_status") or {}
                if not (fs.get("following") or fs.get("outgoing_request")
                        or res.get("status") == "ok"
                        or ig.friendship(uid).get("following")):
                    raise RuntimeError("follow belum terverifikasi "
                                       "Following setelah aksi")
                log(f"follow @{target} terverifikasi")
        else:  # like
            media_id = ig.media_id_from_url(url)
            info = ig.media_info(media_id)
            already = bool(info.get("has_liked"))
            if already:
                log("sudah like dari awal (idempoten)")
            else:
                ig.like(media_id)
                time.sleep(5)
                info = ig.media_info(media_id)
                if not info.get("has_liked"):
                    raise RuntimeError("like belum terverifikasi "
                                       "has_liked setelah aksi")
                log("like terverifikasi")
    except (IGBlocked, IGChallenge) as e:
        # Jangan /check, jangan retry. Lepas assignment, cooldown panjang.
        log(f"IG BLOCKED: {e} -> /ignore + cooldown 1 jam, STOP")
        for _try in range(4):
            try:
                _st, _res = pr.ignore(order_id, username)
                log(f"lepas order {order_id}: HTTP {_st}, "
                    f"{result_text(_res)}")
                if _res.get("ok") or "not" in str(
                        _res.get("error") or "").lower():
                    break
            except Exception as _e:
                log(f"/ignore gagal ({_e}), retry")
            time.sleep(2)
        set_cooldown(st, 3600, f"IG blocked: {e}")
        ledger({"event": "ig_blocked", "order_id": order_id,
                "action": action, "detail": str(e)})
        return 3
    except BaseException as e:
        log(f"aksi gagal ({type(e).__name__}: {e}) -> /ignore, "
            f"tidak /check")
        for _try in range(4):
            try:
                _st, _res = pr.ignore(order_id, username)
                log(f"lepas order {order_id}: HTTP {_st}, "
                    f"{result_text(_res)}")
                if _res.get("ok") or "not" in str(
                        _res.get("error") or "").lower():
                    break
            except Exception as _e:
                log(f"/ignore gagal ({_e}), retry")
            time.sleep(2)
        ledger({"event": "action_failed", "order_id": order_id,
                "action": action, "detail": str(e)})
        if isinstance(e, KeyboardInterrupt):
            raise
        return 2

    # Follow/like berhasil = bukti sesi hidup, reset tidak-tahu.
    _ig_health_mark_alive(ig.username)
    if getattr(ig, "_graphql_json_ok", 0) > _gql_ok_before:
        _clear_token_missing(st)
    st["last_action_at"] = time.time()
    save_state(st)
    _, res = pr.check(order_id, username)
    log(f"cek order {order_id}: {result_text(res)}")
    ledger({"event": "checked", "order_id": order_id, "action": action,
            "reward": order.get("reward"), "already": already,
            "result": res})
    if res.get("ok"):
        if res.get("status") == "on_check":
            log("status on_check: dibayar setelah verifikasi pr.social "
                "melihat aksi (like: menit, follow: bisa jam). "
                "Jangan unfollow/unlike.")
        return 0
    return 2


def cmd_balance(_args) -> int:
    token = env("PRSOCIAL_WEB_TOKEN")
    if not token:
        log("API publik pr.social TIDAK punya endpoint saldo. Saldo "
            "terkredit otomatis per tugas selesai; cek di dashboard "
            "akun tumbal, atau isi PRSOCIAL_WEB_TOKEN (cookie token "
            "web akun TUMBAL saja) untuk cek via endpoint web internal "
            "/api/auth/me + /api/cabinet/dashboard.")
        return 2
    headers = {"Cookie": f"token={token}"}
    _, me = http_json("GET", f"{WEB_BASE}/api/auth/me", headers=headers)
    user = me.get("user") or me
    _, dash = http_json("GET", f"{WEB_BASE}/api/cabinet/dashboard",
                        headers=headers)
    balance_box(user, dash if isinstance(dash, dict) else None)
    return 0


def cmd_withdraw_check(_args) -> int:
    log("Info withdraw (mode auto-wd untuk submit otomatis saat "
        "saldo >= ambang; metode tersimpan di akun dipakai duluan).")
    log("Info terverifikasi docs/pengumuman pr.social 2026-12-17: "
        "minimum $0.10 USDT BEP-20; earnings API IG dibekukan 24-48 jam "
        "(hari ini+kemarin UTC belum bisa ditarik); akun IG yang mati/"
        "terbanned sebelum payout membuat earnings sejak payout terakhir "
        "harus dikembalikan (return) sebelum withdraw bisa jalan.")
    log(f"Freeze tracker profil {active_profile()}: {_freeze_line()}")
    log("Tugas max: budget bot follow 65/jam, like 60/jam "
        "(keputusan Ajayy 2026-12-28; pace server pr.social ada "
        "tapi angka persisnya belum terverifikasi), reset jendela "
        "bergeser 1 jam. Detail menu 18.")
    log("Cek saldo + ajukan withdraw manual di dashboard akun tumbal "
        "setelah Ajayy bilang gas.")
    return 0


def cmd_dry_run(_args) -> int:
    log("dry-run: tidak ada network aksi, tidak ambil order.")
    log(f"alur run-one: confirm-state -> pilih service IG follow/like "
        f"-> GET /getOrder (1 order, TTL 600s) -> aksi IG akun tumbal "
        f"-> verifikasi following/has_liked -> GET /check -> ledger")
    log(f"jeda minimum antar aksi: {int(min_gap())}s; "
        f"cooldown tersisa: {int(cooldown_left(load_state()))}s")
    log(f"config lokal: {'ada' if config_file().exists() else 'belum ada'}")
    for name in ("PR_TOKEN", "IG_COOKIE", "IG_USERNAME",
                 "PRSOCIAL_API_TOKEN", "IG_SESSIONID",
                 "IG_CSRFTOKEN", "PRSOCIAL_WEB_TOKEN"):
        log(f"{name}: {'terisi' if env(name) else 'kosong'}")
    return 0


# ================================================================ COOKIES
# Full-auto jalur sesi web (perintah Ajayy 2026-12-26: "full Auto
# cookies"), TANPA API key prsa_. Flow terbukti dari JS situs pr.social:
#   GET  /api/auth/me                      -> user + balance
#   GET  /api/profile/socials              -> akun IG terhubung/approved
#   GET  /api/tasks/available?platform=instagram&sort=reward&limit=50
#   POST /api/tasks/{id}/start             -> ambil tugas (completion)
#   POST /api/tasks/{id}/api-check         -> verifikasi otomatis
#   POST /api/tasks/{id}/submit            -> multipart screenshot proof
#   POST /api/tasks/{id}/cancel            -> lepas tugas
#   GET  /api/tasks/my/summary             -> ringkasan review/earnings
# Env: PR_TOKEN (JWT sesi) atau PR_COOKIE (cookie penuh / token=...),
#      IG_COOKIE (cookie IG penuh), IG_USERNAME.
# Nilai kredensial tidak pernah di-log/disimpan script.

def _cookie_value(cookie: str, name: str) -> str:
    m = re.search(rf"(?:^|;\s*){re.escape(name)}=([^;]+)", cookie or "")
    return urllib.parse.unquote(m.group(1)) if m else ""


def pr_web_cookie() -> str:
    raw = env("PR_COOKIE") or env("PR_TOKEN") or env("PRSOCIAL_WEB_TOKEN")
    if not raw:
        sys.exit("ERROR: isi PR_TOKEN (JWT sesi pr.social tumbal) atau "
                 "PR_COOKIE. Lihat README (jangan kirim di chat).")
    return raw if "=" in raw.split(";")[0] else f"token={raw}"


def ig_from_cookie() -> IGWeb:
    cookie = env("IG_COOKIE")
    username = env("IG_USERNAME", required=True).lstrip("@").lower()
    # Rotasi cookie hanya disimpan balik kalau sumbernya config
    # lokal; env var menang atas config, menulis ke config tidak
    # akan kepakai run berikutnya.
    persist = not os.environ.get("IG_COOKIE")
    if cookie:
        return IGWeb(username, _cookie_value(cookie, "sessionid"),
                     _cookie_value(cookie, "csrftoken"),
                     full_cookie=cookie, persist=persist)
    return IGWeb(username, env("IG_SESSIONID", required=True),
                 env("IG_CSRFTOKEN"),
                 persist=not os.environ.get("IG_SESSIONID"))


class PrWeb:
    """Sesi web pr.social akun tumbal (cookie token=JWT)."""

    def __init__(self):
        self.cookie = pr_web_cookie()

    def call(self, method: str, path: str, body: dict | None = None,
             timeout: int = 15):  # v4.1 fetch/start/api-check 15
        return http_json(method, f"{WEB_BASE}/api{path}",
                         headers={"Cookie": self.cookie,
                                  "Referer": f"{WEB_BASE}/cabinet"},
                         body=body if body is not None else
                         ({} if method == "POST" else None),
                         timeout=timeout)

    def me(self):
        return self.call("GET", "/auth/me")

    def socials(self):
        return self.call("GET", "/profile/socials")

    def available(self, action: str | None = None, limit: int = 50,
                  offset: int = 0, platform: str = "instagram"):
        q = {"platform": platform, "sort": "reward", "limit": limit}
        if action:
            q["action"] = action
        if offset:
            q["offset"] = offset
        return self.call("GET", "/tasks/available?" +
                         urllib.parse.urlencode(q))

    def api_check_enabled(self):
        return self.call("GET", "/tasks/api-check-enabled")

    def start(self, task_id):
        return self.call("POST", f"/tasks/{task_id}/start", {})

    def api_check(self, task_id):
        return self.call("POST", f"/tasks/{task_id}/api-check", {})

    def cancel(self, task_id):
        return self.call("POST", f"/tasks/{task_id}/cancel", {},
                         timeout=15)  # v4.1 timeout cancel 15

    def cancel_verified(self, task_id, retries: int = 4):
        """Cancel WAJIB terverifikasi. v4.0 sukses HANYA 2xx +
        ok/success eksplisit, atau NOT_ACTIVE terbukti
        (2xx/404/409 + teks). 200 {"error":...}/HTML/500
        NOT_ACTIVE TIDAK terkonfirmasi. Return (ok, detail)."""
        detail = ""
        for attempt in range(1, retries + 1):
            try:
                status, res = self.cancel(task_id)
            except Exception as e:
                status, res = 0, {"error": f"network: {e}"}
            if not isinstance(res, dict):
                res = {"error": str(res)}
            detail = f"HTTP {status}, {result_text(res)}"
            if _pr_response_ok(status, res):
                log(f"cancel tugas {task_id} TERKONFIRMASI ({detail})")
                return True, detail
            if _pr_not_active(status, res):
                log(f"cancel tugas {task_id} TERKONFIRMASI tidak aktif "
                    f"lagi ({detail})")
                return True, detail
            log(f"cancel tugas {task_id} percobaan {attempt}/{retries} "
                f"belum terkonfirmasi ({detail})")
            if attempt < retries:
                time.sleep(attempt)  # v4.1 retry cancel 1/2/3
        return False, detail

    def history(self, status: str | None = None, limit: int = 100,
                timeout: int = 30):
        q = {"limit": limit}
        if status:
            q["status"] = status
        return self.call("GET", "/tasks/my/history?" +
                         urllib.parse.urlencode(q), timeout=timeout)

    def summary(self, timeout: int = 30):
        return self.call("GET", "/tasks/my/summary", timeout=timeout)

    def submit_proof(self, task_id, png: Path):
        boundary = "----prsocial" + hashlib.md5(
            str(time.time()).encode()).hexdigest()
        data = png.read_bytes()
        body = (f"--{boundary}\r\nContent-Disposition: form-data; "
                f'name="screenshot"; filename="{png.name}"\r\n'
                f"Content-Type: image/png\r\n\r\n").encode() + data + \
               f"\r\n--{boundary}--\r\n".encode()
        req = urllib.request.Request(
            f"{WEB_BASE}/api/tasks/{task_id}/submit", data=body,
            method="POST",
            headers={"User-Agent": UA, "Cookie": self.cookie,
                     "Referer": f"{WEB_BASE}/cabinet",
                     "Content-Type":
                     f"multipart/form-data; boundary={boundary}"})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.status, _parse(r.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as e:
            return e.code, _parse(e.read().decode("utf-8", "replace"))
        except urllib.error.URLError as e:
            return 0, {"error": "network", "detail": str(e.reason)}


def _reward(task: dict) -> float:
    try:
        return float(task.get("worker_reward") or
                     task.get("cost_per_task") or 0)
    except (TypeError, ValueError):
        return 0.0


def _task_url(task: dict) -> str:
    for k in ("url", "target_url", "link", "target_link"):
        if task.get(k):
            return str(task[k])
    return ""


# ============================================================ AUTO-WD
# Metode/minimum/fee terverifikasi FAQ resmi pr.social (2026-12-26):
# USDT BEP20 min $0.10, USDT TON min $2, GRAM min $2, TRX min $5,
# fee none, security hold 5 menit, 1 request pending sekaligus,
# email wajib confirmed, 2FA (kalau aktif) konfirmasi pakai kode.
# Endpoint withdraw TIDAK ada di API publik dan tidak terdokumentasi;
# script mencoba kandidat endpoint web berurutan dan BERHENTI di
# respons pertama yang bukan 404/405 (anti dobel-submit). Belum
# teruji live: saldo tumbal di bawah minimum saat fitur dibuat.
# Metode payout yang SUDAH tersimpan di akun pr.social dipakai duluan
# (Ajayy 2026-12-26: "kan udah"); alamat manual di menu hanya
# fallback kalau akun belum punya metode tersimpan.

WD_METHODS = {
    "usdt_bep20": {"label": "USDT BEP20", "min": 0.10, "fee": 0.0,
                   "coin": "USDT", "network": "BEP20"},
    "usdt_ton": {"label": "USDT TON", "min": 2.0, "fee": 0.0,
                 "coin": "USDT", "network": "TON"},
    "gram": {"label": "GRAM (TON)", "min": 2.0, "fee": 0.0,
             "coin": "GRAM", "network": "TON"},
    "trx": {"label": "TRX", "min": 5.0, "fee": 0.0,
            "coin": "TRX", "network": "TRC20"},
}
# Kandidat GET info wallet/metode tersimpan (read-only).
# v2.7: endpoint TERBUKTI dari flow web dibaca DULU (auth/me,
# cabinet/dashboard, tasks/my/summary — sama yang dipakai saldo/
# sync), baru kandidat wallet. Endpoint submit WD belum bisa
# dipetakan dari sesi web tanpa kredensial di log; kandidat
# dipertahankan karena Termux terbukti kadang bisa, tapi hasil
# submit WAJIB dicocokkan ke riwayat server (anti dobel) dan
# labelnya jujur "belum terverifikasi", bukan klaim sinkron.
WD_INFO_PATHS = ("/auth/me", "/cabinet/dashboard",
                 "/tasks/my/summary", "/wallet", "/wallet/methods",
                 "/wallet/payouts", "/cabinet/wallet",
                 "/payout/methods", "/payouts",
                 "/withdraw/methods", "/finance/wallet",
                 "/profile/payout")
# Kandidat POST submit withdraw. Urutan berhenti di non-404/405.
WD_POST_PATHS = ("/wallet/withdraw", "/cabinet/wallet/withdraw",
                 "/payouts", "/wallet/payouts", "/withdraw",
                 "/finance/withdraw", "/cabinet/withdraw")


def _mask_addr(addr: str) -> str:
    a = (addr or "").strip()
    if len(a) <= 12:
        return a[:3] + "***" if a else "-"
    return f"{a[:6]}...{a[-4:]}"


def _wd_config() -> dict:
    cfg = load_config()
    method = str(os.environ.get("WD_METHOD") or
                 cfg.get("WD_METHOD") or "usdt_bep20").strip().lower()
    if method not in WD_METHODS:
        method = "usdt_bep20"
    try:
        threshold = float(os.environ.get("WD_THRESHOLD") or
                          cfg.get("WD_THRESHOLD") or
                          WD_METHODS[method]["min"])
    except (TypeError, ValueError):
        threshold = WD_METHODS[method]["min"]
    threshold_raw = threshold
    threshold = max(threshold, WD_METHODS[method]["min"])
    enabled_raw = os.environ.get("WD_ENABLED")
    if enabled_raw is None:
        enabled_raw = cfg.get("WD_ENABLED", False)
    enabled = enabled_raw is True or str(enabled_raw).lower() in (
        "1", "true", "yes", "on")
    return {"enabled": enabled, "method": method,
            "address": str(os.environ.get("WD_ADDRESS") or
                           cfg.get("WD_ADDRESS") or "").strip(),
            "threshold": threshold,
            "threshold_raw": threshold_raw}


def _save_wd_config(**kw) -> None:
    data = dict(load_config())
    data.update(kw)
    save_config_atomic(data)


def _wd_effective_threshold(cfg: dict, method: str) -> float:
    """Ambang efektif: ambang yang diatur, tapi tidak pernah di
    bawah minimum metode yang benar-benar dipakai (mis. metode
    tersimpan USDT TON min $2, ambang diatur $0.10 -> efektif $2).
    Tanpa ini auto-WD akan submit di bawah minimum dan ditolak."""
    return max(float(cfg.get("threshold_raw",
                             cfg.get("threshold") or 0)),
               WD_METHODS[method]["min"])


def _warn_wd_threshold(cfg: dict, method: str,
                       source: str = "") -> float:
    """Tampilkan peringatan kalau ambang efektif naik karena
    minimum metode; return ambang efektif."""
    effective = _wd_effective_threshold(cfg, method)
    diatur = float(cfg.get("threshold_raw",
                           cfg.get("threshold") or 0))
    if effective > diatur:
        meta = WD_METHODS[method]
        log(f"PERINGATAN auto-WD: ambang diatur ${diatur:.2f} di "
            f"bawah minimum {meta['label']}"
            f"{f' ({source})' if source else ''} "
            f"${meta['min']:.2f} — ambang efektif otomatis naik "
            f"ke ${effective:.2f}. Saldo harus mencapai "
            f"${effective:.2f} dulu baru auto-WD submit.")
    return effective


def _valid_address(method: str, addr: str) -> bool:
    a = (addr or "").strip()
    if method == "usdt_bep20":
        return bool(re.fullmatch(r"0x[0-9a-fA-F]{40}", a))
    if method == "trx":
        return bool(re.fullmatch(r"T[1-9A-HJ-NP-Za-km-z]{33}", a))
    # TON / GRAM: friendly 48 char base64url (UQ/EQ/kQ/0Q...) atau
    # raw form 0:<64 hex> / -1:<64 hex>.
    return bool(re.fullmatch(r"[A-Za-z0-9_-]{48}", a)
                or re.fullmatch(r"-?\d+:[0-9a-fA-F]{64}", a))


def _find_saved_payout(obj, depth: int = 0):
    """Cari metode payout tersimpan di respons wallet/dashboard.

    Return dict {method, address} atau None. Hanya menerima alamat
    yang valid untuk metodenya; nilai tidak pernah di-log penuh."""
    if depth > 6:
        return None
    if isinstance(obj, dict):
        blob_keys = " ".join(obj.keys()).lower()
        if any(k in blob_keys for k in ("deposit", "example",
                                        "sample", "demo")):
            return None  # alamat deposit/contoh bukan payout
        addr = ""
        for k in ("address", "wallet_address", "payout_address",
                  "destination", "wallet", "to_address"):
            v = obj.get(k)
            if isinstance(v, str) and len(v.strip()) >= 20:
                addr = v.strip()
                break
        if addr:
            hint = " ".join(str(obj.get(k) or "") for k in
                            ("method", "coin", "currency", "network",
                             "type", "name", "label")).lower()
            _hint_words = set(re.findall(r"[a-z0-9]+", hint))
            for key, meta in WD_METHODS.items():
                if (meta["coin"].lower() in _hint_words and
                        meta["network"].lower() in _hint_words) or \
                        (key in _hint_words or
                         set(key.split("_")) <= _hint_words):
                    if _valid_address(key, addr):
                        return {"method": key, "address": addr}
            # Tanpa hint: tebak format HANYA yang unambiguous
            # (BEP20 0x.., TRX T..). TON 48-char generik bisa
            # nyangkut string lain -> wajib hint metode.
            for key in ("usdt_bep20", "trx"):
                if _valid_address(key, addr):
                    return {"method": key, "address": addr}
        for v in obj.values():
            found = _find_saved_payout(v, depth + 1)
            if found:
                return found
    elif isinstance(obj, list):
        for v in obj:
            found = _find_saved_payout(v, depth + 1)
            if found:
                return found
    return None


_WD_PENDING_WORDS = ("pending", "processing", "in_queue", "queued",
                     "on_hold", "security_hold", "in_progress",
                     "waiting", "in_review", "under_review")
_WD_PAID_WORDS = ("paid", "completed", "success", "done", "sent")
_WD_REJECTED_WORDS = ("rejected", "cancelled", "canceled", "failed",
                      "declined", "returned", "refunded", "error")
# v2.6: status WD server dicek DULU sebelum cooldown lokal.
# Cache fetch 60 detik; tombol manual memaksa cek segar.
_WD_SERVER_CACHE = {"ts": 0.0, "saved": None, "info": None,
                    "entries": [], "reachable": False,
                    "profile": None}
WD_RECHECK_SEC = 300          # pending/belum terdeteksi: cek ulang 5 mnt
WD_RECHECK_MAX_SEC = 1800     # backoff belum-terdeteksi maks 30 mnt
WD_REJECTED_GAP_SEC = 300     # ditolak: jeda 5 mnt, dana balik saldo


def _wd_status_norm(raw: str):
    s = str(raw or "").lower()
    if any(w in s for w in _WD_REJECTED_WORDS):
        return "DITOLAK"
    if any(w in s for w in _WD_PENDING_WORDS):
        return "PENDING"
    if any(w in s for w in _WD_PAID_WORDS):
        return "PAID"
    return None


def _wd_parse_ts(v):
    """Epoch detik dari angka (detik/ms) atau string ISO. None
    kalau tidak kebaca — jujur, tidak ditebak."""
    n = _fnum(v)
    if n is not None and n > 1e9:
        return n / 1000.0 if n > 1e12 else n
    if isinstance(v, str) and v.strip():
        txt = v.strip().replace("Z", "+00:00")
        try:
            dt = datetime.fromisoformat(txt)
        except ValueError:
            for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M",
                        "%d.%m.%Y %H:%M", "%Y-%m-%d"):
                try:
                    dt = datetime.strptime(txt, fmt)
                    break
                except ValueError:
                    dt = None
            if dt is None:
                return None
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc).astimezone()
        return dt.timestamp()
    return None


def _wd_entry_id(obj: dict):
    for k in ("payout_id", "withdrawal_id", "withdraw_id",
              "transaction_id", "tx_id", "request_id", "id"):
        v = obj.get(k)
        if v is not None and str(v).strip():
            return str(v)
    return ""


def _collect_wd_entries(obj, depth: int = 0, ctx: bool = False,
                        out: list | None = None) -> list:
    """Kumpulkan entri payout/withdraw dari respons wallet.
    Hanya objek konteks payout/withdraw (status + amount), biar
    status tugas tidak ikut terbaca. Bentuk tidak dikenal =
    daftar kosong = BELUM TERDETEKSI, bukan tebakan paid."""
    out = [] if out is None else out
    if depth > 6:
        return out
    if isinstance(obj, dict):
        keys = " ".join(obj.keys()).lower()
        status_raw = str(obj.get("status") or obj.get("state") or "")
        norm = _wd_status_norm(status_raw)
        amount = None
        for k in ("amount", "sum", "value", "net_amount",
                  "payout_amount"):
            amount = _fnum(obj.get(k))
            if amount is not None:
                break
        if norm and amount is not None and (ctx or any(
                k in keys for k in ("payout", "withdraw"))):
            ts = None
            for k in ("created_at", "submitted_at", "date",
                      "timestamp", "ts", "paid_at", "completed_at",
                      "processed_at", "updated_at", "time"):
                ts = _wd_parse_ts(obj.get(k))
                if ts is not None:
                    break
            method = " ".join(str(obj.get(k) or "") for k in
                              ("method", "coin", "currency",
                               "network", "type", "label", "name")
                              ).strip()
            reason = ""
            for k in ("reason", "error", "message", "comment",
                      "note"):
                if obj.get(k):
                    reason = str(obj[k])[:200]
                    break
            out.append({"id": _wd_entry_id(obj), "status": norm,
                        "raw_status": status_raw[:60],
                        "amount": amount, "method": method[:80],
                        "ts": ts, "reason": reason})
        for k, v in obj.items():
            child_ctx = ctx or any(h in str(k).lower() for h in
                                   ("payout", "withdraw"))
            _collect_wd_entries(v, depth + 1, child_ctx, out)
    elif isinstance(obj, list):
        for v in obj:
            _collect_wd_entries(v, depth + 1, ctx, out)
    return out


def _find_wd_state(obj, depth: int = 0, ctx: bool = False):
    """Kompat lama: 'pending'|'paid'|'rejected'|None dari entri
    payout. Logika utama v2.6 pakai _collect_wd_entries +
    pencocokan, bukan fungsi ini."""
    entries = _collect_wd_entries(obj, depth, ctx)
    if any(e["status"] == "PENDING" for e in entries):
        return "pending"
    if any(e["status"] == "PAID" for e in entries):
        return "paid"
    if any(e["status"] == "DITOLAK" for e in entries):
        return "rejected"
    return None


def _match_wd_entry(entries: list, local: dict | None):
    """Cocokkan entri server ke WD lokal yang ditunggu: id kalau
    tersimpan, kalau tidak jumlah + waktu submit. Paid lama yang
    tidak cocok TIDAK membersihkan pending baru."""
    if not local or not entries:
        return None
    local_id = str(local.get("id") or local.get("wd_id") or "")
    if local_id:
        for e in entries:
            if e.get("id") and str(e["id"]) == local_id:
                return e
        return None
    amount = _fnum(local.get("amount"))
    local_ts = _fnum(local.get("ts"))
    if amount is None or not local_ts:
        return None
    now = time.time()
    cands = []
    for e in entries:
        if e.get("amount") is None or e.get("ts") is None:
            continue
        if abs(float(e["amount"]) - amount) > 0.02:
            continue
        # Entri server lahir sesaat sebelum catatan lokal;
        # toleransi 1 jam. Paid lama (hari kemarin) tidak cocok.
        if float(e["ts"]) < local_ts - 3600:
            continue
        if float(e["ts"]) > now + 86400:
            continue
        cands.append(e)
    if not cands:
        return None
    return max(cands, key=lambda e: float(e["ts"]))


def _fetch_wd_server(pr, force: bool = False) -> dict:
    """Fetch read-only info wallet: metode tersimpan + entri WD.
    Cache 60 detik kecuali force (tombol manual)."""
    now = time.time()
    if (not force and pr is not None
            and _WD_SERVER_CACHE.get("profile")
            == _effective_profile()
            and now - float(_WD_SERVER_CACHE.get("ts") or 0) < 60
            and _WD_SERVER_CACHE.get("ts")):
        return dict(_WD_SERVER_CACHE)
    saved = None
    info = None
    entries: list = []
    reachable = False
    if pr is not None:
        for path in WD_INFO_PATHS:
            try:
                status, data = pr.call("GET", path)
            except Exception:
                continue
            if status != 200 or not isinstance(data, dict):
                continue
            reachable = True
            if info is None and any(
                    k in json.dumps(data)[:2000].lower()
                    for k in ("bep20", "gram", "trx")):
                info = data
            entries.extend(_collect_wd_entries(data))
            saved = saved or _find_saved_payout(data)
            if saved and entries:
                break
    seen = set()
    uniq = []
    for e in entries:
        key = (e.get("id"), e.get("status"), e.get("amount"),
               e.get("ts"))
        if key not in seen:
            seen.add(key)
            uniq.append(e)
    result = {"ts": now, "saved": saved, "info": info,
              "entries": uniq, "reachable": reachable,
              "profile": _effective_profile()}
    _WD_SERVER_CACHE.update(result)
    return dict(result)


def _saved_payout_method(pr: "PrWeb"):
    """Cek metode payout tersimpan + status WD server (read-only).
    Return (saved|None, info|None, wd_state)."""
    got = _fetch_wd_server(pr)
    entries = got["entries"]
    if any(e["status"] == "PENDING" for e in entries):
        state = "pending"
    elif any(e["status"] == "PAID" for e in entries):
        state = "paid"
    elif any(e["status"] == "DITOLAK" for e in entries):
        state = "rejected"
    else:
        state = None
    return got["saved"], got["info"], state


def _reconcile_wd_server(pr=None, force: bool = False) -> dict:
    """v2.6: vonis status WD dari server DULU, baru cooldown lokal.

    - PAID cocok (id / jumlah+waktu) -> pending/unknown/cooldown
      dibersihkan seketika, WD berikutnya boleh jalan.
    - DITOLAK cocok -> bersih + jeda 5 menit.
    - PENDING server -> tahan submit baru (anti dobel), cek
      ulang 5 menit.
    - BELUM TERDETEKSI + pending lokal -> tahan anti dobel, cek
      ulang 5 menit naik bertahap maks 30 menit. Tidak submit
      sebelum vonis server / reset manual.
    Return dict status (tanpa alamat penuh; _saved internal)."""
    st = load_state()
    now = time.time()
    pend = st.get("wd_pending") if isinstance(
        st.get("wd_pending"), dict) else None
    unk = st.get("wd_unknown") if isinstance(
        st.get("wd_unknown"), dict) else None
    local = pend or unk
    prev = st.get("wd_server") if isinstance(
        st.get("wd_server"), dict) else {}
    next_check = float(st.get("wd_next_check") or
                       prev.get("next_check_ts") or 0)
    # Throttle cek ulang: pending/belum-terdeteksi dicek tiap
    # 5-30 menit, bukan tiap checkpoint. Tombol manual force.
    if local and not force and next_check > now and prev:
        return {**prev, "hold": True, "_saved": None,
                "cleared": "", "from_cache": True}
    got = _fetch_wd_server(pr, force=force)
    entries = got["entries"]
    matched = _match_wd_entry(entries, local)
    latest = None
    if entries:
        latest = max(entries, key=lambda e: float(e["ts"] or 0))
    any_pending = next((e for e in entries
                        if e["status"] == "PENDING"), None)
    shown = matched or any_pending or latest
    if matched:
        status = matched["status"]
    elif any_pending:
        status = "PENDING"
    elif latest:
        status = latest["status"]
    else:
        status = "BELUM TERDETEKSI"
    cleared = ""
    hold = False
    detail = ""
    if matched and status == "PAID":
        st.pop("wd_pending", None); st.pop("wd_unknown", None)
        st.pop("wd_cooldown_until", None)
        st.pop("wd_next_check", None)
        st.pop("wd_check_backoff", None)
        st["wd_last_paid"] = {"ts": now,
                              "amount": matched.get("amount"),
                              "id": matched.get("id") or ""}
        cleared = "paid"
        next_check = 0
        detail = (f"WD paid terdeteksi di server "
                  f"({_fmt_wib(now)} WIB), cooldown dibersihkan")
        log(f"auto-WD: {detail}")
        local = None
    elif matched and status == "DITOLAK":
        st.pop("wd_pending", None); st.pop("wd_unknown", None)
        st.pop("wd_check_backoff", None)
        st["wd_cooldown_until"] = now + WD_REJECTED_GAP_SEC
        st["wd_next_check"] = now + WD_REJECTED_GAP_SEC
        cleared = "rejected"
        next_check = now + WD_REJECTED_GAP_SEC
        detail = ("WD ditolak server"
                  + (f": {matched['reason']}" if matched.get("reason")
                     else "")
                  + f", bersih, coba lagi {_fmt_wib(next_check)} WIB")
        log(f"auto-WD: {detail}")
        local = None
    elif status == "PENDING":
        hold = True
        next_check = now + WD_RECHECK_SEC
        st["wd_next_check"] = next_check
        st.pop("wd_check_backoff", None)
        # Cooldown lama (mis. 24 jam v2.5) tidak dipakai lagi:
        # yang berlaku cek ulang 5 menit.
        if float(st.get("wd_cooldown_until") or 0) > next_check:
            st.pop("wd_cooldown_until", None)
        detail = (f"WD masih pending di server, cek ulang "
                  f"{_fmt_wib(next_check)} WIB")
    elif local:
        # Ada pending/unknown lokal tapi server belum memberi
        # vonis yang cocok: anti dobel tetap, cek ulang pendek.
        status = "BELUM TERDETEKSI"
        hold = True
        prev_backoff = float(st.get("wd_check_backoff") or 0)
        backoff = (WD_RECHECK_SEC if prev_backoff < WD_RECHECK_SEC
                   else min(prev_backoff * 2, WD_RECHECK_MAX_SEC))
        st["wd_check_backoff"] = backoff
        next_check = now + backoff
        st["wd_next_check"] = next_check
        if float(st.get("wd_cooldown_until") or 0) > next_check:
            st.pop("wd_cooldown_until", None)
        detail = (f"status WD belum terdeteksi di server, cek "
                  f"ulang {_fmt_wib(next_check)} WIB (anti dobel)")
    else:
        next_check = 0
        st.pop("wd_next_check", None)
        st.pop("wd_check_backoff", None)
        detail = ("belum ada entri WD terdeteksi di server"
                  if status == "BELUM TERDETEKSI" else
                  f"entri WD terakhir di server: {status}")
    srv = {
        "status": status,
        "matched": bool(matched),
        "amount": (shown or {}).get("amount") if shown else
                  (local or {}).get("amount"),
        "method": str((shown or {}).get("method") or
                      (local or {}).get("method") or ""),
        "entry_id": str((shown or {}).get("id") or ""),
        "raw_status": str((shown or {}).get("raw_status") or ""),
        "submit_ts": float((local or {}).get("ts") or
                           (shown or {}).get("ts") or 0),
        "checked_ts": now,
        "next_check_ts": next_check,
        "detail": detail,
        "reachable": bool(got["reachable"]),
    }
    st["wd_server"] = srv
    save_state(st)
    if cleared == "paid":
        _wd_record("paid", detail)
    elif cleared == "rejected":
        _wd_record("rejected", detail, next_check)
    return {**srv, "hold": hold, "cleared": cleared,
            "_saved": got["saved"], "from_cache": False}


def check_wd_status(pr=None, force: bool = True) -> dict:
    """Cek status WD server sekarang (tombol manual / menu
    Termux). Return dict aman ditampilkan (tanpa alamat)."""
    if pr is None and (env("PR_TOKEN") or env("PR_COOKIE")):
        pr = PrWeb()
    srv = _reconcile_wd_server(pr, force=force)
    srv.pop("_saved", None)
    return srv


def _extract_wd_id(res: dict) -> str:
    """Id WD dari respons submit kalau server memberikannya,
    buat pencocokan persis deteksi paid/ditolak."""
    found = [""]

    def walk(obj, depth=0):
        if found[0] or depth > 5:
            return
        if isinstance(obj, dict):
            keys = " ".join(obj.keys()).lower()
            if any(k in keys for k in ("payout", "withdraw")):
                wid = _wd_entry_id(obj)
                if wid:
                    found[0] = wid
                    return
            for v in obj.values():
                walk(v, depth + 1)
        elif isinstance(obj, list):
            for v in obj:
                walk(v, depth + 1)

    if isinstance(res, dict):
        walk(res)
    return found[0]


def _wd_amount(balance: float) -> float:
    """Floor ke sen tanpa float error (0.29*100=28.999.. -> 0.28)."""
    from decimal import Decimal, ROUND_DOWN
    return float(Decimal(str(balance)).quantize(
        Decimal("0.01"), rounding=ROUND_DOWN))


def _classify_wd_failure(status: int, res: dict):
    """Klasifikasi gagal submit WD. Return (kind, cooldown_detik,
    pesan_blocked|None). AUDIT 2026-12-27: kata 'kode/confirm/
    email' terlalu luas (gagal biasa bisa jadi blocked permanen);
    network/5xx = status TIDAK TAHU (request mungkin tercatat)
    -> jangan submit ulang sebelum vonis server. v2.6 cooldown
    dipendekin semua: unknown/pending/insufficient/minimum cek
    ulang 5 menit, gagal generik 15 menit, rate hormati
    retry_after cap 1 jam."""
    text = json.dumps(res).lower()
    if status == 0 or status >= 500:
        return "unknown", 300, None
    if any(k in text for k in ("2fa", "two-factor", "two_factor",
                               "verification code", "kode verifikasi",
                               "email code", "otp")):
        return "2fa", 0, "butuh konfirmasi kode email/2FA"
    if any(k in text for k in ("email_not_confirmed",
                               "email not confirmed",
                               "confirm your email",
                               "verify your email")):
        return "email", 0, "email akun belum confirmed"
    if any(k in text for k in ("invalid address", "invalid_address",
                               "wrong address", "address is invalid")):
        return "address", 0, "alamat payout ditolak server"
    if any(k in text for k in ("pending", "already have",
                               "in progress", "active withdrawal")):
        return "pending", 300, None
    if any(k in text for k in ("insufficient", "not enough",
                               "low balance")):
        return "insufficient", 300, None
    if any(k in text for k in ("minimum", "too small", "min_amount",
                               "below min")):
        return "minimum", 300, None
    if status == 429 or "rate" in text or "too many" in text:
        ra = res.get("retry_after") or res.get("retry_after_min")
        secs = int(ra) * (60 if res.get("retry_after_min") else 1) \
            if str(ra or "").isdigit() else 3600
        return "rate", max(60, min(secs, 3600)), None
    return "failed", 900, None


class _WdLock:
    """Lock file anti dobel-submit antar proses (auto + menu jalan
    barengan). Stale >10 menit diambil alih."""

    def __enter__(self):
        self.path = _runs_dir() / "wd.lock"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            if time.time() - self.path.stat().st_mtime > 600:
                self.path.unlink()
        except OSError:
            pass
        try:
            fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, str(os.getpid()).encode())
            os.close(fd)
            self.ok = True
        except FileExistsError:
            self.ok = False
        return self

    def __exit__(self, *exc):
        if getattr(self, "ok", False):
            try:
                self.path.unlink()
            except OSError:
                pass
        return False


def _wd_payload(method: str, address: str, amount: float) -> dict:
    meta = WD_METHODS[method]
    return {"method": method, "coin": meta["coin"],
            "currency": meta["coin"], "network": meta["network"],
            "address": address, "wallet_address": address,
            "amount": amount, "sum": amount}


def maybe_auto_withdraw(pr: "PrWeb", balance: float,
                        dry_run: bool = False,
                        force_check: bool = False) -> str:
    """Submit WD sekali kalau saldo >= ambang & auto-WD aktif.

    v2.6 (audit cooldown 2026-12-28): status WD SERVER dicek
    DULU sebelum cooldown lokal — paid cocok langsung
    membersihkan cooldown/pending (tidak lagi nahan buta sampai
    jam cooldown habis), ditolak bersih + jeda 5 menit, pending
    server tahan anti dobel + cek ulang 5 menit, belum
    terdeteksi tahan anti dobel + cek ulang 5-30 menit.
    Cooldown pendek: submit sukses tanpa cooldown 24 jam,
    gagal generik 15 menit, unknown/pending/insufficient/
    minimum cek ulang 5 menit, endpoint 404 15 menit, rate
    hormati retry_after cap 1 jam.
    Tetap: lock file anti dobel antar proses, saldo segar
    sebelum submit, metode cair-sekarang diprioritaskan,
    klasifikasi gagal sempit, blokir 2FA/email/alamat berhenti
    sampai beres manual.
    Return: off/below/no_method/pending/cooldown/blocked/
    submitted/failed/unknown/dry_run."""
    cfg = _wd_config()
    if not cfg["enabled"] and not dry_run:
        return "off"
    with _WdLock() as lock:
        if not lock.ok and not dry_run:
            log("auto-WD: proses lain sedang submit, skip (anti dobel)")
            return "pending"
        return _maybe_auto_withdraw_locked(
            pr, balance, cfg, dry_run, force_check=force_check)


def _maybe_auto_withdraw_locked(pr, balance, cfg, dry_run,
                                force_check: bool = False):
    st = load_state()
    now = time.time()
    has_local = bool(st.get("wd_pending") or st.get("wd_unknown"))
    has_cooldown = float(st.get("wd_cooldown_until") or 0) > now
    # Saldo di bawah ambang + tidak ada yang ditunggu: tidak
    # perlu fetch server tiap checkpoint. Tapi kalau ada
    # pending/cooldown, server tetap dicek duluan walau saldo
    # kecil — paid harus membersihkan cooldown seketika.
    if (balance < cfg["threshold"] and not dry_run
            and not force_check and not has_local
            and not has_cooldown and not st.get("wd_blocked")):
        return "below"
    srv = _reconcile_wd_server(pr, force=force_check)
    saved = srv.get("_saved")
    st = load_state()
    now = time.time()
    if st.get("wd_blocked") and not dry_run:
        log(f"auto-WD diblokir: {st['wd_blocked']} — selesaikan manual "
            f"di dashboard, lalu menu Auto WD untuk aktifkan lagi")
        _wd_record("blocked", str(st["wd_blocked"]))
        return "blocked"
    if srv.get("hold") and not dry_run:
        nxt = float(srv.get("next_check_ts") or 0)
        log(f"auto-WD: {srv.get('detail') or srv.get('status')}")
        if srv.get("status") == "PENDING":
            _wd_record("pending", str(srv.get("detail") or ""),
                       nxt or None)
            return "pending"
        _wd_record("unknown", str(srv.get("detail") or ""),
                   nxt or None)
        return "unknown"
    if float(st.get("wd_cooldown_until") or 0) > now and not dry_run:
        _until = _fmt_wib(float(st["wd_cooldown_until"]))
        log(f"auto-WD tahan dulu: cooldown sampai {_until} WIB "
            f"(jeda pendek sesudah gagal/ditolak; status server "
            f"sudah dicek: {srv.get('status')})")
        _wd_record("cooldown", f"cooldown sampai {_until} WIB",
                   float(st["wd_cooldown_until"]))
        return "cooldown"
    if balance < cfg["threshold"] and not dry_run:
        return "below"
    # Saldo segar: jangan percaya angka basi pemanggil.
    if not dry_run:
        try:
            _s, me = pr.me()
            fresh = _fnum((me.get("user") or me).get("balance"))
            if fresh is not None:
                balance = fresh
        except Exception:
            pass
    # v2.4: freeze estimasi ledger INFO saja, bukan gerbang.
    # Samakan Termux terbukti bisa: submit saldo total floor sen,
    # server yang vonis freeze/insufficient.
    _ready = _wd_ready(balance)
    if _ready["beku"] > 0:
        log(f"auto-WD info freeze estimasi beku ${_ready['beku']:.4f} "
            f"siap ${_ready['siap']:.4f} (ledger, bukan vonis) — "
            f"tetap submit saldo total ${balance:.4f}, server vonis")
    candidates = []
    # v4.0 alamat manual user TIDAK dikalahkan tebakan saved payout.
    if cfg["address"]:
        candidates.append((cfg["method"], cfg["address"],
                           "config manual"))
    if saved:
        candidates.append((saved["method"], saved["address"],
                           "tersimpan di akun (tebakan, belum "
                           "terverifikasi)"))
    if not candidates:
        log("auto-WD: saldo cukup tapi tidak ada metode payout "
            "tersimpan di akun dan alamat manual kosong — atur di "
            "menu Auto WD atau simpan metode di dashboard pr.social")
        return "no_method"
    chosen = None
    for method, address, source in candidates:
        if not _valid_address(method, address):
            log(f"auto-WD: alamat {WD_METHODS[method]['label']} "
                f"({source}) tidak valid formatnya "
                f"({_mask_addr(address)}), dilewati")
            continue
        thr = _wd_effective_threshold(cfg, method)
        if balance >= thr and _wd_amount(balance) >= \
                WD_METHODS[method]["min"]:
            chosen = (method, address, source, thr)
            break
        if chosen is None:
            chosen = (method, address, source, thr)
    if chosen is None:
        return "no_method"
    method, address, source, threshold = chosen
    meta = WD_METHODS[method]
    _warn_wd_threshold(cfg, method, source)
    if balance < threshold:
        return "below"
    amount = _wd_amount(balance)
    if amount < meta["min"]:
        return "below"
    log(f"auto-WD (endpoint submit belum terverifikasi): saldo "
        f"${balance:.4f} >= ambang ${threshold:.2f}, "
        f"metode {meta['label']} ({source}) ke {_mask_addr(address)}, "
        f"jumlah ${amount:.2f}, fee ${meta['fee']:.2f}")
    if dry_run:
        log("auto-WD DRY-RUN (endpoint belum terverifikasi): "
            "tidak submit apa pun. Payload yang akan "
            f"dikirim: method={method} coin={meta['coin']} "
            f"network={meta['network']} "
            f"address={_mask_addr(address)} amount={amount:.2f}")
        return "dry_run"
    payload = _wd_payload(method, address, amount)
    last = ""
    for path in WD_POST_PATHS:
        try:
            status, res = pr.call("POST", path, payload)
        except Exception as e:
            status, res = 0, {"error": f"network: {e}"}
        if not isinstance(res, dict):
            res = {"error": str(res)}
        last = f"HTTP {status}, {result_text(res)}"
        _biz = any(k in last.lower() for k in
                   ("wallet not found", "insufficient",
                    "invalid address", "minimum", "2fa",
                    "email", "pending", "already", "not enough",
                    "low balance", "too small", "below min"))
        if not _biz and (status in (404, 405, 501) or any(
                k in last.lower() for k in
                ("route not found", "endpoint not found",
                 "unknown endpoint", "no such route",
                 "method not allowed", "cannot post",
                 "no route"))):
            continue  # route bukan ini; respons bisnis berhenti
        # Respons pertama non-404/405 = berhenti, jangan coba lain
        # (request mungkin sudah tercatat; anti dobel-submit).
        _wd_id = _extract_wd_id(res)
        _wd_code = str(res.get("code") or
                       res.get("status") or "").lower()
        _wd_evidence = bool(
            status in (200, 201, 202) and not res.get("error")
            and res.get("ok") is not False
            and res.get("success") is not False
            and (_wd_id or _wd_code in
                 ("pending", "processing", "queued", "on_hold",
                  "security_hold", "in_progress", "waiting",
                  "in_review", "created", "submitted")))
        if _wd_evidence:
            st = load_state()
            # v2.6: simpan id WD buat pencocokan paid/ditolak,
            # TANPA cooldown 24 jam — pending + cek server
            # ulang 5 menit yang berlaku.
            st["wd_pending"] = {"ts": now, "amount": amount,
                                "method": method,
                                "id": _extract_wd_id(res),
                                "address_masked": _mask_addr(address),
                                "source": source, "detail": last}
            st.pop("wd_cooldown_until", None)
            st.pop("wd_blocked", None)
            st.pop("wd_unknown", None)
            st.pop("wd_check_backoff", None)
            st["wd_next_check"] = now + WD_RECHECK_SEC
            save_state(st)
            ledger({"event": "auto_wd_submitted", "amount": amount,
                    "method": method,
                    "address_masked": _mask_addr(address),
                    "source": source, "detail": last})
            _wd_record("submitted", last, now + WD_RECHECK_SEC)
            log(f"auto-WD TERKIRIM (bukti id/status server; "
                f"endpoint belum terverifikasi) ${amount:.2f} "
                f"{meta['label']} ke "
                f"{_mask_addr(address)}. Security hold 5 menit lalu "
                f"antre payout; status paid dicek ke server tiap "
                f"5 menit, bukan cooldown 24 jam.")
            return "submitted"
        if status in (200, 201, 202):
            # 2xx tanpa bukti id/status pending ({} / success:false
            # / ok polos): BUKAN terkirim, status tidak tahu,
            # anti dobel, jangan POST kandidat berikut.
            kind, cooldown, blocked_msg = "unknown", 300, None
            last += " (2xx tanpa bukti WD, belum terverifikasi)"
        else:
            kind, cooldown, blocked_msg = _classify_wd_failure(
                status, res)
        st = load_state()
        if blocked_msg:
            st["wd_blocked"] = f"{blocked_msg} ({last})"
            save_state(st)
            ledger({"event": "auto_wd_blocked_2fa", "kind": kind,
                    "detail": last})
            _wd_record("blocked", f"{blocked_msg} ({last})")
            log(f"auto-WD berhenti: {blocked_msg}. Selesaikan manual "
                f"di dashboard (Wallet -> Withdraw), lalu aktifkan "
                f"lagi di menu Auto WD.")
            return "blocked"
        if kind == "unknown":
            st["wd_unknown"] = {"ts": now, "amount": amount,
                                "method": method, "detail": last}
        if kind == "pending":
            st["wd_pending"] = {"ts": now, "amount": amount,
                                "method": method,
                                "id": _extract_wd_id(res),
                                "source": "server: pending ada",
                                "detail": last}
        if kind in ("unknown", "pending"):
            # Bukan cooldown buta: cek status server ulang
            # 5 menit, anti dobel sampai ada vonis.
            st.pop("wd_cooldown_until", None)
            st["wd_next_check"] = now + cooldown
        else:
            st["wd_cooldown_until"] = now + cooldown
        st["wd_last_failure"] = last
        save_state(st)
        ledger({"event": "auto_wd_failed", "kind": kind,
                "detail": last})
        _wd_record("unknown" if kind == "unknown" else
                   ("pending" if kind == "pending" else "failed"),
                   f"{kind}: {last}", now + cooldown)
        log(f"auto-WD gagal ({kind}), "
            f"{'cek status server ulang' if kind in ('unknown', 'pending') else 'cooldown'} "
            f"{cooldown // 60} menit: {last}")
        return "unknown" if kind == "unknown" else \
            ("pending" if kind == "pending" else "failed")
    st = load_state()
    st["wd_cooldown_until"] = now + 15 * 60
    st["wd_last_failure"] = "semua kandidat endpoint 404/405: " + last
    save_state(st)
    ledger({"event": "auto_wd_failed", "detail": st["wd_last_failure"]})
    _wd_record("failed", st["wd_last_failure"], now + 15 * 60)
    log("auto-WD gagal: endpoint withdraw tidak ketemu (semua "
        "kandidat 404/405), cooldown 15 menit. Submit manual di "
        "dashboard Wallet -> Withdraw.")
    return "failed"


def cmd_auto_wd(args) -> int:
    """Menu/CLI Auto WD: atur metode/alamat/ambang/on-off + dry-run.
    Metode tersimpan di akun selalu dicek dan dipakai duluan."""
    cfg = _wd_config()
    print("=== Auto WD ===")
    for key, meta in WD_METHODS.items():
        print(f"  {meta['label']:<12} minimum ${meta['min']:.2f} "
              f"fee ${meta['fee']:.2f}")
    print("  Security hold 5 menit, 1 request pending sekaligus, "
          "email wajib confirmed, 2FA aktif = konfirmasi kode.")
    saved = None
    if env("PR_TOKEN") or env("PR_COOKIE"):
        try:
            with spinner("cek metode payout tersimpan di akun..."):
                saved, _, _wd_state = _saved_payout_method(PrWeb())
        except Exception as e:
            log(f"cek metode tersimpan gagal: {e}")
    if saved:
        meta = WD_METHODS[saved["method"]]
        print(f"  Metode tersimpan di akun: {meta['label']} ke "
              f"{_mask_addr(saved['address'])} (dipakai duluan, "
              f"tidak perlu isi alamat)")
    else:
        print("  Metode tersimpan di akun: tidak ketemu / belum ada "
              "(alamat manual di bawah jadi fallback)")
    print(f"  Status auto-WD : {'AKTIF' if cfg['enabled'] else 'nonaktif'}")
    print(f"  Metode manual  : {WD_METHODS[cfg['method']]['label']}")
    print(f"  Alamat manual  : {_mask_addr(cfg['address'])}")
    print(f"  Ambang diatur  : "
          f"${cfg.get('threshold_raw', cfg['threshold']):.2f}")
    _wd_method = saved["method"] if saved else cfg["method"]
    _wd_source = "tersimpan di akun" if saved else "config manual"
    _wd_effective = _wd_effective_threshold(cfg, _wd_method)
    print(f"  Ambang efektif : ${_wd_effective:.2f} "
          f"({WD_METHODS[_wd_method]['label']}, {_wd_source})")
    if _wd_effective > float(cfg.get("threshold_raw",
                                     cfg["threshold"])):
        print(paint(
            f"  PERINGATAN: ambang diatur di bawah minimum "
            f"{WD_METHODS[_wd_method]['label']} "
            f"(${WD_METHODS[_wd_method]['min']:.2f}) — ambang "
            f"efektif otomatis naik ke ${_wd_effective:.2f}. "
            f"Auto-WD baru submit kalau saldo mencapai itu.",
            "yellow"))
    st = load_state()
    if st.get("wd_pending"):
        print(f"  WD pending     : {st['wd_pending']}")
    if st.get("wd_blocked"):
        print(f"  WD diblokir    : {st['wd_blocked']}")
    # v2.6 STATUS WD SERVER (Termux parity kartu Saldo APK)
    det = _wd_detail()
    print(f"  STATUS WD SERVER: {det['server_status']}"
          + (f" ${float(det['server_amount']):.2f}"
             if det.get("server_amount") is not None else "")
          + (f" {det['server_method']}" if det.get("server_method")
             else ""))
    if det.get("server_submit_wib"):
        print(f"    submit {det['server_submit_wib']} WIB"
              + (f", cek terakhir {det['server_checked_wib']} WIB"
                 if det.get("server_checked_wib") else "")
              + (f", cek berikutnya {det['server_next_check_wib']} WIB"
                 if det.get("server_next_check_wib") else ""))
    if det.get("server_detail"):
        print(f"    {det['server_detail']}")
    if getattr(args, "dry_run", False):
        balance = float(getattr(args, "balance", 0) or 0)
        if not balance and (env("PR_TOKEN") or env("PR_COOKIE")):
            pr = PrWeb()
            _, me = pr.me()
            user = me.get("user") or me
            balance = float(user.get("balance") or 0)
            print(f"  Saldo sekarang : ${balance:.4f}")
            return 0 if maybe_auto_withdraw(pr, balance,
                                            dry_run=True) else 0
        print("  Dry-run tanpa saldo/token: tidak ada yang disubmit.")
        return 0
    if not sys.stdin.isatty():
        print("  (non-interaktif: hanya status di atas)")
        return 0
    print("  1. Aktifkan auto-WD")
    print("  2. Nonaktifkan auto-WD")
    print("  3. Atur metode + alamat manual (fallback)")
    print("  4. Atur ambang")
    print("  5. Tes kering (dry-run, tidak submit)")
    print("  6. CEK STATUS WD SEKARANG (paksa cek server)")
    print("  0. Kembali")
    try:
        choice = input("Pilih nomor: ").strip()
    except (EOFError, KeyboardInterrupt):
        print()
        return 0
    if choice == "1":
        st.pop("wd_blocked", None)
        save_state(st)
        _save_wd_config(WD_ENABLED=True)
        print("Auto-WD AKTIF. Di mode auto, tiap cek saldo >= ambang "
              "langsung submit sekali.")
    elif choice == "2":
        _save_wd_config(WD_ENABLED=False)
        print("Auto-WD nonaktif.")
    elif choice == "3":
        keys = list(WD_METHODS)
        for i, k in enumerate(keys, 1):
            print(f"  {i}. {WD_METHODS[k]['label']} "
                  f"(min ${WD_METHODS[k]['min']:.2f})")
        try:
            pick = input("Metode manual nomor: ").strip()
            addr = input("Alamat wallet (Enter = pakai lama): ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        method = keys[int(pick) - 1] if pick.isdigit() and \
            1 <= int(pick) <= len(keys) else cfg["method"]
        addr = addr or cfg["address"]
        if addr and not _valid_address(method, addr):
            print(f"Alamat tidak valid untuk "
                  f"{WD_METHODS[method]['label']}, tidak disimpan.")
            return 1
        _save_wd_config(WD_METHOD=method, WD_ADDRESS=addr)
        print(f"Tersimpan: {WD_METHODS[method]['label']} ke "
              f"{_mask_addr(addr)} (fallback; metode tersimpan di "
              f"akun tetap dipakai duluan)")
    elif choice == "4":
        try:
            raw = input(f"Ambang USD (minimum metode "
                        f"${WD_METHODS[cfg['method']]['min']:.2f}): "
                        ).strip()
            threshold = float(raw)
        except (EOFError, KeyboardInterrupt, ValueError):
            print("Ambang tidak valid.")
            return 1
        _save_wd_config(WD_THRESHOLD=threshold)
        _eff = max(threshold, WD_METHODS[_wd_method]["min"])
        print(f"Ambang diatur ${threshold:.2f}, ambang efektif "
              f"${_eff:.2f} ({WD_METHODS[_wd_method]['label']}, "
              f"{_wd_source})")
        if _eff > threshold:
            print(paint(
                f"PERINGATAN: di bawah minimum "
                f"{WD_METHODS[_wd_method]['label']} — efektif "
                f"otomatis naik ke ${_eff:.2f}.", "yellow"))
    elif choice == "5":
        return cmd_auto_wd(type("A", (), {"dry_run": True,
                                          "balance": 0})())
    elif choice == "6":
        srv = check_wd_status(force=True)
        print(f"STATUS WD SERVER: {srv.get('status')}"
              + (f" ${float(srv['amount']):.2f}"
                 if srv.get("amount") is not None else "")
              + (f" {srv['method']}" if srv.get("method") else ""))
        if srv.get("detail"):
            print(f"  {srv['detail']}")
        if srv.get("next_check_ts"):
            print(f"  cek berikutnya "
                  f"{_fmt_wib(float(srv['next_check_ts']))} WIB")
    return 0


def cookie_health_check() -> tuple:
    """Cek kesehatan cookie pr.social + IG (read-only).
    Return (status, pesan): status ok/dead/blocked/error.
    dead/blocked = berhenti jelas; error endpoint = peringatan saja,
    bukan vonis."""
    try:
        pr = PrWeb()
        status, me = pr.me()
        user = me.get("user") or me
        if status != 200 or not user.get("username"):
            return ("dead", f"PERINGATAN cookie pr.social DITOLAK "
                            f"HTTP {status} - sesi mati, setup ulang")
    except Exception as e:
        return ("error", f"PERINGATAN cek cookie pr.social gagal "
                         f"({type(e).__name__}), lanjut hati-hati")
    try:
        ig = ig_from_cookie()
        _user = ig.current_user()
        who = (_user.get("username") or "").lower()
        if _user.get("status") == "unknown" or not who:
            return ("ok", "cookie pr.social sehat; sesi IG "
                          "sehat-tidak-tahu (homepage 200 tanpa "
                          "tanda login) - lanjut, bukan vonis mati")
    except IGSuspended as e:
        _mark_suspended(load_state(), str(e), "health-check")
        return ("suspended", f"PERINGATAN akun IG SUSPEND: {e} - "
                             f"STOP profil ini, {_suspend_suggestion()}")
    except IGSessionDead as e:
        return ("dead", f"PERINGATAN cookie IG MATI: {e} - ambil "
                        f"cookie baru lalu menu Setup. Tips: cookie "
                        f"dari browser yang sama, jangan logout, "
                        f"jangan pakai di tempat lain, IP/VPN "
                        f"jangan loncat")
    except (IGBlocked, IGChallenge) as e:
        return ("blocked", f"PERINGATAN IG block/challenge: {e} - "
                           f"STOP aksi sampai bersih")
    except Exception as e:
        return ("error", f"PERINGATAN cek cookie IG error "
                         f"({type(e).__name__}: {e}), bukan vonis spam")
    if who and who != ig.username:
        return ("dead", f"PERINGATAN sesi IG @{who} tidak cocok "
                        f"IG_USERNAME @{ig.username} - setup ulang")
    return ("ok", f"cookie sehat: pr.social + IG @{who or '?'} hidup")


def cmd_cookies_check(_args) -> int:
    pr = PrWeb()
    status, me = pr.me()
    user = me.get("user") or me
    if status != 200 or not user.get("username"):
        log(f"pr.social sesi DITOLAK HTTP {status}: "
            f"{me.get('error') or 'tidak ada user'}")
        return 1
    log(f"pr.social sesi hidup: @{user.get('username')}, "
        f"status {user.get('status')}, saldo {money(user.get('balance'))}")
    _, soc = pr.socials()
    for a in soc.get("accounts") or []:
        log(f"  terhubung: {a.get('platform')} @{a.get('username')} "
            f"status={a.get('status')}")
    _, en = pr.api_check_enabled()
    _en = en.get('enabled', en.get('api_check_enabled'))
    log(f"api-check otomatis: {'aktif' if _en else 'tidak aktif'}")
    ig = ig_from_cookie()
    try:
        who = _ig_health_gate(ig)
    except IGSuspended as e:
        _mark_suspended(load_state(), str(e), "cookies-check")
        log(f"IG SUSPEND: {e} -> {_suspend_suggestion()}")
        return 4
    except IGSessionDead as e:
        log(f"IG COOKIE MATI: {e}")
        return 1
    except (IGBlocked, IGChallenge) as e:
        log(f"IG BLOCK/CHALLENGE: {e} -> STOP, jangan aksi "
            f"sampai bersih")
        return 3
    except IGEndpointError as e:
        log(f"IG endpoint error (bukan vonis spam): {e}")
        return 2
    if not who:
        log("IG sesi sehat-tidak-tahu (homepage 200 tanpa tanda "
            "login) - lanjut, bukan vonis mati")
        return 0
    log(f"IG sesi hidup sebagai @{who or '?'}")
    if who and who != ig.username:
        log(f"PERINGATAN: sesi IG @{who} != IG_USERNAME @{ig.username}")
        return 1
    return 0


def cmd_list_tasks_web(args) -> int:
    pr = PrWeb()
    mode = _resolve_action_mode(args)
    if mode is None:
        return 2
    status, tasks, counts = _fetch_available(
        pr, None if mode == "mix" else mode)
    if mode in ("follow", "like"):
        tasks = [t for t in tasks if _norm_action(t) == mode]
    log(f"mode aksi: {_action_mode_label(mode)}")
    log(f"tugas IG tersedia: {len(tasks)} "
        f"({_breakdown_text(_task_breakdown(tasks, counts))})")
    for t in tasks[:20]:
        log(f"  id={t.get('id')} action={t.get('action')} "
            f"reward=${_reward(t)} url={_task_url(t)[:80]}")
    return 0 if status == 200 else 1


def cmd_balance_web(_args) -> int:
    # Lewat _log_balance: saldo tampil + auto-WD ikut dicek sekali
    # (pengaman audit penuh), hasil tampil di STATUS menu.
    return 0 if _log_balance() is not None else 1


def make_proof(url: str, task_id) -> Path | None:
    """Screenshot asli halaman target (sesi IG) via playwright-core.

    Proof unik per tugas: hash dicek beda dari semua proof sebelumnya;
    kalau sama, ambil ulang dengan viewport/scroll beda. Gagal = None
    (tugas di-cancel, tidak submit proof palsu)."""
    helper = HERE / "proof_screenshot.mjs"
    if not helper.exists() or not env("IG_COOKIE"):
        log("proof screenshot tidak bisa dibuat (helper/IG_COOKIE "
            "tidak ada)")
        return None
    outdir = HERE / "runs" / "proofs"
    outdir.mkdir(parents=True, exist_ok=True)
    seen = {hashlib.md5(p.read_bytes()).hexdigest()
            for p in outdir.glob("*.png")}
    for attempt in range(3):
        out = outdir / f"task{task_id}-{int(time.time())}.png"
        envv = {**os.environ, "IG_COOKIE": env("IG_COOKIE"),
                "PROOF_SCROLL": str(attempt * 350),
                "PROOF_W": str(430 + attempt * 17)}
        r = subprocess.run(["node", str(helper), url, str(out)],
                           env=envv, capture_output=True, text=True,
                           timeout=120)
        if r.returncode != 0 or not out.exists():
            log(f"proof gagal: {(r.stderr or r.stdout)[:200]}")
            return None
        h = hashlib.md5(out.read_bytes()).hexdigest()
        if h not in seen:
            log(f"proof unik: {out.name} md5={h[:10]}")
            return out
        log("proof duplikat hash, ambil ulang beda framing")
        out.unlink(missing_ok=True)
    return None


def _pending_cancel_ids(st: dict) -> list:
    ids = []
    if st.get("active_task_id"):
        ids.append(st["active_task_id"])
    for tid in st.get("pending_cancel") or []:
        if tid not in ids:
            ids.append(tid)
    return ids


def _mark_active(st: dict, task_id) -> None:
    """Catat tugas aktif di state SEGERA setelah start sukses, supaya
    crash/Ctrl+C/HP mati pun run berikutnya tahu ada yang nyangkut."""
    st["active_task_id"] = task_id
    save_state(st)


def _clear_active(st: dict, task_id) -> None:
    if st.get("active_task_id") == task_id:
        st.pop("active_task_id", None)
    st["pending_cancel"] = [t for t in (st.get("pending_cancel") or [])
                            if t != task_id]
    save_state(st)


def _cancel_or_record(pr: "PrWeb", st: dict, task_id,
                      reason: str) -> bool:
    """Cancel terverifikasi; gagal = catat pending_cancel di state,
    run berikutnya WAJIB membersihkan dulu sebelum ambil tugas baru."""
    ok, detail = pr.cancel_verified(task_id)
    ledger({"event": "web_cancel", "task_id": task_id, "ok": ok,
            "reason": reason, "detail": detail})
    if ok:
        _clear_active(st, task_id)
    else:
        pend = st.get("pending_cancel") or []
        if task_id not in pend:
            pend.append(task_id)
        st["pending_cancel"] = pend
        save_state(st)
        log(f"PERINGATAN: cancel tugas {task_id} BELUM terkonfirmasi "
            f"({detail}); dicatat pending_cancel, run berikutnya "
            f"membersihkan dulu sebelum ambil tugas baru")
    return ok


def _cleanup_pending(pr: "PrWeb", st: dict) -> bool:
    """Bersihkan tugas nyangkut dari run sebelumnya. False = masih
    ada yang belum terkonfirmasi cancel, JANGAN ambil tugas baru."""
    for tid in _pending_cancel_ids(st):
        log(f"tugas nyangkut {tid} dari run sebelumnya -> cancel dulu")
        if not _cancel_or_record(pr, st, tid, "cleanup run sebelumnya"):
            return False
    return True


# ------------------------------------------------- v3.4 active task
# Screenshot Ajayy 2026-12-29 06:37: start ditolak HTTP 400 "You
# already have an active task" tapi log bilang "keduluan orang"
# (kata "already" di daftar slot_gone), 5 kandidat dicoba sia-sia,
# loop gagal tanpa henti. Yang ngeblokir tugas aktif akun sendiri
# di server, bukan slot orang.

_ACTIVE_STATUS = {"in_progress", "inprogress", "active", "started",
                  "ongoing", "sedang_dikerjakan"}


def _is_active_task_error(status: int, err: str, code: str = "") -> bool:
    """Start ditolak karena akun ini masih punya tugas aktif."""
    low = str(err or "").lower()
    if str(code or "").upper() in ("ACTIVE_TASK", "TASK_ACTIVE",
                                    "ALREADY_ACTIVE"):
        return True
    return status in (400, 409) and (
        "already have an active task" in low
        or ("active task" in low and "cancel" in low))


def _is_slot_gone_error(status: int, err: str) -> bool:
    """Slot tugas itu sendiri hilang/keduluan. Kata "already" polos
    DICABUT (v3.4): dia juga ada di pesan active-task akun sendiri.
    Hanya frasa spesifik soal tugasnya yang dihitung."""
    low = str(err or "").lower()
    return status in (400, 404, 409) and any(
        k in low for k in
        ("taken", "slot", "not available", "no longer",
         "already taken", "already completed", "already finished",
         "already claimed",
         "full", "limit reached", "exhausted"))


def _history_item_age(item: dict):
    """Umur detik dari started/created/updated, None tidak tahu."""
    nodes = [item] + [item[k] for k in ("task", "assignment", "meta")
                      if isinstance(item.get(k), dict)]
    for node in nodes:
        for k in ("started_at", "created_at", "updated_at",
                  "assigned_at", "ts", "timestamp"):
            v = node.get(k)
            if v is None or v == "":
                continue
            try:
                if isinstance(v, (int, float)) or str(
                        v).strip().replace(".", "", 1).isdigit():
                    ts = float(v)
                    if ts > 1e12:
                        ts /= 1000.0
                else:
                    ts = datetime.fromisoformat(
                        str(v).replace("Z", "+00:00")).timestamp()
                return max(0.0, time.time() - ts)
            except Exception:
                continue
    return None


def _server_active_task_ids(pr: "PrWeb") -> list:
    """[(id, umur_detik|None)] tugas in_progress menurut server.
    Id tugas didahulukan dari id completion."""
    out, seen = [], set()
    for kwargs in ({"status": "in_progress", "limit": 20},
                   {"limit": 100}):
        try:
            _status, hist = pr.history(**kwargs)
        except Exception:
            continue
        for item in _extract_history_items(hist):
            if _task_status_text(item) not in _ACTIVE_STATUS:
                continue
            tid = item.get("task_id") or \
                item.get("assignment_id") or item.get("order_id")
            if tid is None and isinstance(item.get("task"), dict):
                tid = item["task"].get("id")
            if tid is None:
                tid = item.get("id")
            if tid is not None and str(tid) not in seen:
                seen.add(str(tid))
                out.append((tid, _history_item_age(item)))
        if out:
            break
    return out


def _free_server_active_slot(pr: "PrWeb", st: dict) -> tuple:
    """Bebaskan slot HANYA tugas terbukti milik bot (pending/
    active lokal) atau cukup tua >10 menit. Tugas manual web /
    runner lain yang masih muda TIDAK dibatalkan membabi buta.
    Return (bebas, ketemu)."""
    items = _server_active_task_ids(pr)
    if not items:
        return False, False
    lokal = {str(t) for t in _pending_cancel_ids(st)}
    eligible = [(tid, age) for tid, age in items
                if str(tid) in lokal
                or (age is not None and age > 600)]
    if not eligible:
        log("tugas aktif di server "
            + ", ".join(str(t) for t, _a in items)
            + " belum terbukti milik bot / belum >10 menit — "
              "TIDAK dibatalkan bot; kalau itu tugas manual/"
              "runner lain biarkan, kalau nyangkut cancel manual "
              "di my tasks")
        return False, True
    for tid, age in eligible:
        log(f"tugas aktif nyangkut milik bot id={tid}"
            + (f" umur {int(age)}s" if age is not None else
               " (tercatat lokal)")
            + " -> cancel terverifikasi dulu")
        if not _cancel_or_record(pr, st, tid,
                                 "active task nyangkut di server"):
            return False, True
    return True, True


# ------------------------------------------------- v3.5 token dtsg
# Kegagalan token deterministik: tugas yang sama jangan dipilih
# lagi putaran berikut (cancel mengembalikan dia ke pool, sort
# reward terbesar memenangkannya lagi = loop start->cancel).
# Blacklist sementara task_id+target 45 menit di state cooldown,
# error token identik 3x beruntun = cooldown panjang jujur,
# outcome token_missing tidak dihitung gagal tugas (POST belum
# terkirim, slot gate tidak terbakar).

def _token_blacklist_key(task_id, target: str = "") -> str:
    return f"{task_id}|{str(target or '').lower()}"


def _token_blacklisted(st: dict, task_id, target: str = "") -> bool:
    bl = st.get("token_blacklist") or {}
    exp = float(bl.get(_token_blacklist_key(task_id, target)) or 0)
    return exp > time.time()


def _blacklist_token_task(st: dict, task_id,
                          target: str = "",
                          reason: str = "token_missing") -> None:
    bl = dict(st.get("token_blacklist") or {})
    now = time.time()
    bl = {k: v for k, v in bl.items() if float(v or 0) > now}
    bl[_token_blacklist_key(task_id, target)] = now + 45 * 60
    st["token_blacklist"] = bl
    st["token_blacklist_reason"] = reason
    save_state(st)


def _streak_decayed(st: dict, count_key: str, ts_key: str) -> int:
    """Streak lama >24 jam dianggap 0 (decay v4.0)."""
    n = int(st.get(count_key) or 0)
    ts = float(st.get(ts_key) or 0)
    if n and ts and time.time() - ts > 86400:
        return 0
    return n


def _record_token_missing(st: dict,
                          kind: str = "token dtsg hilang") -> float:
    """Rem error identik + decay 24 jam. Return wait detik."""
    n = _streak_decayed(st, "token_missing_streak",
                        "token_missing_last_ts") + 1
    st["token_missing_streak"] = n
    st["token_missing_last_ts"] = time.time()
    save_state(st)
    if n >= 3:
        log(f"{kind} {n}x beruntun: cooldown 30 menit, "
            f"cek IP/VPN stabil + challenge di aplikasi IG; "
            f"bukan cookie mati, jangan setup ulang cookie")
        return 1800.0
    return 300.0


def _clear_token_missing(st: dict) -> None:
    if st.get("token_missing_streak") or \
            st.get("token_missing_last_ts"):
        st["token_missing_streak"] = 0
        st.pop("token_missing_last_ts", None)
        save_state(st)


def _generic_blacklisted(st: dict, task_id, target: str = "") -> bool:
    bl = st.get("generic_blacklist") or {}
    exp = float(bl.get(_token_blacklist_key(task_id, target)) or 0)
    return exp > time.time()


def _record_generic_failure(st: dict, task_id,
                            target: str = "") -> int:
    """Counter gagal generik pre-resolve per tugas; 3x =
    blacklist sementara 45 menit (bukan diulang tiap 60 dtk)."""
    key = _token_blacklist_key(task_id, target)
    counts = dict(st.get("generic_fail_counts") or {})
    n = int(counts.get(key) or 0) + 1
    counts[key] = n
    st["generic_fail_counts"] = counts
    if n >= 3:
        bl = {k: v for k, v in
              (st.get("generic_blacklist") or {}).items()
              if float(v or 0) > time.time()}
        bl[key] = time.time() + 45 * 60
        st["generic_blacklist"] = bl
    save_state(st)
    return n


# ------------------------------------------------- brutal + awet
# Tujuan: throughput maksimal TAPI akun/sesi awet berhari-hari.
# Bukan istirahat panjang (ditolak Ajayy): pola burst manusiawi,
# budget per jam, ramp akun baru, reaksi adaptif ke sinyal block.
# Semua bisa dimatikan: menu 16 / --tanpa-brutal-awet (override
# manual brutal murni, risiko ditanggung pengguna).

_BA_CACHE: dict = {"ts": 0.0, "val": None}


def brutal_awet_enabled(args=None) -> bool:
    """v4.1 cache 2 detik: dulu load_state dari disk belasan
    kali per tugas. Toggle live tetap kebaca (cache pendek +
    save_state mengosongkan cache)."""
    if args is not None and getattr(args, "tanpa_brutal_awet", False):
        return False
    now = time.monotonic()
    if _BA_CACHE["val"] is not None and now - _BA_CACHE["ts"] < 2.0:
        return _BA_CACHE["val"]
    val = bool(load_state().get("brutal_awet", True))
    _BA_CACHE.update(ts=now, val=val)
    return val


def _human_wait(lo: float, hi: float) -> float:
    """Jeda terdistribusi lognormal (kebanyakan cepat, sesekali
    lebih lama) persis ritme manusia, bukan uniform rata robot.
    Median di bawah tengah rentang: rata-rata tetap cepat."""
    lo, hi = float(lo), float(hi)
    if hi <= lo:
        return lo
    median = lo + (hi - lo) * 0.28
    v = random.lognormvariate(math.log(median), 0.40)
    return max(lo, min(hi, v))


def _tempo_factor(st: dict) -> float:
    """Faktor perlambatan sementara sesudah sinyal block; naik
    lagi sendiri sesudah masa adaptif lewat."""
    if time.time() < float(st.get("tempo_factor_until") or 0):
        return max(1.0, float(st.get("tempo_factor") or 1.0))
    return 1.0


def _next_task_wait(st: dict, lo: int, hi: int) -> tuple:
    """(detik, label) jeda antar tugas berikutnya.

    v4.1: preset Kilat/Brutal (lo<45) jeda antar tugas ikut
    skala kontinu _wait_ranges (Kilat 0,2-1 dtk supaya TOTAL
    jeda tugas sukses 3-6 dtk; Brutal 4-8 dtk), bukan lagi
    uniform preset penuh yang ditumpuk di atas pre/post/api.
    Cepat/Aman (lo>=45): uniform/lognormal lo-hi pilihan
    pengguna persis seperti lama. Brutal+Awet ON: burst +
    micro-pause ikut skala (Kilat 5-10, Brutal 10-20,
    Cepat/Aman 20-45 dtk)."""
    if lo >= 45:
        a_lo, a_hi = float(lo), float(hi)
    else:
        a_lo, a_hi = _wait_ranges(lo)["antar"]
    if not brutal_awet_enabled():
        return random.uniform(a_lo, a_hi), "jeda antar tugas"
    factor = _tempo_factor(st)
    count = int(st.get("burst_count") or 0) + 1
    target = int(st.get("burst_target") or 0)
    if target < 8 or target > 12:
        target = random.randint(8, 12)
    if count >= target:
        st["burst_count"] = 0
        st["burst_target"] = random.randint(8, 12)
        save_state(st)
        mp = ((5, 10) if lo < 15 else (10, 20) if lo < 45
              else (20, 45))
        pause = random.uniform(*mp) * factor
        return pause, (f"micro-pause sesudah burst {target} tugas "
                       f"(brutal+awet)")
    st["burst_count"] = count
    st["burst_target"] = target
    save_state(st)
    return _human_wait(a_lo, a_hi) * factor, "jeda antar tugas"


def _session_age_hours() -> float | None:
    cfg = load_config()
    ts = cfg.get("IG_COOKIE_SAVED_AT")
    if not ts and cfg.get("IG_COOKIE"):
        try:
            ts = config_file().stat().st_mtime
        except Exception:
            ts = None
    try:
        return max(0.0, (time.time() - float(ts)) / 3600) if ts else None
    except Exception:
        return None


def _total_verified_actions(st: dict) -> int:
    total = 0
    for key in ("follow_stats", "like_stats"):
        stats = st.get(key) or {}
        total += sum(int(v or 0) for v in stats.values())
    return total


def _experience_total(st: dict) -> int:
    """Pengalaman akun buat ramp: ambil yang terbesar dari aksi
    terverifikasi bot, sukses ledger, dan total tugas server
    (semua tugas/dibayar dari summary). Akun lama yang baru ganti
    cookie/sesi tidak boleh dihukum ramp akun baru."""
    vals = [_total_verified_actions(st),
            int(st.get("server_total_tasks") or 0),
            int(st.get("server_paid_tasks") or 0)]
    try:
        vals.append(int(_ledger_stats().get("sukses") or 0))
    except Exception:
        pass
    return max(vals)


FOLLOW_HOURLY_CAP = 65  # budget bot sendiri, keputusan Ajayy 2026-12-28
LIKE_HOURLY_CAP = 60    # budget like terpisah, konservatif


def _ramp_caps(st: dict) -> tuple:
    """(cap_follow, cap_like, label) per jam.

    Cap = tier tertinggi dari umur sesi DAN pengalaman akun.
    Pengalaman dari server/ledger: >=150 tugas = berpengalaman
    full 65/60 walau cookie baru (kasus nyata: 171 tugas server
    tapi sesi 0,2j dulu kena cap 24), >=100 lantai 60/55,
    >=50 lantai 49/45. Sesi baru di akun baru tetap diramp.
    Brutal+Awet OFF = override manual, selalu full."""
    if not brutal_awet_enabled():
        return FOLLOW_HOURLY_CAP, LIKE_HOURLY_CAP, "override manual"
    total = _experience_total(st)
    if total >= 150:
        return (FOLLOW_HOURLY_CAP, LIKE_HOURLY_CAP,
                f"akun berpengalaman {total} tugas")
    age = _session_age_hours()
    if age is None:
        caps, label = (49, 45), "umur sesi tidak diketahui"
    elif age < 6:
        caps, label = (32, 30), f"sesi baru {age:.1f}j"
    elif age < 24:
        caps, label = (49, 45), f"sesi {age:.1f}j"
    elif age < 72:
        caps, label = (60, 55), f"sesi {age:.1f}j"
    else:
        caps, label = (FOLLOW_HOURLY_CAP, LIKE_HOURLY_CAP), \
            f"sesi {age:.1f}j"
    if total >= 100:
        caps = (max(caps[0], 60), max(caps[1], 55))
        label += f", {total} tugas"
    elif total >= 50:
        caps = (max(caps[0], 49), max(caps[1], 45))
        label += f", {total} tugas"
    return caps[0], caps[1], label


def _action_budget(st: dict, action: str) -> dict:
    """Budget aksi 1 jam terakhir: used/cap/wait/reset_dalam."""
    now = time.time()
    cap_f, cap_l, _ = _ramp_caps(st)
    cap = cap_f if action == "follow" else cap_l
    log_ts = sorted(float(t) for t in (st.get(f"{action}_log") or [])
                    if now - float(t) < 3600)
    # v4.1 lantai 60 dtk dibuang: tidur sesuai sisa reset beneran.
    wait = max(0.0, log_ts[0] + 3600 - now) \
        if len(log_ts) >= cap and log_ts else 0.0
    reset = max(0.0, log_ts[0] + 3600 - now) if log_ts else 0.0
    return {"used": len(log_ts), "cap": cap, "wait": wait,
            "reset_in": reset}


def _budget_line(st: dict) -> str:
    f = _action_budget(st, "follow")
    l = _action_budget(st, "like")
    _, _, label = _ramp_caps(st)
    override = (" [override sadar risiko: cap maks bot 65 > "
                "batas server 50/jam, fetch bisa kosong kena "
                "jeda server]"
                if FOLLOW_HOURLY_CAP > 50 else "")
    return (f"follow {f['used']}/{f['cap']} jam ini, "
            f"like {l['used']}/{l['cap']} ({label}){override}")


ACTION_MODES = ("mix", "follow", "like")


def _norm_action_mode(value) -> str:
    """Normalisasi mode aksi pengguna: mix|follow|like.

    Alias CLI/menu (follow-only/like-only/all) diterima; nilai
    tidak dikenal jatuh ke mix (default lama follow-first)."""
    v = str(value or "").strip().lower().replace("_", "-")
    if v in ("follow", "follow-only", "followonly"):
        return "follow"
    if v in ("like", "like-only", "likeonly"):
        return "like"
    return "mix"


def action_mode(st: dict | None = None) -> str:
    """Mode aksi tersimpan per profil (state per profil).

    mix = follow dulu, like kalau follow kosong (perilaku lama);
    follow = Follow only; like = Like only (buat tes like)."""
    st = load_state() if st is None else st
    return _norm_action_mode(st.get("action_mode"))


def _action_mode_label(mode: str) -> str:
    return {"mix": "Mix (follow dulu)",
            "follow": "Follow only",
            "like": "Like only"}[_norm_action_mode(mode)]


def _set_action_mode(mode: str, st: dict | None = None) -> str:
    mode = _norm_action_mode(mode)
    st = load_state() if st is None else st
    st["action_mode"] = mode
    save_state(st)
    return mode


def _live_settings(args, lo, hi, mode):
    """v3.2: setting berlaku LIVE. Loop auto/run-loop yang
    ditandai live_settings (menu Termux + APK) membaca ulang
    jeda/mode/brutal/manasin/tanpa-like dari state tiap putaran,
    jadi ubah chip/toggle saat bot jalan berlaku tugas
    berikutnya tanpa STOP->START. CLI --jeda eksplisit tidak
    ditandai, jadi tidak ditimpa state basi.
    Return (lo, hi, mode, berubah: bool)."""
    if not getattr(args, "live_settings", False):
        return lo, hi, mode, False
    st = load_state()
    changed = False
    raw = st.get("auto_jeda")
    try:
        nlo, nhi = parse_jeda(f"{int(raw[0])}-{int(raw[1])}")
        if (nlo, nhi) != (lo, hi):
            lo, hi, changed = nlo, nhi, True
    except Exception:
        pass
    nmode = action_mode(st)
    if nmode != mode:
        mode, changed = nmode, True
    # flag args awal tidak boleh mengunci toggle live:
    # brutal/manasin/tanpa-like murni dari state sekarang.
    for attr, key, default in (
            ("tanpa_brutal_awet", "brutal_awet", True),
            ("tanpa_manasin", "manasin", True)):
        want = not bool(st.get(key, default))
        if bool(getattr(args, attr, False)) != want:
            setattr(args, attr, want)
            changed = True
    want_tl = bool(st.get("tanpa_like", False))
    if bool(getattr(args, "tanpa_like", False)) != want_tl:
        args.tanpa_like = want_tl
        changed = True
    return lo, hi, mode, changed


def _resolve_action_mode(args=None, st: dict | None = None) -> str | None:
    """Mode efektif: flag CLI --follow-only/--like-only/--mix
    menang; lalu --action follow/like lama; terakhir setting
    tersimpan per profil. None = flag bentrok (--action beda
    dengan mode CLI), pemanggil berhenti dengan pesan jelas."""
    cli = getattr(args, "action_mode", None) if args is not None else None
    act = getattr(args, "action", None) if args is not None else None
    if cli:
        mode = _norm_action_mode(cli)
        if act in ("follow", "like") and act != mode:
            log(f"--action {act} bentrok dengan mode "
                f"{_action_mode_label(mode)}; pilih salah satu")
            return None
        return mode
    if act in ("follow", "like"):
        return act
    return action_mode(st)


def _mode_action_want(mode: str) -> str:
    """Mode -> action_want internal _run_one_web_detail."""
    return "all" if _norm_action_mode(mode) == "mix" \
        else _norm_action_mode(mode)


def _like_only_active(st: dict) -> bool:
    """Like-only SEMENTARA sesudah feedback_required follow,
    bukan permanen. State lama like_only=True dimigrasi jadi
    1 jam dari pertama kali terlihat."""
    until = float(st.get("like_only_until") or 0)
    if st.get("like_only") and not until:
        until = time.time() + 3600
        st["like_only_until"] = until
        st["like_only"] = False
        save_state(st)
    return time.time() < until


def _record_block(st: dict, action: str, err: str,
                  challenge: bool = False) -> float:
    """Sinyal block -> cooldown adaptif bertingkat, bukan rata
    1 jam + berhenti total. Riwayat per profil dicatat; tempo
    diturunkan sementara lalu naik lagi sendiri. Challenge =
    verifikasi manual, tetap cooldown panjang. Return detik."""
    now = time.time()
    low = str(err).lower()
    if challenge or "challenge" in low or "checkpoint" in low:
        kind, base = "challenge", 3600
    elif "feedback" in low or "spam" in low:
        kind, base = "feedback", 900
    elif "429" in low or "rate" in low or "wait a few" in low:
        kind, base = "rate_limit", 600
    elif "403" in low:
        kind, base = "403", 900
    else:
        kind, base = "blocked", 900
    hist = [h for h in (st.get("block_history") or [])
            if now - float(h.get("ts") or 0) < 86400]
    recent = [h for h in hist if now - float(h.get("ts") or 0) < 21600]
    level = min(len(recent), 3)  # 0=pertama, naik tiap kambuh <6j
    cooldown = base * (2 ** level) if kind != "challenge" else base
    cooldown = min(cooldown, 3600)
    hist.append({"ts": now, "action": action, "kind": kind,
                 "level": level, "cooldown": cooldown})
    st["block_history"] = hist[-50:]
    if action == "follow" and kind in ("feedback", "spam"):
        # Alihkan ke like sementara, follow dicoba lagi sesudahnya.
        st["like_only_until"] = now + cooldown + 1800
        st["like_only"] = False
    st["tempo_factor"] = 1.0 + 0.5 * (level + 1)
    st["tempo_factor_until"] = now + cooldown + 3600
    save_state(st)
    log(f"sinyal block {kind} di {action} (level {level + 1}): "
        f"cooldown adaptif {int(cooldown // 60)} menit, tempo "
        f"diturunkan x{st['tempo_factor']:.1f} sementara lalu "
        f"naik lagi sendiri"
        + ("; sementara alihkan ke like" if action == "follow"
           and kind == "feedback" else ""))
    return float(cooldown)


def _check_ip_change(st: dict, fetch=None) -> str:
    """Peringatan IP berubah antar run (VPN loncat = pemicu utama
    sesi dibatasi IG). Hanya HASH IP disimpan lokal di state,
    IP asli tidak disimpan/dikirim ke mana pun. Return status."""
    try:
        if fetch is not None:
            ip = str(fetch()).strip()
        else:
            req = urllib.request.Request(
                "https://api.ipify.org",
                headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=3) as r:
                ip = r.read().decode("utf-8", "replace").strip()
    except Exception:
        return "unknown"
    if not re.fullmatch(r"[0-9a-fA-F:.]{3,45}", ip or ""):
        return "unknown"
    digest = hashlib.sha256(ip.encode()).hexdigest()[:16]
    old = st.get("ip_hash")
    st["ip_hash"] = digest
    st["ip_checked_at"] = time.time()
    save_state(st)
    if old and old != digest:
        log("PERINGATAN: IP publik berubah dari run sebelumnya "
            "(VPN ganti server/IP loncat?). Ini pemicu utama sesi "
            "IG dibatasi. Matikan VPN atau pakai satu server yang "
            "sama terus biar sesi awet berhari-hari.")
        return "changed"
    return "same" if old else "first"



# ------------------------------------------------------------ manasin
def manasin_enabled(args=None) -> bool:
    """Mode manasin akun: default ON ringan, mati via menu 14 atau
    --tanpa-manasin."""
    if args is not None and getattr(args, "tanpa_manasin", False):
        return False
    return bool(load_state().get("manasin", True))


def warmup_account(ig=None) -> str:
    """Aksi ringan manusiawi di sela tugas: buka feed, jeda, buka
    explore/profil sendiri, jeda. Bukan tugas, tidak ada aksi
    follow/like/comment. Return ok|blocked|dead|error.
    Block/challenge TIDAK ditelan: pemanggil berhenti bersih."""
    try:
        ig = ig or ig_from_cookie()
    except Exception as e:
        log(f"manasin skip (cookie belum siap): {e}")
        return "error"
    # SATU halaman saja (feed): refresh sesi ala browser asli,
    # Set-Cookie diserap jar. Dulu 2-3 halaman tiap 3-6 tugas =
    # request berlebih yang mempercepat rotasi tanpa jar.
    langkah = [("/", "buka feed (refresh sesi)")]
    try:
        for path, label in langkah:
            with spinner(f"manasin: {label}..."):
                ig.open_page(f"{IG_BASE}{path}")
            _sleep_countdown(random.uniform(3, 8),
                             f"manasin {label}")
    except (IGBlocked, IGChallenge) as e:
        log(f"MANASIN kena block/challenge: {e}")
        return "blocked"
    except IGSessionDead as e:
        log(f"MANASIN cookie mati: {e}")
        return "dead"
    except Exception as e:
        log(f"manasin error ringan (lanjut): "
            f"{type(e).__name__}: {e}")
        return "error"
    log("manasin selesai, akun hangat")
    return "ok"


_IG_HEALTH_CACHE = {"username": "", "ts": 0.0, "status": "",
                    "logged_unknown": False}


def _ig_health_mark_alive(username: str) -> None:
    """Aksi follow/like berhasil = bukti sesi hidup: reset
    status tidak-tahu/error, cache sehat 10 menit dari sekarang."""
    _IG_HEALTH_CACHE.update(username=(username or "").lower(),
                            ts=time.time(), status="ok",
                            logged_unknown=False)


def _ig_health_gate(ig) -> str:
    """Gerbang cek sesi sebelum tugas. Return username terkonfirmasi
    atau '' kalau sehat-tidak-tahu (tugas LANJUT). Cache sehat
    10 menit, tidak-tahu 2 menit; log tidak-tahu SEKALI per run,
    jangan spam tiap tugas. Exception mati/block/challenge/
    endpoint-network diteruskan ke pemanggil."""
    now = time.time()
    if _IG_HEALTH_CACHE["username"] == ig.username:
        age = now - _IG_HEALTH_CACHE["ts"]
        if _IG_HEALTH_CACHE.get("status") == "ok" and age < 600:
            return ig.username
        if _IG_HEALTH_CACHE.get("status") == "unknown" and age < 120:
            return ""
    user = ig.current_user()
    who = (user.get("username") or "").lower()
    if user.get("status") == "unknown" or not who:
        if not _IG_HEALTH_CACHE.get("logged_unknown"):
            log("cek sesi IG: homepage 200 tanpa tanda login, "
                "username tidak terkonfirmasi (sehat-tidak-tahu) "
                "- tugas lanjut, bukan vonis mati")
        _IG_HEALTH_CACHE.update(username=ig.username, ts=now,
                                status="unknown",
                                logged_unknown=True)
        return ""
    _ig_health_mark_alive(ig.username)
    return who


def _follow_hourly_wait(st: dict) -> float:
    """Detik tunggu kalau follow terverifikasi 1 jam terakhir sudah
    menyentuh cap aman. Pre-check SEBELUM ambil tugas: slot tidak
    terbuang dan start tidak menabrak hourly limit server."""
    return _action_budget(st, "follow")["wait"]


def _record_follow(st: dict, kind: str) -> None:
    """kind: ok|already|private. Statistik + cap per jam di state."""
    now = time.time()
    stats = st.get("follow_stats") or {}
    stats[kind] = int(stats.get(kind) or 0) + 1
    st["follow_stats"] = stats
    if kind in ("ok", "private", "posted"):
        st["follow_log"] = [float(t) for t in
                            (st.get("follow_log") or [])
                            if now - float(t) < 3600] + [now]
    save_state(st)
    total = sum(int(v or 0) for v in stats.values())
    log(f"statistik follow: ok={stats.get('ok', 0)} "
        f"private-request={stats.get('private', 0)} "
        f"sudah-follow={stats.get('already', 0)} dari {total}, "
        f"jam ini {_action_budget(st, 'follow')['used']}/"
        f"{_action_budget(st, 'follow')['cap']}")


def _record_like(st: dict, kind: str) -> None:
    """kind: ok|already. Budget like/jam + statistik di state."""
    now = time.time()
    stats = st.get("like_stats") or {}
    stats[kind] = int(stats.get(kind) or 0) + 1
    st["like_stats"] = stats
    if kind == "ok":
        st["like_log"] = [float(t) for t in (st.get("like_log") or [])
                          if now - float(t) < 3600] + [now]
    save_state(st)
    b = _action_budget(st, "like")
    log(f"statistik like: ok={stats.get('ok', 0)} "
        f"sudah-like={stats.get('already', 0)}, "
        f"jam ini {b['used']}/{b['cap']}")


def _norm_action(task: dict) -> str:
    return str(task.get("action") or "").strip().lower()


def _task_breakdown(tasks: list, counts: dict | None = None) -> dict:
    """Hitung tugas per aksi. actionCounts server (kalau ada) lebih
    lengkap dari halaman yang ke-fetch; fallback hitung list."""
    out = {"follow": 0, "like": 0, "comment": 0, "lain": 0}
    if counts:
        for k, v in counts.items():
            if not isinstance(v, (int, float)):
                continue
            key = str(k).strip().lower()
            if key.startswith("comment"):
                out["comment"] += int(v)
            elif key in out:
                out[key] += int(v)
            else:
                out["lain"] += int(v)
        if sum(out.values()) > 0:
            return out
    for t in tasks:
        a = _norm_action(t)
        if a.startswith("comment"):
            out["comment"] += 1
        elif a in out:
            out[a] += 1
        else:
            out["lain"] += 1
    return out


def _breakdown_text(bd: dict) -> str:
    return (f"follow {bd.get('follow', 0)}, like {bd.get('like', 0)}, "
            f"comment {bd.get('comment', 0)}, lain {bd.get('lain', 0)}")


_LAST_TASK_META: dict = {}
_LAST_NO_TASKS_REASON: str = ""


def _no_tasks_reason(bd: dict, mode: str, tanpa_like_eff: bool,
                     follow_capped: bool, like_capped: bool,
                     like_only: bool) -> str:
    """v3.2 (gabung v2.9 fetch): vonis kosong wajib beralasan.
    Kata 'habis' hanya kalau server benar 0 semua kategori."""
    total = sum(bd.values())
    meta = _task_meta_text(_LAST_TASK_META)
    if _LAST_TASK_META.get("jeda_detik"):
        base = "jeda server IG (batas per jam), bukan tugas habis"
    elif total == 0:
        base = ("server balas 0 tugas IG buat akun ini (belum "
                "terbukti habis; bisa jeda/eligibility server, "
                "timing antrean, atau parameter beda dari web)")
    elif mode in ("follow", "like"):
        base = (f"mode {_action_mode_label(mode)}: tugas "
                f"{mode} kosong, kategori lain ada "
                f"({_breakdown_text(bd)}) tidak diambil mode ini")
    elif follow_capped and like_capped:
        base = "budget follow+like jam ini habis (cap lokal)"
    elif follow_capped:
        base = "budget follow jam ini habis, like kosong/ke-filter"
    elif like_capped:
        base = "budget like jam ini habis, follow kosong/ke-filter"
    elif like_only:
        base = "like-only sementara (feedback_required), like kosong"
    elif tanpa_like_eff and bd.get("like", 0) > 0:
        base = (f"follow kosong, like ada {bd['like']} tapi "
                f"di-skip Tanpa like ON")
    elif bd.get("comment", 0) and not bd.get("follow") \
            and not bd.get("like"):
        base = (f"cuma comment {bd['comment']} yang ada, "
                f"comment selalu di-skip")
    else:
        base = f"tugas ada ({_breakdown_text(bd)}) tapi ke-filter mode/budget"
    return base + (f"; {meta}" if meta else "")


_META_JEDA_KEYS = ("retry_after", "retryafter", "cooldown",
                   "cooldown_seconds", "wait_seconds", "wait",
                   "jeda", "jeda_detik", "seconds_left",
                   "reset_in", "available_in")
_META_JEDA_MIN_KEYS = ("retry_after_min", "cooldown_minutes",
                       "wait_minutes", "jeda_menit")
_META_LIMIT_KEYS = ("hourly_limit", "limit_per_hour",
                    "batas_per_jam", "hour_limit", "cap")
_META_PLAT_KEYS = ("platformcounts", "platform_counts",
                   "platforms", "counts_by_platform")
_META_NODES = ("meta", "metadata", "limits", "cooldown",
               "rate_limit", "eligibility")


def _server_task_meta(data) -> dict:
    """Sinyal jeda/limit/platform HANYA field terpetakan di level
    atas / node meta. v4.0 TIDAK walk isi tasks (wait di dalam
    tugas bukan jeda server)."""
    meta: dict = {"jeda_detik": 0, "batas": None, "platform": {}}
    if not isinstance(data, dict):
        return meta
    sources = [data] + [data[k] for k in _META_NODES
                        if isinstance(data.get(k), dict)]
    for src in sources:
        for k, v in src.items():
            kl = str(k).lower()
            if kl in _META_JEDA_KEYS:
                n = _fnum(v)
                if n and n > meta["jeda_detik"]:
                    meta["jeda_detik"] = int(n)
            elif kl in _META_JEDA_MIN_KEYS:
                n = _fnum(v)
                if n and n * 60 > meta["jeda_detik"]:
                    meta["jeda_detik"] = int(n * 60)
            elif kl in _META_LIMIT_KEYS:
                n = _fnum(v)
                if n:
                    meta["batas"] = int(n)
            elif kl in _META_PLAT_KEYS and isinstance(v, dict):
                for pk, pv in v.items():
                    n = _fnum(pv if not isinstance(pv, dict)
                              else (pv.get("available")
                                    or pv.get("count")
                                    or pv.get("total")))
                    if n is not None:
                        meta["platform"][str(pk)] = int(n)
    return meta


def _task_meta_text(meta: dict) -> str:
    parts = []
    if meta.get("jeda_detik"):
        sampai = _fmt_wib(time.time() + meta["jeda_detik"])
        parts.append(
            f"Jeda server IG {meta['jeda_detik'] // 60} mnt "
            f"sampai {sampai} WIB"
            + (f" (batas {meta['batas']}/jam)"
               if meta.get("batas") else ""))
    plat = {k: v for k, v in (meta.get("platform") or {}).items()
            if k != "instagram" and v}
    if plat:
        parts.append("platform lain di web: " + ", ".join(
            f"{k} {v}" for k, v in sorted(plat.items()))
            + " (info saja, tidak diambil bot)")
    return "; ".join(parts)


_LAST_FETCH_INFO: dict = {"status": 0, "action": None, "raw": 0,
                          "keys": [], "meta_keys": [],
                          "action_counts": {}, "retry_after": 0,
                          "outcome": ""}


def _fetch_available(pr, action: str | None = None,
                     page: int = 50, max_tasks: int = 200,
                     platform: str = "instagram"):
    """Fetch tugas + pagination/dedupe. v4.0: 401/403 auth error,
    429 hormati Retry-After, 4xx lain error (BUKAN kosong),
    meta per-fetch dibersihkan, fetch kosong di-log mentah
    (jam/action/HTTP/raw/kunci, tanpa nilai rahasia)."""
    tasks, seen, counts, status = [], set(), {}, 0
    offset = 0
    _LAST_TASK_META.clear()
    _LAST_TASK_META.update({"jeda_detik": 0, "batas": None,
                            "platform": {}})
    _LAST_FETCH_INFO.update(status=0, action=action, raw=0,
                            keys=[], meta_keys=[],
                            action_counts={}, retry_after=0,
                            outcome="")
    while len(tasks) < max_tasks:
        # v4.1 berhenti di halaman pertama kalau kandidat aksi
        # yang dicari sudah >=20 (yang dipakai 12 follow+8 like);
        # pagination hanya kalau isinya kategori lain semua.
        if offset and action:
            _cukup = sum(1 for t in tasks
                         if _norm_action(t) == action)
            if _cukup >= 20:
                break
        if offset and not action:
            _cukup = sum(1 for t in tasks
                         if _norm_action(t) in ("follow", "like"))
            if _cukup >= 20:
                break
        status, data = pr.available(action, limit=page, offset=offset,
                                    platform=platform)
        if not isinstance(data, dict):
            data = {"error": str(data)}
        meta = _server_task_meta(data)
        _LAST_TASK_META.clear()
        _LAST_TASK_META.update(meta)
        if isinstance(data.get("actionCounts"), dict):
            counts = data["actionCounts"]
        batch = data.get("tasks") if isinstance(
            data.get("tasks"), list) else []
        meta_node = data.get("meta") if isinstance(
            data.get("meta"), dict) else {}
        retry = int(_fnum(data.get("retry_after")) or
                    meta["jeda_detik"] or 0)
        _LAST_FETCH_INFO.update(
            status=status, action=action, raw=len(batch),
            keys=sorted(str(k) for k in data.keys())[:20],
            meta_keys=sorted(str(k) for k in meta_node.keys())[:20],
            action_counts=dict(counts), retry_after=retry)
        bisnis_error = bool(data.get("error")) or \
            data.get("success") is False
        if status == 0 or status >= 400 or bisnis_error:
            _LAST_FETCH_INFO["outcome"] = (
                "auth" if status in (401, 403) else
                "rate" if status == 429 else
                "network" if status == 0 or status >= 500 else
                "http")
            log(f"fetch tugas ERROR {datetime.now():%H:%M:%S} "
                f"action={action or 'semua'} platform={platform} "
                f"HTTP {status} raw={len(batch)} "
                f"kunci={_LAST_FETCH_INFO['keys']} "
                f"meta_kunci={_LAST_FETCH_INFO['meta_keys']} "
                f"actionCounts={counts} "
                f"retry_after={retry or '-'} "
                f"error={_pr_error_text(data)[:80]}")
            return status, tasks, counts
        if not batch:
            log(f"fetch kosong mentah {datetime.now():%H:%M:%S} "
                f"action={action or 'semua'} platform={platform} "
                f"HTTP {status} raw=0 "
                f"kunci={_LAST_FETCH_INFO['keys']} "
                f"meta_kunci={_LAST_FETCH_INFO['meta_keys']} "
                f"actionCounts={counts} "
                f"budget_override=cap65>server50")
        new = 0
        for t in batch:
            if not isinstance(t, dict):
                continue
            tid = t.get("id")
            if tid in seen:
                continue
            seen.add(tid)
            tasks.append(t)
            new += 1
        if len(batch) < page or new == 0:
            break
        offset += page
    return status, tasks, counts


def _fetch_error_outcome(status):
    """Outcome jujur buat fetch error, None kalau fetch sehat."""
    outcome = _LAST_FETCH_INFO.get("outcome") or ""
    if not outcome and 200 <= int(status or 0) < 300:
        return None
    if outcome == "auth" or status in (401, 403):
        log(f"pr.social menolak token/sesi (HTTP {status} fetch "
            f"tugas) — ini auth error, BUKAN tugas habis. "
            f"Setup ulang token pr.social, jangan tunggu kosong.")
        return 1, "pr_auth", 0.0, 0.0
    if outcome == "rate" or status == 429:
        # v4.3 fetch 429: retry_after server dihormati persis;
        # tanpa itu jeda server 3 dtk lalu fetch lagi, bukan
        # default 60 dtk/hourly_limit.
        _ra = _LAST_FETCH_INFO.get("retry_after")
        wait, dari_server = _pr429_wait(
            {"retry_after": _ra} if _ra else None)
        log(f"pr.social fetch 429, tunggu {wait:g} detik "
            f"({'retry_after server' if dari_server else 'jeda server 3 detik'}) "
            f"lalu fetch lagi")
        return 2, ("hourly_limit" if dari_server
                   else "slot_gone"), 0.0, wait
    if outcome == "network" or status == 0 or \
            int(status or 0) >= 500:
        log(f"pr.social tidak terjangkau (HTTP {status})")
        return 2, "network", 0.0, 0.0  # v4.1 backoff 15-30+jitter
    log(f"fetch tugas gagal HTTP {status} (bukan kosong), "
        f"tunggu 60 detik")
    return 2, "failed", 0.0, 60.0


def _lookup_backoff_left(st: dict) -> float:
    return max(0.0, float(st.get("lookup_backoff_until") or 0)
               - time.time())


def _record_lookup_429(st: dict) -> float:
    """429 lookup: backoff bertingkat 2/3/5 menit. Selama backoff
    follow tidak diambil (Mix alih like), jadi slot tidak
    terbakar cancel beruntun seperti live 2026-12-27."""
    n = _streak_decayed(st, "lookup_429_count",
                        "lookup_429_last_ts") + 1
    st["lookup_429_count"] = n
    st["lookup_429_last_ts"] = time.time()
    wait = (120.0, 180.0, 300.0)[min(n - 1, 2)]
    st["lookup_backoff_until"] = time.time() + wait
    save_state(st)
    return wait


def _clear_lookup_429(st: dict) -> None:
    if st.get("lookup_429_count") or st.get("lookup_backoff_until"):
        st["lookup_429_count"] = 0
        st["lookup_backoff_until"] = 0
        st.pop("lookup_429_last_ts", None)
        save_state(st)


def _run_one_ig_detail(action_want: str,
                        tanpa_like: bool = False) -> tuple[int, str, float, float]:
    """Satu tugas jalur cookies. Return (rc, outcome, reward, wait_s).
    outcome: success|cookie_dead|suspended|blocked|cooldown|gap|
    no_tasks|hourly_limit|network|endpoint|failed|pending_cancel|
    active_task|token_missing.
    auto/run-loop untuk memutuskan tunggu/lanjut/berhenti tanpa
    menebak dari rc saja. Semua kegagalan setelah start tetap
    cancel terverifikasi (perilaku lama tidak berubah)."""
    _lock_run_profile()
    pr = PrWeb()
    st = load_state()
    # Tugas nyangkut run sebelumnya dibersihkan DULU, sebelum apa pun:
    # tugas gagal yang tidak dibatalkan bisa kena penalti/banned.
    if not _cleanup_pending(pr, st):
        log("STOP: masih ada tugas nyangkut belum terkonfirmasi "
            "cancel; tidak ambil tugas baru")
        return 2, "pending_cancel", 0.0, 300.0
    susp = _suspend_gate(st, pr)
    if susp:
        log(f"STOP: profil {active_profile()} ditandai SUSPEND "
            f"sejak {_fmt_wib(float(susp['ts']))} "
            f"({susp.get('reason')}); verifikasi ulang belum "
            f"membuktikan pulih. Tidak ambil tugas, slot "
            f"tidak terbakar. Saran: {_suspend_suggestion()}. "
            f"Sudah appeal/pulih? menu 18 ketik RESET, atau "
            f"Setup akun/cookie baru.")
        return 4, "suspended", 0.0, 0.0
    left = cooldown_left(st)
    if left > 0:
        log(f"masih cooldown {int(left)}s ({st.get('cooldown_reason')})")
        return 2, "cooldown", 0.0, left
    gap = min_gap() + random.uniform(0, 60)
    if _JEDA_LO is not None:
        # Mode auto/run-loop: --jeda pengguna yang mengatur tempo;
        # guard min_gap tidak boleh menimpa jeda yang dipilih.
        gap = min(gap, float(_JEDA_LO))
    since = time.time() - float(st.get("last_action_at", 0))
    if since < gap:
        log(f"jeda antar aksi {int(since)}s < {int(gap)}s, tunggu")
        return 2, "gap", 0.0, gap - since
    # IG sehat dulu SEBELUM ambil tugas (spam/429 = stop, tugas tidak
    # terbuang, akun tidak dipaksa).
    ig = ig_from_cookie()
    try:
        # Sehat-tidak-tahu (homepage 200 tanpa username/login)
        # TIDAK ngeblokir: who='' dan tugas lanjut. Aksi itu
        # sendiri yang membuktikan sesi hidup/mati.
        who = _ig_health_gate(ig)
    except IGSuspended as e:
        _mark_suspended(st, str(e), "health-gate")
        log(f"IG SUSPEND: {e} -> STOP profil ini bersih. "
            f"{_suspend_suggestion()}")
        return 4, "suspended", 0.0, 0.0
    except IGSessionDead as e:
        _IG_HEALTH_CACHE.update(username="", ts=0.0, status="",
                                logged_unknown=False)
        log(f"IG COOKIE MATI: {e} (tanpa cooldown)")
        return 1, "cookie_dead", 0.0, 0.0
    except (IGBlocked, IGChallenge) as e:
        cd = _record_block(st, "follow", str(e),
                           challenge=isinstance(e, IGChallenge))
        set_cooldown(st, cd, f"IG block/challenge: {e}")
        log(f"IG block/challenge: {e} -> cooldown adaptif "
            f"{int(cd // 60)} menit, auto lanjut sesudahnya")
        return 3, "blocked", 0.0, cd
    except IGEndpointError as e:
        log(f"IG endpoint error (bukan spam, tanpa cooldown): {e}")
        return 2, "endpoint", 0.0, 120.0
    if who and who != ig.username:
        log(f"sesi IG @{who} != IG_USERNAME @{ig.username}, STOP")
        return 1, "cookie_dead", 0.0, 0.0

    # Mode aksi pengguna (menu 17 / flag CLI / --action lama):
    # mix=follow dulu, follow=Follow only, like=Like only.
    # Like only MENIMPA Tanpa like (buat tes like); Follow only
    # efektif tanpa like. Comment tetap selalu skip.
    mode = _norm_action_mode(action_want)
    tanpa_like_eff = bool(tanpa_like) and mode == "mix"
    temp_like_only = _like_only_active(st)
    if mode == "follow" and temp_like_only:
        # Follow kena feedback_required: mode Follow only TIDAK
        # alih ke like, tunggu masa like-only sementara lewat.
        wait = max(60.0, float(st.get("like_only_until") or 0)
                   - time.time())
        log(f"mode Follow only: follow lagi dialihkan sementara "
            f"sesudah feedback_required, tunggu {int(wait)}s "
            f"(tidak alih ke like; ganti menu 17 ke Mix/Like only "
            f"kalau mau tetap bakar)")
        return 2, "hourly_limit", 0.0, wait
    # v4.6 cooldown follow (403 follows being checked): Mix
    # switch like saja selama cooldown, Follow only tunggu,
    # Mix+Tanpa like tidak ada aksi boleh = tunggu juga.
    fc_left = _follows_checked_left(st)
    fc_like_only = False
    if fc_left > 0 and mode == "follow":
        log(f"mode Follow only: follow lagi dicek server "
            f"(403 follows being checked), tunggu "
            f"{int(fc_left)}s (tidak loop start, tidak alih "
            f"ke like; ganti menu 17 ke Mix kalau mau tetap "
            f"bakar like)")
        return 2, "follows_checked", 0.0, fc_left
    if fc_left > 0 and mode == "mix" and tanpa_like_eff:
        log(f"follow lagi dicek server (403 follows being "
            f"checked) + Tanpa like ON: tidak ada aksi yang "
            f"boleh, tunggu {int(fc_left)}s")
        return 2, "follows_checked", 0.0, fc_left
    if fc_left > 0 and mode == "mix":
        fc_like_only = True
    like_only = (temp_like_only or fc_like_only) and mode == "mix"
    log(f"mode aksi: {_action_mode_label(mode)}"
        + (" (menimpa Tanpa like ON)" if mode == "like"
           and tanpa_like else "")
        + (" (Tanpa like ON)" if tanpa_like_eff else ""))
    # Budget per jam SEBELUM ambil tugas: slot tidak terbuang.
    # Mix: follow cap -> alihkan like, like cap -> follow.
    # Only: budget aksi itu saja, cap habis = tunggu reset,
    # TIDAK alih aksi lain.
    follow_capped = like_capped = False
    bf = _action_budget(st, "follow")
    bl = _action_budget(st, "like")
    if mode != "like" and not like_only and bf["wait"] > 0:
        if mode == "follow" or tanpa_like_eff:
            log(f"budget follow habis {bf['used']}/{bf['cap']} "
                f"jam ini, reset dalam {int(bf['wait'])}s"
                + (" (Follow only: tidak alih ke like)"
                   if mode == "follow" else ""))
            return 2, "hourly_limit", 0.0, bf["wait"]
        follow_capped = True
        log(f"budget follow habis {bf['used']}/{bf['cap']}, "
            f"sementara ambil like saja (reset "
            f"{int(bf['reset_in'] // 60)} menit lagi)")
    if mode != "follow" and bl["wait"] > 0:
        if mode == "like" or like_only:
            log(f"budget like habis {bl['used']}/{bl['cap']} "
                f"jam ini, reset dalam {int(bl['wait'])}s"
                + (" (Like only: tidak alih ke follow)"
                   if mode == "like" else ""))
            return 2, "hourly_limit", 0.0, bl["wait"]
        if not tanpa_like_eff:
            like_capped = True
            log(f"budget like habis {bl['used']}/{bl['cap']}, "
                f"sementara ambil follow saja")
    # Dekat cap follow (sisa <=3) di Mix: selingi like duluan
    # biar follow tidak menabrak limit server; like kosong ->
    # fallback follow. Mode only tidak pernah seling.
    # Backoff lookup TIDAK lagi memblokir follow di depan:
    # yang 429 itu endpoint tertentu, resolusi user_id sekarang
    # berantai (HTML/search/topsearch/web_profile_info) dengan
    # cooldown per endpoint. Follow tetap dicoba; backoff total
    # hanya kalau semua kandidat gagal resolusi beruntun.
    lookup_wait = _lookup_backoff_left(st)
    lookup_like_only = False
    if lookup_wait > 0 and mode != "like":
        log(f"catatan: endpoint lookup sempat 429 "
            f"({int(lookup_wait)}s sisa cooldown endpoint), "
            f"follow tetap jalan lewat jalur resolusi lain")
    prefer_like = (mode == "mix" and not like_only
                   and not follow_capped and not like_capped
                   and not tanpa_like_eff
                   and bf["used"] >= bf["cap"] - 3)
    # Fetch per-aksi dari server sesuai mode: follow tidak
    # ketutup like/comment reward besar di 50 pertama.
    # Pagination+dedupe di helper.
    if mode in ("follow", "like"):
        want = mode
    elif like_only or follow_capped or prefer_like \
            or lookup_like_only:
        want = "like"
    elif like_capped:
        want = "follow"
    else:
        want = "follow"  # Mix: follow dulu, kosong baru cek semua
    _astatus, raw_tasks, counts = _fetch_available(pr, want)
    _fe = _fetch_error_outcome(_astatus)
    if _fe:
        return _fe
    bd = _task_breakdown(raw_tasks, counts)
    tasks = [t for t in raw_tasks
             if _norm_action(t) in ("follow", "like")]
    if not tasks and (raw_tasks or sum(bd.values()) > 0):  # v4.5 counts aksi lain
        # Kosong di aksi yang dicari tapi ada isi kategori lain:
        # cek semua aksi buat breakdown jujur + fallback Mix.
        # v4.1 raw kosong TOTAL (server cap/kosong murni) tidak
        # fetch dobel — kesimpulan kedua pasti sama.
        _astatus, raw_tasks, counts = _fetch_available(pr, None)
        _fe = _fetch_error_outcome(_astatus)
        if _fe:
            return _fe
        bd = _task_breakdown(raw_tasks, counts)
        tasks = [t for t in raw_tasks
                 if _norm_action(t) in ("follow", "like")]
    # Filter ketat sesuai mode: server yang mengabaikan filter
    # per-aksi pun tidak bisa menyelundupkan aksi lain/comment.
    if mode in ("follow", "like"):
        tasks = [t for t in tasks if _norm_action(t) == mode]
    elif tanpa_like_eff:
        tasks = [t for t in tasks if _norm_action(t) != "like"]
    if follow_capped:
        tasks = [t for t in tasks if _norm_action(t) != "follow"]
    if like_capped:
        tasks = [t for t in tasks if _norm_action(t) != "like"]
    if lookup_like_only:
        tasks = [t for t in tasks if _norm_action(t) == "like"]
    if like_only:
        tasks = [t for t in tasks if _norm_action(t) == "like"]
        if tasks:
            if fc_like_only:
                sisa = int(_follows_checked_left(st) // 60)
                log(f"mode like-only sementara (403 follows "
                    f"lagi dicek server, switch like, coba "
                    f"follow lagi ~{max(sisa, 0)} menit lagi)")
            else:
                sisa = int((float(st.get("like_only_until") or 0)
                            - time.time()) // 60)
                log(f"mode like-only sementara (follow kena "
                    f"feedback_required, coba follow lagi "
                    f"~{max(sisa, 0)} menit lagi)")
    if not tasks:
        total = sum(bd.values())
        log(f"tugas tersedia: {_breakdown_text(bd)}")
        if mode == "like":
            log("Like only: tidak ada tugas like yang bisa "
                "diambil saat ini (follow/comment tidak diambil "
                "di mode ini).")
        elif mode == "follow":
            log("Follow only: tidak ada tugas follow yang bisa "
                "diambil saat ini (like/comment tidak diambil "
                "di mode ini).")
        elif like_only and tanpa_like_eff:
            log("mode like-only sementara + Tanpa like ON: tidak "
                "ada aksi yang boleh dikerjakan (follow "
                "terblokir, like di-skip). Matikan Tanpa like di "
                "menu 10 atau pilih Like only di menu 17.")
        elif tanpa_like_eff and bd.get("like", 0) > 0:
            log(f"follow kosong, tapi like ada {bd['like']} dan "
                f"di-skip karena Tanpa like ON. Pilih Like only "
                f"di menu 17 buat tes like, atau matikan Tanpa "
                f"like di menu 10. Setting tidak diubah otomatis.")
        else:
            log("tidak ada tugas IG yang bisa diambil saat ini")
        # v4.0 poll kosong murni 20-30 dtk (ritme tugas muncul
        # ~30 dtk); jeda server terbaca dihormati penuh.
        global _LAST_NO_TASKS_REASON
        _LAST_NO_TASKS_REASON = _no_tasks_reason(
            bd, mode, tanpa_like_eff, follow_capped,
            like_capped, like_only)
        _jeda_server = int(_LAST_TASK_META.get("jeda_detik") or 0)
        if _jeda_server:
            _wait = float(min(_jeda_server, 3600))
        else:
            _wait = 8.0  # v4.5 Ajayy: poll kosong 8 detik
        _override = ("; budget follow bot 65/jam override sadar "
                     "risiko di atas batas server 50/jam"
                     if bf["used"] >= 50 else "")
        log(f"kosong beralasan: {_LAST_NO_TASKS_REASON}"
            f"{_override}; cek ulang {int(_wait)} detik")
        return 2, "no_tasks", 0.0, _wait
    # FOLLOW dulu (terbukti lolos via GraphQL); like hanya kalau
    # follow kosong — endpoint like mati di lapangan, cancel memang
    # terkonfirmasi tapi buang slot+waktu. Di dalam aksi yang sama:
    # reward terbesar.
    tasks = _sort_candidates(tasks)  # v4.4 bucket reward+segar
    # Rebutan slot: start gagal karena slot diambil orang lain =
    # langsung coba kandidat berikutnya (maks 3), bukan pulang
    # tangan kosong menunggu jeda antar tugas.
    task = task_id = action = started = None
    _start_ok = False
    pre_html = pre_uid = pre_target = None
    cand_list = ([t for t in tasks
                  if _norm_action(t) == "follow"][:12]
                 + [t for t in tasks
                    if _norm_action(t) == "like"][:8])
    cand_list = [t for t in cand_list
                 if not _slot_taken_blacklisted(t.get("id"))]
    # v3.5: tugas blacklist token tidak dipilih lagi (45 menit).
    _bl_before = len(cand_list)
    cand_list = [t for t in cand_list
                 if not _token_blacklisted(
                     st, t.get("id"),
                     target_username_safe(_task_url(t) or ""))]
    if _bl_before and not cand_list:
        _reason = str(st.get("token_blacklist_reason")
                      or "token_missing")
        wait = _record_token_missing(
            st, "endpoint HTML GraphQL"
            if _reason == "endpoint_html" else "token dtsg hilang")
        log("semua kandidat lagi blacklist token/endpoint "
            "(kegagalan deterministik barusan), slot tidak "
            "terbakar, tidak dihitung gagal tugas")
        return 2, _reason, 0.0, wait
    if len(cand_list) < _bl_before:
        log(f"{_bl_before - len(cand_list)} kandidat di-skip "
            f"blacklist token/endpoint sementara")
    _gen_before = len(cand_list)
    cand_list = [t for t in cand_list
                 if not _generic_blacklisted(
                     st, t.get("id"),
                     target_username_safe(_task_url(t) or ""))]
    if _gen_before and not cand_list:
        log("semua kandidat lagi blacklist gagal generik "
            "pre-resolve (3x), slot tidak terbakar")
        return 2, "slot_gone", 0.0, _slot_fail_wait()
    if len(cand_list) < _gen_before:
        log(f"{_gen_before - len(cand_list)} kandidat di-skip "
            f"blacklist gagal generik sementara")
    lookup_failures = 0
    token_failures = 0
    _slot_taken_streak = 0  # v4.4 fetch ulang setelah 3 beruntun
    _fetch_rounds = 1       # maks 4 putaran fetch per run-one
    _pre_html_cache = globals().setdefault("_PRE_HTML_CACHE", {})
    invalid_failures = 0
    active_free_tried = False
    last_lookup_err = ""
    idx = 0
    while idx < len(cand_list):
        cand = cand_list[idx]
        idx += 1
        task, task_id, action = cand, cand.get("id"), _norm_action(cand)
        pre_html = pre_uid = pre_target = None
        if action == "follow":
            # PRE-RESOLVE user_id SEBELUM start: lookup gagal/429
            # tidak membakar slot (dulu start -> cancel beruntun).
            cand_url = _task_url(cand)
            pre_target = target_username_safe(cand_url)
            if cand_url and not pre_target:
                # v3.6: URL follow bukan profil (rusak/reserved):
                # skip kandidat + log jujur TANPA start/cancel,
                # bukan crash tak terduga. URL kosong tetap lanjut:
                # respons start bisa membawa URL target.
                invalid_failures += 1
                log(f"skip tugas {task_id}: URL follow bukan "
                    f"profil ({cand_url}), tanpa start/cancel, "
                    f"coba kandidat berikutnya")
                continue
            if pre_target:
                try:
                    cached_uid = ig._uid_cached(pre_target)
                    if cached_uid:
                        pre_uid = cached_uid
                    else:
                        pre_html = _pre_html_cache.get(pre_target)
                        if pre_html is None:
                            with spinner(
                                    f"buka profil @{pre_target}..."):
                                pre_html = ig.open_page(
                                    f"{IG_BASE}/{pre_target}/")
                            if len(_pre_html_cache) >= 50:
                                _pre_html_cache.clear()
                            _pre_html_cache[pre_target] = pre_html
                        pre_uid = ig.user_id(
                            pre_target, profile_html=pre_html)
                except IGLookupRateLimit as e:
                    # Semua jalur resolusi kandidat INI kena
                    # 429/throttle: coba kandidat berikutnya dulu
                    # (target lain bisa lolos via HTML/cache).
                    # Backoff follow total hanya kalau semua
                    # kandidat gagal beruntun (di bawah).
                    lookup_failures += 1
                    last_lookup_err = str(e)
                    log(f"lookup @{pre_target} semua jalur 429 "
                        f"(slot TIDAK terbakar), coba kandidat "
                        f"berikutnya")
                    ledger({"event": "web_lookup_429",
                            "task_id": task_id, "action": action,
                            "detail": str(e), "pre_start": True})
                    continue
                except IGSuspended as e:
                    _mark_suspended(st, str(e), "pre-resolve")
                    log(f"IG SUSPEND saat pre-resolve: {e} "
                        f"(slot tidak terbakar). "
                        f"{_suspend_suggestion()}")
                    return 4, "suspended", 0.0, 0.0
                except (IGSessionDead, IGChallenge, IGBlocked) as e:
                    log(f"IG {type(e).__name__} saat pre-resolve "
                        f"@{pre_target}: {e} (slot tidak terbakar)")
                    if isinstance(e, IGSessionDead):
                        return 1, "cookie_dead", 0.0, 0.0
                    # v3.9 cooldown AKUN persisten (challenge
                    # +-1 jam): run/Auto berikutnya tidak
                    # start->cancel nabrak redirect yang sama.
                    cd = _record_block(
                        st, action, str(e),
                        challenge=isinstance(e, IGChallenge))
                    set_cooldown(st, cd,
                                 f"IG block/challenge: {e}")
                    return 3, "blocked", 0.0, cd
                except Exception as e:
                    _gn = _record_generic_failure(
                        st, task_id, pre_target)
                    log(f"pre-resolve @{pre_target} gagal "
                        f"({type(e).__name__}: {e}), skip kandidat "
                        f"tanpa start/cancel (gagal generik "
                        f"{_gn}x" + (", blacklist sementara 45 "
                        "menit" if _gn >= 3 else "") + ")")
                    continue
        # v3.5 GATE TOKEN sebelum start (follow + like, termasuk
        # user_id dari cache): halaman target -> cache sesi ->
        # homepage cadangan. Token tetap tidak ada = skip +
        # blacklist kandidat, slot TIDAK terbakar, tidak ada
        # start->cancel. Sudah-follow dari HTML = POST tidak
        # perlu, gate dilewati.
        # v3.6: username target hanya buat follow; gate like jalan
        # tanpa username (URL like /p//reel/ bukan profil).
        _gate_target = (pre_target or target_username_safe(
            _task_url(cand) or "")) if action == "follow" else ""
        _already_pre = bool(
            pre_html and _gate_target and (
                ig.profile_following(_gate_target, pre_html) is True
                or ig.profile_outgoing(_gate_target, pre_html)
                is True))
        try:
            _gate_ok, _gate_missing, _gate_presence = \
                (True, [], {}) if _already_pre else \
                ig._gate_tokens(pre_html or "",
                                _gate_target or "")
        except IGSuspended as e:
            _mark_suspended(st, str(e), "gate-token")
            log(f"IG SUSPEND saat gate token: {e} (slot tidak "
                f"terbakar). {_suspend_suggestion()}")
            return 4, "suspended", 0.0, 0.0
        except IGSessionDead as e:
            log(f"IG cookie mati saat gate token: {e} (slot "
                f"tidak terbakar)")
            return 1, "cookie_dead", 0.0, 0.0
        except (IGBlocked, IGChallenge) as e:
            # v3.9 risky/challenge dari homepage cadangan gate:
            # STOP tanpa start + cooldown akun persisten.
            cd = _record_block(st, action, str(e),
                               challenge=isinstance(
                                   e, IGChallenge))
            set_cooldown(st, cd, f"IG block/challenge: {e}")
            log(f"IG {type(e).__name__} saat gate token: {e} "
                f"(slot tidak terbakar) -> cooldown "
                f"{int(cd // 60)} menit")
            return 3, "blocked", 0.0, cd
        except Exception as e:
            _gn = _record_generic_failure(st, task_id,
                                          _gate_target or "")
            log(f"gate token gagal generik tugas {task_id} "
                f"({type(e).__name__}: {e}), skip tanpa start "
                f"(gagal generik {_gn}x)")
            continue
        if not _already_pre and not _gate_ok:
            token_failures += 1
            _blacklist_token_task(st, task_id, _gate_target or "")
            log(f"token tidak lengkap buat tugas {task_id} "
                f"@{_gate_target or '?'}: "
                f"{','.join(_gate_missing)} kosong, presence="
                f"{ig._presence_text(_gate_presence)}, skip "
                f"TANPA start, blacklist 45 menit, "
                f"coba kandidat berikutnya")
            ledger({"event": "web_token_missing",
                    "task_id": task_id, "action": action,
                    "target": _gate_target, "pre_start": True})
            continue
        # v3.7: streak TIDAK direset di sini (dtsg ada != POST
        # diterima); reset hanya sesudah GraphQL JSON sukses.
        log(f"ambil tugas id={task_id} action={action} "
            f"reward=${_reward(task)}")
        # v4.3 lantai jeda server 3 dtk antar ambil task,
        # termasuk percobaan start kandidat slot keduluan.
        _enforce_task_take_gap()
        status, started = pr.start(task_id)
        if status == 429:
            # v4.3 BUKAN hourly_limit 60 menit tebakan: ada
            # retry_after hormati persis, tidak ada tunggu
            # jeda server 3 dtk lalu ambil task lagi, tanpa
            # set_cooldown persisten.
            wait, dari_server = _pr429_wait(started)
            _blacklist_slot_taken(task_id)  # v4.5 jangan ulang ID 429
            log(f"start 429 pr.social, tunggu {wait:g} detik "
                f"({'retry_after server' if dari_server else 'jeda server 3 detik'}) "
                f"lalu ambil task lagi (bukan cooldown 60 menit)")
            return 2, ("hourly_limit" if dari_server
                       else "slot_gone"), 0.0, wait
        if _pr_response_ok(status, started, allow_task=True):
            _reset_pr429()
            if action == "follow":
                _clear_follows_checked(st)  # v4.6 reset streak
            _mark_task_take()  # v4.4 lantai 3 dtk dari start sukses
            _start_ok = True
            break
        err = str(started.get("error") or "")
        ledger({"event": "web_start_failed", "task_id": task_id,
                "action": action, "detail": err})
        if _is_follows_checked_error(status, err):
            # v4.6 rem server khusus follow: bukan failed,
            # tidak dihitung gagal, task di-blacklist sesi,
            # cooldown follow persisten. Mix switch like di
            # run berikutnya, Follow only tunggu (cmd_auto).
            _blacklist_slot_taken(task_id)
            wait = _record_follows_checked(st, started)
            log(f"403 follows lagi dicek server, tunggu "
                f"{wait / 60:g} menit"
                + (" / switch like" if mode == "mix"
                   and not tanpa_like_eff else "")
                + f" (bukan gagal tugas, task {task_id} "
                  f"di-blacklist sesi)")
            return 2, "follows_checked", 0.0, wait
        if _is_pr_suspend_signal(status, err):
            _mark_suspended(st, f"pr.social start HTTP {status}: "
                            f"{err}", "pr-start-402")
            log(f"AKUN IG TIDAK DITEMUKAN/DIBLOKIR pr.social "
                f"(HTTP {status}: {err}) = tanda suspend. Tugas "
                f"dibatalkan server, STOP profil "
                f"{active_profile()} bersih, tidak coba kandidat "
                f"lain. {_suspend_suggestion()}. Earnings masa "
                f"beku berisiko dikembalikan kalau permanen.")
            return 4, "suspended", 0.0, 0.0
        if _is_active_task_error(status, err,
                                 str(started.get("code") or "")):
            # Bukan keduluan orang: tugas aktif akun sendiri
            # nyangkut di server. Bebaskan sekali, lalu coba
            # kandidat yang sama lagi di putaran ini.
            if not active_free_tried:
                active_free_tried = True
                bebas, ketemu = _free_server_active_slot(pr, st)
                if bebas:
                    log("slot bebas, coba start lagi")
                    idx -= 1
                    continue
                if ketemu:
                    log("STOP: tugas aktif di server belum "
                        "terkonfirmasi cancel; tidak ambil tugas "
                        "baru, dibersihkan run berikutnya")
                    return 2, "pending_cancel", 0.0, 300.0
            log(f"STOP: tugas aktif nyangkut di server "
                f"(HTTP {status}: {err}) tapi id-nya tidak "
                f"ketemu di history. Cancel manual di pr.social "
                f"web -> my tasks -> tugas in_progress -> "
                f"Cancel, lalu jalankan lagi. Tidak dihitung "
                f"gagal tugas, tidak ada yang dibatalkan bot.")
            return 2, "active_task", 0.0, 300.0
        if _is_slot_gone_error(status, err):
            _blacklist_slot_taken(task_id)
            _slot_taken_streak += 1
            if _slot_taken_streak >= 3 and _fetch_rounds < 4:
                # v4.4 daftar basi: fetch segar, task baru masuk
                # terlihat, ID slot-taken di-blacklist sesi.
                _fetch_rounds += 1
                _slot_taken_streak = 0
                log(f"slot keduluan 3x beruntun, fetch ulang "
                    f"kandidat segar (putaran {_fetch_rounds}/4)")
                _astatus, raw_tasks, counts = \
                    _fetch_available(pr, want)
                _fe = _fetch_error_outcome(_astatus)
                if _fe:
                    return _fe
                _fresh = [t for t in raw_tasks
                          if _norm_action(t) in ("follow", "like")]
                if mode in ("follow", "like"):
                    _fresh = [t for t in _fresh
                              if _norm_action(t) == mode]
                elif tanpa_like_eff:
                    _fresh = [t for t in _fresh
                              if _norm_action(t) != "like"]
                if follow_capped:
                    _fresh = [t for t in _fresh
                              if _norm_action(t) != "follow"]
                if like_capped:
                    _fresh = [t for t in _fresh
                              if _norm_action(t) != "like"]
                if like_only:
                    _fresh = [t for t in _fresh
                              if _norm_action(t) == "like"]
                _fresh = _sort_candidates(_fresh)
                cand_list = (
                    [t for t in _fresh
                     if _norm_action(t) == "follow"][:12]
                    + [t for t in _fresh
                       if _norm_action(t) == "like"][:8])
                cand_list = [
                    t for t in cand_list
                    if not _slot_taken_blacklisted(t.get("id"))
                    and not _token_blacklisted(
                        st, t.get("id"),
                        target_username_safe(_task_url(t) or ""))
                    and not _generic_blacklisted(
                        st, t.get("id"),
                        target_username_safe(_task_url(t) or ""))]
                idx = 0
                if cand_list:
                    continue
                log("fetch ulang: tidak ada kandidat segar, "
                    "jeda singkat lalu fetch lagi")
                return 2, "slot_gone", 0.0, _slot_fail_wait()
            if idx < len(cand_list):
                log(f"slot tugas {task_id} keduluan orang ({err}), "
                    f"langsung coba kandidat berikutnya")
                continue
            # v4.1 kandidat habis kena slot race: bukan gagal
            # tugas, jeda 1-3 dtk lalu fetch lagi.
            log(f"slot tugas {task_id} keduluan orang ({err}), "
                f"kandidat habis, jeda singkat lalu fetch lagi")
            return 2, "slot_gone", 0.0, _slot_fail_wait()
        log(f"start gagal HTTP {status}: {err}")
        # v4.1 start gagal: aksi IG belum terkirim, jeda 1-3 dtk
        # (network masuk backoff cmd_auto, wait 0).
        return 2, ("network" if status == 0 or status >= 500
                   else "failed"), 0.0, (0.0 if status == 0
                   or status >= 500 else _slot_fail_wait())
    if not _start_ok:
        if token_failures and not lookup_failures:
            wait = _record_token_missing(st)
            log(f"semua kandidat kena token dtsg hilang "
                f"({token_failures}x, slot tidak terbakar, "
                f"bukan gagal tugas), tunggu {int(wait // 60)} "
                f"menit; cek IP/VPN stabil + challenge IG")
            return 2, "token_missing", 0.0, wait
        if lookup_failures:
            wait = _record_lookup_429(st)
            log(f"semua kandidat follow gagal resolusi lookup "
                f"beruntun ({lookup_failures}x): backoff "
                f"{int(wait // 60)} menit. {last_lookup_err}")
            return 2, "hourly_limit", 0.0, wait
        if invalid_failures:
            log(f"semua kandidat follow URL-nya bukan profil "
                f"({invalid_failures}x, slot tidak terbakar), "
                f"jeda singkat lalu fetch lagi")
            return 2, "slot_gone", 0.0, _slot_fail_wait()
        log("tidak ada kandidat yang berhasil di-start "
            "(pre-resolve/slot), jeda singkat lalu fetch lagi")
        return 2, "slot_gone", 0.0, _slot_fail_wait()
    _mark_active(st, task_id)
    full = started.get("task") or task
    task_reward = _reward(full) or _reward(task)
    url = _task_url(full) or _task_url(task)
    log(f"tugas dimulai, target={url}")
    if not url:
        log("target URL tidak ada di respons start -> cancel")
        _cancel_or_record(pr, st, task_id, "target URL kosong")
        return 2, "failed", 0.0, 0.0

    try:
        already = False
        if action == "follow":
            target = target_username(url)
            # Buka profil target dulu persis manusia; HTML yang sama
            # dipakai parse user_id + status following (hemat request,
            # hindari web_profile_info yang 429 duluan).
            if pre_html is not None and pre_target == target:
                html = pre_html  # satu fetch, dipakai ulang
            else:
                with spinner(f"buka profil @{target}..."):
                    html = ig.open_page(f"{IG_BASE}/{target}/")
            uid = pre_uid if (pre_uid and pre_target == target) \
                else ig.user_id(target, profile_html=html)
            following_flag = ig.profile_following(target, html)
            outgoing_flag = ig.profile_outgoing(target, html)
            # Sudah follow ATAU request private sudah terkirim =
            # idempoten, jangan POST follow lagi.
            already = following_flag is True or outgoing_flag is True
            if not already and following_flag is None:
                # friendship/show hanya kalau flag profil tidak ada
                # (endpoint itu redirect HTML, request terbuang).
                already = bool(ig.friendship(uid).get("following"))
            if not already:
                _sleep_countdown(_pre_action_wait(),
                                 f"jeda sebelum follow @{target}")
                with spinner(f"follow @{target}..."):
                    res = ig.follow(uid, username=target,
                                    profile_html=html)
                # v4.0 budget tercatat sesudah POST diterima,
                # walau verifikasi sesudahnya gagal.
                _fs0 = res.get("friendship_status") or {}
                _record_follow(
                    st, "private" if _fs0.get("outgoing_request")
                    and not _fs0.get("following") else
                    ("ok" if _fs0.get("following") else "posted"))
                _clear_token_missing(st)
                time.sleep(_post_action_wait())
                # HTML profil tidak memuat followed_by_viewer dan
                # friendships/show redirect HTML: verifikasi utama
                # dari respons POST itu sendiri.
                fs = res.get("friendship_status") or {}
                ok = bool(fs.get("following") or fs.get("outgoing_request")
                          or res.get("status") == "ok")
                if not ok:
                    # Satu cek profil segar: following ATAU
                    # outgoing_request (akun private) = sukses.
                    ok = ig.profile_following(target) is True or \
                        ig.profile_outgoing(target) is True
                if not ok:
                    raise RuntimeError("follow belum terverifikasi")
            else:
                _record_follow(st, "already")
            _clear_lookup_429(st)
            _clear_token_missing(st)
            log(f"follow @{target} terverifikasi" + (" (sudah follow sebelumnya)" if already else ""))
        else:
            media_id = ig.media_id_from_url(url)
            with spinner("buka postingan..."):
                post_html = ig.open_page(url)
            page_mid = ig.media_id_from_page(post_html, url)
            if page_mid and page_mid != media_id:
                log(f"media_id dari halaman postingan dipakai "
                    f"(decode shortcode beda)")
                media_id = page_mid
            try:
                already = bool(ig.media_info(
                    media_id, referer=url).get("has_liked"))
            except IGLookupRateLimit:
                already = False  # lookup 429 bukan block; POST yang nilai
            if not already:
                _sleep_countdown(_pre_action_wait(), "jeda sebelum like")
                with spinner("like postingan..."):
                    res = ig.like(media_id, referer=url,
                                  page_html=post_html)
                _record_like(st, "ok")  # budget sesudah POST
                _clear_token_missing(st)
                time.sleep(_post_action_wait())
                try:
                    ok = bool(ig.media_info(
                        media_id, referer=url).get("has_liked")) \
                        or res.get("status") == "ok"
                except IGLookupRateLimit:
                    ok = True  # POST lolos; verifikasi lookup 429 saja
                if not ok:
                    raise RuntimeError("like belum terverifikasi")
            if already:
                _record_like(st, "already")
            _clear_lookup_429(st)
            _clear_token_missing(st)
            log("like terverifikasi" + (" (sudah like sebelumnya)" if already else ""))
    except IGLookupRateLimit as e:
        # 429 lookup: bukan block akun, tapi WAJIB backoff lookup
        # biar tidak cancel beruntun bakar slot.
        wait = _record_lookup_429(st)
        log(f"IG lookup rate-limit (bukan block): {e} -> cancel, "
            f"backoff follow {int(wait // 60)} menit "
            f"(Mix alih like)")
        _cancel_or_record(pr, st, task_id, f"lookup 429: {e}")
        ledger({"event": "web_lookup_429", "task_id": task_id,
                "action": action, "detail": str(e)})
        return 2, "hourly_limit", 0.0, wait
    except IGSuspended as e:
        _cancel_or_record(pr, st, task_id, f"IG suspended: {e}")
        _mark_suspended(st, str(e), "aksi")
        log(f"IG SUSPEND di tengah aksi: {e} -> cancel "
            f"terverifikasi + STOP profil ini. "
            f"{_suspend_suggestion()}")
        ledger({"event": "web_ig_suspended", "task_id": task_id,
                "action": action, "detail": str(e)})
        return 4, "suspended", 0.0, 0.0
    except (IGBlocked, IGChallenge) as e:
        _cancel_or_record(pr, st, task_id, f"IG blocked: {e}")
        cd = _record_block(st, action, str(e),
                           challenge=isinstance(e, IGChallenge))
        log(f"IG BLOCKED di tengah aksi: {e} -> cancel + "
            f"cooldown adaptif {int(cd // 60)} menit")
        set_cooldown(st, cd, f"IG blocked: {e}")
        ledger({"event": "web_ig_blocked", "task_id": task_id,
                "action": action, "detail": str(e)})
        return 3, "blocked", 0.0, cd
    except BaseException as e:
        # Exception APA PUN termasuk Ctrl+C (KeyboardInterrupt):
        # tugas wajib dibatalkan terverifikasi sebelum keluar.
        log(f"aksi gagal ({type(e).__name__}: {e}) -> cancel")
        _cancel_or_record(pr, st, task_id,
                          f"{type(e).__name__}: {e}")
        ledger({"event": "web_action_failed", "task_id": task_id,
                "action": action, "detail": str(e)})
        if isinstance(e, KeyboardInterrupt):
            raise
        if isinstance(e, IGEndpointHtml) or \
                "endpoint_html" in str(e).lower():
            # v3.7 anti-loop: blacklist tugas+target 45 menit,
            # outcome endpoint_html masuk rem streak yang sama,
            # tidak dihitung gagal tugas biasa. Tugas yang sama
            # tidak dipilih lagi putaran berikut.
            _blacklist_token_task(
                st, task_id, target_username_safe(url or ""),
                reason="endpoint_html")
            return 2, "endpoint_html", 0.0, \
                _record_token_missing(
                    st, "endpoint HTML GraphQL")
        if "token dtsg" in str(e).lower():
            # POST belum terkirim: blacklist tugas ini, outcome
            # token_missing, tidak dihitung gagal tugas.
            _blacklist_token_task(
                st, task_id, target_username_safe(url or ""))
            return 2, "token_missing", 0.0, \
                _record_token_missing(st)
        return 2, "failed", 0.0, 0.0

    st["last_action_at"] = time.time()
    save_state(st)
    # v4.1 api-check retry 1-2x (jeda 5 dtk) khusus network/
    # 5xx/unresolved sebelum cancel terverifikasi. Sekali tembak
    # langsung cancel = reward hilang padahal server mungkin
    # sudah menerima. Vonis eksplisit (ok/rejected/screenshot)
    # tidak di-retry.
    status, res = 0, {}
    for _attempt in range(3):
        try:
            if _attempt == 0:
                _sleep_countdown(_api_check_wait(),
                                 "jeda sebelum api-check")
            else:
                _sleep_countdown(5.0, "jeda retry api-check")
            with spinner("api-check ke pr.social..."):
                status, res = pr.api_check(task_id)
                _mark_task_take()  # v4.3 jeda 3 dtk dari api-check
        except BaseException as e:
            if isinstance(e, KeyboardInterrupt):
                log(f"api-check gagal ({type(e).__name__}: {e}) "
                    f"-> cancel")
                _cancel_or_record(pr, st, task_id,
                                  f"api-check {e}")
                raise
            log(f"api-check percobaan {_attempt + 1}/3 gagal "
                f"({type(e).__name__}: {e})"
                + (", retry" if _attempt < 2 else " -> cancel"))
            status, res = 0, {"error": f"network: {e}"}
            if _attempt < 2:
                continue
            _cancel_or_record(pr, st, task_id, f"api-check {e}")
            return 2, "network", 0.0, 0.0
        log(f"api-check: HTTP {status}, {result_text(res)}")
        _code0 = str(res.get("code") or res.get("status")
                     or "").lower()
        _retryable = (status == 0 or status >= 500 or
                      (_code0 not in ("rejected", "failed",
                                      "cancelled", "canceled",
                                      "attempts_exhausted",
                                      "use_screenshot")
                       and not _pr_response_ok(status, res)
                       and "screenshot" not in
                       json.dumps(res).lower()))
        if _retryable and _attempt < 2:
            log(f"api-check belum tuntas (HTTP {status}), "
                f"retry {_attempt + 1}/2 sebelum cancel")
            continue
        break
    code = str(res.get("code") or res.get("status") or "").lower()
    if code not in ("rejected", "failed", "cancelled",
                    "canceled") and _pr_response_ok(status, res):
        _clear_active(st, task_id)
        ledger({"event": "web_checked", "task_id": task_id,
                "action": action, "reward": task_reward,
                "already": already, "result": res})
        _clear_token_missing(st)
        log("tugas terkirim verifikasi (review/queued). "
            "Jangan unfollow/unlike.")
        return 0, "success", task_reward, 0.0
    if code in ("attempts_exhausted", "use_screenshot") or \
            "screenshot" in json.dumps(res).lower():
        log("api-check minta screenshot -> buat proof unik")
        try:
            proof = make_proof(url, task_id)
            if proof:
                s2, r2 = pr.submit_proof(task_id, proof)
                log(f"kirim proof: HTTP {s2}, {result_text(r2)}")
                if _pr_response_ok(s2, r2):
                    ledger({"event": "web_proof_submitted",
                            "task_id": task_id, "action": action,
                            "reward": task_reward, "proof": proof.name,
                            "result": r2})
                    _clear_active(st, task_id)
                    return 0, "success", task_reward, 0.0
                ledger({"event": "web_proof_failed",
                        "task_id": task_id, "action": action,
                        "detail": f"submit proof HTTP {s2}"})
                log("submit proof gagal -> cancel")
                _cancel_or_record(pr, st, task_id,
                                  f"submit proof HTTP {s2}")
                return 2, "failed", 0.0, 0.0
        except BaseException as e:
            log(f"proof gagal ({type(e).__name__}: {e}) -> cancel")
            _cancel_or_record(pr, st, task_id, f"proof {e}")
            if isinstance(e, KeyboardInterrupt):
                raise
            return 2, "failed", 0.0, 0.0
    # api-check tidak tuntas sesudah retry: WAJIB cancel
    # terverifikasi, jangan tinggalkan tugas started.
    ledger({"event": "web_check_unresolved", "task_id": task_id,
            "action": action, "reward": task_reward, "result": res})
    log("api-check belum tuntas sesudah retry -> cancel "
        "terverifikasi")
    _cancel_or_record(pr, st, task_id,
                      f"api-check unresolved HTTP {status} {code}")
    return 2, "failed", 0.0, 0.0


def _run_one_web_detail(action_want: str,
                        tanpa_like: bool = False):
    """IG saja (v3.1: TikTok dihapus atas perintah Ajayy)."""
    return _run_one_ig_detail(action_want, tanpa_like)


def run_one_web(action_want: str, tanpa_like: bool = False) -> int:
    return _run_one_web_detail(action_want, tanpa_like)[0]


def cmd_run_one_web(args) -> int:
    tanpa_like = bool(getattr(args, "tanpa_like", False)) or \
        bool(load_state().get("tanpa_like"))
    mode = _resolve_action_mode(args)
    if mode is None:
        return 2
    if mode == "like" and tanpa_like:
        log("Like only menimpa Tanpa like ON (tes like jalan)")
    # Auto-WD dicek sebelum mulai (saldo lama sudah lewat ambang
    # langsung cair, tidak nunggu Auto) dan sesudah tugas selesai.
    _wd_checkpoint()
    try:
        return run_one_web(_mode_action_want(mode), tanpa_like)
    finally:
        _wd_checkpoint(force=True)


def parse_jeda(text: str) -> tuple[int, int]:
    """--jeda MIN-MAX detik (atau satu angka). Default aman 120-240;
    lantai keras 5 detik (mis. 15-30 di IP HP sendiri diterima,
    dengan peringatan risiko di awal loop kalau di bawah 90)."""
    t = str(text).strip()
    try:
        if "-" in t:
            a, b = t.split("-", 1)
            lo, hi = int(a), int(b)
        else:
            lo = hi = int(t)
    except ValueError:
        raise argparse.ArgumentTypeError(
            f"--jeda harus MIN-MAX detik, mis. 120-240 (dapat: {text})")
    if lo < 5:
        raise argparse.ArgumentTypeError(
            "--jeda minimum 5 detik; default aman 120-240, "
            "di bawah 90 risiko flag/banned naik")
    if hi < lo or hi > 3600:
        raise argparse.ArgumentTypeError(
            "--jeda MAX harus >= MIN dan <= 3600 detik")
    return lo, hi


def _prefetch_next_follow_uid() -> None:
    """Saat jeda antar tugas: pre-resolve user_id kandidat follow
    berikutnya ke cache (tanpa start tugas), biar pipeline tidak
    kosong pas jeda selesai. Gagal = diam saja, dicoba lagi nanti.
    Bounded: satu kandidat, satu rantai resolusi."""
    try:
        if action_mode() == "like":
            return
        pr = PrWeb()
        _status, tasks, _counts = _fetch_available(pr, "follow",
                                                   page=20,
                                                   max_tasks=20)
        ig = ig_from_cookie()
        for t in _sort_candidates(tasks):
            if _norm_action(t) != "follow":
                continue
            if _slot_taken_blacklisted(t.get("id")):
                continue  # v4.4 prefetch skip kandidat basi
            url = _task_url(t)
            target = target_username_safe(url)
            if not target or ig._uid_cached(target):
                continue
            uid = ig.user_id(target)
            log(f"pre-resolve jeda: user_id @{target} tersimpan "
                f"di cache, follow berikutnya langsung jalan")
            return
    except Exception:
        pass


def _sleep_with_prefetch(seconds: float, label: str) -> None:
    """Jeda antar tugas sambil pre-resolve kandidat berikutnya.
    v4.1 prefetch jalan juga di Kilat (jeda pendek cukup buat
    satu resolusi), deadline keras = sisa jeda + 5 dtk: prefetch
    yang overrun dipotong dari jeda berikutnya secara jujur
    (log), bukan diam-diam memakan tempo."""
    if seconds >= 0.2:
        t0 = time.monotonic()
        _th = threading.Thread(target=_prefetch_next_follow_uid,
                               daemon=True)
        _th.start()
        _th.join(seconds + 5)  # deadline keras sisa jeda +5
        spent = time.monotonic() - t0
        if _th.is_alive():
            log(f"prefetch lewat deadline {seconds + 5:.1f}s, "
                f"lanjut tanpa nunggu (thread latar selesai "
                f"sendiri, hasil cache tetap kepakai)")
        seconds = max(0.0, seconds - spent)
    if seconds > 0:
        _sleep_countdown(seconds, label)


def _sleep_countdown(seconds: float, label: str) -> None:
    """Tidur dengan progress bar hidup satu baris di TTY (update tiap
    detik); bukan TTY = log berkala tiap <=30 dtk seperti lama."""
    total = float(seconds)
    if total <= 0:
        return
    if not sys.stdout.isatty():
        left = total
        log(f"{label}: tunggu {int(left)}s "
            f"({int(left) // 60}m{int(left) % 60:02d}d), "
            f"Ctrl+C berhenti")
        _last_log = left
        while left > 0:
            _check_stop()
            _wait_if_paused()  # pause tidak memakan sisa jeda
            step = min(2.0, left)
            time.sleep(step)
            left -= step
            if left > 0 and _last_log - left >= 30:
                _last_log = left
                log(f"  ...{label} sisa {int(left)}s")
        return
    start = time.monotonic()
    try:
        while True:
            elapsed = time.monotonic() - start
            left = total - elapsed
            if left <= 0:
                break
            cols = shutil.get_terminal_size((80, 24)).columns
            bar_w = max(10, min(30, cols - len(label) - 24))
            filled = int(bar_w * min(1.0, elapsed / total))
            bar = "#" * filled + "-" * (bar_w - filled)
            pct = int(100 * min(1.0, elapsed / total))
            sys.stdout.write(
                f"\r{paint(label, 'yellow')} "
                f"{paint('[' + bar + ']', 'cyan')} {pct:3d}% "
                f"sisa {int(left) // 60}m{int(left) % 60:02d}d   ")
            sys.stdout.flush()
            _check_stop()
            if _pause_requested():
                _wait_if_paused()
                start = time.monotonic() - elapsed
            time.sleep(min(1.0, left))
    finally:
        sys.stdout.write("\r" + " " * (term_cols() - 1) + "\r")
        sys.stdout.flush()
    log(f"{label} selesai")


def _wd_status_line() -> str:
    """Baris Auto WD untuk STATUS menu utama: ON/OFF + hasil cek
    terakhir (submit/pending/below/cooldown/dll) dalam bahasa
    manusia. Tidak pernah menampilkan alamat penuh."""
    try:
        cfg = _wd_config()
    except Exception:
        return "tidak diketahui"
    if not cfg["enabled"]:
        return "OFF (aktifkan di menu 8)"
    hasil = {
        "submitted": "TERKIRIM, menunggu paid",
        "pending": "WD pending di server, tahan submit baru",
        "below": f"saldo di bawah ambang ${cfg['threshold']:.2f}",
        "frozen": "siap WD belum cukup, sisanya beku freeze 24-48 jam",
        "cooldown": "tahan dulu, cooldown anti dobel (pengaman bekerja)",
        "blocked": "diblokir (2FA/email/alamat), selesaikan manual",
        "no_method": "saldo cukup tapi metode payout belum ada",
        "failed": "submit gagal, cooldown (lihat log)",
        "unknown": "status submit tidak tahu, tahan anti dobel",
        "dry_run": "tes kering saja, tidak submit",
        "off": "OFF (aktifkan di menu 8)",
    }.get(_LAST_WD_RESULT)
    base = f"ON, {hasil}" if hasil else \
        f"ON, ambang ${cfg['threshold']:.2f} (cek saat menu dibuka)"
    try:
        det = _wd_detail()
        if det.get("server_checked_wib"):
            base += (f" | server: {det['server_status']}"
                     + (f", cek ulang {det['server_next_check_wib']} WIB"
                        if det.get("server_next_check_wib") else ""))
    except Exception:
        pass
    return base


def _log_balance() -> float | None:
    global _LAST_BALANCE, _LAST_TOTAL_EARNED
    global _LAST_WD_RESULT, _MENU_WD_LAST_CHECK
    try:
        with spinner("cek saldo..."):
            pr = PrWeb()
            _, me = pr.me()
            user = me.get("user") or me
            _, summ = pr.summary()
        _LAST_BALANCE = money(user.get('balance'))
        _LAST_TOTAL_EARNED = _total_earned(summ)
        _remember_server_task_stats(summ)
        balance_box(user, summ)
        try:
            _LAST_WD_RESULT = maybe_auto_withdraw(
                pr, float(user.get('balance') or 0)) or ""
            _MENU_WD_LAST_CHECK = time.monotonic()
            if _LAST_WD_RESULT not in ("", "off", "below"):
                log(f"auto-WD: {_wd_status_line()}")
        except Exception as e:
            log(f"auto-WD cek gagal (lanjut): {type(e).__name__}: {e}")
        try:
            return float(user.get('balance'))
        except (TypeError, ValueError):
            return None
    except Exception as e:
        log(f"cek saldo gagal (lanjut): {type(e).__name__}: {e}")
        return None


def _menu_refresh_balance_wd(force: bool = False) -> None:
    """Refresh saldo + cek auto-WD dari menu utama, SEKALI per
    masuk menu / balik dari aksi yang mengubah saldo.

    Semua pengaman audit tetap di maybe_auto_withdraw (lock file,
    rekonsiliasi pending server, saldo segar, cooldown, 2FA stop).
    Throttle 60 detik antar cek menu supaya redraw/aksi ringan
    tidak memicu fetch/submit berulang; force=True untuk masuk
    menu pertama dan balik dari Auto/run/balance/profil/setup."""
    if not (env("PR_TOKEN") or env("PR_COOKIE")):
        return
    if not force and time.monotonic() - _MENU_WD_LAST_CHECK < 60:
        return
    _log_balance()


def _wd_checkpoint(force: bool = False) -> None:
    """Titik cek auto-WD untuk SEMUA mode tugas (menu/run-one/
    run-loop/auto): sebelum mulai, berkala, dan selesai. Throttle
    60 detik untuk cek non-force; submit tetap sekali berkat lock +
    cooldown + rekonsiliasi pending di maybe_auto_withdraw."""
    _menu_refresh_balance_wd(force=force)


def cmd_run_loop(args) -> int:
    """Loop berbatas: maks N tugas, jeda acak --jeda antar tugas,
    STOP saat IG block / cookie mati / tugas habis / cooldown."""
    _lock_run_profile(force=True)
    lo, hi = getattr(args, "jeda", (120, 240)) or (120, 240)
    global _JEDA_LO
    _JEDA_LO = lo
    _warn_jeda_cepat(lo)
    mode = _resolve_action_mode(args)
    if mode is None:
        return 2
    log(f"mode aksi: {_action_mode_label(mode)}")
    done = failed = 0
    reward = 0.0
    # Auto-WD: cek sebelum mulai, tiap 5 tugas, dan di akhir loop
    # (bukan cuma mode Auto). Anti dobel: lock+cooldown+reconcile.
    _wd_checkpoint()
    _wd_last_at = 0
    for i in range(max(1, args.max)):
        lo, hi, mode, _lc = _live_settings(args, lo, hi, mode)
        if _lc:
            _JEDA_LO = lo
            log(f"setting live berlaku: jeda {lo}-{hi}s, mode "
                f"{_action_mode_label(mode)}")
        log(f"=== run-loop {i + 1}/{args.max} ===")
        rc, outcome, rew, wait = _run_one_web_detail(
            _mode_action_want(mode),
            bool(getattr(args, "tanpa_like", False)) or
            bool(load_state().get("tanpa_like")))
        if outcome == "success":
            done += 1
            reward += rew
        elif outcome == "suspended":
            log(f"STOP loop: akun IG suspend. "
                f"{_suspend_suggestion()}")
            break
        elif outcome == "cookie_dead":
            log("STOP loop: cookie IG mati, Setup ulang cookie baru")
            break
        elif outcome == "pr_auth":
            log("STOP loop: token/sesi pr.social ditolak "
                "(auth error fetch), Setup ulang token")
            break
        elif outcome in ("blocked", "cooldown", "hourly_limit"):
            log(f"STOP loop: {outcome} (cooldown {int(wait)}s); "
                f"pakai mode auto kalau mau lanjut sendiri sesudahnya")
            break
        elif outcome == "active_task":
            log("STOP loop: tugas aktif nyangkut di server, "
                "cancel manual di my tasks dulu (bukan gagal "
                "tugas, tidak ada yang dibatalkan bot)")
            break
        elif outcome == "endpoint_html":
            log("STOP loop: endpoint GraphQL balas HTML "
                "(diagnostik marker di log atas, bukan gagal "
                "tugas biasa, bukan vonis cookie mati); cek "
                "IP/VPN stabil + challenge IG, tes 1 tugas "
                "menu 3 sesudahnya")
            break
        elif outcome == "token_missing":
            log("STOP loop: token dtsg tidak ketemu "
                "(halaman+cache+homepage kosong, POST belum "
                "terkirim, bukan gagal tugas, bukan cookie "
                "mati); cek IP/VPN stabil + challenge IG, "
                "tes 1 tugas menu 3 sesudahnya")
            break
        elif outcome == "no_tasks":
            _wd_checkpoint(force=True)
            log("loop berhenti: " + (_LAST_NO_TASKS_REASON
                or "tidak ada tugas tersedia"))
            break
        elif outcome == "follows_checked":
            if mode == "mix":
                log("follows lagi dicek server (bukan gagal), "
                    "switch like selama cooldown")
            else:
                log(f"STOP loop: follows lagi dicek server, "
                    f"tunggu {int(wait)}s (bukan gagal); pakai "
                    f"mode auto/Mix kalau mau lanjut sendiri")
                break
        elif outcome == "slot_gone":
            log("slot keduluan/pre-resolve skip (bukan gagal), "
                "jeda singkat lalu kandidat berikutnya")
        else:
            failed += 1
            log(f"tugas gagal ({outcome}), lanjut tugas berikutnya "
                f"sesudah jeda")
        if (i + 1) % 5 == 0:
            _wd_checkpoint(force=True)
            _wd_last_at = i + 1
        if i + 1 < args.max:
            if outcome == "follows_checked":
                # Mix switch like: jeda singkat saja, cooldown
                # follow jalan di state, bukan tidur penuh.
                _sleep_countdown(_slot_fail_wait(),
                                 "switch like, follows dicek")
            elif outcome == "slot_gone" or \
                    (outcome == "failed" and wait > 0):
                _sleep_countdown(wait if wait > 0
                                 else _slot_fail_wait(),
                                 "jeda singkat slot/start gagal")
            else:
                _w, _lbl = _next_task_wait(load_state(), lo, hi)
                _sleep_with_prefetch(_w, _lbl)
    if _wd_last_at != max(1, args.max):
        _wd_checkpoint(force=True)
    stats_box(done, failed, reward)
    log("run-loop selesai")
    return 0 if done else 2


def _write_worker_state(sukses=0, gagal=0, reward=0.0, percobaan=0,
                        started_ts=None, outcome="") -> None:
    """v2.0 Worker Monitor: status sesi asli ke runs/worker.json,
    dibaca bridge worker_json. Bukan angka contoh."""
    try:
        f = _runs_dir() / "worker.json"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps({
            "sukses_sesi": int(sukses), "gagal_sesi": int(gagal),
            "reward_sesi": round(float(reward or 0), 4),
            "percobaan": int(percobaan),
            "started_ts": started_ts,
            "updated_ts": time.time(),
            "paused": _pause_requested(),
            "last_outcome": str(outcome or ""),
            "profile": _effective_profile()}), encoding="utf-8")
    except Exception:
        pass


def cmd_auto(args) -> int:
    """FULL AUTO: loop tanpa batas sampai Ctrl+C (atau --max N).

    Follow dulu, like hanya kalau follow kosong (atau skip total
    dengan --tanpa-like), comment selalu skip
    (di _run_one_web_detail). Tugas habis = tunggu 10 menit cek
    lagi. Cookie mati = berhenti jelas. feedback_required/
    challenge/cooldown/hourly-limit = tunggu cooldown lalu lanjut
    sendiri. Error network/endpoint = retry backoff. Setiap
    kegagalan setelah start sudah cancel terverifikasi di dalam
    _run_one_web_detail; Ctrl+C di tengah tugas pun cancel dulu
    sebelum keluar, dan di sini dibersihkan sekali lagi."""
    _lock_run_profile(force=True)
    lo, hi = getattr(args, "jeda", (120, 240)) or (120, 240)
    global _JEDA_LO
    _JEDA_LO = lo
    _warn_jeda_cepat(lo)
    max_n = int(getattr(args, "max", 0) or 0)
    mode = _resolve_action_mode(args)
    if mode is None:
        return 2
    action = _mode_action_want(mode)
    sukses = gagal = percobaan = 0
    dead_strikes = 0
    reward = 0.0
    backoff = random.uniform(15.0, 30.0)  # v4.1 mulai 15-30
    gagal_beruntun = 0
    error_beruntun = 0
    try:
        _cfg0 = _wd_config()
        _thr0 = _wd_effective_threshold(_cfg0, _cfg0["method"])
    except Exception:
        _thr0 = None
    session = SessionStats(wd_threshold=_thr0)
    _session_started_ts = time.time()
    _write_worker_state(started_ts=_session_started_ts,
                        outcome="mulai")
    try:
        _bal0 = _log_balance()
        if _bal0 is not None:
            session.balance = _bal0
    except Exception:
        pass
    last_health = 0.0  # cek cookie langsung di awal auto
    banner()
    log("=== AUTO full otomatis jalan terus ===")
    log(f"profil aktif: {active_profile()}, log harian: "
        f"{daily_log_file().name}")
    log(f"mode aksi: {_action_mode_label(mode)}"
        + (" (menimpa Tanpa like ON)" if mode == "like" and
           load_state().get("tanpa_like") else ""))
    _antar = _wait_ranges(lo)["antar"] if lo < 45 else (lo, hi)
    log(f"jeda efektif antar tugas {_antar[0]:g}-{_antar[1]:g}s "
        f"+ lantai jeda server 3s antar ambil task "
        f"(preset {lo}-{hi}s), "
        f"{'tanpa batas' if not max_n else f'maks {max_n} tugas'}, "
        f"Ctrl+C berhenti bersih. Di Termux pakai termux-wake-lock "
        f"biar HP tidak tidur.")
    if brutal_awet_enabled(args):
        log("mode Brutal+Awet ON: burst 8-12 tugas + micro-pause "
            "20-45s, budget follow/like per jam, ramp akun baru, "
            "cooldown adaptif. Kecepatan dijaga, pola robot dibuang. "
            "Matikan di menu 16 kalau mau brutal murni.")
        log(f"budget: {_budget_line(load_state())}")
        _check_ip_change(load_state())
    try:
        _wd_cfg = _wd_config()
        if _wd_cfg["enabled"]:
            _saved = None
            if env("PR_TOKEN") or env("PR_COOKIE"):
                _saved, _, _wd_state = _saved_payout_method(PrWeb())
            if _saved:
                _warn_wd_threshold(_wd_cfg, _saved["method"],
                                   "tersimpan di akun")
            elif _wd_cfg["address"]:
                _warn_wd_threshold(_wd_cfg, _wd_cfg["method"],
                                   "config manual")
    except Exception as e:
        log(f"cek ambang auto-WD gagal (lanjut): "
            f"{type(e).__name__}: {e}")
    try:
        while True:
            _check_stop()
            _wait_if_paused()
            lo, hi, mode, _live_changed = _live_settings(
                args, lo, hi, mode)
            if _live_changed:
                _JEDA_LO = lo
                action = _mode_action_want(mode)
                log(f"setting live berlaku tugas ini: jeda "
                    f"{lo}-{hi}s, mode {_action_mode_label(mode)}, "
                    f"brutal+awet "
                    f"{'ON' if brutal_awet_enabled(args) else 'OFF'}, "
                    f"manasin "
                    f"{'ON' if manasin_enabled(args) else 'OFF'}, "
                    f"tanpa-like "
                    f"{'ON' if getattr(args, 'tanpa_like', False) else 'OFF'}")
            _write_worker_state(sukses, gagal, reward, percobaan,
                                _session_started_ts)
            if max_n and percobaan >= max_n:
                break
            if time.monotonic() - last_health >= 1800:  # 30 menit
                last_health = time.monotonic()
                h_status, h_msg = cookie_health_check()
                log(h_msg)
                if h_status == "dead":
                    # Goyang sesaat jangan langsung berhenti:
                    # tunggu + cek ulang sekali sebelum vonis.
                    log("sesi terdeteksi mati, konfirmasi ulang "
                        "60 detik lagi sebelum berhenti...")
                    _sleep_countdown(60, "konfirmasi sesi")
                    h_status, h_msg = cookie_health_check()
                    log(h_msg)
                if h_status in ("dead", "blocked", "suspended"):
                    log("STOP AUTO: cookie bermasalah (lihat "
                        "peringatan di atas). Perbaiki dulu, lalu "
                        "jalankan auto lagi. Tidak ada tugas aktif "
                        "yang ditinggalkan.")
                    break
            percobaan += 1
            log(f"=== auto tugas ke-{percobaan}"
                f"{f'/{max_n}' if max_n else ''} "
                f"(sukses {sukses}, gagal {gagal}, "
                f"estimasi ${reward:.4f}) ===")
            try:
                rc, outcome, rew, wait = _run_one_web_detail(
                    action, bool(getattr(args, "tanpa_like", False)) or
                    bool(load_state().get("tanpa_like")))
            except KeyboardInterrupt:
                raise
            except Exception as _e:
                # v1.9: satu error tak terduga TIDAK membunuh grind
                _write_crash(_e)
                try:
                    _st = load_state()
                    if _pending_cancel_ids(_st):
                        _cleanup_pending(PrWeb(), _st)
                except Exception:
                    pass
                gagal += 1
                error_beruntun += 1
                session.record(False)
                if error_beruntun >= 5:
                    log("STOP AUTO: 5x error tak terduga beruntun, "
                        "berhenti jujur. Detail di crash.log")
                    break
                _bo = min(30 * error_beruntun, 180)
                log(f"tugas ke-{percobaan} error, grind lanjut "
                    f"sesudah backoff {_bo} detik "
                    f"(error beruntun {error_beruntun}/5)")
                _sleep_countdown(_bo, "backoff error tak terduga")
                continue
            if outcome == "success":
                error_beruntun = 0
            if outcome == "success":
                dead_strikes = 0
                sukses += 1
                reward += rew
                session.record(True, rew)
                backoff = random.uniform(15.0, 30.0)
                gagal_beruntun = 0
                stats_box(sukses, gagal, reward, session=session)
                if percobaan % 10 == 0:
                    bal = _log_balance()
                    if bal is not None:
                        session.balance = bal
                if max_n and percobaan >= max_n:
                    break
                if manasin_enabled(args) and percobaan % 25 == 0:
                    # Refresh sesi ringan tiap 25 tugas (1 halaman
                    # feed, Set-Cookie tersimpan) ala browser asli.
                    w = warmup_account()
                    if w in ("blocked", "dead"):
                        log(f"manasin kena {w}, konfirmasi sesi "
                            f"60 detik lagi (tidak langsung stop)")
                        _sleep_countdown(60, "konfirmasi sesi")
                        h_status, h_msg = cookie_health_check()
                        log(h_msg)
                        if h_status in ("dead", "blocked", "suspended"):
                            log("STOP AUTO: sesi terkonfirmasi "
                                f"{h_status}, perbaiki akun dulu")
                            break
                        log("sesi ternyata hidup, auto lanjut")
                _w, _lbl = _next_task_wait(load_state(), lo, hi)
                _sleep_with_prefetch(_w, _lbl)
            elif outcome == "suspended":
                log(f"STOP AUTO: akun IG suspend, profil "
                    f"{active_profile()} ditandai. "
                    f"{_suspend_suggestion()}. Earnings beku: "
                    f"{_freeze_line()}")
                break
            elif outcome == "pr_auth":
                log("STOP AUTO: token/sesi pr.social ditolak "
                    "(auth error fetch, bukan tugas habis). "
                    "Setup ulang token pr.social lalu jalan lagi.")
                break
            elif outcome == "cookie_dead":
                # Konfirmasi dulu: sesi goyang sesaat (rotasi/IP)
                # jangan membunuh grind ratusan tugas.
                dead_strikes += 1
                if dead_strikes < 2:
                    log("sesi terdeteksi mati, tunggu 60 detik "
                        "lalu cek ulang sebelum berhenti...")
                    _sleep_countdown(60, "konfirmasi sesi")
                    h_status, h_msg = cookie_health_check()
                    log(h_msg)
                    if h_status == "ok":
                        dead_strikes = 0
                        log("sesi hidup lagi, auto lanjut")
                        continue
                log("STOP AUTO: cookie IG mati terkonfirmasi. "
                    "Ambil cookie IG baru lalu menu Setup / ganti "
                    "cookie, sesudah itu jalankan auto lagi. "
                    "Tips: jangan logout, jangan pakai cookie "
                    "yang sama di tempat lain, IP/VPN stabil.")
                break
            elif outcome in ("blocked", "cooldown", "hourly_limit"):
                gagal_beruntun = 0
                log(f"{outcome}: cooldown {int(wait)}s, auto lanjut "
                    f"sendiri sesudahnya (jangan paksa manual)")
                _wd_checkpoint()
                _sleep_countdown(wait, f"cooldown {outcome}")
            elif outcome == "no_tasks":
                percobaan -= 1  # bukan percobaan tugas, jangan hitung
                _wd_checkpoint()  # v2.7: WD dicek saat tunggu tugas
                tunggu = wait if wait > 0 else 90.0
                log(f"belum ada tugas yang bisa diambil "
                    f"({_LAST_NO_TASKS_REASON or 'alasan di log atas'}), "
                    f"cek lagi {int(tunggu)} detik")
                _sleep_countdown(tunggu, "tunggu tugas baru")
            elif outcome == "active_task":
                # Bukan gagal tugas: tidak ada tugas dimulai /
                # dibatalkan bot. Tunggu panjang lalu cek lagi,
                # bukan loop gagal tanpa henti.
                percobaan -= 1
                gagal_beruntun = 0
                tunggu = wait if wait > 0 else 300.0
                log(f"tugas aktif nyangkut di server, cancel "
                    f"manual di my tasks; cek lagi "
                    f"{int(tunggu)} detik (tidak dihitung gagal)")
                _wd_checkpoint()
                _sleep_countdown(tunggu, "tunggu cancel manual "
                                 "tugas aktif")
            elif outcome == "endpoint_html":
                # Bukan gagal tugas biasa: POST dibalas HTML,
                # tugas ter-blacklist 45 menit. Cooldown jujur
                # (rem streak), bukan loop tugas yang sama.
                percobaan -= 1
                gagal_beruntun = 0
                tunggu = wait if wait > 0 else 300.0
                log(f"endpoint GraphQL balas HTML, cooldown "
                    f"{int(tunggu)} detik lalu cek lagi "
                    f"(tidak dihitung gagal, bukan cookie mati)")
                _wd_checkpoint()
                _sleep_countdown(tunggu, "cooldown endpoint HTML")
            elif outcome == "token_missing":
                # Bukan gagal tugas: POST belum terkirim, slot
                # gate tidak terbakar. Cooldown jujur (rem error
                # identik di _record_token_missing), bukan loop
                # start->cancel tugas yang sama.
                percobaan -= 1
                gagal_beruntun = 0
                tunggu = wait if wait > 0 else 300.0
                log(f"token dtsg hilang, cooldown "
                    f"{int(tunggu)} detik lalu cek lagi "
                    f"(tidak dihitung gagal, bukan cookie mati)")
                _wd_checkpoint()
                _sleep_countdown(tunggu, "cooldown token dtsg")
            elif outcome == "follows_checked":
                # v4.6 bukan gagal: Mix+like boleh langsung
                # lanjut (run berikutnya switch like selama
                # cooldown follow), Follow only/Tanpa like
                # tunggu cooldown selesai, jangan loop start.
                percobaan -= 1
                gagal_beruntun = 0
                _tanpa = bool(getattr(args, "tanpa_like", False)) \
                    or bool(load_state().get("tanpa_like"))
                if mode == "mix" and not _tanpa:
                    log(f"follows lagi dicek server, switch "
                        f"like selama cooldown {int(wait)}s "
                        f"(tidak dihitung gagal)")
                    _sleep_countdown(_slot_fail_wait(),
                                     "switch like, follows dicek")
                else:
                    log(f"follows lagi dicek server, tunggu "
                        f"{int(wait)}s (tidak dihitung gagal, "
                        f"tidak loop start)")
                    _wd_checkpoint()
                    _sleep_countdown(wait,
                                     "cooldown follows dicek server")
            elif outcome == "gap":
                percobaan -= 1
                _sleep_countdown(wait, "jeda minimum antar aksi")
            elif outcome == "slot_gone":
                # v4.1 balapan slot/pre-resolve skip: BUKAN gagal
                # tugas, tidak masuk gagal beruntun, jeda 1-3 dtk.
                percobaan -= 1
                _sleep_countdown(wait if wait > 0
                                 else _slot_fail_wait(),
                                 "jeda singkat slot keduluan")
            elif outcome in ("network", "endpoint", "pending_cancel"):
                gagal += 1
                session.record(False)
                gagal_beruntun += 1
                # v4.1 hormati wait dari bawah sebagai lantai
                # (pending_cancel 300/endpoint 120 tetap), backoff
                # sendiri mulai 15-30 + jitter, bukan 60/120/240
                # persis robotik.
                _bo = max(float(wait or 0), backoff) \
                    + random.uniform(0, 5)
                log(f"{outcome}: retry backoff {int(_bo)}s")
                _sleep_countdown(_bo, f"backoff {outcome}")
                backoff = min(backoff * 2, 300.0)
            else:  # failed: tugas sudah cancel terverifikasi
                gagal += 1
                session.record(False)
                gagal_beruntun += 1
                log(f"tugas gagal ({outcome}) sudah dibatalkan "
                    f"terverifikasi")
                stats_box(sukses, gagal, reward, session=session)
                if percobaan % 10 == 0:
                    bal = _log_balance()
                    if bal is not None:
                        session.balance = bal
                if max_n and percobaan >= max_n:
                    break
                if gagal_beruntun >= 5 and \
                        getattr(args, "istirahat_gagal", False):
                    log("5x gagal beruntun, istirahat 10 menit biar "
                        "akun tumbal tidak makin kena flag "
                        "(--istirahat-gagal aktif)")
                    _sleep_countdown(600, "istirahat gagal beruntun")
                    gagal_beruntun = 0
                elif wait > 0:
                    # v4.1 start gagal: aksi IG belum terkirim,
                    # jeda 1-3 dtk dari bawah, bukan jeda penuh.
                    _sleep_countdown(wait, "jeda singkat start gagal")
                elif gagal_beruntun >= 5:
                    jeda_singkat = random.uniform(5, 15)
                    log(f"5x gagal beruntun (slot rebutan), jeda "
                        f"singkat {jeda_singkat:.0f} detik lalu "
                        f"lanjut — istirahat 10 menit mati default")
                    _sleep_countdown(jeda_singkat,
                                     "jeda singkat gagal beruntun")
                    gagal_beruntun = 0
                else:
                    _w, _lbl = _next_task_wait(load_state(), lo, hi)
                    _sleep_with_prefetch(_w, _lbl)
    except KeyboardInterrupt:
        log("STOP diterima, berhenti bersih...")
        try:
            pr = PrWeb()
            st = load_state()
            if _pending_cancel_ids(st):
                _cleanup_pending(pr, st)
            else:
                log("tidak ada tugas aktif yang perlu dibatalkan")
        except Exception as e:
            log(f"cleanup saat berhenti gagal ({e}); tugas nyangkut "
                f"tercatat di state dan dibersihkan run berikutnya "
                f"sebelum ambil tugas baru")
        _wd_checkpoint(force=True)
        stats_box(sukses, gagal, reward, session=session)
        log("AUTO berhenti")
        return 130
    bal = _log_balance()
    if bal is not None:
        session.balance = bal
    stats_box(sukses, gagal, reward, session=session)
    log("AUTO selesai")
    return 0 if sukses or not gagal else 2


AUTO_JEDA_PRESETS = {
    "0": ("Kilat", (5, 15)),
    "1": ("Brutal", (15, 30)),
    "2": ("Cepat", (45, 90)),
    "3": ("Aman", (120, 240)),
}


def _jeda_label(jeda: tuple[int, int]) -> str:
    for nama, preset in AUTO_JEDA_PRESETS.values():
        if tuple(jeda) == preset:
            return f"{nama} {jeda[0]}-{jeda[1]} detik"
    return f"Custom {jeda[0]}-{jeda[1]} detik"


def _last_auto_jeda() -> tuple[int, int] | None:
    """Pilihan jeda auto terakhir dari state (validasi ulang)."""
    raw = load_state().get("auto_jeda")
    try:
        lo, hi = int(raw[0]), int(raw[1])
        return parse_jeda(f"{lo}-{hi}")
    except Exception:
        return None


def _prompt_auto_jeda() -> tuple[int, int] | None:
    """Menu 5 Auto: tanya jeda dulu sebelum jalan.

    0 Kilat 5-15, 1 Brutal 15-30, 2 Cepat 45-90, 3 Aman 120-240,
    4 Custom. Enter = pilihan terakhir (belum pernah pilih = Aman).
    Pilihan disimpan ke state. 9/Ctrl+C = batal, kembali menu."""
    last = _last_auto_jeda()
    default = last or AUTO_JEDA_PRESETS["3"][1]
    print()
    jeda_lines = []
    for nomor, (nama, (lo, hi)) in AUTO_JEDA_PRESETS.items():
        tanda = "  <- terakhir" if last == (lo, hi) else ""
        jeda_lines.append((f"{nomor}. {nama:<7} {lo}-{hi} detik{tanda}",
                           ("cyan",)))
    tanda = "  <- terakhir" if last and \
        last not in [p for _, p in AUTO_JEDA_PRESETS.values()] else ""
    jeda_lines.append((f"4. Custom  ketik MIN-MAX, mis. 20-45{tanda}",
                       ("cyan",)))
    jeda_lines.append(("9. Kembali ke menu", ("red",)))
    jeda_lines.append((f"Enter = {_jeda_label(default)}"
                       f"{' (terakhir)' if last else ' (default)'}",
                       ("yellow",)))
    box("PILIH JEDA ANTAR TUGAS (AUTO)", jeda_lines)
    while True:
        try:
            choice = input(paint("Pilih jeda: ",
                                 "cyan", "bold")).strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return None
        if choice == "":
            jeda = default
            break
        if choice == "9":
            return None
        if choice in AUTO_JEDA_PRESETS:
            jeda = AUTO_JEDA_PRESETS[choice][1]
            break
        if choice == "4":
            try:
                raw = input("Jeda custom MIN-MAX detik "
                            "(mis. 20-45, Enter batal): ").strip()
            except (EOFError, KeyboardInterrupt):
                print()
                return None
            if not raw:
                continue
            try:
                jeda = parse_jeda(raw)
            except argparse.ArgumentTypeError as e:
                print(paint(f"Jeda tidak valid: {e}", "red"))
                continue
            break
        print(paint("Pilihan tidak dikenal, ketik 0-4, 9, atau Enter.",
                    "red"))
    st = load_state()
    st["auto_jeda"] = [jeda[0], jeda[1]]
    save_state(st)
    print(paint(f"Jeda dipilih: {_jeda_label(jeda)} "
                f"(diingat untuk berikutnya)", "green"))
    return jeda


def cmd_menu(args) -> int:
    """Menu interaktif Termux (stdlib saja, tanpa rich).

    Pola launcher-menu diadaptasi dari ide bot Termux sejenis, ditulis
    ulang sendiri. Kredensial dari config lokal hasil `setup` (atau
    environment variable); menu hanya menampilkan status terisi/kosong,
    tidak pernah nilainya.
    """
    import types
    ensure_setup()
    def _items():
        tanpa_like = bool(load_state().get("tanpa_like"))
        return [
            ("Cek cookies pr.social + IG", "cookies-check"),
            ("Lihat tugas IG tersedia", "list-tasks"),
            ("Jalankan 1 tugas", "run-one"),
            ("Loop maks 5 tugas (jeda aman)", "run-loop"),
            ("Auto jalan terus (full otomatis)", "auto"),
            ("Cek saldo", "balance"),
            ("Info withdraw", "withdraw-check"),
            ("Auto WD (atur/tes kering)", "auto-wd"),
            ("Dry-run (tanpa aksi)", "dry-run"),
            (f"Tanpa like: {'ON' if tanpa_like else 'OFF'}",
             "tanpa-like"),
            ("Setup / ganti cookie", "setup"),
            ("Logout (hapus config lokal)", "logout"),
            (f"Profil akun: {active_profile()} (multi-akun)",
             "profil"),
            (f"Manasin akun: "
             f"{'ON' if load_state().get('manasin', True) else 'OFF'}",
             "manasin"),
            ("Dashboard live (review/cair/sukses)", "dashboard"),
            (f"Brutal+Awet: "
             f"{'ON' if load_state().get('brutal_awet', True) else 'OFF'}"
             f" (burst+budget+ramp)", "brutal-awet"),
            (f"Mode aksi: "
             f"{'Mix' if action_mode() == 'mix' else _action_mode_label(action_mode())}",
             "action-mode"),
            ("Info akun: suspend + freeze + tugas max", "info-akun"),
        ]
    items = _items()
    # Masuk menu utama: refresh saldo + cek auto-WD SEKALI.
    # Saldo >= ambang & auto-WD ON = submit di sini juga, tidak
    # harus nunggu mode Auto; pengaman audit (pending server,
    # lock, saldo segar, cooldown, 2FA) tetap jalan penuh.
    _menu_refresh_balance_wd(force=True)
    icons = ["[cek]", "[list]", "[1x ]", "[loop]", "[AUTO]",
             "[$  ]", "[wd ]", "[awd]", "[dry]", "[nol]", "[set]",
             "[out]", "[prf]", "[pns]", "[dsh]", "[b+a]",
             "[act]", "[max]"]
    while True:
        items = _items()
        print()
        banner()
        cfg = config_status_line()
        head = [(f"{'Profil aktif':<16}: {active_profile()}",
                 ("magenta", "bold")),
                (f"{'Config lokal':<16}: {cfg}",
                 ("green",) if cfg.startswith("ADA") else ("red",))]
        for label, var in (("PR token/cookie", "PR_TOKEN"),
                           ("IG cookie", "IG_COOKIE"),
                           ("IG username", "IG_USERNAME")):
            filled = bool(env(var) or (var == "PR_TOKEN"
                                       and env("PR_COOKIE")))
            head.append((f"{label:<16}: "
                         f"{'terisi' if filled else 'KOSONG'}",
                         ("green",) if filled else ("red",)))
        head.append((f"{'Saldo':<16}: "
                     f"{_LAST_BALANCE or 'belum dicek (menu 6)'}",
                     ("yellow", "bold")))
        head.append((f"{'Sesi IG':<16}: {_session_status_line()}",
                     ("cyan",)))
        head.extend(_menu_stats_lines(
            _today_task_stats() if config_complete() else None))
        _am = action_mode()
        head.append((f"{'Mode aksi':<16}: "
                     f"{_action_mode_label(_am)}"
                     + (" (menimpa Tanpa like)"
                        if _am == "like" and
                        load_state().get("tanpa_like") else ""),
                     ("cyan", "bold")))
        head.append((f"{'Budget jam ini':<16}: "
                     f"{_budget_line(load_state())}", ("cyan",)))
        _susp = _suspended_info()
        _arsip = _suspend_archive_info()
        head.append((f"{'Tanda suspend':<16}: "
                     + (f"aktif sejak "
                        f"{_fmt_wib(float(_susp['ts']))} "
                        f"({_susp.get('source')}) - verifikasi "
                        f"ulang saat tugas berikutnya; "
                        f"{_suspend_suggestion()}"
                        if _susp else
                        f"arsip lama sejak "
                        f"{_fmt_wib(float(_arsip['ts']))} "
                        f"(cookie berubah/pulih, tidak ngeblokir)"
                        if _arsip else "tidak ada"),
                     ("red", "bold") if _susp else ("green",)))
        head.append((f"{'Freeze 24-48j':<16}: {_freeze_line()}",
                     ("cyan",)))
        head.append((f"{'Auto WD':<16}: {_wd_status_line()}",
                     ("green", "bold")
                     if _LAST_WD_RESULT == "submitted"
                     else ("yellow",)))
        box("STATUS", head)
        menu_lines = []
        for i, (label, _) in enumerate(items, 1):
            menu_lines.append((f"{i:>2}. {icons[i - 1]} {label}",
                               ("cyan",)))
        menu_lines.append((" 0. [x  ] Keluar", ("red",)))
        box("MENU", menu_lines)
        try:
            choice = input(paint("Pilih nomor: ", "cyan", "bold")).strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if choice == "0":
            return 0
        if not choice.isdigit() or not (1 <= int(choice) <= len(items)):
            print(paint("Pilihan tidak dikenal.", "red"))
            continue
        mode = items[int(choice) - 1][1]
        if mode == "action-mode":
            cur = action_mode()
            nxt = {"mix": "follow", "follow": "like",
                   "like": "mix"}[cur]
            _set_action_mode(nxt)
            print(paint("Mode aksi: " + _action_mode_label(nxt)
                        + (" — follow dulu, like kalau follow "
                           "kosong (Tanpa like menu 10 tetap "
                           "berlaku)" if nxt == "mix" else
                           " — cuma tugas follow, like/comment "
                           "tidak diambil; budget follow habis = "
                           "tunggu reset" if nxt == "follow" else
                           " — cuma tugas like buat tes like, "
                           "menimpa Tanpa like ON; budget like "
                           "habis = tunggu reset. Tes: menu 3 "
                           "Jalankan 1 tugas, lihat log like "
                           "terverifikasi/gagal"),
                        "green"))
            continue
        if mode == "brutal-awet":
            st = load_state()
            st["brutal_awet"] = not bool(st.get("brutal_awet", True))
            save_state(st)
            print(paint("Brutal+Awet: "
                        + ("ON (burst 8-12 + micro-pause, budget "
                           "follow/like, ramp akun baru, cooldown "
                           "adaptif — kecepatan dijaga, akun awet)"
                           if st["brutal_awet"] else
                           "OFF (brutal murni pilihan lu, risiko "
                           "block/sesi mati lebih tinggi)"), "green"))
            continue
        if mode == "manasin":
            st = load_state()
            st["manasin"] = not bool(st.get("manasin", True))
            save_state(st)
            print(paint("Manasin akun: "
                        + ("ON (aksi ringan di sela tugas auto)"
                           if st["manasin"] else "OFF"), "green"))
            continue
        if mode == "tanpa-like":
            st = load_state()
            st["tanpa_like"] = not bool(st.get("tanpa_like"))
            save_state(st)
            print(paint("Tanpa like: "
                        + ("ON (like di-skip total, follow saja)"
                           if st["tanpa_like"]
                           else "OFF (follow dulu, like kalau "
                                "follow kosong)"), "green"))
            continue
        jeda = (120, 240)
        if mode == "auto":
            jeda = _prompt_auto_jeda()
            if jeda is None:
                continue
        sub_args = types.SimpleNamespace(
            mode=mode, action=_mode_action_want(action_mode()),
            action_mode=action_mode(),
            max=0 if mode == "auto" else 5, jeda=jeda,
            tanpa_like=bool(load_state().get("tanpa_like")),
            tanpa_brutal_awet=not bool(
                load_state().get("brutal_awet", True)),
            tanpa_manasin=not bool(load_state().get("manasin", True)),
            live_settings=True)
        if mode not in ("setup", "logout", "profil", "info-akun",
                        "tanpa-like", "manasin", "brutal-awet",
                        "action-mode") and not config_complete() \
                and not env("PRSOCIAL_API_TOKEN"):
            print(paint(f"Config lokal {config_status_line()} — "
                        "setup dulu menu 11, tugas tidak dijalankan.",
                        "red"))
            continue
        cookies = bool(env("PR_TOKEN") or env("PR_COOKIE")) and \
            not env("PRSOCIAL_API_TOKEN")
        fn = {"cookies-check": cmd_cookies_check,
              "list-tasks": cmd_list_tasks_web if cookies
              else cmd_list_tasks,
              "run-one": cmd_run_one_web if cookies else cmd_run_one,
              "run-loop": cmd_run_loop,
              "auto": cmd_auto,
              "balance": cmd_balance_web if cookies else cmd_balance,
              "withdraw-check": cmd_withdraw_check,
              "auto-wd": cmd_auto_wd,
              "setup": cmd_setup,
              "logout": cmd_logout,
              "profil": cmd_profil,
              "dashboard": cmd_dashboard,
              "info-akun": cmd_info_akun,
              "dry-run": cmd_dry_run}[mode]
        try:
            rc = fn(sub_args)
        except KeyboardInterrupt:
            _MENU_STATS_CACHE.update(at=0.0, data=None)
            print("\nDibatalkan.")
            # Balik dari Auto/run yang di-Ctrl+C pun saldo bisa
            # sudah lewat ambang: cek auto-WD sekali sebelum redraw.
            if mode in ("auto", "run-one", "run-loop"):
                _menu_refresh_balance_wd(force=True)
            continue
        _MENU_STATS_CACHE.update(at=0.0, data=None)
        # Balik ke menu utama dari aksi yang mengubah saldo/setting:
        # refresh saldo + cek auto-WD sekali (throttle 60 dtk untuk
        # aksi ringan; balance sudah cek sendiri, tidak dobel).
        if mode in ("auto", "run-one", "run-loop", "auto-wd",
                    "profil", "setup", "logout"):
            _menu_refresh_balance_wd(force=True)
        else:
            _menu_refresh_balance_wd()
        print(paint("Selesai, balik ke menu." if rc == 0 else
                    f"Selesai (kode {rc}), balik ke menu.", "dim"))


def _add_action_mode_args(parser) -> None:
    """Flag mode aksi CLI (menimpa setting menu 17 untuk run ini
    saja, tidak mengubah setting tersimpan)."""
    g = parser.add_mutually_exclusive_group()
    g.add_argument("--follow-only", dest="action_mode",
                   action="store_const", const="follow",
                   help="Follow only: cuma tugas follow")
    g.add_argument("--like-only", dest="action_mode",
                   action="store_const", const="like",
                   help="Like only: cuma tugas like (tes like; "
                        "menimpa Tanpa like)")
    g.add_argument("--mix", dest="action_mode",
                   action="store_const", const="mix",
                   help="Mix: follow dulu, like kalau follow kosong")
    parser.set_defaults(action_mode=None)


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="mode", required=True)
    sub.add_parser("setup", help="isi/ganti kredensial (config lokal)")
    sub.add_parser("logout", help="hapus config lokal")
    sub.add_parser("health")
    sub.add_parser("cookies-check")
    sub.add_parser("login-check")
    lt = sub.add_parser("list-tasks")
    lt.add_argument("--action", choices=("follow", "like", "all"),
                    default="all")
    _add_action_mode_args(lt)
    sub.add_parser("link-account")
    sub.add_parser("accounts")
    r = sub.add_parser("run-one")
    r.add_argument("--action", choices=("follow", "like", "all"),
                   default="all",
                   help="follow/like/all (mode cookies: all=follow "
                        "dulu, like kalau follow kosong; mode API "
                        "key: follow/like)")
    r.add_argument("--tanpa-like", action="store_true",
                   help="skip tugas like total (mode Mix saja; "
                        "Like only menimpanya)")
    _add_action_mode_args(r)
    lp = sub.add_parser("run-loop")
    lp.add_argument("--max", type=int, default=5,
                    help="batas tugas per loop (default 5)")
    lp.add_argument("--jeda", type=parse_jeda, default=(120, 240),
                    metavar="MIN-MAX",
                    help="jeda acak antar tugas detik "
                         "(default 120-240, minimum 30; "
                         "di bawah 90 risiko flag naik)")
    lp.add_argument("--action", choices=("follow", "like", "all"),
                    default="all")
    lp.add_argument("--tanpa-manasin", action="store_true",
                    help="matikan mode manasin akun (default ON)")
    lp.add_argument("--tanpa-brutal-awet", action="store_true",
                    help="matikan Brutal+Awet (burst/budget/ramp/"
                         "cooldown adaptif); brutal murni")
    lp.add_argument("--tanpa-like", action="store_true",
                    help="skip tugas like total (mode Mix saja; "
                         "Like only menimpanya)")
    _add_action_mode_args(lp)
    ap = sub.add_parser("auto", help="FULL AUTO loop tanpa batas "
                        "(Ctrl+C berhenti bersih)")
    ap.add_argument("--max", type=int, default=0,
                    help="batas tugas (default 0 = tanpa batas)")
    ap.add_argument("--jeda", type=parse_jeda, default=(120, 240),
                    metavar="MIN-MAX",
                    help="jeda acak antar tugas detik "
                         "(default 120-240, minimum 30; "
                         "di bawah 90 risiko flag naik)")
    ap.add_argument("--action", choices=("follow", "like", "all"),
                    default="all")
    ap.add_argument("--tanpa-manasin", action="store_true",
                    help="matikan mode manasin akun (default ON)")
    ap.add_argument("--tanpa-brutal-awet", action="store_true",
                    help="matikan Brutal+Awet (burst/budget/ramp/"
                         "cooldown adaptif); brutal murni")
    ap.add_argument("--tanpa-like", action="store_true",
                    help="skip tugas like total (mode Mix saja; "
                         "Like only menimpanya)")
    _add_action_mode_args(ap)
    ap.add_argument("--istirahat-gagal", action="store_true",
                    help="aktifkan lagi istirahat 10 menit setelah "
                         "5x gagal beruntun (default OFF: jeda "
                         "singkat 5-15 detik lalu lanjut)")
    sub.add_parser("balance")
    sub.add_parser("withdraw-check")
    aw = sub.add_parser("auto-wd", help="atur auto-withdraw / tes kering")
    aw.add_argument("--dry-run", action="store_true",
                    help="tampilkan yang akan disubmit, tanpa submit")
    sub.add_parser("dry-run")
    ia = sub.add_parser("info-akun", help="status suspend + freeze "
                        "24-48j + cara kerja tugas max (menu 18)")
    ia.add_argument("--reset-suspend", action="store_true",
                    help="hapus tanda suspend sesudah appeal/pulih")
    sub.add_parser("menu", help="menu interaktif Termux")
    pf = sub.add_parser("profil", help="profil multi-akun tumbal")
    pf.add_argument("aksi", nargs="?", choices=("list", "pilih", "tambah"),
                    default="list")
    pf.add_argument("nama", nargs="?", default=None)
    db = sub.add_parser("dashboard", help="dashboard LIVE "
                        "review/cair/sukses (Ctrl+C berhenti)")
    db.add_argument("--once", action="store_true",
                    help="tampil sekali saja, tanpa loop live")
    db.add_argument("--debug", action="store_true",
                    help="tampilkan key summary + status history "
                         "(tanpa kredensial) buat diagnosa statistik")
    args = p.parse_args()
    if args.mode in ("cookies-check", "list-tasks", "run-one",
                     "run-loop", "auto", "balance", "dashboard"):
        ensure_setup()
    cookies = bool(env("PR_TOKEN") or env("PR_COOKIE")) and \
        not env("PRSOCIAL_API_TOKEN")
    fn = {"setup": cmd_setup, "logout": cmd_logout,
          "health": cmd_health, "login-check": cmd_login_check,
          "cookies-check": cmd_cookies_check,
          "list-tasks": cmd_list_tasks_web if cookies else cmd_list_tasks,
          "link-account": cmd_link_account,
          "accounts": cmd_accounts,
          "run-one": cmd_run_one_web if cookies else cmd_run_one,
          "run-loop": cmd_run_loop,
          "auto": cmd_auto,
          "balance": cmd_balance_web if cookies else cmd_balance,
          "withdraw-check": cmd_withdraw_check,
          "auto-wd": cmd_auto_wd,
          "menu": cmd_menu,
          "profil": cmd_profil,
          "dashboard": cmd_dashboard,
          "info-akun": cmd_info_akun,
          "dry-run": cmd_dry_run}[args.mode]
    return fn(args)


if __name__ == "__main__":
    raise SystemExit(main())
