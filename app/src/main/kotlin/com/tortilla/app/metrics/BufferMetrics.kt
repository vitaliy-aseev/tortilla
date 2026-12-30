package com.tortilla.app.metrics

import java.io.File
import org.json.JSONArray
import org.json.JSONObject

/**
 * Метрики буферизации (этап 5) — диагностика слабых боксов.
 *
 * Жизненный цикл на один стрим:
 *   onStreamOpened() → onFirstByte() → onPlaybackStarted() →
 *   [onRebufferStarted/onRebufferEnded]* → onSeek()* → onTick()*
 *
 * События пушат PlayerActivity (кадр, seek, ребуфер) и StreamProviderImpl
 * (тик с состоянием движка). Снимок выгружается в JSON в кеш приложения —
 * пользователь может прислать файл с баг-репортом, и вы увидите реальную
 * картину на его железе.
 */
class BufferMetrics(
    private val outDir: File?,
    private val clock: () -> Long = System::currentTimeMillis,
    private val monotonic: () -> Long = System::nanoTime,
) {

    data class Snapshot(
        val openToFirstByteMs: Long,   // от openStream до первого байта с диска
        val openToFirstFrameMs: Long,  // от openStream до первого кадра mpv
        val rebufferCount: Int,
        val totalRebufferMs: Long,
        val longestRebufferMs: Long,
        val minReadyAheadSec: Int,     // худшая точка: сколько секунд готово впереди
        val avgSpeedBps: Long,
        val seekCount: Int,
        val downloadsBackwardSec: Long,// сколько секунд playhead двигался назад (сигнал проблем seek)
    )

    private var tOpen = -1L
    private var tFirstByte = -1L
    private var tFirstFrame = -1L
    private var tRebufferStart = -1L
    private var rebufferCount = 0
    private var totalRebufferMs = 0L
    private var longestRebufferMs = 0L
    private var minReadyAheadSec = Int.MAX_VALUE
    private var speedSum = 0L
    private var speedSamples = 0L
    private var seekCount = 0
    private var lastPlayheadSec = -1.0
    private var backwardSec = 0L

    fun onStreamOpened() { tOpen = monotonic() }

    fun onFirstByte() { if (tFirstByte < 0) tFirstByte = monotonic() }

    fun onFirstFrame() { if (tFirstFrame < 0) tFirstFrame = monotonic() }

    fun onRebufferStarted() {
        if (tRebufferStart < 0) tRebufferStart = monotonic()
    }

    fun onRebufferEnded() {
        if (tRebufferStart >= 0) {
            val dur = (monotonic() - tRebufferStart) / 1_000_000
            totalRebufferMs += dur
            if (dur > longestRebufferMs) longestRebufferMs = dur
            rebufferCount++
            tRebufferStart = -1
        }
    }

    fun onSeek(toSec: Double) {
        seekCount++
        if (lastPlayheadSec >= 0 && toSec < lastPlayheadSec - 1.0) {
            backwardSec += (lastPlayheadSec - toSec).toLong()
        }
        lastPlayheadSec = toSec
    }

    /** Раз в секунду от провайдера. */
    fun onTick(readyAheadSec: Int, speedBps: Long) {
        if (readyAheadSec < minReadyAheadSec) minReadyAheadSec = readyAheadSec
        if (speedBps > 0) { speedSum += speedBps; speedSamples++ }
    }

    fun snapshot(): Snapshot {
        fun elapsed(from: Long, to: Long) =
            if (from >= 0 && to >= 0) (to - from) / 1_000_000 else -1L
        return Snapshot(
            openToFirstByteMs = elapsed(tOpen, tFirstByte),
            openToFirstFrameMs = elapsed(tOpen, tFirstFrame),
            rebufferCount = rebufferCount,
            totalRebufferMs = totalRebufferMs,
            longestRebufferMs = longestRebufferMs,
            minReadyAheadSec = if (minReadyAheadSec == Int.MAX_VALUE) -1 else minReadyAheadSec,
            avgSpeedBps = if (speedSamples > 0) speedSum / speedSamples else -1,
            seekCount = seekCount,
            downloadsBackwardSec = backwardSec,
        )
    }

    /** Дамп в кеш приложения; вернёт путь или null, если outDir не задан. */
    fun dump(): String? {
        val dir = outDir ?: return null
        val s = snapshot()
        val json = JSONObject().apply {
            put("open_to_first_byte_ms", s.openToFirstByteMs)
            put("open_to_first_frame_ms", s.openToFirstFrameMs)
            put("rebuffer_count", s.rebufferCount)
            put("total_rebuffer_ms", s.totalRebufferMs)
            put("longest_rebuffer_ms", s.longestRebufferMs)
            put("min_ready_ahead_sec", s.minReadyAheadSec)
            put("avg_speed_bps", s.avgSpeedBps)
            put("seek_count", s.seekCount)
            put("playhead_backward_sec", s.downloadsBackwardSec)
        }
        val file = File(dir, "buffer-metrics-${clock() / 1000}.json")
        file.writeText(json.toString(2))
        return file.absolutePath
    }
}