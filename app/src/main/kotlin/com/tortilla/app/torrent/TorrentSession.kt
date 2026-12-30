package com.tortilla.app.torrent

import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import org.libtorrent4j.AlertListener
import org.libtorrent4j.Priority
import org.libtorrent4j.SessionManager
import org.libtorrent4j.TorrentHandle
import org.libtorrent4j.TorrentInfo
import org.libtorrent4j.alerts.AddTorrentAlert
import org.libtorrent4j.alerts.Alert
import org.libtorrent4j.alerts.AlertType
import org.libtorrent4j.alerts.PieceFinishedAlert
import org.libtorrent4j.swig.libtorrent
import org.libtorrent4j.swig.torrent_flags_t
import java.io.File
import java.util.BitSet
import java.util.concurrent.atomic.AtomicReference

/** Описание файла внутри торрента — для выбора видео-трека в UI. */
data class FileEntry(val index: Int, val path: String, val size: Long)

/** Состояние движка для StreamProvider и UI. */
sealed interface EngineState {
    data object Idle : EngineState
    data class MetadataReady(val info: TorrentInfo, val files: List<FileEntry>) : EngineState
    data class Streaming(
        val totalBytes: Long,
        val downloadedBytes: Long,
        val speedBps: Long,
    ) : EngineState
    data object Paused : EngineState
    data class Failed(val message: String) : EngineState
}

/**
 * Обёртка над ШТАТНЫМ org.libtorrent4j.SessionManager (не путать: свой класс
 * с таким именем придумывать нельзя — штатный уже умеет download/fetchMagnet/alerts).
 *
 * Инварианты:
 *  - одна сессия на процесс;
 *  - одна активная загрузка (очередь вместо параллельности — на слабых боксах);
 *  - sequential download задаётся ФЛАГОМ при добавлении, не «настройкой сессии».
 */
class TorrentSession(
    private val scope: CoroutineScope,
) : AutoCloseable {

    private val sm = SessionManager()
    private val handle = AtomicReference<TorrentHandle?>(null)

    /** Куски, уже на диске; заполняется алертами PIECE_FINISHED. */
    val havePieces = BitSet()

    private val _state = MutableStateFlow<EngineState>(EngineState.Idle)
    val state = _state.asStateFlow()

    init {
        sm.addListener(alertListener)
        sm.start()
        // Поллинг прогресса раз в 500 мс — туда же, куда смотрит тикер плеера.
        scope.launch(Dispatchers.IO) {
            while (isActive) {
                publishProgress()
                delay(500)
            }
        }
    }

    /**
     * Метаданные магнита без скачивания payload. Блокирующий вызов
     * со встроенным таймаутом — дергать только с Dispatchers.IO.
     */
    fun fetchMetadata(magnet: String, timeoutSec: Int, tempDir: File): TorrentInfo? {
        val bytes = sm.fetchMagnet(magnet, timeoutSec, tempDir) ?: return null
        return TorrentInfo.bdecode(bytes)
    }

    /**
     * Старт загрузки выбранного файла: все файлы в IGNORE, выбранный в TOP_PRIORITY,
     * флаг sequential_download — в параметре flags (не «настройка сессии»).
     */
    fun download(info: TorrentInfo, saveDir: File, fileIndex: Int) {
        synchronized(havePieces) { havePieces.clear() }
        val priorities = Priority.array(Priority.IGNORE, info.numFiles())
        priorities[fileIndex] = Priority.TOP_PRIORITY
        sm.download(info, saveDir, null, priorities, null, sequentialFlags())
    }

    /** Окно приоритетов кусков [fromPiece..toPieceInclusive]. */
    fun applyPieceWindow(fromPiece: Int, toPieceInclusive: Int) {
        val h = handle.get() ?: return
        val info = h.torrentFile() ?: return
        val n = info.numPieces()
        val priorities = h.piecePriorities()
        for (i in 0 until n) {
            priorities[i] =
                if (i in fromPiece..toPieceInclusive) Priority.TOP_PRIORITY else Priority.IGNORE
        }
        h.prioritizePieces(priorities)
    }

    fun pause() = sm.pause()      // пауза качалки при сворачивании плеера
    fun resume() = sm.resume()

    fun shutdown() {
        sm.stop()
        handle.set(null)
        _state.value = EngineState.Idle
    }

    override fun close() = shutdown()

    private val alertListener = object : AlertListener() {
        override fun types(): IntArray? = null // слушаем всё
        override fun alert(alert: Alert<*>) {
            when (alert.type()) {
                AlertType.ADD_TORRENT ->
                    handle.set((alert as AddTorrentAlert).handle())
                AlertType.PIECE_FINISHED ->
                    synchronized(havePieces) {
                        havePieces.set((alert as PieceFinishedAlert).pieceIndex())
                    }
                AlertType.TORRENT_FINISHED -> Unit // выбранный файл готов целиком
                else -> Unit
            }
        }
    }

    private fun publishProgress() {
        if (_state.value !is EngineState.Streaming) return
        val h = handle.get() ?: return
        val st = h.status()
        _state.value = EngineState.Streaming(
            totalBytes = st.totalWanted(),
            downloadedBytes = st.totalDone(),
            speedBps = st.downloadPayloadRate().toLong(),
        )
    }

    private fun sequentialFlags(): torrent_flags_t =
        libtorrent.torrent_flags_sequential_download()
}