package com.tortilla.app

import android.app.Application
import com.tortilla.app.di.AppGraph
import com.tortilla.app.native.NativeLoad

/**
 * Application: этап 0 (нативные библиотеки в одном процессе) выполняется
 * здесь и только здесь. Граф строим только при зелёном этапе 0 — иначе
 * TorrentSession упадёт на загрузке нативки раньше, чем NativeLoad успеет
 * это поймать.
 */
class TortillaApp : Application() {

    override fun onCreate() {
        super.onCreate()
        if (!NativeLoad.init()) {
            // Этап 0 красный: LauncherActivity обязан показать сообщение
            // и не запускать стриминг. Строим только пустой каркас.
            return
        }
        App.graph = AppGraph(this)
    }
}