// Phase 1 interactions: real controls, not decorative buttons.
(function () {
  var search = document.getElementById("global-q");
  document.addEventListener("keydown", function (event) {
    var tag = (event.target.tagName || "").toLowerCase();
    if (event.key === "/" && tag !== "input" && tag !== "textarea" && tag !== "select") {
      event.preventDefault();
      if (search) search.focus();
    }
  });

  var selectAll = document.getElementById("select-all-alerts");
  var boxes = Array.prototype.slice.call(document.querySelectorAll(".alert-checkbox"));
  var count = document.getElementById("selected-count");
  var bulkButton = document.getElementById("bulk-assign-button");

  function refreshBulk() {
    var selected = boxes.filter(function (box) { return box.checked; }).length;
    if (count) count.textContent = selected + " selected";
    if (bulkButton) bulkButton.disabled = selected === 0;
    if (selectAll) {
      selectAll.checked = boxes.length > 0 && selected === boxes.length;
      selectAll.indeterminate = selected > 0 && selected < boxes.length;
    }
  }

  if (selectAll) {
    selectAll.addEventListener("change", function () {
      boxes.forEach(function (box) { box.checked = selectAll.checked; });
      refreshBulk();
    });
  }
  boxes.forEach(function (box) { box.addEventListener("change", refreshBulk); });
  refreshBulk();

  document.querySelectorAll(".flash").forEach(function (flash) {
    flash.setAttribute("role", "status");
    window.setTimeout(function () { flash.classList.add("flash-hide"); }, 6000);
  });
})();
