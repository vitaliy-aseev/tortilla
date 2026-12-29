# tortilla

Свой генератор каталога раздач (замена `releases.yourok.ru`) — вне NumHome,
вне YouROK-инфраструктуры. Формат фида **один-в-один** с живым
(`movies_id.json` / `tv_id` / `cartoons_id` / `cartoons_tv_id` — 4 фида, которые
читает клиент; `4k_id`/`anime_id`/`legends_id` клиент не читает, генерируются
как опциональные). Никаких «dual-key»: второй набор полей (title/createTime/
sid/pir/trackerName/url/voices/seasons) — это формат поиска torrs.ru, ленты его
не читают. `quality`/`voice` опускаются, когда в имени нет сегмента (как в
живом фиде). `countries` — из TMDB detail (не из search/multi — там их нет;
проверено), `id` = TMDB id, `release_date` = `dd.MM.yyyy` (не ISO), `upload`/
`download` — строки. Первый прогон TMDB ~6k запросов (search + detail для
production_countries), 25–40 мин (оценка из ревью); кэш по id в `actions/cache`,
не в истории.

## Источники (проверено с GH-раннера 29.12, probe1-4 — НЕ с этой RU-сети)

| Источник | Статус с раннера | Формат | Роль в run.py |
|---|---|---|---|
| rutor.info / rutor.is | **200** (0.3с), rss.php?category 200 rss+xml, /browse/<slug> 200 utf-8 | HTML-листинг (проверенный парсер, btih из строки) + RSS | **первичный, полные поля** (name/date/size/upload/download/magnet/link) |
| nnmclub.to | **200** (58мс), cp1251 phpBB; /forum/rssp.xml 200 cp1251 RSS (title+t=+pubDate); tracker.php 200; viewtopic 200 | RSS индекс + viewtopic (формат detail не снят) | v1: RSS-индекс (title/id/date), magnet/size/sid пусты до снятия формата viewtopic (NNMCLUB_DETAIL=1 пишет первый body в out/nnmclub-sample.html и берёт btih если найдётся) |
| aniliberty.top | vitrina 200, но Nuxt SPA-оболочка (списка в серверном HTML нет), /api /api/v2 /anime 404, api.anilibria.top NXDOMAIN, cdn 403 | API-хост неизвестен | **выключен по умолчанию** (ANILIBERTY_API env opt-in, форма старого API {items:[{names,torrents:[url]}]}); аниме-секцию клиент не читает — не блокер |
| rutracker.org | 301 + /forum/rss **403 «Just a moment»** (CF challenge) + логин | — | исключён (не жизнеспособен с раннера) |
| kinozal.tv | **000** (и NXDOMAIN отсюда) | — | мёртв, исключён |
| torlook.info | 000 | — | мёртв, исключён |

Секции rutor (все 200 с раннера): `films` (movies), `serials` (tv), `mult`
(cartoons), `cartoons` (cartoons_tv — какая из mult/cartoons = «Мультфильмы» vs
«Мультсериалы» НЕ сверено, обе отдают «Все раздачи»; сверка по содержимому на
первом прогоне), `anime`, `4k` (да, /browse/4k существует — 4K не только
фильтр по имени). Переопределение: `RUTOR_SLUG_<FEED>`. `legends` — не рубрика
rutor (кураторский список оператора) — собственного правила нет, опциональный
пустой фид.

## Сборка и запуск

```
pip install -r requirements.txt          # requests
RUTOR_BASE=https://rutor.info TMDB_KEY=... python generator/run.py --dry-run
TMDB_KEY=... (или TMDB — код читает оба имени) python generator/run.py   # 4 фида (+3 опц.) -> out/
SOURCE_RUTOR=1 SOURCE_NNMCLUB=1 SOURCE_ANILIBERTY=0 python generator/run.py --feed optional
```

- `--dry-run`: без TMDB/записи (`id=0`, `countries=[]`).
- `--limit N`: кап строк на фид (smoke).
- Без `TMDB_KEY` форма валидна, но `id=0` и `countries=[]` — фильтр «Новинки»
  (`countries:["RU"]`) не матчится. Ключ нужен для пользы, не для формы.
- Фолбэк «не удалять прошлый JSON»: exit 0 только если 4 обязательных фида
  непустые (любой источник); workflow пушит `catalog` force-push только при
  exit 0 и непустых файлах. Сбой → коммита нет, вчерашний каталог жив.
- RSS nnmclub: сначала `/forum/rssd.xml` («NNM-Club torrents» из head
  tracker.php — 200 НЕ проверено, проверялось rssp.xml), фолбэк rssp.xml
  (портал: новости+топики; в выдаче есть новости, не только раздачи —
  шум, отфильтровать после снятия формата). `NNMCLUB_BASE` env.
- Dead-список захардкожен в коде/README, не опрашивается.

## Хостинг и деньги (0 ₽, по ревью)

- Код: приватный репо tortilla (DMCA-поверхность: скрейпер не наружу).
- JSON: **Cloudflare Pages free** (приватный репо ок; GH Pages бесплатный
  только для публичного — оговорка из ревью принята; приватный Pages = платный
  план). Catalog force-push в ветку `catalog` (история не растёт), `tmdb-cache`
  — `actions/cache`, не коммит.
- Расписание: GH Actions schedule (дрейф 15–30 мин — не важно) + dispatch.
- TMDB: свой ключ, 40 req/10с. Секрет Actions называется **TMDB** (код принимает и
  TMDB_KEY, и TMDB — fallback). Строка v3 (32 hex), не v4-JWT — в `?api_key=` на
  /3/* (search/multi + movie|tv detail для countries); v4-токен на /3/* даёт 401.
  Значение в Actions Secrets (не в коде/коммитах; PAT без Secrets-пермишена не
  видит — 403 — это нормально). Дым-проверка ключа: первый прогон на раннере —
  в логе `tmdb_match` id>0 и countries непустые (RU-фильтр работает), при v4-JWT
  или обёртке — `detail tmdb failed: 401` (перегенерить v3 на странице API).
- NumHome URL-константа `ReleasesFeed` зашита в клиенте — после переезда
  поменять на CF Pages домен (правка num-launcher, не tortilla). Клиент сейчас
  запрашивает фиды на каждый reloadAll (старт/<60с) — нужен кэш 24ч +
  conditional GET (Pages отдаёт ETag/Last-Modified), иначе свой хост положишь
  стартами.

## Независимость (точная формулировка ревью)

Снимает YouROK (releases.yourok.ru, torrs.ru, jac.red, imagetmdb.com, чужой
TMDB-ключ). Добавляет GitHub + TMDB (свои). Rutor остаётся источником фактов —
убрать нельзя, не сменив источник данных (rutracker/kinozal мертвы с раннера,
torlook мёртв; Jackett-свой — владелец слоя, но данные те же зеркала). Публичные
трекерные домены сегодня недостижимы отсюда (NXDOMAIN отсюда — не показатель;
с раннера: rutracker 403 CF, kinozal 000) — единственный живой публичный вход
для каталога = rutor.info/.is (проверено 200 с раннера).

## Ограничения и todo

1. **Сверка секций rutor**: mult vs cartoons (обе «Все раздачи» — содержимое
   какой = Мультфильмы/Мультсериалы; по counts на первом прогоне). Остальное
   (films/serials/anime/4k) подтверждено 200.
2. **nnmclub**: /forum/rssd.xml (torrents RSS) 200 не проверено (проверено
   rssp.xml); формат viewtopic (magnet/size/sid) не снят → magnet пуст в v1;
   снять: NNMCLUB_DETAIL=1 на первом прогоне (out/nnmclub-sample.html) или
   probe5. Формат: cp1251→utf-8 (декод в fetch_text стоит).
3. **anime**: API-хост aniliberty неизвестен (SPA, 404 на /api*, NXDOMAIN на
   api.anilibria.top). Опционально; клиент не читает anime_id. Решения: снять
   bundle-ссылку из SPA (root 64KB вместо 16KB — скрипт-src после @layer CSS),
   Jackett-индексер anilibria, или операторский anime_id.json как фолбэк
   (зависимость — против цели, только осознанно).
4. rutor rss.php?category = все категории вперемешку (не секции) + title чистый
   (без префикса категории — в отличие от nnmclub rssp). Парсер остаётся на
   HTML /browse/<slug>; RSS — только дешёвый источник id/изменений.
5. Генератор-workflow (daily → out/ → force-push catalog при exit 0) — не
   добавлен; после ответа rutor-check (закрыт: раннер видит rutor — probe1-4).
   TMDB_KEY — repo Settings → Secrets → Actions (не мне). CF Pages — твой CF.
6. gzip v2: сейчас plain JSON (ReleasesFeed умеет оба, проверяет сигнатуру);
   gzip после проверки на ТВ.
7. voice_of карта намеренно минимальная (D→300, SUB→1): коды из иконок
   клиента assets/ico/<code>.png, не по догадке.
8. TMDB strict-матч включён (имя+год+original_title/original_name, иначе пропуск
   обогащения — чужой id отравляет vote/genre/countries); `origin_country` —
   только хинт, не countries.