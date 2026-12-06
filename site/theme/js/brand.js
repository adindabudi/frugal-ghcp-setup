// Turns the book title in the menu bar into a wordmark that links to the first page: the first word,
// the rest of the name, and the part from the word before "GitHub Copilot" on, each styled on its own.
(function () {
  var title = document.querySelector(".menu-title");
  if (!title) return;
  var text = title.textContent.trim();
  var m = text.match(/^(\S+)(.*?)(\s+\S+\s+GitHub Copilot)?$/);
  var parts = m ? [["b", "", m[1]], ["span", "brand-name", m[2]], ["span", "brand-for", m[3] || ""]] : [["b", "", text]];
  var a = document.createElement("a");
  a.className = "brand";
  a.href = (typeof path_to_root === "string" ? path_to_root : "") + "index.html";
  parts.forEach(function (part) {
    if (!part[2]) return;
    var el = document.createElement(part[0]);
    if (part[1]) el.className = part[1];
    el.textContent = part[2];
    a.appendChild(el);
  });
  title.textContent = "";
  title.appendChild(a);
})();
