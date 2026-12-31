# tortilla

Свой генератор каталога раздач (замена `releases.yourok.ru`) — вне NumHome/YouROK.
Формат фида **один-в-один** с живым (`movies_id.json`/`tv_id`/`cartoons_id`/
`cartoons_tv_id` — 4 фида, которые читает клиент; `4k_id`/`anime_id` опциональные (клиент не читает); `legends_id` убран 30.12 (`603a31b`) — был опциональным и не потреблялся (259 = yourok-курируемый сид 164 + rutor full-browse дамп без категории + nnmclub keyword-оверматч; 91 кросс-фид дубль yourok-двойной категоризации, детали в todo п.10). TV-клиент читает **только `tv_id.json`** (Num для TV ничего кроме него не выдаёт) — guard и публикация завязаны на tv_id; остальные фиды генерируются, но для TV не потребляются. Без «dual-key» (второй набор полей — формат поиска torrs.ru, ленты его не читают). `quality`/`voice` опускаются, когда в имени нет сегмента (как в живом фиде). `countries` — из TMDB detail (не из search/multi — там их нет; проверено), `id` = TMDB id, `release_date` = `dd.MM.yyyy`, `upload`/`download` — строки.

> **Актуально на 31.12.2026.** Верхние разделы README во многом — историческая хроника и могут противоречить коду; актуальные изменения после ревью — в последнем разделе «Исправления по ревью 31.12.2026».

Документация: [docs/TZ-STREAMING-APK.md](docs/TZ-STREAMING-APK.md) — ТЗ «лаунчер + торрент-стриминг + плеер в одном APK» (GPL-3.0-or-later; клиент-лаунчер над фидами tortilla, движок libtorrent4j, плеер libmpv/NanoHTTPD; зафиксирован 30.12, не реализация).

## Источники (проверено с GH-раннера 29.12, probe1-6, НЕ с этой RU-сети)

| Источник | Статус с раннера | Формат/роль в run.py v3 |
|---|---|---|
| rutor.info/.is | 200 (0.3с), rss.php?category 200 rss+xml; /browse/<slug> 200, но **один листинг для любого slug (секции НЕ сплитятся: 260/255/249 одинаковых строк во всех 6 фидах run1-8)** | **`rss.php?category=<id>` (1..7 — 7 разных 200 rss+xml с раннера, чистые title; 8/9/10 пустые) — НЕ для сплита, только name_rss/date_rss-обогащение; секции режет клиент по media_type/quality/voice** → полный `/browse`-листинг (рез по rss-категории убран); name_rss (чистый rss title из `rss.php?category`) для TMDB-матча (поднимает id>0), date_rss=pubDate; /categories (200) парсится раз/прогон для лога самопроверки «rutor categories: ...»; выбор rss для обогащения: env `RUTOR_CATEGORY_<FEED>` (дефолт {movies:1,tv:4,cartoons:5,cartoons_tv:6,anime:7,4k:нет→без rss,legends:нет→без rss}) |
| nnmclub.to | 200 (58мс) cp1251; **`/forum/rssd.xml` 200 text/xml cp1251 — торренты RSS** (чистые title + `[473KB]`, link `/forum/download.php?id=`, `t=` guid в теле); rssp.xml 200 (портал: новости+топики — шум, фолбэк); /rssd.xml 404, /rss.php 404; viewtopic 200 (8КБ сэмпл = head большого топика, magnet глубже — не нужен) | **v2: rssd primary + `.torrent` fetch `download.php?id=` → btih=sha1(bencode info)+size (минимальный bencode в run.py, без зависимостей, `NNMLUB_TORRENT=1`, ~0.05с/шт, кэш по id в процессе)**; фолбэк index-only (magnet "", link t=) при 403/bdecode/ошибке — guard не падает (строки остаются); rssp фолбэк; v1 остаётся при `NNMLUB_TORRENT=0` |
| aniliberty.top | vitrina 200, **32КБ SPA-оболочка: ни `<script src>`, ни api-строки в head (0.39с)**; /api /api/v2 /api/v2/anime /anime 404; api.anilibria.top NXDOMAIN с раннера; cdn 403 | **выключен — dead-end p6 финальный** (свой аниме-источник с раннера не снимается без JS-рендера или операторского anime_id.json — зависимость только осознанно; клиент anime_id не читает — не блокер) |
| rutracker.org | 301 root + `/forum/rss` **403 «Just a moment»** (CF challenge) + login | исключён (не жизнеспособен с раннера) |
| kinozal.tv / torlook | **000** (и NXDOMAIN отсюда) | мёртвы, исключены |

Мёртвые не опрашиваются (список в коде/README). Живые публичные трекерные источники = **rutor + nnmclub только** (доказано раннером, probe1-6).

## Сборка/запуск/флаги

```
pip install -r requirements.txt            # requests
RUTOR_BASE=https://rutor.info NNMCLUB_BASE=https://nnmclub.to TMDB_KEY=... python generator/run.py --dry-run
TMDB_KEY=... python generator/run.py                       # 4 фида (+2 опц.) -> out/
SOURCE_RUTOR=1 SOURCE_NNMCLUB=1 SOURCE_ANILIBERTY=0 python generator/run.py --feed optional
# env: RUTOR_CATEGORY_<FEED> (rss-категория для name_rss/date_rss-обогащения, НЕ фильтр — рез по категории убран; секции режет клиент; дефолт 1/4/5/6/7/none/none),
#      NNMLUB_TORRENT=1 (.torrent btih/size из download.php?id=; 0 = index-only),
#      TMDB_DEBUG=1 (trace кандидатов/accept в логе раннера), RUTOR_BASE/NNMCLUB_BASE/TMDB_KEY(TMDB fallback); counts-артефакт catalog-counts.txt (items/tmdb_gt0/countries/nnmclub_magnet/rutor_magnet по фидам, 14д); gzip v2: releases/*.json gzip-байтами (как оператор 108КБ→45КБ), out/*.json plain (guard/counts читают их); клиент ест оба (ReleasesFeed проверяет сигнатуру gzip).
- Run10 доказательство сплита: movies 172 / tv 155 / cartoons 158 / anime 153 (были 249×6 — один листинг); cartoons_tv 249 = пустой rss 6 (fallback; env RUTOR_CATEGORY_CARTOONS_TV после rss sample в логе run11), 4k = browse fallback (+имя-фильтр uhd/2160p/4k при пустом rss); nnmclub magnet 1054/1061 (.torrent fetch с раннера доказан); tmdb id>0=20, films первый id=858035 countries GB,US vote 6.4 — обогащение стреляет на реальных фильмах.
```

- `--dry-run`: без TMDB/записи (`id=0`, `countries=[]`). `--limit N`: кап строк/фид.
- Скорость прогона (fail-fast): `fetch_text` таймаут 30→8 с (блок rutor/nnmclub/yourok ~8с, не 30); rutor `/browse/<slug>` один slug (листинг одинаков для любого slug) cap 10 страниц (было 9 семейств ×40 incl. `/search`-батарея → 0 строк); nnmclub viewforum-цикл 26×6 удалён (nnmclub на раннере блокирован → 0 строк, чистый таймаут-cost; остались rssd/rssp один fetch с коротким таймаутом + роутинг по имени); TMDB: макс 2 кандидата, lang ru→en (без None), detail только на accept, 0.2с/вызов; yourok skip при не-200. Объём не пострадал (несёт YourokSource + rids-DB + rss-union + /browse cap).
- Объём: `/browse/<slug>` отдаёт ~250 строк/страницу (один листинг для любого slug) → `RutorSource.fetch` **пагинирует `/browse/<slug>/<page>` до пустой страницы с дедупом по rid** (полный листинг); плюс union rss-семейств `rss.php` (без cat / category=0/all/none / cat=0 / 1..7) для `name_rss`-обогащения и доп-rids. Секция фида = **собственный** `rss.php?category=<id>` id-сет (rutor-строки идут в свой фид: movies≈cat1, tv≈cat4, cartoons≈cat5, cartoons_tv≈cat6, anime≈cat7) — **секции восстановлены** (см. «мусор» ниже). 4k (нет rss-категории 8/9/10) — по `quality` 300/301/308. nnmclub (rssd = все секции) роутится **по имени** (`feed_for_row`: мульт→cartoons/cartoons_tv, аниме→anime, сериал→tv, uhd→4k, легенд→legends, иначе movies), а не льётся во все файлы. legends без категории — полный листинг-fallback (optional, клиент не читает). Резолв секций по именам `/categories` (Фильмы→movies …) в логе `rutor section map:`; `RUTOR_CATEGORY_<FEED>` оверрайдит id.
- **НЕ мусор (важно)**: не-4k фиды НЕ идентичны (были полный union во всех файлах → «cartoons 566>113 / legends 566>164» было ИНФЛЯЦИЕЙ: в cartoons-файле настоящих мультов было ~1 btih-совпадение с Num cartoons из 566, legends 0 — полный каталог слит во все файлы). Исправлено возвратом секций rutor + роутингом nnmclub. «Лучше Num» по cartoons/legends больше НЕ заявляется — там реальный объём секции (≈Num через yourok-source), не мусор.
- Источник объёма Num-паритета: **YourokSource** (Num live feed `releases.yourok.ru/<feed>_id.json`, gzip; схема уже идентична — merge чистый). Yourok-фиды пресекционированы (movies=924, tv=829, cartoons=113, 4k=970, anime=809, legends=164; id>0 ~100%, quality ~100%, voice ~74%, countries ~100%), так что tortilla = Num-объём ∪ tortilla-источники (rutor секции + nnmclub) + rid-накопление. gzip fetch (1f8b) включён. Envelope-поля yourok (`_id/_media_type/_countries/_genre_ids/_vote/_release_date`) переносятся в item (`build_item`), не перетираются слабым TMDB-матчером.
- Персистентный rid-DB (`rids.json` в репо, merge между прогонами, prefer-live поля): tortilla копит **свой** индекс run-over-run (как Num) — stateless force-push больше не теряет rids. Guard и публикация каталога завязаны на `tv_id.json` (TV читает только его; Num для TV ничего кроме `tv_id.json` не выдаёт), `rids.json` публикуется в catalog.
- `media_type` per-item: TMDB match приоритетно, иначе эвристика по имени (`S01`/`1x01`/`сезон`/`серия`/`эпизод`/`ep.N` → `tv`, иначе `movie`) — клиент досекает по `media_type`/`quality`/`voice`.
- Без `TMDB_KEY` форма валидна, но `id=0`/`countries=[]` (фильтр «Новинки» `["RU"]` не матчится).
- Фолбэк «не удалять прошлый JSON при сбое» — на уровне workflow: push `catalog` только при exit 0 и непустом **`tv_id.json`** (единственный фид, который TV-клиент читает; Num для TV ничего кроме `tv_id.json` не выдаёт). Остальные фиды (movies/cartoons/cartoons_tv/4k/anime) генерируются и gzip'ятся в `releases/`, но guard'ом не блокируют (не TV).
- `tmdb: matched N/M` + `tmdb: calls/accepted` + `rutor categories:` + `feed X: N raw rows (sources: ...)` — в логе раннера (Actions UI; artifact catalog-counts: items/tmdb_gt0/countries на фид, retention 14д).

## Хостинг и деньги (0 ₽, по ревью)

- Код: публичный репо tortilla (генератор; скрейпер выполняется только на GH runner — наружу не торчит). JSON: **GitHub Pages tortilla** — ветка `catalog`, корень `/`, `.nojekyll` (raw-serve gzip-`.json`); URL `https://vitaliy-aseev.github.io/tortilla/releases/<feed>_id.json`. Бесплатно (публичный репо), домен и CF-аккаунт не нужны; ежедневный force-push `catalog` (08:00 UTC + dispatch) сам триггерит redeploy Pages. Включение разовое: Settings → Pages → Source: branch `catalog`, folder `/ (root)` — PAT не имеет `pages:write`, поэтому один клик руками (API вернул 403).
- TMDB: свой ключ (бесплатный, 40 req/10с; **v3-строка в `?api_key=` — `TMDB_KEY` env fallback `TMDB`; v4-JWT на `/3/*` даёт 401, не нужен**; имя секрета Actions = `TMDB` — подтверждено: 14 id>0 в каталоге run7/8, `tmdb 401: key rejected` в логе отсутствует; 1% = потолок микса секций, не ключ/матчер).
- NumHome URL-константа `ReleasesFeed` зашита в клиенте — после переезда на GH Pages домен tortilla (путь `/releases/<feed>_id.json` совпадает — меняется только домен; `releases/` уже лежит на `catalog` и обновляется ежедневно 08:00 UTC + dispatch). Клиент дёргает фиды на reloadAll (старт/<60с) — нужен кэш 24ч + conditional GET (Pages отдаёт ETag/Last-Modified).

## Статус (29.12, проверено фактами, не ощущениями)

- Раннер обходит RU-блок: rutor/nnmclub 200 с раннера (отсюда 000/NXDOMAIN — сетевой блок, не смерть источника; probe1-6).
- Каталог live: `catalog/releases/` 7 файлов (~121КБ, 29.12 builds), catalog-build.yml (daily 08:00 UTC + dispatch, guard 4 фидов, allow-empty force-push, counts artifact), sources-check (07:45 UTC + dispatch). Run1-8 success; catalog head двигался f3bea98→28e71a6→24f0baf→7097a3e→24f0baf6 (run8).
- TMDB: работает (id>0=14/1644 run7/8, 401 нет; fix v2-кэша + clean-name кандидаты + year-prefer: run6+). 1% потолок = микс секций (rutor 24ч listing = шрифты/музыка/книги+фильмы, 6 фидов = одинаковые 252 строки) → **split (v3): секции через rss.php?category=<id>** (run9: films-only id>0 прыжок + nnmclub magnet>0 доказательство, в логе counts).
- Раздел /browse/<slug> не фильтрует (одинаковый листинг) — секции только через rss id-сеты.
- nnmclub v1 = index-only (magnet "") до включения/проверки .torrent fetch (run9 лог: `nnmclub torrent: id=... http=...`; `NNMLUB_TORRENT=1` включён — magnet>0 в counts artifact).

## Ограничения/todo (живой список) — состояние на 30.12 вечер (сверено с кодом generator/run.py, catalog-build.yml; каталог `44d6626`, ран 52791278887)

Сделано в коде (не «фичи», а закрытые пункты — README не был подчищен после коммитов):

1. **Секции — без серверного реза** — фид = полный `/browse`-листинг (одинаков для всех slug), секции режет клиент по `media_type`/`quality`/`voice`; `rss.php?category` оставлен только для `name_rss`/`date_rss` (чистый rss title поднимает TMDB id>0); `RUTOR_CATEGORY_<FEED>` выбирает rss обогащения, не фильтр. Правка: `RutorSource.fetch` без `rid in rss`-реза, 4k name-filter убран (run.py:fetch). Готово.
2. **nnmclub .torrent fetch** — `NnmclubSource.torrent_fetch` + `bdecode`/`torrent_btih_size`, `NNMLUB_TORRENT` дефолт `"1"` (включён даже без env в workflow). Доказательство с раннера: counts artifact `nnmclub_magnet>0` (run9). Осталось не код, а свежий лог-прогон. Готово в коде.
3. **anime dead-end** — закрыто не «выключением», а заменой: `SOURCES = [RutorSource(), NnmclubSource()]` (aniliberty удалён), anime-фид = rutor секция 7 (`RUTOR_CATEGORY_ANIME=7`). Коммиты `83fd3b1`, `5be02e8`. Готово.
4. **RU-фильтр «Новинки»** — `countries` из TMDB detail (`tmdb_get("/%s/%d")` → `production_countries`, run.py:255-260); оживает при id>0 — что уже так. Готово.
5. **gzip v2** — на уровне workflow: шаг «Guard + releases/ gzip copy» gzip'ит `out/*_id.json` → `releases/*.json.gz` (catalog-build.yml); клиент ест сигнатуру gzip. «Проверка на ТВ» = развёрнуто. Готово.
6. **quality/voice карта** — `quality_of` (bdremux→307/308, web-dl→200/300/301, bdrip→201/202), `voice_of` (D→300, sub→1), omit при None (run.py:60-82). Готово.
7. **TMDB strict-матч v3** — `candidates_from_name`, год убран из search-запроса, год-преференс на accept, v2-кэш по полному имени, 401-строка в логе (run.py:218-280). Готово.

9. **Объём ≥ Num — сид применяется, фикс `73ffc04` (ран 52786086151, каталог `da6122e`; проверено живым фидом 30.12 вечер)**. Корень НЕ в загрузке сида (лог рана `rid-db loaded: …/rids.json (feeds=7 rids=4534)` после мульти-пути `6f7cbae`) — рвалось на применении: `group_key` для строк без tmdb-матча ключился по `slugify(name)`, а slug вырезает `[^a-z0-9]+` → кириллические имена → пустой slug → 923 сид-ряда movies (разные btih) схлопывались в ~32 name-группы, внутри которых dedup оставлял их торрентами ОДНОГО item вместо отдельных items → live-only 212 (выживали только tmdb-matched + латиница). Фикс: группировка tmdb-id → `btih:<btih>` → `rid:<source>:<rid>` → `name|size` fallback (последний — только непустые); merge одинаковых релизов из разных источников по btih сохранён (seed_rid 920/923, 3 слились по btih). Плюс write-back `_id/_media_type/_countries` в rid-DB после tmdb-цикла — персист `d991776` реально доходит до `rids.json` (merge делал `dict(prev)`-копии, tmdb-цикл мутировал копии, `save_rid_db` писал старые dict'ы) → tmdb-skip по `_id` для будущих прогонов (в ране `tmdb: calls=365` при загруженных 4534 rids — скип не матчился; после фикса следующий прогон режет вызовы на yourok-рядах). Модель объёма: каталог = yourok-сид (объём Num; 90%+ каждого фида) ∪ живые rutor-секции (rss id-сеты, секции distinct — не мусор) ∪ nnmclub name-routed (rssd все секции, роутинг по имени) ∪ свежие yourok-ряды поверх снапшота (merge дописывает в `rids.json` → следующий прогон seed-covered + tmdb-skip; дрейф самозатягивается) ∪ rutor full-browse хвост для no-cat фидов (legends/4k; legends убран, 4k остался — uhd-качество, +20). Дедуп внутри фида по btih/rid работает; кросс-фидового дедупа нет (yourok отдаёт один rid в несколько категорий → ряд публикуется в каждом фиде; 91 дубль в legends) — опциональная чистка, не делается. Опубликовано 30.12 вечер: movies 1106≥923 (id>0 944), tv 854≥828, cartoons 135≥113, ctv 750≥726, 4k 990≥970, anime 837≥810; секции distinct, id>0 ≈ объём (yourok `_id` доходит до items через `build_item`). `quality`/`voice` в схеме per-torrent, не per-item — счётчик на уровне item всегда 0, это не дефект.
10. **Фид legends убран — `603a31b` (ран 52791278887, каталог `44d6626`, в `releases/` 6 фид-файлов, `legends_id.json` отсутствует)**. Опциональный фид, TV-клиент не читает (guard только про `tv_id`, push catalog не блокирует). 259 расклад: 164 yourok-курируемый сид `legends` («Легендарное» Num: Побег из Шоушенка, Крестный отец, Тёмный рыцарь, Интерстеллар, Паразиты…; 113 тайтлов уникальны по rid/btih среди фидов — реально «легенды», не дубли) + 95 live-хвост (у legends нет rutor-категории → `RutorSource.fetch` ветка `else: out = list(listing.values())` — полный `/browse`-дамп без фильтра имени + nnmclub keyword «легенд»-оверматч: КВН-финал, MP3-книги, сериалы «Возвращение легенды» — семантически не «легенды») + 91 кросс-фид дубль (yourok-двойная категоризация: один rid в legends+movies/4k/cartoons, публикуется в обоих; дедуп внутри фида работает, кросс-фидового нет). `rids.json['legends']` остаётся в файле (не итерируется, churn не нужен); `YourokSource._FEED_FILE['legends']` — мёртвый ключ (не трогал); вернуть фид = строка в `FEETS` + keyword-ветка в `feed_for_row`.

Открыто:

8. **Клиент: константа ReleasesFeed → GH Pages домен tortilla** — живёт в клиентском репозитории `num-launcher` (НЕ tortilla; в src mvp-worktree `ReleasesFeed`/`pages.dev`/`yourok` не найдены). URL: `https://vitaliy-aseev.github.io/tortilla/releases/<feed>_id.json` (ветка `catalog`, корень `/`, `.nojekyll`; gzip-байты под расширением `.json`, клиент проверяет сигнатуру gzip). Путь совпадает — меняется только домен. TMDB secret подтверждён — не трогать; включение Pages — Settings → Pages → branch `catalog` / (один раз, PAT не умеет `pages:write`).

## Исправления по ревью 31.12.2026

- `catalog-build.yml` до генератора берёт `rids.json` и `tmdb-cache-v2.json` из
  `origin/catalog`; `actions/cache` убран (постоянный ключ не обновлялся).
  Публикация идёт после чистого `git checkout -B catalog origin/catalog`
  и обычного `git push origin catalog` (без `--force`), поэтому накопленный
  `rids.json` не сбрасывается на main-версию.
- Guard проверяет все шесть генерируемых фидов: непустой `items`, отсутствие
  дублей `id > 0`, наличие хотя бы одной раздачи у каждого item и падение
  объёма (`items` или `id > 0`) более чем на 20% относительно предыдущего
  `catalog`.
- `group_key` использует сохранённый `_id`, когда TMDB-объект текущего запроса
  отсутствует → один TMDB id = один item (добавляет второй релиз в `torrent[]`,
  а не вторую карточку).
- `save_rid_db(db)` перенесён после TMDB-цикла; в строку сохраняются
  `_genre_ids/_vote_average/_vote_count/_release_date` (не только `_id`),
  а `merge_rid_rows` не теряет эти поля у новых строк.
- `year_from_name` возвращает полный год; перебираются до двух кандидатов имени;
  негативный TMDB-промах живёт 7 дней и не кэшируется при отсутствии ответа;
  старые `false` из v2-кэша считаются устаревшими и пробуются снова.
- `quality`/`voice` не пишутся в torrent, если не определены (как и обещано
  выше — без `null`).
