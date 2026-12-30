plugins {
    id("com.android.application")
    kotlin("android")
}

android {
    namespace = "com.tortilla.app"
    compileSdk = 34

    defaultConfig {
        applicationId = "com.tortilla.app"
        minSdk = 21
        targetSdk = 34
        versionCode = 1
        versionName = "0.1.0"

        // arm64 на прототипе; armv7 добавить на этапе 1, если нужны старые боксы
        ndk { abiFilters += listOf("arm64-v8a") }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }

    buildTypes {
        release {
            isMinifyEnabled = false
            // при включении proguard: -keep class org.libtorrent4j.swig.libtorrent_jni {*;}
        }
    }

    packaging {
        jniLibs { useLegacyPackaging = false }
    }
}

dependencies {
    implementation("androidx.core:core-ktx:1.13.1")
    implementation("androidx.appcompat:appcompat:1.7.0")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.8.1")

    // Движок: MIT. Нативные .so приносит артефакт android-arm64.
    implementation("org.libtorrent4j:libtorrent4j:2.1.0-39")
    implementation("org.libtorrent4j:libtorrent4j-android-arm64:2.1.0-39")

    // Плеер: GPL-сборка libmpv (JitPack). Тег сверить на jitpack.io.
    implementation("com.github.jmir1:aniyomi-mpv-lib:1.18.n")
    // mpv-lib не работает без ffmpeg-kit (jmir1/ffmpeg-kit) — тег тоже с jitpack.io
    implementation("com.github.jmir1:ffmpeg-kit:latest-SNAPSHOT")

    // Локальный HTTP-сервер над кешем: BSD
    implementation("org.nanohttpd:nanohttpd:2.3.1")

    // Hilt/Dagger нет — DI руками (di/AppGraph.kt)
}