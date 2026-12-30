package com.tortilla.app.service

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.PowerManager
import android.provider.Settings

/**
 * Кнопка «не убивать качалку» (этап 5).
 *
 * Показываем экран системных настроек с ACTION_REQUEST_IGNORE_BATTERY_
 * OPTIMIZATIONS — системный диалог с явным согласием пользователя, Store
 * такое разрешает (Google ограничивает молчаливый запрос, не явный диалог).
 * В UI перед открытием — честный текст: «зачем это приложению, что будет,
 * если отказать» (стрим может прерваться на прошивках с агрессивным
 * doze-режимом), и опция «нет, спасибо» без последствий.
 */
object BatteryWhitelist {

    fun isIgnoring(ctx: Context): Boolean {
        val pm = ctx.getSystemService(Context.POWER_SERVICE) as PowerManager
        return pm.isIgnoringBatteryOptimizations(ctx.packageName)
    }

    fun requestIntent(ctx: Context): Intent =
        Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS)
            .setData(Uri.parse("package:${ctx.packageName}"))
}