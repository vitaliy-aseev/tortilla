package com.tortilla.app.ui

import android.content.Context
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import com.tortilla.app.di.App
import com.tortilla.app.stream.Status
import kotlinx.coroutines.delay

/**
 * Управление загрузками и настройки. Прототип: показан единственный активный
 * стрим (движок держит одну загрузку — AppState.lastHandle) и настройки кеша.
 */
class DownloadsActivity : ComponentActivity() {

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent {
            MaterialTheme(colorScheme = darkColorScheme()) {
                DownloadsScreen(onBack = { finish() })
            }
        }
    }
}

@Composable
private fun DownloadsScreen(onBack: () -> Unit) {
    val provider = App.graph.provider
    val ctx = LocalContext.current

    var status by remember { mutableStateOf<Status?>(null) }
    var readyMb by remember { mutableStateOf<Long?>(null) }
    var paused by remember { mutableStateOf(false) }

    // Прототипный поллинг раз в секунду. На этапе 5 — StateFlow от провайдера,
    // контракт openStream/pause/resume не меняется.
    LaunchedEffect(Unit) {
        while (true) {
            AppState.lastHandle?.let { h ->
                status = provider.status(h)
                provider.bufferInfo()?.let { bi ->
                    readyMb = bi.readyBytes / (1024 * 1024)   // поля BufferInfo сверить с StreamProviderImpl
                }
            }
            delay(1000)
        }
    }

    Column(
        Modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState())
            .padding(24.dp)
    ) {
        Row(
            Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Button(onClick = onBack) { Text("Назад") }
            Text("Загрузки", style = MaterialTheme.typography.headlineMedium)
            Spacer(Modifier.width(48.dp))   // баланс заголовка по центру
        }
        Spacer(Modifier.height(16.dp))

        Card(Modifier.fillMaxWidth()) {
            Column(Modifier.padding(16.dp)) {
                when (val s = status) {
                    null -> Text("Нет активных загрузок")
                    Status.QUEUED -> Text("В очереди…")
                    Status.METADATA -> Text("Получение метаданных…")
                    Status.STREAMING -> Text("Стрим идёт")
                    Status.PAUSED -> Text("Пауза")
                    Status.FAILED -> Text("Ошибка: проверьте магнит и сеть")
                }
                Text(
                    text = "Готово впереди playhead: " +
                            (readyMb?.let { "$it МБ" } ?: "—"),
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
        }

        Spacer(Modifier.height(16.dp))

        AppState.lastHandle?.let { h ->
            Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                Button(onClick = {
                    if (paused) provider.resume(h) else provider.pause(h)
                    paused = !paused
                }) {
                    Text(if (paused) "Продолжить" else "Пауза качалки")
                }
                OutlinedButton(onClick = {
                    provider.shutdown()          // если в финальном контракте метода нет — см. примечание в ответе
                    AppState.lastHandle = null
                    status = null
                    readyMb = null
                }) {
                    Text("Остановить")
                }
            }
        }

        Spacer(Modifier.height(24.dp))
        Text("Настройки", style = MaterialTheme.typography.titleMedium)
        Spacer(Modifier.height(8.dp))

        val prefs = ctx.getSharedPreferences("tortilla", Context.MODE_PRIVATE)
        var ramCache by remember { mutableStateOf(prefs.getBoolean("ram_cache", false)) }

        SettingRow(label = "Кеш в ОЗУ (только для боксов с ≥2 ГБ)") {
            Switch(
                checked = ramCache,
                onCheckedChange = {
                    prefs.edit().putBoolean("ram_cache", it).apply()
                    ramCache = it
                },
            )
        }
        Text(
            "Изменение вступает в силу после перезапуска приложения: граф читает режим кеша один раз при старте.",
            style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
        )

        Spacer(Modifier.height(16.dp))
        SettingRow(label = "Очистить кеш на диске") {
            OutlinedButton(onClick = {
                App.graph.dir.listFiles()?.forEach { it.deleteRecursively() }
            }) {
                Text("Очистить")
            }
        }
        Text(
            "Каталог кеша: ${App.graph.dir.absolutePath}",
            style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
    }
}

@Composable
private fun SettingRow(label: String, control: @Composable () -> Unit) {
    Row(
        Modifier
            .fillMaxWidth()
            .padding(vertical = 6.dp),
        horizontalArrangement = Arrangement.SpaceBetween,
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text(label, modifier = Modifier.padding(end = 24.dp))
        control()
    }
}