package com.tortilla.app.stream

import kotlinx.coroutines.flow.StateFlow

/** Статус активного стрима — то, что UI показывает на индикаторе буфера. */
enum class Status { QUEUED, METADATA, STREAMING, PAUSED, FAILED }

/** Дескриптор готового стрима: локальный URL уже ждёт плеер. */
data class StreamHandle(
    val id: String,           // infoHash — используется в URL: /stream/<id>/<fileIndex>
    val fileIndex: Int,
    val size: Long,
    val url: String,
)

/**
 * Единая точка входа UI в стриминг. UI не знает о libtorrent и NanoHTTPD —
 * только про магниты, статусы и локальные URL.
 *
 * Контракт упрощён до «одной активной загрузки»: движок держит одну сессию
 * и один активный торрент (инвариант из плана), поэтому все методы работают
 * с текущим стримом, а не с коллекцией хендлов.
 */
interface StreamProvider {

    /** Наблюдаемый статус для UI. */
    val status: StateFlow<Status>

    /**
     * Получить метаданные магнита, выбрать файл, запустить sequential-загрузку,
     * поднять планировщик и сервер. Приостанавливается, пока не готовы
     * первые килобайты выбранного файла — после возврата URL можно сразу
     * отдавать плееру.
     *
     * @throws StreamException если метаданные не пришли или движок отказал.
     */
    suspend fun openStream(magnet: String, fileIndex: Int): StreamHandle

    /** Тикер плеера (~500 мс): позиция playhead в байтах файла. */
    fun onPlayhead(fileByte: Long)

    /** Seek — форсирует пересчёт окна приоритетов с нового байта. */
    fun onSeek(fileByte: Long)

    /** Реальный битрейт от плеера (size/duration) — уточняет окно планировщика. */
    fun onBitrate(bytesPerSec: Long)

    /** Снимок буфера для BufferIndicator: playhead, готовые байты, размер файла. */
    fun bufferInfo(): BufferInfo?

    /** Пауза качалки (плеер свернули). */
    fun pause()

    /** Возобновление качалки. */
    fun resume()

    /** Остановить сервер и движок, вычистить состояние. */
    fun shutdown()
}

class StreamException(message: String, cause: Throwable? = null) : Exception(message, cause)

/** Снимок буфера: то, что BufferIndicator рисует как полоску. */
data class BufferInfo(val playheadByte: Long, val readyBytes: Long, val size: Long)