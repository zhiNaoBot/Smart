// 诊断：x86_64 模拟器里 arm64 原生库加载失败的原因
function L(t, m) { console.log("[" + t + "] " + m); }
function gexp(n) {
  try { if (Module.findGlobalExportByName) return Module.findGlobalExportByName(n); } catch (e) {}
  try { return Module.findExportByName(null, n); } catch (e) {}
  return null;
}

Java.perform(function () {
  try {
    var B = Java.use("android.os.Build");
    L("abi", "SUPPORTED_ABIS=" + B.SUPPORTED_ABIS.value.join(","));
    L("abi", "SUPPORTED_64_BIT_ABIS=" + B.SUPPORTED_64_BIT_ABIS.value.join(","));
    L("abi", "CPU_ABI=" + B.CPU_ABI.value);
  } catch (e) { L("abi", "err " + e); }

  try {
    var f = new File("/proc/self/maps", "r");
    var content = f.readAll().toString();
    var lines = content.split("\n").filter(function (l) { return /ndk_translation|houdini|libmain/i.test(l); });
    L("maps", "hits=" + lines.length);
    lines.slice(0, 8).forEach(function (l) { L("maps", l); });
  } catch (e) { L("maps", "err " + e); }

  try {
    var ctx = Java.use("android.app.ActivityThread").currentApplication();
    var ai = ctx.getApplicationInfo();
    var dir = ai.nativeLibraryDir.value;
    L("path", "nativeLibraryDir=" + dir);
    var p = dir + "/libmain.so";
    try { var ff = new File(p, "r"); L("path", "exists=" + ff.exists() + " path=" + p); } catch (e) { L("path", "stat err " + e); }

    var dlopen = gexp("android_dlopen_ext");
    var dlerror = gexp("dlerror");
    L("dl", "android_dlopen_ext=" + dlopen + " dlerror=" + dlerror);
    if (dlopen !== null && dlerror !== null) {
      var fn = new NativeFunction(dlopen, 'pointer', ['pointer', 'int', 'pointer']);
      var er = new NativeFunction(dlerror, 'pointer', []);
      var h = fn(Memory.allocUtf8String(p), 0, ptr(0));
      L("dlopen", "handle=" + h);
      var e = er();
      L("dlopen", "dlerror=" + (e.isNull() ? "null" : e.readCString()));
      var h2 = fn(Memory.allocUtf8String("libmain.so"), 0, ptr(0));
      L("dlopen", "short handle=" + h2);
      var e2 = er();
      L("dlopen", "short dlerror=" + (e2.isNull() ? "null" : e2.readCString()));
    }
  } catch (e) { L("dlopen", "exc " + e); }

  try {
    var Sys = Java.use("java.lang.System");
    Sys.loadLibrary.implementation = function (name) {
      L("load", "loadLibrary(" + name + ")");
      try { var r = this.loadLibrary(name); L("load", "OK " + name); return r; }
      catch (e) { L("load", "FAILED " + e); throw e; }
    };
  } catch (e) { L("ana", "hook loadLibrary fail " + e); }

  try {
    var MA = Java.use("com.XFT.Kernel.MainActivity");
    MA.onCreate.implementation = function (b) { L("MA", "onCreate"); return this.onCreate(b); };
  } catch (e) { L("ana", "hook MA fail " + e); }
});
