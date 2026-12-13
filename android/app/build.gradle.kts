plugins {
    id("com.android.application")
}

android {
    namespace = "com.antigem.ashnative"
    compileSdk = 37

    defaultConfig {
        applicationId = "com.antigem.ashnative"
        minSdk = 24
        targetSdk = 37
        versionCode = 1
        versionName = "1.0.1"
    }

    buildTypes {
        release {
            isMinifyEnabled = false
            // Unsigned by default: supply a private release keystore outside Git.
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
}
