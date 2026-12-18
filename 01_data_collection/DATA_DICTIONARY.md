# Поля CSV

Общая схема у `vacancies_all.csv`, `backend.csv`, `review_candidates.csv`, `train_gross.csv` и `train_net.csv`. Пустая ячейка означает пропуск, а не ноль. Логические значения записываются как True/False; JSON-массивы — внутри одной CSV-ячейки.

| Поле | Смысл / источник |
|---|---|
| vacancy_id | Уникальный ID hh.ru, строковый идентификатор |
| title | Название вакансии |
| url | Ссылка на вакансию |
| employer_id | ID компании |
| employer_name | Название компании |
| area_id | Регион, указанный в карточке, а не регион поискового запроса |
| city | Название региона карточки; для выбранной географии обычно город |
| experience_id | noExperience, between1And3, between3And6, moreThan6 или пропуск |
| experience_name | Текстовая категория требуемого опыта из API |
| grade | intern, junior, middle, senior, lead, mixed, unknown |
| grade_mentions | Найденные грейды через символ `\|` |
| grade_source | Версия правила определения грейда: title_regex_v1 |
| schedule_id | Старое поле графика из API; remote при явной удалённой работе |
| employment_id | Старое поле типа занятости, если доступно |
| employment_form_id | Актуальное поле формы занятости, если доступно |
| work_format_ids | JSON-массив форматов: REMOTE, ON_SITE, HYBRID и др. |
| is_remote | Явно указан REMOTE; если форматы неизвестны — пропуск |
| key_skills_raw | JSON-массив всех ключевых навыков в исходном написании |
| key_skills_normalized | JSON-массив навыков после удаления дублей и объединения известных синонимов |
| skills_count | Количество уникальных нормализованных навыков |
| has_skills | Есть ли непустые ключевые навыки в карточке |
| infrastructure_skills | Явные инфраструктурные навыки из key_skills; список задаётся в prepare_dataset.py |
| has_infrastructure_skill | Есть хотя бы один навык из списка; пропуск при пустом key_skills |
| description_text | Описание без HTML-тегов, с объединёнными пробелами |
| backend_class | Результат эвристики области вакансии; см. README |
| backend_override | Ручное решение 0/1; пусто, если его нет |
| backend_included | Включена ли вакансия в backend.csv после применения ручного решения |
| duplicate_group | Хеш работодателя, названия и очищенного описания; исключены город и зарплата |
| duplicate_group_size | Число строк той же группы среди всех полученных карточек |
| professional_role_ids | JSON-массив ID профессиональных ролей API |
| published_at | Дата публикации из карточки |
| initial_created_at | Первоначальная дата создания, если возвращается API |
| first_seen_at | Когда скрипт впервые увидел ID, UTC |
| fetched_at | Когда скрипт получил полную карточку, UTC |
| archived | Была ли карточка архивной на момент её получения |
| salary_from | Исходная нижняя граница зарплаты |
| salary_to | Исходная верхняя граница зарплаты |
| salary_currency | Валюта; RUB приводится к RUR, суммы не пересчитываются |
| salary_gross | True — до налогов, False — на руки, пусто — неизвестно |
| salary_mode | MONTH / HOUR / SHIFT и др.; unknown при неизвестном периоде |
| salary_frequency | Частота выплат; не период, за который указана сумма |
| salary_source | salary_range, salary или missing |
| salary_kind | closed, lower_only, upper_only, missing, invalid |
| salary_midpoint_original | Среднее двух корректных границ в исходной валюте и периоде |
| target_salary_rub_month | Среднее двух границ только в рублях за месяц; налоговый режим указан отдельно |
