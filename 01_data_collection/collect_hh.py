

import argparse
import hashlib
import json
import logging
import math
import os
import random
import sqlite3
import time
import threading
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
try:
    import requests
except ImportError:
    raise SystemExit("Установите зависимость: py -m pip install requests") from None

ROOT = Path(__file__).resolve().parent
API = "https://api.hh.ru"
LOG = logging.getLogger("hh")
EXPERIENCES = ["noExperience", "between1And3", "between3And6", "moreThan6"]
IT_CATEGORY_NAME = "Информационные технологии"
PRIORITY_QUERY = ('DevOps OR "Dev Ops" OR SRE OR "Site Reliability" OR '
                  'DevSecOps OR "Platform Engineer" OR "инженер платформы"')
PRIORITY_ROLE_IDS = {"96", "104", "112", "113", "114", "125", "160"}
PUBLIC_FIELDS = [
    "id", "name", "alternate_url", "area", "employer", "experience",
    "employment", "employment_form", "schedule", "work_format", "salary",
    "salary_range", "key_skills", "description", "published_at", "created_at",
    "initial_created_at", "archived", "professional_roles", "working_hours",
]


class APIError(RuntimeError):
    pass


class TemporarilyUnavailable(APIError):
    pass


class DownloadCancelled(APIError):
    pass


class RequestLimiter:
    def __init__(self, interval, cancel_event):
        self.interval = interval
        self.cancel_event = cancel_event
        self.lock = threading.Lock()
        self.next_start = 0.0
        self.blocked_until = 0.0

    def pause(self, seconds):
        if self.cancel_event.wait(max(0, seconds)):
            raise DownloadCancelled("Скачивание остановлено")

    def acquire(self):
        while True:
            if self.cancel_event.is_set():
                raise DownloadCancelled("Скачивание остановлено")
            with self.lock:
                now = time.monotonic()
                delay = max(self.next_start, self.blocked_until) - now
                if delay <= 0:
                    self.next_start = now + self.interval
                    return
            self.pause(min(delay, 0.25))

    def cooldown(self, seconds):
        with self.lock:
            self.blocked_until = max(self.blocked_until, time.monotonic() + seconds)
            self.interval = max(self.interval, min(10.0, max(1.0, self.interval * 1.5)))


def load_env(path):
    if path.exists():
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def floor_five_minutes(value):
    return value.replace(minute=value.minute // 5 * 5, second=0, microsecond=0)


def api_date(value):
    return value.strftime("%Y-%m-%dT%H:%M:%S%z")


def retry_delay(value, attempt):
    if value:
        try:
            seconds = float(value)
            if math.isfinite(seconds):
                return max(0, seconds)
        except ValueError:
            try:
                return max(0, (parsedate_to_datetime(value) -
                               datetime.now(timezone.utc)).total_seconds())
            except (ValueError, TypeError, OverflowError):
                pass
    return min(60, 2 ** attempt + random.uniform(0, 1))


def error_summary(body):
    try:
        data = json.loads(body)
        return "; ".join(
            ":".join(str(e.get(k, "")) for k in ("type", "value", "reason"))
            for e in data.get("errors", [])
        ) or str(data.get("error", "ошибка API"))
    except (ValueError, AttributeError, TypeError):
        return "ответ не в формате JSON"


class HHClient:
    def __init__(self, email, pause=1.2, retries=5):
        self.headers = {
            "User-Agent": f"BackendSalaryResearch/1.0 ({email})",
            "HH-User-Agent": f"BackendSalaryResearch/1.0 ({email})",
            "Accept": "application/json",
        }
        pause = float(pause)
        if not math.isfinite(pause) or pause < 0.5:
            raise ValueError("Интервал запросов должен быть конечным числом >= 0.5 секунды")
        self.pause = pause
        self.retries = retries
        self.cancel_event = threading.Event()
        self.limiter = RequestLimiter(self.pause, self.cancel_event)
        self._owner_thread = threading.get_ident()
        self._thread_local = threading.local()
        self._session_lock = threading.Lock()
        self.session = requests.Session()
        self._sessions = [self.session]

    def _session_for_thread(self):
        if threading.get_ident() == self._owner_thread:
            return self.session
        session = getattr(self._thread_local, "session", None)
        if session is None:
            session = requests.Session()
            session.trust_env = self.session.trust_env
            session.verify = self.session.verify
            session.cert = self.session.cert
            session.proxies.update(self.session.proxies)
            self._thread_local.session = session
            with self._session_lock:
                self._sessions.append(session)
        return session

    def close(self):
        self.cancel_event.set()
        for session in self._sessions:
            session.close()

    def request(self, path, params=None, form=None, missing_ok=False):
        if path == "/vacancies" and form is None:
            params = role_search_params(params, getattr(self, "allowed_role_ids", None))
        url = API + path
        for attempt in range(self.retries):
            self.limiter.acquire()
            try:
                with self._session_for_thread().request(
                    "POST" if form is not None else "GET", url,
                    params=params, data=form, headers=self.headers, timeout=(10, 40),
                ) as response:
                    status = response.status_code
                    if status < 400:
                        return response.json()
                    summary = error_summary(response.content)
                    if status in (404, 410) and missing_ok:
                        return None
                    if status in (401, 403):
                        raise APIError(
                            f"HTTP {status}: {summary}. Проверьте токен и доступ к API. "
                            "403 сам по себе не доказывает блокировку по стране IP. "
                            "При требовании капчи сбор остановлен; прогресс сохранён."
                        ) from None
                    if status != 429 and not 500 <= status <= 599:
                        raise APIError(f"HTTP {status} на {path}: {summary}") from None
                    delay = retry_delay(response.headers.get("Retry-After"), attempt + 1)
                    if status == 429:
                        self.limiter.cooldown(delay)
                    LOG.warning("HTTP %s; повтор через %.1f с", status, delay)
            except (ValueError, UnicodeError):
                raise APIError(f"Вместо JSON получен неожиданный ответ: {path}") from None
            except (requests.RequestException, TimeoutError, OSError) as exc:
                delay = retry_delay(None, attempt + 1)
                LOG.warning("Сетевая ошибка (%s); повтор через %.1f с",
                            type(exc).__name__, delay)
            if attempt + 1 < self.retries:
                self.limiter.pause(delay)
        raise TemporarilyUnavailable(f"Не удалось получить {path} после повторных попыток")

    def authorize(self, cache_path=ROOT / ".token_cache.json"):
        token = os.environ.get("HH_TOKEN", "").strip()
        if not token:
            client_id = os.environ.get("HH_CLIENT_ID", "").strip()
            secret = os.environ.get("HH_CLIENT_SECRET", "").strip()
            if not client_id or not secret:
                raise APIError(
                    "Заполните HH_CLIENT_ID и HH_CLIENT_SECRET в secrets.env "
                    "или задайте HH_TOKEN. Инструкция находится в README.md."
                )
            client_hash = hashlib.sha256(client_id.encode()).hexdigest()
            if cache_path.exists():
                cached = json.loads(cache_path.read_text(encoding="utf-8"))
                if cached.get("client_id_hash") == client_hash:
                    token = cached.get("access_token")
            if not token:
                response = self.request("/token", form={
                    "grant_type": "client_credentials", "client_id": client_id,
                    "client_secret": secret,
                })
                token = response.get("access_token")
                if not token:
                    raise APIError("API не вернул access_token")
                descriptor = os.open(cache_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                    json.dump({"client_id_hash": client_hash, "access_token": token}, stream)
        self.headers["Authorization"] = "Bearer " + token


def open_db(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.executescript("""
        CREATE TABLE IF NOT EXISTS vacancies (
            id TEXT PRIMARY KEY,
            status TEXT NOT NULL DEFAULT 'pending',
            first_seen_at TEXT NOT NULL,
            fetched_at TEXT,
            raw_json TEXT
        );
        CREATE TABLE IF NOT EXISTS observations (
            vacancy_id TEXT NOT NULL,
            search_key TEXT NOT NULL,
            area_id TEXT NOT NULL,
            query TEXT NOT NULL,
            observed_at TEXT NOT NULL,
            PRIMARY KEY (vacancy_id, search_key)
        );
        CREATE TABLE IF NOT EXISTS pages (
            search_key TEXT NOT NULL,
            page INTEGER NOT NULL,
            found INTEGER NOT NULL,
            pages INTEGER NOT NULL,
            item_count INTEGER NOT NULL,
            PRIMARY KEY (search_key, page)
        );
        CREATE TABLE IF NOT EXISTS coverage (
            search_key TEXT PRIMARY KEY,
            params_json TEXT NOT NULL,
            found INTEGER NOT NULL,
            truncated INTEGER NOT NULL,
            recorded_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS snapshots (
            fingerprint TEXT PRIMARY KEY,
            start_at TEXT NOT NULL,
            end_at TEXT NOT NULL,
            completed INTEGER NOT NULL DEFAULT 0
        );
        CREATE INDEX IF NOT EXISTS vacancies_pending_order
            ON vacancies(status, first_seen_at, id);
    """)
    return db


def search_key(params):
    canonical = {k: v for k, v in params.items() if k != "page"}
    return hashlib.sha256(json.dumps(canonical, sort_keys=True).encode()).hexdigest()


def save_page(db, params, response):
    key = search_key(params)
    stamp = now_iso()
    with db:
        ids = [str(item["id"]) for item in response.get("items", [])]
        db.executemany("INSERT OR IGNORE INTO vacancies(id, first_seen_at) VALUES (?, ?)",
                       [(vacancy_id, stamp) for vacancy_id in ids])
        db.executemany("INSERT OR IGNORE INTO observations VALUES (?, ?, ?, ?, ?)",
                       [(vacancy_id, key, str(params["area"]), params.get("text", ""), stamp)
                        for vacancy_id in ids])
        db.execute("INSERT OR REPLACE INTO pages VALUES (?, ?, ?, ?, ?)",
                   (key, params.get("page", 0), response["found"], response["pages"],
                    len(response.get("items", []))))


def get_page(client, db, params):
    params = role_search_params(params, getattr(client, "allowed_role_ids", None))
    cached = db.execute("SELECT * FROM pages WHERE search_key=? AND page=?",
                        (search_key(params), params.get("page", 0))).fetchone()
    if cached:
        return dict(cached)
    response = client.request("/vacancies", params)
    save_page(db, params, response)
    return {"found": response["found"], "pages": response["pages"],
            "item_count": len(response.get("items", []))}


def role_search_params(params, allowed_role_ids=None):
    result = dict(params or {})
    role = result.get("professional_role")
    if role is None or not str(role).isdigit():
        raise APIError("Каждый поисковый запрос должен содержать один ID IT-роли")
    role = str(role)
    if allowed_role_ids is not None and role not in allowed_role_ids:
        raise APIError(f"Роль {role} отсутствует в выбранной IT-категории hh.ru")
    result["professional_role"] = role
    return result


def vacancy_search_params(area_id, query, role_ids=None):
    if not role_ids or len(role_ids) != 1:
        raise APIError("Для поискового запроса укажите ровно одну IT-роль")
    params = {"area": str(area_id), "host": "hh.ru", "professional_role": str(role_ids[0])}
    if query:
        params.update(text=query, search_field="name")
    return role_search_params(params)


def resolve_it_roles(client, data_dir):
    dictionary = client.request("/professional_roles")
    categories = [c for c in dictionary.get("categories", [])
                  if c.get("name", "").casefold() == IT_CATEGORY_NAME.casefold()]
    if len(categories) != 1:
        raise APIError("Не найдена однозначная категория 'Информационные технологии' в hh.ru")
    roles = {str(r["id"]): r["name"] for r in categories[0].get("roles", [])
             if not r.get("search_deprecated", False)}
    if not roles or "96" not in roles or "160" not in roles:
        raise APIError("В IT-справочнике отсутствуют роли разработчика или DevOps; проверьте справочник")
    (data_dir / "professional_roles.json").write_text(
        json.dumps(dictionary, ensure_ascii=False, indent=2), encoding="utf-8")
    return roles


def build_search_jobs(cities, queries, role_ids, priority=True):
    roles = sorted({str(r) for r in role_ids}, key=lambda r: (r != "160", int(r)))
    candidates = []
    if priority:
        for name, area_id in cities:
            if "160" in roles:
                candidates.append((name, area_id, "", "160"))
            for role in roles:
                if role in PRIORITY_ROLE_IDS:
                    candidates.append((name, area_id, PRIORITY_QUERY, role))
    # Пустой запрос обязателен: старый языковой список не ограничивает IT-сбор.
    for query in dict.fromkeys(["", *queries]):
        for name, area_id in cities:
            for role in roles:
                candidates.append((name, area_id, query, role))
    return list(dict.fromkeys(candidates))


def collect_slice(client, db, area_id, query, start, end, experience=None, role_ids=None):
    params = {
        **vacancy_search_params(area_id, query, role_ids),
        "date_from": api_date(start), "date_to": api_date(end),
        "per_page": 100, "page": 0, "order_by": "publication_time", "host": "hh.ru",
    }
    if experience:
        params["experience"] = experience
    first = get_page(client, db, params)
    found = first["found"]
    LOG.info("Регион %s | %s | %s — %s | найдено %s",
             area_id, query, start.date(), end.date(), found)
    if found > 2000:
        if end - start > timedelta(minutes=5):
            middle = floor_five_minutes(start + (end - start) / 2)
            collect_slice(client, db, area_id, query, start, middle, experience, role_ids)
            collect_slice(client, db, area_id, query, middle, end, experience, role_ids)
            return
        if experience is None:
            for value in EXPERIENCES:
                collect_slice(client, db, area_id, query, start, end, value, role_ids)
            with db:
                db.execute("INSERT OR REPLACE INTO coverage VALUES (?, ?, ?, ?, ?)",
                           (search_key(params), json.dumps(params, ensure_ascii=False),
                            found, 1, now_iso()))
            LOG.warning("Плотный интервал разбит по опыту; полноту нужно проверить")
            return
    truncated = found > 2000
    for page in range(1, min(first["pages"], 20)):
        params["page"] = page
        get_page(client, db, params)
    with db:
        db.execute("INSERT OR REPLACE INTO coverage VALUES (?, ?, ?, ?, ?)",
                   (search_key(params), json.dumps(params, ensure_ascii=False),
                    found, int(truncated), now_iso()))
    if truncated:
        LOG.warning("Осталась неполная выдача: %s результатов", found)


def resolve_cities(client, names, data_dir):
    areas = client.request("/areas")
    (data_dir / "areas.json").write_text(
        json.dumps(areas, ensure_ascii=False, indent=2), encoding="utf-8")
    russia = next((x for x in areas if x["name"] == "Россия"), None)
    if russia is None:
        raise APIError("В справочнике регионов не найдена Россия")
    index = {}

    def walk(node):
        index.setdefault(node["name"].casefold(), []).append(node["id"])
        for child in node.get("areas", []):
            walk(child)

    walk(russia)
    result = []
    for name in names:
        ids = index.get(name.casefold(), [])
        if len(ids) != 1:
            raise APIError(f"Город '{name}': найдено {len(ids)} совпадений. Уточните config.json")
        result.append((name, ids[0]))
    return result


def duration_text(seconds):
    seconds = max(0, int(seconds))
    hours, remainder = divmod(seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    return f"{hours:02}:{minutes:02}:{seconds:02}"


def fetch_details(client, db, limit=0, workers=1):
    if not 1 <= workers <= 4:
        raise ValueError("Число загрузчиков должно быть от 1 до 4")
    count = 0
    processed = 0
    total = db.execute("SELECT COUNT(*) FROM vacancies WHERE status='pending'").fetchone()[0]
    started = time.monotonic()
    LOG.info("[Карточки] В очереди %s; загрузчиков %s; лимит новых за запуск: %s",
             total, workers, limit or "нет")

    def progress():
        elapsed = max(time.monotonic() - started, 0.001)
        rate = processed * 60 / elapsed
        remaining = total - processed
        estimate = remaining * elapsed / processed
        LOG.info(
            "[Карточки] Обработано %s/%s (%.1f%%); скачано новых %s; осталось %s; "
            "скорость %.1f карточек/мин; оценка остатка очереди %s",
            processed, total, processed * 100 / total, count, remaining, rate,
            duration_text(estimate),
        )

    def save_result(vacancy_id, data):
        nonlocal count, processed
        stamp = now_iso()
        if data is None:
            with db:
                db.execute("UPDATE vacancies SET status='missing', fetched_at=? WHERE id=?",
                           (stamp, vacancy_id))
        else:
            if not isinstance(data, dict) or (data.get("id") is not None and str(data["id"]) != vacancy_id):
                raise APIError(f"Неожиданная карточка для ID {vacancy_id}; очередь сохранена")
            public = {key: data.get(key) for key in PUBLIC_FIELDS}
            employer = public.get("employer") or {}
            public["employer"] = {key: employer.get(key) for key in ("id", "name")}
            with db:
                db.execute("UPDATE vacancies SET status='ok', fetched_at=?, raw_json=? WHERE id=?",
                           (stamp, json.dumps(public, ensure_ascii=False), vacancy_id))
            count += 1
        processed += 1
        if processed % 25 == 0 or processed == 1:
            progress()

    cursor = db.execute("SELECT id FROM vacancies WHERE status='pending' ORDER BY first_seen_at, id")
    try:
        if workers == 1:
            for row in cursor:
                if limit and count >= limit:
                    break
                vacancy_id = row["id"]
                save_result(vacancy_id, client.request(f"/vacancies/{vacancy_id}", missing_ok=True))
        else:
            executor = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="hh-detail")
            in_flight = {}
            exhausted = False
            aborted = False

            def submit_available():
                nonlocal exhausted
                while not exhausted and len(in_flight) < workers:
                    # Успешные ответы уже выполняющихся задач также входят в лимит.
                    if limit and count + len(in_flight) >= limit:
                        break
                    row = cursor.fetchone()
                    if row is None:
                        exhausted = True
                        break
                    vacancy_id = row["id"]
                    future = executor.submit(client.request, f"/vacancies/{vacancy_id}", missing_ok=True)
                    in_flight[future] = vacancy_id

            try:
                submit_available()
                while in_flight:
                    done, _ = wait(in_flight, timeout=0.25, return_when=FIRST_COMPLETED)
                    for future in done:
                        vacancy_id = in_flight.pop(future)
                        save_result(vacancy_id, future.result())
                    submit_available()
            except BaseException:
                aborted = True
                cancel_event = getattr(client, "cancel_event", None)
                if cancel_event is not None:
                    cancel_event.set()
                for future in in_flight:
                    future.cancel()
                LOG.info("Останавливаю загрузчики и сохраняю уже полученные карточки")
                raise
            finally:
                executor.shutdown(wait=True, cancel_futures=True)
                if aborted:
                    # Завершённые HTTP-ответы сохраняем даже при Ctrl+C или ошибке соседа.
                    for future, vacancy_id in in_flight.items():
                        if future.cancelled() or not future.done() or future.exception() is not None:
                            continue
                        try:
                            save_result(vacancy_id, future.result())
                        except (APIError, OSError, ValueError, sqlite3.Error):
                            LOG.error("Не удалось сохранить ID %s; он остаётся в очереди", vacancy_id)
    finally:
        cursor.close()
        if processed:
            progress()
    LOG.info("За этот запуск скачано карточек: %s", count)


def get_snapshot(db, config):
    fingerprint = hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()
    old = db.execute("SELECT * FROM snapshots WHERE fingerprint=?", (fingerprint,)).fetchone()
    if old and not old["completed"]:
        return fingerprint, datetime.fromisoformat(old["start_at"]), datetime.fromisoformat(old["end_at"])
    # На следующем завершённом запуске появится новый временной снимок поиска.
    end = floor_five_minutes(datetime.now(timezone.utc))
    start = end - timedelta(days=config["days"])
    with db:
        db.execute("INSERT OR REPLACE INTO snapshots VALUES (?, ?, ?, 0)",
                   (fingerprint, start.isoformat(), end.isoformat()))
    return fingerprint, start, end


def export_saved_data(data_dir):
    import prepare_dataset
    if getattr(prepare_dataset, "IT_EXPORT_VERSION", 0) != 1:
        raise ValueError("Для IT-выгрузки замените prepare_dataset.py вместе с collect_hh.py из одного обновления")
    LOG.info("[CSV] Обновляю таблицы и отчёт по сохранённым карточкам")
    prepare_dataset.export_dataset(data_dir)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Два поисковых запроса и одна карточка")
    parser.add_argument("--count-only", action="store_true",
                        help="Показать found по фильтрам без обхода страниц и скачивания карточек")
    parser.add_argument("--test", action="store_true", help="До 20 карточек первого приоритетного поиска DevOps")
    parser.add_argument("--max-new", type=int, default=0, help="Лимит новых карточек за запуск; 0 — без лимита")
    parser.add_argument("--days", type=int, default=None,
                        help="Период поиска: 1–365 дней; имеет приоритет над days в config.json")
    parser.add_argument("--workers", type=int, default=2,
                        help="Количество загрузчиков карточек: 1–4, по умолчанию 2")
    parser.add_argument("--pause", type=float, default=None,
                        help="Общий интервал между началами HTTP-запросов; минимум 0.5 секунды")
    parser.add_argument("--config", type=Path, default=ROOT / "config.json")
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data")
    args = parser.parse_args()
    if args.max_new < 0:
        parser.error("--max-new должен быть >= 0")
    if args.days is not None and not 1 <= args.days <= 365:
        parser.error("--days должен быть от 1 до 365")
    if not 1 <= args.workers <= 4:
        parser.error("--workers должен быть от 1 до 4")
    if args.pause is not None and (not math.isfinite(args.pause) or args.pause < 0.5):
        parser.error("--pause должен быть конечным числом >= 0.5")
    args.data_dir.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s",
                        handlers=[logging.StreamHandler(), logging.FileHandler(
                            args.data_dir / "collection.log", encoding="utf-8")])
    db = None
    client = None
    config = {}
    error_code = 0
    try:
        load_env(ROOT / "secrets.env")
        email = os.environ.get("HH_EMAIL", "").strip()
        if not email or "@" not in email or "example.com" in email:
            raise APIError("Укажите свою контактную почту HH_EMAIL в secrets.env")
        config = json.loads(args.config.read_text(encoding="utf-8-sig"))
        if args.days is not None:
            config["days"] = args.days
        config.setdefault("queries", [""])
        if (not config["cities"] or not isinstance(config["queries"], list)
                or not all(isinstance(q, str) for q in config["queries"])
                or not 1 <= config["days"] <= 365):
            raise APIError("Нужны непустые cities, список queries и days от 1 до 365")
        config["collection_scope"] = "all_it_v1"
        config["queries"] = list(dict.fromkeys(["", *config["queries"]]))
        config.setdefault("priority_devops_sre", True)
        pause = args.pause if args.pause is not None else config.get("pause_seconds", 1.2)
        client = HHClient(email, pause)
        LOG.info("Загрузчиков: %s; общий интервал HTTP-запросов %.2f с; соединения переиспользуются",
                 args.workers, client.pause)
        client.authorize()
        roles = resolve_it_roles(client, args.data_dir)
        role_ids = list(roles)
        client.allowed_role_ids = set(role_ids)
        config["professional_roles"] = roles
        cities = resolve_cities(client, config["cities"], args.data_dir)
        jobs = build_search_jobs(cities, config["queries"], role_ids, config["priority_devops_sre"])
        LOG.info("[Поиск] Все IT-роли: %s; заданий: %s; приоритет DevOps/SRE: %s",
                 len(roles), len(jobs), config["priority_devops_sre"])
        if args.count_only:
            end = floor_five_minutes(datetime.now(timezone.utc))
            start = end - timedelta(days=config["days"])
            counts = []
            for name, area_id, query, role in jobs:
                params = {**vacancy_search_params(area_id, query, [role]),
                          "date_from": api_date(start), "date_to": api_date(end),
                          "per_page": 1, "page": 0}
                result = client.request("/vacancies", params)
                counts.append({"region": name, "query": query,
                               "professional_role": role, "found": result["found"]})
            print(json.dumps({"counts": counts, "date_from": api_date(start), "date_to": api_date(end),
                              "note": "Это found по фильтрам до проверки карточек. Запросы могут пересекаться; сумма не равна числу уникальных разработчиков."},
                             ensure_ascii=False, indent=2))
            return 0
        if args.check:
            name, area_id, query, role = jobs[0]
            result = None
            for _ in range(2):
                result = client.request("/vacancies", {
                    **vacancy_search_params(area_id, query, [role]),
                    "per_page": 1, "host": "hh.ru",
                })
            if result["items"]:
                vacancy_id = result["items"][0]["id"]
                detail = client.request(f"/vacancies/{vacancy_id}", missing_ok=True)
                if detail is None:
                    raise APIError("Поиск доступен, но тестовая карточка исчезла. Повторите --check")
                LOG.info("Поиск и карточка доступны. Пример: %s; навыков: %s",
                         detail["name"], len(detail.get("key_skills") or []))
            else:
                LOG.info("Поиск доступен, но результатов нет; карточки ещё не проверены")
            return 0
        db = open_db(args.data_dir / "vacancies.sqlite")
        settings_key = hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()[:12]
        (args.data_dir / f"config_{settings_key}.json").write_text(
            json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")
        if not args.test and db.execute("SELECT 1 FROM vacancies WHERE status='pending' LIMIT 1").fetchone():
            fetch_details(client, db, args.max_new, workers=args.workers)
            if args.max_new:
                return 0
        fingerprint, start, end = get_snapshot(db, config)
        if args.test:
            name, area_id, query, role = jobs[0]
            params = {**vacancy_search_params(area_id, query, [role]),
                      "per_page": 20, "page": 0,
                      "date_from": api_date(start), "date_to": api_date(end), "host": "hh.ru"}
            get_page(client, db, params)
        else:
            LOG.info("[Поиск] Регионы: %s; запросы: %s; роли: %s; период: %s — %s",
                     len(cities), len(config["queries"]), role_ids or "без фильтра", start.date(), end.date())
            for name, area_id, query, role in jobs:
                LOG.info("Регион: %s | роль: %s (%s)", name, role, roles[role])
                collect_slice(client, db, area_id, query, start, end, role_ids=[role])
        fetch_details(client, db, min(args.max_new or 20, 20) if args.test else args.max_new,
                      workers=args.workers)
        pending = db.execute("SELECT COUNT(*) FROM vacancies WHERE status='pending'").fetchone()[0]
        if not pending and not args.test:
            with db:
                db.execute("UPDATE snapshots SET completed=1 WHERE fingerprint=?", (fingerprint,))
        LOG.info("Осталось карточек в очереди: %s", pending)
    except KeyboardInterrupt:
        LOG.info("Остановлено пользователем. Уже полученные данные сохранены")
        error_code = 130
    except (APIError, OSError, ValueError, KeyError, sqlite3.Error) as exc:
        LOG.error("%s", exc)
        error_code = 1
    finally:
        if client is not None:
            client.close()
        if db is not None:
            db.close()
            try:
                export_saved_data(args.data_dir)
            except (OSError, ValueError, KeyError, sqlite3.Error, ImportError) as exc:
                LOG.error("CSV не обновлены: %s. Данные сохранены в SQLite. "
                          "Закройте таблицы в Excel и повторите экспорт через prepare_dataset.py", exc)
                if not error_code:
                    error_code = 1
    return error_code


if __name__ == "__main__":
    raise SystemExit(main())
