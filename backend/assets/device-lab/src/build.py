"""Offline Android build with cached Gradle/AGP and real Play Integrity SDK.

Set DEVICE_LAB_KEYSTORE to the existing test key. Never generates or copies keys.
Build intermediates stay under work/device-lab-build; only signed APK and lock metadata ship.
"""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess

src = Path(__file__).resolve().parent
root = src.parents[3]
build = root / 'work' / 'device-lab-build'
sdk = Path(os.environ.get('ANDROID_SDK_ROOT', str(Path.home() / 'Library/Android/sdk')))
java = Path(os.environ.get('JAVA_HOME', '/Applications/Android Studio.app/Contents/jbr/Contents/Home'))
tools = sdk / 'build-tools/36.0.0'
env = dict(os.environ, JAVA_HOME=str(java), ANDROID_HOME=str(sdk))
key = Path(os.environ['DEVICE_LAB_KEYSTORE']).resolve()
if not key.is_file():
    raise SystemExit('Existing DEVICE_LAB_KEYSTORE required; no new signing identity is generated.')
gradle = os.environ.get('GRADLE_BIN')
if not gradle:
    found = sorted((Path.home()/'.gradle/wrapper/dists/gradle-9.7.0-bin').glob('*/gradle-9.7.0/bin/gradle'))
    if not found: raise SystemExit('Set GRADLE_BIN to Gradle 9.7.0')
    gradle = str(found[0])

def run(*args, **kwargs):
    return subprocess.run([str(x) for x in args], check=True, env=env, **kwargs)

build.mkdir(parents=True, exist_ok=True)
# Gradle's content cache can outlive its repository metadata. Expose cached files
# as a local Maven repository using symlinks, with no downloads or copied jars.
local_repo=build/'cached-maven'
cache=Path.home()/'.gradle/caches/modules-2/files-2.1'
for group in (cache.iterdir() if cache.is_dir() else []):
    if not group.is_dir(): continue
    for module in group.iterdir():
        if not module.is_dir(): continue
        for version in module.iterdir():
            if not version.is_dir(): continue
            target=local_repo/group.name.replace('.', '/')/module.name/version.name
            for artifact in version.glob('*/*'):
                if artifact.suffix not in ('.pom','.jar','.aar','.module') or artifact.name.endswith(('-sources.jar','-javadoc.jar')): continue
                target.mkdir(parents=True,exist_ok=True)
                link=target/artifact.name
                if not link.exists(): link.symlink_to(artifact)

(build/'settings.gradle').write_text('''pluginManagement { repositories { google(); mavenCentral(); gradlePluginPortal() } }
dependencyResolutionManagement { repositories { maven { url uri('cached-maven') }; google(); mavenCentral() } }
rootProject.name = 'device-lab'
''')
(build/'gradle.properties').write_text('android.useAndroidX=true\norg.gradle.daemon=false\norg.gradle.jvmargs=-Xmx1536m\n')
# Paths use Groovy single-quoted literals, not shell interpolation.
def quoted(p): return "'"+str(p).replace('\\','\\\\').replace("'","\\'")+"'"
(build/'build.gradle').write_text('''buildscript { repositories { maven { url uri('cached-maven') }; google(); mavenCentral() }; dependencies { classpath 'com.android.tools.build:gradle:9.4.1' } }
apply plugin: 'com.android.application'
android {
    namespace 'dev.farmlab.probe'
    compileSdk 36
    buildToolsVersion '36.0.0'
    defaultConfig { applicationId 'dev.farmlab.probe'; minSdk 26; targetSdk 35; versionCode 2; versionName '0.2' }
    sourceSets { main { manifest.srcFile MANIFEST; java.srcDirs = [SOURCES] } }
    buildTypes { debug { signingConfig = null; debuggable true; minifyEnabled false } }
    compileOptions { sourceCompatibility JavaVersion.VERSION_1_8; targetCompatibility JavaVersion.VERSION_1_8 }
}
dependencies {
    implementation 'com.google.android.play:integrity:1.6.0'
    implementation 'com.google.android.gms:play-services-tasks:18.4.0'
}
tasks.register('writeDependencyInventory') {
    doLast {
        def items = configurations.debugRuntimeClasspath.resolvedConfiguration.resolvedArtifacts.collect { a ->
            def id = a.moduleVersion.id
            [group:id.group, name:id.name, version:id.version, extension:a.extension, file:a.file.absolutePath]
        }
        file('dependencies-resolved.json').text = groovy.json.JsonOutput.toJson(items)
    }
}
'''.replace('MANIFEST',quoted(src/'AndroidManifest.xml')).replace('SOURCES',quoted(src)))
run(gradle,'--offline','--no-daemon','--console=plain','-p',build,'assembleDebug','writeDependencyInventory')
items=json.loads((build/'dependencies-resolved.json').read_text())
lock=[]
for item in sorted(items,key=lambda i:(i['group'],i['name'],i['version'])):
    file=Path(item.pop('file'))
    item['sha256']=hashlib.sha256(file.read_bytes()).hexdigest()
    repository='https://dl.google.com/dl/android/maven2/' if item['group'].startswith(('androidx.','com.google.android.')) else 'https://repo.maven.apache.org/maven2/'
    item['url']=f"{repository}{item['group'].replace('.', '/')}/{item['name']}/{item['version']}/{file.name}"
    lock.append(item)
lockpath=src.parent/'build-dependencies.json'
existing=json.loads(lockpath.read_text()) if lockpath.exists() else None
if existing is not None and existing!=lock:
    raise SystemExit('Resolved dependency checksum/version differs from build-dependencies.json; review the change explicitly.')
lockpath.write_text(json.dumps(lock,ensure_ascii=False,indent=2)+'\n')
unsigned=build/'build/outputs/apk/debug/device-lab-debug-unsigned.apk'
if not unsigned.exists():
    candidates=list((build/'build/outputs/apk/debug').glob('*.apk'))
    if len(candidates)!=1: raise SystemExit('Expected one debug APK')
    unsigned=candidates[0]
run(tools/'zipalign','-f','4',unsigned,build/'aligned.apk')
output=src.parent/'device-lab.apk'
run(tools/'apksigner','sign','--v4-signing-enabled','false','--ks',key,'--ks-key-alias','lab','--ks-pass','pass:android','--key-pass','pass:android','--out',output,build/'aligned.apk')
verification=run(tools/'apksigner','verify','--verbose','--print-certs',output,capture_output=True,text=True)
print(verification.stdout)
run(tools/'aapt2','dump','badging',output)
metadata={'apk_sha256':hashlib.sha256(output.read_bytes()).hexdigest(),'size_bytes':output.stat().st_size,'version_code':2,'version_name':'0.2','application_id':'dev.farmlab.probe','integrity_sdk':'1.6.0','gradle':'9.7.0','android_gradle_plugin':'9.4.1','compile_sdk':36,'build_tools':'36.0.0'}
for line in verification.stdout.splitlines():
    if 'certificate SHA-256 digest:' in line: metadata['signing_certificate_sha256']=line.split(':',1)[1].strip()
(src.parent/'build-info.json').write_text(json.dumps(metadata,indent=2)+'\n')
print(json.dumps(metadata,indent=2))
