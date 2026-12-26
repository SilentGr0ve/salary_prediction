# Поля CSV

Общая схема у `vacancies_all.csv`, `backend.csv`, `review_candidates.csv`, `train_gross.csv`, `train_net.csv`, `it.csv`, `train_it_gross.csv`, `train_it_net.csv`, `devops_sre.csv` и `direction_review.csv`. Пустая ячейка обозначает пропуск или отсутствие пояснения. Логические значения записываются как True/False. Каждый JSON-массив занимает одну CSV-ячейку.

| Поле | Смысл / источник |
|---|---|
| vacancy_id | Уникальный ID hh.ru, строковый идентификатор |
| title | Название вакансии |
| url | Ссылка на вакансию |
| employer_id | ID компании |
| employer_name | Название компании |
| area_id | Регион, указанный в карточке. Может отличаться от региона поискового запроса |
| city | Название региона карточки; для выбранной географии обычно город |
| experience_id | noExperience, between1And3, between3And6, moreThan6 или пропуск |
| experience_name | Текстовая категория требуемого опыта из API |
| grade | intern, junior, middle, senior, lead, mixed, unknown |
| grade_mentions | Распознанные грейды, разделённые вертикальной чертой |
| grade_source | Версия правила определения грейда: title_regex_v1 |
| schedule_id | Код графика из поля schedule в API, например remote |
| employment_id | Старое поле типа занятости, если доступно |
| employment_form_id | Актуальное поле формы занятости, если доступно |
| work_format_ids | JSON-массив форматов работы, например REMOTE, ON_SITE, HYBRID. Если список пуст и schedule_id равен remote, добавляется REMOTE |
| is_remote | Признак удалённой работы. Если список форматов пуст, а в schedule указан remote, скрипт восстанавливает REMOTE. При отсутствии обоих сигналов и пустом списке остаётся пропуск |
| key_skills_raw | JSON-массив всех ключевых навыков в исходном написании |
| key_skills_normalized | JSON-массив навыков после удаления дублей и объединения известных синонимов |
| skills_count | Количество уникальных нормализованных навыков |
| has_skills | Есть ли непустые ключевые навыки в карточке |
| infrastructure_skills | Явные инфраструктурные навыки из key_skills; список задаётся в prepare_dataset.py |
| has_infrastructure_skill | Есть хотя бы один навык из списка; пропуск при пустом key_skills |
| description_text | Описание без HTML-тегов, с объединёнными пробелами |
| backend_class | Класс вакансии по правилам `classify_backend()` в `prepare_dataset.py`. В `normalize_row()` для направления `out_of_scope` класс меняется на `other_role` |
| backend_override | Ручное решение 0/1; пусто, если его нет |
| backend_included | Включена ли вакансия в backend.csv после применения ручного решения |
| duplicate_group | Хеш по ID работодателя (при его отсутствии берётся название компании, затем ID вакансии), нормализованному названию и очищенному описанию. При пустом описании в ключ добавляется ID вакансии. Город и зарплата в ключ не входят |
| duplicate_group_size | Число строк той же группы среди всех полученных карточек |
| professional_role_ids | JSON-массив ID профессиональных ролей API |
| published_at | Дата публикации из карточки |
| initial_created_at | Первоначальная дата создания, если возвращается API |
| first_seen_at | Когда скрипт впервые увидел ID, UTC |
| fetched_at | Когда скрипт получил полную карточку, UTC |
| archived | Была ли карточка архивной на момент её получения |
| salary_from | Исходная нижняя граница зарплаты |
| salary_to | Исходная верхняя граница зарплаты |
| salary_currency | Код валюты. RUB приводится к RUR, суммы на этапе 1 не пересчитываются |
| salary_gross | True — до налогов, False — на руки, пусто — неизвестно |
| salary_mode | Период оплаты, например MONTH, HOUR или SHIFT. При заполненном salary_range без периода ставится unknown. Для старого поля salary скрипт принимает MONTH, при отсутствии зарплаты ставит unknown |
| salary_frequency | Частота выплат; не период, за который указана сумма |
| salary_source | salary_range, salary или missing |
| salary_kind | closed, lower_only, upper_only, missing, invalid |
| salary_midpoint_original | Среднее двух корректных границ в исходной валюте и периоде |
| target_salary_rub_month | Середина корректной закрытой рублёвой вилки за месяц при `salary_kind=closed`, `salary_currency=RUR` и `salary_mode=MONTH`. Налоговый режим хранится отдельно. Итоговый `target` с учётом односторонних вилок, валют и налога рассчитывается на этапе 2 |
| direction | Направление вакансии по правилам классификации с учётом ручной правки, если она была. Возможны служебные значения, например `mixed`, `unknown`, `it_other`, `out_of_scope`. |
| direction_source | Основание решения, например название, профессиональная роль, сочетание названия и навыков или ручная правка. |
| direction_confidence | Категория уверенности правила (`high`, `medium`, `low`) либо `manual` при ручном решении. Вероятность по этому полю не рассчитывается. |
| direction_reason | Текстовое пояснение решения. Может быть пустым. |
| direction_candidates | JSON-массив возможных направлений. При однозначном решении обычно содержит одно значение. |
| direction_override | Применялась ли ручная правка из `direction_overrides.csv`. |
| needs_direction_review | Требуется ли проверить направление вручную. На этапе 2 оставляем строки со значением `False`. |
| it_included | Входит ли карточка в предварительную IT-выборку после классификации и ручных правок. На этапе 2 направление проверяется дополнительно. |
