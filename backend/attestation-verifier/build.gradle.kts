plugins {
  kotlin("jvm") version "2.2.0"
  application
}
repositories { mavenCentral(); google() }
dependencies {
  implementation(project(":official"))
  implementation("com.google.code.gson:gson:2.11.0")
  testImplementation(kotlin("test-junit"))
}
kotlin { jvmToolchain(21) }
application { mainClass.set("farm.attestation.MainKt") }
tasks.test { useJUnit() }
// Ship only the self-contained launcher/JAR distribution, never Gradle caches.
tasks.register<Sync>("publishRuntime") {
  dependsOn(tasks.named("installDist"))
  from(layout.buildDirectory.dir("install/farm-attestation-verifier"))
  into(layout.projectDirectory.dir("runtime"))
}
