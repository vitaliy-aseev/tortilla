# Этап 5: правки в существующие модули

Новые файлы этапа: `torrent/FileSelector.kt`, `stream/StateKeeper.kt`,
`metrics/BufferMetrics.kt`, `service/NotificationProgress.kt`,
`service/BatteryWhitelist.kt`. Ниже — точечные правки в написанное ранее.

## 1. stream/PiecePlanner.kt — приоритет позади окна

Убираем упрощение прототипа («позади окна тоже TOP»): в `applyPriorities`
диапазон позади playhead (до BEHIND_SEC) теперь `Priority.DEFAULT`,
глубже назад — `IGNORE`. Перемотка назад работает, лишний трафик — нет.

```kotlin
val target = when {
    i in from..toInclusive          -> Priority.TOP_PRIORITY
    i in behindRange                -> Priority.DEFAULT   // было TOP
    else                            -> Priority.IGNORE
}
```

## 2. stream/StreamProvider.kt — StateFlow + resumeAt

Контракт расширяется двумя пунктами:

```kotlin
// Живой статус для UI (DownloadsUi больше не поллит)
val state: StateFlow<StreamState?>

suspend fun openStream(magnet: String, fileIndex: Int, resumeAtSec: Double = 0.0): String
```

`resumeAtSec` прокидывается в PiecePlanner (`requestFrom(byte)` от позиции
старта, а не от нуля) и в mpv (`start` property при loadfile).

## 3. stream/StreamProviderImpl.kt — выбор файла и сохранение

- Вместо жёсткого `fileIndex` из UI: если UI передал `-1`, файл выбирает
  `FileSelector.bestVideo(files)`; UI-выбор из списка файлов — поверх.
- При успешном `openStream`: `stateKeeper.saveStream(SavedStream(...))`.
- Тикер 500 мс: раз в 20 тиков `stateKeeper.updatePosition(...)` +
  `metrics.onTick(readyAheadSec, speedBps)`.

## 4. player/PlayerActivity.kt — resume, метрики, уведомление

```kotlin
// onCreate: extras
val magnet = intent.getStringExtra(EXTRA_MAGNET) ?: stateKeeper.loadStream()?.magnet ?: return
val resumeAtSec = intent.getDoubleExtra(EXTRA_RESUME_AT_SEC, 0.0)
    .takeIf { it > 0 } ?: stateKeeper.loadStream()?.positionSec ?: 0.0

// первый кадр (mpv event idle-active → актив):
metrics.onFirstFrame()

// тикер 500 мс: детект ребуфера по playback-time, который перестал идти
if (mpv.timePos == lastPos && isPlaying) metrics.onRebufferStarted()
else if (lastPos != mpv.timePos) metrics.onRebufferEnded()

// onPause:
stateKeeper.updatePosition(mpv.timePos, byteFromTime(mpv.timePos))

// onTaskRemoved / «Стоп» в DownloadsUi: metrics.dump() → путь в тост, stateKeeper.clear()
```

## 5. ui/LauncherActivity.kt — карточка «Продолжить»

Первым тайлом сетки — `stateKeeper.loadStream()` (если не null):
постер/заглушка, заголовок, «с N мин» и интент в PlayerActivity с
`EXTRA_MAGNET + EXTRA_FILE_INDEX + EXTRA_RESUME_AT_SEC`. Пятнашка — обычный
тайл контента, D-pad ходит по нему как по остальным.

## 6. torrent/TorrentService.kt — START_STICKY + уведомление

```kotlin
override fun onStartCommand(...) = START_STICKY
startForeground(NOTIF_ID, notificationProgress.build(status, title, progress))
```
Подписка на `provider.state` → троттлинг 1 с → пересборка уведомления.
После смерти процесса система сама поднимет сервис, но стрим НЕ
восстанавливает — только ждёт явного «Продолжить» из UI.

## 7. app.build.gradle.kts — armv7

```kotlin
ndk { abiFilters += listOf("arm64-v8a", "armeabi-v7a") }
```
(в armv7 добавляем `libtorrent4j-android-armv7` из п. 1 наброска; APK
вырастет на ~5–7 МБ, это цена покрытия бюджетных боксов).

## 8. AndroidManifest.xml — батарейка

```xml
<uses-permission android:name="android.permission.REQUEST_IGNORE_BATTERY_OPTIMIZATIONS" />
```

## 9. ui/DownloadsUi.kt — StateFlow вместо поллинга

Поллинг раз в секунду заменяется на `collectAsStateWithLifecycle(provider.state)` —
сигнатура карточки статуса не меняется, уходит только LaunchedEffect-поллер.