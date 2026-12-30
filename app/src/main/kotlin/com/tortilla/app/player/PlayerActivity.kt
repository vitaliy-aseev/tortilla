package com.tortilla.app.player

import android.content.Intent
import android.os.Bundle
import android.view.Surface
import android.view.SurfaceHolder
import android.view.SurfaceView
import android.widget.LinearLayout
import android.widget.Toast
import androidx.appcompat.app.AppCompatActivity
import com.tortilla.app.App
import com.tortilla.app.stream.StreamException
import com.tortilla.app.stream.StreamHandle
import com.tortilla.app.torrent.TorrentService
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlin.math.abs

/**
 * ЭТАП 3. Плеер поверх SurfaceView + libmpv.
 *
 * Поток данных:
 *   onCreate → provider.openStream(magnet, fileIndex) (suspend, до первых КБ)
 *   surfaceCreated → mpv.attachSurface + play(handle.url)
 *   тикер 500 мс → time-pos → байты → provider.onPlayhead / onSeek
 *                            → provider.bufferInfo() → BufferIndicator
 *
 * Seek-детект: скачок time-pos больше SEEK_JUMP_SEC между тиками — это seek.
 * Приоритет окна пересчитает и тикер, и сервер: оба идут через planner.requestFrom.
 */
class PlayerActivity : AppCompatActivity(), SurfaceHolder.Callback {

    companion object {
        const val EXTRA_MAGNET = "magnet"
        const val EXTRA_FILE_INDEX = "fileIndex"
        private const val SEEK_JUMP_SEC = 3.0
        private const val TICK_MS = 500L
    }

    private lateinit var surface: SurfaceView
    private lateinit var indicator: BufferIndicator

    private var mpv: MpvPlayer? = null
    private var handle: StreamHandle? = null
    private var magnet: String? = null
    private var fileIndex = 0

    /** Surface готов раньше, чем openStream вернулся → играем, когда оба. */
    private var surfaceReady = false

    private var lastPosSec = -1.0
    private var durationSec = -1.0
    private var tickerStarted = false

    private val activityScope = CoroutineScope(SupervisorJob() + Dispatchers.Default)

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        magnet = intent.getStringExtra(EXTRA_MAGNET)
        fileIndex = intent.getIntExtra(EXTRA_FILE_INDEX, 0)

        surface = SurfaceView(this)
        indicator = BufferIndicator(this).apply { layoutParams = LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, dp(4)) }
        surface.holder.addCallback(this)
        setContentView(LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            addView(surface, LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f))
            addView(indicator)
        })

        // targetSdk 34: FGS стартуем из активной активити ДО loadfile
        startForegroundService(Intent(this, TorrentService::class.java))

        activityScope.launch { resolve() }
    }

    private suspend fun resolve() {
        val m = magnet ?: return
        val graph = App.graph
        if (graph == null) { fail("нативные библиотеки не загрузились (этап 0)"); return }
        try {
            val h = graph.provider.openStream(m, fileIndex)
            handle = h
            if (surfaceReady) play(h)
        } catch (e: StreamException) {
            fail(e.message ?: "стрим не открылся")
        }
    }

    private fun play(h: StreamHandle) {
        val m = mpv ?: return
        m.setStreamDefaults()
        m.play(h.url)
        startTicker()
    }

    // ---------- SurfaceHolder.Callback ----------

    override fun surfaceCreated(holder: SurfaceHolder) {
        surfaceReady = true
        if (mpv == null) mpv = MpvPlayer(applicationContext)
        val h = handle ?: return
        mpv?.attachSurface(holder.surface)
        play(h)
    }

    override fun surfaceChanged(holder: SurfaceHolder, format: Int, w: Int, h: Int) = Unit

    override fun surfaceDestroyed(holder: SurfaceHolder) {
        surfaceReady = false
        mpv?.detachSurface()
    }

    // ---------- Тикер playhead ----------

    private fun startTicker() {
        if (tickerStarted) return
        tickerStarted = true
        activityScope.launch(Dispatchers.Default) {
            while (isActive) {
                delay(TICK_MS)
                val p = mpv?.takeIf { it.attachedAlive() } ?: continue

                if (durationSec < 0) {
                    val d = p.durationSec()
                    if (d > 0) {
                        durationSec = d
                        val size = handle?.size ?: 0L
                        if (size > 0) App.graph?.provider?.onBitrate((size / d).toLong())
                    }
                }

                val pos = p.timePosSec()
                if (pos > 0) {
                    val byte = byteOffsetOf(pos)
                    val isSeek = lastPosSec >= 0 && abs(pos - lastPosSec) > SEEK_JUMP_SEC
                    if (isSeek) App.graph?.provider?.onSeek(byte)
                    else App.graph?.provider?.onPlayhead(byte)
                    lastPosSec = pos
                }

                App.graph?.provider?.bufferInfo()?.let { indicator.update(it) }
            }
        }
    }

    private fun byteOffsetOf(sec: Double): Long {
        val d = durationSec
        val size = handle?.size ?: 0L
        if (d <= 0 || size <= 0) return 0L
        return (sec / d * size).toLong().coerceIn(0, size - 1)
    }

    // ---------- Lifecycle ----------

    override fun onPause() {
        super.onPause()
        // Свернули плеер: ставим на паузу и mpv, и качалку (ТЗ).
        mpv?.pause()
        App.graph?.provider?.pause()
    }

    override fun onResume() {
        super.onResume()
        mpv?.unpause()
        App.graph?.provider?.resume()
    }

    override fun onDestroy() {
        super.onDestroy()
        activityScope.cancel()
        mpv?.destroy()
        mpv = null
        stopService(Intent(this, TorrentService::class.java))
    }

    private fun fail(message: String) {
        runOnUiThread {
            Toast.makeText(this, message, Toast.LENGTH_LONG).show()
            finish()
        }
    }

    private fun dp(v: Int): Int = (v * resources.displayMetrics.density).toInt()
}