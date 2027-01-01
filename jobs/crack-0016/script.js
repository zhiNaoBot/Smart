// 诊断 3：直接调 NativeBridgeLoadLibrary + 试绝对路径 System.load
function L(t, m) { console.log("[" + t + "] " + m); }

Java.perform(function () {
  var dir = "";
  try {
    var ctx = Java.use("android.app.ActivityThread").currentApplication();
    dir = ctx.getApplicationInfo().nativeLibraryDir.value;
    L("path", "dir=" + dir);
  } catch (e) { L("path", "err " + e); }

  try {
    var mod = Process.findModuleByName("libnativebridge.so");
    var fLoad = mod.findExportByName("NativeBridgeLoadLibrary");
    var fLoadExt = mod.findExportByName("NativeBridgeLoadLibraryExt");
    var fErr = mod.findExportByName("NativeBridgeGetError");
    var fnLoad = new NativeFunction(fLoad, 'pointer', ['pointer', 'int']);
    var fnErr = new NativeFunction(fErr, 'pointer', []);
    function errs() { try { var p = fnErr(); return p.isNull() ? "null" : p.readCString(); } catch (e) { return "err " + e; } }

    var cands = [
      dir + "/libmain.so",
      "libmain.so",
      "/system/lib64/arm64/libGLESv2.so",
      "/system/lib64/arm64/ld-android.so"
    ];
    cands.forEach(function (p) {
      try {
        var h = fnLoad(Memory.allocUtf8String(p), 2);
        L("nbload", p + " -> " + h + " err=" + errs());
      } catch (e) { L("nbload", p + " exc " + e); }
    });
  } catch (e) { L("nb", "err " + e); }

  // 用 System.load 绝对路径试试
  try {
    var Sys = Java.use("java.lang.System");
    var p = dir + "/libmain.so";
    try {
      Sys.load(p);
      L("sysload", "System.load(" + p + ") OK!");
    } catch (e) {
      L("sysload", "System.load FAILED " + e);
    }
  } catch (e) { L("sysload", "err " + e); }

  try {
    var Sys2 = Java.use("java.lang.System");
    Sys2.loadLibrary.implementation = function (name) {
      L("load", "loadLibrary(" + name + ")");
      try { var r = this.loadLibrary(name); L("load", "OK " + name); return r; }
      catch (e) { L("load", "FAILED " + e); throw e; }
    };
  } catch (e) { L("ana", "hook loadLibrary fail " + e); }
});
