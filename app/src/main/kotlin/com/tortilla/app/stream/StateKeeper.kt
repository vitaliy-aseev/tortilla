package com.tortilla.app.stream

import android.content.SharedPreferences

/**
 * Персистентное состояние активного стрима (этап 5).
 *
 * Что пишем и когда:
 *  - магнит + fileIndex + title — в момент успешного openStream();
 *  - позиция — в onPause/onStop плеера и тикером раз в 10 сек
 *    (не чаще: SharedPreferences.commit на боксе не бесплатный);
 *  - clear() — когда пользователь явно остановил стрим или досмотрел до конца.
 *
 * Восстановление: LauncherActivity в onCreate вызывает loadStream() и, если
 * запись живая (не протухла по updatedAt), показывает карточку «Продолжить».
 * Движок сам ничего не рестартует после убийства процесса — это сознательное
 * решение: автозапуск качалки после смерти приложения на ТВ выглядит как
 * полтергейст, пользователь должен подтвердить возобновление.
 */
class StateKeeper(private val prefs: SharedPreferences) {

    data class SavedStream(
        val magnet: String,
        val fileIndex: Int,
        val title: String?,
        val positionSec: Double,
        val positionBytes: Long,
        val updatedAt: Long,
    )

    private val freshLimitMs = 12L * 60 * 60 * 1000 // 12 часов — дальше «забыли»

    fun saveStream(s: SavedStream) {
        prefs.edit()
            .putString(KEY_MAGNET, s.magnet)
            .putInt(KEY_FILE_INDEX, s.fileIndex)
            .putString(KEY_TITLE, s.title)
            .putFloat(KEY_POS_SEC, s.positionSec.toFloat())
            .putLong(KEY_POS_BYTES, s.positionBytes)
            .putLong(KEY_UPDATED_AT, s.updatedAt)
            .apply()
    }

    fun updatePosition(positionSec: Double, positionBytes: Long) {
        val magnet = prefs.getString(KEY_MAGNET, null) ?: return // стрима не было
        prefs.edit()
            .putFloat(KEY_POS_SEC, positionSec.toFloat())
            .putLong(KEY_POS_BYTES, positionBytes)
            .putLong(KEY_UPDATED_AT, System.currentTimeMillis())
            .apply()
    }

    fun loadStream(): SavedStream? {
        val magnet = prefs.getString(KEY_MAGNET, null) ?: return null
        val updated = prefs.getLong(KEY_UPDATED_AT, 0L)
        if (updated == 0L || System.currentTimeMillis() - updated > freshLimitMs) {
            clear(); return null
        }
        return SavedStream(
            magnet = magnet,
            fileIndex = prefs.getInt(KEY_FILE_INDEX, 0),
            title = prefs.getString(KEY_TITLE, null),
            positionSec = prefs.getFloat(KEY_POS_SEC, 0f).toDouble(),
            positionBytes = prefs.getLong(KEY_POS_BYTES, 0L),
            updatedAt = updated,
        )
    }

    fun clear() {
        prefs.edit()
            .remove(KEY_MAGNET).remove(KEY_FILE_INDEX).remove(KEY_TITLE)
            .remove(KEY_POS_SEC).remove(KEY_POS_BYTES).remove(KEY_UPDATED_AT)
            .apply()
    }

    private companion object {
        const val KEY_MAGNET = "sk_magnet"
        const val KEY_FILE_INDEX = "sk_file_index"
        const val KEY_TITLE = "sk_title"
        const val KEY_POS_SEC = "sk_pos_sec"
        const val KEY_POS_BYTES = "sk_pos_bytes"
        const val KEY_UPDATED_AT = "sk_updated_at"
    }
}