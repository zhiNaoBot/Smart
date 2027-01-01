// 分析脚本 v2：看 XFT 插件启动流程 / 卡密校验 / 自动点界面
function L(tag, msg) { console.log("[" + tag + "] " + msg); }

Java.perform(function () {
  L("ana", "script start, sched=" + (typeof Java.scheduleOnMainThread));

  // ---------- Toast ----------
  try {
    var Toast = Java.use("android.widget.Toast");
    Toast.show.implementation = function () {
      try { var t = this.getText(); L("toast", t ? t.toString() : "(null)"); } catch (e) {}
      return this.show();
    };
  } catch (e) { L("ana", "toast hook fail " + e); }

  // ---------- SuperJNI ----------
  try {
    var SJ = Java.use("com.XFT.Kernel.SuperJNI");
    ["setKey", "setPid", "setUUid", "start", "MotionEventClick", "setSurface", "GetImGuiwinsize"].forEach(function (n) {
      try {
        SJ[n].implementation = function () {
          var a = Array.prototype.slice.call(arguments), out = [];
          for (var i = 0; i < a.length; i++) { try { out.push(String(a[i])); } catch (e) { out.push("?"); } }
          var r = this[n].apply(this, arguments);
          L("SJ", n + "(" + out.join(", ") + ") -> " + r);
          return r;
        };
      } catch (e) { L("ana", "hook SJ." + n + " fail " + e); }
    });
  } catch (e) { L("ana", "no SuperJNI " + e); }

  // ---------- AIDL proxy ----------
  try {
    var Proxy = Java.use("com.XFT.Kernel.IPCCond.IMutual$Stub$Proxy");
    ["setKey", "setPid", "setUUid", "start", "MotionEventClick", "setSurface"].forEach(function (n) {
      try {
        Proxy[n].implementation = function () {
          var a = Array.prototype.slice.call(arguments);
          var r = this[n].apply(this, arguments);
          L("IPC", n + "(" + a.join(", ") + ") -> " + r);
          return r;
        };
      } catch (e) { L("ana", "hook proxy." + n + " fail " + e); }
    });
  } catch (e) { L("ana", "no proxy " + e); }

  // ---------- Java 关键类 ----------
  try {
    var MA = Java.use("com.XFT.Kernel.MainActivity");
    MA.onCreate.implementation = function (b) { L("MA", "onCreate"); return this.onCreate(b); };
    L("ana", "MainActivity hooked");
  } catch (e) { L("ana", "hook MA fail " + e); }

  try {
    var Util = Java.use("com.XFT.Kernel.Util");
    Util["获取卡密"].implementation = function () { var r = this["获取卡密"](); L("Util", "获取卡密() -> " + r); return r; };
  } catch (e) { L("ana", "hook 获取卡密 fail " + e); }

  try {
    var SG = Java.use("com.XFT.Kernel.StartGame");
    SG.showFloatWindow.implementation = function (a) { L("SG", "showFloatWindow called"); return this.showFloatWindow(a); };
  } catch (e) { L("ana", "hook StartGame fail " + e); }

  // ---------- 文件访问 ----------
  ["open", "openat", "fopen", "stat"].forEach(function (fn) {
    try {
      var p = Module.findGlobalExportByName(fn);
      if (p === null) p = Module.findExportByName(null, fn);
      if (p === null) return;
      Interceptor.attach(p, {
        onEnter: function (args) {
          try {
            var s = args[0].readCString();
            if (s && (s.indexOf("XFT") >= 0 || s.indexOf(".ini") >= 0 || s.indexOf("登录") >= 0 || s.indexOf("卡") >= 0)) {
              L("file", fn + " " + s);
            }
          } catch (e) {}
        }
      });
    } catch (e) {}
  });

  // ---------- 加载库日志 ----------
  try {
    var Sys = Java.use("java.lang.System");
    Sys.loadLibrary.implementation = function (name) {
      L("load", "System.loadLibrary(" + name + ")");
      try { var rr = this.loadLibrary(name); L("load", "OK " + name); return rr; } catch (e) { L("load", "FAILED " + e); throw e; }
    };
  } catch (e) { L("ana", "hook loadLibrary fail " + e); }
});
