#!/usr/bin/env python3
from pathlib import Path
import shutil, sys, xml.etree.ElementTree as ET

root = Path(sys.argv[1]).resolve()
android = "http://schemas.android.com/apk/res/android"
ET.register_namespace("android", android)

def put(rel, body):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(body.strip() + "\n", encoding="utf-8")

(root / "settings.gradle.kts").write_text("""pluginManagement {
    repositories { google(); mavenCentral(); gradlePluginPortal() }
}
dependencyResolutionManagement {
    repositoriesMode.set(RepositoriesMode.FAIL_ON_PROJECT_REPOS)
    repositories { google(); mavenCentral() }
}
rootProject.name = "HezwinVirtualSpace"
include(":app")
""", encoding="utf-8")

gp = root / "app/build.gradle.kts"
g = gp.read_text(encoding="utf-8")
g = g.replace("targetSdk = 28 // containers need pre-29 behaviour to run guest code", "targetSdk = 36")
g = g.replace('implementation(project(":virtualapp-engine"))\n', "")
gp.write_text(g, encoding="utf-8")

mf = root / "app/src/main/AndroidManifest.xml"
tree = ET.parse(mf)
manifest = tree.getroot()
queries = manifest.find("queries")
if queries is None:
    queries = ET.Element("queries")
    manifest.insert(0, queries)
query = ET.SubElement(queries, "intent")
ET.SubElement(query, "action").set("{" + android + "}name", "android.intent.action.MAIN")
ET.SubElement(query, "category").set("{" + android + "}name", "android.intent.category.LAUNCHER")
app = manifest.find("application")
if app is None:
    raise SystemExit("Manifest has no application element")
app.set("{" + android + "}name", ".HezwinApp")
for child in list(app):
    process = child.get("{" + android + "}process", "")
    name = child.get("{" + android + "}name", "")
    if "virtual" in process.lower() or "lody" in name.lower() or "binderprovider" in name.lower():
        app.remove(child)
ET.indent(tree, space="    ")
tree.write(mf, encoding="utf-8", xml_declaration=True)

put("app/src/main/java/space/hezwin/virtual/HezwinApp.kt", """
package space.hezwin.virtual
import android.app.Application
/** Lightweight launcher; no virtualization engine or background server is started. */
class HezwinApp : Application() {
    val runtime: HezwinRuntime by lazy(LazyThreadSafetyMode.SYNCHRONIZED) { HezwinRuntime(this) }
    override fun onTrimMemory(level: Int) {
        super.onTrimMemory(level)
        runtime.onTrim(level)
    }
}
""")

put("app/src/main/java/space/hezwin/virtual/platform/AndroidHost.kt", """
package space.hezwin.virtual.platform

import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.util.Log
import space.hezwin.virtual.core.ErrorCode
import space.hezwin.virtual.core.GameLauncher
import space.hezwin.virtual.core.HostPackages
import space.hezwin.virtual.core.HzResult
import space.hezwin.virtual.core.err

class AndroidHostPackages(context: Context) : HostPackages {
    private val pm = context.applicationContext.packageManager
    override fun isInstalled(pkg: String): Boolean =
        runCatching { pm.getLaunchIntentForPackage(pkg) != null }.getOrDefault(false)

    override fun label(pkg: String): String? = runCatching {
        @Suppress("DEPRECATION")
        val info = if (Build.VERSION.SDK_INT >= 33)
            pm.getApplicationInfo(pkg, PackageManager.ApplicationInfoFlags.of(0))
        else pm.getApplicationInfo(pkg, 0)
        pm.getApplicationLabel(info).toString()
    }.getOrNull()
}

/** Starts an already-installed app through Android. No APK installation or app cloning. */
class DirectAppLauncher(context: Context) : GameLauncher {
    private val app = context.applicationContext
    override fun launch(pkg: String): HzResult<Unit> = try {
        val intent: Intent = app.packageManager.getLaunchIntentForPackage(pkg)
            ?: throw IllegalStateException("No launch activity found for " + pkg)
        intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        app.startActivity(intent)
        Log.i("HEZWIN_LAUNCH", "Started installed app: " + pkg)
        HzResult.Ok(Unit)
    } catch (e: SecurityException) {
        Log.e("HEZWIN_LAUNCH", "Permission denied launching " + pkg, e)
        err(ErrorCode.PERMISSION_DENIED, e.message ?: "Android denied launch", e)
    } catch (e: Exception) {
        Log.e("HEZWIN_LAUNCH", "Could not launch " + pkg, e)
        err(ErrorCode.LAUNCH_FAILED, e.message ?: e.javaClass.simpleName, e)
    }
}
""")

put("app/src/main/java/space/hezwin/virtual/data/InstalledAppsRepository.kt", """
package space.hezwin.virtual.data

import android.content.Context
import android.content.Intent
import android.content.pm.ApplicationInfo
import android.content.pm.PackageManager
import android.os.Build

data class InstalledApp(val packageName: String, val label: String, val isGame: Boolean)

class InstalledAppsRepository(private val context: Context) {
    @Suppress("DEPRECATION")
    fun queryInstalled(): List<InstalledApp> {
        val pm = context.packageManager
        val intent = Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER)
        val results = if (Build.VERSION.SDK_INT >= 33)
            pm.queryIntentActivities(intent, PackageManager.ResolveInfoFlags.of(0))
        else pm.queryIntentActivities(intent, 0)
        return results.asSequence()
            .filter { it.activityInfo.packageName != context.packageName }
            .distinctBy { it.activityInfo.packageName }
            .map {
                val ai = it.activityInfo.applicationInfo
                val game = ai.category == ApplicationInfo.CATEGORY_GAME ||
                    (ai.flags and ApplicationInfo.FLAG_IS_GAME) != 0
                InstalledApp(it.activityInfo.packageName, it.loadLabel(pm).toString(), game)
            }
            .sortedWith(compareByDescending<InstalledApp> { it.isGame }.thenBy { it.label.lowercase() })
            .toList()
    }
}
""")
(root / "app/src/main/java/space/hezwin/virtual/data/VirtualAppRepository.kt").unlink(missing_ok=True)

put("app/src/main/java/space/hezwin/virtual/HezwinRuntime.kt", """
package space.hezwin.virtual
import android.app.Application
import android.graphics.Bitmap
import space.hezwin.virtual.core.AppRegistry
import space.hezwin.virtual.core.FileRecordStore
import space.hezwin.virtual.core.GameLibrary
import space.hezwin.virtual.core.SizedLruCache
import space.hezwin.virtual.core.SystemClock
import space.hezwin.virtual.platform.AndroidHostPackages
import space.hezwin.virtual.platform.DirectAppLauncher
import java.io.File
import java.util.concurrent.Executors

class HezwinRuntime(app: Application) {
    val registry = AppRegistry(FileRecordStore(File(app.filesDir, "registry/apps.tsv")), SystemClock)
    val library = GameLibrary(registry, AndroidHostPackages(app), DirectAppLauncher(app), SystemClock, app.packageName)
    val io = Executors.newSingleThreadExecutor { r -> Thread(r, "hezwin-io").also { it.isDaemon = true } }
    private val iconBudgetBytes = 8L * 1024 * 1024
    val iconCache = SizedLruCache<String, Bitmap>(iconBudgetBytes) { it.allocationByteCount.toLong() }
    fun onTrim(level: Int) {
        iconCache.resize(if (level >= 60) 0L else iconBudgetBytes)
        if (level >= 60) iconCache.clear()
    }
}
""")

for rel in [
    "app/src/main/java/space/hezwin/virtual/platform/GuestPackageInstaller.kt",
    "app/src/main/java/space/hezwin/virtual/platform/GuestStorage.kt",
    "app/src/test/java/space/hezwin/virtual/platform/SafeZipExtractorTest.kt",
]:
    p = root / rel
    if p.exists(): p.unlink()
for rel in ["third_party/VirtualApp-source", "third_party/VirtualApp", "app/src/main/jniLibs"]:
    p = root / rel
    if p.exists(): shutil.rmtree(p)

print("Core converted to direct installed-app discovery and launch.")

lib = root / "app/src/main/java/space/hezwin/virtual/core/GameLibrary.kt"
if lib.exists():
    source = lib.read_text(encoding="utf-8")
    source = source.replace("inside VirtualApp", "on this phone")
    source = source.replace("installed in VirtualApp", "installed on this phone")
    source = source.replace("Not installed in VirtualApp", "Not installed on this phone")
    source = source.replace("guest installation state", "installed-app state")
    lib.write_text(source, encoding="utf-8")
