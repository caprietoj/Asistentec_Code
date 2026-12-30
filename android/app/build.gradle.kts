import java.security.MessageDigest
import java.util.Properties

plugins {
    id("com.android.application")
    id("com.chaquo.python")
}

// La firma no se comparte nunca: vive en android/firma, que está fuera del repositorio.
val signing = Properties().apply {
    val file = rootProject.file("firma/firma.properties")
    if (file.exists()) file.inputStream().use { load(it) }
}

android {
    namespace = "app.asistentec"
    compileSdk = 36
    buildToolsVersion = "36.0.0"

    defaultConfig {
        applicationId = "app.asistentec"
        minSdk = 26
        targetSdk = 36
        versionCode = 8
        versionName = "1.4.2"
        ndk { abiFilters += listOf("arm64-v8a", "x86_64") }
    }
    signingConfigs {
        if (!signing.isEmpty) create("release") {
            storeFile = rootProject.file("firma/" + signing.getProperty("archivo"))
            storePassword = signing.getProperty("clave")
            keyAlias = signing.getProperty("alias")
            keyPassword = signing.getProperty("clave")
        }
    }
    buildTypes {
        debug { applicationIdSuffix = ".prueba" } // convive con la app de verdad
        release {
            isMinifyEnabled = false
            signingConfig = signingConfigs.findByName("release")
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    // La misma interfaz que en el ordenador, ya construida con «npm run build».
    sourceSets.getByName("main") { assets.srcDir(layout.buildDirectory.dir("web").get().asFile) }
    // Comprimidas: la descarga ocupa la mitad.
    packaging { jniLibs { useLegacyPackaging = true } }
    lint { checkReleaseBuilds = false }
}

chaquopy {
    defaultConfig {
        version = "3.14"
        providers.environmentVariable("ASISTENTEC_PYTHON").orNull?.let { buildPython(it) }
        pip {
            install("-r", rootProject.file("requirements.txt").path)
            options("--no-deps")
        }
    }
    sourceSets.getByName("main") { srcDir(layout.buildDirectory.dir("engine").get().asFile) }
}

dependencies {
    implementation("androidx.webkit:webkit:1.14.0")
    implementation("androidx.activity:activity:1.10.1")
    implementation("k2-fsa:sherpa-onnx-static-link-onnxruntime:2.0.4@aar")
}

// Viene de fuera de Maven, sin firma: se comprueba su huella antes de usarlo.
val hearing = configurations.detachedConfiguration(dependencies.create("k2-fsa:sherpa-onnx-static-link-onnxruntime:2.0.4@aar"))
val checkHearing = tasks.register("checkHearing") {
    val files: FileCollection = hearing
    inputs.files(files)
    doLast {
        val digest = MessageDigest.getInstance("SHA-256").digest(files.singleFile.readBytes()).joinToString("") { "%02x".format(it) }
        check(digest == "0a8a733aeec4da28f0a22375606ee1c7d8b9c7125babd707a9a0d4e3a3975087") { "El archivo del oído propio no es el esperado" }
    }
}

val web = tasks.register<Sync>("web") {
    from(rootProject.file("../dist"))
    into(layout.buildDirectory.dir("web/www"))
    doFirst { check(rootProject.file("../dist/index.html").exists()) { "Falta construir la interfaz: npm run build" } }
}
val engine = tasks.register<Sync>("engine") {
    from(rootProject.file("python"))
    from(rootProject.file("../backend")) {
        into("backend")
        exclude("services/windows_desk.py", "services/screen_*.py")
    }
    exclude("**/__pycache__/**")
    into(layout.buildDirectory.dir("engine"))
}
tasks.named("preBuild") { dependsOn(web, engine, checkHearing) }
tasks.matching { it.name.startsWith("merge") && (it.name.endsWith("PythonSources") || it.name.endsWith("Assets")) }.configureEach { dependsOn(web, engine) }
