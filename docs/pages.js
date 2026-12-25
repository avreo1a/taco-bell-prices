// Share button for every page. On generated pages GoatCounter counts the click itself
// (data-goatcounter-click); on the homepage button this script sends the event.
"use strict";

for (const btn of document.querySelectorAll("[data-share]")) {
  btn.addEventListener("click", async () => {
    // An empty data-share (the homepage) shares the current URL, so ?city= is kept.
    const url = btn.dataset.share || location.href;
    if (!btn.hasAttribute("data-goatcounter-click") && window.goatcounter?.count) {
      window.goatcounter.count({ path: "share-button", title: "Share button", event: true });
    }
    try {
      if (navigator.share) {
        await navigator.share({ title: document.title, url });
      } else {
        await navigator.clipboard.writeText(url);
        const label = btn.textContent;
        btn.textContent = "Link copied";
        setTimeout(() => { btn.textContent = label; }, 2000);
      }
    } catch {
      // The person closed the share sheet, or the clipboard isn't available: nothing to do.
    }
  });
}
