
import argparse
import csv
import hashlib
import json
import math
import re
import sqlite3
from collections import Counter
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
IT_EXPORT_VERSION = 1

ALIASES = {
    "postgres": "PostgreSQL", "postgresql": "PostgreSQL", "postgres sql": "PostgreSQL",
    "golang": "Go", "go": "Go", "k8s": "Kubernetes", "kubernetes": "Kubernetes",
    "docker": "Docker", "docker-compose": "Docker Compose", "docker compose": "Docker Compose",
    "nodejs": "Node.js", "node.js": "Node.js", "node js": "Node.js",
    "ci/cd": "CI/CD", "ci cd": "CI/CD", "gitlab ci": "GitLab CI",
    "gitlab ci/cd": "GitLab CI", "spring boot": "Spring Boot", "spring": "Spring",
    "java": "Java", "python": "Python", "sql": "SQL", "mysql": "MySQL",
    "mongodb": "MongoDB", "redis": "Redis", "kafka": "Kafka", "apache kafka": "Kafka",
    "rabbitmq": "RabbitMQ", "linux": "Linux", "git": "Git", "php": "PHP",
    "c#": "C#", ".net": ".NET", "kotlin": "Kotlin", "scala": "Scala", "ruby": "Ruby",
    "terraform": "Terraform", "ansible": "Ansible", "jenkins": "Jenkins", "helm": "Helm",
    "prometheus": "Prometheus", "grafana": "Grafana", "openshift": "OpenShift",
    "aws": "AWS", "amazon web services": "AWS", "azure": "Azure",
    "microsoft azure": "Azure", "gcp": "GCP", "google cloud platform": "GCP",
}
INFRASTRUCTURE = {
    "Docker", "Docker Compose", "Kubernetes", "CI/CD", "GitLab CI", "Jenkins",
    "Terraform", "Ansible", "Helm", "OpenShift", "Linux", "Prometheus", "Grafana",
    "AWS", "Azure", "GCP",
}
BACKEND = re.compile(r"back[\s-]*end|б[эе]к[эе]нд|серверн.{0,12}разработ", re.I)
OTHER_ROLE = re.compile(
    r"front[\s-]*end|фронт[эе]нд|full[\s-]*stack|фул[л]?ст[эе]к|android|\bios\b|"
    r"flutter|react\s*native|data\s*(scientist|engineer|analyst)|machine\s*learning|"
    r"ml[\s-]*engineer|аналитик|тестиров|\b(?:aqa|sdet|qa)\b|devops|\bsre\b|"
    r"преподав|ментор|рекрутер|recruiter|unity|unreal|embedded|встраиваем", re.I)
DEVELOPER = re.compile(r"разработ|программист|developer|software\s*engineer", re.I)
LANGUAGE = re.compile(r"\bjava\b|python|golang|\bgo\b|php|c#|\.net|node\.?js|kotlin|scala|ruby", re.I)
SERVER_STACK = re.compile(r"spring|django|fastapi|flask|asp\.net|nestjs|express\.?js|"
                          r"laravel|symfony|ruby\s*on\s*rails|grpc|б[эе]к[эе]нд|back[\s-]*end", re.I)

IT_ROLE_IDS = {"10", "12", "25", "34", "36", "73", "96", "104", "107", "112",
               "113", "114", "116", "121", "124", "125", "126", "148", "150",
               "155", "156", "157", "160", "164", "165"}
DIRECTIONS = {
    "backend", "frontend", "fullstack", "mobile", "devops_sre", "qa",
    "data_engineering", "data_science", "analytics", "system_analysis",
    "business_analysis", "system_admin", "network", "security", "embedded",
    "gamedev", "desktop", "1c", "software_other", "management", "design",
    "technical_writing", "support", "it_other", "mixed", "unknown", "out_of_scope",
}
DIRECTION_RULES = {
    "backend": BACKEND.pattern,
    "frontend": r"front[\s-]*end|фронт[эе]нд|\b(?:react|vue|angular)\b",
    "fullstack": r"full[\s-]*stack|фулл?ст[эе]к",
    "mobile": r"\b(?:android|ios|flutter|swift|mobile)\b|react\s*native|мобильн.{0,18}разработ",
    "devops_sre": r"dev[\s-]*ops|devsecops|\bsre\b|site\s*reliability",
    "qa": r"\b(?:aqa|qa|qc|sdet)\b|quality\s*(?:assurance|engineer)|test\s*(?:automation\s*)?engineer|тестиров|автоматизац.{0,25}тест",
    "data_engineering": r"data\s*engineer|инженер.{0,8}данных|\betl\b",
    "data_science": r"data\s*scien|дата[\s-]*сайен|machine\s*learning|\bml[\s-]*(?:engineer|инженер)|\bnlp\b|computer\s*vision",
    "analytics": r"data\s*analyst|аналитик.{0,8}данных|\bbi[\s-]*(?:аналитик|analyst)|продуктов.{0,8}аналитик",
    "system_analysis": r"системн.{0,8}аналитик|systems?\s*analyst",
    "business_analysis": r"бизнес[\s-]*аналитик|business\s*analyst",
    "system_admin": r"системн.{0,8}администратор|сисадмин|sysadmin|system\s*administrator",
    "network": r"сетев.{0,8}инженер|network\s*engineer",
    "security": r"информационн.{0,12}безопасност|кибербезопасност|cyber\s*security|security\s*engineer|\bappsec\b|\bpentest",
    "embedded": r"\bembedded\b|firmware|встраиваем|микроконтроллер|\bfpga\b|\bплк\b|\bplc\b",
    "gamedev": r"\b(?:unity|unreal|gamedev)\b|game\s*developer|разработ.{0,12}игр",
    "desktop": r"\bdesktop\b|\b(?:wpf|winforms|qt)\b|настольн.{0,12}приложен",
    "1c": r"(?<!\w)[1１]\s*[:сc](?!\w)|(?<!\w)1с(?=[:\s-]|$)",
    "design": r"\b(?:ux|ui)\b|веб[\s-]*дизайн|web[\s-]*design|дизайнер\s*интерфейс",
    "technical_writing": r"техническ.{0,8}писател|technical\s*writer",
    "support": r"тех(?:ническ.{0,8})?[\s-]*поддерж|technical\s*support|help[\s-]*desk",
}
HARDWARE_DESIGN = re.compile(r"физическ.{0,25}проектирован|\b(?:vlsi|asic|сбис)\b|проектирован.{0,20}микросхем", re.I)
NON_IT_TITLE = re.compile(r"технолог.{0,15}разработ|рекрутер|recruiter|преподав|учител|менеджер.{0,10}продаж|\bчпу\b|\bcnc\b", re.I)
ROLE_DIRECTIONS = {
    "96": "software_other", "104": "management", "160": "devops_sre", "124": "qa",
    "165": "data_science", "156": "analytics", "164": "analytics", "148": "system_analysis",
    "150": "business_analysis", "113": "system_admin", "114": "system_admin", "112": "network",
    "116": "security", "121": "support", "126": "technical_writing", "36": "management",
    "125": "management", "157": "management",
}
SHARED_ROLE_IDS = {"10", "12", "25", "34", "73", "107", "155"}


def classify_direction(title, description, skills, role_ids, it_role_ids=None):
    allowed = IT_ROLE_IDS if it_role_ids is None else set(it_role_ids)
    roles = set(str(x) for x in role_ids)
    in_scope = bool(roles & allowed)

    def result(direction, source, confidence="high", review=False, reason="", included=None, candidates=None):
        return {"direction": direction, "direction_source": source,
                "direction_confidence": confidence, "direction_reason": reason,
                "direction_candidates": json.dumps(sorted(candidates or [direction]), ensure_ascii=False),
                "direction_override": False, "needs_direction_review": review,
                "it_included": in_scope if included is None else included}

    if HARDWARE_DESIGN.search(title) or NON_IT_TITLE.search(title):
        return result("out_of_scope", "title_exclusion", included=False,
                      reason="Название относится к аппаратному проектированию или другой профессии")
    if roles and not in_scope:
        return result("out_of_scope", "professional_role", included=False,
                      reason="Роль карточки не входит в IT-категорию hh.ru")
    hits = {name for name, pattern in DIRECTION_RULES.items() if re.search(pattern, title, re.I)}
    if ("devops_sre" in hits and "160" not in roles and DEVELOPER.search(title)
            and re.search(r"(?:в|для)\s+(?:команд|отдел)|\bteam\b|\bdepartment\b", title, re.I)):
        hits.discard("devops_sre")
    if "qa" in hits:
        hits = {"qa", "devops_sre"} if "devops_sre" in hits else {"qa"}
    if "mobile" in hits and re.search(r"react\s*native", title, re.I):
        hits.discard("frontend")
    if "backend" in hits and "mobile" in hits and not re.search(r"\bandroid\b|\bios\b|flutter|react\s*native", title, re.I):
        hits.discard("mobile")
    if "fullstack" in hits or {"backend", "frontend"} <= hits:
        hits -= {"backend", "frontend"}
        hits.add("fullstack")
    if len(hits) > 1:
        return result("mixed", "title", "low", True, "Несколько направлений в названии", candidates=hits)
    if hits:
        direction = next(iter(hits))
        if not in_scope:
            return result(direction, "title_without_role", "low", True,
                          "Нет подтверждения IT-роли в карточке", included=False)
        return result(direction, "title")
    stack = " ".join(skills)
    if (in_scope and re.search(r"platform\s*engineer|инженер.{0,12}платформ", title, re.I)
            and len(set(skills) & {"Kubernetes", "Terraform", "Ansible", "Docker", "CI/CD", "Jenkins"}) >= 2):
        return result("devops_sre", "platform_title_and_key_skills", "medium", True,
                      "Платформенная должность с инфраструктурным стеком; проверить обязанности")
    if "96" in roles and DEVELOPER.search(title) and SERVER_STACK.search(stack):
        if not re.search(r"\b(?:react|vue|angular|flutter|android|swift)\b", stack, re.I):
            return result("backend", "title_and_key_skills", "medium", True,
                          "Серверный стек без явного направления в названии")
    mapped = {ROLE_DIRECTIONS[r] for r in roles & allowed if r in ROLE_DIRECTIONS}
    # У руководителя разработки направление неизвестно, но IT-принадлежность известна.
    if len(mapped) == 1:
        direction = next(iter(mapped))
        review = direction in {"software_other", "system_admin"}
        return result(direction, "professional_role", "medium", review,
                      "Направление определено по IT-роли, а не по стеку")
    if len(mapped) > 1:
        return result("mixed", "professional_role", "low", True,
                      "Несколько IT-ролей разных направлений", candidates=mapped)
    if roles & SHARED_ROLE_IDS:
        return result("unknown", "shared_professional_role", "low", True,
                      "Общая роль используется и вне IT; нужна проверка описания", included=False)
    return result("it_other" if in_scope else "unknown", "professional_role", "low", True,
                  "Недостаточно данных для определения направления")


def read_it_role_ids(data_dir):
    path = data_dir / "professional_roles.json"
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        categories = [c for c in data.get("categories", [])
                      if c.get("name", "").casefold() == "информационные технологии"]
        if len(categories) == 1:
            roles = {str(r["id"]) for r in categories[0].get("roles", [])
                     if not r.get("search_deprecated", False)}
            if roles:
                return roles, "professional_roles.json"
    return IT_ROLE_IDS, "fallback_dictionary_2026_11_11"


def read_direction_overrides(data_dir):
    path = data_dir / "direction_overrides.csv"
    if not path.exists():
        write_csv(path, [], ["vacancy_id", "direction", "include_it", "comment"])
        return {}
    result = {}
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if not {"vacancy_id", "direction", "include_it"} <= set(reader.fieldnames or []):
            raise ValueError("В direction_overrides.csv нужны vacancy_id, direction, include_it")
        for row in reader:
            vacancy_id = row["vacancy_id"].strip()
            direction = row["direction"].strip()
            include = row["include_it"].strip()
            if not direction and not include:
                continue
            if not vacancy_id or (direction and direction not in DIRECTIONS) or include not in {"", "0", "1"}:
                raise ValueError(f"Некорректная правка направления для ID {vacancy_id!r}")
            if direction == "out_of_scope" and include == "1":
                raise ValueError("out_of_scope нельзя совмещать с include_it=1")
            value = (direction, include)
            if vacancy_id in result and result[vacancy_id] != value:
                raise ValueError(f"Противоречивые правки direction для ID {vacancy_id}")
            result[vacancy_id] = value
    return result


class TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)


def plain_text(value):
    parser = TextExtractor()
    parser.feed(value or "")
    return re.sub(r"\s+", " ", " ".join(parser.parts)).strip()


def canonical_skills(values):
    result = set()
    for item in values or []:
        name = re.sub(r"\s+", " ", str(item.get("name", ""))).strip()
        if name:
            result.add(ALIASES.get(name.casefold(), name.casefold()))
    return sorted(result, key=str.casefold)


def grade_from_title(title):
    patterns = {
        "intern": r"\bintern\b|trainee|стаж[её]р",
        "junior": r"\bjunior\b|\bjr\b|джун|младш",
        "middle": r"\bmiddle\b|\bmid\b|мидл",
        "senior": r"\bsenior\b|\bsr\b|сеньор|синьор|старш",
        "lead": r"\blead\b|тимлид|техлид|ведущ|руководител",
    }
    grades = [name for name, pattern in patterns.items() if re.search(pattern, title, re.I)]
    return (grades[0] if len(grades) == 1 else "mixed" if grades else "unknown"), "|".join(grades)


def classify_backend(title, description, skills):
    if OTHER_ROLE.search(title):
        return "review_mixed" if BACKEND.search(title) else "other_role"
    if BACKEND.search(title):
        return "explicit_backend"
    if DEVELOPER.search(title) and LANGUAGE.search(title):
        if SERVER_STACK.search(description + " " + " ".join(skills)):
            return "likely_backend"
        return "review_language_role"
    return "review_other"


def salary_fields(vacancy):
    salary_range = vacancy.get("salary_range")
    if isinstance(salary_range, dict) and salary_range:
        salary = salary_range
        source = "salary_range"
        mode = (salary.get("mode") or {}).get("id") or "unknown"
    else:
        salary = vacancy.get("salary") or {}
        source = "salary" if salary else "missing"
        mode = "MONTH" if salary else "unknown"
    low, high = salary.get("from"), salary.get("to")
    number = lambda x: isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)
    if low is None and high is None:
        kind = "missing"
    elif any(x is not None and (not number(x) or x <= 0) for x in (low, high)):
        kind = "invalid"
    elif low is None:
        kind = "upper_only"
    elif high is None:
        kind = "lower_only"
    elif high < low:
        kind = "invalid"
    else:
        kind = "closed"
    mean = (low + high) / 2 if kind == "closed" else None
    currency = salary.get("currency")
    currency = "RUR" if currency == "RUB" else currency
    return {
        "salary_from": low, "salary_to": high, "salary_currency": currency,
        "salary_gross": salary.get("gross"), "salary_mode": mode,
        "salary_frequency": (salary.get("frequency") or {}).get("id"),
        "salary_source": source, "salary_kind": kind,
        "salary_midpoint_original": mean,
        "target_salary_rub_month": mean if currency == "RUR" and mode == "MONTH" else None,
    }


def json_list(values, key="id"):
    return json.dumps([x.get(key) for x in values or []], ensure_ascii=False)


def normalize_row(raw, record, it_role_ids=None):
    description = plain_text(raw.get("description"))
    skills = canonical_skills(raw.get("key_skills"))
    title = raw.get("name") or ""
    grade, grades = grade_from_title(title)
    employer = raw.get("employer") or {}
    area = raw.get("area") or {}
    experience = raw.get("experience") or {}
    schedule = raw.get("schedule") or {}
    formats = [x.get("id") for x in raw.get("work_format") or [] if x.get("id")]
    if not formats and schedule.get("id") == "remote":
        formats = ["REMOTE"]
    infra = sorted(set(skills) & INFRASTRUCTURE)
    backend_class = classify_backend(title, description, skills)
    group_base = [str(employer.get("id") or employer.get("name") or record["id"]),
                  title.casefold().strip(), description.casefold().strip()]
    if not description:
        group_base.append(record["id"])
    group_id = hashlib.sha256(json.dumps(group_base, ensure_ascii=False).encode()).hexdigest()[:20]
    row = {
        "vacancy_id": record["id"], "title": title, "url": raw.get("alternate_url"),
        "employer_id": employer.get("id"), "employer_name": employer.get("name"),
        "area_id": area.get("id"), "city": area.get("name"),
        "experience_id": experience.get("id"), "experience_name": experience.get("name"),
        "grade": grade, "grade_mentions": grades, "grade_source": "title_regex_v1",
        "schedule_id": schedule.get("id"),
        "employment_id": (raw.get("employment") or {}).get("id"),
        "employment_form_id": (raw.get("employment_form") or {}).get("id"),
        "work_format_ids": json.dumps(formats, ensure_ascii=False),
        "is_remote": ("REMOTE" in formats) if formats else None,
        "key_skills_raw": json_list(raw.get("key_skills"), "name"),
        "key_skills_normalized": json.dumps(skills, ensure_ascii=False),
        "skills_count": len(skills), "has_skills": bool(skills),
        "infrastructure_skills": json.dumps(infra, ensure_ascii=False),
        "has_infrastructure_skill": bool(infra) if skills else None,
        "description_text": description, "backend_class": backend_class,
        "backend_override": "", "backend_included": backend_class == "explicit_backend",
        "duplicate_group": group_id, "duplicate_group_size": 1,
        "professional_role_ids": json_list(raw.get("professional_roles")),
        "published_at": raw.get("published_at"), "initial_created_at": raw.get("initial_created_at"),
        "first_seen_at": record["first_seen_at"], "fetched_at": record["fetched_at"],
        "archived": raw.get("archived"),
    }
    row.update(salary_fields(raw))
    direction = classify_direction(title, description, skills,
                                   [r.get("id") for r in raw.get("professional_roles") or []], it_role_ids)
    row.update(direction)
    if direction["direction"] == "out_of_scope":
        row["backend_class"] = "other_role"
        row["backend_included"] = False
    return row


def write_csv(path, rows, fields):
    temporary = path.with_suffix(path.suffix + ".tmp")
    with temporary.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    temporary.replace(path)


def read_overrides(data_dir):
    path = data_dir / "backend_overrides.csv"
    if not path.exists():
        write_csv(path, [], ["vacancy_id", "include_backend", "comment"])
        return {}
    with path.open(encoding="utf-8-sig", newline="") as stream:
        result = {}
        for row in csv.DictReader(stream):
            value = row.get("include_backend", "").strip()
            if value not in ("", "0", "1"):
                raise ValueError("include_backend в backend_overrides.csv должен быть 0 или 1")
            if value:
                result[row["vacancy_id"].strip()] = value == "1"
        return result


def export_dataset(data_dir):
    data_dir = Path(data_dir)
    source = data_dir / "vacancies.sqlite"
    if not source.exists():
        raise FileNotFoundError("Сначала запустите collect_hh.py: база vacancies.sqlite ещё не создана")
    db = sqlite3.connect(source)
    db.row_factory = sqlite3.Row
    try:
        overrides = read_overrides(data_dir)
        direction_overrides = read_direction_overrides(data_dir)
        it_role_ids, role_dictionary_source = read_it_role_ids(data_dir)
        rows = []
        for record in db.execute("SELECT * FROM vacancies WHERE status='ok' ORDER BY id"):
            row = normalize_row(json.loads(record["raw_json"]), record, it_role_ids)
            if row["vacancy_id"] in overrides:
                row["backend_included"] = overrides[row["vacancy_id"]]
                row["backend_override"] = int(overrides[row["vacancy_id"]])
            if row["vacancy_id"] in direction_overrides:
                direction, include = direction_overrides[row["vacancy_id"]]
                if direction:
                    row["direction"] = direction
                    row["direction_candidates"] = json.dumps([direction])
                if include:
                    row["it_included"] = include == "1"
                elif direction == "out_of_scope":
                    row["it_included"] = False
                row.update(direction_source="manual", direction_confidence="manual",
                           direction_reason="Правка из direction_overrides.csv", direction_override=True,
                           needs_direction_review=row["direction"] in {"unknown", "mixed", "it_other"})
            rows.append(row)
        groups = Counter(row["duplicate_group"] for row in rows)
        for row in rows:
            row["duplicate_group_size"] = groups[row["duplicate_group"]]
        empty_record = {"id": "", "first_seen_at": "", "fetched_at": ""}
        fields = list(normalize_row({}, empty_record))
        backend = [r for r in rows if r["backend_included"]]
        closed = [r for r in backend if r["target_salary_rub_month"] is not None]
        gross = [r for r in closed if r["salary_gross"] is True]
        net = [r for r in closed if r["salary_gross"] is False]
        review = [r for r in rows if r["backend_class"] != "explicit_backend" and r["backend_override"] == ""]
        it = [r for r in rows if r["it_included"]]
        it_closed = [r for r in it if r["target_salary_rub_month"] is not None]
        it_gross = [r for r in it_closed if r["salary_gross"] is True]
        it_net = [r for r in it_closed if r["salary_gross"] is False]
        direction_review = [r for r in rows if r["needs_direction_review"]]
        for filename, subset in [
            ("vacancies_all.csv", rows), ("backend.csv", backend),
            ("review_candidates.csv", review), ("train_gross.csv", gross), ("train_net.csv", net),
            ("it.csv", it), ("train_it_gross.csv", it_gross), ("train_it_net.csv", it_net),
            ("devops_sre.csv", [r for r in it if r["direction"] == "devops_sre"]),
            ("direction_review.csv", direction_review),
        ]:
            write_csv(data_dir / filename, subset, fields)
        skill_counts = Counter()
        for row in backend:
            skill_counts.update(json.loads(row["key_skills_normalized"]))
        write_csv(data_dir / "skill_frequency.csv", [
            {"skill": skill, "vacancy_count": count}
            for skill, count in skill_counts.most_common()
        ], ["skill", "vacancy_count"])
        it_skill_counts = Counter()
        for row in it:
            it_skill_counts.update(json.loads(row["key_skills_normalized"]))
        write_csv(data_dir / "it_skill_frequency.csv", [
            {"skill": skill, "vacancy_count": count}
            for skill, count in it_skill_counts.most_common()
        ], ["skill", "vacancy_count"])
        coverage = [dict(x) for x in db.execute("SELECT * FROM coverage ORDER BY recorded_at")]
        write_csv(data_dir / "search_coverage.csv", coverage,
                  ["search_key", "params_json", "found", "truncated", "recorded_at"])
        report = {
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "unique_ids_found": db.execute("SELECT COUNT(*) FROM vacancies").fetchone()[0],
            "details_downloaded": len(rows),
            "pending_details": db.execute("SELECT COUNT(*) FROM vacancies WHERE status='pending'").fetchone()[0],
            "missing_details": db.execute("SELECT COUNT(*) FROM vacancies WHERE status='missing'").fetchone()[0],
            "backend_included": len(backend), "needs_backend_review": len(review),
            "backend_with_any_salary": sum(r["salary_kind"] != "missing" for r in backend),
            "backend_closed_rur_month": len(closed),
            "train_gross_rows": len(gross), "train_net_rows": len(net),
            "closed_rur_month_unknown_gross": len(closed) - len(gross) - len(net),
            "duplicate_groups_with_multiple_rows": sum(n > 1 for n in groups.values()),
            "potentially_truncated_slices": sum(r["truncated"] for r in coverage),
            "backend_by_city": dict(Counter(r["city"] for r in backend)),
            "backend_by_experience": dict(Counter(r["experience_id"] for r in backend)),
            "backend_by_grade": dict(Counter(r["grade"] for r in backend)),
            "backend_by_salary_kind": dict(Counter(r["salary_kind"] for r in backend)),
            "backend_by_currency": dict(Counter(str(r["salary_currency"]) for r in backend)),
            "backend_without_key_skills": sum(not r["has_skills"] for r in backend),
            "collection_scope": "all_it_v1", "direction_classifier_version": "rules_v1",
            "role_dictionary_source": role_dictionary_source,
            "it_included": len(it), "it_with_any_salary": sum(r["salary_kind"] not in {"missing", "invalid"} for r in it),
            "it_closed_rur_month": len(it_closed),
            "train_it_gross_rows": len(it_gross), "train_it_net_rows": len(it_net),
            "it_closed_rur_month_unknown_gross": len(it_closed) - len(it_gross) - len(it_net),
            "it_by_direction": dict(Counter(r["direction"] for r in it)),
            "it_by_city": dict(Counter(r["city"] for r in it)),
            "it_without_key_skills": sum(not r["has_skills"] for r in it),
            "needs_direction_review": len(direction_review),
            "not_included_in_it": len(rows) - len(it),
            "devops_sre_included": sum(r["direction"] == "devops_sre" for r in it),
        }
        (data_dir / "quality_report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"CSV сохранены в {data_dir}. Карточек: {len(rows)}; IT: {len(it)}; "
              f"DevOps/SRE: {report['devops_sre_included']}; "
              f"обучение IT gross/net: {len(it_gross)}/{len(it_net)}; "
              f"ожидают карточек: {report['pending_details']}")
        return report
    finally:
        db.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data")
    args = parser.parse_args()
    try:
        export_dataset(args.data_dir)
    except (OSError, ValueError, sqlite3.Error) as exc:
        parser.exit(1, f"Ошибка: {exc}\n")
