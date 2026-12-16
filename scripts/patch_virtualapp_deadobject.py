#!/usr/bin/env python3
"""Apply a guarded one-retry recovery for a dead VirtualApp Binder service."""
from pathlib import Path
import re
import sys

ROOT = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parents[1]
VC = ROOT / "third_party/VirtualApp-source/lib/src/main/java/com/lody/virtual/client/core/VirtualCore.java"
SM = ROOT / "third_party/VirtualApp-source/lib/src/main/java/com/lody/virtual/client/ipc/ServiceManagerNative.java"

def replace_once(text, pattern, replacement, label):
    updated, count = re.subn(pattern, replacement, text, count=1, flags=re.S)
    if count != 1:
        raise SystemExit(f"PATCH FAILED: expected exactly one match for {label}, found {count}")
    return updated

vc = VC.read_text(encoding="utf-8")
if "import android.os.DeadObjectException;" not in vc:
    vc = vc.replace("import android.os.Bundle;\n", "import android.os.Bundle;\nimport android.os.DeadObjectException;\n", 1)
if "private boolean isServiceAlive(IAppManager service)" not in vc:
    vc = replace_once(
        vc,
        r"    private IAppManager getService\(\) \{.*?\n    \}",
        """    private boolean isServiceAlive(IAppManager service) {
        if (service == null || service.asBinder() == null) return false;
        IBinder binder = service.asBinder();
        return binder.isBinderAlive() && binder.pingBinder();
    }

    private IAppManager getService() {
        IAppManager current = mService;
        if (isServiceAlive(current)) return current;
        synchronized (this) {
            current = mService;
            if (isServiceAlive(current)) return current;
            mService = null;
            ServiceManagerNative.ensureServerStarted();
            Object remote = getStubInterface();
            if (remote == null) {
                throw new IllegalStateException("VirtualApp APP service binder is unavailable after reconnect");
            }
            mService = LocalProxyUtils.genProxy(IAppManager.class, remote);
            if (!isServiceAlive(mService)) {
                mService = null;
                throw new IllegalStateException("VirtualApp APP service binder is still dead after reconnect");
            }
            return mService;
        }
    }""",
        "VirtualCore.getService",
    )
vc = replace_once(
    vc,
    r"    public InstallResult installPackage\(String apkPath, int flags\) \{.*?\n    \}",
    """    public InstallResult installPackage(String apkPath, int flags) {
        try {
            return getService().installPackage(apkPath, flags);
        } catch (DeadObjectException dead) {
            Log.e("VirtualCore", "APP binder died during install; reconnecting once. apkPath=" + apkPath, dead);
            synchronized (this) {
                mService = null;
            }
            ServiceManagerNative.clearServerFetcher();
            try {
                ServiceManagerNative.ensureServerStarted();
                InstallResult result = getService().installPackage(apkPath, flags);
                Log.i("VirtualCore", "Install retry completed after APP binder reconnect. apkPath=" + apkPath);
                return result;
            } catch (DeadObjectException retryDead) {
                retryDead.addSuppressed(dead);
                Log.e("VirtualCore", "APP binder died again during the single install retry. apkPath=" + apkPath, retryDead);
                return VirtualRuntime.crash(retryDead);
            } catch (RemoteException retryError) {
                retryError.addSuppressed(dead);
                Log.e("VirtualCore", "Remote failure during install retry. apkPath=" + apkPath, retryError);
                return VirtualRuntime.crash(retryError);
            }
        } catch (RemoteException e) {
            Log.e("VirtualCore", "Remote failure during package install. apkPath=" + apkPath, e);
            return VirtualRuntime.crash(e);
        }
    }""",
    "VirtualCore.installPackage",
)
VC.write_text(vc, encoding="utf-8")

sm = SM.read_text(encoding="utf-8")
if "import android.util.Log;" not in sm:
    sm = sm.replace("import android.os.RemoteException;\n", "import android.os.RemoteException;\nimport android.util.Log;\n", 1)
sm = replace_once(
    sm,
    r"    private static IServiceFetcher getServiceFetcher\(\) \{.*?\n    \}",
    """    private static IServiceFetcher getServiceFetcher() {
        IServiceFetcher current = sFetcher;
        if (isFetcherAlive(current)) return current;
        synchronized (ServiceManagerNative.class) {
            current = sFetcher;
            if (isFetcherAlive(current)) return current;
            sFetcher = null;
            Context context = VirtualCore.get().getContext();
            if (context == null) {
                Log.e(TAG, "Cannot reconnect VirtualApp service: VirtualCore context is null");
                return null;
            }
            try {
                Bundle response = new ProviderCall.Builder(context, SERVICE_CP_AUTH).methodName("@").call();
                if (response == null) {
                    Log.e(TAG, "BinderProvider returned a null response while reconnecting");
                    return null;
                }
                IBinder binder = BundleCompat.getBinder(response, "_VA_|_binder_");
                if (binder == null || !binder.isBinderAlive()) {
                    Log.e(TAG, "BinderProvider returned a null or dead service-fetcher binder");
                    return null;
                }
                linkBinderDied(binder);
                sFetcher = IServiceFetcher.Stub.asInterface(binder);
                return sFetcher;
            } catch (Throwable error) {
                Log.e(TAG, "Could not reconnect to VirtualApp BinderProvider", error);
                sFetcher = null;
                return null;
            }
        }
    }

    private static boolean isFetcherAlive(IServiceFetcher fetcher) {
        if (fetcher == null || fetcher.asBinder() == null) return false;
        IBinder binder = fetcher.asBinder();
        return binder.isBinderAlive() && binder.pingBinder();
    }""",
    "ServiceManagerNative.getServiceFetcher",
)
sm = replace_once(
    sm,
    r"    public static void clearServerFetcher\(\) \{.*?\n    \}",
    """    public static void clearServerFetcher() {
        synchronized (ServiceManagerNative.class) {
            sFetcher = null;
        }
    }""",
    "ServiceManagerNative.clearServerFetcher",
)
sm = replace_once(
    sm,
    r"    private static void linkBinderDied\(final IBinder binder\) \{.*?\n    \}",
    """    private static void linkBinderDied(final IBinder binder) {
        if (binder == null) return;
        IBinder.DeathRecipient deathRecipient = new IBinder.DeathRecipient() {
            @Override
            public void binderDied() {
                binder.unlinkToDeath(this, 0);
                synchronized (ServiceManagerNative.class) {
                    if (sFetcher != null && sFetcher.asBinder() == binder) {
                        sFetcher = null;
                    }
                }
                Log.e(TAG, "VirtualApp service-fetcher Binder died; next request will reconnect");
            }
        };
        try {
            binder.linkToDeath(deathRecipient, 0);
        } catch (RemoteException e) {
            synchronized (ServiceManagerNative.class) {
                sFetcher = null;
            }
            Log.e(TAG, "Service-fetcher Binder died before death recipient registration", e);
        }
    }""",
    "ServiceManagerNative.linkBinderDied",
)
sm = replace_once(
    sm,
    r"    public static IBinder getService\(String name\) \{.*?\n    \}",
    """    public static IBinder getService(String name) {
        if (VirtualCore.get().isServerProcess()) {
            return ServiceCache.getService(name);
        }
        for (int attempt = 0; attempt < 2; attempt++) {
            IServiceFetcher fetcher = getServiceFetcher();
            if (fetcher == null) {
                Log.e(TAG, "GetService(" + name + "): service-fetcher unavailable, attempt=" + (attempt + 1));
                continue;
            }
            try {
                IBinder service = fetcher.getService(name);
                if (service != null && service.isBinderAlive()) return service;
                Log.e(TAG, "GetService(" + name + ") returned a null/dead binder, attempt=" + (attempt + 1));
            } catch (RemoteException e) {
                Log.e(TAG, "GetService(" + name + ") failed; clearing dead fetcher, attempt=" + (attempt + 1), e);
            }
            clearServerFetcher();
        }
        VLog.e(TAG, "GetService(%s) failed after reconnect attempt.", name);
        return null;
    }""",
    "ServiceManagerNative.getService",
)
SM.write_text(sm, encoding="utf-8")
print("Applied guarded DeadObjectException recovery to VirtualCore.java and ServiceManagerNative.java")
