# tortilla

Свой генератор каталога раздач (замена `releases.yourok.ru`) — вне NumHome,
вне YouROK-инфраструктуры. Делает ровно то, что читает клиент: 4 фида
(`movies_id`, `tv_id`, `cartoons_id`, `cartoons_tv_id`) в формате **один-в-один**
с живым фидом. Никаких «dual-key» — второй набор полей (title/createTime/sid/pir/
trackerName/url/voices/seasons) это формат поиска torrs.ru, его ленты не читают.

## Что проверено, на чём построено

- Схема — из живого `movies_id.json` (скачан 29.12.2026): ключи item/torrent,
  типы (`id` — TMDB id, не rutor id; `upload`/`download` — строки; `release_date`
  — `dd.MM.yyyy`, не ISO; `countries` — список ISO из production_countries).
- Парсер листинга rutor — по реальному HTML снапшота wayback (24.12.2026):
  строка таблицы даёт дату, имя, размер, сиды/личи и magnet (`xt=urn:btih:`,
  `dn=rutor.info`, `tr=udp://opentor.net:6969` + `tr=http://retracker.local/announce`)
  **без** захода на `/torrent/<id>/<slug>`. Демо: `id=1120372`, btih извлечён,
  ключи сгенерированного item vs живого фида — DIFF пустой.
- `quality`/`voice` в живом фиде иногда отсутствуют → при отсутствии сегмента
  в имени ключ опускается (не дефолт 200/300).
- `countries` НЕ приходит из `search/multi` (проверено: там только `genre_ids`
  и `origin_country` у tv) → `/movie|tv/{id}` detail. Первый прогон ~×2 запросов
  (≈6000), 25–40 мин (оценка из ревью, не «13–20 минут»). Кэш по id, в историю
  не попадает (`actions/cache`, файл gitignored).
- rutor: `rutor.info → 193.46.255.29`, `rutor.org → 188.114.96.1`,
  `rutor.is → 193.46.255.26` (DNS на 8.8.8.8, 29.12). С нашей сети HTTPS
  таймаутится (сетевой блок, не смерть домена — NXDOMAIN-заявление снято).
  **Единственный непроверенный факт: видит ли раннер rutor. Это шаг 1 ниже.**

## Шаг 1 — сначала workflow, потом код

`.github/workflows/rutor-check.yml` (`workflow_dispatch` + schedule 07:45 UTC):
GET-проба с раннера по `rutor.info/.org/.is` (+ `rss.php?category` — реальный
путь генератора, не только TLS), `aniliberty.top` (витрина аниме, жива 200,
API-хост мёртв — секция опциональна) и `jac.red` (контроль «живого»: у приложения
200 без Referer, голому curl 403). Результат — артефакт `rutor-probe`, читать в
Actions. Один ручной прогон закрывает вопрос доступности rutor из GH-раннера.

## Сборка и запуск

```
pip install -r requirements.txt          # requests, beautifulsoup4
TMDB_KEY=... RUTOR_BASE=https://rutor.info python generator/run.py --dry-run
TMDB_KEY=... python generator/run.py                  # 4 фида -> out/*.json
TMDB_KEY=... python generator/run.py --feed optional  # 4k/anime/legends (клиент их не читает)
```

- `--dry-run`: парсинг без TMDB и без записи (`id=0`, `countries=[]`).
- `--limit N`: кап строк на фид (smoke-тест; 0 = все).
- Без `TMDB_KEY` фид валиден по форме, но `id=0` и `countries=[]` — фильтр
  «Новинки» (`countries:["RU"]`) не матчится. Ключ нужен для пользы, не для формы.
- `RUTOR_RSS` — переопределение RSS-URL (пока все 4 фида читают общий
  `/rss.php?category` — см. todo #1).

## Политика «не удалять прошлый JSON при сбое» (workflow-уровень, не скрипт)

run.py пишет в `out/` и возвращает 0 только если все 4 фида непустые. Workflow
генератора (будет добавлен после шага 1): `git checkout catalog && git push --force`
**только при exit 0 и непустых файлах**. Сбой → коммита нет, вчерашний каталог
на CF Pages жив. История `catalog` не растёт (force-push), `tmdb-cache` —
`actions/cache`, не коммит. Репозиторий не раздувается (лимит Pages ~1 ГБ не
трогаем: в истории только код, не JSON).

## Хостинг и деньги (0 ₽, по ревью)

- Код: приватный репозиторий tortilla (DMCA-поверхность: скрейпер не наружу).
- JSON: **Cloudflare Pages free** (приватный репо ок; GH Pages бесплатный только
  для публичного — оговорка из ревью принята; приватный Pages = платный план).
- Расписание: GH Actions schedule (дрейф 15–30 мин — не важно) + workflow_dispatch.
- TMDB: свой ключ (бесплатный, 40 req/10с; первый прогон 25–40 мин, инкремент —
  секунды-минуты; 1200 мин/мес из 2000 при 40-мин прогоне — влезает без запаса
  на ретраи первого дня).

## Независимость (точная формулировка ревью)

Маршрут снимает **YouROK** (releases.yourok.ru, torrs.ru, jac.red, imagetmdb.com,
чужой TMDB-ключ). Добавляет **GitHub + TMDB** (свои). **Rutor остаётся** —
источник фактов, убрать нельзя, не сменив источник данных; Jackett-свой
(индексер Rutor, docker, 0 ₽, Oracle Always Free при желании) — владелец слоя,
но данные те же зеркала. Публичные трекерные домены (rutracker/kinozal/nnmclub)
сегодня отсюда недоступны, живость не подтверждена — не «мертвы», не источник.

## Ограничения и todo

1. **Категории rutor не сверены.** Снапшот показал только общий `/rss.php?category`
   (без значения). Какой rss-путь/browse = movies/tv/cartoons/cartoons_tv —
   проверить по живому зеркалу после шага 1 (артефакт + один GET), поправить
   `RUTOR_RSS`/FEEDS. До сверки каждый фид читает общий RSS (аппроксимация).
2. **rutor с раннера не проверен** — это делает rutor-check.yml (отсюда нельзя:
   сетевой таймаут). Единственный непроверенный факт схемы.
3. anime API: `api.anilibria.top` NXDOMAIN, витрина `www.aniliberty.top` 200 —
   куда переехал API, не искал; секция опциональна, не блокирует.
4. `4k`/`legends` — не рубрики rutor (в меню: Главная/Топ/Категории/Всё/Поиск…):
   4K = фильтр по имени (uhd/2160p/4k, уже в `quality_of`), «Легенды» = кураторский
   список оператора — своего правила нет, держать за флагом.
5. gzip v2: сейчас plain JSON (ReleasesFeed умеет оба, проверяет gzip-сигнатуру);
   gzip добавить после проверки на ТВ (у оригинала 108КБ→45КБ).
6. `voice_of` карта намеренно минимальная (D→300, SUB→1): коды из иконок клиента
   `assets/ico/<code>.png`, расширить после сверки иконок, не по догадке.
7. Клиент: константа URL в `ReleasesFeed` зашита — после переезда поменять на
   CF Pages домен; кэш 24ч + conditional GET (Pages отдаёт ETag/Last-Modified),
   иначе reloadAll (старт/<60с) сам положит свой хост.
8. Строгий TMDB-матч включён (имя+год+original_title/original_name, иначе пропуск
   обогащения — чужой id отравляет vote/genre/countries). `origin_country` из
   search/multi — только хинт, не countries.