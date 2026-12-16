#!/usr/bin/env python3
from pathlib import Path
import sys
root = Path(sys.argv[1]).resolve()

def put(rel, body):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(body.strip() + "\n", encoding="utf-8")

put("app/src/main/java/space/hezwin/virtual/ui/HomeViewModel.kt", """
package space.hezwin.virtual.ui

import android.app.Application
import android.content.Context
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.lifecycle.AndroidViewModel
import space.hezwin.virtual.HezwinApp
import space.hezwin.virtual.core.HzResult
import space.hezwin.virtual.data.InstalledApp
import space.hezwin.virtual.data.InstalledAppsRepository

class HomeViewModel(app: Application) : AndroidViewModel(app) {
    private val runtime = (app as HezwinApp).runtime
    private val library = runtime.library
    var games by mutableStateOf(library.games()); private set
    var hostApps by mutableStateOf<List<InstalledApp>>(emptyList()); private set
    var loadingApps by mutableStateOf(false); private set
    var message by mutableStateOf<String?>(null)
    var busy by mutableStateOf(false); private set
    val iconCache get() = runtime.iconCache

    private fun io(block: () -> String?) {
        runtime.io.execute {
            busy = true
            try { message = block() }
            catch (e: Exception) { message = e.message ?: e.javaClass.simpleName }
            finally { games = library.games(); busy = false }
        }
    }

    fun refresh() = io {
        val missing = library.reconcile().markedMissing.size
        if (missing > 0) missing.toString() + " app(s) are no longer installed on this phone." else null
    }

    fun loadHostApps(context: Context) {
        loadingApps = true
        runtime.io.execute {
            try { hostApps = InstalledAppsRepository(context.applicationContext).queryInstalled() }
            catch (e: Exception) { message = "Could not read installed apps: " + (e.message ?: e.javaClass.simpleName) }
            finally { loadingApps = false }
        }
    }

    /** Add stores a shortcut to an installed app. It does not install or launch the app. */
    fun addGames(packages: Collection<String>) = io {
        val results = library.addAll(packages)
        val added = results.count { it.second is HzResult.Ok<*> }
        val failures = results.mapNotNull { (pkg, result) ->
            (result as? HzResult.Err)?.let { pkg + ": " + it.error.message }
        }
        when {
            added > 0 && failures.isEmpty() -> "Added " + added + " app(s) to HEZWIN."
            added > 0 -> "Added " + added + " app(s). Skipped: " + failures.joinToString()
            failures.isNotEmpty() -> "Nothing was added: " + failures.joinToString()
            else -> "No apps selected."
        }
    }

    fun remove(pkg: String) = io {
        when (val result = library.remove(pkg)) {
            is HzResult.Ok -> "Removed from HEZWIN. The original app remains installed."
            is HzResult.Err -> result.error.message
        }
    }

    /** Called only after the user taps Start or the game card. */
    fun launch(pkg: String) = io {
        when (val result = library.launch(pkg)) {
            is HzResult.Ok -> null
            is HzResult.Err -> result.error.message
        }
    }
}
""")

put("app/src/main/java/space/hezwin/virtual/ui/HomeScreen.kt", """
package space.hezwin.virtual.ui

import android.widget.Toast
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.GridItemSpan
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Add
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.core.graphics.drawable.toBitmap
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import space.hezwin.virtual.core.AppState
import space.hezwin.virtual.core.SizedLruCache
import space.hezwin.virtual.core.VirtualAppRecord

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun HomeScreen(vm: HomeViewModel) {
    val context = LocalContext.current
    var pickerOpen by remember { mutableStateOf(false) }
    var removeTarget by remember { mutableStateOf<VirtualAppRecord?>(null) }

    LaunchedEffect(vm.message) {
        vm.message?.let {
            Toast.makeText(context, it, Toast.LENGTH_LONG).show()
            vm.message = null
        }
    }

    Scaffold(
        topBar = {
            TopAppBar(
                title = { Text("HEZWIN GAME SPACE") },
                colors = TopAppBarDefaults.topAppBarColors(titleContentColor = HzCyan)
            )
        },
        floatingActionButton = {
            ExtendedFloatingActionButton(
                onClick = { vm.loadHostApps(context); pickerOpen = true },
                containerColor = HzBlue,
                contentColor = androidx.compose.ui.graphics.Color.White,
                icon = { Icon(Icons.Default.Add, contentDescription = null) },
                text = { Text("Add Game") }
            )
        }
    ) { padding ->
        Column(Modifier.padding(padding).fillMaxSize()) {
            if (vm.busy) LinearProgressIndicator(Modifier.fillMaxWidth(), color = HzCyan)
            if (vm.games.isEmpty()) {
                Box(Modifier.fillMaxSize().padding(28.dp), contentAlignment = Alignment.Center) {
                    Text(
                        "No games added yet.\nTap Add Game, choose an installed app, then press Add.",
                        color = HzMuted,
                        textAlign = TextAlign.Center
                    )
                }
            } else {
                LazyVerticalGrid(
                    columns = GridCells.Adaptive(150.dp),
                    modifier = Modifier.fillMaxSize().padding(horizontal = 16.dp),
                    horizontalArrangement = Arrangement.spacedBy(12.dp),
                    verticalArrangement = Arrangement.spacedBy(12.dp)
                ) {
                    items(vm.games, key = { it.packageName }) { record ->
                        GameCard(
                            record,
                            vm.iconCache,
                            onStart = { vm.launch(record.packageName) },
                            onRemove = { removeTarget = record }
                        )
                    }
                    item(span = { GridItemSpan(maxLineSpan) }) { Spacer(Modifier.height(88.dp)) }
                }
            }
        }
    }

    removeTarget?.let { record ->
        AlertDialog(
            onDismissRequest = { removeTarget = null },
            title = { Text("Remove " + record.label + "?") },
            text = { Text("This removes the shortcut from HEZWIN only. The original app stays installed.") },
            confirmButton = {
                TextButton(onClick = { removeTarget = null; vm.remove(record.packageName) }) { Text("Remove") }
            },
            dismissButton = { TextButton(onClick = { removeTarget = null }) { Text("Cancel") } }
        )
    }

    if (pickerOpen) AddGameDialog(vm) { pickerOpen = false }
}

@Composable
private fun AddGameDialog(vm: HomeViewModel, onDismiss: () -> Unit) {
    var search by remember { mutableStateOf("") }
    var selected by remember { mutableStateOf(setOf<String>()) }
    val added = vm.games.map { it.packageName }.toSet()
    val candidates = vm.hostApps.filter {
        it.packageName !in added &&
            (search.isBlank() || it.label.contains(search, true) || it.packageName.contains(search, true))
    }

    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("Add Game") },
        text = {
            Column {
                OutlinedTextField(
                    value = search,
                    onValueChange = { search = it },
                    singleLine = true,
                    label = { Text("Search installed apps") },
                    modifier = Modifier.fillMaxWidth()
                )
                Spacer(Modifier.height(8.dp))
                when {
                    vm.loadingApps && vm.hostApps.isEmpty() ->
                        LinearProgressIndicator(Modifier.fillMaxWidth(), color = HzCyan)
                    candidates.isEmpty() -> Text("No matching installed apps.", color = HzMuted)
                    else -> LazyColumn(Modifier.heightIn(max = 400.dp)) {
                        items(candidates, key = { it.packageName }) { app ->
                            val checked = app.packageName in selected
                            Row(
                                Modifier.fillMaxWidth().clickable {
                                    selected = if (checked) selected - app.packageName else selected + app.packageName
                                }.padding(vertical = 8.dp),
                                verticalAlignment = Alignment.CenterVertically
                            ) {
                                AppIcon(app.packageName, vm.iconCache, 42)
                                Spacer(Modifier.width(12.dp))
                                Column(Modifier.weight(1f)) {
                                    Text(app.label, maxLines = 1, overflow = TextOverflow.Ellipsis)
                                    Text(
                                        if (app.isGame) "Game • " + app.packageName else app.packageName,
                                        style = MaterialTheme.typography.bodySmall,
                                        color = HzMuted,
                                        maxLines = 1,
                                        overflow = TextOverflow.Ellipsis
                                    )
                                }
                                Checkbox(checked = checked, onCheckedChange = null)
                            }
                        }
                    }
                }
            }
        },
        confirmButton = {
            TextButton(
                enabled = selected.isNotEmpty() && !vm.busy,
                onClick = { vm.addGames(selected); onDismiss() }
            ) { Text(if (selected.isEmpty()) "Add" else "Add (" + selected.size + ")") }
        },
        dismissButton = { TextButton(onClick = onDismiss) { Text("Cancel") } }
    )
}

@Composable
private fun GameCard(
    record: VirtualAppRecord,
    cache: SizedLruCache<String, android.graphics.Bitmap>,
    onStart: () -> Unit,
    onRemove: () -> Unit
) {
    val missing = record.state == AppState.MISSING
    Column(
        Modifier.fillMaxWidth().clip(RoundedCornerShape(16.dp))
            .background(HzCard).clickable(enabled = !missing, onClick = onStart).padding(14.dp),
        horizontalAlignment = Alignment.CenterHorizontally
    ) {
        Box(Modifier.fillMaxWidth()) {
            IconButton(onClick = onRemove, modifier = Modifier.align(Alignment.TopEnd).size(32.dp)) {
                Icon(Icons.Default.Close, contentDescription = "Remove", tint = HzMuted)
            }
        }
        AppIcon(record.packageName, cache, 68)
        Spacer(Modifier.height(8.dp))
        Text(record.label, maxLines = 2, overflow = TextOverflow.Ellipsis, textAlign = TextAlign.Center)
        Text(
            if (missing) "Not installed on this phone" else "Ready to start",
            style = MaterialTheme.typography.bodySmall,
            color = if (missing) HzWarn else HzCyan
        )
        Spacer(Modifier.height(8.dp))
        Button(onClick = onStart, enabled = !missing, modifier = Modifier.fillMaxWidth()) {
            Icon(Icons.Default.PlayArrow, contentDescription = null)
            Spacer(Modifier.width(6.dp))
            Text("Start")
        }
    }
}

@Composable
private fun AppIcon(pkg: String, cache: SizedLruCache<String, android.graphics.Bitmap>, size: Int) {
    val context = LocalContext.current
    val icon by produceState<ImageBitmap?>(null, pkg) {
        value = withContext(Dispatchers.IO) {
            val bitmap = cache.get(pkg) ?: runCatching {
                context.packageManager.getApplicationIcon(pkg).toBitmap(128, 128)
            }.getOrNull()?.also { cache.put(pkg, it) }
            bitmap?.asImageBitmap()
        }
    }
    if (icon != null) {
        Image(icon!!, contentDescription = null, modifier = Modifier.size(size.dp).clip(RoundedCornerShape(12.dp)))
    } else {
        Box(Modifier.size(size.dp).clip(RoundedCornerShape(12.dp)).background(HzBlue.copy(alpha = 0.18f)))
    }
}
""")

print("Updated Add Game picker, icon display, persistent library and Start action.")
