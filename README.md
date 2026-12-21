# Кластерный анализ агрегированных результатов голосования по УИК

**Автономная версия для Windows 11** · [Установка и проверка T34](docs/T34_WINDOWS.md) · [Состояние](PROJECT_STATE.md) · [Ширины бюллетеней](docs/BALLOT_WIDTHS.md) · [Методика](METHODOLOGY.md).

Для переданного комплекта после установки выполните `& .\.venv\Scripts\python.exe -m scripts.t32 serve` в PowerShell из каталога с install_t32.py. Откройте напечатанный локальный адрес. Данные автоматической проверки и ручного просмотра хранятся отдельно.

## Историческая версия 1.2.0

Далее приведены прежние инструкции для K-Means. Для приёмки текущего приложения используйте ссылку T34 выше.

Production-ready Django-приложение для воспроизводимого кластерного анализа. Интерфейс описывает только статистические профили участков и **не** делает утверждений о нарушениях или причинах.

Стек: Python 3.12, Django 5.2 LTS, PostgreSQL 16, Redis, Celery, pandas/numpy/scipy/scikit-learn/statsmodels, Plotly, Bootstrap 5, HTMX.

Bootstrap, HTMX и Plotly лежат в `static/vendor` и не загружаются из интернета. Для расчётов достаточно локально установленных библиотек Python.

Синтетический контрольный набор 2026 лежит в `data/synthetic`. Эталонные группы не загружаются как признаки. После создания пользователя-аналитика:

```powershell
python manage.py load_synthetic --username analyst
python manage.py load_synthetic --username analyst --analyze
```

`--analyze` повторяет поиск из паспорта эксперимента и может занять несколько минут.

Для пошагового локального запуска на Windows и Linux см. [LOCAL.md](LOCAL.md).

Версия продукта — в [CHANGELOG.md](CHANGELOG.md). План следующих выпусков — в [ROADMAP.md](ROADMAP.md).

## Быстрый старт (Windows)

```powershell
cd liahovich_2026
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements\dev.txt
copy .env.example .env
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

В другом окне (если не используете `CELERY_TASK_ALWAYS_EAGER=true`):

```powershell
.\.venv\Scripts\Activate.ps1
celery -A config.celery worker -l info
```

Для локального PostgreSQL/Redis укажите `DATABASE_URL` и `REDIS_URL` в `.env`. Для упрощённой разработки без Redis оставьте `config.settings.development` — кэш идёт в память; Celery eager включается переменной `CELERY_TASK_ALWAYS_EAGER=true`.

## Быстрый старт (Linux / macOS)

```bash
cd liahovich_2026
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements/dev.txt
cp .env.example .env
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

```bash
celery -A config.celery worker -l info
```

Первый суперпользователь получает системную роль администратора. Аналитика создавайте через «Пользователи» или `python manage.py shell`.

## Docker Compose

```bash
cp .env.example .env
# задайте DJANGO_SECRET_KEY и POSTGRES_PASSWORD
docker compose up --build
```

Сервисы: `web`, `worker`, `db`, `redis`. Контейнеры запускаются не от root.

```bash
docker compose exec web python manage.py migrate
docker compose exec web python manage.py createsuperuser
```

Локальный HTTP в Compose отключает SSL-redirect (см. `docker-compose.yml`). В настоящем production оставьте значения по умолчанию из `config.settings.production`.

## Тесты

Windows:

```powershell
pytest
pytest --cov=analytics_core --cov-fail-under=90
pytest --cov=apps --cov=analytics_core --cov-fail-under=80
ruff check .
python manage.py check --deploy --settings=config.settings.production
```

Linux:

```bash
pytest
pytest --cov=analytics_core --cov-fail-under=90
pytest --cov=apps --cov=analytics_core --cov-fail-under=80
ruff check .
DJANGO_SECRET_KEY=replace-with-long-random DJANGO_ALLOWED_HOSTS=example.test \
  python manage.py check --deploy --settings=config.settings.production
```

GitHub Actions (`.github/workflows/ci.yml`) на каждый push и pull request в `main` запускает ruff, pytest с порогами покрытия и `manage.py check --deploy`.

Фикстуры: `tests/fixtures/valid_cyrillic.csv`, `balance_error.csv`, `zero_denominators.csv`, `duplicates.csv`. Корректный XLSX собирается в интеграционном тесте импорта.

## Резервное копирование и восстановление

```bash
export DATABASE_URL=postgres://user:pass@localhost:5432/liahovich
export MEDIA_ROOT=./media
export RETENTION_DAYS=14
./scripts/backup.sh
./scripts/restore.sh ./backups/db_YYYYMMDD_HHMMSS.dump ./backups/media_YYYYMMDD_HHMMSS.tar.gz
```

Windows (Git Bash или WSL) — те же команды. Политика хранения: дампы старше `RETENTION_DAYS` удаляются. Карантинные загрузки чистятся командой:

```bash
python manage.py purge_quarantine --days 14
```

## Роли

- **Администратор** — пользователи и системный аудит.
- **Аналитик** — проекты, версии данных, запуски, публикация отчётов.
- **Наблюдатель** — только опубликованные результаты проектов, куда его добавили.

Чужой объект скрывается ответом 404. Недостаток прав у члена проекта — 403.

## Сценарий аналитика

1. Создать проект и пригласить участников.
2. Загрузить CSV/XLSX (карантин → проверка типа/размера/имени).
3. Сопоставить колонки, при необходимости поправить кодировку и разделитель, увидеть 20 строк.
4. Просмотреть качество данных, скачать CSV ошибок, подтвердить предупреждения.
5. Задать параметры запуска (они попадают в паспорт).
6. Следить за прогрессом Celery-задачи.
7. Сравнить кандидатов, выбрать модель, открыть профили и таблицу УИК.
8. Скачать назначения (CSV/XLSX), JSON паспорта, HTML/PDF-отчёт.
9. Опубликовать результат для наблюдателей.

Повтор запуска с теми же данными, конфигурацией и seed воспроизводит результат. Зафиксированный набор данных не изменяется: исправление — новая версия.
