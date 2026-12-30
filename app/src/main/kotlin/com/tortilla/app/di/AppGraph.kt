package com.tortilla.app.di

import android.content.Context
import com.tortilla.app.stream.StreamProviderImpl
import com.tortilla.app.torrent.TorrentSession
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import java.io.File

/** Точка доступа к графу. Строится только если NativeLoad.loaded (этап 0 зелёный). */
object App {
    @Volatile
    var graph: AppGraph? = null
}

/**
 * DI руками (ТЗ: без Hilt). Один scope на всё приложение: тикеры сессии и
 * провайдера живут в нём и умирают вместе с процессом.
 */
class AppGraph(context: Context) {

    val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)

    val session = TorrentSession(scope)

    val provider = StreamProviderImpl(
        scope = scope,
        session = session,
        tempDir = File(context.cacheDir, "meta"),
        saveDir = File(context.cacheDir, "stream"),
    )

    fun shutdown() {
        provider.close()
    }
}