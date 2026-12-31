Java.perform(function () {
  console.log("[hook] frida attached, installing hooks");
  var M = Java.use("com.apklab.target.MainActivity");
  M.checkLicense.implementation = function () {
    console.log("[hook] checkLicense() intercepted -> return true");
    return true;
  };
  M.secretCode.implementation = function () {
    console.log("[hook] secretCode() intercepted -> return 9999");
    return 9999;
  };
  console.log("[hook] hooks installed OK");
});
