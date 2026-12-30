package com.tortilla.app.service

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import androidx.core.app.NotificationCompat
import com.tortilla.app.R
import com.tortilla.app.stream.Status

/**
 * Уведомление FGS с прогрессом загрузки (этап 5).
 *
 * Обновление — из StateFlow провайдера с троттлингом: не чаще раза в секунду,
 * чтобы NotificationManager на слабых боксах не стал самим собой плеером.
 */
class NotificationProgress(private val context: Context) {

    private val nm = context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
    private val builder: NotificationCompat.Builder

    init {
        nm.createNotificationChannel(
            NotificationChannel(CHANNEL_ID, "Загрузка", NotificationManager.IMPORTANCE_LOW).apply {
                setShowBadge(false)
            }
        )
        val openApp = PendingIntent.getActivity(
            context, 0,
            context.packageManager.getLaunchIntentForPackage(context.packageName),
            PendingIntent.FLAG_IMMUTABLE,
        )
        builder = NotificationCompat.Builder(context, CHANNEL_ID)
            .setSmallIcon(R.drawable.ic_notification)   // создать простой glyph в res/
            .setContentIntent(openApp)
            .setOngoing(true)
            .setOnlyAlertOnce(true)
            .setSilent(true)
    }

    fun build(status: Status, title: String?, progress: Int): Notification {
        val text = when (status) {
            Status.QUEUED -> "В очереди"
            Status.METADATA -> "Получаем метаданные…"
            Status.STREAMING -> "Стрим"
            Status.PAUSED -> "Пауза"
            Status.FAILED -> "Ошибка загрузки"
        }
        return builder
            .setContentTitle(title ?: "Tortilla")
            .setContentText(text)
            .setProgress(100, progress.coerceIn(0, 100), status == Status.METADATA)
            .build()
    }

    companion object {
        const val CHANNEL_ID = "torrent"
        const val NOTIF_ID = 42
    }
}