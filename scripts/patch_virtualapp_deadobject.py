#!/usr/bin/env python3
from pathlib import Path
import sys
root = Path(sys.argv[1]).resolve()
p = root / 'settings.gradle.kts'
p.write_text('pluginManagement { repositories { google(); mavenCentral(); gradlePluginPortal() } }\ndependencyResolutionManagement { repositoriesMode.set(RepositoriesMode.FAIL_ON_PROJECT_REPOS); repositories { google(); mavenCentral() } }\nrootProject.name = "HezwinVirtualSpace"\ninclude(":app")\n', encoding='utf-8')
g = root / 'app/build.gradle.kts'
t = g.read_text(encoding='utf-8').replace('targetSdk = 28 // containers need pre-29 behaviour to run guest code', 'targetSdk = 36').replace('implementation(project(":virtualapp-engine"))\n', '')
g.write_text(t, encoding='utf-8')
print('Removed VirtualApp Gradle dependency')
