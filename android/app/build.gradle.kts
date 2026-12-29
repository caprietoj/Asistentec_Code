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
        versionCode = 3
        versionName = "1.2.0"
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
tasks.named("preBuild") { dependsOn(web, engine) }
tasks.matching { it.name.startsWith("merge") && (it.name.endsWith("PythonSources") || it.name.endsWith("Assets")) }.configureEach { dependsOn(web, engine) }
