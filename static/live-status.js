// O‘quvchi sahifasini yangilamasdan turib «Jonli darsga qo‘shilish» tugmasini ko‘rsatadi/yashiradi.
(() => {
  const box = document.querySelector("[data-live-status]");
  if (!box) return;
  let shown = null;
  const refresh = async () => {
    if (document.hidden) return;
    try {
      const response = await fetch(box.dataset.liveStatus, { redirect: "error" });
      if (!response.ok) return;
      const html = await response.text();
      if (html !== shown) box.innerHTML = shown = html;
    } catch { /* internet yo‘q — keyingi safar urinib ko‘ramiz */ }
  };
  setInterval(refresh, 10000);
  document.addEventListener("visibilitychange", refresh);
})();
