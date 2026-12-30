package com.tortilla.app.catalog

/**
 * Элемент каталога лаунчера. Плоская модель: на этапе 5 расширяется
 * метаданными (год, описание, серии) без изменения контракта UI.
 */
data class ContentItem(
    val title: String,
    val subtitle: String? = null,
    val posterUrl: String? = null,
    val magnet: String,
)

/**
 * Источник контента для лаунчера. Реализации — статические списки (SampleFeed),
 * дальше — RSS/JSON-фиды. fetch() ходит по сети: вызывать с IO-диспетчера.
 */
interface FeedSource {
    val id: String
    val title: String
    suspend fun fetch(): List<ContentItem>
}

/**
 * Тестовый фид для проверки движка. Магниты — ЗАГЛУШКИ: подставь магниты
 * реальных релизов перед запуском на боксе (большая публичная раздача с
 * веб-сидами — лучший вариант для проверки стабильности стрима).
 */
object SampleFeed : FeedSource {
    override val id = "sample"
    override val title = "Тестовые раздачи"

    override suspend fun fetch(): List<ContentItem> = listOf(
        ContentItem(
            title = "Тест: большой ISO",
            subtitle = "Проверка движка: веб-сиды, стабильная скорость",
            magnet = "magnet:?xt=urn:btih:REPLACE_WITH_REAL_INFOHASH_1&dn=test-big-iso",
        ),
        ContentItem(
            title = "Тест: видеорелиз",
            subtitle = "Проверка плеера: hwdec, seek, буферизация",
            magnet = "magnet:?xt=urn:btih:REPLACE_WITH_REAL_INFOHASH_2&dn=test-video",
        ),
    )
}