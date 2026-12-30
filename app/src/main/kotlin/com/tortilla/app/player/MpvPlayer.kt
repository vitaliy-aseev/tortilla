package com.tortilla.app.player

import android.content.Context
import android.view.Surface
import dev.jdtech.mpv.MPVLib

/**
 * Тонкая обёртка над MPVLib (aniyomi-mpv-lib, пакет dev.jdtech.mpv).
 * PlayerActivity не знает про mpv — только про этот класс.
 *
 * ПУБЛИЧНАЯ ПОВЕРХНОСТЬ MPVLib (сверить при первой сборке — между тегами
 * aniyomi-mpv-lib менялась): create(context), attachSurface(Surface),
 * detachSurface(), command(String[]), setPropertyString(), getPropertyDouble(),
 * destroy(). Вся опасная интеграция изолирована здесь.
 */
class MpvPlayer(private val appContext: Context) {

    private var created = false
    private var attached = false

    fun init() {
        if (created) return
        MPVLib.create(appContext)
        created = true
    }

    /**
     * Свойства стримингового профиля — до первого loadfile.
     *  - hwdec=mediacodec: аппаратный декодер бокса; нет декодера — mpv
     *    сам падает в софтдек (это и есть «все кодеки»);
     *  - cache/cache-secs: кольцевой буфер mpv поверх нашего кеша кусков;
     *  - demuxer-max-bytes: демуксер не должен тащить мегабайты заголовков
     *    на боксе с 1 ГБ ОЗУ.
     */
    fun setStreamDefaults() {
        MPVLib.setPropertyString("hwdec", "mediacodec")
        MPVLib.setPropertyString("cache", "yes")
        MPVLib.setPropertyString("cache-secs", "15")
        MPVLib.setPropertyString("demuxer-max-bytes", "33554432")
    }

    fun attachSurface(surface: Surface) {
        init()
        MPVLib.attachSurface(surface)
        attached = true
    }

    fun detachSurface() {
        if (!attached) return
        try { MPVLib.detachSurface() } catch (t: Throwable) { /* API проверим на сборке */ }
        attached = false
    }

    fun play(url: String) {
        check(attached) { "surface не приаттачен — loadfile рано" }
        MPVLib.command(arrayOf("loadfile", url, "replace"))
    }

    fun pause() = MPVLib.command(arrayOf("set", "pause", "yes"))

    fun unpause() = MPVLib.command(arrayOf("set", "pause", "no"))

    fun seekTo(sec: Double) = MPVLib.command(arrayOf("seek", sec.toString(), "absolute"))

    /** Текущая позиция, сек; -1 если mpv ещё не ответил. */
    fun timePosSec(): Double = safeDouble("time-pos")

    /** Длительность контейнера, сек; -1 пока не известна. */
    fun durationSec(): Double = safeDouble("duration")

    private fun safeDouble(name: String): Double =
        try { MPVLib.getPropertyDouble(name) ?: -1.0 } catch (t: Throwable) { -1.0 }

    fun destroy() {
        if (!created) return
        try { MPVLib.destroy() } catch (t: Throwable) { }
        created = false
        attached = false
    }
}