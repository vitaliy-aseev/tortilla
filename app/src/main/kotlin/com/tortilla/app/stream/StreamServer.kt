package com.tortilla.app.stream

import fi.iki.elonen.NanoHTTPD
import java.io.File
import java.io.IOException
import java.io.InputStream
import java.io.RandomAccessFile

/**
 * Медиа-файл внутри торрента, лежащий на диске под saveDir.
 * know-how здесь в том, что гейтинг доступности идёт ПО КУСКАМ торрента:
 * havePieces — битовая карта всей сессии, fileOffsetInTorrent маппит байты
 * файла на индексы кусков. Синхронизация — на самом BitSet (так же, как
 * TorrentSession: synchronized(havePieces)).
 */
class MediaSource(
    val file: File,
    val size: Long,
    val fileOffsetInTorrent: Long,
    val pieceLength: Long,
    val numPieces: Int,
    val havePieces: java.util.BitSet,
    val mime: String,
) {
    fun pieceIndexForFileByte(fileByte: Long): Int =
        ((fileOffsetInTorrent + fileByte) / pieceLength).toInt().coerceIn(0, numPieces - 1)

    /** Последний байт файла внутри куска [p] (в координатах файла), либо -1. */
    fun pieceEndInFile(p: Int): Long {
        val absEnd = (p + 1L) * pieceLength - 1          // последний байт куска в торренте
        val relEnd = absEnd - fileOffsetInTorrent        // в координатах файла
        return relEnd.coerceAtMost(size - 1)
    }
}

/**
 * Локальный HTTP-сервер над кешем движка: 127.0.0.1:PORT/stream/<id>/<fileIndex>.
 *
 * Контракт с плеером:
 *  - Range: bytes=N- / bytes=N-M / bytes=-M → 206 Partial Content;
 *  - без Range → 200 на весь файл (mpv так делает на первом запросе);
 *  - каждый запрос дёргает planner.requestFrom(start) — ЕДИНСТВЕННЫЙ вход
 *    в планировщик, поэтому seek и чтение не расходятся;
 *  - кусок, которого нет, гейтит чтение: поток ждёт до PIECE_TIMEOUT_MS,
 *    дальше IOException — плеер получит обрыв и переподключится сам.
 */
class StreamServer(port: Int = 18080) : NanoHTTPD("127.0.0.1", port) {

    companion object {
        /** Сколько ждать недостающий кусок перед обрывом, мс. */
        private const val PIECE_TIMEOUT_MS = 30_000L
        private val MIME = mapOf(
            "mkv" to "video/x-matroska",
            "mp4" to "video/mp4",
            "m4v" to "video/mp4",
            "avi" to "video/x-msvideo",
            "ts" to "video/mp2t",
            "mov" to "video/quicktime",
            "flv" to "video/x-flv",
            "webm" to "video/webm",
            "ogg" to "video/ogg",
        )
        fun mimeOf(fileName: String): String =
            MIME[fileName.substringAfterLast('.', "").lowercase()] ?: "application/octet-stream"
    }

    private var media: MediaSource? = null
    private var planner: PiecePlanner? = null

    private var started = false

    @Synchronized
    fun attach(media: MediaSource, planner: PiecePlanner) {
        this.media = media
        this.planner = planner
        if (!started) {
            start(NanoHTTPD.SOCKET_READ_TIMEOUT, false)
            started = true
        }
    }

    @Synchronized
    fun detach() {
        stop()
        this.media = null
        this.planner = null
    }

    override fun serve(session: IHTTPSession): Response {
        val m = media
        if (m == null || !session.uri.startsWith("/stream/")) return notFound()

        val (start, end) = parseRange(session.headers["range"], m.size)
        if (start >= m.size || start > end) {
            // 416: просили за пределами файла — отдаём актуальный размер
            val r = newFixedLengthResponse(Response.Status.RANGE_NOT_SATISFIABLE, "text/plain", "")
            r.addHeader("Content-Range", "bytes */${m.size}")
            return r
        }

        // ЕДИНСТВЕННАЯ точка входа в планировщик — тот же метод, что зовёт seek и тикер
        planner?.requestFrom(start)

        val length = end - start + 1
        val stream = GatedInputStream(m, start, end, PIECE_TIMEOUT_MS)
        val status = if (session.headers["range"] == null) Response.Status.OK else Response.Status.PARTIAL_CONTENT
        val r = newFixedLengthResponse(status, m.mime, stream, length)
        r.addHeader("Accept-Ranges", "bytes")
        if (status == Response.Status.PARTIAL_CONTENT) {
            r.addHeader("Content-Range", "bytes $start-$end/${m.size}")
        }
        return r
    }

    private fun notFound(): Response =
        newFixedLengthResponse(Response.Status.NOT_FOUND, "text/plain", "")

    /**
     * bytes=N-M | bytes=N- | bytes=-N | отсутствует.
     * Открытый верх — до конца файла (обязательное поведение: иначе mpv
     * зависает на больших файлах). Суффикс «-N» — последние N байт.
     */
    internal fun parseRange(header: String?, size: Long): Pair<Long, Long> {
        if (header == null) return 0L to (size - 1)
        val m = Regex("bytes=(\\d*)-(\\d*)").find(header.trim())
            ?: return 0L to (size - 1)
        val (a, b) = m.destructured
        return when {
            a.isEmpty() && b.isEmpty() -> 0L to (size - 1)                    // bytes=- : отдаём целиком
            a.isEmpty() -> (size - b.toLong()).coerceAtLeast(0) to (size - 1) // bytes=-N
            b.isEmpty() -> a.toLong().coerceAtMost(size - 1) to (size - 1)    // bytes=N-
            else -> {
                val s = a.toLong()
                val e = b.toLong().coerceAtMost(size - 1)
                if (s > e) 0L to (size - 1) else s to e                        // bytes=N-M
            }
        }
    }
}

/**
 * InputStream с гейтингом по кускам: читает из RandomAccessFile, но не
 * вылезает за пределы готовых кусков. Каждый вызов read ждёт кусок под
 * текущей позицией (poll 100 мс, таймаут [timeoutMs]) — так NanoHTTPD
 * стримит данные игроку ровно по мере прихода кусков.
 *
 * Хендл RandomAccessFile живёт со стримом и закрывается по close() —
 * NanoHTTPD закрывает InputStream после отдачи.
 */
class GatedInputStream(
    private val media: MediaSource,
    private val startByte: Long,
    private val endByte: Long,
    private val timeoutMs: Long,
) : InputStream() {

    private val raf = RandomAccessFile(media.file, "r")
    private var pos = startByte

    override fun read(): Int {
        if (pos > endByte) return -1
        waitForPiece(pos)
        raf.seek(pos)
        val v = raf.read()
        if (v >= 0) pos++
        return v
    }

    override fun read(b: ByteArray, off: Int, len: Int): Int {
        if (pos > endByte) return -1
        waitForPiece(pos)
        // НЕ вылезаем за границу текущего куска: следующие байты может
        // ещё не существовать на диске, читать туда нельзя.
        val pieceEnd = media.pieceEndInFile(media.pieceIndexForFileByte(pos))
        val n = minOf(len.toLong(), endByte - pos + 1, pieceEnd - pos + 1).toInt().coerceAtLeast(1)
        raf.seek(pos)
        val got = raf.read(b, off, n)
        if (got > 0) pos += got
        return got
    }

    override fun skip(n: Long): Long {
        val delta = n.coerceAtMost(endByte - pos + 1).coerceAtLeast(0)
        pos += delta
        return delta
    }

    override fun available(): Int = 0 // точного значения не знаем — гейтит сеть

    override fun close() = raf.close()

    private fun pieceAvailable(p: Int): Boolean =
        synchronized(media.havePieces) { media.havePieces.get(p) }

    private fun waitForPiece(fileByte: Long) {
        val piece = media.pieceIndexForFileByte(fileByte)
        if (pieceAvailable(piece)) return
        val deadline = System.currentTimeMillis() + timeoutMs
        while (!pieceAvailable(piece)) {
            if (System.currentTimeMillis() > deadline) {
                throw IOException("piece $piece not available in ${timeoutMs}ms")
            }
            try { Thread.sleep(100) } catch (ie: InterruptedException) {
                Thread.currentThread().interrupt()
                throw IOException("interrupted while waiting piece $piece", ie)
            }
        }
    }
}