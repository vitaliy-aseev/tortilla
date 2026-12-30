package com.tortilla.app.player

import android.content.Context
import android.graphics.Canvas
import android.graphics.Paint
import android.view.View
import com.tortilla.app.stream.BufferInfo

/**
 * Полоска «качества потока» как в TorrServe: сколько байт файла уже готово.
 * Обновляется из тикера фонового потока — потому postInvalidate(), а не invalidate().
 */
class BufferIndicator(context: Context) : View(context) {

    private val bg = Paint().apply {
        color = 0xFF2A2A2A.toInt()
        isAntiAlias = true
    }
    private val fill = Paint().apply {
        color = 0xFF1DE9B6.toInt()
        isAntiAlias = true
    }

    @Volatile
    private var fraction: Float = 0f

    fun update(info: BufferInfo) {
        fraction = if (info.size > 0) (info.readyBytes.toFloat() / info.size).coerceIn(0f, 1f) else 0f
        postInvalidate()
    }

    override fun onDraw(canvas: Canvas) {
        super.onDraw(canvas)
        val r = height / 2f
        canvas.drawRoundRect(0f, 0f, width.toFloat(), height.toFloat(), r, r, bg)
        if (fraction > 0f) {
            canvas.drawRoundRect(0f, 0f, width * fraction, height.toFloat(), r, r, fill)
        }
    }
}