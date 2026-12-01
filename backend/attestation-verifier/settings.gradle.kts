plugins { id("org.gradle.toolchains.foojay-resolver-convention") version "1.0.0" }
rootProject.name = "farm-attestation-verifier"
include(":official")
project(":official").projectDir = file("upstream")
