// 诊断 4：手动走 native bridge 建 namespace 再加载
function L(t, m) { console.log("[" + t + "] " + m); }

Java.perform(function () {
  var dir = "", dexPath = "";
  try {
    var ctx = Java.use("android.app.ActivityThread").currentApplication();
    var ai = ctx.getApplicationInfo();
    dir = ai.nativeLibraryDir.value;
    dexPath = ai.sourceDir.value;
    L("path", "dir=" + dir + " apk=" + dexPath);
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

  function errs() { try { var p = fErr(); return p.isNull() ? "null" : p.readCString(); } catch (e) { return "err " + e; } }
  function s(x) { return Memory.allocUtf8String(x); }

  var search = dir + ":" + dexPath + "!/lib/arm64-v8a";
  var perm = "/data:/mnt/expand:/data/user/0/com.XFT.Kernel";

  ["system", "default"].forEach(function (n) {
    try {
      var p = fGetNs(s(n));
      L("getns", n + " -> " + p + " err=" + errs());
    } catch (e) { L("getns", n + " exc " + e); }
  });

  try {
    var ns = fCreate(s("testns"), ptr(0), s(search), 1, s(perm), ptr(0));
    L("create", "ns=" + ns + " err=" + errs());
    if (!ns.isNull()) {
      var h1 = fLoadExt(s("libmain.so"), 2, ns);
      L("loadext", "libmain.so -> " + h1 + " err=" + errs());
      var h2 = fLoadExt(s(dir + "/libmain.so"), 2, ns);
      L("loadext", "abs -> " + h2 + " err=" + errs());
    }
  } catch (e) { L("create", "exc " + e); }
});
