package com.tortilla.app.stream

import com.tortilla.app.torrent.TorrentSession

/**
 * Планировщик приоритетов кусков для последовательного стриминга одного файла.
 *
 * Политика:
 *  - окно LOOKAHEAD_SEC вперёд от playhead — TOP_PRIORITY;
 *  - окно BEHIND_SEC назад — тоже в приоритете (перемотка назад);
 *  - всё дальше окна — IGNORE (не качаем впустую).
 *
 * Единственная точка входа — [requestFrom]: range-запрос сервера, seek
 * и тикер плеера идут через один метод, поэтому два источника «докачай
 * с байта N» не могут разойтись.
 *
 * Создаётся ТОЛЬКО после метаданных (pieceLength > 0) — так в графе DI
 * нет нулей, и деления на ноль не бывает по построению.
 */
class PiecePlanner(
    private val session: TorrentSession,
    pieceLength: Long,
    private val fileOffsetInTorrent: Long,
    val fileSize: Long,
    numPieces: Int,
    private val aheadSec: Long = 150L,
    private val behindSec: Long = 30L,
) {

    val pieceLength: Long = pieceLength
    private val numPieces: Int = numPieces

    /**
     * Оценка битрейта, байт/сек. Пока плеер не сообщил реальную длительность,
     * считаем по нижней границе: 0.75 ГБ на 2 часа. Уточняется через
     * [updateBitrate] по данным mpv (duration + file size).
     */
    private var bitrateBps: Long =
        maxOf(fileSize / (2 * 60 * 60), 512 * 1024)

    /** Последняя выставленная граница окна — чтобы не дёргать движок зря. */
    private var lastAppliedEnd: Int = -1

    data class Window(val fromByte: Long, val toByte: Long, val fromPiece: Int, val toPiece: Int)

    /** «Докачай с байта N» — и для Range-запроса, и для seek, и для тикера. */
    fun requestFrom(fileByte: Long): Window {
        val b = fileByte.coerceIn(0, fileSize - 1)
        val from = (b - behindSec * bitrateBps).coerceAtLeast(0)
        val to = (b + aheadSec * bitrateBps).coerceAtMost(fileSize - 1)
        val fromPiece = pieceAt(from)
        val toPiece = pieceAt(to)
        if (toPiece != lastAppliedEnd) {
            session.applyPieceWindow(fromPiece, toPiece)
            lastAppliedEnd = toPiece
        }
        return Window(from, to, fromPiece, toPiece)
    }

    /** Seek — тот же путь, что и Range-запрос, отдельной логики нет. */
    fun onSeek(fileByte: Long): Window = requestFrom(fileByte)

    /** Реальный битрейт от плеера (байт/сек) — окно пересчитываем принудительно. */
    fun updateBitrate(bytesPerSec: Long) {
        if (bytesPerSec > 0 && bytesPerSec != bitrateBps) {
            bitrateBps = bytesPerSec
            lastAppliedEnd = -1
        }
    }

    /** Кусок торрента, накрывающий байт [fileByte] файла. */
    fun pieceAt(fileByte: Long): Int =
        ((fileOffsetInTorrent + fileByte) / pieceLength).toInt().coerceIn(0, numPieces - 1)

    /** Готовы ли куски, накрывающие диапазон [fromByte, fromByte + length). */
    fun isReady(fromByte: Long, length: Long): Boolean {
        if (length <= 0) return true
        val p0 = pieceAt(fromByte)
        val p1 = pieceAt((fromByte + length - 1).coerceAtMost(fileSize - 1))
        val have = session.havePieces
        synchronized(have) {
            for (p in p0..p1) if (!have.get(p)) return false
        }
        return true
    }

    /** Сколько байт файла готовы прямо сейчас (для индикатора буфера). */
    fun readyBytes(playheadByte: Long): Long {
        val b = playheadByte.coerceIn(0, fileSize - 1)
        val have = session.havePieces
        synchronized(have) {
            var p = pieceAt(b)
            val endPiece = pieceAt(fileSize - 1)
            var count = 0L
            while (p <= endPiece && have.get(p)) {
                count += pieceLength
                p++
            }
            return count.coerceAtMost(fileSize - b)
        }
    }
}