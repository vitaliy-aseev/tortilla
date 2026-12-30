package com.tortilla.app.torrent

/**
 * Подбор видео-файла после получения метаданных (этап 5).
 *
 * Работает с простым списком MediaFile, а не с libtorrent4j.FileInfo напрямую:
 * адаптация делается в TorrentSession — UI-слой не должен знать про swig-типы.
 */
data class MediaFile(val index: Int, val path: String, val sizeBytes: Long)

object FileSelector {

    private val VIDEO_EXT = setOf(
        "mp4", "mkv", "avi", "m2ts", "ts", "mov", "webm", "flv",
        "wmv", "mpg", "mpeg", "m4v", "vob", "ogm", "3gp", "rmvb"
    )

    // Служебные части раздачи: "sample/xxx.mkv" — трейлер, не основной фильм
    private val SUSPECT_TOKENS = listOf("sample", "proof", "screens")

    fun candidates(files: List<MediaFile>): List<MediaFile> =
        files.filter { f ->
            val ext = f.path.substringAfterLast('.', "").lowercase()
            val dirPart = f.path.substringBeforeLast('/').lowercase()
            ext in VIDEO_EXT && SUSPECT_TOKENS.none { it in dirPart }
        }

    /** Автовыбор: самый крупный видео-кандидат. null — видео в раздаче нет. */
    fun bestVideo(files: List<MediaFile>): MediaFile? =
        candidates(files).maxByOrNull { it.sizeBytes }

    /**
     * Гарантированный выбор: если видео-кандидатов нет, берём самый большой
     * файл как есть — пусть плеер попытается, чем отдавать ошибку UI.
     */
    fun pickAuto(files: List<MediaFile>): MediaFile =
        bestVideo(files)
            ?: files.maxByOrNull { it.sizeBytes }
            ?: error("torrent has no files")
}