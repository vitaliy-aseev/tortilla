package com.tortilla.app.stream

import com.tortilla.app.torrent.FileEntry
import com.tortilla.app.torrent.TorrentSession
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.File

/**
 * Реализация StreamProvider: склейка TorrentSession + PiecePlanner + StreamServer.
 *
 * Жизненный цикл стрима (этапы из плана):
 *  1. METADATA — fetchMagnet с таймаутом (Dispatchers.IO, вызов блокирующий);
 *  2. выбор файла — fileIndex приходит от UI (список файлов он берёт из
 *     EngineState.MetadataReady);
 *  3. download с флагом sequential + все файлы кроме выбранного в IGNORE;
 *  4. PiecePlanner + MediaSource + attach к серверу;
 *  5. ожидание первых FIRST_BYTES байт — после этого URL отдаётся плееру.
 *
 * Здесь же тикер: раз в 500 мс дёргает requestFrom по последнему playhead —
 * если PlayerActivity не поспевает, окно всё равно двигается.
 */
class StreamProviderImpl(
    private val scope: CoroutineScope,
    private val session: TorrentSession,
    private val tempDir: File,   // для fetchMagnet (временные .torrent-файлы)
    private val saveDir: File,   // куда пишет движок (tmp-папка, чистится после закрытия)
    private val port: Int = 18080,
    private val aheadSec: Long = 150L,
) : StreamProvider, AutoCloseable {

    companion object {
        private const val METADATA_TIMEOUT_SEC = 30
        private const val FIRST_BYTES = 256L * 1024
        private const val PIECE_TIMEOUT_SEC = 30L
    }

    private val server = StreamServer(port)
    private var planner: PiecePlanner? = null
    private var media: MediaSource? = null
    private var lastPlayhead: Long = 0

    private val _status = MutableStateFlow(Status.QUEUED)
    override val status = _status.asStateFlow()

    init {
        // Страховочный тикер: окно двигается даже без сигналов от плеера
        scope.launch(Dispatchers.IO) {
            while (isActive) {
                delay(500)
                if (_status.value == Status.STREAMING) planner?.requestFrom(lastPlayhead)
            }
        }
    }

    override suspend fun openStream(magnet: String, fileIndex: Int): StreamHandle {
        _status.value = Status.METADATA

        val info = withContext(Dispatchers.IO) {
            session.fetchMetadata(magnet, METADATA_TIMEOUT_SEC, tempDir)
        } ?: throw StreamException("метаданные не получены за ${METADATA_TIMEOUT_SEC} с")

        if (fileIndex !in 0 until info.numFiles()) {
            throw StreamException("fileIndex $fileIndex вне диапазона (0..${info.numFiles() - 1})")
        }

        val fs = info.files()
        val size = fs.fileSize(fileIndex)
        val offset = fs.fileOffset(fileIndex)
        val pieceLength = info.pieceLength().toLong()

        session.download(info, saveDir, fileIndex)

        val diskFile = File(saveDir, fs.filePath(fileIndex))
        val newMedia = MediaSource(
            file = diskFile,
            size = size,
            fileOffsetInTorrent = offset,
            pieceLength = pieceLength,
            numPieces = info.numPieces(),
            havePieces = session.havePieces,
            mime = StreamServer.mimeOf(diskFile.name),
        )
        val newPlanner = PiecePlanner(session, pieceLength, offset, size, info.numPieces(), aheadSec)

        media = newMedia
        planner = newPlanner
        lastPlayhead = 0
        server.attach(newMedia, newPlanner)
        _status.value = Status.STREAMING

        waitFirstBytes(newPlanner)
        return StreamHandle(
            id = info.infoHash().hex(),
            fileIndex = fileIndex,
            size = size,
            url = "http://127.0.0.1:$port/stream/${info.infoHash().hex()}/$fileIndex",
        )
    }

    override fun onPlayhead(fileByte: Long) {
        lastPlayhead = fileByte
        planner?.requestFrom(fileByte)
    }

    override fun onSeek(fileByte: Long) {
        lastPlayhead = fileByte
        planner?.onSeek(fileByte)
    }

    override fun onBitrate(bytesPerSec: Long) {
        planner?.updateBitrate(bytesPerSec)
    }

    override fun bufferInfo(): BufferInfo? {
        val p = planner ?: return null
        return BufferInfo(playheadByte = lastPlayhead, readyBytes = p.readyBytes(lastPlayhead), size = p.fileSize)
    }

    override fun pause() {
        session.pause()
        if (_status.value == Status.STREAMING) _status.value = Status.PAUSED
    }

    override fun resume() {
        session.resume()
        if (_status.value == Status.PAUSED) _status.value = Status.STREAMING
    }

    override fun shutdown() {
        server.detach()
        session.shutdown()
        _status.value = Status.QUEUED
    }

    override fun close() = shutdown()

    /**
     * Дождаться первых килобайт выбранного файла. Если сидов нет — падаем
     * с StreamException: UI обязан показать «буферизуем/нет сидов», а не
     * молча висеть.
     */
    private suspend fun waitFirstBytes(p: PiecePlanner) {
        val deadline = System.currentTimeMillis() + PIECE_TIMEOUT_SEC * 1000
        withContext(Dispatchers.IO) {
            while (!p.isReady(0, minOf(FIRST_BYTES, p.fileSize))) {
                if (System.currentTimeMillis() > deadline) {
                    throw StreamException("первые $FIRST_BYTES байт не пришли за ${PIECE_TIMEOUT_SEC} с — проверьте сиды")
                }
                delay(100)
            }
        }
    }
}