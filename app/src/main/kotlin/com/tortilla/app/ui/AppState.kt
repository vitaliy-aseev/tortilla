package com.tortilla.app.ui

import com.tortilla.app.stream.StreamHandle

/**
 * Прототипный мост состояния между экранами. Держит ссылку на последний
 * открытый стрим, чтобы DownloadsUi показывал его статус.
 * На этапе 5 переезжает в StateFlow внутри графа — с сохранением контракта.
 */
object AppState {
    var lastHandle: StreamHandle? = null
    var lastMagnet: String? = null
}