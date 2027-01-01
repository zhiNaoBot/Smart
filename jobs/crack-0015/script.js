// 诊断 2：native bridge 状态 / VMRuntime 指令集 / NativeBridgeIsPathSupported
function L(t, m) { console.log("[" + t + "] " + m); }

function readText(path) {
  try {
    var FIS = Java.use("java.io.FileInputStream");
    var ISR = Java.use("java.io.InputStreamReader");
    var BR = Java.use("java.io.BufferedReader");
    var br = BR.$new(ISR.$new(FIS.$new(Java.use("java.io.File").$new(path))));
    var lines = [];
    var s;
    while ((s = br.readLine()) !== null) lines.push(String(s));
    br.close();
    return lines;
  } catch (e) { return ["ERR " + e]; }
}

Java.perform(function () {
  // 进程指令集
  try {
    var VMR = Java.use("dalvik.system.VMRuntime");
    var rt = VMR.getRuntime();
    var cls = VMR.class;
    ["vmInstructionSet", "vmTargetSdkVersion"].forEach(function (fn) {
      try {
        var fd = cls.getDeclaredField(fn);
        fd.setAccessible(true);
        L("vm", fn + "=" + fd.get(rt));
      } catch (e) { L("vm", fn + " err " + e); }
    });
  } catch (e) { L("vm", "err " + e); }

  // 系统属性
  try {
    ["ro.dalvik.vm.native.bridge", "ro.product.cpu.abi", "ro.product.cpu.abilist",
     "ro.enable.native.bridge.exec", "ro.dalvik.vm.isa.arm64", "ro.dalvik.vm.isa.arm"].forEach(function (k) {
      try { L("prop", k + "=" + Java.use("java.lang.System").getProperty(k)); } catch (e) { L("prop", k + " err " + e); }
    });
  } catch (e) { L("prop", "err " + e); }

  // maps
  try {
    var lines = readText("/proc/self/maps");
    var hits = lines.filter(function (l) { return /ndk_translation|houdini|nativebridge|libmain/i.test(l); });
    L("maps", "total=" + lines.length + " hits=" + hits.length);
    hits.slice(0, 10).forEach(function (l) { L("maps", l); });
  } catch (e) { L("maps", "err " + e); }

  // native bridge 相关符号
  try {
    var mod = Process.findModuleByName("libnativebridge.so");
    if (!mod) {
      try { mod = Module.load("libnativebridge.so"); L("nb", "loaded libnativebridge"); } catch (e) { L("nb", "load err " + e); }
    } else { L("nb", "libnativebridge already loaded " + mod.base); }
    if (mod) {
      ["NativeBridgeInitialized", "NativeBridgeAvailable", "NativeBridgeIsSupported",
       "NativeBridgeIsPathSupported", "NativeBridgeGetVersion"].forEach(function (n) {
        try { L("nb", n + " @ " + mod.findExportByName(n)); } catch (e) { L("nb", n + " err " + e); }
      });
      var fIsPath = mod.findExportByName("NativeBridgeIsPathSupported");
      if (fIsPath) {
        var fn = new NativeFunction(fIsPath, 'bool', ['pointer']);
        var ctx = Java.use("android.app.ActivityThread").currentApplication();
        var dir = ctx.getApplicationInfo().nativeLibraryDir.value;
        var paths = [
          dir,
          dir + ":/data/app/x/base.apk!/lib/arm64-v8a",
          "/system/lib64/arm64",
          "/system/lib64",
          "/data/app",
          ""
        ];
        paths.forEach(function (p) {
          try { L("ispath", JSON.stringify(p) + " -> " + fn(Memory.allocUtf8String(p))); }
          catch (e) { L("ispath", JSON.stringify(p) + " err " + e); }
        });
      }
    }
  } catch (e) { L("nb", "err " + e); }

  try {
    var Sys = Java.use("java.lang.System");
    Sys.loadLibrary.implementation = function (name) {
      L("load", "loadLibrary(" + name + ")");
      try { var r = this.loadLibrary(name); L("load", "OK " + name); return r; }
      catch (e) { L("load", "FAILED " + e); throw e; }
    };
  } catch (e) { L("ana", "hook loadLibrary fail " + e); }
});
