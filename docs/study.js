(() => {
  "use strict";
  // Bookmarks to the old monitor still select the requested record type.
  const mode = new URLSearchParams(location.search).get("mode");
  if (["prompt", "agentic"].includes(mode)) {
    location.replace("monitor.html?mode=" + mode);
    return;
  }

  const slider = document.querySelector("#price");
  const guide = document.querySelector("#guide");
  const rows = Array.from(document.querySelectorAll(".results tbody tr"));
  const dots = Array.from(document.querySelectorAll("[data-point]"));
  const offers = Number(document.querySelector(".results").dataset.offers);
  const countFormat = new Intl.NumberFormat("en-US");
  const percentFormat = new Intl.NumberFormat("en-US", {
    style: "percent", minimumFractionDigits: 2, maximumFractionDigits: 2
  });

  function show(index) {
    const data = rows[index].dataset;
    const price = "$" + data.price;
    slider.value = index;
    slider.setAttribute("aria-valuetext", price);
    document.getElementById("price-label").value = price;
    for (const series of ["relative", "fixed"]) {
      const orders = Number(data[series]);
      document.getElementById(series).textContent = percentFormat.format(orders / offers);
      document.getElementById(series + "-n").textContent = countFormat.format(orders) + " orders";
    }
    for (const dot of dots) {
      const {point, x, y} = dot.dataset;
      const selected = Number(point) === index;
      if (selected) guide.setAttribute("transform", `translate(${x} 0)`);
      dot.setAttribute("transform", `translate(${x} ${y}) scale(${selected ? 1.65 : 1})`);
    }
    rows.forEach((row, i) => row.toggleAttribute("data-selected", i === index));
  }

  slider.addEventListener("input", () => show(slider.valueAsNumber));
  const plot = document.querySelector(".chart svg");
  plot.addEventListener("click", (event) => {
    const position = new DOMPoint(event.clientX, event.clientY).matrixTransform(plot.getScreenCTM().inverse());
    const nearest = dots.reduce((a, b) => Math.abs(a.dataset.x - position.x) <= Math.abs(b.dataset.x - position.x) ? a : b);
    show(Number(nearest.dataset.point));
  });
  plot.style.cursor = "pointer";
  document.querySelector(".control").hidden = false;
  document.getElementById("hint").textContent = "Select a point or move the slider. Each price uses the same orders.";
  show(slider.valueAsNumber);

  const copy = document.getElementById("copy");
  if (navigator.clipboard && navigator.clipboard.writeText) {
    copy.hidden = false;
    copy.addEventListener("click", async () => {
      const command = document.getElementById("command");
      try {
        await navigator.clipboard.writeText(command.textContent);
        copy.textContent = "Copied";
      } catch {
        const range = document.createRange();
        range.selectNodeContents(command);
        const selection = window.getSelection();
        selection.removeAllRanges();
        selection.addRange(range);
        copy.textContent = "Selected";
      }
    });
  }
})();
