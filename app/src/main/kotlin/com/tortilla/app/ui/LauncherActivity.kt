package com.tortilla.app.ui

import android.content.Intent
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.itemsIndexed
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.MaterialTheme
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
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.unit.dp
import coil.compose.AsyncImage
import com.tortilla.app.catalog.ContentItem
import com.tortilla.app.catalog.SampleFeed
import com.tortilla.app.player.PlayerActivity

/**
 * Главный экран лаунчера: сетка контента + кнопка «Загрузки».
 * D-pad фокус — нативный обход LazyVerticalGrid; первый тайл получает
 * фокус сразу после старта, чтобы на пульте не приходилось «просыпаться».
 */
class LauncherActivity : ComponentActivity() {

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent {
            MaterialTheme(colorScheme = darkColorScheme()) {
                LauncherScreen(
                    onOpenItem = ::openPlayer,
                    onOpenDownloads = {
                        startActivity(Intent(this, DownloadsActivity::class.java))
                    },
                )
            }
        }
    }

    private fun openPlayer(item: ContentItem) {
        AppState.lastMagnet = item.magnet
        startActivity(
            Intent(this, PlayerActivity::class.java)
                .putExtra(PlayerActivity.EXTRA_MAGNET, item.magnet)
                // Прототип: играем первый файл. Выбор файла после метаданных — этап 5.
                .putExtra(PlayerActivity.EXTRA_FILE_INDEX, 0)
        )
    }
}

@Composable
private fun LauncherScreen(
    onOpenItem: (ContentItem) -> Unit,
    onOpenDownloads: () -> Unit,
) {
    var items by remember { mutableStateOf<List<ContentItem>?>(null) }
    LaunchedEffect(Unit) {
        // Этап 4: единственный фид. На этапе 5 — репозиторий с несколькими
        // фидами и кешем; контракт fetch() уже это позволяет.
        items = SampleFeed.fetch()
    }

    Column(
        Modifier
            .fillMaxSize()
            .padding(24.dp)
    ) {
        Row(
            Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text("Инжирка", style = MaterialTheme.typography.headlineMedium)
            Button(onClick = onOpenDownloads) { Text("Загрузки") }
        }
        Spacer(Modifier.height(16.dp))

        val list = items
        when {
            list == null -> Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                CircularProgressIndicator()
            }
            list.isEmpty() -> Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                Text("Каталог пуст — добавьте фид")
            }
            else -> ContentGrid(list, onOpenItem)
        }
    }
}

@Composable
private fun ContentGrid(items: List<ContentItem>, onOpenItem: (ContentItem) -> Unit) {
    val firstFocus = remember { FocusRequester() }

    LaunchedEffect(Unit) {
        // Гарантированный старт фокуса на первом тайле: без этого пульт
        // на некоторых боксах «мертв» до первого нажатия.
        firstFocus.requestFocus()
    }

    LazyVerticalGrid(
        columns = GridCells.Fixed(5),
        modifier = Modifier.fillMaxSize(),
        contentPadding = PaddingValues(vertical = 8.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
        horizontalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        itemsIndexed(items) { index, item ->
            var focused by remember { mutableStateOf(false) }
            val scale by animateFloatAsState(if (focused) 1.06f else 1f)

            val modifier = Modifier
                .aspectRatio(2f / 3f)
                .graphicsLayer {
                    scaleX = scale
                    scaleY = scale
                }
                .border(
                    width = if (focused) 3.dp else 0.dp,
                    color = if (focused) MaterialTheme.colorScheme.primary else Color.Transparent,
                    shape = RoundedCornerShape(8.dp),
                )
                .onFocusChanged { focused = it.isFocused }
                .clickable { onOpenItem(item) }   // clickable включает и фокусируемость: D-pad работает сразу
                .let { if (index == 0) it.focusRequester(firstFocus) else it }

            Box(modifier, contentAlignment = Alignment.BottomCenter) {
                if (item.posterUrl != null) {
                    AsyncImage(
                        model = item.posterUrl,
                        contentDescription = item.title,
                        contentScale = ContentScale.Crop,
                        modifier = Modifier.fillMaxSize(),
                    )
                } else {
                    Box(
                        Modifier
                            .fillMaxSize()
                            .background(
                                Brush.verticalGradient(
                                    listOf(Color(0xFF263238), Color(0xFF0D1117))
                                )
                            )
                    )
                }
                Column(Modifier.padding(8.dp)) {
                    Text(
                        item.title,
                        style = MaterialTheme.typography.titleSmall,
                        color = Color.White,
                        maxLines = 2,
                    )
                    item.subtitle?.let {
                        Text(
                            it,
                            style = MaterialTheme.typography.bodySmall,
                            color = Color(0xB3FFFFFF),
                            maxLines = 1,
                        )
                    }
                }
            }
        }
    }
}