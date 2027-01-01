// 诊断 5：手动建 bridged namespace + link 到 default 再加载 libmain.so
function L(t, m) { console.log("[" + t + "] " + m); }

Java.perform(function () {
  var dir = "", dexPath = "";
  try {
    var ctx = Java.use("android.app.ActivityThread").currentApplication();
    var ai = ctx.getApplicationInfo();
    dir = ai.nativeLibraryDir.value;
    dexPath = ai.sourceDir.value;
    L("path", "dir=" + dir);
  } catch (e) { L("path", "err " + e); }

  var mod = Process.findModuleByName("libnativebridge.so");
  if (!mod) { try { mod = Module.load("libnativebridge.so"); } catch (e) { L("nb", "load err " + e); } }
  if (!mod) return;

  var fCreate = new NativeFunction(mod.findExportByName("NativeBridgeCreateNamespace"), 'pointer',
      ['pointer', 'pointer', 'pointer', 'uint64', 'pointer', 'pointer']);
  var fLoadExt = new NativeFunction(mod.findExportByName("NativeBridgeLoadLibraryExt"), 'pointer',
      ['pointer', 'int', 'pointer']);
  var fErr = new NativeFunction(mod.findExportByName("NativeBridgeGetError"), 'pointer', []);
  var fGetNs = new NativeFunction(mod.findExportByName("NativeBridgeGetExportedNamespace"), 'pointer', ['pointer']);
  var fLink = new NativeFunction(mod.findExportByName("NativeBridgeLinkNamespaces"), 'bool',
      ['pointer', 'pointer', 'pointer']);

  function errs() { try { var p = fErr(); return p.isNull() ? "null" : p.readCString(); } catch (e) { return "err " + e; } }
  function s(x) { return Memory.allocUtf8String(x); }

  var search = dir + ":" + dexPath + "!/lib/arm64-v8a";
  var perm = "/data:/mnt/expand:/data/user/0/com.XFT.Kernel";

  var ns = fCreate(s("t2"), ptr(0), s(search), 1, s(perm), ptr(0));
  L("create", "ns=" + ns + " err=" + errs());
  if (ns.isNull()) return;

  var def = fGetNs(s("default"));
  L("getns", "default=" + def + " err=" + errs());

  var libs = [
    "liblog.so", "libc.so", "libm.so", "libdl.so", "libandroid.so", "libstdc++.so",
    "libjnigraphics.so", "libEGL.so", "libGLESv1_CM.so", "libGLESv2.so", "libGLESv3.so",
    "libOpenSLES.so", "libOpenMAXAL.so", "libaaudio.so", "libmediandk.so", "libmediandk_utils.so",
    "libcamera2ndk.so", "libnativewindow.so", "libvulkan.so", "libneuralnetworks.so",
    "libnativehelper.so", "libbinder_ndk.so", "libandroid_runtime.so", "libvndksupport.so",
    "libamidi.so", "libui.so", "libgui.so", "libutils.so", "libcutils.so"
  ].join(":");

  var r = fLink(ns, def, s(libs));
  L("link", "r=" + r + " err=" + errs());

  var h = fLoadExt(s("libmain.so"), 2, ns);
  L("loadext", "libmain.so -> " + h + " err=" + errs());
});
