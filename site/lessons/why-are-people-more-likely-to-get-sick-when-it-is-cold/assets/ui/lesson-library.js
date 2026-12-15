(() => {
  "use strict";

  for (const canvas of document.querySelectorAll(".scene-canvas")) {
    const illustration = document.createElement("div");
    illustration.className = "scene-illustration";
    const cards = document.createElement("div");
    cards.className = "scene-bubbles";
    const image = canvas.querySelector("img");
    const lines = canvas.querySelector(".scene-lines");
    const anchors = [...lines.querySelectorAll("circle")];
    const bubbles = [...canvas.querySelectorAll(".word-bubble")];

    illustration.append(image, lines);
    bubbles.forEach((bubble, index) => {
      const number = String(index + 1);
      const badge = document.createElement("span");
      badge.className = "scene-number";
      badge.textContent = number;
      badge.setAttribute("aria-hidden", "true");
      bubble.prepend(badge);
      cards.append(bubble);

      const hotspot = document.createElement("button");
      hotspot.type = "button";
      hotspot.className = "scene-hotspot";
      hotspot.dataset.word = bubble.dataset.word;
      hotspot.style.left = `${anchors[index].getAttribute("cx")}%`;
      hotspot.style.top = `${anchors[index].getAttribute("cy")}%`;
      hotspot.textContent = number;
      hotspot.setAttribute("aria-label", `${number} · ${bubble.querySelector(".wb-word").textContent} · ${bubble.title}`);
      if (bubble.classList.contains("mastered")) hotspot.classList.add("mastered");
      illustration.append(hotspot);
    });
    canvas.replaceChildren(illustration, cards);
  }

  document.addEventListener("click", (event) => {
    const word = event.target.closest("[data-word]");
    if (!word) return;
    for (const hotspot of document.querySelectorAll(".scene-hotspot")) {
      if (hotspot.dataset.word === word.dataset.word) hotspot.classList.add("mastered");
    }
  });
})();
