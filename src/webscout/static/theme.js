// Runs before first paint so there is no flash of the wrong theme.
(function () {
  var pref = "system";
  try { pref = localStorage.getItem("webscout_theme") || "system"; } catch (e) {}
  var dark = pref === "dark" || (pref === "system" && window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches);
  document.documentElement.setAttribute("data-theme", dark ? "dark" : "light");
})();
