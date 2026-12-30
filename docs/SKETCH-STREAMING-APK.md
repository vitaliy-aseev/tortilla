# Tortilla — набросок каркаса: лаунчер + торрент-стриминг + плеер в одном APK

> Исправленная версия наброска от 31.12.2026. Правки 1–10 из ревью внесены,
> основные модули (gradle, NativeLoad, TorrentSession) вынесены в рабочие файлы
> рядом с этим документом. Проект — GPL-3.0-or-later (опенсорс), сборки mpv/FFmpeg — GPL.

## Что исправлено относительно первого наброска

| № | Было | Стало |
|---|------|-------|
| 1 | Голый `libtorrent4j` без нативных .so | `libtorrent4j` + `libtorrent4j-android-arm64` 2.1.0-39 (актуальная на Maven Central); лицензия MIT |
| 2 | Выдуманные координаты mpv-lib | `com.github.jmir1:aniyomi-mpv-lib` (JitPack), плюс обязательный `com.github.jmir1:ffmpeg-kit` — без него mpv-lib не работает |
| 3 | Версии плагинов в app-модуле | Версии — в корневом build.gradle.kts (`apply false`), в модуле — без версий |
| 4 | `package=` в манифесте | Убрано (AGP 8.x), namespace только в gradle; добавлен `uses-feature leanback` |
| 5 | `System.loadLibrary("torrent")` и мифические `Loaded.ok` | Загрузка реальных `torrent4j` и `mpv` + дым-тест `LibTorrent.version()` |
| 6 | Свой `SessionManager` с выдуманным API | Обёртка `TorrentSession` над **штатным** `org.libtorrent4j.SessionManager` (fetchMagnet, download, AlertListener) |
| 7 | sequential как «настройка сессии» | Флаг `torrent_flags_sequential_download()` передаётся в `download(..., flags)` при добавлении |
| 8 | `PiecePlanner(0, 0)` в графе → деление на ноль | Планировщик создаётся после получения метаданных |
| 9 | Приоритеты кусков нигде не применялись | `TorrentSession.applyPieceWindow()` с реальным `prioritizePieces()`; окно задают и сервер (range), и seek — через один путь |
| 10 | `mpv.positionByte()` | Позиция берётся из `time-pos` × оценённый битрейт; битрейт уточняется после получения duration |

## Структура

```
tortilla/
├── settings.gradle.kts
├── build.gradle.kts
└── app/
    ├── build.gradle.kts
    └── src/main/
        ├── AndroidManifest.xml
        └── kotlin/com/tortilla/app/
            ├── TortillaApp.kt            # Application: DI-контейнер, порядок init
            ├── native/NativeLoad.kt      # ЭТАП 0: обе нативки в одном процессе (см. NativeLoad.kt)
            ├── di/AppGraph.kt            # руками, без Hilt
            ├── torrent/
            │   ├── TorrentSession.kt     # обёртка SessionManager (см. TorrentSession.kt)
            │   └── TorrentService.kt     # foreground service, этап 1
            ├── stream/
            │   ├── StreamProvider.kt     # интерфейс UI ↔ движок
            │   ├── StreamServer.kt       # NanoHTTPD 127.0.0.1, Range → 206
            │   └── PiecePlanner.kt       # окно приоритетов, создаётся после метаданных
            ├── player/
            │   ├── PlayerActivity.kt     # MPVView + SurfaceView, тикер 500 мс
            │   └── BufferIndicator.kt
            └── ui/
                ├── LauncherActivity.kt
                └── DownloadsUi.kt
```

## Gradle (рабочие файлы: settings.gradle.kts, build.gradle.kts, app/build.gradle.kts)

- `arm64-v8a` на старте; armv7 добавить на этапе 1, если целевые боксы этого требуют.
- Прокguard выключен; при включении добавить:
  `-keep class org.libtorrent4j.swig.libtorrent_jni {*;}` (требование README libtorrent4j).
- Версии `aniyomi-mpv-lib` и `ffmpeg-kit` сверять на jitpack.io — теги там живут
  недолго, координаты: `com.github.jmir1:aniyomi-mpv-lib:<tag>`,
  `com.github.jmir1:ffmpeg-kit:<tag>`.

## Манифест (исправлено: без package=, с leanback, сервис этапа 1)

```xml
<manifest xmlns:android="http://schemas.android.com/apk/res/android">
    <uses-permission android:name="android.permission.INTERNET" />
    <uses-permission android:name="android.permission.FOREGROUND_SERVICE" />
    <uses-permission android:name="android.permission.FOREGROUND_SERVICE_MEDIA_PLAYBACK" />
    <uses-permission android:name="android.permission.POST_NOTIFICATIONS" />

    <uses-feature android:name="android.software.leanback" android:required="false" />
    <uses-feature android:name="android.hardware.touchscreen" android:required="false" />

    <application android:name=".TortillaApp" android:label="Tortilla" android:theme="@style/Theme.AppCompat">
        <activity android:name=".ui.LauncherActivity"
            android:exported="true" android:launchMode="singleTask">
            <intent-filter>
                <action android:name="android.intent.action.MAIN" />
                <category android:name="android.intent.category.LAUNCHER" />
                <category android:name="android.intent.category.LEANBACK_LAUNCHER" />
            </intent-filter>
        </activity>
        <activity android:name=".player.PlayerActivity" android:launchMode="singleTop"
            android:configChanges="orientation|screenSize|keyboardHidden" />
        <!-- Этап 1: сервис стартует из PlayerActivity ПЕРЕД запуском воспроизведения,
             иначе на targetSdk 34 — ForegroundServiceDidNotStartInTimeException -->
        <service android:name=".torrent.TorrentService"
            android:foregroundServiceType="mediaPlayback" android:exported="false" />
    </application>
</manifest>
```

## TorrentSession (см. TorrentSession.kt)

Ключевые решения по реальному API libtorrent4j:

- **Метаданные без payload**: `sm.fetchMagnet(magnet, timeout, tempDir)` — синхронный
  вызов на Dispatchers.IO, встроенный таймаут, возвращает bencoded → `TorrentInfo.bdecode()`.
- **Загрузка выбранного файла**: `sm.download(ti, saveDir, resumeFile=null,
  priorities, peers=null, flags)` — все файлы в `Priority.IGNORE`, выбранный в
  `Priority.TOP_PRIORITY`, флаг `sequential_download` в параметре flags.
- **Один handle**: берётся из `AddTorrentAlert` в AlertListener (иначе нет прямого
  пути от magnet к handle до метаданных).
- **Битовая карта кусков**: заполняется алертами `PIECE_FINISHED` — надёжнее,
  чем по-кусковые запросы к статусу; используется сервером при отдаче range.
- **Прогресс**: поллинг `handle.status()` раз в 500 мс в StateFlow (totalDone,
  totalWanted, downloadPayloadRate) — не дёргает нативные вызовы из UI чаще, чем нужно.

## PiecePlanner (исправлено: создаётся после метаданных, один вход)

```kotlin
class PiecePlanner(
    private val session: TorrentSession,
    val pieceLength: Long,
    val totalBytes: Long,
) {
    var bytesPerSec: Long = (totalBytes / (2 * 60 * 60L)).coerceAtLeast(512 * 1024) // оценка до duration
    private var lastEdge = -1L

    /** ЕДИНСТВЕННЫЙ вход «докачай с байта N» — и range-запрос, и seek, и тикер плеера. */
    fun requestFrom(playheadByte: Long) {
        val off = playheadByte.coerceIn(0, totalBytes - 1)
        val fromPiece = (off / pieceLength).toInt()
        val toPiece = ((off + LOOKAHEAD_SEC * bytesPerSec) / pieceLength)
            .toInt().coerceAtMost(totalBytes / pieceLength - 1).coerceAtLeast(fromPiece)
        if (toPiece.toLong() <= lastEdge && fromPiece >= 0) return  // окно не сдвинулось
        lastEdge = toPiece.toLong()
        session.applyPieceWindow(fromPiece, toPiece)
    }

    fun updateBitrate(bps: Long) { bytesPerSec = bps.coerceAtLeast(128 * 1024); lastEdge = -1 }

    companion object { const val LOOKAHEAD_SEC = 150L }
}
```

## StreamServer (исправлено: addHeader, открытый диапазон)

```kotlin
class StreamServer(port: Int, private val provider: StreamProvider, private val planner: PiecePlanner) :
    NanoHTTPD(port) {
    override fun serve(session: IHTTPSession): Response {
        if (!session.uri.startsWith("/stream/")) return notFound()
        val handle = provider.lookup(session.uri) ?: return notFound()
        val (start, end) = parseRange(session.headers["range"] ?: "bytes=0-", handle.size)
        planner.requestFrom(start)                       // тот же путь, что seek
        val resp = newFixedLengthResponse(
            Response.Status.PARTIAL_CONTENT, "video/mp4",
            handle.openRangeStream(start, end), end - start + 1)
        resp.addHeader("Content-Range", "bytes $start-$end/${handle.size}")
        resp.addHeader("Accept-Ranges", "bytes")
        return resp
    }
    private fun parseRange(range: String?, size: Long): Pair<Long, Long> {
        val m = Regex("bytes=(\\d*)-(\\d*)").find(range ?: "") ?: return 0L to (size - 1)
        val start = m.groupValues[1].toLongOrNull() ?: 0L
        val end = (m.groupValues[2].toLongOrNull() ?: (size - 1)).coerceAtMost(size - 1)
        return start to end.coerceAtLeast(start)          // открытый диапазон bytes=N- → end = size-1
    }
}
```

## PlayerActivity (исправлено: UI ходит только через provider, позиция из time-pos)

```kotlin
class PlayerActivity : AppCompatActivity() {
    private lateinit var mpv: MPVView
    // тикер 500 мс:
    //   byte = (time-pos из getPropertyString) × planner.bytesPerSec
    //   provider.onPlayheadChanged(byte)  →  planner.requestFrom(byte)
    // MPVView создаётся → mpv.setPropertyString("hwdec", "mediacodec"),
    // "cache"="yes", "cache-secs"="15"; играть provider.url(handle)
    // onPause → provider.pause(handle); onResume → provider.resume(handle)
    // waitFirstKb: если кусков старта нет — экран «буферизуем…» и повтор с таймаутом 15 с,
    // а не тихий false. Декодер: hwdec → при недоступности mpv падает в софтдек сам.
}
```

## AppGraph (исправлено: planner после метаданных)

```kotlin
class AppGraph(cacheDir: File) {
    val session = TorrentSession(CoroutineScope(SupervisorJob() + Dispatchers.Default))
    val provider: StreamProvider = StreamProviderImpl(session)  // создаёт PiecePlanner при METADATA_READY
}
```

## Этап 0 — критерий готовности

`NativeLoad.init()` возвращает true на целевом боксе, процесс не падает по
UnsatisfiedLinkError. Пока false — этап 1 не начинается. Второй критерий этапа 0:
`fetchMetadata()` на публичном магните (Linux-дистрибутив с web-сидами) возвращает
TorrentInfo с корректным списком файлов.

## Открытые вопросы (зафиксировать до этапа 1)

- Точные теги `aniyomi-mpv-lib` и `ffmpeg-kit` на jitpack.io.
- Проверить `AlertType.PIECE_FINISHED` и `prioritizePieces/piecePriorities`
  в javadoc 2.1.0-39 (использованы по аналогии с filePriorities из демо GetMagnet4).
- Порт: конфигурируемый + проверка занятости при bind.
- 16 КБ страницы: для публикации в Play нужен форк libtorrent4j-16kb-android;
  для sideload-дистрибуции (F-Droid/4PDA/GitHub) не требуется.